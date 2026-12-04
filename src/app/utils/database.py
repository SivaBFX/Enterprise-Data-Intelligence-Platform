"""Databricks SQL Warehouse connectivity and Gold-layer query helpers."""

import hashlib
import os
import re
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

import pandas as pd
from databricks import sql
from databricks.sdk.core import Config

from utils.monitoring import record_event

_OBO_REQUIRED_ERROR = (
    "User OBO access token is required; Service Principal fallback is disabled."
)

_VALID_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_`.-]+$")
_VALID_COLUMN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Reused connections are rebuilt after this age so rotated OBO tokens and
# warehouse restarts do not strand stale sessions.
_CONNECTION_MAX_AGE_SECONDS = 30 * 60
_CONNECTION_CACHE: Dict[str, Dict[str, Any]] = {}
_CONNECTION_CACHE_LOCK = threading.Lock()


def _connection_cache_key(access_token: Optional[str]) -> str:
    """Return a stable cache key per auth mode without storing raw tokens."""
    cleaned = (access_token or "").strip()
    if not cleaned:
        return "sp"
    return "obo:" + hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def _evict_cached_connection(key: str) -> None:
    """Remove (and best-effort close) a cached connection."""
    with _CONNECTION_CACHE_LOCK:
        entry = _CONNECTION_CACHE.pop(key, None)
    if entry is not None:
        try:
            entry["connection"].close()
        except Exception:
            pass


def get_cached_connection(
    access_token: Optional[str], require_obo: bool = False
) -> Tuple[Any, str]:
    """Return a reusable SQL Warehouse connection keyed by auth mode and token.

    Databricks Apps best practice: cache expensive operations in memory. Opening
    a fresh connection per query pays a TLS + auth handshake each time, so
    connections are reused across queries and rebuilt after a TTL so rotated
    OBO tokens and warehouse restarts do not strand stale sessions. Expired
    entries for other users are swept opportunistically on each access.
    """
    key = _connection_cache_key(access_token)
    now = time.time()
    expired: List[Dict[str, Any]] = []
    with _CONNECTION_CACHE_LOCK:
        entry = _CONNECTION_CACHE.get(key)
        if entry and (now - entry["created_at"]) < _CONNECTION_MAX_AGE_SECONDS:
            return entry["connection"], key
        for stale_key, stale in list(_CONNECTION_CACHE.items()):
            if (
                stale_key != key
                and (now - stale["created_at"]) >= _CONNECTION_MAX_AGE_SECONDS
            ):
                expired.append(_CONNECTION_CACHE.pop(stale_key))
    for stale in expired:
        try:
            stale["connection"].close()
        except Exception:
            pass
    conn = get_connection(access_token=access_token, require_obo=require_obo)
    with _CONNECTION_CACHE_LOCK:
        _CONNECTION_CACHE[key] = {"connection": conn, "created_at": now}
    return conn, key


def _execute_read_query(
    conn: Any, sql_stmt: str, parameters: Optional[List[Any]] = None
) -> pd.DataFrame:
    """Execute one validated read-only statement on an existing connection."""
    with conn.cursor() as cursor:
        if parameters is not None:
            cursor.execute(sql_stmt, parameters=parameters)
        else:
            cursor.execute(sql_stmt)
        rows = cursor.fetchall()
        columns = (
            [column[0] for column in cursor.description]
            if cursor.description
            else []
        )
        return pd.DataFrame(rows, columns=columns)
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
    no_retry_reason = ""
    if isinstance(ctx, dict):
        if ctx.get("http-code") is not None:
            http_code = str(ctx.get("http-code")).strip()
        if ctx.get("error-message"):
            err_header = str(ctx.get("error-message")).strip()
        if ctx.get("no-retry-reason"):
            no_retry_reason = str(ctx.get("no-retry-reason")).strip()
    return {
        "message": str(exc),
        "http_code": http_code,
        "error_message": err_header,
        "no_retry_reason": no_retry_reason,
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


def _extract_server_hostname(host: str) -> str:
    """Extract clean workspace hostname from a URL or hostname string."""
    cleaned = (host or "").strip()
    parsed = urlparse(cleaned if "://" in cleaned else f"https://{cleaned}")
    if parsed.netloc:
        return parsed.netloc.strip().rstrip("/")
    return cleaned.replace("https://", "").replace("http://", "").rstrip("/")


def get_connection(
    access_token: Optional[str] = None,
    require_obo: bool = False,
):
    """Create a Databricks SQL Warehouse connection using OBO user token or SDK auth."""
    cleaned_token = (access_token or "").strip()
    if require_obo and not cleaned_token:
        raise PermissionError(_OBO_REQUIRED_ERROR)

    warehouse_id = _get_config_value("DATABRICKS_WAREHOUSE_ID")
    if not warehouse_id:
        raise ValueError(
            "SQL Warehouse resource is not configured.\n"
            "If running locally, set DATABRICKS_WAREHOUSE_ID in .streamlit/secrets.toml or your environment."
        )

    if cleaned_token:
        host = _get_config_value("DATABRICKS_HOST")
        if not host:
            try:
                host = Config().host or ""
            except Exception:
                host = ""
        if not host:
            raise ValueError("Databricks workspace host is not configured.")

        return sql.connect(
            server_hostname=_extract_server_hostname(host),
            http_path=f"/sql/1.0/warehouses/{warehouse_id}",
            access_token=cleaned_token,
        )

    # Service Principal / SDK default path (unreachable when require_obo=True)
    for secret_key in ("DATABRICKS_HOST", "DATABRICKS_TOKEN"):
        s_val = _get_config_value(secret_key)
        if s_val and secret_key not in os.environ:
            os.environ[secret_key] = s_val

    cfg = Config()
    host = cfg.host or _get_config_value("DATABRICKS_HOST")
    if not host:
        raise ValueError("Databricks workspace host is not configured.")

    return sql.connect(
        server_hostname=_extract_server_hostname(host),
        http_path=f"/sql/1.0/warehouses/{warehouse_id}",
        credentials_provider=lambda: cfg.authenticate,
    )


_MUTATION_PREFIX_RE = re.compile(r"^(INSERT|MERGE)\b", re.IGNORECASE)
_INSERT_FORBIDDEN_SQL_RE = re.compile(
    r"\b(DROP|DELETE|INSERT|UPDATE|ALTER|CREATE|TRUNCATE|MERGE|GRANT|REVOKE|SELECT)\b",
    re.IGNORECASE,
)


def validate_mutation_sql(
    sql_query: str,
    allowed_tables: Iterable[str],
) -> str:
    """Validate a parameterized write statement restricted to allow-listed approval tables.

    Only single INSERT or MERGE statements against the governance approval tables
    are permitted. Every value must be bound via ``?`` parameters, never interpolated.
    """
    cleaned = (sql_query or "").strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()

    if not cleaned:
        raise ValueError("Mutation statement must not be empty.")
    if ";" in cleaned or "--" in cleaned or "/*" in cleaned:
        raise ValueError("Stacked SQL statements and inline comments are not permitted.")
    if not _MUTATION_PREFIX_RE.match(cleaned):
        raise ValueError("Only INSERT and MERGE write statements are permitted.")

    allowed = {t.strip().lower() for t in allowed_tables if t and t.strip()}
    if not allowed:
        raise ValueError("No mutation target tables are allow-listed.")

    match = re.match(
        r"^(INSERT\s+INTO|MERGE\s+INTO)\s+([A-Za-z0-9_`.\-]+)", cleaned, re.IGNORECASE
    )
    if not match:
        raise ValueError("Mutation statement must target exactly one allow-listed table.")
    target = match.group(2).strip("`").lower()
    if target not in allowed:
        raise ValueError(f"Mutation target '{target}' is not an allow-listed approval table.")

    if cleaned.upper().startswith("INSERT") and _INSERT_FORBIDDEN_SQL_RE.search(
        cleaned.replace(f"INSERT INTO {match.group(2)}", "", 1)
    ):
        raise ValueError("INSERT statements may not embed additional SQL verbs.")
    return cleaned


