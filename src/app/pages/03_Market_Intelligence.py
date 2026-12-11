"""Market Intelligence enterprise analytical dashboard.

Provides regional benchmarking, market-level property counts, occupancy comparisons,
operating expense ratios, and dedicated market drill-downs.
"""

from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

from utils.authorization import require_authorized_page
from utils.database import sanitize_sql_error
from utils.persona_views import (
    MARKET_MONTHLY_NUMERIC_COLS as NUMERIC_COLS,
    aggregate_market_slice as _aggregate_market_slice,
    build_market_kpi_cards as _build_kpi_cards,
    load_market_monthly_dataset,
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
    page_title="Market Intelligence · Enterprise SaaS",
    page_icon=":material/public:",
    layout="wide",
)


def main() -> None:
    """Render the Market Intelligence enterprise page."""
    apply_theme()
    auth_ctx = require_authorized_page(
        "pages/03_Market_Intelligence.py", "Market Intelligence"
    )
    render_header(
        "Market Intelligence",
        user_name=auth_ctx.identity.display_name,
        user_role=auth_ctx.active_persona.full_title if auth_ctx.active_persona else None,
        user_initials=auth_ctx.identity.initials,
        allowed_pages=auth_ctx.allowed_pages,
        active_persona=auth_ctx.active_persona,
        authorized_personas=auth_ctx.authorized_personas,
    )

    try:
        with st.spinner("Loading market performance data from Databricks Gold layer..."):
            payload = load_market_monthly_dataset(
                auth_ctx.identity.cache_key,
                _access_token=auth_ctx.identity.access_token,
            )

        if payload.get("error"):
            render_page_header(
                title="Market Intelligence",
                description="Compare residential property performance across markets.",
                domain_label="Market Intelligence",
                status_text="Pending UC Access" if payload.get("permission_denied") else "Query Error",
                status_tone="warning" if payload.get("permission_denied") else "danger",
            )
            render_empty_state(
                "Unity Catalog Permission Pending" if payload.get("permission_denied") else "Unable to Load Market Data",
                str(payload["error"]),
                tone="warning" if payload.get("permission_denied") else "danger",
            )
            st.stop()

        df = payload["df"]
        if df.empty:
            render_page_header(
                title="Market Intelligence",
                description="Compare residential property performance across markets.",
                domain_label="Market Intelligence",
                status_text="No Records",
                status_tone="warning",
            )
            render_empty_state(
                "No Market Data Available",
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

        months = sorted(
            [pd.Timestamp(m) for m in df["month"].dropna().unique()],
            reverse=True,
        )
        market_names = ["All Markets"] + sorted(df["market_name"].dropna().unique().tolist())

        render_page_header(
            title="Market Intelligence",
            description="Regional benchmarking across occupancy, rental revenue, operating expenses, and net operating income.",
            domain_label="Portfolio Intelligence",
            reporting_period=f"{months[0].strftime('%B %Y')} Cohort",
            status_text=freshness_badge,
            status_tone="success",
        )

        with st.container(border=True):
            f_col1, f_col2 = st.columns([1.5, 1.5])
            with f_col1:
                selected_month = st.selectbox(
                    "Reporting Month",
                    months,
                    format_func=lambda x: pd.Timestamp(x).strftime("%B %Y"),
                )
            with f_col2:
                selected_market = st.selectbox("Market Filter", market_names)

        period_label = pd.Timestamp(selected_month).strftime("%B %Y")

        monthly = df[df["month"] == selected_month].copy()
        if selected_market != "All Markets":
            filtered = monthly[monthly["market_name"] == selected_market].copy()
        else:
            filtered = monthly.copy()

        current_kpis = _aggregate_market_slice(filtered)
        render_section_header(
            title="Executive Market KPIs",
            subtitle=f"Aggregated performance for {selected_market} in {period_label}.",
            badge=period_label,
            badge_tone="neutral",
        )
        render_kpi_row(
            _build_kpi_cards(
                current=current_kpis,
                previous=None,
                period_label=period_label,
                scope_label=selected_market,
            )
        )

        render_section_header(
            title="Regional Market Benchmarks",
            subtitle=f"Visual comparisons of net operating income and occupancy across markets in {period_label}.",
        )

        ch1, ch2 = st.columns(2)
        with ch1:
            with chart_card(
                title="Net Operating Income by Market",
                subtitle=f"Contribution to portfolio NOI in {period_label} ($)",
                badge="NOI Ranking",
                badge_tone="success",
            ):
                mkt_noi = monthly.set_index("market_name")["total_noi"].sort_values(ascending=False)
                st.bar_chart(mkt_noi, color=CHART_COLORS["brand"])

        with ch2:
            with chart_card(
                title="Weighted Occupancy by Market",
                subtitle=f"Occupied days as % of service days in {period_label}",
                badge="Target >= 90%",
                badge_tone="info",
            ):
                mkt_occ = monthly.set_index("market_name")["occupancy_pct"].sort_values(ascending=False)
                st.bar_chart(mkt_occ, color=CHART_COLORS["info"])

        with chart_card(
            title="Market Comparison & Rankings Table",
            subtitle=f"Complete financial and operational performance matrix for {period_label}",
            badge=f"{len(monthly)} Markets",
            badge_tone="neutral",
        ):
            render_formatted_table(
                monthly.sort_values("total_noi", ascending=False),
                column_labels={
                    "market_name": "Market",
                    "region": "Region",
                    "property_count": "Properties",
                    "occupancy_pct": "Occupancy (%)",
                    "total_rental_revenue": "Revenue ($)",
                    "total_opex": "OpEx ($)",
                    "total_noi": "Total NOI ($)",
                    "noi_margin_pct": "NOI Margin (%)",
                },
                formats={
                    "occupancy_pct": "{:.2f}%",
                    "total_rental_revenue": "${:,.0f}",
                    "total_opex": "${:,.0f}",
                    "total_noi": "${:,.0f}",
                    "noi_margin_pct": "{:.2f}%",
                },
            )

    except Exception as exc:
        render_page_header(
            title="Market Intelligence",
            description="Compare residential property performance across markets.",
            domain_label="Market Intelligence",
            status_text="Connection Issue",
            status_tone="danger",
        )
        st.error(sanitize_sql_error(exc))


if __name__ == "__main__":
    main()
