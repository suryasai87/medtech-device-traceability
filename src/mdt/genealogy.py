"""Lot genealogy closure (CONTRACT §6 ``gold_lot_closure``): iterative self-join of the direct edges, max depth 6.

``closure(edges, lots)`` returns one row per (upstream_lot_id, downstream_lot_id) — the shortest path between the
two lots (``depth``, ``path`` 'A>B>C') — plus a depth-0 self row for every lot, decorated with the material,
material type and supplier of the upstream lot and the material, type and product family of the downstream lot.

Inputs (pure PySpark, batch DataFrames):
  edges  assembly_lot_id, component_lot_id                          (component consumed into assembly)
  lots   lot_id, material_id, material_type, supplier_id, product_code
"""
from __future__ import annotations

MAX_DEPTH = 6


def paths(edges, max_depth: int = MAX_DEPTH):
    """(up, down, depth, path) for every path of length 1..max_depth (not deduplicated)."""
    from pyspark.sql import functions as F

    e = edges.select(F.col("component_lot_id").alias("up"), F.col("assembly_lot_id").alias("down")).distinct()
    frontier = e.select("up", "down", F.lit(1).alias("depth"), F.concat_ws(">", "up", "down").alias("path"))
    acc = frontier
    for d in range(2, max_depth + 1):
        frontier = (frontier.alias("f").join(e.alias("e"), F.col("f.down") == F.col("e.up"))
                    .select(F.col("f.up").alias("up"), F.col("e.down").alias("down"), F.lit(d).alias("depth"),
                            F.concat_ws(">", F.col("f.path"), F.col("e.down")).alias("path")))
        acc = acc.unionByName(frontier)
    return acc


def closure(edges, lots, max_depth: int = MAX_DEPTH):
    from pyspark.sql import functions as F

    p = paths(edges, max_depth)
    self_rows = lots.select(F.col("lot_id").alias("up"), F.col("lot_id").alias("down"), F.lit(0).alias("depth"),
                            F.col("lot_id").alias("path"))
    best = (p.unionByName(self_rows).groupBy("up", "down")
            .agg(F.min("depth").alias("depth"),
                 F.min_by("path", F.struct(F.col("depth"), F.col("path"))).alias("path")))
    u = lots.select(F.col("lot_id").alias("up"), F.col("material_id").alias("upstream_material_id"),
                    F.col("material_type").alias("upstream_material_type"),
                    F.col("supplier_id").alias("upstream_supplier_id"))
    d = lots.select(F.col("lot_id").alias("down"), F.col("material_id").alias("downstream_material_id"),
                    F.col("material_type").alias("downstream_material_type"),
                    F.when(F.col("material_type") == "FERT", F.col("product_code")).alias("downstream_product_code"))
    return (best.join(u, "up", "left").join(d, "down", "left")
            .select(F.col("up").alias("upstream_lot_id"), "upstream_material_id", "upstream_material_type",
                    "upstream_supplier_id", F.col("down").alias("downstream_lot_id"), "downstream_material_id",
                    "downstream_material_type", "downstream_product_code",
                    F.col("depth").cast("int").alias("depth"), "path"))
