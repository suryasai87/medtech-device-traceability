"""Lot Genealogy (CONTRACT §10): search lots and the up/downstream graph of one lot.

The graph is two hot statements over the serving copies (or the gold tables on the warehouse):

1. nodes — ``lot_closure`` rows with ``upstream_lot_id = :lot`` (downstream side, depth ≥ 0) ∪ rows with
   ``downstream_lot_id = :lot AND depth > 0`` (upstream side, depth negated) ``JOIN lot_summary``;
2. edges — ``genealogy_edges`` whose assembly lot is a node (component end checked too).

The snapshot tier answers with the same logic in Python. A graph is capped at ``MAX_NODES`` (closest lots first).
"""
from __future__ import annotations

import re
from typing import Any

from mdt.core import tiers
from mdt.core.envelope import unique_notes, worst_source
from mdt.core.errors import BadRequest, NotFound

MAX_NODES = 250
SEARCH_LIMIT = 20
_LOT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,63}$")
SEARCH_COLS = ("lot_id", "material_id", "material_desc", "material_type", "product_code", "supplier_name",
               "batch_status", "coa_status")


def check_lot(lot_id: Any) -> str:
    s = str(lot_id or "").strip().upper()
    if not _LOT.match(s):
        raise BadRequest("lot_id must be a lot id such as CL-24117 or FL-IP400-26-0141")
    return s


def search(q: Any) -> tuple[list[dict[str, Any]], str, list[str]]:
    s = str(q or "").strip().upper()
    if len(s) < 2 or len(s) > 64:
        raise BadRequest("q must have 2–64 characters")
    rows, src, notes = tiers.read_dataset("lot_summary")
    hits = [r for r in rows if s in str(r.get("lot_id") or "").upper()
            or s in str(r.get("material_desc") or "").upper() or s == str(r.get("material_id") or "").upper()]
    hits.sort(key=lambda r: (not str(r.get("lot_id") or "").upper().startswith(s), str(r.get("lot_id"))))
    return [{c: r.get(c) for c in SEARCH_COLS} for r in hits[:SEARCH_LIMIT]], src, notes


def _summary_cols() -> list[str]:
    return [c for c in tiers.columns("lot_summary") if c != "depth"]


def _nodes_hot(lot: str, direction: str) -> tiers.HotQuery:
    def sql(q: tiers.Sql) -> str:
        cols = ", ".join(f"s.{c}" for c in _summary_cols())
        parts = []
        if direction in ("down", "both"):
            parts.append(f"SELECT c.downstream_lot_id AS node_lot_id, c.depth AS node_depth FROM {q.t('lot_closure')} c "
                         f"WHERE c.upstream_lot_id = {q.p(lot)}")
        else:
            parts.append(f"SELECT c.downstream_lot_id AS node_lot_id, c.depth AS node_depth FROM {q.t('lot_closure')} c "
                         f"WHERE c.upstream_lot_id = {q.p(lot)} AND c.depth = 0")
        if direction in ("up", "both"):
            parts.append(f"SELECT c.upstream_lot_id AS node_lot_id, 0 - c.depth AS node_depth FROM {q.t('lot_closure')} c "
                         f"WHERE c.downstream_lot_id = {q.p(lot)} AND c.depth > 0")
        return (f"WITH n AS ({' UNION ALL '.join(parts)}) SELECT {cols}, n.node_depth FROM n "
                f"JOIN {q.t('lot_summary')} s ON s.lot_id = n.node_lot_id ORDER BY n.node_depth, s.lot_id")

    def python(read: Any) -> list[dict[str, Any]]:
        pairs: list[tuple[str, int]] = []
        for c in read("lot_closure", {"upstream_lot_id": lot}):
            if direction in ("down", "both") or int(c.get("depth") or 0) == 0:
                pairs.append((c["downstream_lot_id"], int(c.get("depth") or 0)))
        if direction in ("up", "both"):
            for c in read("lot_closure", {"downstream_lot_id": lot}):
                if int(c.get("depth") or 0) > 0:
                    pairs.append((c["upstream_lot_id"], -int(c.get("depth") or 0)))
        summaries = {s["lot_id"]: s for s in read("lot_summary", None)}
        cols = _summary_cols()
        out = [{**{k: summaries[lid].get(k) for k in cols}, "node_depth": d} for lid, d in pairs if lid in summaries]
        return sorted(out, key=lambda r: (r["node_depth"], str(r["lot_id"])))

    return tiers.HotQuery("genealogy_nodes", ("lot_closure", "lot_summary"), sql=sql, python=python,
                          types={"node_depth": "INT"})


