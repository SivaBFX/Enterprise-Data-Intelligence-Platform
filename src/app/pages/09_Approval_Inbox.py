"""Unified approval inbox across CapEx, Maintenance, and Corrective Action domains.

Aggregates every persisted approval request from the shared workflow store,
lets reviewers act on requests for any domain they hold stage authority over,
and gives submitters full visibility into decisions on their requests.
"""

import html
from typing import Any, Dict, List, Tuple

import pandas as pd
import streamlit as st

from utils.approvals import (
    DELEGATION_SCOPE_ALL,
    DELEGATION_SCOPE_MARKET,
    DELEGATION_SCOPE_PROPERTY,
    DOMAIN_CAPEX,
    DOMAIN_CORRECTIVE_ACTION,
    DOMAIN_LABELS,
    DOMAIN_MAINTENANCE,
    STATUS_APPROVED,
    STATUS_CHANGES_REQUESTED,
    STATUS_EXPIRED,
    STATUS_PENDING,
    STATUS_REJECTED,
    STATUS_WITHDRAWN,
    create_delegation,
    delegation_expiry_from_days,
    list_domain_stages,
    list_inbox_requests,
    process_batch_approvals,
    render_approval_card,
    revoke_delegation,
)
from utils.authorization import require_authorized_page
from utils.ui import (
    apply_theme,
    render_empty_state,
    render_header,
    render_kpi_row,
    render_page_header,
    render_section_header,
    status_badge_html,
)

PAGE_PATH = "pages/09_Approval_Inbox.py"

st.set_page_config(
    page_title="Approval Inbox · Enterprise SaaS",
    page_icon=":material/approval:",
    layout="wide",
)


def _request_row(item: Dict[str, Any], state: Dict[str, Any]) -> str:
    """Compact one-line summary of a request for lists and selectors."""
    domain = DOMAIN_LABELS.get(str(item.get("domain") or ""), str(item.get("domain") or ""))
    return (
        f"{domain} · {item.get('title', 'Untitled request')} · "
        f"{item.get('primary_metric_value', '')} [{state.get('label', 'Pending')}]"
    )


def _render_decisions_table(pairs: List[Tuple[Dict[str, Any], Dict[str, Any]]]) -> None:
    """Render decided requests with their latest decision context."""
    if not pairs:
        render_empty_state(
            "No Decisions Yet",
            "Approved, rejected, withdrawn, and expired requests will appear here with their full audit trail.",
            tone="success",
        )
        return
    rows = []
    for item, state in pairs:
        rows.append(
            {
                "Domain": DOMAIN_LABELS.get(str(item.get("domain") or ""), ""),
                "Request": item.get("title", ""),
                "Market": item.get("market_name", ""),
                "Amount": item.get("primary_metric_value", ""),
                "Status": state.get("label", ""),
                "Last decision by": state.get("actor") or "—",
                "Decided (UTC)": state.get("timestamp_utc") or "",
            }
        )
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    for item, state in pairs[:5]:
        with st.expander(f"Timeline — {item.get('title', '')}"):
            for event in reversed(list(state.get("history") or [])):
                ts = str(event.get("created_at") or "")[:16].replace("T", " ")
                st.markdown(
                    f"**{ts} UTC** · {html.escape(str(event.get('actor_name') or 'System'))} · "
                    f"{html.escape(str(event.get('action') or '').replace('_', ' '))}"
                    + (f' — "{html.escape(str(event.get("comment") or ""))}"' if event.get("comment") else "")
                )


def _delegation_context_caption(delegation: Dict[str, Any]) -> str:
    """One-line context for the delegation covering a pending request."""
    from_name = str(delegation.get("from_user_name") or "")
    from_id = str(delegation.get("from_user_id") or "")
    scope_type = str(delegation.get("scope_type") or "all")
    scope_value = str(delegation.get("scope_value") or "")
    scope_label = {
        "all": "all requests",
        "market": f"market '{scope_value}'",
        "property": f"property '{scope_value}'",
        "request": "this request",
    }.get(scope_type, scope_type)
    max_amount = delegation.get("max_amount")
    limit_label = (
        f" · financial limit ${float(max_amount):,.0f}"
        if max_amount not in (None, "")
        else " · no financial limit"
    )
    expires_at = str(delegation.get("expires_at") or "")
    expiry_label = (
        f" · expires {expires_at[:16].replace('T', ' ')} UTC"
        if expires_at
        else " · permanent reassignment"
    )
    return f"Acting on behalf of {from_name} ({from_id}) — scope: {scope_label}{limit_label}{expiry_label}."


