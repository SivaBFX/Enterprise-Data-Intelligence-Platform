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
    DOMAIN_LABELS,
    STATUS_CHANGES_REQUESTED,
    STATUS_PENDING,
    compute_aging_days,
    compute_risk_indicators,
    list_inbox_requests,
    process_approval_action,
    process_batch_approvals,
    render_approval_card,
    render_decision_timeline,
    request_origin_label,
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


def _risk_summary(chips: List[Dict[str, Any]]) -> str:
    """Flatten risk chips into one scannable triage-table cell."""
    labels = [str(c.get("label")) for c in chips if c.get("label")]
    return "; ".join(labels) if labels else "—"


def _triage_rows(pairs: List[Tuple[Dict[str, Any], Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Compact triage rows for the reviewer queue: scannable before committing."""
    rows: List[Dict[str, Any]] = []
    for item, state in pairs:
        aging = compute_aging_days(state)
        rows.append(
            {
                "Request": item.get("title", ""),
                "Domain": DOMAIN_LABELS.get(str(item.get("domain") or ""), ""),
                "Amount": item.get("primary_metric_value", ""),
                "Stage": state.get("awaiting_stage_label", ""),
                "Origin": request_origin_label(item),
                "Waiting (days)": aging if aging is not None else "",
                "Risk": _risk_summary(compute_risk_indicators(item, state)),
                "Status": state.get("label", ""),
            }
        )
    return rows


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
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    for item, state in pairs[:5]:
        with st.expander(f"Timeline — {item.get('title', '')}"):
            render_decision_timeline(state)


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

    aging_review = sum(
        1
        for _, state in pending_review
        if (compute_aging_days(state) or 0) >= 7
    )

    render_kpi_row(
        [
            {
                "label": "Awaiting my review",
                "value": str(len(pending_review)),
                "caption": f"{aging_review} aging past 7 days" if aging_review else "All within SLA",
            },
            {
                "label": "My open submissions",
                "value": str(len(my_submissions)),
                "caption": "Live status until decided",
            },
            {
                "label": "Recent decisions",
                "value": str(len(decisions)),
                "caption": "Full audit trail retained",
            },
        ]
    )

    tabs = st.tabs(
        [
            f"Needs My Review ({len(pending_review)})",
            f"My Submissions ({len(my_submissions)})",
            f"Decisions ({len(decisions)})",
        ]
    )

    # --- Needs my review (triage-first) ------------------------------------
    with tabs[0]:
        if not pending_review:
            render_empty_state(
                "Nothing Awaiting Your Review",
                "You are not a current-stage reviewer for any open request. New requests route to you automatically when your persona holds stage authority.",
                tone="success",
            )
        else:
            render_section_header(
                title="Review queue",
                subtitle="Select a row to open the full request detail, evidence, and approval chain below.",
                badge=f"{len(pending_review)} awaiting review",
                badge_tone="warning",
            )
            triage_df = pd.DataFrame(_triage_rows(pending_review))
            selected_rows: List[int] = []
            try:
                selection_event = st.dataframe(
                    triage_df,
                    use_container_width=True,
                    hide_index=True,
                    on_select="rerun",
                    selection_mode="single-row",
                )
                selected_rows = list(selection_event.selection.rows)
            except TypeError:
                st.dataframe(triage_df, use_container_width=True, hide_index=True)
                labels = [
                    f"{idx + 1}. {_request_row(i, s)}"
                    for idx, (i, s) in enumerate(pending_review)
                ]
                pick = st.selectbox("Open approval request", labels, key="inbox_fallback_pick")
                if pick:
                    selected_rows = [labels.index(pick)]

            if selected_rows:
                sel_item, _sel_state = pending_review[selected_rows[0]]
                render_approval_card(auth_ctx, sel_item, str(sel_item.get("domain") or ""), PAGE_PATH)
            else:
                st.info("Select a request in the queue above to review its detail and take action.")

            render_section_header(
                title="Batch actions",
                subtitle="Apply one decision to every selected request you hold stage authority for. Stage chains and quorums still apply per request.",
                compact=True,
            )
            selectable = {f"{_request_row(i, s)}": (i, s) for i, s in pending_review}
            chosen = st.multiselect(
                "Select requests",
                list(selectable.keys()),
                key="inbox_batch_select",
            )
            batch_comment = st.text_area(
                "Batch reviewer comment (required for requesting changes)",
                key="inbox_batch_comment",
                placeholder="Optional for approvals; required when requesting changes...",
                height=68,
            )
            b1, b2 = st.columns(2)
            with b1:
                if st.button("Approve Selected", key="inbox_batch_approve", type="primary", use_container_width=True):
                    items = [selectable[label][0] for label in chosen]
                    results = process_batch_approvals(
                        auth_ctx,
                        items,
                        comment=batch_comment,
                        page_path=PAGE_PATH,
                        action="approve",
                    )
                    ok = sum(1 for _, res in results if "error" not in res)
                    st.success(f"Applied approvals to {ok}/{len(results)} selected requests.")
                    for rid, res in results:
                        st.write(f"• {rid}: {res}")
                    st.rerun()
            with b2:
                if st.button("Request Changes on Selected", key="inbox_batch_changes", type="secondary", use_container_width=True):
                    if not batch_comment.strip():
                        st.warning("A reviewer comment is required when requesting changes.")
                    else:
                        items = [selectable[label][0] for label in chosen]
                        results = process_batch_approvals(
                            auth_ctx,
                            items,
                            comment=batch_comment,
                            page_path=PAGE_PATH,
                            action="request_changes",
                        )
                        ok = sum(1 for _, res in results if "error" not in res)
                        st.success(f"Requested changes on {ok}/{len(results)} selected requests.")
                        for rid, res in results:
                            st.write(f"• {rid}: {res}")
                        st.rerun()

    # --- My submissions ----------------------------------------------------
    with tabs[1]:
        if not my_submissions:
            render_empty_state(
                "No Open Submissions",
                "Requests you submit from the Property, Maintenance, or CapEx pages appear here with live status until a decision lands.",
                tone="success",
            )
        else:
            submission_note = st.text_area(
                "Submission note",
                key="inbox_submission_note",
                placeholder="Required when resubmitting a revised proposal...",
                height=64,
            )
            for item, state in my_submissions:
                badge = status_badge_html(state.get("label", "Pending"), tone=state.get("tone", "warning"))
                origin = status_badge_html(request_origin_label(item), tone="info")
                st.markdown(
                    f'<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">'
                    f'<div><strong>{html.escape(str(item.get("title", "")))}</strong> — '
                    f'{html.escape(str(item.get("primary_metric_value", "")))}</div>'
                    f'<div style="display:flex;gap:6px;">{origin}{badge}</div></div>',
                    unsafe_allow_html=True,
                )
                if state.get("awaiting_stage_label") and str(state.get("status")) == STATUS_PENDING:
                    st.caption(
                        f"Awaiting: {state['awaiting_stage_label']} "
                        f"(personas: {', '.join(state.get('awaiting_personas') or [])})"
                    )
                if state.get("comment"):
                    st.caption(f"Latest reviewer note: \"{state['comment']}\"")
                status = str(state.get("status"))
                rid = str(item.get("id") or "")
                a1, a2 = st.columns(2)
                with a1:
                    if status == STATUS_CHANGES_REQUESTED and st.button(
                        "Resubmit Revised Proposal",
                        key=f"inbox_sub_resubmit_{rid}",
                        type="primary",
                        use_container_width=True,
                    ):
                        try:
                            process_approval_action(
                                auth_ctx,
                                item,
                                "resubmit",
                                comment=submission_note,
                                page_path=None,
                            )
                            st.success("Resubmitted for governance review.")
                            st.rerun()
                        except (PermissionError, ValueError) as exc:
                            st.error(str(exc))
                with a2:
                    if status in (STATUS_PENDING, STATUS_CHANGES_REQUESTED) and st.button(
                        "Withdraw Request",
                        key=f"inbox_sub_withdraw_{rid}",
                        type="secondary",
                        use_container_width=True,
                    ):
                        try:
                            process_approval_action(
                                auth_ctx,
                                item,
                                "withdraw",
                                comment=submission_note,
                                page_path=None,
                            )
                            st.success("Request withdrawn.")
                            st.rerun()
                        except (PermissionError, ValueError) as exc:
                            st.error(str(exc))
                render_decision_timeline(state)
                st.divider()

    # --- Decisions ---------------------------------------------------------
    with tabs[2]:
        _render_decisions_table(decisions)


if __name__ == "__main__":
    main()