def _edges_hot(ids: list[str]) -> tiers.HotQuery:
    def sql(q: tiers.Sql) -> str:
        return (f"SELECT e.component_lot_id, e.assembly_lot_id, e.qty_consumed, e.consumed_date "
                f"FROM {q.t('genealogy_edges')} e WHERE {q.isin('e.assembly_lot_id', ids)} "
                "ORDER BY e.assembly_lot_id, e.component_lot_id")

    def python(read: Any) -> list[dict[str, Any]]:
        want = set(ids)
        rows = [e for e in read("genealogy_edges", None) if e.get("assembly_lot_id") in want]
        return sorted(({k: e.get(k) for k in ("component_lot_id", "assembly_lot_id", "qty_consumed", "consumed_date")}
                       for e in rows), key=lambda e: (str(e["assembly_lot_id"]), str(e["component_lot_id"])))

    return tiers.HotQuery("genealogy_edges", ("genealogy_edges",), sql=sql, python=python)


def graph(lot_id: Any, direction: Any = "both") -> tuple[dict[str, Any], str, list[str]]:
    lot = check_lot(lot_id)
    d = str(direction or "both").strip().lower()
    if d not in ("both", "up", "down"):
        raise BadRequest("direction must be both, up or down")
    rows, src, notes, ms1 = tiers.run_hot(_nodes_hot(lot, d))
    best: dict[str, dict[str, Any]] = {}
    for r in rows:
        lid = r.get("lot_id")
        if lid not in best or abs(r["node_depth"]) < abs(best[lid]["node_depth"]):
            best[lid] = r
    if lot not in best:
        raise NotFound(f"no lot {lot!r} in the genealogy" + (f" ({'; '.join(notes)})" if notes else ""))
    nodes = sorted(best.values(), key=lambda r: (abs(r["node_depth"]), r["node_depth"], str(r["lot_id"])))
    extra: list[str] = []
    if len(nodes) > MAX_NODES:
        extra.append(f"Graph capped at the {MAX_NODES} closest lots of {len(nodes)}")
        nodes = nodes[:MAX_NODES]
    ids = [str(n["lot_id"]) for n in nodes]
    erows, esrc, enotes, ms2 = tiers.run_hot(_edges_hot(ids))
    idset = set(ids)
    edges = [{"from": e["component_lot_id"], "to": e["assembly_lot_id"], "qty": e.get("qty_consumed"),
              "consumed_date": e.get("consumed_date")}
             for e in erows if e.get("component_lot_id") in idset and e.get("assembly_lot_id") in idset]
    out_nodes = [{**{k: v for k, v in n.items() if k != "node_depth"}, "depth": n["node_depth"]} for n in nodes]
    payload = {"lot": next(n for n in out_nodes if n["lot_id"] == lot), "direction": d, "nodes": out_nodes,
               "edges": edges, "counts": {"upstream": sum(1 for n in out_nodes if n["depth"] < 0),
                                          "downstream": sum(1 for n in out_nodes if n["depth"] > 0),
                                          "finished_lots": sum(1 for n in out_nodes
                                                               if n.get("material_type") == "FERT")},
               "ms": round(ms1 + ms2, 2)}
    return payload, worst_source([src, esrc]), unique_notes([*notes, *enotes, *extra])
