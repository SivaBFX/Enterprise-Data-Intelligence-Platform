"""Persistent approval workflow storage backed by Unity Catalog Delta tables.

Design:
- ``workspace.approvals.approval_requests`` holds the mutable current state of
  every approval request (one row per request, upserted via MERGE).
- ``workspace.approvals.approval_events`` is an append-only audit log; the full
  decision timeline is replayed from it.

Both tables are created by ``sql/approvals_schema.sql`` (run once by an admin).
The module never runs DDL itself and all writes go through
``database.run_mutation`` with an allow-list of exactly these two tables and
parameterized values only.

When Databricks is unavailable (local dev, unit tests), a process-wide
in-memory backend is used so the engine and UI keep working; a telemetry event
records the fallback.
"""

from datetime import datetime, timezone
import json
import os
from typing import Any, Dict, Iterable, List, Optional

from utils.database import resolve_table_name, run_mutation, run_query
from utils.monitoring import record_event

REQUESTS_TABLE = resolve_table_name(
    "APPROVAL_REQUESTS_TABLE", "workspace.approvals.approval_requests"
)
EVENTS_TABLE = resolve_table_name(
    "APPROVAL_EVENTS_TABLE", "workspace.approvals.approval_events"
)
DELEGATIONS_TABLE = resolve_table_name(
    "APPROVAL_DELEGATIONS_TABLE", "workspace.approvals.approval_delegations"
)
APPROVAL_TABLES = (REQUESTS_TABLE, EVENTS_TABLE, DELEGATIONS_TABLE)

_BACKEND_MODE: Optional[str] = None

_MEM_REQUESTS: Dict[str, Dict[str, Any]] = {}
_MEM_EVENTS: List[Dict[str, Any]] = []
_MEM_DELEGATIONS: Dict[str, Dict[str, Any]] = {}

_JSON_FIELDS = ("stage_approvals", "stage_delegates", "payload", "routing")


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _configured_mode() -> str:
    return (os.getenv("APPROVAL_STORE_MODE") or "auto").strip().lower()


def get_backend() -> str:
    """Resolve the active persistence backend: 'databricks' or 'memory'.

    In 'auto' mode the first resolution attempts a trivial warehouse query and
    falls back to memory on any failure. The decision is cached per process.
    """
    global _BACKEND_MODE
    if _BACKEND_MODE is not None:
        return _BACKEND_MODE

    mode = _configured_mode()
    if mode in ("databricks", "memory"):
        _BACKEND_MODE = mode
        return mode
    if mode not in ("", "auto"):
        record_event(
            category="approval_store",
            target="mode",
            status="warning",
            duration_ms=0.0,
            detail=f"unknown_mode={mode} defaulting=auto",
        )
        mode = "auto"

    try:
        run_query("SELECT 1 AS ok")
        _BACKEND_MODE = "databricks"
    except Exception as exc:
        record_event(
            category="approval_store",
            target="mode",
            status="warning",
            duration_ms=0.0,
            detail=f"fallback=memory reason={type(exc).__name__}",
        )
        _BACKEND_MODE = "memory"
    return _BACKEND_MODE


