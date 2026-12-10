"""Governed writes: error order 400 → 503 → 403 → 409 (CONTRACT §0 rule 2), the e-signature rules (Part 11 manifest,
two-person rule + admin waiver, stale scope, replay), admin delegation rules, GDPR, telemetry tick, demo reset, and
an audit row for every write."""
from __future__ import annotations

import pytest
from databricks.sdk.errors import NotFound, PermissionDenied

from app_fixtures import S1_SERIALS
from conftest import ADMIN, DEV, hdr
from mdt.core import investigations, recall, store

QA = "qa.lead@example.com"
OTHER = "reviewer@example.com"
UUID0 = "00000000-0000-4000-8000-000000000000"


def create_inv(client, who=DEV, lots=("CL-24117",)):
    r = client.post("/api/recall/investigations", headers=hdr(who),
                    json={"title": "Battery cell lot CL-24117", "trigger_lot_ids": list(lots), "hazard_class": "CLASS_II",
                          "rationale": "S1 signal"})
    assert r.status_code == 201, r.text
    return r.json()["investigation"]


def sign(client, inv_id, who, meaning="APPROVED", scope_hash=None, confirm=None, **extra):
    body = {"meaning": meaning, "reason": "Scope verified against genealogy", "confirm_email": confirm or who,
            "scope_hash": scope_hash, **extra}
    return client.post(f"/api/recall/investigations/{inv_id}/sign", headers=hdr(who), json=body)


# ── error ordering ───────────────────────────────────────────────────────────────────────────────────────────
WRITES = [
    ("triage", "post", "/api/telemetry/alerts/a1/triage", {"decision": "ACKNOWLEDGE", "note": "on it"}, {"decision": "NOPE"}),
    ("investigation", "post", "/api/recall/investigations",
     {"title": "Inv", "trigger_lot_ids": ["CL-24117"], "hazard_class": "CLASS_II"}, {"title": "Inv"}),
    ("gdpr", "post", "/api/governance/gdpr-requests", {"subject_id": "003DEMOERASE0001", "reason": "Art. 17 request"},
     {"subject_id": "x"}),
    ("reset", "post", "/api/admin/reset-demo", {"reason": "between demo runs"}, {}),
    ("grant", "post", "/api/admins", {"email": QA, "reason": "QA lead"}, {"email": "not-an-email"}),
]


@pytest.mark.parametrize("name,method,path,good,bad", WRITES)
def test_400_beats_503(client, fake_store, name, method, path, good, bad):
    fake_store.down = True
    assert getattr(client, method)(path, json=bad, headers=hdr(ADMIN)).status_code == 400


@pytest.mark.parametrize("name,method,path,good,bad", WRITES)
def test_503_when_the_store_is_down_or_not_set_up(client, fake_store, name, method, path, good, bad):
    fake_store.down = True
    r = getattr(client, method)(path, json=good, headers=hdr(ADMIN))
    assert r.status_code == 503 and r.json()["code"] == "store_unavailable", r.text
    fake_store.down = False
    fake_store.missing = ["recall_signature"]
    r = getattr(client, method)(path, json=good, headers=hdr(ADMIN))
    assert r.status_code == 503 and "run the setup job" in r.json()["detail"]


@pytest.mark.parametrize("name,method,path,good,bad", WRITES)
def test_503_beats_403(client, fake_store, name, method, path, good, bad, monkeypatch):
    monkeypatch.setenv("DATABRICKS_APP_PORT", "8000")                  # on Apps: no header = anonymous
    fake_store.down = True
    assert getattr(client, method)(path, json=good).status_code == 503
    fake_store.down = False
    assert getattr(client, method)(path, json=good).status_code == 403


@pytest.mark.parametrize("path,body", [("/api/governance/gdpr-requests", {"subject_id": "003DEMOERASE0001",
                                                                          "reason": "Art. 17"}),
                                       ("/api/admin/reset-demo", {"reason": "x"}),
                                       ("/api/admins", {"email": QA, "reason": "r"})])
