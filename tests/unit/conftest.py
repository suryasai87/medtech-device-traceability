"""Offline fixtures: a local PySpark session (JDK 17) and one generated synthetic world (no telemetry files)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("JAVA_HOME", "/opt/homebrew/opt/openjdk@17")
os.environ.setdefault("PYSPARK_PYTHON", sys.executable)


@pytest.fixture(scope="session")
def spark():
    from pyspark.sql import SparkSession

    s = (SparkSession.builder.master("local[2]").appName("mdt-unit")
         .config("spark.sql.session.timeZone", "UTC").config("spark.sql.shuffle.partitions", "4")
         .config("spark.ui.enabled", "false").config("spark.sql.ansi.enabled", "false").getOrCreate())
    yield s
    s.stop()


@pytest.fixture(scope="session")
def world():
    from synthetic import generate

    return generate.build_world(include_telemetry=False)


@pytest.fixture(scope="session")
def contract():
    import json

    return json.loads((ROOT / "app" / "mdt" / "data" / "contract.json").read_text(encoding="utf-8"))