def reset_backend_cache() -> None:
    """Reset the cached backend decision and clear the in-memory store (tests)."""
    global _BACKEND_MODE
    _BACKEND_MODE = None
    _MEM_REQUESTS.clear()
    _MEM_EVENTS.clear()
    _MEM_DELEGATIONS.clear()


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def _encode_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Return a JSON-safe copy of a workflow record for storage."""
    out: Dict[str, Any] = {}
    for key, value in record.items():
        if key in _JSON_FIELDS and not isinstance(value, str):
            out[key] = json.dumps(value, default=str)
        else:
            out[key] = value
    return out


def _decode_record(row: Dict[str, Any]) -> Dict[str, Any]:
    """Parse a stored row back into a workflow record with dict fields."""
    out: Dict[str, Any] = dict(row)
    for field in _JSON_FIELDS:
        raw = out.get(field)
        if isinstance(raw, str):
            try:
                out[field] = json.loads(raw)
            except (TypeError, ValueError):
                out[field] = {} if field != "routing" else []
        elif not isinstance(raw, (dict, list)):
            out[field] = {}
    if not isinstance(out.get("stage_approvals"), dict):
        out["stage_approvals"] = {}
    if not isinstance(out.get("stage_delegates"), dict):
        out["stage_delegates"] = {}
    if not isinstance(out.get("payload"), dict):
        out["payload"] = {}
    if not isinstance(out.get("routing"), list):
        out["routing"] = []
    return out


# ---------------------------------------------------------------------------
# Request upsert / fetch
# ---------------------------------------------------------------------------

_MERGE_REQUEST_SQL = f"""
MERGE INTO {REQUESTS_TABLE} AS t
USING (SELECT ? AS rid) AS s
ON t.request_id = s.rid
WHEN MATCHED THEN UPDATE SET
  status = ?,
  current_stage = ?,
  stage_approvals = ?,
  stage_delegates = ?,
  routing = ?,
  payload = ?,
  updated_at = ?
WHEN NOT MATCHED THEN INSERT
  (request_id, domain, status, current_stage, stage_approvals, stage_delegates,
   routing, payload, submitted_by, amount, created_at, updated_at)
