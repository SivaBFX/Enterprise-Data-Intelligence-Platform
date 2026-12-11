"""Embedded Portfolio Dashboard analytics page.

Embeds the published AI/BI dashboard "Residential Property Portfolio Analytics"
inside the app shell. The dashboard is the single governed source of truth:
edits published in Databricks appear here automatically without a redeploy.
"""

import os

import streamlit as st

from utils.authorization import require_authorized_page
from utils.theme import TOKENS
from utils.ui import apply_theme, render_header

st.set_page_config(
    page_title="Portfolio Dashboard · Property Intelligence",
    page_icon=":material/space_dashboard:",
    layout="wide",
)

WORKSPACE_HOST = os.getenv(
    "PORTFOLIO_DASHBOARD_HOST", "https://dbc-e9790c61-4bf3.cloud.databricks.com"
).rstrip("/")
DASHBOARD_ID = os.getenv(
    "PORTFOLIO_DASHBOARD_ID", "01f1dcd232e918ba834307d953046f4c"
)
EMBED_URL = f"{WORKSPACE_HOST}/embed/dashboardsv3/{DASHBOARD_ID}"
DASHBOARD_URL = f"{WORKSPACE_HOST}/dashboards/{DASHBOARD_ID}"


def main() -> None:
    """Render the embedded Residential Property Portfolio Analytics dashboard."""
    apply_theme()
    auth_ctx = require_authorized_page(
        "pages/10_Portfolio_Dashboard.py", "Portfolio Dashboard"
    )
    render_header(
        "Portfolio Dashboard",
        user_name=auth_ctx.identity.display_name,
        user_role=(
            auth_ctx.active_persona.full_title if auth_ctx.active_persona else None
        ),
        user_initials=auth_ctx.identity.initials,
        allowed_pages=auth_ctx.allowed_pages,
        active_persona=auth_ctx.active_persona,
        authorized_personas=auth_ctx.authorized_personas,
    )

    # Full-bleed layout: reclaim Streamlit content padding so the embedded
    # dashboard gets the widest possible viewport (KPI tiles truncate when narrow).
    st.markdown(
        "<style>"
        ".block-container{max-width:none !important;"
        "padding-left:0.85rem !important;padding-right:0.85rem !important;"
        "padding-top:0.7rem !important;padding-bottom:0.4rem !important;}"
        "</style>",
        unsafe_allow_html=True,
    )

    action_col, note_col = st.columns([1.35, 2.65])
    with action_col:
        st.link_button("Open dashboard in a new tab", DASHBOARD_URL)
    with note_col:
        st.caption(
            "Edits published to the dashboard appear here automatically — no app "
            "redeploy needed. KPI tiles need width: widen the browser window or "
            "open the dashboard in a new tab for the roomiest view."
        )

    st.markdown(
        f'<div style="margin-top:0.3rem;">'
        f'<iframe src="{EMBED_URL}" '
        f'title="Residential Property Portfolio Analytics" '
        f'style="width:100%;height:calc(100vh - 140px);min-height:640px;'
        f'border:1px solid {TOKENS["border"]};border-radius:10px;'
        f'background:{TOKENS["surface"]};" '
        f'allowfullscreen></iframe>'
        f"</div>",
        unsafe_allow_html=True,
    )
    st.caption(
        "The embedded dashboard runs with your Databricks viewer credentials. If "
        "the frame stays blank, sign in to the workspace in another tab, or ask a "
        "workspace admin to allow this app's domain as a dashboard embedding surface."
    )


if __name__ == "__main__":
    main()
