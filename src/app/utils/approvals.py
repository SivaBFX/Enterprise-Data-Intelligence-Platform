"""Contextual, domain-scoped approval workflow engine and light-SaaS card UI.

Strict placement:
- CapEx Approvals: ``pages/05_Investment_CapEx.py`` only
- Extraordinary Maintenance Authorizations: ``pages/04_Maintenance_Intelligence.py`` only
- Property Corrective Action Plans: ``pages/02_Property_Intelligence.py`` only

Never rendered on Executive Overview Home Decision Brief / Inspection drawers,
Market Intelligence, Performance Analytics, AI Assistant, or Platform Health pages.
"""

from datetime import datetime, timezone
import hashlib
import html
import re
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

from utils.authorization import AuthorizationContext
from utils.database import coerce_numeric
from utils.monitoring import record_event
from utils.ui import render_empty_state, render_section_header, status_badge_html

DOMAIN_CAPEX = "capex"
DOMAIN_MAINTENANCE = "maintenance"
DOMAIN_CORRECTIVE_ACTION = "corrective_action"

DOMAIN_TO_PAGE: Dict[str, str] = {
    DOMAIN_CAPEX: "pages/05_Investment_CapEx.py",
    DOMAIN_MAINTENANCE: "pages/04_Maintenance_Intelligence.py",
    DOMAIN_CORRECTIVE_ACTION: "pages/02_Property_Intelligence.py",
}

DOMAIN_REVIEW_PERSONAS: Dict[str, frozenset] = {
    DOMAIN_CAPEX: frozenset({"portfolio_exec", "maintenance_capex"}),
    DOMAIN_MAINTENANCE: frozenset({"maintenance_capex"}),
    DOMAIN_CORRECTIVE_ACTION: frozenset({"asset_manager"}),
}

DOMAIN_SUBMIT_PERSONAS: Dict[str, frozenset] = {
    DOMAIN_CAPEX: frozenset({"portfolio_exec", "maintenance_capex"}),
    DOMAIN_MAINTENANCE: frozenset({"maintenance_capex"}),
    DOMAIN_CORRECTIVE_ACTION: frozenset({"asset_manager"}),
}

CAPEX_SIGNIFICANT_THRESHOLD = 15000.0
CAPEX_EXEC_APPROVAL_THRESHOLD = 25000.0

MAINT_UNIT_COST_THRESHOLD = 1500.0
MAINT_TOTAL_SPEND_THRESHOLD = 25000.0
MAINT_SLA_ESCALATION_DAYS = 10.0
MAINT_SLA_BACKLOG_MIN = 3

CORRECTIVE_OCCUPANCY_THRESHOLD = 85.0
CORRECTIVE_OPEX_THRESHOLD = 45.0

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_CHANGES_REQUESTED = "changes_requested"

WORKFLOW_STATUS_META: Dict[str, Dict[str, str]] = {
    STATUS_PENDING: {"label": "Pending approval", "tone": "warning"},
    STATUS_APPROVED: {"label": "Approved", "tone": "success"},
    STATUS_REJECTED: {"label": "Rejected", "tone": "danger"},
    STATUS_CHANGES_REQUESTED: {"label": "Changes Requested", "tone": "info"},
}

ACTION_TO_STATUS: Dict[str, str] = {
    "approve": STATUS_APPROVED,
    "reject": STATUS_REJECTED,
    "request_changes": STATUS_CHANGES_REQUESTED,
    "resubmit": STATUS_PENDING,
}

ALLOWED_TRANSITIONS: Dict[str, frozenset] = {
    STATUS_PENDING: frozenset({STATUS_APPROVED, STATUS_REJECTED, STATUS_CHANGES_REQUESTED}),
    STATUS_CHANGES_REQUESTED: frozenset({STATUS_APPROVED, STATUS_REJECTED, STATUS_PENDING}),
    STATUS_APPROVED: frozenset(),
    STATUS_REJECTED: frozenset(),
}

