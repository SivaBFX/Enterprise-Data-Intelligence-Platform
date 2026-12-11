"""Investment & CapEx enterprise capital allocation dashboard.

Provides capital investment totals, project counts, category distributions,
market allocations, and detailed project inspection.
"""

from typing import Any, Dict, List

import pandas as pd
import streamlit as st

from utils.approvals import DOMAIN_CAPEX, render_contextual_approval_section
from utils.authorization import require_authorized_page
from utils.database import sanitize_sql_error
from utils.persona_views import (
    CAPEX_NUMERIC_COLS as NUMERIC_COLS,
    apply_capex_filters as _apply_capex_filters,
    compute_capex_kpis as _compute_capex_kpis,
    compute_capex_summary as _compute_capex_summary,
    load_capex_summary_dataset,
)
from utils.theme import CHART_COLORS
from utils.ui import (
    apply_theme,
    chart_card,
    render_empty_state,
    render_formatted_table,
    render_header,
    render_kpi_row,
    render_page_header,
    render_section_header,
)

st.set_page_config(
    page_title="Investment & CapEx · Enterprise SaaS",
    page_icon=":material/account_balance:",
    layout="wide",
)


def main() -> None:
    """Render the Investment & CapEx enterprise page."""
    apply_theme()
    auth_ctx = require_authorized_page(
        "pages/05_Investment_CapEx.py", "Investment & CapEx"
    )
    render_header(
        "Investment & CapEx",
        user_name=auth_ctx.identity.display_name,
        user_role=auth_ctx.active_persona.full_title if auth_ctx.active_persona else None,
        user_initials=auth_ctx.identity.initials,
        allowed_pages=auth_ctx.allowed_pages,
        active_persona=auth_ctx.active_persona,
        authorized_personas=auth_ctx.authorized_personas,
    )

    try:
        with st.spinner("Loading CapEx investment data from Databricks Gold layer..."):
            payload = load_capex_summary_dataset(
                auth_ctx.identity.cache_key,
                _access_token=auth_ctx.identity.access_token,
            )

        if payload.get("error"):
            render_page_header(
                title="Investment & CapEx",
                description="Capital expenditure and property enhancement investments.",
                domain_label="Investment & CapEx",
                status_text="Pending UC Access" if payload.get("permission_denied") else "Query Error",
                status_tone="warning" if payload.get("permission_denied") else "danger",
            )
            render_empty_state(
                "Unity Catalog Permission Pending" if payload.get("permission_denied") else "Unable to Load CapEx Data",
                str(payload["error"]),
                tone="warning" if payload.get("permission_denied") else "danger",
            )
            st.stop()

        df = payload["df"]
        if df.empty:
            render_page_header(
                title="Investment & CapEx",
                description="Capital expenditure and property enhancement investments.",
                domain_label="Investment & CapEx",
                status_text="No Records",
                status_tone="warning",
            )
            render_empty_state(
                "No CapEx Records Found",
                f"Table {payload['table_name']} returned zero rows.",
                tone="warning",
            )
            st.stop()

        freshness = payload["freshness"]
        freshness_badge = (
            f"Gold Synced · {freshness['timestamp']}"
            if freshness.get("status") == "available"
            else "Gold Layer Connected"
        )

        render_page_header(
            title="Investment & CapEx",
            description="Capital allocation command center: project distribution, category allocations, and asset value additions.",
            domain_label="Portfolio Intelligence",
            reporting_period=f"{len(df):,} Total Projects Base",
            status_text=freshness_badge,
            status_tone="success",
        )

        # Searchable dropdown of every available property ID (type-to-filter);
        # the filter applies immediately, no submit button needed.
        property_ids = ["All Properties"] + sorted(
            df["property_id"].dropna().astype(str).unique().tolist()
        )
        with st.container(border=True):
            f1, f2, f3 = st.columns([1.6, 1.2, 1.2])
            with f1:
                selected_property = st.selectbox(
                    "Search Property ID",
                    property_ids,
                    key="capex_search_select",
                    label_visibility="collapsed",
                )
            with f2:
                mkts = ["All Markets"] + sorted(df["market_name"].dropna().unique().tolist())
                selected_market = st.selectbox("Market Filter", mkts, label_visibility="collapsed")
            with f3:
                cats = ["All Categories"] + sorted(df["category"].dropna().unique().tolist())
                selected_category = st.selectbox("CapEx Category", cats, label_visibility="collapsed")

        filtered = df.copy()
        if selected_market != "All Markets":
            filtered = filtered[filtered["market_name"] == selected_market]
        if selected_category != "All Categories":
            filtered = filtered[filtered["category"] == selected_category]
        if selected_property != "All Properties":
            filtered = filtered[filtered["property_id"].astype(str) == selected_property]

        render_section_header(
            title="Capital Investment Summary",
            subtitle=f"Aggregated CapEx for {selected_market} · {selected_category} ({len(filtered):,} records).",
            badge=selected_category,
            badge_tone="neutral",
        )
        render_kpi_row(_compute_capex_kpis(filtered))

        render_section_header(
            title="Capital Deployment Comparisons",
            subtitle="Breakdown of capital expenditures across asset categories and geographic markets.",
        )

        cx1, cx2 = st.columns(2)
        with cx1:
            with chart_card(
                title="CapEx Investment by Category",
                subtitle="Capital allocation breakdown across repair categories ($)",
                badge="Category Allocation",
                badge_tone="success",
            ):
                cat_spend = filtered.groupby("category")["total_capex_amount"].sum().sort_values(ascending=False)
                st.bar_chart(cat_spend, color=CHART_COLORS["brand"])

        with cx2:
            with chart_card(
                title="CapEx Investment by Market",
                subtitle="Capital deployment across regional markets ($)",
                badge="Regional Allocation",
                badge_tone="info",
            ):
                mkt_capex = filtered.groupby("market_name")["total_capex_amount"].sum().sort_values(ascending=False)
                st.bar_chart(mkt_capex, color=CHART_COLORS["info"])

        render_contextual_approval_section(
            auth_ctx,
            DOMAIN_CAPEX,
            filtered,
            "pages/05_Investment_CapEx.py",
        )

        with st.expander(f"View Detailed CapEx Records ({len(filtered):,} records)"):
            render_formatted_table(
                filtered.sort_values("total_capex_amount", ascending=False),
                column_labels={
                    "property_id": "Property ID",
                    "market_name": "Market",
                    "category": "Category",
                    "investment_count": "Projects",
                    "total_capex_amount": "Total Invested ($)",
                    "avg_capex_amount": "Avg Project ($)",
                    "capex_month": "Month",
                },
                formats={
                    "total_capex_amount": "${:,.0f}",
                    "avg_capex_amount": "${:,.0f}",
                },
            )

    except Exception as exc:
        render_page_header(
            title="Investment & CapEx",
            description="Capital expenditure analytics.",
            domain_label="Investment & CapEx",
            status_text="Connection Issue",
            status_tone="danger",
        )
        st.error(sanitize_sql_error(exc))


if __name__ == "__main__":
    main()
