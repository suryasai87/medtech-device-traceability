"""Recall investigations + e-signatures (CONTRACT §8, §10) — the app's own governed records in Lakebase.

* **create** — the scope is computed by the recall simulator (best tier) and SNAPSHOTTED: every device goes to
  ``recall_investigation_device``, the counts to ``scope`` (jsonb, incl. the tier it came from) and
  ``scope_hash`` = sha256 of the sorted serial list. Status ``DRAFT``.
* **rescope** — recompute the scope from current data (status back to ``DRAFT``; earlier reviews no longer match the
  new hash). Refused (409) once the investigation is ``APPROVED`` / ``REJECTED``.
* **sign** — the 21 CFR Part 11 signature manifestation (§11.50): signer (re-typed own email = identification, the
  session is the authentication), UTC timestamp, meaning (``REVIEWED`` / ``APPROVED`` / ``REJECTED``) and reason.
  Rules, in order: 400 validation → 503 store / signing key → 403 not signed in, email mismatch, waiver without admin →
  404 → replay (same signer + same scope hash re-sending an approval returns the recorded signature) → 409 closed →
  409 ``stale_scope`` (the hash the signer reviewed ≠ the investigation's current one) → 409 ``two_person_rule``
  (approver = creator) unless an admin sends ``waive_two_person: true`` (recorded ``WAIVED_DEMO``). Approval moves
  the investigation to ``APPROVED`` in the same transaction; the partial UNIQUE index makes a concurrent second
  approval impossible. Each manifest is sealed with HMAC-SHA256 (``MDT_ACTION_SIGNING_KEY``) and the seal is written
  to the audit row, so a later edit of the signature row is detectable (record/signature linking, §11.70).

Nothing here is written to the QMS: an approved investigation is the app's decision record, not a QMS recall.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import hmac
import io
import json
import re
from typing import Any

from mdt.core import admins, recall, store, tiers
from mdt.core.config import settings
from mdt.core.envelope import clean
from mdt.core.errors import BadRequest, Conflict, Forbidden, NotFound, Unavailable
from mdt.core.identity import Actor, require_signed_in

HAZARD_CLASSES = ("CLASS_I", "CLASS_II", "CLASS_III")
MEANINGS = ("REVIEWED", "APPROVED", "REJECTED")
STATUS_AFTER = {"REVIEWED": "IN_REVIEW", "APPROVED": "APPROVED", "REJECTED": "REJECTED"}
CLOSED = ("APPROVED", "REJECTED")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MASKED = "[masked]"


def _text(body: dict[str, Any], key: str, *, required: bool, lo: int = 1, hi: int = 2000) -> str | None:
    v = body.get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise BadRequest(f"{key} is required")
        return None
    if not isinstance(v, str):
        raise BadRequest(f"{key} must be a string")
    v = v.strip()
    if len(v) < lo or len(v) > hi:
        raise BadRequest(f"{key} must have {lo}–{hi} characters")
    return v


def scope_json(payload: dict[str, Any], source: str, notes: list[str]) -> dict[str, Any]:
    keep = ("trigger_lots", "finished_lots", "units", "by_status", "by_country", "by_product", "customers",
            "countries", "patients", "complaints", "scope_hash")
    return clean({**{k: payload.get(k) for k in keep}, "source": source, "as_of": tiers.as_of(source),
                  "computed_at": store.utcnow(), "notes": notes[:5]})


def _devices(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{c: r.get(c) for c in store.DEVICE_COLS[1:]} for r in rows]


def _scope(lots: list[str]) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    payload, every, source, notes = recall.compute(lots)
    if not every:
        raise BadRequest("the trigger lots reach no serialized devices — nothing to investigate", code="empty_scope")
    return scope_json(payload, source, notes), _devices(every), payload["scope_hash"]


def view(inv: dict[str, Any] | None) -> dict[str, Any] | None:
    if inv is None:
        return None
    out = dict(inv)
    out["trigger_lot_ids"] = [x for x in str(out.get("trigger_lot_ids") or "").split(",") if x]
    if isinstance(out.get("scope"), str):
        try:
            out["scope"] = json.loads(out["scope"])
        except ValueError:
            pass
    return clean(out)


def create(a: Actor, body: dict[str, Any]) -> dict[str, Any]:
    title = _text(body, "title", required=True, lo=3, hi=200)
    lots = recall.check_lots(body.get("trigger_lot_ids"))
    hazard = str(body.get("hazard_class") or "").strip().upper()
    if hazard not in HAZARD_CLASSES:
        raise BadRequest(f"hazard_class must be one of {', '.join(HAZARD_CLASSES)}")
    rationale = _text(body, "rationale", required=False, hi=4000)
    s = store.get()
    s.require()
    require_signed_in(a)
    scope, devices, h = _scope(lots)
    iid = store.new_id()
    now = store.utcnow()
    with s.transaction() as tx:
        inv = tx.insert_investigation({"investigation_id": iid, "title": title, "trigger_lot_ids": ",".join(lots),
                                       "hazard_class": hazard, "rationale": rationale, "status": "DRAFT",
                                       "scope": scope, "scope_hash": h, "created_by": a.email, "created_at": now,
                                       "updated_at": now, "version": 1})
        n = tx.insert_devices(iid, devices)
        tx.audit(a.email, "recall.investigation.create", str(iid),
                 {"title": title, "trigger_lot_ids": lots, "hazard_class": hazard, "units": n, "scope_hash": h,
                  "scope_source": scope["source"]})
    return {"investigation": view(inv), "devices": n}


def rescope(a: Actor, investigation_id: Any, body: dict[str, Any]) -> dict[str, Any]:
    iid = store.parse_uuid(investigation_id, "investigation id")
    reason = _text(body, "reason", required=True)
    s = store.get()
    s.require()
    require_signed_in(a)
    current = s.get_investigation(iid)
    if current is None:
        raise NotFound(f"no investigation {iid}")
    lots = recall.check_lots(view(current)["trigger_lot_ids"])
    scope, devices, h = _scope(lots)
    with s.transaction() as tx:
        inv = tx.investigation(iid, for_update=True)
        if inv is None:
            raise NotFound(f"no investigation {iid}")
        if inv["status"] in CLOSED:
            raise Conflict(f"investigation is {inv['status']} — its scope is final", code="investigation_closed")
        tx.delete_devices(iid)
        n = tx.insert_devices(iid, devices)
        out = tx.update_investigation(iid, {"scope": scope, "scope_hash": h, "status": "DRAFT"})
        tx.audit(a.email, "recall.investigation.rescope", str(iid),
                 {"reason": reason, "old_scope_hash": inv["scope_hash"], "scope_hash": h, "units": n,
                  "changed": inv["scope_hash"] != h})
    return {"investigation": view(out), "devices": n, "changed": inv["scope_hash"] != h}


# ── e-signature ──────────────────────────────────────────────────────────────────────────────────────────────
def manifest(sig: dict[str, Any]) -> dict[str, Any]:
    """The signed fields, canonical (UTC microsecond timestamp)."""
    ts = sig.get("signed_at")
    ts_s = clean(ts.astimezone(dt.timezone.utc)) if isinstance(ts, dt.datetime) else str(ts)
    return {"signature_id": str(sig.get("signature_id")), "investigation_id": str(sig.get("investigation_id")),
            "signer": sig.get("signer"), "meaning": sig.get("meaning"), "reason": sig.get("reason"),
            "scope_hash": sig.get("scope_hash"), "two_person_rule": sig.get("two_person_rule"), "signed_at": ts_s}


def seal(sig: dict[str, Any], key: str) -> str:
    msg = json.dumps(manifest(sig), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(key.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def sign(a: Actor, investigation_id: Any, body: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """→ ``(result, replayed)``."""
    iid = store.parse_uuid(investigation_id, "investigation id")
    meaning = str(body.get("meaning") or "").strip().upper()
    if meaning not in MEANINGS:
        raise BadRequest(f"meaning must be one of {', '.join(MEANINGS)}")
    reason = _text(body, "reason", required=True, lo=3)
    confirm = str(body.get("confirm_email") or "").strip().lower()
    if not confirm or not _EMAIL.match(confirm):
        raise BadRequest("confirm_email is required: type your own email address to sign")
    h = str(body.get("scope_hash") or "").strip().lower()
    if not _HASH.match(h):
        raise BadRequest("scope_hash is required: the sha256 of the scope you reviewed")
    waive = body.get("waive_two_person", False)
    if not isinstance(waive, bool):
        raise BadRequest("waive_two_person must be true or false")
    s = store.get()
    s.require()
    key = settings.action_signing_key
    if not key:
        raise Unavailable("e-signatures are disabled: the signing key (MDT_ACTION_SIGNING_KEY, secret "
                          "action-signing-key) is not configured", code="signing_key_missing")
    require_signed_in(a)
    if confirm != a.email:
        raise Forbidden("The email you typed does not match your signed-in identity — the signature was not "
                        "recorded.", code="signature_identity_mismatch")
    is_admin = admins.is_admin(a.email)
    if waive and not is_admin:
        raise Forbidden("Only an app admin can waive the two-person rule.", code="waiver_requires_admin")
    with s.transaction() as tx:
        inv = tx.investigation(iid, for_update=True)
        if inv is None:
            raise NotFound(f"no investigation {iid}")
        if meaning == "APPROVED":
            existing = tx.approval(iid)
            if existing:
                if existing.get("signer") == a.email and existing.get("scope_hash") == h:
                    return {"signature": clean({**existing, "seal": seal(existing, key)}),
                            "investigation": view(inv)}, True
                raise Conflict("investigation is already approved", code="already_approved", existing=clean(existing))
        if inv["status"] in CLOSED:
            raise Conflict(f"investigation is {inv['status']} — no further signatures", code="investigation_closed")
        if h != inv["scope_hash"]:
            raise Conflict("The scope changed since you reviewed it — reload the investigation and review the current "
                           "scope before signing.", code="stale_scope", current_scope_hash=inv["scope_hash"])
        creator = str(inv.get("created_by") or "").lower()
        if meaning == "APPROVED":
            if a.email == creator:
                if not waive:
                    raise Conflict("Two-person rule: the creator of an investigation cannot approve it — another "
                                   "person must sign the approval.", code="two_person_rule")
                rule = "WAIVED_DEMO"
            else:
                rule = "MET"
        else:
            rule = "MET" if a.email != creator else None
        row = {"signature_id": store.new_id(), "investigation_id": iid, "signer": a.email, "meaning": meaning,
               "reason": reason, "scope_hash": h, "two_person_rule": rule, "signed_at": store.utcnow()}
        try:
            sig = tx.insert_signature(row)
        except store.DuplicateApproval as dup:
            ex = dup.existing or {}
            if ex.get("signer") == a.email and ex.get("scope_hash") == h:
                return {"signature": clean({**ex, "seal": seal(ex, key)}), "investigation": view(inv)}, True
            raise Conflict("investigation is already approved", code="already_approved", existing=clean(ex)) from None
        status = STATUS_AFTER[meaning]
        if meaning == "REVIEWED" and inv["status"] == "IN_REVIEW":
            status = "IN_REVIEW"
        updated = tx.update_investigation(iid, {"status": status})
        sealed = seal(sig, key)
        tx.audit(a.email, f"recall.signature.{meaning.lower()}", str(iid),
                 {"signature_id": str(sig["signature_id"]), "meaning": meaning, "reason": reason, "scope_hash": h,
                  "two_person_rule": rule, "status": status, "seal": sealed})
    return {"signature": clean({**sig, "seal": sealed}), "investigation": view(updated)}, False


# ── reads ────────────────────────────────────────────────────────────────────────────────────────────────────
def listing(limit: Any = None) -> tuple[list[dict[str, Any]], str | None]:
    try:
        n = int(limit) if limit not in (None, "") else 100
    except (TypeError, ValueError) as e:
        raise BadRequest("limit must be an integer") from e
    if n < 1 or n > 500:
        raise BadRequest("limit must be between 1 and 500")
    try:
        s = store.get()
        s.require()
        return [view(r) for r in s.list_investigations(n)], None
    except Unavailable as e:
        return [], e.detail


def detail(investigation_id: Any) -> dict[str, Any]:
    """Investigation + signatures (each with its seal check) + devices (≤ 500) + live drift. Store down → 503 is
    turned into a degraded envelope by the router."""
    iid = store.parse_uuid(investigation_id, "investigation id")
    s = store.get()
    s.require()
    inv = s.get_investigation(iid)
    if inv is None:
        raise NotFound(f"no investigation {iid}")
    sigs = s.signatures(iid)
    audits = {str((r.get("detail") or {}).get("signature_id")): (r.get("detail") or {}).get("seal")
              for r in s.list_audit(1000, target=str(iid)) if isinstance(r.get("detail"), dict)}
    key = settings.action_signing_key
    out_sigs = []
    for sg in sigs:
        recorded = audits.get(str(sg.get("signature_id")))
        verified = None if not (key and recorded) else hmac.compare_digest(seal(sg, key), str(recorded))
        out_sigs.append({**clean(sg), "seal": recorded, "seal_verified": verified})
    devices = s.investigation_devices(iid, recall.DEVICE_LIMIT)
    v = view(inv)
    drift: dict[str, Any] = {"checked": False}
    try:
        payload, _, src, notes = recall.compute(v["trigger_lot_ids"])
        drift = {"checked": True, "source": src, "current_scope_hash": payload["scope_hash"],
                 "current_units": payload["units"], "drifted": payload["scope_hash"] != inv["scope_hash"]}
    except BadRequest as e:
        drift = {"checked": False, "reason": e.detail}
    return {"investigation": v, "signatures": out_sigs, "devices": [clean(d) for d in devices],
            "device_count": int((v.get("scope") or {}).get("units") or len(devices)), "drift": drift}


def notifications_csv(a: Actor, investigation_id: Any) -> tuple[str, str]:
    """Customer-level notification list (CSV): units per customer from the investigation's frozen device list;
    customer names from gold ``dim_customer``; contact columns are masked (contacts live in the PII vault, readable
    only by privacy readers — the app never resolves them). → ``(filename, csv text)``."""
    iid = store.parse_uuid(investigation_id, "investigation id")
    s = store.get()
    s.require()
    require_signed_in(a)
    inv = s.get_investigation(iid)
    if inv is None:
        raise NotFound(f"no investigation {iid}")
    devices = s.investigation_devices(iid, None)
    customers, _, _ = tiers.read_dataset("dim_customer")
    by_id = {c.get("customer_id"): c for c in customers}
    acc: dict[Any, dict[str, Any]] = {}
    for d in devices:
        cid = d.get("customer_id") or "(not shipped)"
        r = acc.setdefault(cid, {"units": 0, "status": {}, "lots": set(), "patients": set(),
                                 "country": d.get("country_code")})
        r["units"] += 1
        st = str(d.get("lifecycle_status") or "UNKNOWN")
        r["status"][st] = r["status"].get(st, 0) + 1
        if d.get("finished_lot_id"):
            r["lots"].add(d["finished_lot_id"])
        if d.get("patient_token"):
            r["patients"].add(d["patient_token"])
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["investigation_id", "customer_id", "customer_name", "customer_type", "country_code", "region", "city",
                "units", "units_in_dc", "units_shipped", "units_installed", "units_implanted", "patients",
                "finished_lots", "contact_name", "contact_email", "contact_phone", "scope_hash"])
    for cid, r in sorted(acc.items(), key=lambda kv: (-kv[1]["units"], str(kv[0]))):
        c = by_id.get(cid) or {}
        st = r["status"]
        w.writerow([str(iid), cid, c.get("customer_name") or "", c.get("customer_type") or "",
                    c.get("country_code") or r["country"] or "", c.get("region") or "", c.get("city") or "",
                    r["units"], st.get("IN_DC", 0), st.get("SHIPPED", 0), st.get("INSTALLED", 0),
                    st.get("IMPLANTED", 0), len(r["patients"]), ";".join(sorted(r["lots"])), MASKED, MASKED, MASKED,
                    inv["scope_hash"]])
    s.audit(a.email, "recall.notifications.export", str(iid), {"customers": len(acc), "units": len(devices)})
    return f"recall-notifications-{iid}.csv", buf.getvalue()
