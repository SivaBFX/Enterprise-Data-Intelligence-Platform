"""In-app notification inbox for the approval workflow.

Shows every notification addressed to the signed-in user — directly
(``recipient_id``) or through their authorized personas
(``recipient_persona``): stage review requests, decisions on their
submissions, delegation changes, and decision-queue activity. Visibility is
recipient-scoped and per-user read state persists in Unity Catalog, so the
inbox and unread state survive across sessions and devices.
"""

import html
from typing import Any, Dict, List

import streamlit as st

from utils.authorization import require_authorized_page
from utils.notifications import (
    clear_unread_cache,
    list_inbox_notifications,
    mark_all_read,
    mark_notification_read,
    notification_actor_id,
)
from utils.ui import (
    apply_theme,
    render_empty_state,
    render_header,
    render_kpi_row,
    render_page_header,
)

PAGE_PATH = "pages/11_Notifications.py"

st.set_page_config(
    page_title="Notifications · Enterprise SaaS",
    page_icon=":material/notifications:",
    layout="wide",
)

CATEGORY_LABELS = {
    "stage_entered": "Stage review",
    "decision_recorded": "Decision recorded",
    "delegation_granted": "Delegation granted",
    "delegation_revoked": "Delegation revoked",
    "delegation_expiring": "Delegation expiring",
    "decision_queue_proposal": "Decision queue",
    "decision_queue_resolution": "Decision queue sign-off",
}


def _category_label(category: Any) -> str:
    """Human label for a notification category."""
    return CATEGORY_LABELS.get(str(category or ""), str(category or "Notification"))


def _persona_keys(auth_ctx: Any) -> List[str]:
    """Persona keys held by the signed-in user (in-app addressing scope)."""
    return [
        str(getattr(p, "key", "") or "")
        for p in (getattr(auth_ctx, "authorized_personas", None) or ())
    ]


def _is_unread(row: Dict[str, Any]) -> bool:
    return not str(row.get("my_read_at") or "").strip()


def _render_notification_card(row: Dict[str, Any], persona_keys: List[str]) -> None:
    """Render one notification with its read state and related-request link."""
    unread = _is_unread(row)
    title = str(row.get("title") or "Untitled notification")
    label = _category_label(row.get("category"))
    created = str(row.get("created_at") or "")[:16].replace("T", " ")
    marker = "🔔 " if unread else ""
    state = "**Unread**" if unread else "Read"
    st.markdown(
        f"{marker}**{html.escape(title)}** · {label} · {created} UTC · {state}"
    )
    st.markdown(str(row.get("body") or ""))

    link_path = str(row.get("link_path") or "").strip()
    if link_path:
        st.page_link(link_path, label="View related request")

    if unread and st.button(
        "Mark as read",
        key=f"notif_read_{row.get('notification_id')}",
    ):
        mark_notification_read(
            str(row.get("notification_id") or ""),
            notification_actor_id(_RENDER_CTX["auth_ctx"]),
            persona_keys,
        )
        clear_unread_cache(_RENDER_CTX["auth_ctx"])
        st.rerun()


# The per-card 'Mark as read' callback needs the page's authorization context;
# Streamlit pages are module-scoped, so the active context is carried here.
_RENDER_CTX: Dict[str, Any] = {"auth_ctx": None}


def main() -> None:
    """Render the in-app notification inbox."""
    apply_theme()
    auth_ctx = require_authorized_page(PAGE_PATH, "Notifications")
    _RENDER_CTX["auth_ctx"] = auth_ctx
    render_header(
        "Notifications",
        user_name=auth_ctx.identity.display_name,
        user_role=auth_ctx.active_persona.full_title if auth_ctx.active_persona else None,
        user_initials=auth_ctx.identity.initials,
        allowed_pages=auth_ctx.allowed_pages,
        auth_ctx=auth_ctx,
    )

    render_page_header(
        title="Notifications",
        description=(
            "Approval decisions, stage review requests, delegations, and "
            "decision-queue activity addressed to you."
        ),
        domain_label="Governance",
        status_text="Per-user read state",
        status_tone="success",
    )

    actor = notification_actor_id(auth_ctx)
    personas = _persona_keys(auth_ctx)
    try:
        rows = list_inbox_notifications(actor, personas)
    except Exception as exc:
        render_empty_state(
            "Notification Store Unavailable",
            (
                f"Your notifications could not be read: {type(exc).__name__}. "
                "Verify the Unity Catalog notification tables and warehouse access."
            ),
            tone="danger",
        )
        return

    unread_rows = [row for row in rows if _is_unread(row)]
    stage_rows = [row for row in rows if row.get("category") == "stage_entered"]
    decision_rows = [row for row in rows if row.get("category") == "decision_recorded"]
    render_kpi_row(
        [
            {"label": "Unread", "value": str(len(unread_rows)), "delta": None},
            {"label": "Total notifications", "value": str(len(rows)), "delta": None},
            {"label": "Stage reviews", "value": str(len(stage_rows)), "delta": None},
            {"label": "Decisions on my requests", "value": str(len(decision_rows)), "delta": None},
        ]
    )

    if not rows:
        render_empty_state(
            "You're All Caught Up",
            "New notifications will appear here as requests enter your review stages, "
            "decisions are recorded on your submissions, and delegations change.",
            tone="success",
        )
        return

    show_filter, category_filter, _, mark_all = st.columns(
        [0.8, 1.0, 0.4, 0.8], vertical_alignment="bottom"
    )
    with show_filter:
        show_choice = st.selectbox("Show", ["All", "Unread only"], key="notif_show")
    with category_filter:
        category_choice = st.selectbox(
            "Category",
            ["All categories"] + sorted(set(map(_category_label, (r.get("category") for r in rows)))),
            key="notif_category",
        )
    with mark_all:
        if st.button(
            "Mark all as read",
            key="notif_mark_all",
            disabled=not unread_rows,
            width="content",
        ):
            mark_all_read(actor, personas)
            clear_unread_cache(auth_ctx)
            st.rerun()

    visible = rows
    if show_choice == "Unread only":
        visible = [row for row in visible if _is_unread(row)]
    if category_choice != "All categories":
        visible = [
            row for row in visible if _category_label(row.get("category")) == category_choice
        ]

    if not visible:
        render_empty_state(
            "No Matching Notifications",
            "Nothing matches the current filters. Clear them to see all notifications.",
            tone="info",
        )
        return

    for row in visible:
        _render_notification_card(row, personas)


if __name__ == "__main__":
    main()
