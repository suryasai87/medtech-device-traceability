"""Every environment variable the app reads, in one place (CONTRACT §1, prefix ``MDT_``).

Values are read at ACCESS time (not import time) so tests and local runs can change them without reloading modules.
Databricks Apps reject empty env values, so optional values accept the literal ``"none"`` as "unset". Nothing here
defaults a workspace host, an id or a person: hosts come from ``DATABRICKS_HOST`` (injected on Apps) or the local CLI
profile, ids from the bundle (``databricks.yml`` → app ``config.env``).

UC naming: the contract (``app/mdt/data/contract.json``) names schemas with the canonical prefix ``mdt_``
(``mdt_gold``); :meth:`Settings.physical_schema` swaps that prefix for ``MDT_SCHEMA_PREFIX`` so another install can use
another prefix without regenerating the contract.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

UNSET = {"", "none", "null", "unset"}
CANONICAL_PREFIX = "mdt_"
LAYER_SCHEMAS = ("bronze", "silver", "gold", "gov")
DEFAULT_TIERS = ("lakebase", "warehouse", "snapshot")
APP_DIR = Path(__file__).resolve().parents[2]          # …/app
PKG_DIR = Path(__file__).resolve().parents[1]          # …/app/mdt
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# name → meaning. A unit test asserts every MDT_* name read anywhere under app/ is listed here.
ENV_VARS: dict[str, str] = {
    "MDT_CATALOG": "Unity Catalog catalog (default main)",
    "MDT_SCHEMA_PREFIX": "prefix of the schemas (default mdt_ → mdt_bronze / mdt_silver / mdt_gold / mdt_gov)",
    "MDT_WAREHOUSE_ID": "SQL warehouse id for the warehouse tier, UC metadata and the policy check ('none' = unset)",
    "MDT_PIPELINE_ID": "SDP medallion pipeline id (Where it runs, pipeline state)",
    "MDT_SETUP_JOB_ID": "setup job id (Where it runs, Admin job runs)",
    "MDT_STREAM_JOB_ID": "stream-cycle job id (POST /api/telemetry/tick runs it)",
    "MDT_RETRAIN_JOB_ID": "ML retrain job id (Where it runs, Admin job runs)",
    "MDT_GDPR_JOB_ID": "GDPR erasure job id (POST /api/governance/gdpr-requests/{id}/apply runs it)",
    "MDT_EXPERIMENT_ID": "MLflow experiment id of the failure model (Where it runs)",
    "MDT_LAKEBASE_PROJECT": "Lakebase project id (Where it runs); derived from MDT_LAKEBASE_ENDPOINT when unset",
    "MDT_LAKEBASE_ENDPOINT": "Lakebase endpoint resource name projects/<p>/branches/<b>/endpoints/<e>",
    "MDT_LAKEBASE_DATABASE": "Lakebase database (default databricks_postgres)",
    "MDT_LAKEBASE_SCHEMA": "Postgres schema with serving_* copies, live alerts and the governed write tables "
                           "(default mdt_ops)",
    "MDT_LAKEBASE_HOST": "pin the Postgres host instead of resolving it from the endpoint (optional)",
    "MDT_LAKEBASE_POOL_MAX": "max Postgres connections in the pool (default 8)",
    "MDT_PLATFORM_ADMINS": "comma-separated bootstrap admins (deployer + platform admins; not revocable in the app)",
    "MDT_ACTION_SIGNING_KEY": "HMAC-SHA256 key that seals every e-signature manifest (from the secret scope; "
                              "unset = signing answers 503)",
    "MDT_APP_NAME": "Databricks App name (default medtech-device-traceability)",
    "MDT_LOCAL_USER": "identity used locally when no X-Forwarded-Email header is present (default: the profile user)",
    "MDT_PROFILE": "Databricks CLI profile for LOCAL runs only (never used on Apps)",
    "MDT_TIERS": "read tier order (default lakebase,warehouse,snapshot); snapshot is always the last resort",
    "MDT_CACHE_TTL_S": "TTL of the analytical read cache (default 300)",
    "MDT_BREAKER_RETRY_S": "circuit-breaker re-probe interval of a failed tier or table (default 60)",
    "MDT_DATA_DIR": "directory holding contract.json + snapshot/ (default app/mdt/data)",
    "MDT_OFFLINE": "1 = never call the workspace (snapshot tier only, store unavailable) — offline tests",
    "MDT_LOG_LEVEL": "log level (default INFO)",
    "MDT_PORT": "local port when DATABRICKS_APP_PORT is not injected (default 8850)",
}

DEFAULT_CATALOG = "main"
DEFAULT_APP_NAME = "medtech-device-traceability"
LOCAL_PORT = 8850


def _raw(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def _opt(name: str) -> str | None:
    v = _raw(name)
    return None if v.lower() in UNSET else v


def _bool(name: str, default: bool) -> bool:
    v = _raw(name).lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


def _num(name: str, default: float) -> float:
    try:
        return float(_raw(name)) if _raw(name) else default
    except ValueError:
        return default


def ident(name: str) -> str:
    """Validate a SQL identifier taken from configuration or the contract (never from a request)."""
    if not _IDENT.match(name or ""):
        raise ValueError(f"invalid identifier {name!r}")
    return name


class Settings:
    """Live view over the environment (read on every access)."""

    # ── Unity Catalog ────────────────────────────────────────────────────────────────────────────────────────
    @property
    def catalog(self) -> str:
        return _opt("MDT_CATALOG") or DEFAULT_CATALOG

    @property
    def schema_prefix(self) -> str:
        v = _raw("MDT_SCHEMA_PREFIX")
        return CANONICAL_PREFIX if v.lower() in UNSET else v

    def physical_schema(self, contract_schema: str) -> str:
        """``mdt_gold`` (contract) → ``<MDT_SCHEMA_PREFIX>gold`` (this install)."""
        s = contract_schema or ""
        suffix = s[len(CANONICAL_PREFIX):] if s.startswith(CANONICAL_PREFIX) else s
        return f"{self.schema_prefix}{suffix}"

    def layer_schema(self, layer: str) -> str:
        """``gold`` → ``mdt_gold`` (physical)."""
        return f"{self.schema_prefix}{layer}"

    def fq(self, contract_schema: str, table: str) -> str:
        """Back-quoted physical UC name for SQL (identifiers validated)."""
        return f"`{ident(self.catalog)}`.`{ident(self.physical_schema(contract_schema))}`.`{ident(table)}`"

    def fq_plain(self, contract_schema: str, table: str) -> str:
        return f"{self.catalog}.{self.physical_schema(contract_schema)}.{table}"

    @property
    def model_name(self) -> str:
        """The UC registered model (CONTRACT §1)."""
        return f"{self.catalog}.{self.layer_schema('gold')}.device_failure_model"

    # ── SQL warehouse / tiers ────────────────────────────────────────────────────────────────────────────────
    @property
    def warehouse_id(self) -> str | None:
        return _opt("MDT_WAREHOUSE_ID")

    @property
    def offline(self) -> bool:
        return _bool("MDT_OFFLINE", False)

    @property
    def tiers(self) -> list[str]:
        raw = _opt("MDT_TIERS")
        names = [t.strip().lower() for t in (raw.split(",") if raw else DEFAULT_TIERS) if t.strip()]
        out = [t for t in names if t in DEFAULT_TIERS]
        if "snapshot" not in out:
            out.append("snapshot")
        return list(dict.fromkeys(out))

    @property
    def cache_ttl_s(self) -> float:
        return _num("MDT_CACHE_TTL_S", 300.0)

    @property
    def breaker_retry_s(self) -> float:
        return _num("MDT_BREAKER_RETRY_S", 60.0)

    @property
    def data_dir(self) -> Path:
        v = _opt("MDT_DATA_DIR")
        return Path(v) if v else PKG_DIR / "data"

    # ── Lakebase ─────────────────────────────────────────────────────────────────────────────────────────────
    @property
    def lakebase_endpoint(self) -> str | None:
        return _opt("MDT_LAKEBASE_ENDPOINT")

    def _endpoint_part(self, key: str, index: int) -> str | None:
        parts = (self.lakebase_endpoint or "").split("/")
        return parts[index] if len(parts) > index and parts[index - 1] == key else None

    @property
    def lakebase_project(self) -> str | None:
        return _opt("MDT_LAKEBASE_PROJECT") or self._endpoint_part("projects", 1)

    @property
    def lakebase_branch(self) -> str | None:
        return self._endpoint_part("branches", 3)

    @property
    def lakebase_endpoint_id(self) -> str | None:
        return self._endpoint_part("endpoints", 5)

    @property
    def lakebase_database(self) -> str:
        return _opt("MDT_LAKEBASE_DATABASE") or "databricks_postgres"

    @property
    def lakebase_schema(self) -> str:
        return _opt("MDT_LAKEBASE_SCHEMA") or "mdt_ops"

    @property
    def lakebase_host(self) -> str | None:
        return _opt("MDT_LAKEBASE_HOST") or _opt("PGHOST")

    @property
    def lakebase_pool_max(self) -> int:
        return max(1, int(_num("MDT_LAKEBASE_POOL_MAX", 8)))

    @property
    def lakebase_configured(self) -> bool:
        return bool(self.lakebase_endpoint) and not self.offline

    # ── jobs / pipeline / ML ─────────────────────────────────────────────────────────────────────────────────
    @property
    def pipeline_id(self) -> str | None:
        return _opt("MDT_PIPELINE_ID")

    @property
    def setup_job_id(self) -> str | None:
        return _opt("MDT_SETUP_JOB_ID")

    @property
    def stream_job_id(self) -> str | None:
        return _opt("MDT_STREAM_JOB_ID")

    @property
    def retrain_job_id(self) -> str | None:
        return _opt("MDT_RETRAIN_JOB_ID")

    @property
    def gdpr_job_id(self) -> str | None:
        return _opt("MDT_GDPR_JOB_ID")

    @property
    def experiment_id(self) -> str | None:
        return _opt("MDT_EXPERIMENT_ID")

    def jobs(self) -> dict[str, str | None]:
        """The four bundle jobs (CONTRACT §9), key → job id."""
        return {"setup": self.setup_job_id, "stream_cycle": self.stream_job_id, "ml_retrain": self.retrain_job_id,
                "gdpr_erasure": self.gdpr_job_id}

    # ── app / governance ─────────────────────────────────────────────────────────────────────────────────────
    @property
    def platform_admins(self) -> list[str]:
        raw = _opt("MDT_PLATFORM_ADMINS") or ""
        out: list[str] = []
        for part in raw.replace(";", ",").split(","):
            p = part.strip().lower()
            if p and p not in UNSET and p not in out:
                out.append(p)
        return out

    @property
    def action_signing_key(self) -> str | None:
        return _opt("MDT_ACTION_SIGNING_KEY")

    @property
    def app_name(self) -> str:
        return _opt("MDT_APP_NAME") or DEFAULT_APP_NAME

    @property
    def local_user(self) -> str | None:
        v = _opt("MDT_LOCAL_USER")
        return v.lower() if v else None

    @property
    def profile(self) -> str | None:
        return _opt("MDT_PROFILE")

    @property
    def log_level(self) -> str:
        return (_opt("MDT_LOG_LEVEL") or "INFO").upper()

    @property
    def on_databricks_apps(self) -> bool:
        return bool(_raw("DATABRICKS_APP_NAME") or _raw("DATABRICKS_APP_PORT"))

    @property
    def port(self) -> int:
        return int(_num("DATABRICKS_APP_PORT", _num("MDT_PORT", LOCAL_PORT)))

    @property
    def host_env(self) -> str | None:
        """``https://<workspace host>`` from ``DATABRICKS_HOST`` (injected on Apps), else None."""
        h = _opt("DATABRICKS_HOST")
        if not h:
            return None
        h = h.rstrip("/")
        return h if h.startswith(("http://", "https://")) else f"https://{h}"

    def public(self) -> dict[str, Any]:
        """Non-secret configuration summary for /api/health."""
        return {
            "catalog": self.catalog, "schema_prefix": self.schema_prefix,
            "schemas": {lay: self.layer_schema(lay) for lay in LAYER_SCHEMAS},
            "warehouse_configured": bool(self.warehouse_id) and not self.offline,
            "lakebase_configured": self.lakebase_configured, "lakebase_schema": self.lakebase_schema,
            "tiers": self.tiers, "app_name": self.app_name, "offline": self.offline,
            "jobs_configured": {k: bool(v) for k, v in self.jobs().items()},
            "signing_key_configured": bool(self.action_signing_key),
        }


settings = Settings()
