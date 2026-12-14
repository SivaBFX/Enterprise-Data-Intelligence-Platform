"""Transactional email notifications for the approval workflow (outbox pattern).

The approval engine never sends email inline. It appends durable rows to
``workspace.approvals.approval_notifications_outbox`` (enqueue), and a
scheduled job drains the outbox over SMTP (``send_pending_notifications``).
This keeps the Streamlit request path fast, makes delivery retryable and
auditable, and guarantees a notification problem can never block or fail a
workflow action — every engine-facing helper here is fail-open.

Settings (environment variables or Streamlit secrets):
- NOTIFICATIONS_SMTP_HOST / _PORT / _USER / _PASSWORD / _FROM_ADDRESS
- NOTIFICATIONS_USER_EMAILS: JSON map of user id -> email address
- NOTIFICATIONS_DECISION_RECIPIENTS: JSON map of persona key -> [user ids]
  emailed when decision-queue proposals open or get signed off
- APPROVAL_NOTIFICATIONS_OUTBOX_TABLE: override the outbox table name
"""

from datetime import datetime, timezone
from email.message import EmailMessage
import json
import os
import smtplib
import ssl
from typing import Any, Callable, Dict, List, Optional
import uuid

import streamlit as st

from utils import approval_store
from utils.database import resolve_table_name, run_mutation, run_query
from utils.monitoring import record_event

OUTBOX_TABLE = resolve_table_name(
    "APPROVAL_NOTIFICATIONS_OUTBOX_TABLE",
    "workspace.approvals.approval_notifications_outbox",
)

STATUS_PENDING = "pending"
STATUS_SENT = "sent"
STATUS_FAILED = "failed"

# A row that keeps failing delivery is parked as 'failed' after this many
# attempts; admin tooling can reset such rows to 'pending' to requeue them.
MAX_SEND_ATTEMPTS = 3

# System actors never receive email.
SYSTEM_RECIPIENT_IDS = frozenset({"gold_monitor"})

_MEM_OUTBOX: Dict[str, Dict[str, Any]] = {}

OUTBOX_FIELDS = (
    "notification_id", "category", "recipient_id", "recipient_email",
    "recipient_name", "subject", "body", "request_id", "domain",
    "status", "attempts", "last_error", "created_at", "sent_at",
)

_INSERT_OUTBOX_SQL = f"""
INSERT INTO {OUTBOX_TABLE}
  (notification_id, category, recipient_id, recipient_email, recipient_name,
   subject, body, request_id, domain, status, attempts, last_error,
   created_at, sent_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""".strip()

_MERGE_OUTBOX_STATUS_SQL = f"""
MERGE INTO {OUTBOX_TABLE} AS t
USING (SELECT ? AS nid) AS s
ON t.notification_id = s.nid
WHEN MATCHED THEN UPDATE SET
  status = ?,
  attempts = ?,
  last_error = ?,
  sent_at = ?
""".strip()


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def reset_outbox() -> None:
    """Clear the in-memory outbox (tests)."""
    _MEM_OUTBOX.clear()


def _config_value(key: str, default: str = "") -> str:
    """Read a setting from the environment, then Streamlit secrets."""
    value = os.environ.get(key)
    if not value:
        try:
            value = st.secrets.get(key, "")
        except BaseException:
            value = ""
    return str(value or "").strip() or default


def smtp_settings() -> Optional[Dict[str, str]]:
    """SMTP connection settings, or None when notifications are not configured."""
    host = _config_value("NOTIFICATIONS_SMTP_HOST")
    if not host:
        return None
    user = _config_value("NOTIFICATIONS_SMTP_USER")
    return {
        "host": host,
        "port": int(_config_value("NOTIFICATIONS_SMTP_PORT", "587")),
        "user": user,
        "password": _config_value("NOTIFICATIONS_SMTP_PASSWORD"),
        "from_address": _config_value(
            "NOTIFICATIONS_SMTP_FROM_ADDRESS", user or "approvals@localhost"
        ),
    }


def _user_email_map() -> Dict[str, str]:
    raw = _config_value("NOTIFICATIONS_USER_EMAILS")
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {
        str(key): str(email)
        for key, email in parsed.items()
        if key and email
    }


