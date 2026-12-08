"""Maintenance Intelligence enterprise operations dashboard.

Provides operations-focused KPI cards, work-order status breakdown,
maintenance expenditure by market, and detailed work order records.
"""

from typing import Any, Dict, List

import pandas as pd
import streamlit as st

from utils.approvals import DOMAIN_MAINTENANCE, render_contextual_approval_section
from utils.authorization import require_authorized_page
from utils.database import sanitize_sql_error
from utils.persona_views import (
    MAINTENANCE_NUMERIC_COLS as NUMERIC_COLS,
    build_maintenance_kpi_cards as _build_maintenance_kpi_cards,
    compute_maintenance_summary as _compute_maintenance_summary,
    load_maintenance_summary_dataset,
)
from utils.theme import CHART_COLORS
from utils.ui import (
    apply_theme,
    chart_card,
    gold_freshness_badge,
    render_data_gate,
    render_empty_state,
    render_formatted_table,
    render_header,
    render_kpi_row,
    render_page_header,
    render_query_error_state,
    render_section_header,
)

st.set_page_config(
    page_title="Maintenance Intelligence · Enterprise SaaS",
    page_icon=":material/build:",
    layout="wide",
)


def main() -> None:
    """Render the Maintenance Intelligence enterprise page."""
    apply_theme()
    auth_ctx = require_authorized_page(
        "pages/04_Maintenance_Intelligence.py", "Maintenance Intelligence"
    )
    render_header(
        "Maintenance Intelligence",
        user_name=auth_ctx.identity.display_name,
        user_role=auth_ctx.active_persona.full_title if auth_ctx.active_persona else None,
        user_initials=auth_ctx.identity.initials,
        allowed_pages=auth_ctx.allowed_pages,
    )

    try:
        with st.spinner("Loading maintenance operations data from Databricks Gold layer..."):
            payload = load_maintenance_summary_dataset(
                auth_ctx.identity.cache_key,
                _access_token=auth_ctx.identity.access_token,
            )

        if payload.get("error"):
            render_data_gate(
                title="Maintenance Intelligence",
                description="Monitor work-order volume, resolution cycle times, and maintenance costs.",
                domain_label="Maintenance Intelligence",
                status_text="Pending UC Access" if payload.get("permission_denied") else "Query Error",
                status_tone="warning" if payload.get("permission_denied") else "danger",
                empty_title="Unity Catalog Permission Pending" if payload.get("permission_denied") else "Unable to Load Maintenance Data",
                empty_message=str(payload["error"]),
                tone="warning" if payload.get("permission_denied") else "danger",
            )

        df = payload["df"]
        if df.empty:
            render_data_gate(
                title="Maintenance Intelligence",
                description="Monitor work-order volume, resolution cycle times, and maintenance costs.",
                domain_label="Maintenance Intelligence",
                status_text="No Records",
                status_tone="warning",
                empty_title="No Maintenance Data Available",
                empty_message=f"Table {payload['table_name']} returned zero rows.",
            )

        sync_badge = gold_freshness_badge(payload["freshness"])

        render_page_header(
            title="Maintenance Intelligence",
            description="Operational maintenance command center: work-order backlogs, completion SLAs, and cost drivers.",
            domain_label="Portfolio Intelligence",
            reporting_period=f"{len(df):,} Properties Tracked",
            status_text=sync_badge,
            status_tone="success",
        )

        with st.container(border=True):
            f1, f2 = st.columns([1.9, 1.1])
            with f1:
                with st.form(key="maintenance_search_form", border=False):
                    s_input_col, s_btn_col = st.columns([4.0, 1.3])
                    with s_input_col:
                        search_input = st.text_input(
                            "Search Property ID",
                            value=st.session_state.get("maint_search_term", ""),
                            placeholder="Search Property ID, e.g. PROP-010...",
                            label_visibility="collapsed",
                        )
                    with s_btn_col:
                        search_submitted = st.form_submit_button(
                            "Search", type="primary", width="stretch"
                        )
                    if search_submitted:
                        st.session_state["maint_search_term"] = search_input
            with f2:
                mkts = ["All Markets"] + sorted(df["market_name"].dropna().unique().tolist())
                selected_market = st.selectbox("Market", mkts, label_visibility="collapsed")

        search_prop = search_input or st.session_state.get("maint_search_term", "")
        filtered = df.copy()
        if selected_market != "All Markets":
            filtered = filtered[filtered["market_name"] == selected_market]
        if search_prop.strip():
            filtered = filtered[filtered["property_id"].astype(str).str.contains(search_prop.strip(), case=False, regex=False)]

        if filtered.empty:
            render_empty_state(
                "No Properties Match Selected Filters",
                "No maintenance records found for the current search and market selection. Adjust the search query or market filter to view results.",
                tone="warning",
            )
            st.stop()

        summary = _compute_maintenance_summary(filtered)
        render_section_header(
            title="Operational Maintenance KPIs",
            subtitle=f"Aggregated metrics for {selected_market} ({len(filtered):,} properties).",
            badge=f"{summary['active_backlog']:,} Active Tickets",
            badge_tone="warning" if summary['active_backlog'] > 0 else "success",
        )
        render_kpi_row(_build_maintenance_kpi_cards(summary))

        render_section_header(
            title="Maintenance Distribution & Work Order Backlog",
            subtitle="Comparing total maintenance expenditure and active order backlog across markets.",
        )

        m_ch1, m_ch2 = st.columns(2)
        with m_ch1:
            with chart_card(
                title="Maintenance Expenditure by Market",
                subtitle="Total repair expenditure across markets ($)",
                badge="Spend Ranking",
                badge_tone="neutral",
            ):
                mkt_spend = filtered.groupby("market_name")["total_maintenance_cost"].sum().sort_values(ascending=False)
                st.bar_chart(mkt_spend, color=CHART_COLORS["brand"], y_label="USD")

        with m_ch2:
            with chart_card(
                title="Active Work Order Backlog by Market",
                subtitle="Open and in-progress work orders by market",
                badge=f"{summary['active_backlog']:,} Backlog",
                badge_tone="warning" if summary['active_backlog'] > 0 else "success",
            ):
                if not filtered.empty:
                    mkt_backlog = (
                        filtered.assign(active_orders=filtered["open_work_orders"] + filtered["in_progress_work_orders"])
                        .groupby("market_name")["active_orders"]
                        .sum()
                        .sort_values(ascending=False)
                    )
                    st.bar_chart(mkt_backlog, color=CHART_COLORS["info"], y_label="Work Orders")

        render_contextual_approval_section(
            auth_ctx,
            DOMAIN_MAINTENANCE,
            filtered,
            "pages/04_Maintenance_Intelligence.py",
        )

        with st.expander(f"View Detailed Property Maintenance Records ({len(filtered):,} records)"):
            render_formatted_table(
                filtered.sort_values("total_maintenance_cost", ascending=False),
                column_labels={
                    "property_id": "Property ID",
                    "market_name": "Market",
                    "total_work_orders": "Total Orders",
                    "open_work_orders": "Open",
                    "in_progress_work_orders": "In Progress",
                    "completed_work_orders": "Completed",
                    "total_maintenance_cost": "Total Spend ($)",
                    "avg_work_order_cost": "Avg Cost ($)",
                    "avg_completion_days": "Avg Days",
                },
                formats={
                    "total_maintenance_cost": "${:,.0f}",
                    "avg_work_order_cost": "${:,.0f}",
                    "avg_completion_days": "{:.1f}",
                },
            )

    except Exception as exc:
        render_query_error_state(
            title="Maintenance Intelligence",
            description="Operations maintenance intelligence.",
            domain_label="Maintenance Intelligence",
            error_detail=sanitize_sql_error(exc),
        )


if __name__ == "__main__":
    main()
