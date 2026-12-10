"""Job task ``simulate_tick`` — append the next 6 hours of device telemetry to the landing zone (CONTRACT §7).

Uses DATA-CORE's simulator (``synthetic.telemetry_sim``): the monitored fleet written by ``generate_sources``
(``/Volumes/<catalog>/<prefix>bronze/checkpoints/sim/fleet.json.gz``) and ``simulate_window(fleet, start, end,
rng_state)``, whose deterministic trajectories are a pure function of event time — so the tick continues exactly
where the history stopped (S1 battery sag keeps deepening, S3 firmware schedule, failures, precursors).

State: ``<prefix>bronze.sim_state`` (one row per tick: window, file, events, the PCG64 noise-generator state after
the tick). The first tick starts at the end of the history (``calibration.AS_OF``); a window is simulated only once
it has fully elapsed in wall-clock time (devices cannot report from the future, and the silver expectation would
quarantine such readings), otherwise the run writes nothing and says so. Each run catches the simulated clock up
with the wall clock, up to ``MAX_WINDOWS_PER_RUN`` windows: every window is ONE NDJSON-gz file
``iot/telemetry/telemetry_tick_<window start>.json.gz`` (written next to the folder and renamed in, so Auto Loader
never sees a partial file) plus its state row; a re-run after a failure between the two rewrites the same window with
the same noise state (identical file).
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

if "--root" in sys.argv:
    _ROOT = Path(sys.argv[sys.argv.index("--root") + 1]).resolve()
    for _p in (_ROOT / "src", _ROOT / "src" / "jobs"):
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))

STATE_TABLE = "sim_state"
TELEMETRY_DIR = "iot/telemetry"
STATE_DDL = """CREATE TABLE IF NOT EXISTS {fq} (
  tick BIGINT NOT NULL COMMENT 'Tick number (1 = first 6 h after the generated history)',
  window_start TIMESTAMP NOT NULL COMMENT 'Simulated window start (inclusive, UTC)',
  window_end TIMESTAMP NOT NULL COMMENT 'Simulated window end (exclusive, UTC)',
  file_path STRING COMMENT 'Landing file written for the window',
  events BIGINT COMMENT 'Telemetry messages in the file',
  devices INT COMMENT 'Devices that reported in the window',
  rng_state STRING COMMENT 'numpy PCG64 state after the tick (JSON) — the next tick continues the noise stream',
  rng_state_before STRING COMMENT 'numpy PCG64 state the tick started from (JSON) — lets a re-run reproduce it',
  written_at TIMESTAMP COMMENT 'When the tick was written'
) USING DELTA
COMMENT 'Telemetry simulator state for the stream-cycle job (simulate_tick): one row per 6-hour tick. Synthetic data.'"""


# one run catches the simulated clock up by at most 8 windows (48 h); each window keeps its own file + state row
MAX_WINDOWS_PER_RUN = 8


def file_name(start: dt.datetime) -> str:
    return f"telemetry_tick_{start.astimezone(dt.timezone.utc):%Y%m%dT%H%M}Z.json.gz"


def next_window(last_end: dt.datetime | None, as_of: dt.datetime, slot_seconds: int) -> tuple[dt.datetime, dt.datetime]:
    start = (last_end or as_of).astimezone(dt.timezone.utc)
    return start, start + dt.timedelta(seconds=slot_seconds)


def window_due(end: dt.datetime, now: dt.datetime) -> bool:
    """A window is simulated only once it has fully elapsed in wall-clock time."""
    return end <= now


def initial_rng_state(seed: int) -> dict[str, Any]:
    """Noise-generator state of the first tick: a stream independent of the history's (seed + 'tick')."""
    import numpy as np

    return np.random.PCG64(np.random.SeedSequence([int(seed), 6])).state


def encode_state(state: dict[str, Any]) -> str:
    return json.dumps(state, separators=(",", ":"), default=int)


