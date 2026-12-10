"""Setup task 2 — generate the synthetic SAP / Salesforce / MES / IoT / QMS landing files (CONTRACT §3, §4).

Clears the landing volume and the checkpoints volume (setup always starts a fresh world: the pipeline runs a full
refresh and the streaming alerts job restarts from an empty checkpoint), builds the deterministic world
(``src/synthetic``, seed in calibration) and writes every §4 file under
``/Volumes/<catalog>/<prefix>bronze/landing/``. The monitored fleet (telemetry trajectories) is written to
``/Volumes/<catalog>/<prefix>bronze/checkpoints/sim/fleet.json.gz`` for ``simulate_tick``
(``synthetic.telemetry_sim.load_fleet``) together with ``sim/clock.json`` (the end of the generated history).
"""
from __future__ import annotations

import json
import os
import sys
import time

if "--root" not in sys.argv:
    raise SystemExit("--root <bundle file path> is required")
sys.path.insert(0, sys.argv[sys.argv.index("--root") + 1].rstrip("/") + "/src")

from mdt import jobargs  # noqa: E402


def main() -> None:
    a = jobargs.parse(description=__doc__)
    import numpy as np

    from synthetic import calibration as cal
    from synthetic import generate, telemetry_sim

    jobargs.log(f"numpy {np.__version__}; seed {cal.SEED}; landing {a.landing}")
    t0 = time.time()
    w = generate.build_world(include_telemetry=True)
    jobargs.log(f"world built in {time.time() - t0:.1f} s: {len(w.units)} units, {len(w.lots)} lots, "
                f"{len(w.edges)} genealogy edges, {len(w.complaints)} complaints, {len(w.fleet)} monitored devices")
    generate._clear(a.checkpoints)
    summary = generate.write_landing(w, a.landing, log=jobargs.log)
    os.makedirs(os.path.join(a.checkpoints, "sim"), exist_ok=True)
    telemetry_sim.dump_fleet(w.fleet, os.path.join(a.checkpoints, telemetry_sim.FLEET_FILE))
    end = telemetry_sim.epoch(cal.TELEMETRY_END) + 86400
    with open(os.path.join(a.checkpoints, "sim", "clock.json"), "w", encoding="utf-8") as fh:
        json.dump({"history_end_ts": end, "history_end": telemetry_sim.iso(end), "seed": cal.SEED,
                   "slot_seconds": telemetry_sim.SLOT_SECONDS}, fh)
    jobargs.log(f"landing written in {time.time() - t0:.1f} s; telemetry traps {w.telemetry_traps}; "
                f"tables {json.dumps(summary)}")


if __name__ == "__main__":
    main()
