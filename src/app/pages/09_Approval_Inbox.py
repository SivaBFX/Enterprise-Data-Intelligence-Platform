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
    STATUS_PENDING,
    list_inbox_requests,
    process_batch_approvals,
    render_approval_card,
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

    render_kpi_row(
        [
            {
                "label": "Awaiting my review",
                "value": str(len(pending_review)),
                "note": "Current stage authority",
                "icon": "pending_actions",
            },
            {
                "label": "My open submissions",
                "value": str(len(my_submissions)),
                "note": "Live status until decided",
                "icon": "outbox",
            },
            {
                "label": "Recent decisions",
                "value": str(len(decisions)),
                "note": "Full audit trail",
                "icon": "history",
            },
        ]
    )

    tabs = st.tabs(
        [
            f"Pending My Review ({len(pending_review)})",
            f"My Submissions ({len(my_submissions)})",
            f"Decisions ({len(decisions)})",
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
            if st.button(
                "Approve Selected",
                icon=":material/done_all:",
                key="inbox_batch_approve",
                type="primary",
            ):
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

    # --- My submissions ----------------------------------------------------
    with tabs[1]:
        if not my_submissions:
            render_empty_state(
                "No Open Submissions",
                "Requests you submit from the Property, Maintenance, or CapEx pages appear here with live status until a decision lands.",
                tone="success",
            )
        for item, state in my_submissions:
            badge = status_badge_html(state.get("label", "Pending"), tone=state.get("tone", "warning"))
            st.markdown(
                f'<div style="display:flex;justify-content:space-between;align-items:center;">'
                f'<div><strong>{html.escape(str(item.get("title", "")))}</strong> — '
                f'{html.escape(str(item.get("primary_metric_value", "")))}</div>'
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
                    st.markdown(
                        f"**{ts} UTC** · {html.escape(str(event.get('actor_name') or 'System'))} · "
                        f"{html.escape(str(event.get('action') or '').replace('_', ' '))}"
                    )
            st.divider()

    # --- Decisions ---------------------------------------------------------
    with tabs[2]:
        _render_decisions_table(decisions)


if __name__ == "__main__":
    main()