def _render_delegation_create_form(auth_ctx: Any) -> None:
    """Form for creating a domain/stage delegation with scope, limit, and expiry."""
    render_section_header(
        title="Delegate Stage Authority",
        subtitle="Grant time-bound, scope- and amount-limited approval authority to another user. You must hold the stage authority yourself.",
    )
    domain_opts = [DOMAIN_CAPEX, DOMAIN_MAINTENANCE, DOMAIN_CORRECTIVE_ACTION]
    sel_domain = st.selectbox(
        "Approval domain",
        domain_opts,
        format_func=lambda d: DOMAIN_LABELS.get(d, d),
        key="dlg_domain",
    )
    stages = list_domain_stages(sel_domain)
    stage_labels = {f"{s['label']} ({s['key']})": s["key"] for s in stages}
    sel_stage_label = st.selectbox("Approval stage", list(stage_labels.keys()), key="dlg_stage")
    c1, c2 = st.columns(2)
    with c1:
        d_name = st.text_input("Delegate display name", key="dlg_name")
        d_id = st.text_input("Delegate user ID", key="dlg_id")
    with c2:
        scope_opts = [DELEGATION_SCOPE_ALL, DELEGATION_SCOPE_MARKET, DELEGATION_SCOPE_PROPERTY]
        scope = st.selectbox(
            "Scope",
            scope_opts,
            format_func=lambda s: {
                "all": "All requests",
                "market": "Single market",
                "property": "Single property",
            }.get(s, s),
            key="dlg_scope",
        )
        scope_value = st.text_input(
            "Scope value (market or property ID; leave blank for 'All requests')",
            key="dlg_scope_value",
        )
    c3, c4 = st.columns(2)
    with c3:
        d_limit = st.number_input(
            "Financial limit ($, 0 = unlimited)",
            min_value=0.0,
            max_value=5000000.0,
            value=0.0,
            step=500.0,
            key="dlg_limit",
        )
    with c4:
        d_days = st.number_input(
            "Expires in (days, 0 = permanent reassignment)",
            min_value=0,
            max_value=365,
            value=0,
            step=1,
            key="dlg_days",
        )
    reason = st.text_input("Reason (audited)", key="dlg_reason")
    if st.button("Create Delegation", key="dlg_create", type="primary"):
        try:
            record = create_delegation(
                auth_ctx,
                domain=sel_domain,
                stage_key=stage_labels[sel_stage_label],
                to_user_id=d_id,
                to_user_name=d_name,
                scope_type=scope,
                scope_value=scope_value,
                max_amount=(float(d_limit) if float(d_limit) > 0 else None),
                expires_at=delegation_expiry_from_days(d_days),
                reason=reason,
            )
            st.success(
                f"Delegated '{record['stage_key']}' authority to {record['to_user_name']}"
                f" ({record['to_user_id']})."
            )
            st.rerun()
        except (PermissionError, ValueError) as exc:
            st.error(str(exc))