def test_admin_only_writes_are_403_for_non_admins(client, path, body):
    assert client.post(path, json=body, headers=hdr("someone@example.com")).status_code == 403


def test_tick_order(client, fake_store, ws, monkeypatch):
    fake_store.down = True
    assert client.post("/api/telemetry/tick", headers=hdr(ADMIN)).status_code == 503
    fake_store.down = False
    assert client.post("/api/telemetry/tick", headers=hdr(DEV)).status_code == 403
    r = client.post("/api/telemetry/tick", headers=hdr(ADMIN))
    assert r.status_code == 503 and r.json()["code"] == "job_not_configured"
    monkeypatch.setenv("MDT_STREAM_JOB_ID", "102")
    r = client.post("/api/telemetry/tick", headers=hdr(ADMIN))
    assert r.status_code == 202 and r.json()["run_id"] == 9001 and ws.jobs.calls == [(102, None)]
    assert r.json()["run_page_url"] == "https://workspace.example/jobs/102/runs/9001"
    assert fake_store.audit_rows[-1]["action"] == "telemetry.tick"


def test_job_403_is_a_403_not_an_outage(client, ws, monkeypatch):
    monkeypatch.setenv("MDT_STREAM_JOB_ID", "102")
    ws.jobs.raise_on_run = PermissionDenied("no CAN_MANAGE_RUN")
    r = client.post("/api/telemetry/tick", headers=hdr(ADMIN))
    assert r.status_code == 403 and r.json()["code"] == "job_permission"
    ws.jobs.raise_on_run = NotFound("job gone")
    r = client.post("/api/telemetry/tick", headers=hdr(ADMIN))
    assert r.status_code == 503 and r.json()["code"] == "job_not_found"


# ── alert triage ─────────────────────────────────────────────────────────────────────────────────────────────
def test_triage_rules(client, fake_store):
    assert client.post("/api/telemetry/alerts/zzz/triage", json={"decision": "ACKNOWLEDGE"}).status_code == 404
    assert client.post("/api/telemetry/alerts/a1/triage", json={"decision": "DISMISS_FALSE_POSITIVE"}).status_code == 400
    r = client.post("/api/telemetry/alerts/a1/triage", json={"decision": "ACKNOWLEDGE", "note": "looking"})
    assert r.status_code == 201 and r.json()["triage_state"] == "ACKNOWLEDGED"
    r = client.post("/api/telemetry/alerts/a1/triage", json={"decision": "ACKNOWLEDGE"})
    assert r.status_code == 409 and r.json()["code"] == "duplicate_decision"
    r = client.post("/api/telemetry/alerts/a1/triage", json={"decision": "ESCALATE_COMPLAINT", "note": "QMS intake"})
    assert r.status_code == 201 and "never written" in r.json()["note"]
    r = client.post("/api/telemetry/alerts/a1/triage", json={"decision": "DISMISS_FALSE_POSITIVE", "note": "x"})
    assert r.status_code == 409 and r.json()["code"] == "alert_closed" and r.json()["existing"]["decision"] == \
        "ESCALATE_COMPLAINT"
    assert [a["action"] for a in fake_store.audit_rows] == ["alert.triage.acknowledge", "alert.triage.escalate_complaint"]
    assert fake_store.audit_rows[0]["actor"] == DEV and fake_store.locks == ["triage:zzz"] + ["triage:a1"] * 4


def test_triage_shows_in_the_live_feed(client, live):
    client.post("/api/telemetry/alerts/a1/triage", json={"decision": "DISMISS_FALSE_POSITIVE", "note": "sensor swap"})
    body = client.get("/api/telemetry/alerts?status=open").json()
    assert body["source"] == "lakebase" and "a1" not in [a["alert_id"] for a in body["data"]["alerts"]]
    allrows = client.get("/api/telemetry/alerts?status=all").json()["data"]["alerts"]
    a1 = next(a for a in allrows if a["alert_id"] == "a1")
    assert a1["triage_state"] == "DISMISSED" and a1["triage_actor"] == DEV and a1["triage_note"] == "sensor swap"


