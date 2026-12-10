"""The app against the real contract and the other tracks' artefacts: column bindings, the data-model payload
(er-data-model rules), the Lakebase DDL parity, governance.json vs the persona grants plan, and shipped-code hygiene."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from mdt.core import contract, medallion, needs, store
from mdt.core.config import ENV_VARS

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"
DDL = ROOT / "src" / "sql" / "lakebase_schema.sql"
GRANTS = ROOT / "src" / "sql" / "governance" / "apply_grants.sql"
GOV = APP / "mdt" / "content" / "governance.json"
PAGES = {"/how-it-works", "/command-center", "/trace", "/genealogy", "/signals", "/predictive", "/telemetry",
         "/recall", "/pipeline", "/governance", "/data-model", "/admin"}


# ── contract bindings ────────────────────────────────────────────────────────────────────────────────────────
def test_every_column_the_app_uses_is_in_the_contract():
    problems = [b for b in needs.check(contract.load()) if not b["ok"]]
    assert problems == []


def test_lookup_columns_are_indexed_or_reported():
    unindexed = {b["dataset"]: b["unindexed_filters"] for b in needs.check(contract.load()) if b["unindexed_filters"]}
    # recall_affected_devices is looked up by serial (device trace); its PK leads with recall_id — a small table, a
    # proposed contract filter, not a failure
    assert set(unindexed) <= {"recall_affected_devices"}


# ── data model ───────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def model(client):
    body = client.get("/api/data-model").json()
    return body["data"]


def test_every_table_in_exactly_one_domain(model):
    ids = [t["table"] for t in model["tables"]]
    assert len(ids) == len(set(ids))
    placed = [tid for d in model["domains"] for tid in d["tables"]]
    assert sorted(placed) == sorted(ids)
    assert {d["name"] for d in model["domains"]} == {"Traceability", "Manufacturing Quality", "Post-market", "Recall",
                                                     "Telemetry & ML", "Data Quality", "Governance"}


def test_model_covers_contract_bronze_silver_and_lakebase(model):
    names = {t["name"] for t in model["tables"]}
    c = contract.load()
    assert {d.table for d in c.datasets.values()} <= names
    assert set(medallion.BRONZE) <= names and set(medallion.SILVER) <= names
    assert {f"serving_{d.name}" for d in c.datasets.values() if d.serve_lakebase} <= names
    assert set(store.TABLES) <= names
    by = {t["name"]: t for t in model["tables"]}
    assert by["device_failure_risk"]["schema"] == "mdt_gold" and by["device_failure_risk"]["lane"] == "ml"
    assert by["ml_model_metrics"]["lane"] == "ml" and by["classification_inventory"]["layer"] == "gov"
    assert by["bronze_iot_telemetry"]["source_system"] == "IOT" and by["alert_triage"]["store"] == "lakebase"
    assert model["counts"]["tables"] == len(model["tables"]) > 100


def test_relationships_resolve_to_tables_and_columns(model):
    cols = {t["table"]: {c["name"] for c in t["columns"]} for t in model["tables"]}
    assert len(model["relationships"]) >= len(contract.load().relationships)
    for r in model["relationships"]:
        assert set(r["from_columns"]) <= cols[r["from_table"]], r
        assert set(r["to_columns"]) <= cols[r["to_table"]], r
        assert r["enforced"] is False


def test_primary_keys_declared_or_inferred(model):
    for t in model["tables"]:
        if t["primary_key"]:
            assert set(t["primary_key"]) <= {c["name"] for c in t["columns"]}, t["table"]
            assert t["primary_key_source"] in ("declared", "inferred")
    by = {t["name"]: t for t in model["tables"]}
    assert by["gold_lot_closure"]["primary_key"] == ["upstream_lot_id", "downstream_lot_id"]
    assert by["recall_investigation_device"]["primary_key"] == ["investigation_id", "serial_number"]


def test_architecture_keeps_systems_of_record_outside(model):
    arch = model["architecture"]
    outside = [n for n in arch["nodes"] if n["zone"] == "outside"]
    assert sorted(n["label"] for n in outside) == ["IoT device telemetry", "Manufacturing MES", "QMS", "SAP ERP",
                                                   "Salesforce"]
    assert all("never written" in " ".join(f["value"] for f in n["facts"]) for n in outside)
    ids = {n["id"] for n in arch["nodes"]}
    assert all(e["from"] in ids and e["to"] in ids for e in arch["edges"])
    assert not [e for e in arch["edges"] if e["to"].startswith("sor-")]                # nothing flows back


# ── Lakebase DDL parity (DATA-ADV owns src/sql/lakebase_schema.sql) ──────────────────────────────────────────
def _ddl_tables(text: str) -> dict[str, list[str]]:
    out = {}
    for name, body in re.findall(r'CREATE TABLE IF NOT EXISTS "\$\{schema\}"\.(\w+) \((.*?)\n\);', text, re.S):
        out[name] = [m.group(1) for line in body.splitlines()
                     if (m := re.match(r"\s*([a-z_]+)\s+[a-z]", line)) and m.group(1) not in ("primary", "unique")]
    return out


@pytest.mark.skipif(not DDL.exists(), reason="DATA-ADV has not written the Lakebase DDL yet")
def test_ops_tables_match_the_lakebase_ddl():
    ddl = _ddl_tables(DDL.read_text(encoding="utf-8"))
    assert set(store.TABLES) <= set(ddl)
    for name, meta in medallion.OPS_TABLES.items():
        if meta["columns"]:
            assert [c for c, _ in meta["columns"]] == ddl[name], name
    assert list(store.ALERT_COLS) == ddl["live_device_alerts"]
    assert list(store.SIGNATURE_COLS) == ddl["recall_signature"] and list(store.GDPR_COLS) == ddl["gdpr_request"]
    assert list(store.INVESTIGATION_COLS) == ddl["recall_investigation"]
    assert list(store.DEVICE_COLS) == ddl["recall_investigation_device"]
    text = DDL.read_text(encoding="utf-8").upper()
    for _, (table, needles) in store.UNIQUE_RULES.items():           # the partial UNIQUE indexes the rules rely on
        stmt = next(s for s in text.split(";") if "CREATE UNIQUE INDEX" in s and f".{table.upper()}" in s)
        assert all(n in stmt for n in needles)


# ── governance content ───────────────────────────────────────────────────────────────────────────────────────
def test_governance_personas_match_the_grants_plan():
    doc = json.loads(GOV.read_text(encoding="utf-8"))
    groups = {p["group"] for p in doc["personas"]}
    assert len(doc["personas"]) == 7
    if GRANTS.exists():
        planned = set(re.findall(r"TO `(mdt_[a-z_]+)`", GRANTS.read_text(encoding="utf-8")))
        assert groups == planned
    areas = {a["id"] for a in doc["areas"]}
    levels = {lv["id"] for lv in doc["levels"]}
    for p in doc["personas"]:
        assert set(p["access"]) == areas, p["id"]
        for cell in p["access"].values():
            assert (cell if isinstance(cell, str) else cell["level"]) in levels
        assert set(p["uses"]) <= PAGES


def test_governance_controls_are_complete_and_point_at_pages():
    doc = json.loads(GOV.read_text(encoding="utf-8"))
    frameworks = {c["framework"] for c in doc["controls"]}
    for needle in ("HIPAA", "GDPR", "21 CFR Part 11", "21 CFR 803", "21 CFR 806", "EU MDR", "ISO 13485", "ISO 14971"):
        assert any(needle in f for f in frameworks), needle
    for c in doc["controls"]:
        assert {"id", "framework", "title", "description", "implementation", "evidence"} <= set(c)
        assert c["status"] in ("demonstrated", "partial") and {w["route"] for w in c["where"]} <= PAGES
        if c["status"] == "partial":
            assert c.get("limitation"), c["id"]
    text = GOV.read_text(encoding="utf-8").lower()
    assert "makes no claim of compliance" in text and " is compliant" not in text


# ── hygiene ──────────────────────────────────────────────────────────────────────────────────────────────────
TEXT = {".py", ".json", ".sql", ".yaml", ".yml", ".txt", ".md", ".html", ".js", ".css", ".ts"}
FORBIDDEN = ("suryasai", "cloud.databricks.com", "<workspace-id>")


def _shipped(*suffixes: str):
    for p in APP.rglob("*"):
        if p.is_file() and p.suffix in (suffixes or TEXT) and "__pycache__" not in p.parts:
            yield p


def test_no_hard_coded_people_hosts_or_workspace_ids():
    hits = [f"{p.relative_to(ROOT)}: {n}" for p in _shipped() for n in FORBIDDEN
            if n in p.read_text(encoding="utf-8", errors="ignore").lower()]
    assert hits == []


def test_no_todo_fixme_or_stubs_in_shipped_code():
    pat = re.compile(r"TODO|FIXME|XXX|NotImplemented|lorem ipsum", re.I)
    assert [str(p.relative_to(ROOT)) for p in _shipped(".py", ".json", ".yaml", ".txt")
            if pat.search(p.read_text(encoding="utf-8"))] == []


def test_no_emails_in_shipped_python():
    pat = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
    assert [str(p.relative_to(ROOT)) for p in _shipped(".py") if pat.search(p.read_text(encoding="utf-8"))] == []


def test_every_mdt_env_var_is_registered():
    used = set()
    for p in _shipped(".py"):
        used |= set(re.findall(r'["\'](MDT_[A-Z0-9_]+)["\']', p.read_text(encoding="utf-8")))
    assert used - set(ENV_VARS) == set()


def test_only_requirements_txt_dependencies_are_imported():
    allowed = {"fastapi", "starlette", "uvicorn", "databricks", "psycopg", "psycopg_pool", "requests", "pydantic",
               "mdt", "app"}
    stdlib = __import__("sys").stdlib_module_names
    bad = set()
    for p in _shipped(".py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 else []
            bad |= {m.split(".")[0] for m in mods if m.split(".")[0] not in allowed | set(stdlib)}
    assert bad == set()


def test_app_yaml_and_requirements():
    assert (APP / "app.yaml").read_text().strip() == 'command: ["python", "app.py"]'
    reqs = (APP / "requirements.txt").read_text().split()
    assert all("==" in r for r in reqs) and len(reqs) == 6