def run_query(
    sql_query: str,
    access_token: Optional[str] = None,
    require_obo: bool = False,
    parameters: Optional[Iterable[Any]] = None,
) -> pd.DataFrame:
    """Execute a validated read-only SQL statement and record latency telemetry."""
    safe_sql = validate_read_only_sql(sql_query)
    param_list = list(parameters) if parameters is not None else None
    started = time.perf_counter()
    target_preview = safe_sql.split()[0].upper()
    cleaned_token = (access_token or "").strip() or None
    if require_obo and not cleaned_token:
        record_event(
            category="sql",
            target=target_preview,
            status="error",
            duration_ms=0.0,
            detail="PermissionError auth=obo_missing",
        )
        raise PermissionError(_OBO_REQUIRED_ERROR)

    auth_mode = "obo" if cleaned_token else "sp"
    try:
        conn, cache_key = get_cached_connection(cleaned_token, require_obo)
        try:
            df = _execute_read_query(conn, safe_sql, param_list)
        except Exception as first_exc:
            # A stale cached connection (rotated OBO token, warehouse restart)
            # fails before the warehouse responds. Evict it and retry once with
            # a fresh connection, but raise authorization errors immediately:
            # retrying with the same token cannot succeed.
            _evict_cached_connection(cache_key)
            if is_permission_denied_error(first_exc):
                raise
            conn = get_connection(
                access_token=cleaned_token, require_obo=require_obo
            )
            try:
                df = _execute_read_query(conn, safe_sql, param_list)
            except Exception:
                _evict_cached_connection(cache_key)
                raise
            with _CONNECTION_CACHE_LOCK:
                _CONNECTION_CACHE[cache_key] = {
                    "connection": conn,
                    "created_at": time.time(),
                }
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
        meta = _extract_exc_metadata(exc)
        extra_parts = []
        if meta["http_code"]:
            extra_parts.append(f"http={meta['http_code']}")
        if meta["no_retry_reason"]:
            extra_parts.append(f"reason={meta['no_retry_reason'][:48]}")
        suffix = f" {' '.join(extra_parts)}" if extra_parts else ""
        record_event(
            category="sql",
            target=target_preview,
            status="error",
            duration_ms=elapsed_ms,
            detail=f"{type(exc).__name__} auth={auth_mode}{suffix}",
        )
        raise