# ── investigations + e-signatures ────────────────────────────────────────────────────────────────────────────
def test_create_snapshots_the_scope(client, fake_store):
    inv = create_inv(client)
    assert inv["status"] == "DRAFT" and inv["trigger_lot_ids"] == ["CL-24117"] and inv["created_by"] == DEV
    assert inv["scope_hash"] == recall.scope_hash(S1_SERIALS)
    assert inv["scope"]["units"] == 9 and inv["scope"]["source"] == "snapshot"
    assert sorted(d["serial_number"] for d in fake_store.devices) == sorted(S1_SERIALS)
    assert fake_store.audit_rows[-1]["action"] == "recall.investigation.create"
    listed = client.get("/api/recall/investigations").json()
    assert listed["source"] == "lakebase" and listed["data"][0]["devices"] == 9


def test_create_rejects_an_empty_scope(client):
    r = client.post("/api/recall/investigations", json={"title": "Nothing", "trigger_lot_ids": ["NOT-A-LOT"],
                                                        "hazard_class": "CLASS_III"})
    assert r.status_code == 400 and r.json()["code"] == "empty_scope"


def test_self_approval_is_a_409_two_person_rule(client):
    inv = create_inv(client, who=DEV)
    r = sign(client, inv["investigation_id"], DEV, scope_hash=inv["scope_hash"])
    assert r.status_code == 409 and r.json()["code"] == "two_person_rule"


def test_waiver_needs_an_admin_and_is_recorded(client, fake_store):
    inv = create_inv(client, who=DEV)
    r = sign(client, inv["investigation_id"], DEV, scope_hash=inv["scope_hash"], waive_two_person=True)
    assert r.status_code == 403 and r.json()["code"] == "waiver_requires_admin"
    inv2 = create_inv(client, who=ADMIN)
    r = sign(client, inv2["investigation_id"], ADMIN, scope_hash=inv2["scope_hash"], waive_two_person=True)
    assert r.status_code == 201, r.text
    assert r.json()["signature"]["two_person_rule"] == "WAIVED_DEMO" and r.json()["investigation"]["status"] == "APPROVED"


def test_approval_by_a_second_person(client, fake_store):
    inv = create_inv(client, who=DEV)
    r = sign(client, inv["investigation_id"], OTHER, meaning="REVIEWED", scope_hash=inv["scope_hash"])
    assert r.status_code == 201 and r.json()["investigation"]["status"] == "IN_REVIEW"
    r = sign(client, inv["investigation_id"], QA, scope_hash=inv["scope_hash"])
    assert r.status_code == 201 and r.json()["replayed"] is False
    sig = r.json()["signature"]
    assert sig["signer"] == QA and sig["meaning"] == "APPROVED" and sig["two_person_rule"] == "MET"
    assert sig["scope_hash"] == inv["scope_hash"] and sig["signed_at"].endswith("Z") and len(sig["seal"]) == 64
    assert r.json()["investigation"]["status"] == "APPROVED"
    audit = fake_store.audit_rows[-1]
    assert audit["action"] == "recall.signature.approved" and audit["detail"]["seal"] == sig["seal"]
    detail = client.get(f"/api/recall/investigations/{inv['investigation_id']}").json()["data"]
    assert [s["meaning"] for s in detail["signatures"]] == ["REVIEWED", "APPROVED"]
    assert all(s["seal_verified"] is True for s in detail["signatures"])
    assert detail["drift"] == {"checked": True, "source": "snapshot", "current_scope_hash": inv["scope_hash"],
                               "current_units": 9, "drifted": False}


def test_replay_returns_the_recorded_approval(client, fake_store):
    inv = create_inv(client, who=DEV)
    first = sign(client, inv["investigation_id"], QA, scope_hash=inv["scope_hash"])
    again = sign(client, inv["investigation_id"], QA, scope_hash=inv["scope_hash"])
    assert first.status_code == 201 and again.status_code == 200 and again.json()["replayed"] is True
    assert again.json()["signature"]["signature_id"] == first.json()["signature"]["signature_id"]
    assert len([s for s in fake_store.sigs if s["meaning"] == "APPROVED"]) == 1
    other = sign(client, inv["investigation_id"], OTHER, scope_hash=inv["scope_hash"])
    assert other.status_code == 409 and other.json()["code"] == "already_approved"
    closed = sign(client, inv["investigation_id"], OTHER, meaning="REVIEWED", scope_hash=inv["scope_hash"])
    assert closed.status_code == 409 and closed.json()["code"] == "investigation_closed"


