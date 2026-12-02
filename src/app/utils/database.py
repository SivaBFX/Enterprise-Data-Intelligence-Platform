"""Databricks SQL Warehouse connectivity and Gold-layer query helpers."""

import os
import re
import time
from typing import Any, Dict, Iterable, Optional

import pandas as pd
from databricks import sql
from databricks.sdk.core import Config

from utils.monitoring import record_event

_VALID_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_`.-]+$")
_VALID_COLUMN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_READ_ONLY_PREFIX_RE = re.compile(r"^(SELECT|WITH|DESCRIBE|SHOW)\b", re.IGNORECASE)
_FORBIDDEN_SQL_RE = re.compile(
    r"\b(DROP|DELETE|INSERT|UPDATE|ALTER|CREATE|TRUNCATE|MERGE|GRANT|REVOKE)\b",
    re.IGNORECASE,
)


def _validate_table_identifier(table_name: str) -> str:
    """Validate a Unity Catalog table identifier before interpolating into SQL."""
    cleaned = (table_name or "").strip()
    if not cleaned or not _VALID_IDENTIFIER_RE.match(cleaned):
        raise ValueError(f"Invalid Unity Catalog table identifier: {table_name!r}")
    return cleaned


def _validate_column_identifier(column_name: str) -> str:
    """Validate a SQL column identifier before interpolating into SELECT."""
    cleaned = (column_name or "").strip()
    if not cleaned or not _VALID_COLUMN_RE.match(cleaned):
        raise ValueError(f"Invalid SQL column identifier: {column_name!r}")
    return cleaned


def _extract_exc_metadata(exc: BaseException) -> Dict[str, str]:
    """Safely extract non-sensitive HTTP/context metadata from Databricks SQL exceptions."""
    ctx = getattr(exc, "context", None)
    http_code = ""
    err_header = ""
    if isinstance(ctx, dict):
        if ctx.get("http-code") is not None:
            http_code = str(ctx.get("http-code")).strip()
        if ctx.get("error-message"):
            err_header = str(ctx.get("error-message")).strip()
    return {
        "message": str(exc),
        "http_code": http_code,
        "error_message": err_header,
        "combined_lower": f"{exc} {http_code} {err_header}".lower(),
    }


def is_permission_denied_error(exc: BaseException) -> bool:
    """Return True when an exception indicates Unity Catalog or token authorization denial."""
    meta = _extract_exc_metadata(exc)
    if meta["http_code"] in {"401", "403"}:
        return True
    markers = (
        "permission_denied",
        "insufficient_permissions",
        "does not have",
        "unauthorized",
        "forbidden",
        "403",
        "401",
        "insufficient_scope",
        "invalid_scope",
        "invalid_token",
    )
    return any(marker in meta["combined_lower"] for marker in markers)


def sanitize_sql_error(exc: BaseException) -> str:
    """Return a user-safe error summary without exposing raw SQL statements or credentials."""
    meta = _extract_exc_metadata(exc)
    msg_lower = meta["combined_lower"]
    http_code = meta["http_code"]
    err_hdr = meta["error_message"]

    if "sql warehouse resource is not configured" in msg_lower or "databricks_warehouse_id" in msg_lower:
        return "SQL Warehouse resource is not configured for this environment."
    if "insufficient_scope" in msg_lower or "invalid_scope" in msg_lower or "scope" in msg_lower:
        return (
            "The Databricks App user token does not include the required 'sql' authorization scope. "
            "Add the 'sql' scope under Databricks App User Authorization."
        )
    if http_code in {"401", "403"}:
        reason_hint = f" ({err_hdr[:140]})" if err_hdr else ""
        return (
            f"SQL Warehouse rejected the user OBO token (HTTP {http_code}){reason_hint}. "
            "Verify the Databricks App 'sql' user authorization scope is enabled and your account has CAN USE access on the SQL Warehouse."
        )
    if is_permission_denied_error(exc):
        return (
            "Access to the requested Unity Catalog resource is denied or pending permission grant "
            "for your Databricks user/group."
        )
    http_suffix = f", HTTP {http_code}" if http_code else ""
    return f"Unable to complete Databricks SQL query ({type(exc).__name__}{http_suffix})."


def validate_read_only_sql(sql_query: str) -> str:
    """Ensure SQL statements executed by the app are single, read-only queries."""
    cleaned = (sql_query or "").strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()

    if not cleaned:
        raise ValueError("SQL query must not be empty.")
    if ";" in cleaned or "--" in cleaned or "/*" in cleaned:
        raise ValueError("Stacked SQL statements and inline comments are not permitted.")
    if not _READ_ONLY_PREFIX_RE.match(cleaned):
        raise ValueError("Only SELECT, WITH, DESCRIBE, and SHOW statements are permitted.")
    if _FORBIDDEN_SQL_RE.search(cleaned):
        raise ValueError("Mutating or DDL SQL keywords are not permitted.")
    return cleaned


_SECRETS_AVAILABLE: Optional[bool] = None


def _has_secrets_file() -> bool:
    """Return True if a secrets.toml file exists on disk, probing without raising."""
    global _SECRETS_AVAILABLE
    if _SECRETS_AVAILABLE is not None:
        return _SECRETS_AVAILABLE

    try:
        from pathlib import Path
        import streamlit as st

        if hasattr(st, "secrets") and hasattr(st.secrets, "load_if_toml_exists"):
            _SECRETS_AVAILABLE = bool(st.secrets.load_if_toml_exists())
            return _SECRETS_AVAILABLE

        candidates = [
            Path.home() / ".streamlit" / "secrets.toml",
            Path.cwd() / ".streamlit" / "secrets.toml",
            Path(__file__).resolve().parent.parent / ".streamlit" / "secrets.toml",
        ]
        _SECRETS_AVAILABLE = any(p.is_file() for p in candidates)
        return _SECRETS_AVAILABLE
    except BaseException:
        _SECRETS_AVAILABLE = False
        return False


def _get_config_value(key: str, default: str = "") -> str:
    """Read configuration value from OS environment or Streamlit secrets if present."""
    val = os.getenv(key, "").strip()
    if val:
        return val

    if _has_secrets_file():
        try:
            import streamlit as st
            val = str(st.secrets.get(key, "")).strip()
        except BaseException:
            val = ""

    return val or default


def resolve_table_name(env_var: str, default_table: str) -> str:
    """Resolve a configured table name from environment with a verified fallback."""
    configured = _get_config_value(env_var)
    return _validate_table_identifier(configured or default_table)


def get_connection(access_token: Optional[str] = None):
    """Create a Databricks SQL Warehouse connection using OBO user token or SDK auth."""
    # Ensure Databricks host/token in st.secrets are propagated to os.environ for Databricks SDK
    for secret_key in ("DATABRICKS_HOST", "DATABRICKS_TOKEN"):
        s_val = _get_config_value(secret_key)
        if s_val and secret_key not in os.environ:
            os.environ[secret_key] = s_val

    warehouse_id = _get_config_value("DATABRICKS_WAREHOUSE_ID")
    if not warehouse_id:
        raise ValueError(
            "SQL Warehouse resource is not configured.\n"
            "If running locally, set DATABRICKS_WAREHOUSE_ID in .streamlit/secrets.toml or your environment."
        )

    cfg = Config()
    host = cfg.host or _get_config_value("DATABRICKS_HOST")
    if not host:
        raise ValueError("Databricks workspace host is not configured.")

    server_hostname = host.replace("https://", "").replace("http://", "").rstrip("/")
    http_path = f"/sql/1.0/warehouses/{warehouse_id}"

    cleaned_token = (access_token or "").strip()
    if cleaned_token:
        return sql.connect(
            server_hostname=server_hostname,
            http_path=http_path,
            access_token=cleaned_token,
        )

    return sql.connect(
        server_hostname=server_hostname,
        http_path=http_path,
        credentials_provider=lambda: cfg.authenticate,
    )


def run_query(sql_query: str, access_token: Optional[str] = None) -> pd.DataFrame:
    """Execute a validated read-only SQL statement and record latency telemetry."""
    safe_sql = validate_read_only_sql(sql_query)
    started = time.perf_counter()
    target_preview = safe_sql.split()[0].upper()
    cleaned_token = (access_token or "").strip() or None
    auth_mode = "obo" if cleaned_token else "sp"
    try:
        conn = get_connection(access_token=cleaned_token) if cleaned_token else get_connection()
        with conn as connection:
            with connection.cursor() as cursor:
                cursor.execute(safe_sql)
                rows = cursor.fetchall()
                columns = (
                    [column[0] for column in cursor.description]
                    if cursor.description
                    else []
                )
                df = pd.DataFrame(rows, columns=columns)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        record_event(
            category="sql",
            target=target_preview,
            status="ok",
            duration_ms=elapsed_ms,
            detail=f"rows={len(df)} auth={auth_mode}",
        )
        return df
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        record_event(
            category="sql",
            target=target_preview,
            status="error",
            duration_ms=elapsed_ms,
            detail=f"{type(exc).__name__} auth={auth_mode}",
        )
        raise


def query_table(
    table_name: str,
    limit: int = 10,
    columns: Optional[Iterable[str]] = None,
    access_token: Optional[str] = None,
) -> pd.DataFrame:
    """Query rows from a Unity Catalog table up to the requested positive limit."""
    safe_table = _validate_table_identifier(table_name)
    safe_limit = max(1, int(limit))
    if columns is not None:
        safe_cols = [_validate_column_identifier(col) for col in columns]
        if not safe_cols:
            raise ValueError("Column projection list must not be empty.")
        select_clause = ", ".join(safe_cols)
    else:
        select_clause = "*"
    sql_stmt = f"SELECT {select_clause} FROM {safe_table} LIMIT {safe_limit}"
    return run_query(sql_stmt, access_token=access_token) if access_token else run_query(sql_stmt)


def get_table_row_count(
    table_name: str, access_token: Optional[str] = None
) -> Optional[int]:
    """Return total row count for a table, or None if unavailable."""
    try:
        safe_table = _validate_table_identifier(table_name)
        sql_stmt = f"SELECT COUNT(*) AS row_count FROM {safe_table}"
        df = run_query(sql_stmt, access_token=access_token) if access_token else run_query(sql_stmt)
        if df.empty:
            return None
        return int(df.iloc[0]["row_count"])
    except Exception:
        return None


def get_table_freshness(
    table_name: str, access_token: Optional[str] = None
) -> Dict[str, Any]:
    """Inspect latest Delta Lake commit metadata via DESCRIBE HISTORY."""
    try:
        safe_table = _validate_table_identifier(table_name)
        sql_stmt = f"DESCRIBE HISTORY {safe_table} LIMIT 1"
        history_df = (
            run_query(sql_stmt, access_token=access_token)
            if access_token
            else run_query(sql_stmt)
        )
        if history_df.empty:
            return {"status": "unavailable", "table": safe_table}

        latest = history_df.iloc[0]
        timestamp_val = latest.get("timestamp")
        ts_str = (
            pd.to_datetime(timestamp_val).strftime("%Y-%m-%d %H:%M UTC")
            if pd.notna(timestamp_val)
            else "Unknown"
        )
        return {
            "status": "available",
            "table": safe_table,
            "version": int(latest["version"]) if pd.notna(latest.get("version")) else None,
            "timestamp": ts_str,
            "operation": str(latest.get("operation") or "WRITE"),
        }
    except Exception as exc:
        return {
            "status": "unavailable",
            "table": table_name,
            "reason": sanitize_sql_error(exc),
        }


def coerce_numeric(df: pd.DataFrame, columns: Iterable[str]) -> pd.DataFrame:
    """Safely convert numeric or Decimal columns to floats on a copy of df."""
    cleaned = df.copy()
    for col in columns:
        if col in cleaned.columns:
            cleaned[col] = pd.to_numeric(cleaned[col], errors="coerce").fillna(0.0)
    return cleaned