def recipient_email_for(user_id: str) -> str:
    """Best-effort email lookup for a workspace user id."""
    return _user_email_map().get(str(user_id or "").strip(), "")


# ---------------------------------------------------------------------------
# Outbox persistence (mirrors utils.approval_store patterns)
# ---------------------------------------------------------------------------


def enqueue_notification(
    category: str,
    recipient_id: str,
    subject: str,
    body: str,
    recipient_email: str = "",
    recipient_name: str = "",
    request_id: str = "",
    domain: str = "",
) -> Optional[Dict[str, Any]]:
    """Append one pending notification to the durable outbox."""
    cleaned_recipient = str(recipient_id or "").strip()
    if not cleaned_recipient:
        raise ValueError("Notification must carry a non-empty 'recipient_id'.")
    if cleaned_recipient in SYSTEM_RECIPIENT_IDS:
        return None

    notification_id = (
        f"ntf_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        f"_{uuid.uuid4().hex[:8]}"
    )
    row: Dict[str, Any] = {
        "notification_id": notification_id,
        "category": str(category or ""),
        "recipient_id": cleaned_recipient,
        "recipient_email": str(recipient_email or ""),
        "recipient_name": str(recipient_name or ""),
        "subject": str(subject or "")[:500],
        "body": str(body or "")[:10000],
        "request_id": str(request_id or ""),
        "domain": str(domain or ""),
        "status": STATUS_PENDING,
        "attempts": 0,
        "last_error": "",
        "created_at": _now_iso(),
        "sent_at": "",
    }
    if approval_store.get_backend() == "memory":
        _MEM_OUTBOX[notification_id] = dict(row)
        return row
    run_mutation(
        _INSERT_OUTBOX_SQL,
        [
            int(row[field]) if field == "attempts" else row[field]
            for field in OUTBOX_FIELDS
        ],
        allowed_tables=(OUTBOX_TABLE,),
    )
    return row


def load_pending_notifications(limit: int = 100) -> List[Dict[str, Any]]:
    """Load pending outbox rows, oldest first."""
    safe_limit = max(1, int(limit))
    if approval_store.get_backend() == "memory":
        rows = [
            dict(row) for row in _MEM_OUTBOX.values()
            if row.get("status") == STATUS_PENDING
        ]
    else:
        df = run_query(
            f"SELECT * FROM {OUTBOX_TABLE} WHERE status = ? "
            f"ORDER BY created_at ASC LIMIT {safe_limit}",
            parameters=[STATUS_PENDING],
        )
        rows = [dict(row) for _, row in df.iterrows()]
    rows.sort(key=lambda row: str(row.get("created_at") or ""))
    return rows[:safe_limit]


def _mark_notification(
    row: Dict[str, Any], status: str, last_error: str = ""
) -> None:
    """Record a delivery attempt outcome for one outbox row."""
    notification_id = str(row.get("notification_id") or "")
    attempts = int(row.get("attempts") or 0) + 1
    sent_at = _now_iso() if status == STATUS_SENT else ""
    if approval_store.get_backend() == "memory":
        current = _MEM_OUTBOX.get(notification_id)
        if current is not None:
            current.update({
                "status": status,
                "attempts": attempts,
                "last_error": last_error[:500],
                "sent_at": sent_at,
            })
        return
    run_mutation(
        _MERGE_OUTBOX_STATUS_SQL,
        [notification_id, status, attempts, last_error[:500], sent_at],
        allowed_tables=(OUTBOX_TABLE,),
    )


# ---------------------------------------------------------------------------
# Delivery (SMTP)
# ---------------------------------------------------------------------------


