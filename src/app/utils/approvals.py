"""Domain-scoped, multi-stage approval workflow engine with shared persistent state.

Strict placement:
- CapEx Approvals: ``pages/05_Investment_CapEx.py`` only
- Extraordinary Maintenance Authorizations: ``pages/04_Maintenance_Intelligence.py`` only
- Property Corrective Action Plans: ``pages/02_Property_Intelligence.py`` only
- The unified reviewer inbox: ``pages/09_Approval_Inbox.py`` only

Never rendered on Executive Overview Home Decision Brief / Inspection drawers,
Market Intelligence, Performance Analytics, AI Assistant, or Platform Health pages.

Redesign (v2):
- Workflow state is persisted in Unity Catalog via ``utils.approval_store``
  (Delta tables, append-only audit events) and shared across reviewers,
  submitters, and sessions.
- Routing is config-driven multi-stage: amount tiers resolve a chain of
  approval stages, each with a persona set and quorum of distinct approvers.
- Lifecycle actions: approve (stage/quorum aware), reject, request_changes,
  resubmit, withdraw (submitter), delegate (stage authority to a named user),
  and automatic expiry past the SLA window.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import html
import re
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

import pandas as pd
import streamlit as st

from utils import approval_store
from utils.authorization import AuthorizationContext
from utils.database import coerce_numeric
from utils.monitoring import record_event
from utils.ui import TONE_STYLES, render_empty_state, render_section_header, status_badge_html

DOMAIN_CAPEX = "capex"
DOMAIN_MAINTENANCE = "maintenance"
DOMAIN_CORRECTIVE_ACTION = "corrective_action"

DOMAIN_TO_PAGE: Dict[str, str] = {
    DOMAIN_CAPEX: "pages/05_Investment_CapEx.py",
    DOMAIN_MAINTENANCE: "pages/04_Maintenance_Intelligence.py",
    DOMAIN_CORRECTIVE_ACTION: "pages/02_Property_Intelligence.py",
}

DOMAIN_LABELS: Dict[str, str] = {
    DOMAIN_CAPEX: "CapEx Investment",
    DOMAIN_MAINTENANCE: "Extraordinary Maintenance",
    DOMAIN_CORRECTIVE_ACTION: "Corrective Action Plan",
}

DOMAIN_REVIEW_PERSONAS: Dict[str, FrozenSet[str]] = {
    DOMAIN_CAPEX: frozenset({"portfolio_exec", "maintenance_capex"}),
    DOMAIN_MAINTENANCE: frozenset({"maintenance_capex", "portfolio_exec"}),
    DOMAIN_CORRECTIVE_ACTION: frozenset({"asset_manager", "portfolio_exec"}),
}

DOMAIN_SUBMIT_PERSONAS: Dict[str, FrozenSet[str]] = {
    DOMAIN_CAPEX: frozenset({"portfolio_exec", "maintenance_capex"}),
    DOMAIN_MAINTENANCE: frozenset({"maintenance_capex"}),
    DOMAIN_CORRECTIVE_ACTION: frozenset({"asset_manager"}),
}

# ---------------------------------------------------------------------------
# Thresholds & routing configuration
# ---------------------------------------------------------------------------

CAPEX_SIGNIFICANT_THRESHOLD = 15000.0
CAPEX_EXEC_APPROVAL_THRESHOLD = 25000.0
CAPEX_EXEC_QUORUM_THRESHOLD = 100000.0

MAINT_UNIT_COST_THRESHOLD = 1500.0
MAINT_TOTAL_SPEND_THRESHOLD = 25000.0
MAINT_EXEC_APPROVAL_THRESHOLD = 50000.0
MAINT_SLA_ESCALATION_DAYS = 10.0
MAINT_SLA_BACKLOG_MIN = 3

CORRECTIVE_OCCUPANCY_THRESHOLD = 85.0
CORRECTIVE_OPEX_THRESHOLD = 45.0
CORRECTIVE_CRITICAL_OCCUPANCY = 75.0

APPROVAL_EXPIRY_DAYS = 14


@dataclass(frozen=True)
class ApprovalStage:
    """One link in a domain approval chain: who may act and how many must sign."""

    key: str
    label: str
    personas: FrozenSet[str]
    quorum: int = 1

    def as_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "personas": sorted(self.personas),
            "quorum": self.quorum,
        }


def _capex_stages(amount: float) -> List[ApprovalStage]:
    if amount >= CAPEX_EXEC_QUORUM_THRESHOLD:
        return [
            ApprovalStage("operational_review", "Operational Review", frozenset({"maintenance_capex"}), 1),
            ApprovalStage("exec_signoff", "Executive Sign-off", frozenset({"portfolio_exec"}), 2),
        ]
    if amount >= CAPEX_EXEC_APPROVAL_THRESHOLD:
        return [
            ApprovalStage("operational_review", "Operational Review", frozenset({"maintenance_capex"}), 1),
            ApprovalStage("exec_signoff", "Executive Sign-off", frozenset({"portfolio_exec"}), 1),
        ]
    return [
        ApprovalStage("governance_review", "Governance Review", frozenset({"maintenance_capex", "portfolio_exec"}), 1),
    ]


def _maintenance_stages(amount: float) -> List[ApprovalStage]:
    if amount >= MAINT_EXEC_APPROVAL_THRESHOLD:
        return [
            ApprovalStage("ops_review", "Operations Review", frozenset({"maintenance_capex"}), 1),
            ApprovalStage("exec_signoff", "Executive Sign-off", frozenset({"portfolio_exec"}), 1),
        ]
    return [ApprovalStage("ops_review", "Operations Review", frozenset({"maintenance_capex"}), 1)]


def _corrective_stages(item: Dict[str, Any]) -> List[ApprovalStage]:
    is_critical = bool(item.get("priority") == "Critical")
    if is_critical:
        return [
            ApprovalStage("asset_review", "Asset Manager Review", frozenset({"asset_manager"}), 1),
            ApprovalStage("exec_signoff", "Executive Sign-off", frozenset({"portfolio_exec"}), 1),
        ]
    return [ApprovalStage("asset_review", "Asset Manager Review", frozenset({"asset_manager"}), 1)]


def resolve_stages(domain: str, request_item: Dict[str, Any]) -> List[ApprovalStage]:
    """Resolve the ordered approval chain for a request from its domain and tier."""
    amount = float(request_item.get("amount") or 0.0)
    if domain == DOMAIN_CAPEX:
        return _capex_stages(amount)
    if domain == DOMAIN_MAINTENANCE:
        return _maintenance_stages(amount)
    if domain == DOMAIN_CORRECTIVE_ACTION:
        return _corrective_stages(request_item)
    raise ValueError(f"Unsupported approval domain: {domain!r}")


# ---------------------------------------------------------------------------
# Statuses & transitions
# ---------------------------------------------------------------------------

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_CHANGES_REQUESTED = "changes_requested"
STATUS_WITHDRAWN = "withdrawn"
STATUS_EXPIRED = "expired"

WORKFLOW_STATUS_META: Dict[str, Dict[str, str]] = {
    STATUS_PENDING: {"label": "Pending approval", "tone": "warning"},
    STATUS_APPROVED: {"label": "Approved", "tone": "success"},
    STATUS_REJECTED: {"label": "Rejected", "tone": "danger"},
    STATUS_CHANGES_REQUESTED: {"label": "Changes Requested", "tone": "info"},
    STATUS_WITHDRAWN: {"label": "Withdrawn", "tone": "neutral"},
    STATUS_EXPIRED: {"label": "Expired", "tone": "neutral"},
}

ACTION_TO_STATUS: Dict[str, str] = {
    "approve": STATUS_PENDING,  # stays pending while stages advance; approved on final stage
    "reject": STATUS_REJECTED,
    "request_changes": STATUS_CHANGES_REQUESTED,
    "resubmit": STATUS_PENDING,
    "withdraw": STATUS_WITHDRAWN,
    "expire": STATUS_EXPIRED,
}

ALLOWED_TRANSITIONS: Dict[str, FrozenSet[str]] = {
    STATUS_PENDING: frozenset(
        {STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED, STATUS_CHANGES_REQUESTED, STATUS_WITHDRAWN, STATUS_EXPIRED}
    ),
    STATUS_CHANGES_REQUESTED: frozenset({STATUS_PENDING, STATUS_WITHDRAWN}),
    STATUS_APPROVED: frozenset(),
    STATUS_REJECTED: frozenset(),
    STATUS_WITHDRAWN: frozenset(),
    STATUS_EXPIRED: frozenset(),
}

COMMENT_REQUIRED_ACTIONS = frozenset({"reject", "request_changes", "resubmit"})

STAGE_APPROVE_ACTIONS = frozenset({"approve", "reject", "request_changes", "delegate"})
ALL_ACTIONS = frozenset({"approve", "reject", "request_changes", "resubmit", "withdraw", "delegate"})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _slugify(value: object) -> str:
    """Return a clean identifier slug safe for Streamlit widget keys and IDs."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(value or "item")).strip("_")
    return cleaned[:48] or "item"


def _actor_id(auth_ctx: AuthorizationContext) -> str:
    """Stable non-PII actor identifier for separation-of-duties and audit."""
    identity = auth_ctx.identity
    return str(identity.user_id or identity.cache_key[:10])


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _fmt_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M UTC")


def _parse_iso(raw: object) -> Optional[datetime]:
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        try:
            return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None


