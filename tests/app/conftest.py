"""Offline harness for the app API: the real contract + fixture snapshot rows, tiers pinned per test, an in-memory
store, no network (``MDT_OFFLINE=1``; the warehouse / Lakebase tiers are the SQLite-backed fakes in ``app_fakes``).

``app/mdt`` (the app) and ``src/mdt`` (the pipeline library) share the top-level name ``mdt``: run this suite in its
own pytest process (``scripts/test_all.sh`` does). If ``mdt`` was already imported from ``src``, the suite stops with
that explanation instead of testing the wrong package.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
if "mdt" in sys.modules and Path(getattr(sys.modules["mdt"], "__file__", "") or "").resolve().parent.parent != APP:
    raise pytest.UsageError("tests/app needs the app's `mdt` package but `mdt` is already imported from "
                            f"{sys.modules['mdt'].__file__} — run `pytest tests/app` in its own process")
sys.path.insert(0, str(APP))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

import app_fixtures  # noqa: E402
from app_fakes import FakeStore, FakeWorkspace, SqliteLakebase, SqliteWarehouse  # noqa: E402
from mdt.core import admins, contract, jobs, lakebase, snapshot, store, tiers, uc_meta, workspace  # noqa: E402

CLEARED = ("DATABRICKS_HOST", "DATABRICKS_APP_NAME", "DATABRICKS_APP_PORT", "DATABRICKS_CLIENT_ID",
           "DATABRICKS_CLIENT_SECRET", "PGUSER", "PGHOST")
DEV = "dev.user@example.com"
ADMIN = "boot.admin@example.com"


@pytest.fixture(scope="session")
def fixture_data(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
    d = tmp_path_factory.mktemp("mdt-data")
    return d, app_fixtures.build(d)


@pytest.fixture(scope="session")
def data_dir(fixture_data: tuple[Path, dict]) -> Path:
    return fixture_data[0]


@pytest.fixture(scope="session")
def story_rows(fixture_data: tuple[Path, dict]) -> dict:
    return fixture_data[1]


@pytest.fixture(scope="session")
def contract_doc(data_dir: Path) -> dict:
    return json.loads((data_dir / "contract.json").read_text(encoding="utf-8"))


def _reset_all() -> None:
    tiers.reset()
    admins.invalidate()
    uc_meta.reset()
    workspace.reset()
    workspace.set_client(None)
    workspace.set_user_client_factory(None)
    jobs.reset()
    contract.reset()
    snapshot.reset()


@pytest.fixture(autouse=True)
def offline_env(monkeypatch: pytest.MonkeyPatch, data_dir: Path, story_rows: dict):
    for k in list(os.environ):
        if k.startswith("MDT_") or k in CLEARED:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("MDT_DATA_DIR", str(data_dir))
    monkeypatch.setenv("MDT_OFFLINE", "1")
    monkeypatch.setenv("MDT_LOCAL_USER", DEV)
    monkeypatch.setenv("MDT_PLATFORM_ADMINS", ADMIN)
    monkeypatch.setenv("MDT_ACTION_SIGNING_KEY", "test-signing-key")
    _reset_all()
    tiers.set_tiers([tiers.SnapshotTier()])
    store.set_store(FakeStore(live_alerts=story_rows["health_alerts"]))
    lakebase.close()
    yield
    tiers.set_tiers(None)
    store.set_store(None)
    _reset_all()


@pytest.fixture
def fake_store() -> FakeStore:
    s = store.get()
    assert isinstance(s, FakeStore)
    return s


@pytest.fixture
def ws() -> FakeWorkspace:
    w = FakeWorkspace()
    workspace.set_client(w)
    return w


@pytest.fixture
def lb(contract_doc: dict, story_rows: dict) -> SqliteLakebase:
    return SqliteLakebase(contract_doc, story_rows)


@pytest.fixture
def wh(contract_doc: dict, story_rows: dict) -> SqliteWarehouse:
    return SqliteWarehouse(contract_doc, story_rows)


@pytest.fixture
def live(lb: SqliteLakebase, wh: SqliteWarehouse, story_rows: dict) -> tuple[SqliteLakebase, SqliteWarehouse]:
    """Lakebase + warehouse up; the store mirrors triage into the Lakebase fake so the live alert join sees it."""
    tiers.set_tiers([tiers.LakebaseTier(lb), tiers.WarehouseTier(runner=wh), tiers.SnapshotTier()])
    store.set_store(FakeStore(live_alerts=story_rows["health_alerts"], mirror=lb))
    return lb, wh


@pytest.fixture
def client(tmp_path: Path):
    from app import create_app

    with TestClient(create_app(static_dir=tmp_path / "no-static")) as c:
        yield c


def hdr(email: str) -> dict[str, str]:
    return {"X-Forwarded-Email": email}