def test_a_concurrent_second_approval_hits_the_unique_index(client, fake_store, monkeypatch):
    inv = create_inv(client, who=DEV)
    assert sign(client, inv["investigation_id"], QA, scope_hash=inv["scope_hash"]).status_code == 201
    from app_fakes import _Tx

    monkeypatch.setattr(_Tx, "approval", lambda self, iid: None)        # the race: the pre-check saw no approval
    fake_store.investigations[store.parse_uuid(inv["investigation_id"])]["status"] = "IN_REVIEW"
    r = sign(client, inv["investigation_id"], OTHER, scope_hash=inv["scope_hash"])
    assert r.status_code == 409 and r.json()["code"] == "already_approved"


def test_stale_scope_is_a_409(client, fake_store):
    inv = create_inv(client, who=DEV)
    r = sign(client, inv["investigation_id"], QA, scope_hash="0" * 64)
    assert r.status_code == 409 and r.json()["code"] == "stale_scope"
    assert r.json()["current_scope_hash"] == inv["scope_hash"]


def test_rescope_changes_the_hash_and_invalidates_reviews(client, fake_store):
    inv = create_inv(client, who=DEV)
    iid = store.parse_uuid(inv["investigation_id"])
    sign(client, inv["investigation_id"], OTHER, meaning="REVIEWED", scope_hash=inv["scope_hash"])
    old_hash = inv["scope_hash"]
    fake_store.investigations[iid]["trigger_lot_ids"] = "CL-24117,TI-5531"          # a lot was added
    r = client.post(f"/api/recall/investigations/{inv['investigation_id']}/rescope", json={"reason": "added TI-5531"})
    assert r.status_code == 200 and r.json()["changed"] is True and r.json()["devices"] == 12
    new = r.json()["investigation"]
    assert new["status"] == "DRAFT" and new["scope_hash"] != old_hash
    stale = sign(client, inv["investigation_id"], QA, scope_hash=old_hash)
    assert stale.status_code == 409 and stale.json()["code"] == "stale_scope"
    assert sign(client, inv["investigation_id"], QA, scope_hash=new["scope_hash"]).status_code == 201


def test_signature_validation_and_identity(client, monkeypatch):
    inv = create_inv(client, who=DEV)
    iid, h = inv["investigation_id"], inv["scope_hash"]
    base = {"meaning": "APPROVED", "reason": "ok fine", "confirm_email": QA, "scope_hash": h}
    for bad in ({**base, "meaning": "LIKED"}, {**base, "reason": ""}, {**base, "confirm_email": ""},
                {**base, "scope_hash": "abc"}, {**base, "waive_two_person": "yes"}):
        assert client.post(f"/api/recall/investigations/{iid}/sign", json=bad, headers=hdr(QA)).status_code == 400
    r = sign(client, iid, QA, scope_hash=h, confirm=OTHER)
    assert r.status_code == 403 and r.json()["code"] == "signature_identity_mismatch"
    assert client.post(f"/api/recall/investigations/{UUID0}/sign", json=base, headers=hdr(QA)).status_code == 404
    monkeypatch.delenv("MDT_ACTION_SIGNING_KEY")
    r = sign(client, iid, QA, scope_hash=h)
    assert r.status_code == 503 and r.json()["code"] == "signing_key_missing"


def test_seal_detects_a_tampered_signature(client, fake_store):
    inv = create_inv(client, who=DEV)
    sign(client, inv["investigation_id"], QA, scope_hash=inv["scope_hash"])
    fake_store.sigs[0]["reason"] = "edited later in the database"
    detail = client.get(f"/api/recall/investigations/{inv['investigation_id']}").json()["data"]
    assert detail["signatures"][0]["seal_verified"] is False