def write_ndjson_gz(events: list[dict], final_path: str, tmp_dir: str) -> int:
    os.makedirs(os.path.dirname(final_path), exist_ok=True)
    os.makedirs(tmp_dir, exist_ok=True)
    tmp = os.path.join(tmp_dir, "." + os.path.basename(final_path) + ".partial")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        for e in events:
            fh.write(json.dumps(e, separators=(",", ":")) + "\n")
    os.replace(tmp, final_path)
    return len(events)


def main(argv: list[str]) -> None:
    import adv_common as C
    import numpy as np

    from synthetic import calibration as K
    from synthetic import telemetry_sim as sim

    a = C.parse_args(argv, __doc__ or "")
    log = C.make_logger("simulate_tick")
    spark = C.spark_session()
    fq = a.fq("bronze", STATE_TABLE)
    spark.sql(STATE_DDL.format(fq=fq))
    fleet_path = f"{a.checkpoint_root}/{sim.FLEET_FILE}"
    if not os.path.exists(fleet_path):
        raise C.TaskError(f"{fleet_path} is missing — run the setup job (generate_sources writes the fleet)")
    fleet = sim.load_fleet(fleet_path)
    last = spark.sql(f"SELECT tick, CAST(unix_timestamp(window_end) AS BIGINT) AS end_epoch, rng_state FROM {fq} "
                     f"ORDER BY tick DESC LIMIT 1").collect()
    if last:
        tick = int(last[0]["tick"]) + 1
        last_end = dt.datetime.fromtimestamp(int(last[0]["end_epoch"]), tz=dt.timezone.utc)
        state = json.loads(last[0]["rng_state"])
    else:
        tick, last_end, state = 1, None, initial_rng_state(K.SEED)
    written = 0
    while written < MAX_WINDOWS_PER_RUN:
        start, end = next_window(last_end, K.AS_OF, sim.SLOT_SECONDS)
        now = dt.datetime.now(dt.timezone.utc)
        if not window_due(end, now):
            if not written:
                log(f"tick {tick}: the simulated clock has caught up with the wall clock — the window "
                    f"{start:%Y-%m-%d %H:%M} → {end:%H:%M} UTC ends in the future ({now:%Y-%m-%d %H:%M} UTC now); "
                    f"no file written (devices cannot report from the future)")
            break
        bg = np.random.PCG64()
        bg.state = state
        rng = np.random.Generator(bg)
        t0 = time.time()
        events = sim.simulate_window(fleet, start, end, rng)
        if not events:
            raise C.TaskError(f"simulator produced no readings for {start:%Y-%m-%d %H:%M} → {end:%H:%M} UTC")
        path = f"{a.landing_root}/{TELEMETRY_DIR}/{file_name(start)}"
        n = write_ndjson_gz(events, path, f"{a.landing_root}/iot/_tmp")
        devices = len({e["deviceSerial"] for e in events})
        sag = sum(1 for e in events if any(al["code"] == "E-BAT-201" for al in e["alarms"]))
        row = [(tick, start, end, path, n, devices, encode_state(bg.state), encode_state(state),
                dt.datetime.now(dt.timezone.utc))]
        spark.createDataFrame(row, "tick BIGINT, window_start TIMESTAMP, window_end TIMESTAMP, file_path STRING, "
                                   "events BIGINT, devices INT, rng_state STRING, rng_state_before STRING, "
                                   "written_at TIMESTAMP").createOrReplaceTempView("mdt_sim_tick")
        spark.sql(f"MERGE INTO {fq} AS t USING mdt_sim_tick AS s ON t.tick = s.tick "
                  f"WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *")
        log(f"tick {tick}: {start:%Y-%m-%d %H:%M} → {end:%Y-%m-%d %H:%M} UTC · {n:,} messages from {devices:,} "
            f"devices ({sag} with E-BAT-201) → {path} in {time.time() - t0:.1f} s")
        tick, last_end, state, written = tick + 1, end, bg.state, written + 1
    if written:
        log(f"{written} window(s) written; the simulated clock now ends {last_end:%Y-%m-%d %H:%M} UTC")

if __name__ == "__main__":
    main(sys.argv[1:])
