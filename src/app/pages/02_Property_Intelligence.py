"""Property Intelligence enterprise portfolio management page.

Provides property directory search, multi-attribute filtering, occupancy and NOI tiers,
and dedicated individual property drill-downs.
"""

from typing import Any, Dict, List

import pandas as pd
import streamlit as st

from utils.approvals import DOMAIN_CORRECTIVE_ACTION, render_contextual_approval_section
from utils.authorization import require_authorized_page
from utils.database import sanitize_sql_error
from utils.persona_views import (
    LOW_OCCUPANCY_THRESHOLD_PCT,
    PROPERTY_PERF_NUMERIC_COLS as NUMERIC_COLS,
    apply_property_filters as _apply_property_filters,
    compute_property_kpis as _compute_property_kpis,
    load_property_performance_dataset,
    render_property_drilldown_and_insights as _render_property_drilldown_and_insights,
    render_top_and_underperforming_properties as _render_top_and_underperforming,
)
from utils.ui import (
    apply_theme,
    render_empty_state,
    render_formatted_table,
    render_header,
    render_kpi_row,
    render_page_header,
    render_section_header,
)

st.set_page_config(
    page_title="Property Intelligence · Enterprise SaaS",
    page_icon=":material/apartment:",
    layout="wide",
)


def main() -> None:
    """Render the Property Intelligence enterprise page."""
    apply_theme()
    auth_ctx = require_authorized_page(
        "pages/02_Property_Intelligence.py", "Property Intelligence"
    )
    render_header(
        "Property Intelligence",
        user_name=auth_ctx.identity.display_name,
        user_role=auth_ctx.active_persona.full_title if auth_ctx.active_persona else None,
        user_initials=auth_ctx.identity.initials,
        allowed_pages=auth_ctx.allowed_pages,
    )

    try:
        with st.spinner("Loading property performance data from Databricks Gold layer..."):
            payload = load_property_performance_dataset(
                auth_ctx.identity.cache_key,
                _access_token=auth_ctx.identity.access_token,
            )

        if payload.get("error"):
            render_page_header(
                title="Property Intelligence",
                description="Property-level occupancy, rental revenue, and NOI insights.",
                domain_label="Property Intelligence",
                status_text="Pending UC Access" if payload.get("permission_denied") else "Query Error",
                status_tone="warning" if payload.get("permission_denied") else "danger",
            )
            render_empty_state(
                "Unity Catalog Permission Pending" if payload.get("permission_denied") else "Unable to Load Property Data",
                str(payload["error"]),
                tone="warning" if payload.get("permission_denied") else "danger",
            )
            st.stop()

        df = payload["df"]
        if df.empty:
            render_page_header(
                title="Property Intelligence",
                description="Property-level occupancy, rental revenue, and NOI insights.",
                domain_label="Property Intelligence",
                status_text="No Records",
                status_tone="warning",
            )
            render_empty_state(
                "No Property Records Found",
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
            title="Property Intelligence",
            description="Property portfolio directory, unit economics, occupancy tiers, and asset drill-downs.",
            domain_label="Portfolio Intelligence",
            reporting_period=f"{len(df):,} Properties Total",
            status_text=freshness_badge,
            status_tone="success",
        )

        with st.container(border=True):
            f1, f2, f3, f4 = st.columns([2.6, 1.4, 1.4, 1.2])
            with f1:
                with st.form(key="property_search_form", border=False):
                    s_input_col, s_btn_col = st.columns([4.0, 1.3])
                    with s_input_col:
                        search_input = st.text_input(
                            "Search Property ID, Market, or Type",
                            value=st.session_state.get("prop_search_term", ""),
                            placeholder="Search Property ID, e.g. PROP-001...",
                            label_visibility="collapsed",
                        )
                    with s_btn_col:
                        search_submitted = st.form_submit_button(
                            "Search", type="primary", use_container_width=True
                        )
                    if search_submitted:
                        st.session_state["prop_search_term"] = search_input
            with f2:
                markets = ["All Markets"] + sorted(df["market_name"].dropna().unique().tolist())
                selected_market = st.selectbox("Market", markets, label_visibility="collapsed")
            with f3:
                types = ["All Types"] + sorted(df["property_type"].dropna().unique().tolist())
                selected_type = st.selectbox("Property Type", types, label_visibility="collapsed")
            with f4:
                bedrooms = ["All"] + sorted(df["bedrooms"].dropna().unique().tolist())
                selected_bedrooms = st.selectbox(
                    "Bedrooms",
                    bedrooms,
                    label_visibility="collapsed",
                    format_func=lambda x: (
                        "All Bedrooms"
                        if x == "All"
                        else f"{int(x)} BR" if float(x).is_integer() else str(x)
                    ),
                )

        active_query = search_input or st.session_state.get("prop_search_term", "")
        filtered = _apply_property_filters(
            df=df,
            search_query=active_query,
            selected_market=selected_market,
            selected_type=selected_type,
            selected_bedrooms=selected_bedrooms,
        )

        if filtered.empty:
            render_empty_state(
                "No Properties Match Selected Filters",
                f"No properties found matching '{active_query}'. Adjust search query, market, property type, or bedroom filters to view results.",
                tone="warning",
            )
            st.stop()

        render_section_header(
            title="Property Performance Summary",
            subtitle=f"Aggregated metrics for {len(filtered):,} properties ({selected_market} · {selected_type}).",
            badge=f"{len(filtered):,} Matches",
            badge_tone="neutral",
        )
        render_kpi_row(_compute_property_kpis(filtered, total_portfolio_count=len(df)))

        _render_top_and_underperforming(filtered)
        _render_property_drilldown_and_insights(filtered)

        render_contextual_approval_section(
            auth_ctx,
            DOMAIN_CORRECTIVE_ACTION,
            filtered,
            "pages/02_Property_Intelligence.py",
        )

        with st.expander(f"View Full Property Directory ({len(filtered):,} records)"):
            render_formatted_table(
                filtered.sort_values("total_noi", ascending=False),
                column_labels={
                    "property_id": "Property ID",
                    "market_name": "Market",
                    "property_type": "Type",
                    "bedrooms": "Beds",
                    "overall_occupancy_pct": "Occupancy (%)",
                    "total_rental_revenue": "Rental Revenue ($)",
                    "total_noi": "Total NOI ($)",
                    "avg_monthly_noi": "Avg Monthly NOI ($)",
                    "operating_expense_ratio_pct": "OpEx Ratio (%)",
                },
                formats={
                    "overall_occupancy_pct": "{:.2f}%",
                    "total_rental_revenue": "${:,.0f}",
                    "total_noi": "${:,.0f}",
                    "avg_monthly_noi": "${:,.0f}",
                    "operating_expense_ratio_pct": "{:.2f}%",
                },
            )

    except Exception as exc:
        render_page_header(
            title="Property Intelligence",
            description="Property portfolio management and intelligence.",
            domain_label="Property Intelligence",
            status_text="Connection Issue",
            status_tone="danger",
        )
        st.error(sanitize_sql_error(exc))


if __name__ == "__main__":
    main()