def _require_valid_auth_for_domain(
    auth_ctx: AuthorizationContext,
    domain: str,
    page_path: Optional[str] = None,
) -> str:
    """Fail-closed validation of user identity, active persona, and domain page access."""
    expected_page = DOMAIN_TO_PAGE.get(domain)
    if expected_page is None and domain != "inbox":
        raise ValueError(f"Unsupported approval domain: {domain!r}")
    if expected_page is not None and page_path is not None and page_path != expected_page:
        raise PermissionError(
            f"Approval domain '{domain}' cannot run inside page '{page_path}'."
        )
    if (
        not auth_ctx.is_authorized
        or auth_ctx.active_persona is None
        or auth_ctx.active_persona not in auth_ctx.authorized_personas
    ):
        raise PermissionError("Authorized persona context is required for approval workflows.")
    if expected_page is not None and expected_page not in auth_ctx.allowed_pages:
        raise PermissionError(
            f"Persona '{auth_ctx.active_persona.key}' is not authorized for '{expected_page}'."
        )
    return expected_page or "pages/09_Approval_Inbox.py"


# ---------------------------------------------------------------------------
# Canonical record management (persisted state per request)
# ---------------------------------------------------------------------------

def _sanitize_payload(request_item: Dict[str, Any]) -> Dict[str, Any]:
    """Return a JSON-safe copy of the request item (drops DataFrames)."""
    payload: Dict[str, Any] = {}
    for key, value in request_item.items():
        if key == "evidence_df":
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            payload[key] = value
        elif isinstance(value, (list, tuple)):
            payload[key] = [v for v in value if isinstance(v, (str, int, float))]
        else:
            payload[key] = str(value)
    return payload