def test_notifications_csv_is_customer_level_and_masked(client, fake_store):
    inv = create_inv(client, who=DEV)
    r = client.get(f"/api/recall/investigations/{inv['investigation_id']}/notifications.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("investigation_id,customer_id,customer_name") and len(lines) == 1 + 5
    assert all(",[masked],[masked],[masked]," in ln for ln in lines[1:])
    assert "Northfield General Hospital" in r.text
    assert fake_store.audit_rows[-1]["action"] == "recall.notifications.export"


def test_manifest_seal_is_deterministic():
    sig = {"signature_id": UUID0, "investigation_id": UUID0, "signer": QA, "meaning": "APPROVED", "reason": "r",
           "scope_hash": "a" * 64, "two_person_rule": "MET",
           "signed_at": store.utcnow().replace(microsecond=123456)}
    assert investigations.seal(sig, "k") == investigations.seal(dict(sig), "k") != investigations.seal(sig, "k2")


# ── GDPR ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_gdpr_create_and_apply(client, fake_store, ws, monkeypatch):
    body = {"subject_type": "CONTACT", "subject_id": "003DEMOERASE0001", "request_type": "ERASURE",
            "reason": "Art. 17 request via DPO"}
    r = client.post("/api/governance/gdpr-requests", json=body, headers=hdr(ADMIN))
    assert r.status_code == 201 and r.json()["request"]["status"] == "REQUESTED"
    rid = r.json()["request"]["request_id"]
    dup = client.post("/api/governance/gdpr-requests", json=body, headers=hdr(ADMIN))
    assert dup.status_code == 409 and dup.json()["code"] == "request_open" and dup.json()["existing"]["request_id"] == rid
    r = client.post(f"/api/governance/gdpr-requests/{rid}/apply", json={}, headers=hdr(ADMIN))
    assert r.status_code == 503 and r.json()["code"] == "job_not_configured"
    monkeypatch.setenv("MDT_GDPR_JOB_ID", "104")
    assert client.post(f"/api/governance/gdpr-requests/{rid}/apply", json={}, headers=hdr(DEV)).status_code == 403
    ws.jobs.raise_on_run = PermissionDenied("nope")
    r = client.post(f"/api/governance/gdpr-requests/{rid}/apply", json={}, headers=hdr(ADMIN))
    assert r.status_code == 403 and r.json()["code"] == "job_permission"
    assert fake_store.gdpr[store.parse_uuid(rid)]["status"] == "REQUESTED"          # rolled back
    ws.jobs.raise_on_run = None
    r = client.post(f"/api/governance/gdpr-requests/{rid}/apply", json={}, headers=hdr(ADMIN))
    assert r.status_code == 202, r.text
    assert r.json()["request"]["status"] == "APPLYING" and r.json()["request"]["job_run_id"] == 9001
    assert r.json()["run"]["run_id"] == 9001 and ws.jobs.calls == [(104, {"request_id": rid})]
    again = client.post(f"/api/governance/gdpr-requests/{rid}/apply", json={}, headers=hdr(ADMIN))
    assert again.status_code == 409 and again.json()["code"] == "not_requested"
    listed = client.get("/api/governance/gdpr-requests").json()
    assert listed["source"] == "lakebase" and listed["data"][0]["run"]["run_id"] == 9001
    assert [a["action"] for a in fake_store.audit_rows] == ["gdpr.request.create", "gdpr.request.apply"]
    assert client.post(f"/api/governance/gdpr-requests/{UUID0}/apply", headers=hdr(ADMIN)).status_code == 404


# ── admins ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_admin_rules(client, fake_store):
    assert client.post("/api/admins", json={"email": QA, "reason": "QA"}, headers=hdr(DEV)).status_code == 403
    assert client.post("/api/admins", json={"email": QA}, headers=hdr(ADMIN)).status_code == 400
    r = client.post("/api/admins", json={"email": QA, "reason": "QA lead"}, headers=hdr(ADMIN))
    assert r.status_code == 201
    assert client.post("/api/admins", json={"email": QA, "reason": "again"}, headers=hdr(ADMIN)).status_code == 409
    me = client.get("/api/me", headers=hdr(QA)).json()
    assert me["is_admin"] is True and me["admin_source"] == "delegated"
    r = client.delete(f"/api/admins/{ADMIN}?reason=x", headers=hdr(QA))
    assert r.status_code == 409 and "bootstrap" in r.json()["detail"]
    assert client.delete(f"/api/admins/{QA}", headers=hdr(ADMIN)).status_code == 400        # reason required
    assert client.delete(f"/api/admins/{QA}?reason=rotation", headers=hdr(ADMIN)).status_code == 200
    assert client.get("/api/me", headers=hdr(QA)).json()["is_admin"] is False
    assert [a["action"] for a in fake_store.audit_rows] == ["admin.grant", "admin.revoke"]
    listing = client.get("/api/admins", headers=hdr(ADMIN)).json()["data"]
    assert listing["admins"][0] == {"email": ADMIN, "source": "bootstrap", "revocable": False,
                                    "granted_by": "deployment (MDT_PLATFORM_ADMINS)", "granted_at": None,
                                    "reason": "Deployer / platform admin"}


def test_last_admin_guard(client, fake_store, monkeypatch):
    monkeypatch.setenv("MDT_PLATFORM_ADMINS", "none")
    fake_store.admins[QA] = {"email": QA, "granted_by": "x", "granted_at": fake_store.now(), "reason": "r",
                             "revoked_by": None, "revoked_at": None, "revoke_reason": None}
    r = client.delete(f"/api/admins/{QA}?reason=leaving", headers=hdr(QA))
    assert r.status_code == 409 and "last admin" in r.json()["detail"]


def test_reset_demo_clears_demo_records_keeps_admins_and_audit(client, fake_store):
    client.post("/api/admins", json={"email": QA, "reason": "QA lead"}, headers=hdr(ADMIN))
    client.post("/api/telemetry/alerts/a1/triage", json={"decision": "ACKNOWLEDGE"})
    create_inv(client)
    client.post("/api/governance/gdpr-requests", json={"subject_id": "003DEMOERASE0001", "reason": "Art. 17"},
                headers=hdr(ADMIN))
    assert client.post("/api/admin/reset-demo", json={}, headers=hdr(ADMIN)).status_code == 400
    r = client.post("/api/admin/reset-demo", json={"reason": "next demo"}, headers=hdr(ADMIN))
    assert r.status_code == 200
    assert r.json()["deleted"] == {"recall_signature": 0, "recall_investigation_device": 9, "recall_investigation": 1,
                                   "alert_triage": 1, "gdpr_request": 1}
    assert QA in fake_store.admins and fake_store.audit_rows[-1]["action"] == "admin.reset_demo"
    assert not fake_store.investigations and not fake_store.triage and not fake_store.gdpr


def test_directory_search(client, ws):
    from types import SimpleNamespace

    seen = {}

    def users_list(**kw):
        seen.update(kw)
        return iter([SimpleNamespace(user_name="Plant.Planner@example.com", display_name="Plant Planner", active=True),
                     SimpleNamespace(user_name="gone@example.com", display_name="Gone", active=False)])
    ws.users = SimpleNamespace(list=users_list)
    body = client.get('/api/directory/workspace-users?q=pl"an\\', headers=hdr(ADMIN)).json()["data"]
    assert body["users"] == [{"email": "plant.planner@example.com", "display_name": "Plant Planner"}]
    assert seen["filter"] == 'userName co "plan" or displayName co "plan"' and seen["count"] == 20
    ws.users = SimpleNamespace(list=lambda **kw: (_ for _ in ()).throw(PermissionDenied("no scim")))
    body = client.get("/api/directory/workspace-users?q=plan", headers=hdr(ADMIN)).json()["data"]
    assert body["users"] == [] and "may not list" in body["reason"]
