"""Databricks-native in-app notifications for the approval workflow.

Primary channel: durable rows in ``workspace.approvals.approval_notifications``
that surface in each user's in-app notification inbox (per-user read state in
``approval_notification_reads``). Notifications are addressed either to a
specific user (``recipient_id``) or to every holder of a persona
(``recipient_persona``), so stage reviewers are notified without enumerating
users at enqueue time.

Publishing is idempotent: every row carries a ``dedupe_key`` and the insert
is a MERGE on that key, so retries and re-renders can never duplicate a
notification. All engine-facing helpers are fail-open — a notification
problem can never block or fail a workflow action.

Optional email: the same rows carry ``email_status`` delivery fields; a
scheduled job can dispatch them over SMTP today (outbox pattern retained in
this module) and over other providers (SendGrid, Brevo, Resend, Microsoft
365) later via the same dispatch job. No provider is required for the
in-app channel to work.

Settings (environment variables or Streamlit secrets):
- NOTIFICATIONS_SMTP_HOST / _PORT / _USER / _PASSWORD / _FROM_ADDRESS
- NOTIFICATIONS_USER_EMAILS: JSON map of user id -> email address
- NOTIFICATIONS_DECISION_RECIPIENTS: JSON map of persona key -> [user ids]
  (email-only; the in-app channel is persona-addressed by default)
- APPROVAL_NOTIFICATIONS_TABLE / APPROVAL_NOTIFICATION_READS_TABLE: table overrides
- APPROVAL_NOTIFICATIONS_OUTBOX_TABLE: email outbox table override
"""

from datetime import datetime, timezone
from email.message import EmailMessage
import json
import os
import smtplib
import ssl
import time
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