COMMENT_REQUIRED_ACTIONS = frozenset({"reject", "request_changes", "resubmit"})


def _slugify(value: object) -> str:
    """Return a clean identifier slug safe for Streamlit widget keys and IDs."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(value or "item")).strip("_")
    return cleaned[:48] or "item"


def _workflow_store_key(auth_ctx: AuthorizationContext, domain: str) -> str:
    """Return a session-state store key scoped cleanly to user identity and domain."""
    raw = f"{auth_ctx.identity.user_id}|{auth_ctx.identity.email}|{domain}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"_ctx_workflow_{domain}_{digest}"


def _submitted_store_key(auth_ctx: AuthorizationContext, domain: str) -> str:
    """Return a session-state key for user-submitted requests scoped to user and domain."""
    raw = f"{auth_ctx.identity.user_id}|{auth_ctx.identity.email}|{domain}|submitted"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"_ctx_submitted_{domain}_{digest}"


def _require_valid_auth_for_domain(
    auth_ctx: AuthorizationContext,
    domain: str,
    page_path: Optional[str] = None,
) -> str:
    """Fail-closed validation of user identity, active persona, and domain page access."""
    expected_page = DOMAIN_TO_PAGE.get(domain)
    if expected_page is None:
        raise ValueError(f"Unsupported approval domain: {domain!r}")
    if page_path is not None and page_path != expected_page:
        raise PermissionError(
            f"Approval domain '{domain}' cannot run inside page '{page_path}'."
        )
    if (
        not auth_ctx.is_authorized
        or auth_ctx.active_persona is None
        or auth_ctx.active_persona not in auth_ctx.authorized_personas
    ):
        raise PermissionError("Authorized persona context is required for approval workflows.")
    if expected_page not in auth_ctx.allowed_pages:
        raise PermissionError(
            f"Persona '{auth_ctx.active_persona.key}' is not authorized for '{expected_page}'."
        )
    return expected_page


def check_review_authority(
    auth_ctx: AuthorizationContext,
    request_item: Dict[str, Any],
    action: str = "approve",
    page_path: Optional[str] = None,
) -> Tuple[bool, str]:
    """Return (allowed, reason) enforcing role limits, page binding, and separation of duties."""
    domain = str(request_item.get("domain") or "")
    try:
        _require_valid_auth_for_domain(auth_ctx, domain, page_path=page_path)
    except (PermissionError, ValueError) as exc:
        return False, str(exc)

    persona_key = auth_ctx.active_persona.key  # type: ignore[union-attr]
    actor_id = auth_ctx.identity.cache_key[:10]
    submitted_by_id = str(request_item.get("submitted_by_id") or "")

    if action == "resubmit":
        if persona_key not in DOMAIN_SUBMIT_PERSONAS.get(domain, frozenset()):
            return False, f"Persona '{persona_key}' cannot resubmit {domain} requests."
        return True, "Authorized to resubmit revised proposal."

    if persona_key not in DOMAIN_REVIEW_PERSONAS.get(domain, frozenset()):
        return (
            False,
            f"Role '{auth_ctx.active_persona.full_title}' does not hold review authority for {domain}.",
        )

    if domain == DOMAIN_CAPEX:
        amount = float(request_item.get("amount") or 0.0)
        if amount >= CAPEX_EXEC_APPROVAL_THRESHOLD and persona_key != "portfolio_exec":
            return (
                False,
                f"CapEx requests >= ${CAPEX_EXEC_APPROVAL_THRESHOLD:,.0f} require Portfolio Executive approval.",
            )

    if (
        action == "approve"
        and submitted_by_id
        and submitted_by_id not in ("gold_monitor", "system")
        and submitted_by_id == actor_id
    ):
        return (
            False,
            "Separation of duties: submitter cannot approve their own submitted request.",
        )

    return True, "Authorized reviewer."


def get_request_state(
    auth_ctx: AuthorizationContext,
    domain: str,
    request_id: str,
) -> Dict[str, Any]:
    """Return current approval state entry for a request, defaulting cleanly to pending."""
    default_meta = WORKFLOW_STATUS_META[STATUS_PENDING]
    default_state: Dict[str, Any] = {
        "status": STATUS_PENDING,
        "label": default_meta["label"],
        "tone": default_meta["tone"],
        "actor": None,
        "actor_persona": None,
        "timestamp_utc": None,
        "comment": "",
        "history": [],
    }
    try:
        _require_valid_auth_for_domain(auth_ctx, domain)
        store = st.session_state.get(_workflow_store_key(auth_ctx, domain))
        if isinstance(store, dict) and isinstance(store.get(request_id), dict):
            saved = dict(store[request_id])
            saved["history"] = list(saved.get("history") or [])
            return saved
    except (PermissionError, ValueError):
        return default_state
    except Exception:
        return default_state
    return default_state


def process_approval_action(
    auth_ctx: AuthorizationContext,
    request_item: Dict[str, Any],
    action: str,
    comment: str = "",
    page_path: Optional[str] = None,
    actor_type: str = "human",
) -> Dict[str, Any]:
    """Validate authority, comments, and state transitions, then persist workflow audit entry."""
    if actor_type != "human" or bool(request_item.get("auto_approve")):
        raise PermissionError(
            "Automated or AI agent actors cannot approve, reject, or modify workflow state."
        )

    if action not in ACTION_TO_STATUS:
        raise ValueError(f"Unsupported approval action: {action!r}")

    domain = str(request_item.get("domain") or "")
    _require_valid_auth_for_domain(auth_ctx, domain, page_path=page_path)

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

    request_id = str(request_item.get("id") or "")
    if not request_id:
        raise ValueError("Approval request item must include a valid 'id'.")

    current = get_request_state(auth_ctx, domain, request_id)
    current_status = str(current.get("status") or STATUS_PENDING)
    target_status = ACTION_TO_STATUS[action]

    if target_status not in ALLOWED_TRANSITIONS.get(current_status, frozenset()):
        current_label = WORKFLOW_STATUS_META.get(current_status, {}).get("label", current_status)
        raise ValueError(
            f"Invalid transition: request is already '{current_label}' and cannot transition via '{action}'."
        )

    meta = WORKFLOW_STATUS_META[target_status]
    actor_id = auth_ctx.identity.cache_key[:10]
    persona_key = auth_ctx.active_persona.key  # type: ignore[union-attr]
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    history = list(current.get("history") or [])
    history.append(
        {
            "action": action,
            "from_status": current_status,
            "to_status": target_status,
            "actor": auth_ctx.identity.display_name,
            "actor_persona": persona_key,
            "actor_id": actor_id,
            "timestamp_utc": now_utc,
            "comment": cleaned_comment,
        }
    )

    entry = {
        "status": target_status,
        "label": meta["label"],
        "tone": meta["tone"],
        "actor": auth_ctx.identity.display_name,
        "actor_persona": persona_key,
        "actor_id": actor_id,
        "timestamp_utc": now_utc,
        "comment": cleaned_comment,
        "history": history,
    }
    store = st.session_state.setdefault(_workflow_store_key(auth_ctx, domain), {})
    store[request_id] = entry

    record_event(
        category="workflow_approval",
        target=f"{domain}:{request_id}",
        status="ok" if target_status == STATUS_APPROVED else "warning",
        duration_ms=0.0,
        detail=(
            f"action={action} status={target_status} persona={persona_key} "
            f"actor={actor_id} has_comment={bool(cleaned_comment)}"
        ),
    )
    return dict(entry)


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
    """Create and persist a user-submitted workflow request for an eligible business domain."""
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

    actor_id = auth_ctx.identity.cache_key[:10]
    submitted_list = st.session_state.setdefault(
        _submitted_store_key(auth_ctx, domain), []
    )
    seq = len(submitted_list) + 1
    req_id = f"sub_{domain}_{_slugify(cleaned_prop)}_{seq}"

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
        "submitted_by_id": actor_id,
        "submitted_by_label": auth_ctx.identity.display_name,
        "is_submitted": True,
        "ai_advisory_only": False,
    }
    submitted_list.append(item)
    record_event(
        category="workflow_submission",
        target=f"{domain}:{req_id}",
        status="ok",
        duration_ms=0.0,
        detail=f"persona={persona_key} actor={actor_id} amount={float(amount):.0f}",
    )
    return item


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
        priority = "Critical" if is_exec_tier else "High"
        scope_note = (
            f"Exceeds ${CAPEX_EXEC_APPROVAL_THRESHOLD:,.0f} executive threshold; requires Portfolio Executive authorization."
            if is_exec_tier
            else f"Exceeds ${threshold:,.0f} significant CapEx threshold; eligible for capital governance review."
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

        is_critical = noi <= 0.0 or occ < 75.0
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


def _get_submitted_requests(
    auth_ctx: AuthorizationContext,
    domain: str,
) -> List[Dict[str, Any]]:
    """Return user-submitted requests stored for this authorized user and domain."""
    try:
        _require_valid_auth_for_domain(auth_ctx, domain)
        raw = st.session_state.get(_submitted_store_key(auth_ctx, domain))
        return list(raw) if isinstance(raw, list) else []
    except (PermissionError, ValueError):
        return []
    except Exception:
        return []


def _render_approval_card(
    auth_ctx: AuthorizationContext,
    request_item: Dict[str, Any],
    domain: str,
    page_path: str,
) -> None:
    """Render one contextual light-SaaS approval card modeled after the reference UI."""
    req_id = str(request_item["id"])
    state = get_request_state(auth_ctx, domain, req_id)
    current_status = str(state.get("status") or STATUS_PENDING)
    is_terminal = current_status in (STATUS_APPROVED, STATUS_REJECTED)

    badge_html = status_badge_html(
        str(state.get("label") or "Pending approval"),
        tone=str(state.get("tone") or "warning"),
    )

    with st.container(border=True):
        st.markdown(
            f'<div class="ai-approval-header">'
            f'<div>'
            f'<div class="ai-approval-title">{html.escape(str(request_item.get("title", "")))}</div>'
            f'<div class="ai-approval-sub">{html.escape(str(request_item.get("subtitle", "")))}</div>'
            f'</div>'
            f'<div>{badge_html}</div>'
            f'</div>'
            f'<div class="ai-approval-meta-grid">'
            f'<div>'
            f'<div class="ai-approval-meta-label">{html.escape(str(request_item.get("primary_metric_label", "Amount")))}</div>'
            f'<div class="ai-approval-meta-value">{html.escape(str(request_item.get("primary_metric_value", "—")))}</div>'
            f'</div>'
            f'<div>'
            f'<div class="ai-approval-meta-label">{html.escape(str(request_item.get("secondary_metric_label", "Business priority")))}</div>'
            f'<div class="ai-approval-meta-value priority">{html.escape(str(request_item.get("secondary_metric_value", "High")))}</div>'
            f'</div>'
            f'</div>'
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

        st.markdown('<hr class="ai-approval-divider" />', unsafe_allow_html=True)

        can_approve, approve_reason = check_review_authority(
            auth_ctx, request_item, action="approve", page_path=page_path
        )
        can_reject, reject_reason = check_review_authority(
            auth_ctx, request_item, action="reject", page_path=page_path
        )
        can_request_changes, _ = check_review_authority(
            auth_ctx, request_item, action="request_changes", page_path=page_path
        )

        st.markdown(
            '<div class="ai-approval-section-title" style="margin-top:0;">Reviewer comments</div>',
            unsafe_allow_html=True,
        )

        if state.get("actor"):
            st.caption(
                f"Last decision: {state['label']} by {state['actor']} ({state['timestamp_utc']})"
                + (f" — \"{state['comment']}\"" if state.get("comment") else "")
            )
        elif not can_approve:
            st.caption(f"Governance rule: {approve_reason}")
        else:
            st.caption("Comments are optional for approval and required for Reject or Request Changes.")

        comment_key = f"approval_comment_{domain}_{req_id}"
        err_key = f"approval_error_{domain}_{req_id}"
        if comment_key not in st.session_state and state.get("comment"):
            st.session_state[comment_key] = str(state["comment"])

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
                try:
                    process_approval_action(
                        auth_ctx,
                        request_item,
                        "approve",
                        comment=comment_text,
                        page_path=page_path,
                    )
                    st.rerun()
                except (PermissionError, ValueError) as exc:
                    st.session_state[err_key] = str(exc)
                    st.rerun()

        with c2:
            if st.button(
                "Reject",
                key=f"approval_btn_reject_{domain}_{req_id}",
                type="secondary",
                disabled=is_terminal or not can_reject,
                help=None if can_reject else reject_reason,
                use_container_width=True,
            ):
                try:
                    process_approval_action(
                        auth_ctx,
                        request_item,
                        "reject",
                        comment=comment_text,
                        page_path=page_path,
                    )
                    st.rerun()
                except (PermissionError, ValueError) as exc:
                    st.session_state[err_key] = str(exc)
                    st.rerun()

        if current_status == STATUS_CHANGES_REQUESTED:
            if st.button(
                "Resubmit Revised Proposal",
                key=f"approval_btn_resubmit_{domain}_{req_id}",
                type="secondary",
                use_container_width=True,
            ):
                try:
                    process_approval_action(
                        auth_ctx,
                        request_item,
                        "resubmit",
                        comment=comment_text,
                        page_path=page_path,
                    )
                    st.rerun()
                except (PermissionError, ValueError) as exc:
                    st.session_state[err_key] = str(exc)
                    st.rerun()
        else:
            if st.button(
                "Request Changes",
                key=f"approval_btn_changes_{domain}_{req_id}",
                type="secondary",
                disabled=is_terminal or not can_request_changes,
                use_container_width=True,
            ):
                try:
                    process_approval_action(
                        auth_ctx,
                        request_item,
                        "request_changes",
                        comment=comment_text,
                        page_path=page_path,
                    )
                    st.rerun()
                except (PermissionError, ValueError) as exc:
                    st.session_state[err_key] = str(exc)
                    st.rerun()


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

    submitted_items = _get_submitted_requests(auth_ctx, domain)
    requests = submitted_items[::-1] + auto_items

    pending_cnt = sum(
        1 for item in requests if get_request_state(auth_ctx, domain, item["id"])["status"] == STATUS_PENDING
    )
    render_section_header(
        title=sec_title,
        subtitle=sec_sub,
        badge=f"{pending_cnt} Pending" if requests else "0 Pending",
        badge_tone="warning" if pending_cnt > 0 else "success",
    )

    if not requests:
        render_empty_state(empty_title, empty_msg, tone="success")
        _render_submission_expander(auth_ctx, domain, source_df, expected_page)
        return

    if len(requests) > 1:
        options = list(range(len(requests)))
        sel_key = f"approval_selected_idx_{domain}"
        if st.session_state.pop(f"_pending_select_first_{domain}", False):
            st.session_state[sel_key] = 0
        elif sel_key not in st.session_state or int(st.session_state.get(sel_key, 0) or 0) >= len(requests):
            st.session_state[sel_key] = 0

        def _fmt_idx(i: int) -> str:
            req = requests[i]
            st_meta = get_request_state(auth_ctx, domain, req["id"])
            return f"{req['title']} · {req['primary_metric_value']} [{st_meta['label']}]"

        selected_idx = int(
            st.selectbox(
                "Select Approval Request",
                options,
                format_func=_fmt_idx,
                key=sel_key,
            )
            or 0
        )
    else:
        selected_idx = 0

    _render_approval_card(auth_ctx, requests[selected_idx], domain, expected_page)
    _render_submission_expander(auth_ctx, domain, source_df, expected_page)