def _render_delegation_row(auth_ctx: Any, delegation: Dict[str, Any]) -> None:
    """Render one granted delegation with its status and a revoke control."""
    status = str(delegation.get("status") or "active")
    tone = {"active": "success", "expired": "warning", "revoked": "neutral"}.get(status, "neutral")
    badge = status_badge_html(status.title(), tone=tone)
    domain = DOMAIN_LABELS.get(str(delegation.get("domain") or ""), str(delegation.get("domain") or ""))
    scope_type = str(delegation.get("scope_type") or "all")
    scope_value = str(delegation.get("scope_value") or "")
    scope_label = {
        "all": "All requests",
        "market": f"Market: {scope_value}",
        "property": f"Property: {scope_value}",
        "request": f"Request: {scope_value}",
    }.get(scope_type, scope_type)
    max_amount = delegation.get("max_amount")
    limit_label = f"${float(max_amount):,.0f}" if max_amount not in (None, "") else "Unlimited"
    expires_at = str(delegation.get("expires_at") or "")
    expiry_label = f"{expires_at[:16].replace('T', ' ')} UTC" if expires_at else "Permanent reassignment"
    st.markdown(
        f'<div style="display:flex;justify-content:space-between;align-items:center;">'
        f'<div><strong>{html.escape(str(delegation.get("to_user_name") or ""))}</strong>'
        f' ({html.escape(str(delegation.get("to_user_id") or ""))}) — {html.escape(domain)} ·'
        f' stage <code>{html.escape(str(delegation.get("stage_key") or ""))}</code> ·'
        f' {html.escape(scope_label)} · limit {html.escape(limit_label)} ·'
        f' {html.escape(expiry_label)}</div>'
        f'<div>{badge}</div></div>',
        unsafe_allow_html=True,
    )
    if delegation.get("reason"):
        st.caption(f"Reason: \"{delegation['reason']}\"")
    if status == "active" and st.button(
        "Revoke Delegation",
        key=f"dlg_revoke_{delegation.get('delegation_id')}",
        type="secondary",
    ):
        try:
            revoke_delegation(auth_ctx, str(delegation.get("delegation_id") or ""))
            st.success("Delegation revoked.")
            st.rerun()
        except (PermissionError, ValueError) as exc:
            st.error(str(exc))
    st.divider()