def _new_record(request_item: Dict[str, Any]) -> Dict[str, Any]:
    """Create the canonical pending record for a request, with resolved routing."""
    request_id = str(request_item.get("id") or "")
    if not request_id:
        raise ValueError("Approval request item must include a valid 'id'.")
    domain = str(request_item.get("domain") or "")
    stages = resolve_stages(domain, request_item)
    created = _now_utc()
    return {
        "request_id": request_id,
        "domain": domain,
        "status": STATUS_PENDING,
        "current_stage": 0,
        "stage_approvals": {},
        "stage_delegates": {},
        "routing": [s.as_dict() for s in stages],
        "payload": _sanitize_payload(request_item),
        "submitted_by": str(request_item.get("submitted_by_id") or ""),
        "amount": float(request_item.get("amount") or 0.0),
        "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "updated_at": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at": (created + timedelta(days=APPROVAL_EXPIRY_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _ensure_record(request_item: Dict[str, Any]) -> Dict[str, Any]:
    """Load the persisted record for a request, creating a pending one if absent."""
    request_id = str(request_item.get("id") or "")
    existing = approval_store.load_request(request_id)
    if existing is not None:
        return existing
    record = _new_record(request_item)
    approval_store.save_request(record)
    approval_store.append_event(
        {
            "request_id": request_id,
            "domain": record["domain"],
            "action": "request_created",
            "actor_id": str(request_item.get("submitted_by_id") or "gold_monitor"),
            "actor_persona": "",
            "actor_name": str(request_item.get("submitted_by_label") or "Gold Threshold Monitor"),
            "from_status": "",
            "to_status": STATUS_PENDING,
            "stage_key": "",
            "comment": "",
            "created_at": _now_utc().strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    )
    return approval_store.load_request(request_id) or record


def _apply_expiry(record: Dict[str, Any]) -> Dict[str, Any]:
    """Transition a stale pending request to expired (idempotent, persisted)."""
    if str(record.get("status")) not in (STATUS_PENDING, STATUS_CHANGES_REQUESTED):
        return record
    expiry = _parse_iso(record.get("expires_at"))
    if expiry is None or _now_utc() <= expiry:
        return record
    record = dict(record)
    record["status"] = STATUS_EXPIRED
    record["updated_at"] = _now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
    approval_store.save_request(record)
    approval_store.append_event(
        {
            "request_id": record["request_id"],
            "domain": record["domain"],
            "action": "expire",
            "actor_id": "system",
            "actor_persona": "",
            "actor_name": "SLA Monitor",
            "from_status": STATUS_PENDING,
            "to_status": STATUS_EXPIRED,
            "stage_key": "",
            "comment": f"SLA window of {APPROVAL_EXPIRY_DAYS} days elapsed without a decision.",
            "created_at": _now_utc().strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    )
    return record


def _current_stage_spec(record: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    routing = record.get("routing") or []
    idx = int(record.get("current_stage") or 0)
    if 0 <= idx < len(routing):
        return routing[idx]
    return None


def _stage_status_label(record: Dict[str, Any]) -> str:
    """Human label describing where the request sits in its approval chain."""
    routing = record.get("routing") or []
    status = str(record.get("status"))
    if status != STATUS_PENDING or not routing:
        return WORKFLOW_STATUS_META.get(status, {}).get("label", status)
    spec = _current_stage_spec(record)
    if spec is None:
        return WORKFLOW_STATUS_META[STATUS_PENDING]["label"]
    if len(routing) == 1:
        return f"Pending — {spec['label']}"
    return f"Pending — Stage {int(record.get('current_stage')) + 1}/{len(routing)} · {spec['label']}"


def _state_entry(record: Dict[str, Any]) -> Dict[str, Any]:
    """Build the view-model state entry consumed by the card UI and tests."""
    status = str(record.get("status") or STATUS_PENDING)
    meta = WORKFLOW_STATUS_META.get(status, WORKFLOW_STATUS_META[STATUS_PENDING])
    history = list(record.get("history") or [])
    last_decision = None
    for event in reversed(history):
        if str(event.get("action")) in ("approve", "reject", "request_changes", "withdraw", "expire"):
            last_decision = event
            break

    approvals = record.get("stage_approvals") or {}
    spec = _current_stage_spec(record)
    approval_names: List[str] = []
    for stage in record.get("routing") or []:
        names = (approvals.get(stage["key"]) or {}).get("actor_names") or []
        approval_names.extend(names)

    return {
        "status": status,
        "label": _stage_status_label(record),
        "tone": meta["tone"],
        "actor": (last_decision or {}).get("actor_name"),
        "actor_persona": (last_decision or {}).get("actor_persona"),
        "timestamp_utc": _fmt_ts(_parse_iso((last_decision or {}).get("created_at"))) if last_decision else None,
        "comment": (last_decision or {}).get("comment") or "",
        "history": history,
        "current_stage": int(record.get("current_stage") or 0),
        "stages": record.get("routing") or [],
        "awaiting_personas": sorted((spec or {}).get("personas") or []),
        "awaiting_stage_label": (spec or {}).get("label") or "",
        "quorum": (spec or {}).get("quorum") or 1,
        "stage_approvals": approvals,
        "stage_delegates": record.get("stage_delegates") or {},
        "approver_names": approval_names,
        "expires_at": str(record.get("expires_at") or ""),
        "created_at": str(record.get("created_at") or ""),
        "amount": float(record.get("amount") or 0.0),
        "submitted_by_id": str(record.get("submitted_by") or ""),
        "payload": record.get("payload") or {},
    }


def _require_active_persona(auth_ctx: AuthorizationContext) -> None:
    """Fail-closed check that the context carries a valid, server-resolved persona."""
    if (
        not auth_ctx.is_authorized
        or auth_ctx.active_persona is None
        or auth_ctx.active_persona not in auth_ctx.authorized_personas
    ):
        raise PermissionError("Authorized persona context is required for approval workflows.")


def get_request_state(
    auth_ctx: AuthorizationContext,
    domain: str,
    request_id: str,
) -> Dict[str, Any]:
    """Return current shared approval state for a request, defaulting cleanly to pending."""
    try:
        _require_active_persona(auth_ctx)
    except PermissionError:
        default_meta = WORKFLOW_STATUS_META[STATUS_PENDING]
        return {
            "status": STATUS_PENDING,
            "label": default_meta["label"],
            "tone": default_meta["tone"],
            "actor": None,
            "actor_persona": None,
            "timestamp_utc": None,
            "comment": "",
            "history": [],
            "current_stage": 0,
            "stages": [],
            "awaiting_personas": [],
            "awaiting_stage_label": "",
            "quorum": 1,
            "stage_approvals": {},
            "stage_delegates": {},
            "approver_names": [],
            "expires_at": "",
            "created_at": "",
            "amount": 0.0,
            "submitted_by_id": "",
            "payload": {},
        }
    try:
        record = approval_store.load_request(str(request_id))
        if record is not None:
            record = _apply_expiry(record)
        else:
            return _state_entry(
                {
                    "request_id": request_id,
                    "domain": domain,
                    "status": STATUS_PENDING,
                    "current_stage": 0,
                    "stage_approvals": {},
                    "stage_delegates": {},
                    "routing": [s.as_dict() for s in resolve_stages(domain, {"domain": domain})],
                    "payload": {},
                    "created_at": _now_utc().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "updated_at": _now_utc().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "expires_at": (_now_utc() + timedelta(days=APPROVAL_EXPIRY_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            )
        return _state_entry(record)
    except Exception:
        default_meta = WORKFLOW_STATUS_META[STATUS_PENDING]
        return {
            "status": STATUS_PENDING,
            "label": default_meta["label"],
            "tone": default_meta["tone"],
            "actor": None,
            "actor_persona": None,
            "timestamp_utc": None,
            "comment": "",
            "history": [],
            "current_stage": 0,
            "stages": [],
            "awaiting_personas": [],
            "awaiting_stage_label": "",
            "quorum": 1,
            "stage_approvals": {},
            "stage_delegates": {},
            "approver_names": [],
            "expires_at": "",
            "created_at": "",
            "amount": 0.0,
            "submitted_by_id": "",
            "payload": {},
        }


# ---------------------------------------------------------------------------
# Authority
# ---------------------------------------------------------------------------

def _is_stage_delegate(auth_ctx: AuthorizationContext, request_id: str) -> bool:
    """Return True when the acting user holds delegated authority on the current stage."""
    try:
        record = approval_store.load_request(request_id)
    except Exception:
        return False
    if not record:
        return False
    spec = _current_stage_spec(record)
    key = str((spec or {}).get("key") or "")
    delegates = set((record.get("stage_delegates") or {}).get(key) or [])
    return _actor_id(auth_ctx) in delegates


def _require_domain_access_for_action(
    auth_ctx: AuthorizationContext,
    domain: str,
    page_path: Optional[str],
    request_id: str = "",
) -> None:
    """Enforce domain/page authorization, allowing named stage delegates through."""
    try:
        _require_valid_auth_for_domain(auth_ctx, domain, page_path=page_path)
    except PermissionError:
        if request_id and _is_stage_delegate(auth_ctx, request_id):
            return
        raise


def check_review_authority(
    auth_ctx: AuthorizationContext,
    request_item: Dict[str, Any],
    action: str = "approve",
    page_path: Optional[str] = None,
) -> Tuple[bool, str]:
    """Return (allowed, reason) enforcing stage routing, page binding, and separation of duties."""
    domain = str(request_item.get("domain") or "")
    request_id = str(request_item.get("id") or "")
    try:
        _require_domain_access_for_action(auth_ctx, domain, page_path, request_id)
    except (PermissionError, ValueError) as exc:
        return False, str(exc)

    persona_key = auth_ctx.active_persona.key  # type: ignore[union-attr]
    actor = _actor_id(auth_ctx)
    submitted_by = str(request_item.get("submitted_by_id") or "")

    record = None
    try:
        record = approval_store.load_request(request_id)
        if record is not None:
            record = _apply_expiry(record)
    except Exception:
        record = None

    if action == "resubmit":
        if record is None or str(record.get("status")) != STATUS_CHANGES_REQUESTED:
            return False, "Only requests in 'Changes Requested' can be resubmitted."
        if persona_key not in DOMAIN_SUBMIT_PERSONAS.get(domain, frozenset()):
            return False, f"Persona '{persona_key}' cannot resubmit {domain} requests."
        return True, "Authorized to resubmit revised proposal."

    if action == "withdraw":
        if submitted_by in ("", "gold_monitor", "system"):
            return False, "Auto-detected governance requests cannot be withdrawn."
        if record is None:
            return False, "Request must be persisted before withdrawal."
        if submitted_by != actor:
            return False, "Only the original submitter may withdraw this request."
        return True, "Authorized to withdraw submitted request."

    if record is not None:
        if str(record.get("status")) == STATUS_CHANGES_REQUESTED and action in STAGE_APPROVE_ACTIONS:
            return False, "Request is awaiting resubmission after changes were requested."
        spec = _current_stage_spec(record)
        if spec is None:
            return False, "Request has no open approval stage."
        stage_personas = set(spec.get("personas") or [])
        stage_key = str(spec.get("key") or "")
        delegates = set((record.get("stage_delegates") or {}).get(stage_key) or [])
    else:
        routing = resolve_stages(domain, request_item)
        stage_personas = set(routing[0].personas) if routing else set()
        stage_key = routing[0].key if routing else ""
        delegates = set()

    if action == "delegate":
        if persona_key not in stage_personas and actor not in delegates:
            return False, f"Only current-stage reviewers may delegate authority for '{stage_key}'."
        return True, "Authorized to delegate stage authority."

    is_delegate = actor in delegates
    if persona_key not in stage_personas and not is_delegate:
        reviewers = ", ".join(sorted(stage_personas)) or "none"
        return (
            False,
            f"Role '{auth_ctx.active_persona.full_title}' does not hold review authority for stage "
            f"'{stage_key}' (required: {reviewers}).",
        )

    if (
        action == "approve"
        and submitted_by
        and submitted_by not in ("gold_monitor", "system")
        and submitted_by == actor
    ):
        return (
            False,
            "Separation of duties: submitter cannot approve their own submitted request.",
        )

    return True, "Authorized reviewer."


# ---------------------------------------------------------------------------
# Action processing
# ---------------------------------------------------------------------------

def process_approval_action(
    auth_ctx: AuthorizationContext,
    request_item: Dict[str, Any],
    action: str,
    comment: str = "",
    page_path: Optional[str] = None,
    actor_type: str = "human",
    delegate_to_id: str = "",
    delegate_to_name: str = "",
) -> Dict[str, Any]:
    """Validate authority, comments, and transitions, then persist workflow state and audit.

    ``approve`` is stage-aware: it accumulates distinct approvers per stage, advances
    the chain once the stage quorum is met, and only sets ``approved`` on the final
    stage. ``delegate`` grants a named user acting rights on the current stage.
    """
    if actor_type != "human" or bool(request_item.get("auto_approve")):
        raise PermissionError(
            "Automated or AI agent actors cannot approve, reject, or modify workflow state."
        )
    if action not in ALL_ACTIONS:
        raise ValueError(f"Unsupported approval action: {action!r}")

    domain = str(request_item.get("domain") or "")
    request_id = str(request_item.get("id") or "")
    if not request_id:
        raise ValueError("Approval request item must include a valid 'id'.")

    _require_domain_access_for_action(auth_ctx, domain, page_path, request_id)

    existing = None
    try:
        existing = approval_store.load_request(request_id)
        if existing is not None:
            existing = _apply_expiry(existing)
    except Exception:
        existing = None
    if existing is not None and str(existing.get("status")) in (
        STATUS_APPROVED, STATUS_REJECTED, STATUS_WITHDRAWN, STATUS_EXPIRED
    ):
        terminal_label = WORKFLOW_STATUS_META.get(str(existing.get("status")), {}).get("label", str(existing.get("status")))
        raise ValueError(
            f"Invalid transition: request is already '{terminal_label}' and cannot transition via '{action}'."
        )

    allowed, reason = check_review_authority(
        auth_ctx,
        request_item,
        action=action,
        page_path=page_path,
    )
    if not allowed:
        raise PermissionError(reason)

    cleaned_comment = (comment or "").strip()[:500]
    if action in COMMENT_REQUIRED_ACTIONS and not cleaned_comment:
        action_label = "rejecting" if action == "reject" else (
            "requesting changes" if action == "request_changes" else "resubmitting"
        )
        raise ValueError(f"Reviewer comments are required when {action_label}.")

    record = _ensure_record(request_item)
    record = _apply_expiry(record)
    current_status = str(record.get("status") or STATUS_PENDING)
    # Optimistic-concurrency version: this action may only land while the
    # stored record still matches the state the reviewer acted on.
    expected_version = str(record.get("updated_at") or "")

    persona_key = auth_ctx.active_persona.key  # type: ignore[union-attr]
    actor = _actor_id(auth_ctx)
    actor_name = auth_ctx.identity.display_name
    now_iso = _now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
    now_fmt = _fmt_ts(_now_utc())

    def _event(from_status: str, to_status: str, stage_key: str, note: str = "") -> Dict[str, Any]:
        return {
            "request_id": request_id,
            "domain": domain,
            "action": action,
            "actor_id": actor,
            "actor_persona": persona_key,
            "actor_name": actor_name,
            "from_status": from_status,
            "to_status": to_status,
            "stage_key": stage_key,
            "comment": cleaned_comment + (f" {note}" if note else ""),
            "created_at": now_iso,
        }

    def _save(new_status: str) -> None:
        record["status"] = new_status
        record["updated_at"] = now_iso
        approval_store.save_request(record, expected_updated_at=expected_version)
        verify = approval_store.load_request(request_id)
        if verify is not None and str(verify.get("updated_at")) != now_iso:
            raise approval_store.StaleStateError(
                "Another reviewer acted on this request just now. "
                "Refresh to see the latest state before deciding."
            )

    if action == "delegate":
        cleaned_to_id = (delegate_to_id or "").strip()
        if not cleaned_to_id or not (delegate_to_name or "").strip():
            raise ValueError("Delegation requires both a delegate user ID and display name.")
        stage_key = str((_current_stage_spec(record) or {}).get("key") or "")
        delegates = record.setdefault("stage_delegates", {}).setdefault(stage_key, [])
        if cleaned_to_id not in delegates:
            delegates.append(cleaned_to_id)
        record["updated_at"] = now_iso
        approval_store.save_request(record, expected_updated_at=expected_version)
        verify = approval_store.load_request(request_id)
        if verify is not None and str(verify.get("updated_at")) != now_iso:
            raise approval_store.StaleStateError(
                "Another reviewer acted on this request just now. "
                "Refresh to see the latest state before deciding."
            )
        approval_store.append_event(
            _event(current_status, current_status, stage_key, note=f"Delegated to {delegate_to_name} ({cleaned_to_id}).")
        )
        record_event(
            category="workflow_approval",
            target=f"{domain}:{request_id}",
            status="warning",
            duration_ms=0.0,
            detail=f"action=delegate stage={stage_key} persona={persona_key} actor={actor}",
        )
        saved = approval_store.load_request(request_id) or record
        return _state_entry(saved)

    if action == "withdraw":
        if current_status not in (STATUS_PENDING, STATUS_CHANGES_REQUESTED):
            raise ValueError("Only pending or changes-requested requests can be withdrawn.")
        _save(STATUS_WITHDRAWN)
        approval_store.append_event(_event(current_status, STATUS_WITHDRAWN, ""))
        record_event(
            category="workflow_approval",
            target=f"{domain}:{request_id}",
            status="warning",
            duration_ms=0.0,
            detail=f"action=withdraw persona={persona_key} actor={actor}",
        )
        saved = approval_store.load_request(request_id) or record
        return _state_entry(saved)

    if action == "resubmit":
        if current_status != STATUS_CHANGES_REQUESTED:
            raise ValueError("Only requests in 'Changes Requested' can be resubmitted.")
        record["current_stage"] = 0
        record["stage_approvals"] = {}
        record["stage_delegates"] = {}
        record["expires_at"] = (_now_utc() + timedelta(days=APPROVAL_EXPIRY_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        _save(STATUS_PENDING)
        approval_store.append_event(_event(current_status, STATUS_PENDING, ""))
        record_event(
            category="workflow_approval",
            target=f"{domain}:{request_id}",
            status="ok",
            duration_ms=0.0,
            detail=f"action=resubmit persona={persona_key} actor={actor}",
        )
        saved = approval_store.load_request(request_id) or record
        return _state_entry(saved)

    # Stage-scoped review actions from here on: approve / reject / request_changes
    if current_status != STATUS_PENDING:
        current_label = WORKFLOW_STATUS_META.get(current_status, {}).get("label", current_status)
        raise ValueError(
            f"Invalid transition: request is already '{current_label}' and cannot transition via '{action}'."
        )

    if action == "reject":
        _save(STATUS_REJECTED)
        approval_store.append_event(_event(current_status, STATUS_REJECTED, str((_current_stage_spec(record) or {}).get("key") or "")))
        record_event(
            category="workflow_approval",
            target=f"{domain}:{request_id}",
            status="warning",
            duration_ms=0.0,
            detail=f"action=reject persona={persona_key} actor={actor} has_comment={bool(cleaned_comment)}",
        )
        saved = approval_store.load_request(request_id) or record
        return _state_entry(saved)

    if action == "request_changes":
        _save(STATUS_CHANGES_REQUESTED)
        approval_store.append_event(_event(current_status, STATUS_CHANGES_REQUESTED, str((_current_stage_spec(record) or {}).get("key") or "")))
        record_event(
            category="workflow_approval",
            target=f"{domain}:{request_id}",
            status="warning",
            duration_ms=0.0,
            detail=f"action=request_changes persona={persona_key} actor={actor} has_comment={bool(cleaned_comment)}",
        )
        saved = approval_store.load_request(request_id) or record
        return _state_entry(saved)

    # action == "approve": accumulate approver, advance stage, maybe finalize
    spec = _current_stage_spec(record)
    if spec is None:
        raise ValueError("Request has no open approval stage.")
    stage_key = str(spec.get("key") or "")
    quorum = int(spec.get("quorum") or 1)
    approvals = record.setdefault("stage_approvals", {}).setdefault(stage_key, {"actor_ids": [], "actor_names": []})
    if actor not in approvals["actor_ids"]:
        approvals["actor_ids"].append(actor)
        approvals["actor_names"].append(actor_name)

    if len(approvals["actor_ids"]) < quorum:
        _save(STATUS_PENDING)
        approval_store.append_event(
            _event(current_status, STATUS_PENDING, stage_key, note=f"Stage approval {len(approvals['actor_ids'])}/{quorum} recorded.")
        )
        record_event(
            category="workflow_approval",
            target=f"{domain}:{request_id}",
            status="ok",
            duration_ms=0.0,
            detail=f"action=approve stage={stage_key} quorum={len(approvals['actor_ids'])}/{quorum} persona={persona_key} actor={actor}",
        )
        saved = approval_store.load_request(request_id) or record
        return _state_entry(saved)

    next_stage = int(record.get("current_stage") or 0) + 1
    routing = record.get("routing") or []
    record["current_stage"] = next_stage
    if next_stage >= len(routing):
        _save(STATUS_APPROVED)
        approval_store.append_event(_event(current_status, STATUS_APPROVED, stage_key))
        record_event(
            category="workflow_approval",
            target=f"{domain}:{request_id}",
            status="ok",
            duration_ms=0.0,
            detail=f"action=approve status=approved persona={persona_key} actor={actor} has_comment={bool(cleaned_comment)}",
        )
    else:
        _save(STATUS_PENDING)
        approval_store.append_event(
            _event(current_status, STATUS_PENDING, stage_key, note=f"Stage '{spec.get('label')}' cleared; advanced to '{routing[next_stage].get('label')}'.")
        )
        record_event(
            category="workflow_approval",
            target=f"{domain}:{request_id}",
            status="ok",
            duration_ms=0.0,
            detail=f"action=approve stage_advanced persona={persona_key} actor={actor}",
        )
    saved = approval_store.load_request(request_id) or record
    return _state_entry(saved)


def process_batch_approvals(
    auth_ctx: AuthorizationContext,
    request_items: List[Dict[str, Any]],
    comment: str,
    page_path: str,
    action: str = "approve",
) -> List[Tuple[str, str]]:
    """Apply one action to many requests; returns (request_id, 'ok'|error) pairs."""
    results: List[Tuple[str, str]] = []
    for item in request_items:
        try:
            state = process_approval_action(
                auth_ctx,
                item,
                action,
                comment=comment,
                page_path=None if page_path.endswith("09_Approval_Inbox.py") else page_path,
            )
            results.append((str(item.get("id")), state["status"]))
        except (PermissionError, ValueError) as exc:
            results.append((str(item.get("id")), f"error: {exc}"))
    return results


# ---------------------------------------------------------------------------
# Submission
# ---------------------------------------------------------------------------

def create_submitted_request(
    auth_ctx: AuthorizationContext,
    domain: str,
    property_id: str,
    market_name: str,
    title: str,
    justification: str,
    priority: str = "High",
    amount: float = 0.0,
    category: str = "",
    evidence_notes: Optional[List[str]] = None,
    evidence_df: Optional[pd.DataFrame] = None,
    page_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Create and persist a user-submitted workflow request visible to all reviewers."""
    _require_valid_auth_for_domain(auth_ctx, domain, page_path=page_path)
    persona_key = auth_ctx.active_persona.key  # type: ignore[union-attr]
    if persona_key not in DOMAIN_SUBMIT_PERSONAS.get(domain, frozenset()):
        raise PermissionError(
            f"Role '{auth_ctx.active_persona.full_title}' cannot initiate {domain} requests."
        )

    cleaned_title = (title or "").strip()[:140]
    cleaned_just = (justification or "").strip()[:500]
    cleaned_prop = (property_id or "").strip()[:60]
    if not cleaned_prop or not cleaned_title or not cleaned_just:
        raise ValueError("Property ID, request title, and justification are required.")
    if domain in (DOMAIN_CAPEX, DOMAIN_MAINTENANCE) and float(amount) <= 0:
        raise ValueError("Requested amount must be greater than $0.")

    actor = _actor_id(auth_ctx)
    existing_ids = set()
    for record in approval_store.load_requests(domain):
        if str((record.get("payload") or {}).get("submitted_by_id") or record.get("submitted_by")) == actor:
            existing_ids.add(str(record.get("request_id")))
    base = f"sub_{domain}_{_slugify(cleaned_prop)}"
    seq = 1
    while f"{base}_{seq}" in existing_ids:
        seq += 1
    req_id = f"{base}_{seq}"

    if domain == DOMAIN_CAPEX:
        primary_lbl, primary_val = "Requested amount", f"${float(amount):,.0f}"
        sub = f"{market_name or 'Portfolio'} · {category or 'Capital Improvement'} · Submitted"
    elif domain == DOMAIN_MAINTENANCE:
        primary_lbl, primary_val = "Estimated authorization", f"${float(amount):,.0f}"
        sub = f"{market_name or 'Portfolio'} · Extraordinary Maintenance · Submitted"
    else:
        primary_lbl, primary_val = "Plan focus", category or "Property Turnaround"
        sub = f"{market_name or 'Portfolio'} · Corrective Action Plan · Submitted"

    ev_bullets = list(evidence_notes or [])
    if not ev_bullets:
        ev_bullets = [
            f"Submitted against verified Gold record for property {cleaned_prop}.",
            f"Initiated by {auth_ctx.identity.display_name} ({auth_ctx.active_persona.full_title}).",
        ]

    item: Dict[str, Any] = {
        "id": req_id,
        "domain": domain,
        "title": cleaned_title,
        "subtitle": sub,
        "property_id": cleaned_prop,
        "market_name": market_name or "Portfolio",
        "primary_metric_label": primary_lbl,
        "primary_metric_value": primary_val,
        "secondary_metric_label": "Business priority",
        "secondary_metric_value": priority or "High",
        "amount": float(amount),
        "priority": priority or "High",
        "recommendation": cleaned_just,
        "supporting_evidence": ev_bullets,
        "evidence_df": evidence_df if isinstance(evidence_df, pd.DataFrame) else pd.DataFrame(),
        "submitted_by_id": actor,
        "submitted_by_label": auth_ctx.identity.display_name,
        "is_submitted": True,
        "ai_advisory_only": False,
    }

    record = _new_record(item)
    record["submitted_by"] = actor
    approval_store.save_request(record)
    approval_store.append_event(
        {
            "request_id": req_id,
            "domain": domain,
            "action": "request_created",
            "actor_id": actor,
            "actor_persona": persona_key,
            "actor_name": auth_ctx.identity.display_name,
            "from_status": "",
            "to_status": STATUS_PENDING,
            "stage_key": "",
            "comment": cleaned_just[:200],
            "created_at": _now_utc().strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    )
    record_event(
        category="workflow_submission",
        target=f"{domain}:{req_id}",
        status="ok",
        duration_ms=0.0,
        detail=f"persona={persona_key} actor={actor} amount={float(amount):.0f}",
    )
    return item


# ---------------------------------------------------------------------------
# Threshold builders (unchanged qualification logic)
# ---------------------------------------------------------------------------

def _ensure_numeric_columns(
    df: pd.DataFrame, columns: Tuple[str, ...]
) -> pd.DataFrame:
    """Coerce numeric columns safely, defaulting absent columns to 0.0."""
    out = coerce_numeric(df.copy(), list(columns))
    for col in columns:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0.0)
        else:
            out[col] = 0.0
    return out


def build_capex_approval_requests(
    capex_df: Optional[pd.DataFrame],
    threshold: float = CAPEX_SIGNIFICANT_THRESHOLD,
    max_items: int = 6,
) -> List[Dict[str, Any]]:
    """Build contextual CapEx approval requests strictly from significant Gold CapEx rows."""
    if capex_df is None or capex_df.empty:
        return []
    df = _ensure_numeric_columns(
        capex_df,
        ("investment_count", "total_capex_amount", "avg_capex_amount"),
    )

    qualified = df[df["total_capex_amount"] >= float(threshold)].sort_values(
        ["total_capex_amount", "avg_capex_amount"],
        ascending=False,
    )
    if qualified.empty:
        return []

    requests: List[Dict[str, Any]] = []
    seen_ids: set = set()
    for _, row in qualified.iterrows():
        prop_id = str(row.get("property_id") or "Unknown")
        market = str(row.get("market_name") or "Unknown")
        category = str(row.get("category") or "Capital Improvement")
        capex_month = str(row.get("capex_month") or "Current Period")
        total_amt = float(row.get("total_capex_amount") or 0.0)
        avg_amt = float(row.get("avg_capex_amount") or 0.0)
        inv_cnt = int(row.get("investment_count") or 0)

        req_id = f"capex_{_slugify(prop_id)}_{_slugify(category)}_{_slugify(capex_month)}"
        if req_id in seen_ids:
            continue
        seen_ids.add(req_id)

        is_exec_tier = total_amt >= CAPEX_EXEC_APPROVAL_THRESHOLD
        is_quorum_tier = total_amt >= CAPEX_EXEC_QUORUM_THRESHOLD
        priority = "Critical" if is_quorum_tier or is_exec_tier else "High"
        scope_note = (
            f"Exceeds ${CAPEX_EXEC_QUORUM_THRESHOLD:,.0f} threshold; requires two Portfolio Executive sign-offs after operational review."
            if is_quorum_tier
            else (
                f"Exceeds ${CAPEX_EXEC_APPROVAL_THRESHOLD:,.0f} executive threshold; requires operational review then Portfolio Executive sign-off."
                if is_exec_tier
                else f"Exceeds ${threshold:,.0f} significant CapEx threshold; eligible for capital governance review."
            )
        )
        evidence_df = pd.DataFrame([row]).reindex(
            columns=[
                c
                for c in (
                    "property_id",
                    "market_name",
                    "category",
                    "investment_count",
                    "total_capex_amount",
                    "avg_capex_amount",
                    "capex_month",
                )
                if c in qualified.columns
            ]
        )

        requests.append(
            {
                "id": req_id,
                "domain": DOMAIN_CAPEX,
                "title": f"CapEx Request — Property {prop_id}",
                "subtitle": f"{market} · {category} · {capex_month}",
                "property_id": prop_id,
                "market_name": market,
                "primary_metric_label": "Requested amount",
                "primary_metric_value": f"${total_amt:,.0f}",
                "secondary_metric_label": "Business priority",
                "secondary_metric_value": priority,
                "amount": total_amt,
                "priority": priority,
                "recommendation": (
                    f"Authorize {category.lower()} capital allocation for property {prop_id} in {market} "
                    f"({inv_cnt:,} project(s), averaging ${avg_amt:,.0f} per project) to protect asset reliability and long-term performance."
                ),
                "supporting_evidence": [
                    f"Gold CapEx activity: ${total_amt:,.0f} across {inv_cnt:,} {category} project(s) in {capex_month}.",
                    f"Average project commitment: ${avg_amt:,.0f} in {market}.",
                    scope_note,
                    "Advisory notice: Gold analytics highlight capital exposure; human approval is required.",
                ],
                "evidence_df": evidence_df,
                "submitted_by_id": "gold_monitor",
                "submitted_by_label": "Gold Threshold Monitor",
                "is_submitted": False,
                "ai_advisory_only": True,
            }
        )
        if len(requests) >= max_items:
            break

    return requests


def build_maintenance_approval_requests(
    maint_df: Optional[pd.DataFrame],
    max_items: int = 6,
) -> List[Dict[str, Any]]:
    """Build extraordinary maintenance authorization requests from Gold maintenance outliers only."""
    if maint_df is None or maint_df.empty:
        return []

    df = _ensure_numeric_columns(
        maint_df,
        (
            "total_work_orders",
            "total_maintenance_cost",
            "avg_work_order_cost",
            "avg_completion_days",
            "open_work_orders",
            "in_progress_work_orders",
        ),
    )

    df["_active_backlog"] = df["open_work_orders"] + df["in_progress_work_orders"]
    mask = (
        (df["avg_work_order_cost"] >= MAINT_UNIT_COST_THRESHOLD)
        | (df["total_maintenance_cost"] >= MAINT_TOTAL_SPEND_THRESHOLD)
        | (
            (df["avg_completion_days"] >= MAINT_SLA_ESCALATION_DAYS)
            & (df["_active_backlog"] >= MAINT_SLA_BACKLOG_MIN)
        )
    )
    qualified = df[mask].sort_values(
        ["total_maintenance_cost", "avg_work_order_cost", "_active_backlog"],
        ascending=False,
    )
    if qualified.empty:
        return []

    requests: List[Dict[str, Any]] = []
    seen_ids: set = set()
    for _, row in qualified.iterrows():
        prop_id = str(row.get("property_id") or "Unknown")
        market = str(row.get("market_name") or "Unknown")
        total_cost = float(row.get("total_maintenance_cost") or 0.0)
        avg_cost = float(row.get("avg_work_order_cost") or 0.0)
        avg_days = float(row.get("avg_completion_days") or 0.0)
        backlog = int(row.get("_active_backlog") or 0)
        total_orders = int(row.get("total_work_orders") or 0)

        req_id = f"maint_auth_{_slugify(prop_id)}"
        if req_id in seen_ids:
            continue
        seen_ids.add(req_id)

        is_critical = (
            total_cost >= MAINT_TOTAL_SPEND_THRESHOLD
            or (avg_days >= MAINT_SLA_ESCALATION_DAYS and backlog >= MAINT_SLA_BACKLOG_MIN)
        )
        priority = "Critical" if is_critical else "High"

        triggers: List[str] = []
        if avg_cost >= MAINT_UNIT_COST_THRESHOLD:
            triggers.append(f"avg order cost ${avg_cost:,.0f} >= ${MAINT_UNIT_COST_THRESHOLD:,.0f}")
        if total_cost >= MAINT_TOTAL_SPEND_THRESHOLD:
            triggers.append(f"cumulative spend ${total_cost:,.0f} >= ${MAINT_TOTAL_SPEND_THRESHOLD:,.0f}")
        if avg_days >= MAINT_SLA_ESCALATION_DAYS and backlog >= MAINT_SLA_BACKLOG_MIN:
            triggers.append(f"{avg_days:.1f} avg days & {backlog} active backlog")

        display_amount = (
            total_cost if total_cost >= MAINT_TOTAL_SPEND_THRESHOLD else avg_cost
        )
        metric_label = (
            "Cumulative repair spend"
            if total_cost >= MAINT_TOTAL_SPEND_THRESHOLD
            else "Avg work-order cost"
        )
        evidence_df = pd.DataFrame([row]).reindex(
            columns=[
                c
                for c in (
                    "property_id",
                    "market_name",
                    "total_work_orders",
                    "open_work_orders",
                    "in_progress_work_orders",
                    "total_maintenance_cost",
                    "avg_work_order_cost",
                    "avg_completion_days",
                )
                if c in qualified.columns
            ]
        )

        requests.append(
            {
                "id": req_id,
                "domain": DOMAIN_MAINTENANCE,
                "title": f"Extraordinary Maintenance — Property {prop_id}",
                "subtitle": f"{market} · Outlier escalation ({'; '.join(triggers)})",
                "property_id": prop_id,
                "market_name": market,
                "primary_metric_label": metric_label,
                "primary_metric_value": f"${display_amount:,.0f}",
                "secondary_metric_label": "Business priority",
                "secondary_metric_value": priority,
                "amount": float(display_amount),
                "priority": priority,
                "recommendation": (
                    f"Authorize specialist contractor scope / emergency budget override for property {prop_id} "
                    f"({backlog} active backlog orders across {total_orders:,} total work orders, {avg_days:.1f}d avg completion)."
                ),
                "supporting_evidence": [
                    f"Total maintenance spend ${total_cost:,.0f}; average work order ${avg_cost:,.0f}.",
                    f"Operational load: {backlog} active backlog orders · {avg_days:.1f} avg completion days.",
                    f"Threshold trigger: {'; '.join(triggers)}.",
                    "Routine work orders remain auto-excluded; only outlier authorizations appear here.",
                ],
                "evidence_df": evidence_df,
                "submitted_by_id": "gold_monitor",
                "submitted_by_label": "Gold Maintenance Monitor",
                "is_submitted": False,
                "ai_advisory_only": True,
            }
        )
        if len(requests) >= max_items:
            break

    return requests


def build_corrective_action_requests(
    prop_df: Optional[pd.DataFrame],
    max_items: int = 6,
) -> List[Dict[str, Any]]:
    """Build property corrective action plan candidates strictly from underperforming Gold assets."""
    if prop_df is None or prop_df.empty:
        return []

    df = _ensure_numeric_columns(
        prop_df,
        (
            "overall_occupancy_pct",
            "total_rental_revenue",
            "total_noi",
            "avg_monthly_noi",
            "operating_expense_ratio_pct",
        ),
    )

    mask = (
        (df["overall_occupancy_pct"] < CORRECTIVE_OCCUPANCY_THRESHOLD)
        | (df["total_noi"] <= 0.0)
        | (df["operating_expense_ratio_pct"] >= CORRECTIVE_OPEX_THRESHOLD)
    )
    qualified = df[mask].sort_values(
        ["total_noi", "overall_occupancy_pct", "operating_expense_ratio_pct"],
        ascending=[True, True, False],
    )
    if qualified.empty:
        return []

    requests: List[Dict[str, Any]] = []
    seen_ids: set = set()
    for _, row in qualified.iterrows():
        prop_id = str(row.get("property_id") or "Unknown")
        market = str(row.get("market_name") or "Unknown")
        prop_type = str(row.get("property_type") or "Residential")
        occ = float(row.get("overall_occupancy_pct") or 0.0)
        rev = float(row.get("total_rental_revenue") or 0.0)
        noi = float(row.get("total_noi") or 0.0)
        opex = float(row.get("operating_expense_ratio_pct") or 0.0)

        req_id = f"cap_plan_{_slugify(prop_id)}"
        if req_id in seen_ids:
            continue
        seen_ids.add(req_id)

        is_critical = noi <= 0.0 or occ < CORRECTIVE_CRITICAL_OCCUPANCY
        priority = "Critical" if is_critical else "High"
        reasons: List[str] = []
        if occ < CORRECTIVE_OCCUPANCY_THRESHOLD:
            reasons.append(f"occupancy {occ:.1f}% < {CORRECTIVE_OCCUPANCY_THRESHOLD:.0f}%")
        if noi <= 0.0:
            reasons.append(f"negative/zero NOI (${noi:,.0f})")
        if opex >= CORRECTIVE_OPEX_THRESHOLD:
            reasons.append(f"OpEx ratio {opex:.1f}% >= {CORRECTIVE_OPEX_THRESHOLD:.0f}%")

        evidence_df = pd.DataFrame([row]).reindex(
            columns=[
                c
                for c in (
                    "property_id",
                    "market_name",
                    "property_type",
                    "overall_occupancy_pct",
                    "total_rental_revenue",
                    "total_noi",
                    "operating_expense_ratio_pct",
                )
                if c in qualified.columns
            ]
        )

        requests.append(
            {
                "id": req_id,
                "domain": DOMAIN_CORRECTIVE_ACTION,
                "title": f"Corrective Action Plan — Property {prop_id}",
                "subtitle": f"{market} · {prop_type} ({'; '.join(reasons)})",
                "property_id": prop_id,
                "market_name": market,
                "primary_metric_label": "Occupancy & Net NOI",
                "primary_metric_value": f"{occ:.1f}% · ${noi:,.0f}",
                "secondary_metric_label": "Business priority",
                "secondary_metric_value": priority,
                "amount": abs(noi),
                "priority": priority,
                "recommendation": (
                    f"Approve targeted asset turnaround plan for property {prop_id} in {market}: "
                    f"reprice concessions / leasing velocity and audit operating cost drivers ({opex:.1f}% OpEx ratio)."
                ),
                "supporting_evidence": [
                    f"Observed occupancy: {occ:.1f}% vs {CORRECTIVE_OCCUPANCY_THRESHOLD:.0f}% healthy benchmark.",
                    f"Financial baseline: ${rev:,.0f} rental revenue · ${noi:,.0f} total NOI · {opex:.1f}% OpEx ratio.",
                    f"Corrective triggers: {'; '.join(reasons)}.",
                    "Only underperforming properties or submitted corrective plans enter approval governance.",
                ],
                "evidence_df": evidence_df,
                "submitted_by_id": "gold_monitor",
                "submitted_by_label": "Gold Performance Watchlist",
                "is_submitted": False,
                "ai_advisory_only": True,
            }
        )
        if len(requests) >= max_items:
            break

    return requests


# ---------------------------------------------------------------------------
# Review intelligence (aging, risk indicators, request origins)
# ---------------------------------------------------------------------------

_ACTION_TONE: Dict[str, str] = {
    "approve": "success",
    "reject": "danger",
    "request_changes": "info",
    "resubmit": "info",
    "withdraw": "neutral",
    "expire": "neutral",
    "delegate": "neutral",
    "request_created": "info",
}

_ACTION_LABEL: Dict[str, str] = {
    "approve": "Approved",
    "reject": "Rejected",
    "request_changes": "Changes requested",
    "resubmit": "Resubmitted",
    "withdraw": "Withdrawn",
    "expire": "Expired",
    "delegate": "Delegated authority",
    "request_created": "Request submitted",
}


def compute_aging_days(state: Dict[str, Any]) -> Optional[int]:
    """Whole days since the request was created, for SLA/aging indicators."""
    created = _parse_iso(state.get("created_at"))
    if created is None:
        return None
    return max(0, (_now_utc() - created).days)


def compute_days_to_expiry(state: Dict[str, Any]) -> Optional[int]:
    """Whole days until the SLA expiry window closes (negative once past)."""
    expiry = _parse_iso(state.get("expires_at"))
    if expiry is None:
        return None
    return (expiry - _now_utc()).days


def request_origin_label(request_item: Dict[str, Any]) -> str:
    """Business-facing origin: user-submitted proposal vs system-detected outlier."""
    return "Submitted proposal" if bool(request_item.get("is_submitted")) else "System-detected"


def compute_risk_indicators(
    request_item: Dict[str, Any],
    state: Dict[str, Any],
) -> List[Dict[str, str]]:
    """Surface the governance thresholds that shaped this request as risk chips.

    Pure display helper: routing decisions are made solely by ``resolve_stages``;
    these chips make the same rules visible to the reviewer.
    """
    chips: List[Dict[str, str]] = []
    domain = str(request_item.get("domain") or state.get("payload", {}).get("domain") or "")
    amount = float(request_item.get("amount") or state.get("amount") or 0.0)
    priority = str(request_item.get("priority") or "")

    if domain == DOMAIN_CAPEX:
        if amount >= CAPEX_EXEC_QUORUM_THRESHOLD:
            chips.append({"label": "Dual executive sign-off tier", "tone": "info"})
        elif amount >= CAPEX_EXEC_APPROVAL_THRESHOLD:
            chips.append({
                "label": f"Above ${CAPEX_EXEC_APPROVAL_THRESHOLD:,.0f} executive escalation",
                "tone": "warning",
            })
    elif domain == DOMAIN_MAINTENANCE and amount >= MAINT_EXEC_APPROVAL_THRESHOLD:
        chips.append({
            "label": f"Above ${MAINT_EXEC_APPROVAL_THRESHOLD:,.0f} executive escalation",
            "tone": "warning",
        })

    if priority == "Critical":
        chips.append({"label": "Critical priority", "tone": "danger"})

    if str(state.get("status")) in (STATUS_PENDING, STATUS_CHANGES_REQUESTED):
        to_expiry = compute_days_to_expiry(state)
        if to_expiry is not None and to_expiry <= 3:
            chips.append({"label": "Expires soon", "tone": "danger"})
        else:
            aging = compute_aging_days(state)
            if aging is not None and aging >= 7:
                chips.append({"label": f"Aging · {aging} days in review", "tone": "warning"})

    return chips


# ---------------------------------------------------------------------------
# Inbox query helpers
# ---------------------------------------------------------------------------

def load_store_items(domain: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return display items reconstructed from persisted records (shared across users)."""
    items: List[Dict[str, Any]] = []
    for record in approval_store.load_requests(domain):
        record = _apply_expiry(record)
        payload = dict(record.get("payload") or {})
        payload["id"] = record["request_id"]
        payload["domain"] = record["domain"]
        payload.setdefault("evidence_df", pd.DataFrame())
        items.append(payload)
    return items


def _can_act_on_stage(auth_ctx: AuthorizationContext, state: Dict[str, Any]) -> bool:
    persona_key = auth_ctx.active_persona.key if auth_ctx.active_persona else ""
    if str(state.get("status")) != STATUS_PENDING:
        return False
    awaiting = set(state.get("awaiting_personas") or [])
    if persona_key in awaiting:
        return True
    delegates = set((state.get("stage_delegates") or {}).get(_stage_key_of(state)) or [])
    return _actor_id(auth_ctx) in delegates


def _stage_key_of(state: Dict[str, Any]) -> str:
    stages = state.get("stages") or []
    idx = int(state.get("current_stage") or 0)
    if 0 <= idx < len(stages):
        return str(stages[idx].get("key") or "")
    return ""


def list_inbox_requests(
    auth_ctx: AuthorizationContext,
) -> Dict[str, List[Dict[str, Any]]]:
    """Bucket every persisted request into review / submitted / decided collections.

    Returns a dict with 'pending_my_review', 'my_submissions', and 'recent_decisions'
    lists of (item, state) tuples, newest first.
    """
    actor = _actor_id(auth_ctx)
    pending_review: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    my_submissions: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    decided: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []

    for item in load_store_items():
        record = approval_store.load_request(str(item.get("id")))
        if record is None:
            continue
        state = _state_entry(record)
        submitted_by = str(state.get("submitted_by_id") or "")
        status = str(state.get("status"))
        if status in (STATUS_PENDING, STATUS_CHANGES_REQUESTED) and submitted_by == actor:
            my_submissions.append((item, state))
        if _can_act_on_stage(auth_ctx, state):
            pending_review.append((item, state))
        if status in (STATUS_APPROVED, STATUS_REJECTED, STATUS_WITHDRAWN, STATUS_EXPIRED):
            decided.append((item, state))

    return {
        "pending_my_review": pending_review,
        "my_submissions": my_submissions,
        "recent_decisions": decided,
    }


# ---------------------------------------------------------------------------
# UI rendering
# ---------------------------------------------------------------------------

def _render_stage_progress(state: Dict[str, Any]) -> None:
    """Render the approval chain as a visual stepper (stages, quorum, approvers)."""
    stages = state.get("stages") or []
    if not stages:
        return
    current = int(state.get("current_stage") or 0)
    status = str(state.get("status"))
    approvals = state.get("stage_approvals") or {}
    parts: List[str] = []
    for idx, stage in enumerate(stages):
        key = str(stage.get("key") or "")
        cleared = idx < current or status == STATUS_APPROVED
        active = idx == current and status == STATUS_PENDING
        names = ", ".join((approvals.get(key) or {}).get("actor_names") or [])
        have = len((approvals.get(key) or {}).get("actor_ids") or [])
        quorum = int(stage.get("quorum") or 1)
        if cleared:
            cls, mark = "done", "&#10003;"
            state_lbl = "Cleared" + (f" · {html.escape(names)}" if names else "")
        elif active:
            cls, mark = "active", str(idx + 1)
            state_lbl = "In review" + (f" · {have}/{quorum} signed" if quorum > 1 else "")
        else:
            cls, mark = "waiting", str(idx + 1)
            state_lbl = "Waiting"
        parts.append(
            f'<div class="ai-appr-step {cls}">'
            f'<div class="ai-appr-step-circle">{mark}</div>'
            f'<div class="ai-appr-step-label">{html.escape(str(stage.get("label")))}</div>'
            f'<div class="ai-appr-step-meta">{html.escape(state_lbl)}</div>'
            f'</div>'
        )
        if idx < len(stages) - 1:
            connector_cls = "done" if (idx < current or status == STATUS_APPROVED) else ""
            parts.append(f'<div class="ai-appr-connector {connector_cls}"></div>')
    st.markdown(
        '<div class="ai-approval-section-title">Approval chain</div>'
        f'<div class="ai-appr-stepper">{"".join(parts)}</div>',
        unsafe_allow_html=True,
    )


def _render_decision_timeline(state: Dict[str, Any]) -> None:
    """Render the full audit history as a styled vertical decision timeline."""
    history = list(state.get("history") or [])
    if not history:
        return
    items: List[str] = []
    for event in reversed(history):
        action = str(event.get("action") or "")
        tone = _ACTION_TONE.get(action, "neutral")
        palette = TONE_STYLES.get(tone, TONE_STYLES["neutral"])
        ts = str(event.get("created_at") or "")[:16].replace("T", " ")
        who = html.escape(str(event.get("actor_name") or "System"))
        label = html.escape(_ACTION_LABEL.get(action, action.replace("_", " ")))
        persona = html.escape(str(event.get("actor_persona") or ""))
        comment = html.escape(str(event.get("comment") or ""))
        meta = f"{ts} UTC · {who}" + (f" · {persona}" if persona and persona != "None" else "")
        comment_html = (
            f'<div class="ai-appr-tl-comment">&#8220;{comment}&#8221;</div>' if comment else ""
        )
        items.append(
            f'<div class="ai-appr-tl-item">'
            f'<div class="ai-appr-tl-dot" style="background:{palette["dot"]};"></div>'
            f'<div><div class="ai-appr-tl-head">{label}</div>'
            f'<div class="ai-appr-tl-meta">{meta}</div>{comment_html}</div>'
            f'</div>'
        )
    with st.expander(f"Decision timeline · {len(history)} events"):
        st.markdown(f'<div class="ai-appr-timeline">{"".join(items)}</div>', unsafe_allow_html=True)


def render_decision_timeline(state: Dict[str, Any]) -> None:
    """Public wrapper: one shared timeline renderer for the inbox and pages."""
    _render_decision_timeline(state)


def render_approval_card(
    auth_ctx: AuthorizationContext,
    request_item: Dict[str, Any],
    domain: str,
    page_path: str,
) -> None:
    """Public wrapper for the contextual approval card (used by the inbox page)."""
    _render_approval_card(auth_ctx, request_item, domain, page_path)


def _render_approval_card(
    auth_ctx: AuthorizationContext,
    request_item: Dict[str, Any],
    domain: str,
    page_path: str,
) -> None:
    """Render one contextual light-SaaS approval card with stage-aware controls."""
    req_id = str(request_item["id"])
    action_page: Optional[str] = page_path
    if "09_Approval_Inbox" in (page_path or ""):
        action_page = None  # inbox actions rely on persona routing, not page binding
    state = get_request_state(auth_ctx, domain, req_id)
    current_status = str(state.get("status") or STATUS_PENDING)
    is_terminal = current_status in (STATUS_APPROVED, STATUS_REJECTED, STATUS_WITHDRAWN, STATUS_EXPIRED)
    is_changes = current_status == STATUS_CHANGES_REQUESTED

    badge_html = status_badge_html(
        str(state.get("label") or "Pending approval"),
        tone=str(state.get("tone") or "warning"),
    )

    origin_label = request_origin_label(request_item)
    aging = compute_aging_days(state)
    age_caption = f"Opened {aging} {'day' if aging == 1 else 'days'} ago" if aging is not None else ""
    age_html = f'<div class="ai-approval-sub">{html.escape(age_caption)}</div>' if age_caption else ""
    risk_chips = compute_risk_indicators(request_item, state)
    risk_html = ""
    if risk_chips:
        chip_spans = "".join(
            status_badge_html(str(chip.get("label")), tone=str(chip.get("tone")))
            for chip in risk_chips
        )
        risk_html = f'<div class="ai-appr-chip-row">{chip_spans}</div>'

    with st.container(border=True):
        st.markdown(
            f'<div class="ai-approval-header">'
            f'<div>'
            f'<div class="ai-approval-title">{html.escape(str(request_item.get("title", "")))}</div>'
            f'<div class="ai-approval-sub">{html.escape(str(request_item.get("subtitle", "")))}</div>'
            f'{age_html}'
            f'</div>'
            f'<div class="ai-approval-header-badges">'
            f'{status_badge_html(origin_label, tone="info")}'
            f'{badge_html}'
            f'</div>'
            f'</div>'
            f'<div class="ai-appr-grid">'
            f'<div>'
            f'<div class="ai-appr-metric-label">{html.escape(str(request_item.get("primary_metric_label", "Amount")))}</div>'
            f'<div class="ai-appr-metric-value">{html.escape(str(request_item.get("primary_metric_value", "—")))}</div>'
            f'</div>'
            f'<div>'
            f'<div class="ai-appr-metric-label">Property</div>'
            f'<div class="ai-appr-metric-value">{html.escape(str(request_item.get("property_id", "—")))}</div>'
            f'</div>'
            f'<div>'
            f'<div class="ai-appr-metric-label">Market</div>'
            f'<div class="ai-appr-metric-value">{html.escape(str(request_item.get("market_name", "—")))}</div>'
            f'</div>'
            f'<div>'
            f'<div class="ai-appr-metric-label">{html.escape(str(request_item.get("secondary_metric_label", "Business priority")))}</div>'
            f'<div class="ai-appr-metric-value priority">{html.escape(str(request_item.get("secondary_metric_value", "High")))}</div>'
            f'</div>'
            f'</div>'
            f'{risk_html}'
            f'<div class="ai-approval-section-title">Recommendation</div>'
            f'<div class="ai-approval-copy">{html.escape(str(request_item.get("recommendation", "")))}</div>'
            f'<div class="ai-approval-section-title">Supporting evidence</div>',
            unsafe_allow_html=True,
        )

        bullets = [str(b) for b in (request_item.get("supporting_evidence") or []) if str(b).strip()]
        if bullets:
            bullet_lis = "".join(f"<li>{html.escape(b)}</li>" for b in bullets)
            st.markdown(
                f'<ul class="ai-approval-evidence">{bullet_lis}</ul>',
                unsafe_allow_html=True,
            )

        evidence_df = request_item.get("evidence_df")
        if isinstance(evidence_df, pd.DataFrame) and not evidence_df.empty:
            with st.expander("View Supporting Gold Records"):
                st.dataframe(evidence_df, use_container_width=True, hide_index=True)

        _render_stage_progress(state)

        st.markdown('<hr class="ai-approval-divider" />', unsafe_allow_html=True)

        can_approve, approve_reason = check_review_authority(
            auth_ctx, request_item, action="approve", page_path=action_page
        )
        can_reject, reject_reason = check_review_authority(
            auth_ctx, request_item, action="reject", page_path=action_page
        )
        can_request_changes, _ = check_review_authority(
            auth_ctx, request_item, action="request_changes", page_path=action_page
        )
        can_resubmit, _ = check_review_authority(
            auth_ctx, request_item, action="resubmit", page_path=action_page
        )
        can_withdraw, _ = check_review_authority(
            auth_ctx, request_item, action="withdraw", page_path=action_page
        )

        st.markdown(
            '<div class="ai-approval-section-title" style="margin-top:0;">Reviewer comments</div>'
            '<div class="ai-approval-copy" style="font-size:12px;">'
            'A comment is required when rejecting or requesting changes, and when resubmitting a revised proposal.'
            '</div>',
            unsafe_allow_html=True,
        )

        if state.get("actor"):
            st.caption(
                f"Last decision: {state['label']} by {state['actor']} ({state['timestamp_utc']})"
                + (f" — \"{state['comment']}\"" if state.get("comment") else "")
            )
        if state.get("awaiting_stage_label") and not is_terminal:
            st.caption(
                f"Awaiting: {state['awaiting_stage_label']} "
                f"(quorum {state.get('quorum', 1)} · personas: {', '.join(state.get('awaiting_personas') or [])})"
            )
        if not can_approve and not is_terminal and not is_changes:
            st.caption(f"Governance rule: {approve_reason}")

        comment_key = f"approval_comment_{domain}_{req_id}"
        err_key = f"approval_error_{domain}_{req_id}"
        comment_text = st.text_area(
            "Reviewer comments",
            key=comment_key,
            placeholder="Add your review comments...",
            height=74,
            disabled=is_terminal,
            label_visibility="collapsed",
        )

        err_msg = st.session_state.pop(err_key, None)
        if err_msg:
            st.error(err_msg)

        def _run(action: str, **kwargs: Any) -> None:
            try:
                process_approval_action(
                    auth_ctx,
                    request_item,
                    action,
                    comment=comment_text,
                    page_path=action_page,
                    **kwargs,
                )
                st.rerun()
            except (PermissionError, ValueError) as exc:
                st.session_state[err_key] = str(exc)
                st.rerun()

        c1, c2 = st.columns(2)
        with c1:
            if st.button(
                "Approve",
                key=f"approval_btn_approve_{domain}_{req_id}",
                type="primary",
                disabled=is_terminal or not can_approve,
                help=None if can_approve else approve_reason,
                use_container_width=True,
            ):
                _run("approve")
        with c2:
            if st.button(
                "Reject",
                key=f"approval_btn_reject_{domain}_{req_id}",
                type="secondary",
                disabled=is_terminal or not can_reject,
                help=None if can_reject else reject_reason,
                use_container_width=True,
            ):
                _run("reject")

        if is_changes:
            if can_resubmit:
                if st.button(
                    "Resubmit Revised Proposal",
                    key=f"approval_btn_resubmit_{domain}_{req_id}",
                    type="secondary",
                    use_container_width=True,
                ):
                    _run("resubmit")
        else:
            if st.button(
                "Request Changes",
                key=f"approval_btn_changes_{domain}_{req_id}",
                type="secondary",
                disabled=is_terminal or not can_request_changes,
                use_container_width=True,
            ):
                _run("request_changes")

        if can_withdraw and not is_terminal:
            if st.button(
                "Withdraw Request",
                key=f"approval_btn_withdraw_{domain}_{req_id}",
                type="secondary",
                use_container_width=True,
            ):
                _run("withdraw")

        if can_approve and not is_terminal and not is_changes:
            with st.expander("Delegate Stage Authority"):
                d_name = st.text_input(
                    "Delegate display name",
                    key=f"approval_del_name_{domain}_{req_id}",
                )
                d_id = st.text_input(
                    "Delegate user ID",
                    key=f"approval_del_id_{domain}_{req_id}",
                )
                if st.button(
                    "Confirm Delegation",
                    key=f"approval_btn_delegate_{domain}_{req_id}",
                    type="secondary",
                    use_container_width=True,
                ):
                    _run("delegate", delegate_to_id=d_id, delegate_to_name=d_name)

        _render_decision_timeline(state)


def _render_submission_expander(
    auth_ctx: AuthorizationContext,
    domain: str,
    source_df: Optional[pd.DataFrame],
    page_path: str,
) -> None:
    """Render a compact domain-specific proposal submission form backed by Gold properties."""
    persona_key = auth_ctx.active_persona.key if auth_ctx.active_persona else ""
    if persona_key not in DOMAIN_SUBMIT_PERSONAS.get(domain, frozenset()):
        return

    if source_df is None or source_df.empty or "property_id" not in source_df.columns:
        return

    props = sorted(source_df["property_id"].dropna().astype(str).unique().tolist())
    if not props:
        return

    expander_labels = {
        DOMAIN_CAPEX: "Submit New CapEx / Renovation Proposal",
        DOMAIN_MAINTENANCE: "Submit Extraordinary Maintenance Authorization",
        DOMAIN_CORRECTIVE_ACTION: "Submit Property Corrective Action Plan",
    }
    with st.expander(expander_labels[domain]):
        s1, s2 = st.columns([1.4, 1.0])
        with s1:
            sel_prop = st.selectbox(
                "Property ID",
                props,
                key=f"sub_prop_{domain}",
            )
        prop_rows = source_df[source_df["property_id"].astype(str) == str(sel_prop)]
        market_name = (
            str(prop_rows.iloc[0]["market_name"])
            if not prop_rows.empty and "market_name" in prop_rows.columns
            else "Portfolio"
        )
        with s2:
            priority = st.selectbox(
                "Business Priority",
                ["High", "Critical", "Medium"],
                key=f"sub_priority_{domain}",
            )

        amount = 0.0
        category = ""
        if domain in (DOMAIN_CAPEX, DOMAIN_MAINTENANCE):
            a1, a2 = st.columns(2)
            with a1:
                amount = float(
                    st.number_input(
                        "Requested Amount ($)",
                        min_value=1000.0,
                        max_value=5000000.0,
                        value=18500.0 if domain == DOMAIN_CAPEX else 4500.0,
                        step=500.0,
                        key=f"sub_amount_{domain}",
                    )
                )
            with a2:
                cat_opts = (
                    ["HVAC Replacement", "Roofing", "Renovation", "Property Improvement", "Major Asset Replacement"]
                    if domain == DOMAIN_CAPEX
                    else ["Emergency Vendor Repair", "Structural / MEP Override", "Escalated Backlog Relief"]
                )
                category = st.selectbox("Category", cat_opts, key=f"sub_cat_{domain}")
        else:
            category = st.selectbox(
                "Corrective Plan Type",
                ["Occupancy Recovery", "NOI Stabilization", "OpEx Cost Reduction"],
                key=f"sub_cat_{domain}",
            )

        default_title = (
            f"CapEx Request — Property {sel_prop}"
            if domain == DOMAIN_CAPEX
            else (
                f"Extraordinary Maintenance — Property {sel_prop}"
                if domain == DOMAIN_MAINTENANCE
                else f"Corrective Action Plan — Property {sel_prop}"
            )
        )
        req_title = st.text_input("Request Title", value=default_title, key=f"sub_title_{domain}")
        just_lbl = (
            "Investment Justification"
            if domain == DOMAIN_CAPEX
            else (
                "Operational & Safety Justification"
                if domain == DOMAIN_MAINTENANCE
                else "Proposed Corrective Action & Expected Impact"
            )
        )
        justification = st.text_area(
            just_lbl,
            placeholder="Describe scope, Gold metric driver, and expected operational benefit...",
            key=f"sub_just_{domain}",
            height=72,
        )

        if st.button("Submit Request for Approval", key=f"sub_submit_{domain}", type="primary"):
            try:
                created = create_submitted_request(
                    auth_ctx,
                    domain=domain,
                    property_id=str(sel_prop),
                    market_name=market_name,
                    title=req_title,
                    justification=justification,
                    priority=priority,
                    amount=amount,
                    category=category,
                    evidence_df=prop_rows.head(3),
                    page_path=page_path,
                )
                st.session_state[f"_pending_select_first_{domain}"] = True
                st.success(f"Submitted '{created['title']}' for governance review.")
                st.rerun()
            except (PermissionError, ValueError) as exc:
                st.error(str(exc))


def _persist_auto_requests(
    domain: str,
    auto_items: List[Dict[str, Any]],
) -> None:
    """Register newly detected auto-governance requests in the shared store (create-only)."""
    for item in auto_items:
        req_id = str(item.get("id") or "")
        if not req_id:
            continue
        try:
            if approval_store.load_request(req_id) is None:
                _ensure_record(item)
        except Exception:
            continue


def render_contextual_approval_section(
    auth_ctx: AuthorizationContext,
    domain: str,
    source_df: Optional[pd.DataFrame],
    page_path: str,
) -> None:
    """Render the contextual Approval Workflow section for Pages 05, 04, or 02 only."""
    try:
        expected_page = _require_valid_auth_for_domain(auth_ctx, domain, page_path=page_path)
    except (PermissionError, ValueError):
        return

    if domain == DOMAIN_CAPEX:
        auto_items = build_capex_approval_requests(source_df)
        sec_title = "CapEx Investment Approvals"
        sec_sub = "Contextual capital authorization queue for significant CapEx, renovation, and major asset replacements."
        empty_title = "No CapEx Approval Requests Pending"
        empty_msg = f"No filtered records meet the >= ${CAPEX_SIGNIFICANT_THRESHOLD:,.0f} capital review threshold."
    elif domain == DOMAIN_MAINTENANCE:
        auto_items = build_maintenance_approval_requests(source_df)
        sec_title = "Extraordinary Maintenance Authorizations"
        sec_sub = "Escalated approval gate reserved strictly for high-cost outliers, major vendor repairs, or SLA backlog escalations."
        empty_title = "No Extraordinary Maintenance Authorizations Required"
        empty_msg = (
            f"All filtered properties remain within routine maintenance guardrails "
            f"(< ${MAINT_UNIT_COST_THRESHOLD:,.0f}/order and < ${MAINT_TOTAL_SPEND_THRESHOLD:,.0f} total spend)."
        )
    else:
        auto_items = build_corrective_action_requests(source_df)
        sec_title = "Corrective Action Plan Approvals"
        sec_sub = "Asset governance review for submitted turnaround plans on low-occupancy, negative-NOI, or high-OpEx properties."
        empty_title = "No Corrective Action Plans Triggered"
        empty_msg = "All filtered properties remain within healthy occupancy and NOI guardrails."

    _persist_auto_requests(domain, auto_items)

    requests = auto_items + load_store_items(domain)
    seen: set = set()
    merged: List[Dict[str, Any]] = []
    for item in requests:
        rid = str(item.get("id") or "")
        if not rid or rid in seen:
            continue
        seen.add(rid)
        merged.append(item)

    pending_cnt = sum(
        1
        for item in merged
        if get_request_state(auth_ctx, domain, item["id"])["status"]
        in (STATUS_PENDING, STATUS_CHANGES_REQUESTED)
    )
    render_section_header(
        title=sec_title,
        subtitle=sec_sub,
        badge=f"{pending_cnt} Pending" if merged else "0 Pending",
        badge_tone="warning" if pending_cnt > 0 else "success",
    )

    if not merged:
        render_empty_state(empty_title, empty_msg, tone="success")
        _render_submission_expander(auth_ctx, domain, source_df, expected_page)
        return

    if len(merged) > 1:
        options = list(range(len(merged)))
        sel_key = f"approval_selected_idx_{domain}"
        if st.session_state.pop(f"_pending_select_first_{domain}", False):
            st.session_state[sel_key] = 0
        elif sel_key not in st.session_state or int(st.session_state.get(sel_key, 0) or 0) >= len(merged):
            st.session_state[sel_key] = 0

        def _fmt_idx(i: int) -> str:
            req = merged[i]
            st_meta = get_request_state(auth_ctx, domain, req["id"])
            return (
                f"{req['title']} · {req.get('primary_metric_value', '')} · "
                f"{request_origin_label(req)} [{st_meta['label']}]"
            )

        selected_idx = int(
            st.selectbox(
                "Open approval request",
                options,
                format_func=_fmt_idx,
                key=sel_key,
            )
            or 0
        )
    else:
        selected_idx = 0

    _render_approval_card(auth_ctx, merged[selected_idx], domain, expected_page)
    _render_submission_expander(auth_ctx, domain, source_df, expected_page)
