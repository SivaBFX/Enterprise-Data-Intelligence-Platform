"""Performance Analytics enterprise multi-metric historical analysis page.

Provides longitudinal performance trends, cross-metric comparisons (Revenue vs. NOI vs. OpEx),
weighted occupancy trajectories, and regional market performance dispersion.
"""

import html
from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

from utils.authorization import require_authorized_page
from utils.database import sanitize_sql_error
from utils.persona_views import (
    load_market_monthly_dataset,
    load_portfolio_kpis_dataset,
)
from utils.theme import CHART_COLORS
from utils.ui import (
    apply_theme,
    chart_card,
    render_empty_state,
    render_formatted_table,
    render_header,
    render_insight_card,
    render_kpi_row,
    render_page_header,
    render_section_header,
)

st.set_page_config(
    page_title="Performance Analytics · Enterprise SaaS",
    page_icon=":material/insights:",
    layout="wide",
)


def _build_performance_kpi_cards(port_df: pd.DataFrame) -> List[Dict[str, Any]]:
    """Compute executive performance KPI cards across the historical cohort."""
    total_rev = float(port_df["total_rental_revenue"].sum())
    total_noi = float(port_df["total_noi"].sum())
    total_occ_days = float(port_df["total_occupied_days"].sum())
    total_svc_days = float(port_df["total_service_days"].sum())
    weighted_occ = (total_occ_days / total_svc_days * 100.0) if total_svc_days else 0.0
    overall_margin = (total_noi / total_rev * 100.0) if total_rev else 0.0
    latest_props = int(port_df.iloc[-1]["total_properties"]) if not port_df.empty else 0

    return [
        {
            "label": "Cumulative Rental Revenue",
            "value": f"${total_rev:,.0f}",
            "delta": f"{len(port_df):,} Reporting Months",
            "delta_tone": "info",
            "caption": "Aggregate rental income across cohort",
            "icon": "$",
        },
        {
            "label": "Cumulative Net Operating Income",
            "value": f"${total_noi:,.0f}",
            "delta": f"{overall_margin:.1f}% Margin",
            "delta_tone": "success" if overall_margin >= 60 else "neutral",
            "caption": "Gross revenue minus operating expenses",
            "icon": "📈",
        },
        {
            "label": "Cohort Weighted Occupancy",
            "value": f"{weighted_occ:.2f}%",
            "delta": "Above Target" if weighted_occ >= 90 else "Monitor",
            "delta_tone": "success" if weighted_occ >= 90 else "warning",
            "caption": f"{int(total_occ_days):,} occupied / {int(total_svc_days):,} service days",
            "icon": "👥",
        },
        {
            "label": "Active Portfolio Assets",
            "value": f"{latest_props:,}",
            "delta": "Stabilized Base",
            "delta_tone": "neutral",
            "caption": "Residential units under active management",
            "icon": "⌂",
        },
    ]