def run_mutation(
    sql_query: str,
    parameters: Iterable[Any],
    allowed_tables: Iterable[str],
    access_token: Optional[str] = None,
) -> int:
    """Execute a validated, parameterized write restricted to the approval governance tables.

    Returns the number of affected rows. Fails closed on any validation or
    connection error, recording telemetry either way. Mutations deliberately use
    a short-lived dedicated connection rather than the read connection cache.
    """
    safe_sql = validate_mutation_sql(sql_query, allowed_tables)
    param_list = list(parameters)
    if not param_list:
        raise ValueError(
            "Mutation statements must bind parameters; empty parameter lists are rejected."
        )
    target_preview = safe_sql.split()[0].upper()
    started = time.perf_counter()
    try:
        conn = (
            get_connection(access_token=access_token)
            if access_token
            else get_connection()
        )
        with conn as connection:
            with connection.cursor() as cursor:
                cursor.execute(safe_sql, parameters=param_list)
                try:
                    affected = int(cursor.rowcount or 0)
                except Exception:
                    affected = 0
        record_event(
            category="sql_mutation",
            target=target_preview,
            status="ok",
            duration_ms=(time.perf_counter() - started) * 1000.0,
            detail=f"rows={affected} params={len(param_list)}",
        )
        return affected
    except Exception as exc:
        record_event(
            category="sql_mutation",
            target=target_preview,
            status="error",
            duration_ms=(time.perf_counter() - started) * 1000.0,
            detail=f"{type(exc).__name__}",
        )
        raise


def query_table(
    table_name: str,
    limit: int = 10,
    columns: Optional[Iterable[str]] = None,
    access_token: Optional[str] = None,
    require_obo: bool = False,
) -> pd.DataFrame:
    """Query rows from a Unity Catalog table up to the requested positive limit."""
    cleaned_token = (access_token or "").strip() or None
    if require_obo and not cleaned_token:
        raise PermissionError(_OBO_REQUIRED_ERROR)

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
    if require_obo:
        return run_query(sql_stmt, access_token=cleaned_token, require_obo=True)
    return run_query(sql_stmt, access_token=cleaned_token) if cleaned_token else run_query(sql_stmt)


def get_table_row_count(
    table_name: str,
    access_token: Optional[str] = None,
    require_obo: bool = False,
) -> Optional[int]:
    """Return total row count for a table, or None if unavailable."""
    cleaned_token = (access_token or "").strip() or None
    if require_obo and not cleaned_token:
        return None
    try:
        safe_table = _validate_table_identifier(table_name)
        sql_stmt = f"SELECT COUNT(*) AS row_count FROM {safe_table}"
        if require_obo:
            df = run_query(sql_stmt, access_token=cleaned_token, require_obo=True)
        else:
            df = run_query(sql_stmt, access_token=cleaned_token) if cleaned_token else run_query(sql_stmt)
        if df.empty:
            return None
        return int(df.iloc[0]["row_count"])
    except Exception:
        return None


def get_table_freshness(
    table_name: str,
    access_token: Optional[str] = None,
    require_obo: bool = False,
) -> Dict[str, Any]:
    """Inspect latest Delta Lake commit metadata via DESCRIBE HISTORY."""
    cleaned_token = (access_token or "").strip() or None
    if require_obo and not cleaned_token:
        return {
            "status": "unavailable",
            "table": table_name,
            "reason": _OBO_REQUIRED_ERROR,
        }
    try:
        safe_table = _validate_table_identifier(table_name)
        sql_stmt = f"DESCRIBE HISTORY {safe_table} LIMIT 1"
        if require_obo:
            history_df = run_query(sql_stmt, access_token=cleaned_token, require_obo=True)
        elif cleaned_token:
            history_df = run_query(sql_stmt, access_token=cleaned_token)
        else:
            history_df = run_query(sql_stmt)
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