def main() -> None:
    """Render the unified approval inbox page."""
    apply_theme()
    auth_ctx = require_authorized_page(PAGE_PATH, "Approval Inbox")
    render_header(
        "Approval Inbox",
        user_name=auth_ctx.identity.display_name,
        user_role=auth_ctx.active_persona.full_title if auth_ctx.active_persona else None,
        user_initials=auth_ctx.identity.initials,
        allowed_pages=auth_ctx.allowed_pages,
        auth_ctx=auth_ctx,
    )

    render_page_header(
        title="Approval Inbox",
        description="Unified governance queue across CapEx, Extraordinary Maintenance, and Corrective Action workflows.",
        domain_label="Governance",
        status_text="Shared State",
        status_tone="success",
    )

    try:
        buckets = list_inbox_requests(auth_ctx)
    except Exception as exc:
        render_empty_state(
            "Approval Store Unavailable",
            f"The shared approval store could not be read: {type(exc).__name__}. "
            "Verify the Unity Catalog approval tables and warehouse access.",
            tone="danger",
        )
        return

    pending_review = buckets["pending_my_review"]
    my_submissions = buckets["my_submissions"]
    decisions = buckets["recent_decisions"]
    delegated_to_me = buckets["delegated_to_me"]
    delegated_by_me = buckets["delegated_by_me"]
    history = buckets["approval_history"]

    render_kpi_row(
        [
            {"label": "Awaiting my review", "value": str(len(pending_review)), "delta": None},
            {"label": "Delegated to me", "value": str(len(delegated_to_me)), "delta": None},
            {
                "label": "Active delegations granted",
                "value": str(sum(1 for d in delegated_by_me if d.get("status") == "active")),
                "delta": None,
            },
            {"label": "Approval history", "value": str(len(history)), "delta": None},
        ]
    )

    tabs = st.tabs(
        [
            f"Pending My Review ({len(pending_review)})",
            f"Delegated to Me ({len(delegated_to_me)})",
            f"Delegated by Me ({len(delegated_by_me)})",
            f"Approval History ({len(history)})",
        ]
    )

    # --- Pending my review -------------------------------------------------
    with tabs[0]:
        if not pending_review:
            render_empty_state(
                "Nothing Awaiting Your Review",
                "You are not a current-stage reviewer for any open request. New requests route to you automatically when your persona holds stage authority.",
                tone="success",
            )
        else:
            render_section_header(
                title="Batch Actions",
                subtitle="Approve every selected request you hold stage authority for. Stage chains and quorums still apply per request.",
            )
            selectable = {f"{_request_row(i, s)}": (i, s) for i, s in pending_review}
            chosen = st.multiselect(
                "Select requests to approve",
                list(selectable.keys()),
                key="inbox_batch_select",
            )
            batch_comment = st.text_area(
                "Batch reviewer comment",
                key="inbox_batch_comment",
                placeholder="Optional comment applied to all selected approvals...",
                height=68,
            )
            if st.button("Approve Selected", key="inbox_batch_approve", type="primary"):
                items = [selectable[label][0] for label in chosen]
                results = process_batch_approvals(
                    auth_ctx,
                    items,
                    comment=batch_comment,
                    page_path=PAGE_PATH,
                    action="approve",
                )
                ok = sum(1 for _, res in results if res != "error" and "error" not in res)
                st.success(f"Applied approvals to {ok}/{len(results)} selected requests.")
                for rid, res in results:
                    st.write(f"• {rid}: {res}")
                st.rerun()

            for item, state in pending_review:
                render_approval_card(auth_ctx, item, str(item.get("domain") or ""), PAGE_PATH)

    # --- Delegated to me ----------------------------------------------------
    with tabs[1]:
        if not delegated_to_me:
            render_empty_state(
                "No Delegated Approvals",
                "Requests delegated to you appear here while the delegation is active, within its financial limit, and not yet expired.",
                tone="success",
            )
        for item, state in delegated_to_me:
            st.caption(_delegation_context_caption(state.get("via_delegation") or {}))
            render_approval_card(auth_ctx, item, str(item.get("domain") or ""), PAGE_PATH)

    # --- Delegated by me ---------------------------------------------------
    with tabs[2]:
        _render_delegation_create_form(auth_ctx)
        st.divider()
        if not delegated_by_me:
            render_empty_state(
                "No Delegations Granted",
                "Create a delegation above to hand off stage approval authority with scope, financial, and time limits.",
                tone="success",
            )
        for delegation in delegated_by_me:
            _render_delegation_row(auth_ctx, delegation)

    # --- Approval history --------------------------------------------------
    with tabs[3]:
        if not history:
            render_empty_state(
                "No Approval History",
                "Requests you submitted or acted on as a reviewer will appear here with their full audit trail.",
                tone="success",
            )
        my_open_ids = {str(i.get("id")) for i, _ in my_submissions}
        open_pairs = [
            (i, s)
            for i, s in history
            if str(s.get("status")) in (STATUS_PENDING, STATUS_CHANGES_REQUESTED)
        ]
        decided_pairs = [
            (i, s)
            for i, s in history
            if str(s.get("status")) in (STATUS_APPROVED, STATUS_REJECTED, STATUS_WITHDRAWN, STATUS_EXPIRED)
        ]
        if open_pairs:
            render_section_header(
                title="Open Items",
                subtitle="Your submissions and reviews still awaiting a final decision.",
            )
        for item, state in open_pairs:
            badge = status_badge_html(state.get("label", "Pending"), tone=state.get("tone", "warning"))
            role = "Submitter" if str(item.get("id")) in my_open_ids else "Reviewer"
            st.markdown(
                f'<div style="display:flex;justify-content:space-between;align-items:center;">'
                f'<div><strong>{html.escape(str(item.get("title", "")))}</strong> — '
                f'{html.escape(str(item.get("primary_metric_value", "")))} · {role}</div>'
                f'<div>{badge}</div></div>',
                unsafe_allow_html=True,
            )
            if state.get("awaiting_stage_label") and state.get("status") == STATUS_PENDING:
                st.caption(
                    f"Awaiting: {state['awaiting_stage_label']} "
                    f"(personas: {', '.join(state.get('awaiting_personas') or [])})"
                )
            if state.get("comment"):
                st.caption(f"Latest reviewer note: \"{state['comment']}\"")
            with st.expander("Decision timeline"):
                for event in reversed(list(state.get("history") or [])):
                    ts = str(event.get("created_at") or "")[:16].replace("T", " ")
                    on_behalf = str(event.get("on_behalf_of_name") or "")
                    st.markdown(
                        f"**{ts} UTC** · {html.escape(str(event.get('actor_name') or 'System'))} · "
                        f"{html.escape(str(event.get('action') or '').replace('_', ' '))}"
                        + (
                            f" (on behalf of {html.escape(on_behalf)})"
                            if on_behalf
                            else ""
                        )
                    )
            st.divider()
        if decided_pairs:
            render_section_header(
                title="Decided",
                subtitle="Final decisions on requests you submitted or reviewed.",
            )
            _render_decisions_table(decided_pairs)


if __name__ == "__main__":
    main()