def main() -> None:
    """Render the Performance Analytics enterprise page."""
    apply_theme()
    auth_ctx = require_authorized_page(
        "pages/06_Performance_Analytics.py", "Performance Analytics"
    )
    render_header(
        "Performance Analytics",
        user_name=auth_ctx.identity.display_name,
        user_role=auth_ctx.active_persona.full_title if auth_ctx.active_persona else None,
        user_initials=auth_ctx.identity.initials,
        allowed_pages=auth_ctx.allowed_pages,
        active_persona=auth_ctx.active_persona,
        authorized_personas=auth_ctx.authorized_personas,
    )

    try:
        with st.spinner("Aggregating historical performance analytics from Databricks Gold tables..."):
            port_res = load_portfolio_kpis_dataset(
                auth_ctx.identity.cache_key,
                _access_token=auth_ctx.identity.access_token,
            )
            mkt_res = load_market_monthly_dataset(
                auth_ctx.identity.cache_key,
                _access_token=auth_ctx.identity.access_token,
            )

        if port_res.get("error"):
            render_page_header(
                title="Performance Analytics",
                description="Longitudinal multi-metric performance trends across revenue, NOI, and occupancy.",
                domain_label="Analytics & AI",
                status_text="Pending UC Access" if port_res.get("permission_denied") else "Query Error",
                status_tone="warning" if port_res.get("permission_denied") else "danger",
            )
            render_empty_state(
                "Unity Catalog Permission Pending" if port_res.get("permission_denied") else "Unable to Load Performance Data",
                str(port_res["error"]),
                tone="warning" if port_res.get("permission_denied") else "danger",
            )
            return

        port_df = port_res["df"]
        mkt_df = mkt_res["df"] if not mkt_res.get("error") else pd.DataFrame()
        freshness = port_res["freshness"]
        table_name = port_res.get("table_name", "workspace.gold.gold_portfolio_kpis")

        if port_df.empty:
            render_page_header(
                title="Performance Analytics",
                description="Longitudinal multi-metric performance trends across revenue, NOI, and occupancy.",
                domain_label="Analytics & AI",
                status_text="Awaiting Synchronization",
                status_tone="warning",
            )
            with st.container(border=True):
                st.markdown(
                    f'<div class="ai-empty-state">'
                    f'<div class="ai-empty-title">Gold Performance Data Pipeline Awaiting Execution</div>'
                    f'<div class="ai-empty-msg">'
                    f'The target table <code>{html.escape(table_name)}</code> does not currently contain completed monthly rollups. '
                    f'Once the Lakeflow / Delta pipeline completes its monthly aggregation run, multi-year performance trends, '
                    f'revenue vs. OpEx comparisons, and regional variance trajectories will populate automatically here.'
                    f'</div>'
                    f'</div>',
                    unsafe_allow_html=True,
                )
                c1, c2 = st.columns(2)
                with c1:
                    st.page_link("app.py", label="Return to Executive Overview", icon=":material/dashboard:")
                with c2:
                    st.page_link("pages/08_Data_Platform_Health.py", label="Inspect Unity Catalog Health", icon=":material/health_and_safety:")
            return

        freshness_badge = (
            f"Gold Synced · {freshness['timestamp']}"
            if freshness.get("status") == "available"
            else "Gold Layer Connected"
        )

        render_page_header(
            title="Performance Analytics",
            description="Longitudinal trend analysis: monthly revenue trajectory, NOI margins, and regional performance dispersion.",
            domain_label="Analytics & AI",
            reporting_period=f"{len(port_df):,} Reporting Months",
            status_text=freshness_badge,
            status_tone="success",
        )

        render_section_header(
            title="Executive Performance Summary",
            subtitle=f"Aggregated financial and operational trajectory across {len(port_df):,} monthly reporting periods.",
        )
        render_kpi_row(_build_performance_kpi_cards(port_df))

        sorted_port = port_df.sort_values("month_year").set_index("month_year")

        c_left, c_right = st.columns(2)
        with c_left:
            with chart_card(
                title="Revenue, NOI & OpEx Trajectory",
                subtitle="Historical progression of gross rental revenue, NOI, and operating expenses",
                badge=f"{len(port_df)} Periods",
                badge_tone="neutral",
            ):
                chart_cols = [c for c in ["total_rental_revenue", "total_noi", "calculated_opex"] if c in sorted_port.columns]
                display_chart = sorted_port[chart_cols].rename(columns={
                    "total_rental_revenue": "Revenue ($)",
                    "total_noi": "NOI ($)",
                    "calculated_opex": "OpEx ($)",
                })
                st.line_chart(
                    display_chart,
                    color=[
                        CHART_COLORS["brand"],
                        CHART_COLORS["info"],
                        CHART_COLORS["brand"],
                    ],
                )

        with c_right:
            avg_occ = float(sorted_port["occupancy_pct"].mean()) if "occupancy_pct" in sorted_port.columns else 0.0
            with chart_card(
                title="Weighted Occupancy Rate Trend (%)",
                subtitle="Monthly occupancy percentage benchmarked against portfolio target (90%)",
                badge=f"Avg {avg_occ:.1f}%",
                badge_tone="success" if avg_occ >= 90 else "warning",
            ):
                occ_chart = sorted_port[["occupancy_pct"]].rename(columns={"occupancy_pct": "Occupancy (%)"})
                st.line_chart(occ_chart, color=CHART_COLORS["brand"])

        if not mkt_df.empty:
            render_section_header(
                title="Regional Market Performance Benchmark",
                subtitle="Comparing cumulative revenue and operating margins across geographic markets.",
            )
            col_m1, col_m2 = st.columns(2)
            with col_m1:
                with chart_card(
                    title="Rental Revenue by Market ($)",
                    subtitle="Aggregate market revenue contribution across all active periods",
                    badge="Total Spend",
                    badge_tone="info",
                ):
                    mkt_rev = mkt_df.groupby("market_name")["total_rental_revenue"].sum().sort_values(ascending=False)
                    st.bar_chart(mkt_rev, color=CHART_COLORS["info"])

            with col_m2:
                with chart_card(
                    title="Average NOI Margin by Market (%)",
                    subtitle="Mean operating efficiency across residential market clusters",
                    badge="Margin Ranking",
                    badge_tone="success",
                ):
                    mkt_noi = mkt_df.groupby("market_name")["noi_margin_pct"].mean().sort_values(ascending=False)
                    st.bar_chart(mkt_noi, color=CHART_COLORS["brand"])

        render_section_header(
            title="Portfolio Performance Insights",
            subtitle="Deterministic observations derived from historical Gold analytics.",
        )
        i1, i2 = st.columns(2)
        with i1:
            best_month = sorted_port["total_rental_revenue"].idxmax()
            best_rev = float(sorted_port["total_rental_revenue"].max())
            render_insight_card(
                title=f"Peak Revenue Period: {best_month}",
                body=f"Portfolio achieved peak gross rental revenue of ${best_rev:,.0f} with strong collection efficiency across residential assets.",
                tone="success",
                tag="Growth Milestone",
            )
        with i2:
            avg_margin = float(sorted_port["noi_margin_pct"].mean())
            render_insight_card(
                title=f"Portfolio NOI Margin: {avg_margin:.1f}% Avg",
                body=f"Net operating income margin averaged {avg_margin:.1f}% across all evaluated periods, reflecting stable cost controls.",
                tone="info",
                tag="Margin Stability",
            )

        with st.expander("View Monthly Performance Summary Records"):
            render_formatted_table(
                port_df.sort_values("month_year", ascending=False),
                column_labels={
                    "month_year": "Reporting Month",
                    "total_properties": "Total Properties",
                    "occupancy_pct": "Occupancy (%)",
                    "total_rental_revenue": "Rental Revenue ($)",
                    "total_noi": "Total NOI ($)",
                    "noi_margin_pct": "NOI Margin (%)",
                },
                formats={
                    "occupancy_pct": "{:.2f}%",
                    "total_rental_revenue": "${:,.0f}",
                    "total_noi": "${:,.0f}",
                    "noi_margin_pct": "{:.2f}%",
                },
            )

    except Exception as exc:
        render_page_header(
            title="Performance Analytics",
            description="Historical performance trends.",
            domain_label="Analytics & AI",
            status_text="Connection Issue",
            status_tone="danger",
        )
        st.error(sanitize_sql_error(exc))


if __name__ == "__main__":
    main()