def _smtp_sender(settings: Dict[str, str]) -> Callable[[str, str, str], None]:
    """Build a sender callable that delivers one message over SMTP."""

    def _send(to_email: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = settings["from_address"]
        message["To"] = to_email
        message["Subject"] = subject
        message.set_content(body)
        with smtplib.SMTP(settings["host"], settings["port"], timeout=15) as server:
            server.starttls(context=ssl.create_default_context())
            if settings["user"] and settings["password"]:
                server.login(settings["user"], settings["password"])
            server.send_message(message)

    return _send


def send_pending_notifications(
    limit: int = 100,
    sender: Optional[Callable[[str, str, str], None]] = None,
    settings: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Drain the outbox: attempt delivery of pending notifications.

    Returns a summary for job logging. When SMTP is not configured (and no
    sender is injected), rows are left untouched so they can be delivered
    once configuration exists. A row without a resolvable recipient email is
    marked 'failed'; a row whose delivery raises stays 'pending' (retryable)
    until ``MAX_SEND_ATTEMPTS`` is reached, then 'failed'.
    """
    resolved_settings = settings or smtp_settings()
    rows = load_pending_notifications(limit)
    configured = sender is not None or resolved_settings is not None
    summary: Dict[str, Any] = {
        "smtp_configured": configured,
        "considered": len(rows),
        "sent": 0,
        "failed": 0,
        "left_pending": 0,
    }
    if not configured:
        summary["left_pending"] = len(rows)
        return summary

    deliver = sender if sender is not None else _smtp_sender(resolved_settings)  # type: ignore[arg-type]
    for row in rows:
        to_email = (
            str(row.get("recipient_email") or "")
            or recipient_email_for(str(row.get("recipient_id") or ""))
        )
        if not to_email:
            _mark_notification(
                row,
                STATUS_FAILED,
                last_error=(
                    f"No recipient email for user '{row.get('recipient_id')}'; "
                    "add one via NOTIFICATIONS_USER_EMAILS."
                ),
            )
            summary["failed"] += 1
            continue
        try:
            deliver(to_email, str(row.get("subject") or ""), str(row.get("body") or ""))
            _mark_notification(row, STATUS_SENT)
            summary["sent"] += 1
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"
            if int(row.get("attempts") or 0) + 1 >= MAX_SEND_ATTEMPTS:
                _mark_notification(row, STATUS_FAILED, last_error=reason)
                summary["failed"] += 1
            else:
                _mark_notification(row, STATUS_PENDING, last_error=reason)
                summary["left_pending"] += 1
    return summary


# ---------------------------------------------------------------------------
# Engine-facing fail-open helpers (never raise into the workflow action)
# ---------------------------------------------------------------------------


def _fail_open_enqueue(
    category: str, **context: Any
) -> Optional[Dict[str, Any]]:
    try:
        return enqueue_notification(category, **context)
    except Exception as exc:
        record_event(
            category="workflow_notification",
            target=str(context.get("request_id") or ""),
            status="warning",
            duration_ms=0.0,
            detail=(
                f"enqueue_failed category={category} reason={type(exc).__name__}"
            ),
        )
        return None


def queue_decision_notice(
    recipient_id: str,
    title: str,
    status_label: str,
    actor_name: str,
    comment: str = "",
    on_behalf_of_name: str = "",
    request_id: str = "",
    domain: str = "",
) -> Optional[Dict[str, Any]]:
    """Notify the submitter that a decision was recorded on their request."""
    body = [
        f"A decision was recorded on your request '{title}'.",
        f"Decision: {status_label}",
        f"By: {actor_name}"
        + (f" (on behalf of {on_behalf_of_name})" if on_behalf_of_name else ""),
    ]
    if comment:
        body.append(f"Comment: {comment}")
    if request_id:
        body.append(f"Request: {request_id}")
    return _fail_open_enqueue(
        "decision_recorded",
        recipient_id=recipient_id,
        subject=f"[Approvals] {title} — {status_label}",
        body="\n".join(body),
        request_id=request_id,
        domain=domain,
    )


def queue_delegation_granted(
    to_user_id: str,
    to_user_name: str,
    from_user_name: str,
    domain: str,
    stage_key: str,
    scope_desc: str,
    limit_desc: str,
    expires_desc: str,
    reason: str = "",
    request_id: str = "",
) -> Optional[Dict[str, Any]]:
    """Notify the delegate that stage approval authority was granted to them."""
    body = [
        f"{from_user_name} delegated stage approval authority to you.",
        f"Domain: {domain} · Stage: {stage_key}",
        f"Scope: {scope_desc}",
        f"Limits: {limit_desc} · {expires_desc}",
    ]
    if reason:
        body.append(f"Reason: {reason}")
    if request_id:
        body.append(f"Request: {request_id}")
    return _fail_open_enqueue(
        "delegation_granted",
        recipient_id=to_user_id,
        recipient_name=to_user_name,
        subject="[Approvals] Delegated stage authority granted to you",
        body="\n".join(body),
        request_id=request_id,
        domain=domain,
    )


def queue_delegation_revoked(
    to_user_id: str,
    to_user_name: str,
    from_user_name: str,
    domain: str,
    stage_key: str,
    request_id: str = "",
) -> Optional[Dict[str, Any]]:
    """Notify the delegate that a delegation was revoked."""
    body = [
        f"{from_user_name} revoked a stage approval delegation previously granted to you.",
        f"Domain: {domain} · Stage: {stage_key}",
    ]
    if request_id:
        body.append(f"Request: {request_id}")
    return _fail_open_enqueue(
        "delegation_revoked",
        recipient_id=to_user_id,
        recipient_name=to_user_name,
        subject="[Approvals] Delegated stage authority revoked",
        body="\n".join(body),
        request_id=request_id,
        domain=domain,
    )


# ---------------------------------------------------------------------------
# Decision Queue notifications (rule-based proposals on persona pages)
# ---------------------------------------------------------------------------

_DECISION_QUEUE_RESOLUTION_LABELS = {
    "approve": "Approved",
    "reject": "Rejected",
    "defer": "Deferred",
}


def decision_queue_recipients(persona_key: str) -> List[str]:
    """Configured notification recipients (user ids) for a decision-queue persona."""
    raw = _config_value("NOTIFICATIONS_DECISION_RECIPIENTS")
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, dict):
        return []
    value = parsed.get(str(persona_key or ""), [])
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    return [str(user_id).strip() for user_id in value if str(user_id).strip()]


def queue_decision_queue_proposal(
    persona_key: str,
    item: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Notify a persona's configured recipients that a proposal is open for review.

    Called once per newly seeded decision-queue proposal; re-renders of the
    same proposal do not notify again (the seeded pending request dedupes).
    """
    item_id = str(item.get("id") or "")
    title = str(item.get("title") or item_id or "Decision proposal")
    lines = ["A new rule-based decision proposal is open for review.", f"Title: {title}"]
    for label, key in (
        ("Owner", "owner"),
        ("Summary", "summary"),
        ("Impact", "impact"),
        ("Threshold", "threshold"),
        ("Suggested guardrail", "guardrail"),
    ):
        value = str(item.get(key) or "").strip()
        if value:
            lines.append(f"{label}: {value}")
    page_label = str(item.get("page_label") or "").strip()
    if page_label:
        lines.append(f"Review it on: {page_label}")

    rows: List[Dict[str, Any]] = []
    for recipient_id in decision_queue_recipients(persona_key):
        row = _fail_open_enqueue(
            "decision_queue_proposal",
            recipient_id=recipient_id,
            subject=f"[Decision Queue] New proposal awaiting review: {title}",
            body="\n".join(lines),
            request_id=f"decision_queue::{item_id}",
            domain="decision_queue",
        )
        if row is not None:
            rows.append(row)
    return rows


def queue_decision_queue_resolution(
    persona_key: str,
    item: Dict[str, Any],
    action: str,
    role: str,
    date_txt: str = "",
    comment: str = "",
) -> List[Dict[str, Any]]:
    """Notify a persona's configured recipients that a proposal was signed off."""
    item_id = str(item.get("id") or "")
    title = str(item.get("title") or item_id or "Decision proposal")
    label = _DECISION_QUEUE_RESOLUTION_LABELS.get(str(action or ""), str(action or "updated"))
    lines = [
        f"'{title}' was {label.lower()} in the decision queue.",
        f"By: {role}",
    ]
    if date_txt:
        lines.append(f"Review by: {date_txt}")
    if comment:
        lines.append(f"Comment: {comment}")

    rows: List[Dict[str, Any]] = []
    for recipient_id in decision_queue_recipients(persona_key):
        row = _fail_open_enqueue(
            "decision_queue_resolution",
            recipient_id=recipient_id,
            subject=f"[Decision Queue] {title} — {label}",
            body="\n".join(lines),
            request_id=f"decision_queue::{item_id}",
            domain="decision_queue",
        )
        if row is not None:
            rows.append(row)
    return rows