VALUES
  (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""".strip()


def save_request(record: Dict[str, Any]) -> None:
    """Upsert one approval request row (Databricks) or dict entry (memory)."""
    request_id = str(record.get("request_id") or "").strip()
    if not request_id:
        raise ValueError("Approval record must carry a non-empty 'request_id'.")

    if get_backend() == "memory":
        snapshot = _encode_record(dict(record))
        snapshot["updated_at"] = record.get("updated_at") or _now_iso()
        _MEM_REQUESTS[request_id] = snapshot
        return

    encoded = _encode_record(record)
    now = _now_iso()
    params = [
        request_id,
        str(encoded.get("status") or "pending"),
        int(encoded.get("current_stage") or 0),
        str(encoded.get("stage_approvals") or "{}"),
        str(encoded.get("stage_delegates") or "{}"),
        str(encoded.get("routing") or "[]"),
        str(encoded.get("payload") or "{}"),
        now,
        request_id,
        str(encoded.get("domain") or ""),
        str(encoded.get("status") or "pending"),
        int(encoded.get("current_stage") or 0),
        str(encoded.get("stage_approvals") or "{}"),
        str(encoded.get("stage_delegates") or "{}"),
        str(encoded.get("routing") or "[]"),
        str(encoded.get("payload") or "{}"),
        str(encoded.get("submitted_by") or ""),
        float(encoded.get("amount") or 0.0),
        str(encoded.get("created_at") or now),
        now,
    ]
    run_mutation(
        _MERGE_REQUEST_SQL,
        params,
        allowed_tables=(REQUESTS_TABLE,),
    )


_INSERT_EVENT_SQL = f"""
INSERT INTO {EVENTS_TABLE}
  (event_id, request_id, domain, action, actor_id, actor_persona, actor_name,
   from_status, to_status, stage_key, comment, created_at,
   on_behalf_of_id, on_behalf_of_name)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""".strip()


def append_event(event: Dict[str, Any]) -> None:
    """Append one immutable audit event for an approval request."""
    request_id = str(event.get("request_id") or "").strip()
    if not request_id:
        raise ValueError("Audit event must carry a non-empty 'request_id'.")
    snapshot = dict(event)
    snapshot.setdefault("event_id", f"evt_{request_id}_{_now_iso().replace(':', '')}")
    snapshot.setdefault("on_behalf_of_id", "")
    snapshot.setdefault("on_behalf_of_name", "")

    if get_backend() == "memory":
        _MEM_EVENTS.append(snapshot)
        return

    run_mutation(
        _INSERT_EVENT_SQL,
        [
            str(snapshot.get("event_id")),
            request_id,
            str(snapshot.get("domain") or ""),
            str(snapshot.get("action") or ""),
            str(snapshot.get("actor_id") or ""),
            str(snapshot.get("actor_persona") or ""),
            str(snapshot.get("actor_name") or ""),
            str(snapshot.get("from_status") or ""),
            str(snapshot.get("to_status") or ""),
            str(snapshot.get("stage_key") or ""),
            str(snapshot.get("comment") or "")[:500],
            str(snapshot.get("created_at") or _now_iso()),
            str(snapshot.get("on_behalf_of_id") or ""),
            str(snapshot.get("on_behalf_of_name") or ""),
        ],
        allowed_tables=(EVENTS_TABLE,),
    )


def _row_to_record(row: Dict[str, Any], events: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    record = _decode_record(row)
    request_id = str(record.get("request_id"))
    if events is not None:
        record["history"] = [
            e for e in events if str(e.get("request_id")) == request_id
        ]
    else:
        record["history"] = []
    return record


def load_requests(domain: Optional[str] = None) -> List[Dict[str, Any]]:
    """Load persisted approval records, newest first, optionally filtered by domain."""
    events = load_events()
    if get_backend() == "memory":
        records = [_decode_record(dict(r)) for r in _MEM_REQUESTS.values()]
    else:
        if domain:
            df = run_query(
                f"SELECT * FROM {REQUESTS_TABLE} WHERE domain = ?",
                parameters=[domain],
            )
        else:
            df = run_query(f"SELECT * FROM {REQUESTS_TABLE} ORDER BY updated_at DESC")
        records = [_decode_record(dict(row)) for _, row in df.iterrows()]
    for rec in records:
        rec["history"] = [
            e for e in events if str(e.get("request_id")) == str(rec.get("request_id"))
        ]
    records.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
    return records


def load_request(request_id: str) -> Optional[Dict[str, Any]]:
    """Load a single persisted approval record, or None when absent."""
    cleaned = str(request_id or "").strip()
    if not cleaned:
        return None
    if get_backend() == "memory":
        found = _MEM_REQUESTS.get(cleaned)
        if found is None:
            return None
        rec = _decode_record(dict(found))
        rec["history"] = [e for e in _MEM_EVENTS if str(e.get("request_id")) == cleaned]
        return rec
    df = run_query(
        f"SELECT * FROM {REQUESTS_TABLE} WHERE request_id = ?",
        parameters=[cleaned],
    )
    if df.empty:
        return None
    rec = _decode_record(dict(df.iloc[0]))
    rec["history"] = [
        e for e in load_events() if str(e.get("request_id")) == cleaned
    ]
    return rec


def load_events(request_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Load audit events (all, or filtered to one request) in chronological order."""
    if get_backend() == "memory":
        events = [dict(e) for e in _MEM_EVENTS]
    else:
        if request_id:
            df = run_query(
                f"SELECT * FROM {EVENTS_TABLE} WHERE request_id = ?",
                parameters=[str(request_id)],
            )
        else:
            df = run_query(f"SELECT * FROM {EVENTS_TABLE} ORDER BY created_at ASC")
        events = [dict(row) for _, row in df.iterrows()]
    events.sort(key=lambda e: str(e.get("created_at") or ""))
    if request_id:
        events = [e for e in events if str(e.get("request_id")) == str(request_id)]
    return events


# ---------------------------------------------------------------------------
# Delegation registry (stage authority delegations)
# ---------------------------------------------------------------------------

DELEGATION_FIELDS = (
    "delegation_id", "from_user_id", "from_user_name", "to_user_id", "to_user_name",
    "domain", "stage_key", "scope_type", "scope_value", "max_amount",
    "created_at", "expires_at", "revoked_at", "revoked_by", "reason",
)

_MERGE_DELEGATION_SQL = f"""
MERGE INTO {DELEGATIONS_TABLE} AS t
USING (SELECT ? AS did) AS s
ON t.delegation_id = s.did
WHEN MATCHED THEN UPDATE SET
  revoked_at = ?,
  revoked_by = ?
WHEN NOT MATCHED THEN INSERT
  (delegation_id, from_user_id, from_user_name, to_user_id, to_user_name, domain,
   stage_key, scope_type, scope_value, max_amount, created_at, expires_at,
   revoked_at, revoked_by, reason)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""".strip()


def _encode_delegation(record: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a delegation record into typed, storage-safe scalar fields."""
    out: Dict[str, Any] = {}
    for field in DELEGATION_FIELDS:
        value = record.get(field)
        if field == "max_amount":
            out[field] = None if value in (None, "") else float(value)
        else:
            out[field] = "" if value is None else str(value)
    return out


def save_delegation(record: Dict[str, Any]) -> None:
    """Upsert one delegation registry row (Databricks) or dict entry (memory).

    Delegations are immutable apart from revocation, so the MERGE only updates
    the revoked_at / revoked_by columns on match.
    """
    delegation_id = str(record.get("delegation_id") or "").strip()
    if not delegation_id:
        raise ValueError("Delegation record must carry a non-empty 'delegation_id'.")
    encoded = _encode_delegation(record)
    if get_backend() == "memory":
        _MEM_DELEGATIONS[delegation_id] = dict(encoded)
        return
    run_mutation(
        _MERGE_DELEGATION_SQL,
        [
            delegation_id,
            encoded.get("revoked_at") or "",
            encoded.get("revoked_by") or "",
            delegation_id,
            encoded.get("from_user_id") or "",
            encoded.get("from_user_name") or "",
            encoded.get("to_user_id") or "",
            encoded.get("to_user_name") or "",
            encoded.get("domain") or "",
            encoded.get("stage_key") or "",
            encoded.get("scope_type") or "",
            encoded.get("scope_value") or "",
            encoded.get("max_amount"),
            encoded.get("created_at") or _now_iso(),
            encoded.get("expires_at") or "",
            encoded.get("revoked_at") or "",
            encoded.get("revoked_by") or "",
            encoded.get("reason") or "",
        ],
        allowed_tables=(DELEGATIONS_TABLE,),
    )


def load_delegation(delegation_id: str) -> Optional[Dict[str, Any]]:
    """Load a single delegation registry row, or None when absent."""
    cleaned = str(delegation_id or "").strip()
    if not cleaned:
        return None
    if get_backend() == "memory":
        found = _MEM_DELEGATIONS.get(cleaned)
        return dict(found) if found is not None else None
    df = run_query(
        f"SELECT * FROM {DELEGATIONS_TABLE} WHERE delegation_id = ?",
        parameters=[cleaned],
    )
    if df.empty:
        return None
    return _encode_delegation(dict(df.iloc[0]))


def load_delegations(
    from_user_id: Optional[str] = None,
    to_user_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Load delegation registry rows, newest first, optionally filtered by user."""
    if get_backend() == "memory":
        records = [dict(r) for r in _MEM_DELEGATIONS.values()]
        if from_user_id:
            records = [r for r in records if str(r.get("from_user_id") or "") == str(from_user_id)]
        if to_user_id:
            records = [r for r in records if str(r.get("to_user_id") or "") == str(to_user_id)]
    else:
        clauses, params = [], []
        if from_user_id:
            clauses.append("from_user_id = ?")
            params.append(str(from_user_id))
        if to_user_id:
            clauses.append("to_user_id = ?")
            params.append(str(to_user_id))
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        df = run_query(
            f"SELECT * FROM {DELEGATIONS_TABLE}{where} ORDER BY created_at DESC",
            parameters=params or None,
        )
        records = [dict(row) for _, row in df.iterrows()]
    records.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
    return records


def delete_request(request_id: str) -> bool:
    """Remove a request from the in-memory backend only (test/dev hygiene)."""
    if get_backend() != "memory":
        raise PermissionError("Deletion is not permitted against the Databricks approval store.")
    return _MEM_REQUESTS.pop(str(request_id), None) is not None