NOTIFICATIONS_TABLE = resolve_table_name(
    "APPROVAL_NOTIFICATIONS_TABLE",
    "workspace.approvals.approval_notifications",
)
READS_TABLE = resolve_table_name(
    "APPROVAL_NOTIFICATION_READS_TABLE",
    "workspace.approvals.approval_notification_reads",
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
_MEM_NOTIFICATIONS: Dict[str, Dict[str, Any]] = {}
_MEM_READS: Dict[str, str] = {}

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
    """Clear the in-memory notification stores (tests)."""
    _MEM_OUTBOX.clear()
    _MEM_NOTIFICATIONS.clear()
    _MEM_READS.clear()


reset_notifications = reset_outbox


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
# In-app notification persistence (primary channel)
# ---------------------------------------------------------------------------

NOTIFICATION_FIELDS = (
    "notification_id", "category", "recipient_id", "recipient_persona",
    "title", "body", "request_id", "domain", "link_path", "dedupe_key",
    "email_status", "attempts", "last_error", "sent_at", "created_at",
)

EMAIL_STATUS_NONE = ""

_MERGE_NOTIFICATION_SQL = f"""
MERGE INTO {NOTIFICATIONS_TABLE} AS t
USING (SELECT ? AS dk) AS s
ON t.dedupe_key = s.dk
WHEN NOT MATCHED THEN INSERT
  (notification_id, category, recipient_id, recipient_persona, title, body,
   request_id, domain, link_path, dedupe_key, email_status, attempts,
   last_error, sent_at, created_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
""".strip()

_MERGE_READ_SQL = f"""
MERGE INTO {READS_TABLE} AS t
USING (SELECT ? AS uid, ? AS nid) AS s
ON t.user_id = s.uid AND t.notification_id = s.nid
WHEN NOT MATCHED THEN INSERT (user_id, notification_id, read_at)
VALUES (?, ?, ?)
""".strip()


def _decode_routing(value: Any) -> List[Dict[str, Any]]:
    """Return a stage list whether routing is decoded or a JSON string."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []
    if not isinstance(value, list):
        return []
    return [stage for stage in value if isinstance(stage, dict)]


def publish_notification(
    category: str,
    title: str,
    body: str,
    recipient_id: str = "",
    recipient_persona: str = "",
    request_id: str = "",
    domain: str = "",
    link_path: str = "",
    dedupe_key: str = "",
) -> Optional[Dict[str, Any]]:
    """Idempotently insert one in-app notification row.

    Rows are addressed to a user (``recipient_id``) or to every holder of a
    persona (``recipient_persona``). The insert MERGEs on ``dedupe_key`` so a
    repeated publish of the same logical event is a no-op that returns the
    existing row.
    """
    cleaned_user = str(recipient_id or "").strip()
    cleaned_persona = str(recipient_persona or "").strip()
    if not cleaned_user and not cleaned_persona:
        raise ValueError("Notification must carry a recipient_id or recipient_persona.")
    if cleaned_user and cleaned_user in SYSTEM_RECIPIENT_IDS:
        return None

    key = str(dedupe_key or "").strip() or (
        f"{category}|{str(request_id or '').strip()}|{cleaned_user or cleaned_persona}"
    )
    notification_id = (
        f"ntf_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        f"_{uuid.uuid4().hex[:8]}"
    )
    row: Dict[str, Any] = {
        "notification_id": notification_id,
        "category": str(category or ""),
        "recipient_id": cleaned_user,
        "recipient_persona": cleaned_persona,
        "title": str(title or "")[:500],
        "body": str(body or "")[:10000],
        "request_id": str(request_id or ""),
        "domain": str(domain or ""),
        "link_path": str(link_path or ""),
        "dedupe_key": key,
        "email_status": EMAIL_STATUS_NONE,
        "attempts": 0,
        "last_error": "",
        "sent_at": "",
        "created_at": _now_iso(),
    }
    if approval_store.get_backend() == "memory":
        for existing in _MEM_NOTIFICATIONS.values():
            if str(existing.get("dedupe_key") or "") == key:
                return dict(existing)
        _MEM_NOTIFICATIONS[notification_id] = dict(row)
        return row
    run_mutation(
        _MERGE_NOTIFICATION_SQL,
        [key] + [row[field] for field in NOTIFICATION_FIELDS],
        allowed_tables=(NOTIFICATIONS_TABLE,),
    )
    return row


def notification_exists(dedupe_key: str) -> bool:
    """True when an in-app notification with this dedupe key already exists.

    Lets periodic sweeps (delegation expiry, ...) skip republishing instead
    of relying on the MERGE no-op, so their 'notified' counts are exact.
    Fails open to False: an unreadable store still attempts the idempotent
    publish afterwards.
    """
    key = str(dedupe_key or "").strip()
    if not key:
        return False
    if approval_store.get_backend() == "memory":
        return any(
            str(row.get("dedupe_key") or "") == key
            for row in _MEM_NOTIFICATIONS.values()
        )
    try:
        df = run_query(
            f"SELECT 1 AS found FROM {NOTIFICATIONS_TABLE} "
            f"WHERE dedupe_key = ? LIMIT 1",
            parameters=[key],
        )
        return len(df) > 0
    except Exception:
        return False


def _notification_recipient_filter(persona_keys: List[str]) -> str:
    """Parameterized WHERE clause matching a user or their personas."""
    placeholders = ", ".join("?" for _ in persona_keys)
    persona_clause = (
        f"n.recipient_persona IN ({placeholders})" if persona_keys else "1 = 0"
    )
    return f"(n.recipient_id = ? OR {persona_clause})"


def list_inbox_notifications(
    user_id: str,
    persona_keys: Optional[List[str]] = None,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    """Notifications visible to one user, newest first, with per-user read state.

    Visibility is recipient-level: a row is returned only when it is addressed
    to this exact user id or to a persona the user holds. Read state comes
    from this user's receipts only.
    """
    cleaned_user = str(user_id or "").strip()
    if not cleaned_user:
        return []
    personas = [str(key).strip() for key in (persona_keys or []) if str(key).strip()]
    safe_limit = max(1, int(limit))

    if approval_store.get_backend() == "memory":
        rows = []
        for row in _MEM_NOTIFICATIONS.values():
            visible = (
                str(row.get("recipient_id") or "") == cleaned_user
                or str(row.get("recipient_persona") or "") in personas
            )
            if not visible:
                continue
            out = dict(row)
            out["my_read_at"] = _MEM_READS.get(f"{cleaned_user}::{row['notification_id']}", "")
            rows.append(out)
        rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        return rows[:safe_limit]

    where = _notification_recipient_filter(personas)
    df = run_query(
        f"SELECT n.*, r.read_at AS my_read_at FROM {NOTIFICATIONS_TABLE} n "
        f"LEFT JOIN {READS_TABLE} r "
        f"ON r.notification_id = n.notification_id AND r.user_id = ? "
        f"WHERE {where} ORDER BY n.created_at DESC LIMIT {safe_limit}",
        parameters=[cleaned_user, cleaned_user] + personas,
    )
    return [dict(row) for _, row in df.iterrows()]


def unread_count(user_id: str, persona_keys: Optional[List[str]] = None) -> int:
    """Number of visible, unread notifications for one user (badge count)."""
    rows = list_inbox_notifications(user_id, persona_keys, limit=500)
    return sum(1 for row in rows if not str(row.get("my_read_at") or "").strip())


def _notification_is_visible(
    notification_id: str, user_id: str, persona_keys: List[str]
) -> bool:
    """Return True when one notification row is addressed to this user."""
    cleaned_id = str(notification_id or "").strip()
    if not cleaned_id:
        return False
    if approval_store.get_backend() == "memory":
        row = _MEM_NOTIFICATIONS.get(cleaned_id)
        if row is None:
            return False
        return (
            str(row.get("recipient_id") or "") == user_id
            or str(row.get("recipient_persona") or "") in persona_keys
        )
    df = run_query(
        f"SELECT recipient_id, recipient_persona FROM {NOTIFICATIONS_TABLE} "
        f"WHERE notification_id = ?",
        parameters=[cleaned_id],
    )
    if df.empty:
        return False
    row = dict(df.iloc[0])
    return (
        str(row.get("recipient_id") or "") == user_id
        or str(row.get("recipient_persona") or "") in persona_keys
    )


def mark_notification_read(
    notification_id: str,
    user_id: str,
    persona_keys: Optional[List[str]] = None,
) -> bool:
    """Record this user's read receipt for one visible notification.

    Returns False when the notification does not exist or is not addressed to
    this user (recipient-level authorization) — other users' receipts can
    never be written through this API.
    """
    cleaned_user = str(user_id or "").strip()
    personas = [str(key).strip() for key in (persona_keys or []) if str(key).strip()]
    if not cleaned_user:
        return False
    if not _notification_is_visible(str(notification_id or ""), cleaned_user, personas):
        return False
    receipt = f"{cleaned_user}::{str(notification_id).strip()}"
    if approval_store.get_backend() == "memory":
        _MEM_READS[receipt] = _now_iso()
        return True
    # The reads MERGE binds five '?' markers: two build the USING source row
    # and three feed the INSERT VALUES clause, so each id is passed twice —
    # exactly one bound parameter per marker, mirroring the requests MERGE
    # convention (regression tests assert this).
    nid = str(notification_id).strip()
    run_mutation(
        _MERGE_READ_SQL,
        [cleaned_user, nid, cleaned_user, nid, _now_iso()],
        allowed_tables=(READS_TABLE,),
    )
    return True


def mark_all_read(
    user_id: str,
    persona_keys: Optional[List[str]] = None,
) -> int:
    """Mark every visible unread notification for one user as read."""
    marked = 0
    for row in list_inbox_notifications(user_id, persona_keys, limit=500):
        if str(row.get("my_read_at") or "").strip():
            continue
        if mark_notification_read(str(row.get("notification_id") or ""), user_id, persona_keys):
            marked += 1
    return marked


# ---------------------------------------------------------------------------
# Header badge helpers (session-cached unread count)
# ---------------------------------------------------------------------------


def notification_actor_id(auth_ctx: Any) -> str:
    """Actor id for an AuthorizationContext.

    Mirrors utils.approvals._actor_id; duplicated here because approvals
    imports this module (an import cycle the other way is not possible).
    """
    identity = getattr(auth_ctx, "identity", None)
    if identity is None:
        return ""
    user_id = str(getattr(identity, "user_id", "") or "")
    if user_id:
        return user_id
    return str(getattr(identity, "cache_key", "") or "")[:10]


def _unread_cache_key(user_id: str) -> str:
    return f"_notif_unread_{user_id}"


def unread_count_cached(
    auth_ctx: Any, ttl_seconds: float = 60.0
) -> Optional[int]:
    """Unread badge count with a short session TTL; fail-open (None on error).

    Rendering the bell must never break a page, and the badge should not query
    the notification store on every rerun — a per-user session cache with a
    short TTL keeps both properties.
    """
    try:
        user_id = notification_actor_id(auth_ctx)
        if not user_id:
            return None
        personas = [
            str(getattr(p, "key", "") or "")
            for p in (getattr(auth_ctx, "authorized_personas", None) or ())
        ]
        personas = [p for p in personas if p]
        cache_key = _unread_cache_key(user_id)
        now = time.time()
        cached = st.session_state.get(cache_key)
        if isinstance(cached, dict) and now - float(cached.get("ts") or 0) < ttl_seconds:
            return int(cached.get("count") or 0)
        count = unread_count(user_id, personas)
        st.session_state[cache_key] = {"ts": now, "count": count}
        return count
    except Exception as exc:
        record_event(
            category="workflow_notification",
            target="",
            status="warning",
            duration_ms=0.0,
            detail=f"unread_count_failed reason={type(exc).__name__}",
        )
        return None


def clear_unread_cache(auth_ctx: Any) -> None:
    """Drop the cached badge count (e.g. after the user reads notifications)."""
    try:
        user_id = notification_actor_id(auth_ctx)
        if user_id:
            st.session_state.pop(_unread_cache_key(user_id), None)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Outbox persistence (optional email channel; mirrors approval_store patterns)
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


class DeliveryChannel:
    """Interface for an optional email delivery provider (adapter seam).

    In-app notifications are the primary channel; email remains an optional
    secondary channel. Keeping delivery behind this small interface lets a
    future provider (SendGrid, Brevo, Resend, Microsoft Graph, ...) plug in
    without touching the outbox drain or retry logic.
    """

    name: str = "abstract"

    def is_configured(self) -> bool:
        """True when the provider has everything it needs to deliver."""
        raise NotImplementedError

    def deliver(self, to_email: str, subject: str, body: str) -> None:
        """Deliver one message; raise on failure so the drain can retry."""
        raise NotImplementedError


class SmtpDeliveryChannel(DeliveryChannel):
    """Deliver over SMTP using the NOTIFICATIONS_SMTP_* settings."""

    name = "smtp"

    def __init__(self, settings: Optional[Dict[str, str]] = None):
        self._settings = settings

    def is_configured(self) -> bool:
        settings = self._settings if self._settings is not None else smtp_settings()
        return settings is not None

    def deliver(self, to_email: str, subject: str, body: str) -> None:
        settings = self._settings if self._settings is not None else smtp_settings()
        if settings is None:
            raise RuntimeError("SMTP delivery channel is not configured.")
        _smtp_sender(settings)(to_email, subject, body)


def resolve_delivery_channel(
    settings: Optional[Dict[str, str]] = None,
) -> Optional[DeliveryChannel]:
    """Select the email delivery channel from NOTIFICATIONS_EMAIL_CHANNEL.

    Defaults to SMTP. 'none' / 'disabled' / 'off' turns email delivery off
    (the in-app channel keeps working). An unknown name is logged and
    treated as disabled rather than guessing a provider.
    """
    raw = str(_config_value("NOTIFICATIONS_EMAIL_CHANNEL", "smtp") or "smtp").strip().lower()
    if raw in ("", "smtp"):
        return SmtpDeliveryChannel(settings)
    if raw in ("none", "disabled", "off"):
        return None
    record_event(
        category="workflow_notification",
        target="",
        status="warning",
        duration_ms=0.0,
        detail=f"unknown_email_channel name={raw}",
    )
    return None


def send_pending_notifications(
    limit: int = 100,
    sender: Optional[Callable[[str, str, str], None]] = None,
    settings: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Drain the outbox: attempt delivery of pending notifications.

    Returns a summary for job logging. Delivery goes through the resolved
    DeliveryChannel (SMTP by default) or an injected sender. When email is
    not configured (and no sender is injected), rows are left untouched so
    they can be delivered once configuration exists. A row without a
    resolvable recipient email is marked 'failed'; a row whose delivery
    raises stays 'pending' (retryable) until ``MAX_SEND_ATTEMPTS`` is
    reached, then 'failed'.
    """
    resolved_channel = (
        SmtpDeliveryChannel(settings)
        if settings is not None
        else resolve_delivery_channel()
    )
    rows = load_pending_notifications(limit)
    configured = sender is not None or (
        resolved_channel is not None and resolved_channel.is_configured()
    )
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

    deliver = sender if sender is not None else resolved_channel.deliver  # type: ignore[union-attr]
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


def _fail_open_publish(
    category: str, **context: Any
) -> Optional[Dict[str, Any]]:
    """Publish an in-app notification that can never break the workflow."""
    try:
        return publish_notification(category, **context)
    except Exception as exc:
        record_event(
            category="workflow_notification",
            target=str(context.get("request_id") or ""),
            status="warning",
            duration_ms=0.0,
            detail=(
                f"publish_failed category={category} reason={type(exc).__name__}"
            ),
        )
        return None


APPROVAL_INBOX_LINK = "pages/09_Approval_Inbox.py"


def queue_decision_notice(
    recipient_id: str,
    title: str,
    status_label: str,
    actor_name: str,
    comment: str = "",
    on_behalf_of_name: str = "",
    request_id: str = "",
    domain: str = "",
    dedupe_key: str = "",
) -> Optional[Dict[str, Any]]:
    """Notify the submitter (in-app) that a decision was recorded on their request."""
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
    return _fail_open_publish(
        "decision_recorded",
        recipient_id=recipient_id,
        title=f"[Approvals] {title} — {status_label}",
        body="\n".join(body),
        request_id=request_id,
        domain=domain,
        link_path=APPROVAL_INBOX_LINK,
        dedupe_key=dedupe_key or f"decision_recorded|{request_id}|{recipient_id}",
    )


def queue_stage_entered_notice(
    record: Dict[str, Any],
    request_id: str,
    domain: str,
) -> None:
    """Notify every reviewer persona of a stage the request just entered.

    Persona-addressed: every holder of the stage's personas sees the row in
    their inbox. Deduped per (request, stage, persona, transition epoch) so
    re-renders never duplicate while a later re-entry (resubmission, stage
    advance) legitimately notifies again.
    """
    routing = _decode_routing(record.get("routing"))
    stage_idx = int(record.get("current_stage") or 0)
    if not (0 <= stage_idx < len(routing)):
        return
    stage = routing[stage_idx]
    stage_key = str(stage.get("key") or "")
    title = str((record.get("payload") or {}).get("title") or request_id)
    # Transition epoch: the number of audit events already recorded for the
    # request. It strictly increases with every workflow transition (submit,
    # stage advance, resubmit) even when several happen within the same
    # second, so re-entry genuinely re-notifies while a repeated call for
    # the same transition still dedupes.
    try:
        epoch = str(len(approval_store.load_events(request_id)))
    except Exception:
        epoch = str(record.get("updated_at") or record.get("created_at") or "")
    body_lines = [
        f"'{title}' has entered the '{stage.get('label') or stage_key}' stage and awaits your review.",
        f"Domain: {domain}",
    ]
    for persona_key in stage.get("personas") or []:
        _fail_open_publish(
            "stage_entered",
            recipient_persona=str(persona_key),
            title=f"[Approvals] '{title}' awaits your review",
            body="\n".join(body_lines),
            request_id=request_id,
            domain=domain,
            link_path=APPROVAL_INBOX_LINK,
            dedupe_key=f"stage_entered|{request_id}|{stage_key}|{persona_key}|{epoch}",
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
    dedupe_key: str = "",
) -> Optional[Dict[str, Any]]:
    """Notify the delegate (in-app) that stage approval authority was granted to them."""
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
    return _fail_open_publish(
        "delegation_granted",
        recipient_id=to_user_id,
        title="[Approvals] Delegated stage authority granted to you",
        body="\n".join(body),
        request_id=request_id,
        domain=domain,
        link_path=APPROVAL_INBOX_LINK,
        dedupe_key=dedupe_key or f"delegation_granted|{domain}|{stage_key}|{to_user_id}",
    )


def queue_delegation_revoked(
    to_user_id: str,
    to_user_name: str,
    from_user_name: str,
    domain: str,
    stage_key: str,
    request_id: str = "",
    dedupe_key: str = "",
) -> Optional[Dict[str, Any]]:
    """Notify the delegate (in-app) that a delegation was revoked."""
    body = [
        f"{from_user_name} revoked a stage approval delegation previously granted to you.",
        f"Domain: {domain} · Stage: {stage_key}",
    ]
    if request_id:
        body.append(f"Request: {request_id}")
    return _fail_open_publish(
        "delegation_revoked",
        recipient_id=to_user_id,
        title="[Approvals] Delegated stage authority revoked",
        body="\n".join(body),
        request_id=request_id,
        domain=domain,
        link_path=APPROVAL_INBOX_LINK,
        dedupe_key=dedupe_key
        or f"delegation_revoked|{domain}|{stage_key}|{to_user_id}",
    )


def queue_delegation_expiring(
    recipient_id: str,
    to_user_name: str,
    from_user_name: str,
    domain: str,
    stage_key: str,
    expires_at: str,
    days_left: int,
    dedupe_key: str = "",
) -> Optional[Dict[str, Any]]:
    """Notify one party (in-app) that a delegation expires soon.

    Used by the daily expiry sweep for both the delegate and the delegator;
    the caller supplies the recipient and a day-scoped dedupe key.
    """
    try:
        days = int(days_left)
    except (TypeError, ValueError):
        days = 0
    when = "today" if days <= 0 else f"in {days} day" + ("s" if days != 1 else "")
    body = [
        f"A stage approval delegation from {from_user_name} to {to_user_name} expires {when}.",
        f"Domain: {domain} · Stage: {stage_key}",
        f"Expires at: {expires_at} (UTC)",
        "Renew the delegation before it expires, or stage authority returns to the original holder.",
    ]
    return _fail_open_publish(
        "delegation_expiring",
        recipient_id=recipient_id,
        title="[Approvals] Delegated stage authority expires soon",
        body="\n".join(body),
        domain=domain,
        link_path=APPROVAL_INBOX_LINK,
        dedupe_key=dedupe_key,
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
    reopen: bool = False,
) -> Optional[Dict[str, Any]]:
    """Notify a persona (in-app) that a rule-based proposal is open for review.

    Persona-addressed: every holder of ``persona_key`` sees the row. Seeded
    once per newly opened proposal (the pending request dedupes re-renders);
    an Undo reset re-opens it and notifies again via ``reopen=True``.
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

    key = f"decision_queue_proposal|{item_id}|{persona_key}"
    if reopen:
        key = f"{key}|reopen-{_now_iso()}"
    return _fail_open_publish(
        "decision_queue_proposal",
        recipient_persona=str(persona_key),
        title=f"[Decision Queue] New proposal awaiting review: {title}",
        body="\n".join(lines),
        request_id=f"decision_queue::{item_id}",
        domain="decision_queue",
        link_path=str(item.get("page_path") or ""),
        dedupe_key=key,
    )


def queue_decision_queue_resolution(
    persona_key: str,
    item: Dict[str, Any],
    action: str,
    role: str,
    date_txt: str = "",
    comment: str = "",
) -> Optional[Dict[str, Any]]:
    """Notify a persona (in-app) that a proposal was signed off."""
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

    return _fail_open_publish(
        "decision_queue_resolution",
        recipient_persona=str(persona_key),
        title=f"[Decision Queue] {title} — {label}",
        body="\n".join(lines),
        request_id=f"decision_queue::{item_id}",
        domain="decision_queue",
        link_path=str(item.get("page_path") or ""),
        dedupe_key=(
            f"decision_queue_resolution|{item_id}|{persona_key}|{action}"
            f"|{_now_iso()}"
        ),
    )
