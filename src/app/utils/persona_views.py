"""Persona-isolated OBO data loaders, shared KPI helpers, and 4 dashboard views."""

import html
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

from utils.authorization import AuthorizationContext, PersonaSpec
from utils.database import (
    coerce_numeric,
    get_table_freshness,
    is_permission_denied_error,
    query_table,
    resolve_table_name,
    sanitize_sql_error,
)
from utils.ui import (
    chart_card,
    pct_change,
    render_empty_state,
    render_formatted_table,
    render_insight_card,
    render_kpi_row,
    render_section_header,
    status_badge_html,
)

LOW_OCCUPANCY_THRESHOLD_PCT = 85.0

PORTFOLIO_KPI_COLS = [
    "month_year",
    "total_properties",
    "total_occupied_days",
    "total_service_days",
    "total_rental_revenue",
    "total_noi",
]
PORTFOLIO_KPI_NUMERIC_COLS = [
    "total_properties",
    "total_occupied_days",
    "total_service_days",
    "total_rental_revenue",
    "total_noi",
]

MARKET_MONTHLY_COLS = [
    "month",
    "market_name",
    "region",
    "property_count",
    "total_occupied_days",
    "total_service_days",
    "total_rental_revenue",
    "total_opex",
    "total_noi",
    "net_operating_revenue",
]
MARKET_MONTHLY_NUMERIC_COLS = [
    "property_count",
    "total_occupied_days",
    "total_service_days",
    "total_rental_revenue",
    "total_noi",
    "total_opex",
    "net_operating_revenue",
]

PROPERTY_PERF_COLS = [
    "property_id",
    "market_name",
    "region",
    "property_type",
    "bedrooms",
    "total_occupied_days",
    "total_service_days",
    "overall_occupancy_pct",
    "total_rental_revenue",
    "total_noi",
    "avg_monthly_noi",
    "operating_expense_ratio_pct",
]
PROPERTY_PERF_NUMERIC_COLS = [
    "bedrooms",
    "total_occupied_days",
    "total_service_days",
    "overall_occupancy_pct",
    "total_rental_revenue",
    "total_noi",
    "avg_monthly_noi",
    "operating_expense_ratio_pct",
]

PROPERTY_MONTHLY_COLS = [
    "market_id",
    "property_id",
    "month",
    "month_year",
    "market_name",
    "region",
    "property_type",
    "bedrooms",
    "monthly_rent",
    "property_status",
    "occupied_days",
    "service_days",
    "rental_revenue",
    "total_opex",
    "noi",
    "net_operating_revenue",
    "occupancy_rate_pct",
    "operating_expense_ratio_pct",
    "noi_margin_pct",
]
PROPERTY_MONTHLY_NUMERIC_COLS = [
    "market_id",
    "bedrooms",
    "monthly_rent",
    "occupied_days",
    "service_days",
    "rental_revenue",
    "total_opex",
    "noi",
    "net_operating_revenue",
    "occupancy_rate_pct",
    "operating_expense_ratio_pct",
    "noi_margin_pct",
]

MAINTENANCE_COLS = [
    "property_id",
    "market_name",
    "region",
    "total_work_orders",
    "total_maintenance_cost",
    "avg_work_order_cost",
    "avg_completion_days",
    "open_work_orders",
    "in_progress_work_orders",
    "completed_work_orders",
    "cancelled_work_orders",
]
MAINTENANCE_NUMERIC_COLS = [
    "total_work_orders",
    "total_maintenance_cost",
    "avg_work_order_cost",
    "avg_completion_days",
    "open_work_orders",
    "in_progress_work_orders",
    "completed_work_orders",
    "cancelled_work_orders",
]

CAPEX_COLS = [
    "market_id",
    "market_name",
    "region",
    "property_id",
    "capex_month",
    "category",
    "investment_count",
    "total_capex_amount",
    "avg_capex_amount",
]
CAPEX_NUMERIC_COLS = [
    "market_id",
    "investment_count",
    "total_capex_amount",
    "avg_capex_amount",
]


def _safe_load_table(
    table_name: str,
    columns: List[str],
    limit: int,
    access_token: Optional[str],
) -> Dict[str, Any]:
    """Load an authorized Gold table via OBO token, capturing UC/SQL errors cleanly."""
    try:
        df = query_table(
            table_name,
            limit=limit,
            columns=columns,
            access_token=access_token,
        )
        freshness = get_table_freshness(table_name, access_token=access_token)
        return {
            "table_name": table_name,
            "df": df,
            "freshness": freshness,
            "error": None,
            "permission_denied": False,
        }
    except Exception as exc:
        return {
            "table_name": table_name,
            "df": pd.DataFrame(),
            "freshness": {"status": "unavailable", "table": table_name},
            "error": sanitize_sql_error(exc),
            "permission_denied": is_permission_denied_error(exc),
        }


def sort_portfolio_months(df: pd.DataFrame) -> pd.DataFrame:
    """Sort monthly portfolio KPI records chronologically."""
    ordered = df.copy()
    parsed = pd.to_datetime(ordered["month_year"], errors="coerce")
    if parsed.notna().all():
        ordered["_sort_key"] = parsed
    else:
        ordered["_sort_key"] = ordered["month_year"].astype(str)
    return (
        ordered.sort_values("_sort_key")
        .drop(columns=["_sort_key"])
        .reset_index(drop=True)
    )


@st.cache_data(ttl=300, show_spinner=False)
def load_portfolio_kpis_dataset(
    cache_scope_key: str,
    _access_token: Optional[str] = None,
) -> Dict[str, Any]:
    """Load and normalize workspace.gold.gold_portfolio_kpis scoped to the OBO user."""
    table_name = resolve_table_name(
        "PORTFOLIO_KPIS_TABLE", "workspace.gold.gold_portfolio_kpis"
    )
    res = _safe_load_table(
        table_name, columns=PORTFOLIO_KPI_COLS, limit=1000, access_token=_access_token
    )
    df = res["df"]
    if not df.empty:
        df = coerce_numeric(df, PORTFOLIO_KPI_NUMERIC_COLS)
        df = sort_portfolio_months(df)
        df["occupancy_pct"] = (
            df["total_occupied_days"]
            / df["total_service_days"].replace(0, pd.NA)
            * 100.0
        ).fillna(0.0)
        df["noi_margin_pct"] = (
            df["total_noi"]
            / df["total_rental_revenue"].replace(0, pd.NA)
            * 100.0
        ).fillna(0.0)
        df["calculated_opex"] = (
            df["total_rental_revenue"] - df["total_noi"]
        ).clip(lower=0.0)
        res["df"] = df
    return res


@st.cache_data(ttl=300, show_spinner=False)
def load_market_monthly_dataset(
    cache_scope_key: str,
    _access_token: Optional[str] = None,
) -> Dict[str, Any]:
    """Load and normalize workspace.gold.gold_market_monthly scoped to the OBO user."""
    table_name = resolve_table_name(
        "MARKET_MONTHLY_TABLE", "workspace.gold.gold_market_monthly"
    )
    res = _safe_load_table(
        table_name, columns=MARKET_MONTHLY_COLS, limit=2000, access_token=_access_token
    )
    df = res["df"]
    if not df.empty:
        df = coerce_numeric(df, MARKET_MONTHLY_NUMERIC_COLS)
        df["month"] = pd.to_datetime(df["month"], errors="coerce")
        df = df.dropna(subset=["month"]).copy()
        df["month_dt"] = df["month"]
        df["occupancy_pct"] = (
            df["total_occupied_days"]
            / df["total_service_days"].replace(0, pd.NA)
            * 100.0
        ).fillna(0.0)
        df["noi_margin_pct"] = (
            df["total_noi"]
            / df["total_rental_revenue"].replace(0, pd.NA)
            * 100.0
        ).fillna(0.0)
        df["opex_ratio_pct"] = (
            df["total_opex"]
            / df["total_rental_revenue"].replace(0, pd.NA)
            * 100.0
        ).fillna(0.0)
        df["expense_ratio_pct"] = (
            df["total_opex"]
            / df["net_operating_revenue"].replace(0, pd.NA)
            * 100.0
        ).fillna(0.0)
        res["df"] = df
    return res


@st.cache_data(ttl=300, show_spinner=False)
def load_property_performance_dataset(
    cache_scope_key: str,
    _access_token: Optional[str] = None,
) -> Dict[str, Any]:
    """Load and normalize workspace.gold.gold_property_performance scoped to the OBO user."""
    table_name = resolve_table_name(
        "PROPERTY_PERFORMANCE_TABLE", "workspace.gold.gold_property_performance"
    )
    res = _safe_load_table(
        table_name, columns=PROPERTY_PERF_COLS, limit=2000, access_token=_access_token
    )
    df = res["df"]
    if not df.empty:
        res["df"] = coerce_numeric(df, PROPERTY_PERF_NUMERIC_COLS)
    return res


@st.cache_data(ttl=300, show_spinner=False)
def load_property_monthly_dataset(
    cache_scope_key: str,
    _access_token: Optional[str] = None,
) -> Dict[str, Any]:
    """Load and normalize workspace.gold.gold_property_monthly scoped to the OBO user."""
    table_name = resolve_table_name(
        "PROPERTY_MONTHLY_TABLE", "workspace.gold.gold_property_monthly"
    )
    res = _safe_load_table(
        table_name, columns=PROPERTY_MONTHLY_COLS, limit=10000, access_token=_access_token
    )
    df = res["df"]
    if not df.empty:
        df = coerce_numeric(df, PROPERTY_MONTHLY_NUMERIC_COLS)
        df["month"] = pd.to_datetime(df["month"], errors="coerce")
        df = df.dropna(subset=["month"]).copy()
        res["df"] = df
    return res


@st.cache_data(ttl=300, show_spinner=False)
def load_maintenance_summary_dataset(
    cache_scope_key: str,
    _access_token: Optional[str] = None,
) -> Dict[str, Any]:
    """Load and normalize workspace.gold.gold_maintenance_summary scoped to the OBO user."""
    table_name = resolve_table_name(
        "MAINTENANCE_TABLE", "workspace.gold.gold_maintenance_summary"
    )
    res = _safe_load_table(
        table_name, columns=MAINTENANCE_COLS, limit=2000, access_token=_access_token
    )
    df = res["df"]
    if not df.empty:
        df = coerce_numeric(df, MAINTENANCE_NUMERIC_COLS)
        df["active_backlog"] = df["open_work_orders"] + df["in_progress_work_orders"]
        res["df"] = df
    return res


@st.cache_data(ttl=300, show_spinner=False)
def load_capex_summary_dataset(
    cache_scope_key: str,
    _access_token: Optional[str] = None,
) -> Dict[str, Any]:
    """Load and normalize workspace.gold.gold_capex_summary scoped to the OBO user."""
    table_name = resolve_table_name(
        "CAPEX_TABLE", "workspace.gold.gold_capex_summary"
    )
    res = _safe_load_table(
        table_name, columns=CAPEX_COLS, limit=50000, access_token=_access_token
    )
    df = res["df"]
    if not df.empty:
        df = coerce_numeric(df, CAPEX_NUMERIC_COLS)
        df["capex_month"] = df["capex_month"].astype(str)
        df["capex_month_dt"] = pd.to_datetime(df["capex_month"], errors="coerce")
        res["df"] = df
    return res


# ---------------------------------------------------------------------------
# Shared Pure Domain Calculation Helpers (Single Source of Truth)
# ---------------------------------------------------------------------------

def aggregate_market_slice(slice_df: pd.DataFrame) -> Dict[str, float]:
    """Aggregate a cohort slice of market monthly records into top-line KPIs."""
    if slice_df.empty:
        return {
            "properties": 0,
            "occupied_days": 0,
            "service_days": 0,
            "occupancy": 0.0,
            "revenue": 0.0,
            "noi": 0.0,
            "opex": 0.0,
            "net_operating_revenue": 0.0,
            "expense_ratio": 0.0,
            "noi_margin": 0.0,
            "property_count": 0,
            "total_rental_revenue": 0.0,
            "total_opex": 0.0,
            "total_noi": 0.0,
            "occupancy_pct": 0.0,
            "noi_margin_pct": 0.0,
            "opex_ratio_pct": 0.0,
            "total_occupied_days": 0,
            "total_service_days": 0,
        }

    prop_count = int(slice_df["property_count"].sum())
    rev = float(slice_df["total_rental_revenue"].sum())
    opex = float(slice_df["total_opex"].sum())
    noi = float(slice_df["total_noi"].sum())
    net_rev = (
        float(slice_df["net_operating_revenue"].sum())
        if "net_operating_revenue" in slice_df.columns
        else rev
    )
    occ_days = float(slice_df["total_occupied_days"].sum())
    svc_days = float(slice_df["total_service_days"].sum())
    occupancy = (occ_days / svc_days * 100.0) if svc_days else 0.0
    noi_margin = (noi / rev * 100.0) if rev else 0.0
    opex_ratio = (opex / rev * 100.0) if rev else 0.0

    return {
        "properties": prop_count,
        "occupied_days": int(occ_days),
        "service_days": int(svc_days),
        "occupancy": occupancy,
        "revenue": rev,
        "noi": noi,
        "opex": opex,
        "net_operating_revenue": net_rev,
        "expense_ratio": opex_ratio,
        "noi_margin": noi_margin,
        "property_count": prop_count,
        "total_rental_revenue": rev,
        "total_opex": opex,
        "total_noi": noi,
        "occupancy_pct": occupancy,
        "noi_margin_pct": noi_margin,
        "opex_ratio_pct": opex_ratio,
        "total_occupied_days": int(occ_days),
        "total_service_days": int(svc_days),
    }


def build_market_kpi_cards(
    current: Dict[str, float],
    previous: Optional[Dict[str, float]],
    period_label: str,
    scope_label: str,
) -> List[Dict[str, Any]]:
    """Construct market KPI cards with optional period-over-period comparisons."""
    rev_delta = (
        pct_change(current["total_rental_revenue"], previous["total_rental_revenue"])
        if previous
        else None
    )
    noi_delta = (
        pct_change(current["total_noi"], previous["total_noi"]) if previous else None
    )
    occ_diff = (
        (current["occupancy_pct"] - previous["occupancy_pct"]) if previous else None
    )
    margin_diff = (
        (current["noi_margin_pct"] - previous["noi_margin_pct"]) if previous else None
    )

    return [
        {
            "label": "Total Properties",
            "value": f"{int(current['property_count']):,}",
            "delta": f"{scope_label}",
            "delta_tone": "neutral",
            "caption": f"Assets in {period_label}",
            "icon": "⌂",
        },
        {
            "label": "Weighted Occupancy",
            "value": f"{current['occupancy_pct']:.2f}%",
            "delta": f"{occ_diff:+.2f} pts MoM" if occ_diff is not None else "Baseline",
            "delta_tone": (
                "success"
                if (occ_diff or 0) >= 0
                else ("danger" if (occ_diff or 0) < -1 else "warning")
            ),
            "caption": f"{current['total_occupied_days']:,} / {current['total_service_days']:,} days",
            "icon": "👥",
        },
        {
            "label": "Total Rental Revenue",
            "value": f"${current['total_rental_revenue']:,.0f}",
            "delta": f"{rev_delta:+.1f}% MoM" if rev_delta is not None else "Current Month",
            "delta_tone": (
                "success"
                if (rev_delta or 0) >= 0
                else ("danger" if (rev_delta or 0) < -5 else "warning")
            ),
            "caption": "Gross rental income",
            "icon": "$",
        },
        {
            "label": "Total OpEx",
            "value": f"${current['total_opex']:,.0f}",
            "delta": f"{current['opex_ratio_pct']:.1f}% of revenue",
            "delta_tone": "neutral",
            "caption": "Operating expenditures",
            "icon": "📊",
        },
        {
            "label": "Net Operating Income",
            "value": f"${current['total_noi']:,.0f}",
            "delta": f"{noi_delta:+.1f}% MoM" if noi_delta is not None else "Current Month",
            "delta_tone": "success" if (noi_delta or 0) >= 0 else "danger",
            "caption": "Rental revenue minus OpEx",
            "icon": "📈",
        },
        {
            "label": "NOI Margin",
            "value": f"{current['noi_margin_pct']:.1f}%",
            "delta": f"{margin_diff:+.1f} pts MoM" if margin_diff is not None else "Baseline",
            "delta_tone": "success" if (margin_diff or 0) >= 0 else "warning",
            "caption": "NOI / Rental Revenue",
            "icon": "🎯",
        },
    ]


def apply_property_filters(
    df: pd.DataFrame,
    search_query: str,
    selected_market: str,
    selected_type: str,
    selected_bedrooms: Any,
) -> pd.DataFrame:
    """Filter property performance records by search text, market, type, and bedrooms."""
    filtered = df.copy()

    if selected_market != "All Markets":
        filtered = filtered[filtered["market_name"] == selected_market]

    if selected_type != "All Types":
        filtered = filtered[filtered["property_type"] == selected_type]

    if selected_bedrooms != "All":
        filtered = filtered[filtered["bedrooms"] == selected_bedrooms]

    cleaned_search = (search_query or "").strip().lower()
    if cleaned_search:
        mask = (
            filtered["property_id"].astype(str).str.lower().str.contains(cleaned_search, regex=False)
            | filtered["market_name"].astype(str).str.lower().str.contains(cleaned_search, regex=False)
            | filtered["property_type"].astype(str).str.lower().str.contains(cleaned_search, regex=False)
        )
        filtered = filtered[mask]

    return filtered


def compute_property_kpis(
    filtered: pd.DataFrame, total_portfolio_count: int
) -> List[Dict[str, Any]]:
    """Compute executive property-slice KPI cards."""
    total_properties = int(filtered["property_id"].nunique())
    occupied_days = float(filtered["total_occupied_days"].sum())
    service_days = float(filtered["total_service_days"].sum())
    occupancy = (occupied_days / service_days * 100.0) if service_days else 0.0

    total_revenue = float(filtered["total_rental_revenue"].sum())
    total_noi = float(filtered["total_noi"].sum())
    noi_margin = (total_noi / total_revenue * 100.0) if total_revenue else 0.0
    avg_monthly_noi = float(filtered["avg_monthly_noi"].mean()) if not filtered.empty else 0.0
    avg_exp_ratio = (
        float(filtered["operating_expense_ratio_pct"].mean()) if not filtered.empty else 0.0
    )

    low_occ_count = int((filtered["overall_occupancy_pct"] < LOW_OCCUPANCY_THRESHOLD_PCT).sum())
    neg_noi_count = int((filtered["total_noi"] <= 0).sum())
    watchlist_count = int(
        (
            (filtered["overall_occupancy_pct"] < LOW_OCCUPANCY_THRESHOLD_PCT)
            | (filtered["total_noi"] <= 0)
        ).sum()
    )
    share_pct = (
        (total_properties / total_portfolio_count * 100.0) if total_portfolio_count else 0.0
    )

    return [
        {
            "label": "Total Properties",
            "value": f"{total_properties:,}",
            "delta": f"{share_pct:.1f}% of portfolio",
            "delta_tone": "neutral",
            "caption": f"{total_portfolio_count:,} total portfolio assets",
            "icon": "⌂",
        },
        {
            "label": "Weighted Occupancy",
            "value": f"{occupancy:.2f}%",
            "delta": "Healthy" if occupancy >= 90 else "Monitor",
            "delta_tone": "success" if occupancy >= 90 else "warning",
            "caption": f"{int(occupied_days):,} / {int(service_days):,} service days",
            "icon": "👥",
        },
        {
            "label": "Total Rental Revenue",
            "value": f"${total_revenue:,.0f}",
            "delta": f"${(total_revenue / total_properties if total_properties else 0):,.0f} / prop",
            "delta_tone": "info",
            "caption": "Cumulative rental revenue",
            "icon": "$",
        },
        {
            "label": "Total NOI",
            "value": f"${total_noi:,.0f}",
            "delta": f"{noi_margin:.1f}% margin",
            "delta_tone": "success" if total_noi > 0 else "danger",
            "caption": "Net operating income",
            "icon": "📈",
        },
        {
            "label": "Avg Monthly NOI",
            "value": f"${avg_monthly_noi:,.0f}",
            "delta": f"{avg_exp_ratio:.1f}% avg OpEx ratio",
            "delta_tone": "neutral",
            "caption": "Mean monthly NOI per asset",
            "icon": "📊",
        },
        {
            "label": "Attention Watchlist",
            "value": f"{watchlist_count:,}",
            "delta": f"{low_occ_count} low occ · {neg_noi_count} <=$0 NOI",
            "delta_tone": "warning" if watchlist_count > 0 else "success",
            "caption": f"Occupancy < {LOW_OCCUPANCY_THRESHOLD_PCT:.0f}% or NOI <= $0",
            "icon": "⚠️",
        },
    ]


def compute_maintenance_summary(filtered: pd.DataFrame) -> Dict[str, Any]:
    """Compute work-order KPIs preserving completed-only weighted completion days."""
    total_orders = int(filtered["total_work_orders"].sum())
    total_cost = float(filtered["total_maintenance_cost"].sum())
    open_orders = int(filtered["open_work_orders"].sum())
    in_progress_orders = int(filtered["in_progress_work_orders"].sum())
    completed_orders = int(filtered["completed_work_orders"].sum())
    cancelled_orders = int(filtered["cancelled_work_orders"].sum())
    active_backlog = open_orders + in_progress_orders

    avg_cost = (total_cost / total_orders) if total_orders else 0.0
    completed_weight = float(
        (filtered["avg_completion_days"] * filtered["completed_work_orders"]).sum()
    )
    weighted_completion_days = (completed_weight / completed_orders) if completed_orders else 0.0
    completion_rate_pct = (completed_orders / total_orders * 100.0) if total_orders else 0.0

    return {
        "total_properties": int(filtered["property_id"].nunique()),
        "total_work_orders": total_orders,
        "total_cost": total_cost,
        "open_orders": open_orders,
        "in_progress_orders": in_progress_orders,
        "completed_orders": completed_orders,
        "cancelled_orders": cancelled_orders,
        "active_backlog": active_backlog,
        "avg_cost": avg_cost,
        "weighted_completion": weighted_completion_days,
        "weighted_completion_days": weighted_completion_days,
        "completion_rate": completion_rate_pct,
        "completion_rate_pct": completion_rate_pct,
    }


def build_maintenance_kpi_cards(summary: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Construct 8 operations KPI cards for Maintenance Intelligence."""
    return [
        {
            "label": "Total Work Orders",
            "value": f"{summary['total_work_orders']:,}",
            "delta": f"{summary['total_properties']:,} properties",
            "delta_tone": "neutral",
            "caption": "All recorded work orders",
            "icon": "🔧",
        },
        {
            "label": "Open Work Orders",
            "value": f"{summary['open_orders']:,}",
            "delta": "Awaiting Triage" if summary["open_orders"] > 0 else "Clear",
            "delta_tone": "warning" if summary["open_orders"] > 0 else "success",
            "caption": "Unassigned or pending review",
            "icon": "⏱️",
        },
        {
            "label": "In-Progress Orders",
            "value": f"{summary['in_progress_orders']:,}",
            "delta": f"{summary['active_backlog']:,} active backlog",
            "delta_tone": "info",
            "caption": "Currently under repair",
            "icon": "🔄",
        },
        {
            "label": "Completed Orders",
            "value": f"{summary['completed_orders']:,}",
            "delta": f"{summary['completion_rate_pct']:.1f}% resolution",
            "delta_tone": "success",
            "caption": "Successfully resolved",
            "icon": "✅",
        },
        {
            "label": "Cancelled Orders",
            "value": f"{summary['cancelled_orders']:,}",
            "delta": "Voided / Duplicate",
            "delta_tone": "neutral",
            "caption": "Withdrawn work orders",
            "icon": "🚫",
        },
        {
            "label": "Total Maintenance Cost",
            "value": f"${summary['total_cost']:,.0f}",
            "delta": f"${(summary['total_cost'] / summary['total_properties'] if summary['total_properties'] else 0):,.0f} / asset",
            "delta_tone": "neutral",
            "caption": "Cumulative repair spend",
            "icon": "$",
        },
        {
            "label": "Avg Work Order Cost",
            "value": f"${summary['avg_cost']:,.0f}",
            "delta": "Per work order",
            "delta_tone": "neutral",
            "caption": "Mean expenditure per ticket",
            "icon": "📊",
        },
        {
            "label": "Avg Completion Days",
            "value": f"{summary['weighted_completion_days']:.1f}d",
            "delta": "SLA Benchmark",
            "delta_tone": "success" if summary["weighted_completion_days"] <= 7 else "warning",
            "caption": "Weighted resolution time",
            "icon": "📅",
        },
    ]


def apply_capex_filters(
    df: pd.DataFrame,
    search_prop: str,
    selected_market: str,
    selected_category: str,
    selected_month: str = "All Months",
) -> pd.DataFrame:
    """Apply property search, market, category, and month filters to CapEx rows."""
    filtered = df.copy()

    if selected_market != "All Markets":
        filtered = filtered[filtered["market_name"] == selected_market]
    if selected_category != "All Categories":
        filtered = filtered[filtered["category"] == selected_category]
    if selected_month != "All Months":
        filtered = filtered[filtered["capex_month"] == selected_month]

    cleaned_search = (search_prop or "").strip().lower()
    if cleaned_search:
        mask = (
            filtered["property_id"].astype(str).str.lower().str.contains(cleaned_search, regex=False)
            | filtered["category"].astype(str).str.lower().str.contains(cleaned_search, regex=False)
        )
        filtered = filtered[mask]

    return filtered


def compute_capex_summary(filtered: pd.DataFrame) -> Dict[str, Any]:
    """Compute CapEx summary totals separate from OpEx and NOI."""
    total_investment = float(filtered["total_capex_amount"].sum())
    total_count = int(filtered["investment_count"].sum())
    weighted_avg = (total_investment / total_count) if total_count > 0 else 0.0
    unique_props = int(filtered["property_id"].nunique())
    avg_per_prop = (total_investment / unique_props) if unique_props > 0 else 0.0
    unique_cats = int(filtered["category"].nunique())

    return {
        "total_investment": total_investment,
        "total_count": total_count,
        "weighted_avg": weighted_avg,
        "unique_props": unique_props,
        "avg_per_prop": avg_per_prop,
        "unique_cats": unique_cats,
    }


def compute_capex_kpis(filtered: pd.DataFrame) -> List[Dict[str, Any]]:
    """Compute CapEx allocation KPI cards."""
    summary = compute_capex_summary(filtered)
    markets_count = int(filtered["market_name"].nunique())

    return [
        {
            "label": "Total CapEx Invested",
            "value": f"${summary['total_investment']:,.0f}",
            "delta": f"{summary['total_count']:,} projects",
            "delta_tone": "neutral",
            "caption": "Separate from OpEx & NOI",
            "icon": "$",
        },
        {
            "label": "Investment Projects",
            "value": f"{summary['total_count']:,}",
            "delta": f"{summary['unique_props']:,} properties",
            "delta_tone": "info",
            "caption": "Capital work authorizations",
            "icon": "🏗️",
        },
        {
            "label": "Avg Project Size",
            "value": f"${summary['weighted_avg']:,.0f}",
            "delta": "Capitalized Spend",
            "delta_tone": "neutral",
            "caption": "Mean investment per project",
            "icon": "📊",
        },
        {
            "label": "Active Markets",
            "value": f"{markets_count:,}",
            "delta": "Multi-Market",
            "delta_tone": "success",
            "caption": "Markets receiving CapEx",
            "icon": "🌐",
        },
    ]


# ---------------------------------------------------------------------------
# Shared UI Rendering Helpers
# ---------------------------------------------------------------------------

def _render_metrics_strip(persona: PersonaSpec, period_label: str) -> None:
    """Render the consistent YOUR METRICS strip above persona KPI cards."""
    m_left, m_right = st.columns([1.2, 2.0])
    with m_left:
        st.markdown(
            '<div style="display:flex;align-items:center;gap:6px;font-size:0.82rem;font-weight:750;'
            'color:#172B4D;letter-spacing:0.06em;text-transform:uppercase;margin:0.55rem 0 0.45rem 0;">'
            '<span>📊</span> <span>YOUR METRICS</span></div>',
            unsafe_allow_html=True,
        )
    with m_right:
        st.markdown(
            f'<div style="text-align:right;font-size:0.78rem;color:#64748B;margin:0.55rem 0 0.45rem 0;">'
            f'Mapped to {html.escape(persona.display_name)} from authorized Gold views · {html.escape(period_label)}</div>',
            unsafe_allow_html=True,
        )


def _render_three_col_decision_brief(brief_cards: List[Dict[str, str]]) -> None:
    """Render the 3-column Decision Brief using existing AI Studio decision card styles."""
    st.markdown(
        '<div style="display:flex;align-items:center;gap:8px;margin:1.1rem 0 0.65rem 0;">'
        '<span style="font-size:1.1rem;">💡</span>'
        '<span style="font-size:1.0rem;font-weight:700;color:#172B4D;">Decision Brief</span>'
        '</div>',
        unsafe_allow_html=True,
    )
    cols = st.columns(3)
    for col, card in zip(cols, brief_cards[:3]):
        tone_cls = card.get("tone_cls", "tone-emerald")
        icon = card.get("icon", "📊")
        title = html.escape(card.get("title", ""))
        desc = html.escape(card.get("desc", ""))
        pill_label = html.escape(card.get("pill", ""))
        href = card.get("href")
        with col:
            pill_html = (
                f'<div><a href="{html.escape(href)}" target="_self" class="ai-decision-pill">{pill_label}</a></div>'
                if href
                else f'<div><span class="ai-decision-pill">{pill_label}</span></div>'
            )
            st.markdown(
                f'<div class="ai-decision-card {tone_cls}">'
                f'<div>'
                f'<div class="ai-decision-header">'
                f'<span style="font-size:1.1rem;">{icon}</span>'
                f'<span class="ai-decision-title">{title}</span>'
                f'</div>'
                f'<div class="ai-decision-desc">{desc}</div>'
                f'</div>'
                f'{pill_html}'
                f'</div>',
                unsafe_allow_html=True,
            )


def _render_table_access_notice(
    table_label: str,
    table_res: Dict[str, Any],
    group_name: str,
) -> bool:
    """Render a clear non-sensitive notice if a table query failed or returned empty. Returns True if usable."""
    if table_res.get("error"):
        tone = "warning" if table_res.get("permission_denied") else "danger"
        title = (
            f"Unity Catalog Permission Pending: {table_label}"
            if table_res.get("permission_denied")
            else f"Unable to Load {table_label}"
        )
        msg = (
            f"{table_res['error']} (Required group: {group_name}; table: {table_res['table_name']})"
            if table_res.get("permission_denied")
            else str(table_res["error"])
        )
        render_empty_state(title, msg, tone=tone)
        return False
    if table_res["df"].empty:
        render_empty_state(
            f"No {table_label} Records Found",
            f"Authorized table {table_res['table_name']} returned zero rows.",
            tone="warning",
        )
        return False
    return True


def _render_dataset_registry_card(
    dataset_rows: List[Tuple[str, Dict[str, Any]]],
    refresh_key: str,
    clear_fns: List[Any],
) -> None:
    """Render scoped Delta freshness metadata for the active persona's Gold tables only."""
    with chart_card(
        title="Authorized Gold Table Freshness",
        subtitle="Unity Catalog Delta Lake metadata for tables accessible to this persona",
        badge="OBO Unity Catalog",
        badge_tone="success",
    ):
        rows = []
        for label, payload in dataset_rows:
            meta = payload.get("freshness") or {}
            df = payload.get("df")
            row_cnt = len(df) if isinstance(df, pd.DataFrame) else 0
            if payload.get("permission_denied"):
                freshness_str = "Pending UC Grant"
            elif payload.get("error"):
                freshness_str = "Unavailable"
            elif meta.get("status") == "available":
                freshness_str = f"v{meta.get('version')} ({str(meta.get('timestamp', ''))[:10]})"
            else:
                freshness_str = "Live SQL Connected"
            rows.append(
                {
                    "Dataset": label,
                    "Table": str(payload.get("table_name", "")).split(".")[-1],
                    "Rows Loaded": f"{row_cnt:,}",
                    "Freshness": freshness_str,
                }
            )
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        if st.button("Refresh Authorized Data", key=refresh_key, use_container_width=True):
            for fn in clear_fns:
                if hasattr(fn, "clear"):
                    fn.clear()
            st.rerun()


def render_top_and_underperforming_properties(filtered: pd.DataFrame) -> None:
    """Render top-performing and underperforming property leaderboards."""
    render_section_header(
        title="Top-Performing & Underperforming Properties",
        subtitle="Rankings by cumulative NOI and occupancy risk across the filtered selection.",
        badge=f"{len(filtered):,} Evaluated",
        badge_tone="info",
    )

    with chart_card(
        title="Top 10 Properties by NOI",
        subtitle="Highest net operating income contributors in the active filter",
    ):
        top10 = filtered.nlargest(10, "total_noi")[
            ["property_id", "market_name", "property_type", "total_noi", "overall_occupancy_pct"]
        ].set_index("property_id")
        st.bar_chart(top10["total_noi"], color="#0F9D83")

    watchlist = filtered[
        (filtered["overall_occupancy_pct"] < LOW_OCCUPANCY_THRESHOLD_PCT)
        | (filtered["total_noi"] <= 0)
    ].sort_values("overall_occupancy_pct")

    with chart_card(
        title="Underperforming Property Watchlist",
        subtitle=f"Properties with occupancy below {LOW_OCCUPANCY_THRESHOLD_PCT:.0f}% or cumulative NOI <= $0",
        badge=f"{len(watchlist):,} Requiring Attention",
        badge_tone="warning" if not watchlist.empty else "success",
    ):
        if watchlist.empty:
            render_empty_state(
                "Watchlist Clear",
                "All filtered properties exceed 85% occupancy with positive NOI.",
                tone="success",
            )
        else:
            render_formatted_table(
                watchlist.head(15),
                column_labels={
                    "property_id": "Property ID",
                    "market_name": "Market",
                    "property_type": "Type",
                    "bedrooms": "Beds",
                    "overall_occupancy_pct": "Occupancy (%)",
                    "total_rental_revenue": "Revenue ($)",
                    "total_noi": "Total NOI ($)",
                    "operating_expense_ratio_pct": "OpEx Ratio (%)",
                },
                formats={
                    "overall_occupancy_pct": "{:.2f}%",
                    "total_rental_revenue": "${:,.0f}",
                    "total_noi": "${:,.0f}",
                    "operating_expense_ratio_pct": "{:.2f}%",
                },
            )


def render_property_drilldown_and_insights(
    filtered: pd.DataFrame,
    monthly_df: Optional[pd.DataFrame] = None,
    key_prefix: str = "prop_drill",
) -> None:
    """Render individual property selector, unit economics, and optional monthly trend."""
    render_section_header(
        title="Individual Property Detail & Unit Economics",
        subtitle="Select a property below for comprehensive performance breakdown and diagnostics.",
    )

    property_ids = filtered["property_id"].astype(str).tolist()
    selected_id = st.selectbox(
        "Select Property to Inspect",
        property_ids,
        key=f"{key_prefix}_selector",
    )
    prop_row = filtered[filtered["property_id"].astype(str) == selected_id].iloc[0]

    with st.container(border=True):
        p_head_col, p_badge_col = st.columns([3, 1])
        with p_head_col:
            st.markdown(
                f'<h2 style="font-size:1.35rem;font-weight:700;color:#172B4D;margin:0 0 4px 0;">'
                f'Property {html.escape(str(prop_row["property_id"]))} — {html.escape(str(prop_row["market_name"]))}</h2>'
                f'<div style="font-size:0.83rem;color:#64748B;">'
                f'{html.escape(str(prop_row["property_type"]))} · {int(prop_row["bedrooms"])} Bedrooms · Region {html.escape(str(prop_row.get("region", "N/A")))}</div>',
                unsafe_allow_html=True,
            )
        with p_badge_col:
            occ_val = float(prop_row["overall_occupancy_pct"])
            occ_status = (
                "Healthy Occupancy"
                if occ_val >= 90
                else ("Attention Required" if occ_val < 85 else "Standard Tier")
            )
            occ_tone = "success" if occ_val >= 90 else ("danger" if occ_val < 85 else "warning")
            st.markdown(
                f'<div style="text-align:right;padding-top:4px;">{status_badge_html(occ_status, tone=occ_tone)}</div>',
                unsafe_allow_html=True,
            )

        st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)

        k1, k2, k3, k4, k5 = st.columns(5)
        with k1:
            st.metric("Overall Occupancy", f"{prop_row['overall_occupancy_pct']:.2f}%")
        with k2:
            st.metric("Total Rental Revenue", f"${prop_row['total_rental_revenue']:,.0f}")
        with k3:
            st.metric("Total NOI", f"${prop_row['total_noi']:,.0f}")
        with k4:
            st.metric("Avg Monthly NOI", f"${prop_row['avg_monthly_noi']:,.0f}")
        with k5:
            st.metric("OpEx Ratio", f"{prop_row['operating_expense_ratio_pct']:.2f}%")

        if monthly_df is not None and not monthly_df.empty:
            prop_hist = monthly_df[
                monthly_df["property_id"].astype(str) == selected_id
            ].sort_values("month")
            if not prop_hist.empty:
                st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)
                m1, m2 = st.columns(2)
                hist_idx = prop_hist.set_index("month_year")
                with m1:
                    st.caption("Monthly Rental Revenue, Rent & NOI ($)")
                    st.line_chart(
                        hist_idx[["rental_revenue", "noi", "monthly_rent"]].rename(
                            columns={
                                "rental_revenue": "Rental Revenue ($)",
                                "noi": "Monthly NOI ($)",
                                "monthly_rent": "Scheduled Rent ($)",
                            }
                        )
                    )
                with m2:
                    st.caption("Monthly Occupancy Rate (%)")
                    st.line_chart(
                        hist_idx[["occupancy_rate_pct"]].rename(
                            columns={"occupancy_rate_pct": "Occupancy (%)"}
                        ),
                        color="#0F9D83",
                    )


# ---------------------------------------------------------------------------
# Persona 1: Portfolio Executive
# Gold tables: workspace.gold.gold_portfolio_kpis, workspace.gold.gold_market_monthly
# ---------------------------------------------------------------------------

def render_portfolio_executive(auth_ctx: AuthorizationContext) -> None:
    """Render Portfolio Executive dashboard using only gold_portfolio_kpis & gold_market_monthly."""
    persona = auth_ctx.active_persona
    token = auth_ctx.identity.access_token
    scope = auth_ctx.identity.cache_key

    with st.spinner("Loading Portfolio Executive metrics from Gold layer..."):
        port_res = load_portfolio_kpis_dataset(scope, _access_token=token)
        mkt_res = load_market_monthly_dataset(scope, _access_token=token)

    if not _render_table_access_notice("Portfolio KPIs", port_res, persona.group_name):
        return

    portfolio_df = port_res["df"]
    market_df = mkt_res["df"] if not mkt_res.get("error") else pd.DataFrame()

    latest = portfolio_df.iloc[-1]
    prev = portfolio_df.iloc[-2] if len(portfolio_df) >= 2 else None
    total_properties = int(latest["total_properties"])
    occupancy = float(latest["occupancy_pct"])
    latest_revenue = float(latest["total_rental_revenue"])
    latest_noi = float(latest["total_noi"])
    noi_margin = (latest_noi / latest_revenue * 100.0) if latest_revenue else 0.0
    cum_revenue = float(portfolio_df["total_rental_revenue"].sum())

    occ_delta = (occupancy - float(prev["occupancy_pct"])) if prev is not None else None
    rev_delta = pct_change(latest_revenue, float(prev["total_rental_revenue"])) if prev is not None else None
    noi_delta = pct_change(latest_noi, float(prev["total_noi"])) if prev is not None else None
    prop_delta = (total_properties - int(prev["total_properties"])) if prev is not None else 0

    latest_markets = pd.DataFrame()
    attention_markets = pd.DataFrame()
    if not market_df.empty:
        latest_dt = market_df["month_dt"].max()
        latest_markets = market_df[market_df["month_dt"] == latest_dt].copy()
        if not latest_markets.empty:
            avg_exp_ratio = float(latest_markets["expense_ratio_pct"].mean())
            attention_markets = latest_markets[
                (latest_markets["occupancy_pct"] < occupancy)
                | (latest_markets["expense_ratio_pct"] > avg_exp_ratio)
                | (latest_markets["total_noi"] <= 0)
            ].sort_values("total_noi", ascending=True)

    _render_metrics_strip(persona, str(latest["month_year"]))
    render_kpi_row(
        [
            {
                "label": "Total Properties",
                "value": f"{total_properties:,}",
                "delta": f"{prop_delta:+d} MoM" if prev is not None and prop_delta != 0 else "Gold · Live",
                "delta_tone": "success" if prop_delta >= 0 else "warning",
                "caption": f"Active residential assets ({latest['month_year']})",
                "icon": "⌂",
            },
            {
                "label": "Weighted Occupancy",
                "value": f"{occupancy:.2f}%",
                "delta": f"{occ_delta:+.2f} pp MoM" if occ_delta is not None else "Latest Month",
                "delta_tone": "success" if (occ_delta is None or occ_delta >= 0) else "warning",
                "caption": f"{int(latest['total_occupied_days']):,} / {int(latest['total_service_days']):,} service days",
                "icon": "👥",
            },
            {
                "label": "Rental Revenue",
                "value": f"${latest_revenue:,.0f}",
                "delta": f"{rev_delta:+.1f}% MoM" if rev_delta is not None else "Latest Month",
                "delta_tone": "success" if (rev_delta is None or rev_delta >= 0) else "warning",
                "caption": f"12M cumulative: ${cum_revenue:,.0f}",
                "icon": "$",
            },
            {
                "label": "Net Operating Income",
                "value": f"${latest_noi:,.0f}",
                "delta": f"{noi_delta:+.1f}% MoM" if noi_delta is not None else "Latest Month",
                "delta_tone": "success" if (noi_delta is None or noi_delta >= 0) else "danger",
                "caption": f"Operating margin: {noi_margin:.1f}%",
                "icon": "📈",
            },
        ]
    )

    # Persona-specific 3-column strategic decision brief from Gold tables
    brief_cards: List[Dict[str, str]] = []
    if not latest_markets.empty:
        low_occ_mkt = latest_markets.loc[latest_markets["occupancy_pct"].idxmin()]
        top_noi_mkt = latest_markets.loc[latest_markets["total_noi"].idxmax()]
        high_opex_mkt = latest_markets.loc[latest_markets["expense_ratio_pct"].idxmax()]
        brief_cards = [
            {
                "tone_cls": "tone-emerald",
                "icon": "📊",
                "title": f"NOI Leader: {top_noi_mkt['market_name']}",
                "desc": f"${top_noi_mkt['total_noi']:,.0f} NOI at {top_noi_mkt['occupancy_pct']:.2f}% occupancy.",
                "pill": "Market Intelligence →",
                "href": "Market_Intelligence",
            },
            {
                "tone_cls": "tone-orange",
                "icon": "⚠️",
                "title": f"OpEx Pressure: {high_opex_mkt['market_name']}",
                "desc": f"{high_opex_mkt['expense_ratio_pct']:.1f}% expense ratio ({len(attention_markets)} markets flagged).",
                "pill": "Review Markets →",
                "href": "Market_Intelligence",
            },
            {
                "tone_cls": "tone-blue",
                "icon": "🏛️",
                "title": f"Occupancy Watch: {low_occ_mkt['market_name']}",
                "desc": f"Lowest market occupancy at {low_occ_mkt['occupancy_pct']:.2f}% vs {occupancy:.2f}% portfolio.",
                "pill": "Performance Analytics →",
                "href": "Performance_Analytics",
            },
        ]
    else:
        brief_cards = [
            {
                "tone_cls": "tone-emerald",
                "icon": "📊",
                "title": "Portfolio Operating Margin",
                "desc": f"Latest NOI margin stands at {noi_margin:.1f}% on ${latest_revenue:,.0f} revenue.",
                "pill": "Performance Analytics →",
                "href": "Performance_Analytics",
            },
            {
                "tone_cls": "tone-orange",
                "icon": "⚠️",
                "title": "Occupancy Baseline",
                "desc": f"Weighted occupancy is {occupancy:.2f}% across {total_properties:,} properties.",
                "pill": "Portfolio Trend",
            },
            {
                "tone_cls": "tone-blue",
                "icon": "🏛️",
                "title": "12M Cumulative Revenue",
                "desc": f"Portfolio generated ${cum_revenue:,.0f} over {len(portfolio_df)} reporting months.",
                "pill": "Gold Verified",
            },
        ]
    _render_three_col_decision_brief(brief_cards)

    if mkt_res.get("error"):
        _render_table_access_notice("Market Monthly", mkt_res, persona.group_name)

    render_section_header(
        title="Portfolio Financial & Occupancy Trajectory",
        subtitle="Monthly revenue, NOI, weighted occupancy, and regional market contribution.",
        badge=f"{len(portfolio_df)} Months",
        badge_tone="success",
    )
    trend_df = portfolio_df.set_index("month_year")
    c_left, c_right = st.columns(2)
    with c_left:
        with chart_card(
            title="Rental Revenue & NOI Trend",
            subtitle="Monthly portfolio top-line revenue vs. net operating income ($)",
            badge=f"{len(portfolio_df)} Months",
            badge_tone="neutral",
        ):
            st.line_chart(
                trend_df[["total_rental_revenue", "total_noi"]].rename(
                    columns={
                        "total_rental_revenue": "Rental Revenue ($)",
                        "total_noi": "Net Operating Income ($)",
                    }
                )
            )
    with c_right:
        avg_occ = float(portfolio_df["occupancy_pct"].mean())
        with chart_card(
            title="Weighted Occupancy Trend",
            subtitle="Portfolio occupied days as a share of total service days (%)",
            badge=f"Avg {avg_occ:.2f}%",
            badge_tone="success" if avg_occ >= 90 else "warning",
        ):
            st.line_chart(
                trend_df[["occupancy_pct"]].rename(
                    columns={"occupancy_pct": "Weighted Occupancy (%)"}
                ),
                color="#0F9D83",
            )

    if not latest_markets.empty:
        m_left, m_right = st.columns([1.6, 1.0])
        with m_left:
            with chart_card(
                title="Market Performance Snapshot",
                subtitle="Latest reporting month comparison across all regional markets",
                badge=f"{len(latest_markets)} Markets",
                badge_tone="neutral",
            ):
                render_formatted_table(
                    latest_markets.sort_values("total_noi", ascending=False),
                    column_labels={
                        "market_name": "Market",
                        "region": "Region",
                        "property_count": "Properties",
                        "occupancy_pct": "Occupancy",
                        "total_rental_revenue": "Revenue",
                        "total_opex": "OpEx",
                        "total_noi": "NOI",
                        "expense_ratio_pct": "OpEx %",
                    },
                    formats={
                        "Properties": "{:,.0f}",
                        "Occupancy": "{:.2f}%",
                        "Revenue": "${:,.0f}",
                        "OpEx": "${:,.0f}",
                        "NOI": "${:,.0f}",
                        "OpEx %": "{:.1f}%",
                    },
                )
        with m_right:
            with chart_card(
                title="NOI by Market",
                subtitle="Latest reporting month net operating income ($)",
                badge="Ranking",
                badge_tone="info",
            ):
                st.bar_chart(
                    latest_markets.sort_values("total_noi", ascending=False)
                    .set_index("market_name")[["total_noi"]]
                    .rename(columns={"total_noi": "Net Operating Income ($)"}),
                    color="#0F9D83",
                )

    i_col, r_col = st.columns([1.15, 0.85])
    with i_col:
        with chart_card(
            title="Executive Strategic Insights",
            subtitle="Deterministic calculations from Gold portfolio and market tables",
            badge="Strategic Risks",
            badge_tone="info",
        ):
            rev_txt = f"{rev_delta:+.1f}% MoM" if rev_delta is not None else "baseline month"
            noi_txt = f"{noi_delta:+.1f}% MoM" if noi_delta is not None else "baseline month"
            render_insight_card(
                title="Profitability & Margin Health",
                body=(
                    f"In {latest['month_year']}, rental revenue reached ${latest_revenue:,.0f} ({rev_txt}) "
                    f"and NOI reached ${latest_noi:,.0f} ({noi_txt}), delivering a {noi_margin:.1f}% operating margin."
                ),
                tone="success" if latest_noi > 0 else "danger",
                tag="Portfolio KPIs",
            )
            if not attention_markets.empty:
                flagged_names = ", ".join(attention_markets["market_name"].astype(str).tolist())
                render_insight_card(
                    title="Market Risk & Margin Dispersion",
                    body=(
                        f"{flagged_names} trailed portfolio occupancy ({occupancy:.2f}%) or exceeded average "
                        "operating expense ratio in the latest reporting month."
                    ),
                    tone="warning",
                    tag="Strategic Watch",
                )
    with r_col:
        _render_dataset_registry_card(
            [
                ("Portfolio KPIs", port_res),
                ("Market Monthly", mkt_res),
            ],
            refresh_key="refresh_portfolio_exec_data",
            clear_fns=[load_portfolio_kpis_dataset, load_market_monthly_dataset],
        )


# ---------------------------------------------------------------------------
# Persona 2: Market Operations
# Gold tables: workspace.gold.gold_market_monthly, workspace.gold.gold_property_monthly
# ---------------------------------------------------------------------------

def render_market_operations(auth_ctx: AuthorizationContext) -> None:
    """Render Market Operations dashboard using gold_market_monthly & gold_property_monthly."""
    persona = auth_ctx.active_persona
    token = auth_ctx.identity.access_token
    scope = auth_ctx.identity.cache_key

    with st.spinner("Loading Market Operations metrics from Gold layer..."):
        mkt_res = load_market_monthly_dataset(scope, _access_token=token)
        pm_res = load_property_monthly_dataset(scope, _access_token=token)

    if not _render_table_access_notice("Market Monthly", mkt_res, persona.group_name):
        return

    df = mkt_res["df"]
    pm_df = pm_res["df"] if not pm_res.get("error") else pd.DataFrame()

    months = sorted([pd.Timestamp(m) for m in df["month"].dropna().unique()], reverse=True)
    market_names = ["All Markets"] + sorted(df["market_name"].dropna().unique().tolist())

    with st.container(border=True):
        f1, f2 = st.columns([1.5, 1.5])
        with f1:
            selected_month = st.selectbox(
                "Reporting Month",
                months,
                key="mkt_ops_month",
                format_func=lambda x: pd.Timestamp(x).strftime("%B %Y"),
            )
        with f2:
            selected_market = st.selectbox(
                "Market Filter", market_names, key="mkt_ops_market"
            )

    period_label = pd.Timestamp(selected_month).strftime("%B %Y")
    monthly = df[df["month"] == selected_month].copy()
    filtered = (
        monthly[monthly["market_name"] == selected_market].copy()
        if selected_market != "All Markets"
        else monthly.copy()
    )

    prev_month_candidates = [m for m in months if m < selected_month]
    prev_slice = pd.DataFrame()
    if prev_month_candidates:
        prev_m = prev_month_candidates[0]
        prev_slice = df[df["month"] == prev_m]
        if selected_market != "All Markets":
            prev_slice = prev_slice[prev_slice["market_name"] == selected_market]

    current_kpis = aggregate_market_slice(filtered)
    previous_kpis = aggregate_market_slice(prev_slice) if not prev_slice.empty else None

    _render_metrics_strip(persona, period_label)
    render_kpi_row(
        build_market_kpi_cards(
            current=current_kpis,
            previous=previous_kpis,
            period_label=period_label,
            scope_label=selected_market,
        )
    )

    # Market Ops Decision Brief
    if not monthly.empty:
        avg_occ = float(monthly["occupancy_pct"].mean())
        avg_opex = float(monthly["opex_ratio_pct"].mean())
        low_occ_row = monthly.loc[monthly["occupancy_pct"].idxmin()]
        high_opex_row = monthly.loc[monthly["opex_ratio_pct"].idxmax()]
        top_noi_row = monthly.loc[monthly["total_noi"].idxmax()]
        underperforming = monthly[
            (monthly["occupancy_pct"] < avg_occ) | (monthly["opex_ratio_pct"] > avg_opex)
        ]

        _render_three_col_decision_brief(
            [
                {
                    "tone_cls": "tone-orange",
                    "icon": "📉",
                    "title": f"Occupancy Gap: {low_occ_row['market_name']}",
                    "desc": f"{low_occ_row['occupancy_pct']:.2f}% occupancy vs {avg_occ:.2f}% market avg.",
                    "pill": "Action: Leasing Push",
                },
                {
                    "tone_cls": "tone-blue",
                    "icon": "💸",
                    "title": f"OpEx Spike: {high_opex_row['market_name']}",
                    "desc": f"{high_opex_row['opex_ratio_pct']:.1f}% OpEx/Rev (${high_opex_row['total_opex']:,.0f}).",
                    "pill": f"{len(underperforming)} Markets Flagged",
                },
                {
                    "tone_cls": "tone-emerald",
                    "icon": "🏆",
                    "title": f"Benchmark Leader: {top_noi_row['market_name']}",
                    "desc": f"${top_noi_row['total_noi']:,.0f} NOI ({top_noi_row['noi_margin_pct']:.1f}% margin).",
                    "pill": "Market Intelligence →",
                    "href": "Market_Intelligence",
                },
            ]
        )

    render_section_header(
        title="Regional Benchmarking Across Markets",
        subtitle=f"Comparing occupancy, rental revenue, OpEx, and NOI in {period_label}.",
        badge=f"{len(monthly)} Markets",
        badge_tone="info",
    )

    ch1, ch2 = st.columns(2)
    with ch1:
        with chart_card(
            title="Weighted Occupancy Comparison (%)",
            subtitle=f"Occupied vs. service days across markets in {period_label}",
            badge="Occupancy",
            badge_tone="info",
        ):
            st.bar_chart(
                monthly.set_index("market_name")["occupancy_pct"].sort_values(ascending=False),
                color="#3478C8",
            )
    with ch2:
        with chart_card(
            title="Rental Revenue vs. NOI by Market ($)",
            subtitle=f"Regional top-line revenue and net operating income in {period_label}",
            badge="NOI Comparison",
            badge_tone="success",
        ):
            comp_df = (
                monthly.sort_values("total_noi", ascending=False)
                .set_index("market_name")[["total_rental_revenue", "total_noi"]]
                .rename(
                    columns={
                        "total_rental_revenue": "Rental Revenue ($)",
                        "total_noi": "NOI ($)",
                    }
                )
            )
            st.bar_chart(comp_df)

    with chart_card(
        title="Market Operational Scorecard",
        subtitle=f"Complete regional financial & operational performance for {period_label}",
        badge=selected_market,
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
                "opex_ratio_pct": "OpEx Ratio (%)",
            },
            formats={
                "occupancy_pct": "{:.2f}%",
                "total_rental_revenue": "${:,.0f}",
                "total_opex": "${:,.0f}",
                "total_noi": "${:,.0f}",
                "noi_margin_pct": "{:.2f}%",
                "opex_ratio_pct": "{:.1f}%",
            },
        )

    # Property-monthly operational drilldown (gold_property_monthly)
    if pm_res.get("error"):
        _render_table_access_notice("Property Monthly", pm_res, persona.group_name)
    elif not pm_df.empty:
        pm_slice = pm_df[pm_df["month"] == selected_month].copy()
        if selected_market != "All Markets":
            pm_slice = pm_slice[pm_slice["market_name"] == selected_market].copy()

        render_section_header(
            title="Market Operational Drill-Down (Property Monthly)",
            subtitle=f"Granular asset drivers in {selected_market} for {period_label} from gold_property_monthly.",
            badge=f"{len(pm_slice):,} Property Records",
            badge_tone="neutral",
        )
        if not pm_slice.empty:
            under_props = pm_slice[
                (pm_slice["occupancy_rate_pct"] < LOW_OCCUPANCY_THRESHOLD_PCT)
                | (pm_slice["noi"] <= 0)
            ].sort_values(["occupancy_rate_pct", "noi"], ascending=[True, True])
            d1, d2 = st.columns([1.4, 1.0])
            with d1:
                with chart_card(
                    title="Properties Dragging Market Performance",
                    subtitle=f"Assets with < {LOW_OCCUPANCY_THRESHOLD_PCT:.0f}% occupancy or <= $0 NOI in {period_label}",
                    badge=f"{len(under_props):,} Flagged",
                    badge_tone="warning" if not under_props.empty else "success",
                ):
                    if under_props.empty:
                        render_empty_state(
                            "No Underperforming Assets",
                            f"All properties in {selected_market} exceeded {LOW_OCCUPANCY_THRESHOLD_PCT:.0f}% occupancy with positive NOI in {period_label}.",
                            tone="success",
                        )
                    else:
                        render_formatted_table(
                            under_props.head(15),
                            column_labels={
                                "property_id": "Property ID",
                                "market_name": "Market",
                                "property_type": "Type",
                                "occupancy_rate_pct": "Occupancy (%)",
                                "rental_revenue": "Revenue ($)",
                                "total_opex": "OpEx ($)",
                                "noi": "Monthly NOI ($)",
                            },
                            formats={
                                "occupancy_rate_pct": "{:.2f}%",
                                "rental_revenue": "${:,.0f}",
                                "total_opex": "${:,.0f}",
                                "noi": "${:,.0f}",
                            },
                        )
            with d2:
                _render_dataset_registry_card(
                    [
                        ("Market Monthly", mkt_res),
                        ("Property Monthly", pm_res),
                    ],
                    refresh_key="refresh_market_ops_data",
                    clear_fns=[load_market_monthly_dataset, load_property_monthly_dataset],
                )


# ---------------------------------------------------------------------------
# Persona 3: Asset Manager
# Gold tables: workspace.gold.gold_property_performance, workspace.gold.gold_property_monthly
# ---------------------------------------------------------------------------

def render_asset_manager(auth_ctx: AuthorizationContext) -> None:
    """Render Asset Manager dashboard using gold_property_performance & gold_property_monthly."""
    persona = auth_ctx.active_persona
    token = auth_ctx.identity.access_token
    scope = auth_ctx.identity.cache_key

    with st.spinner("Loading Asset Manager property intelligence from Gold layer..."):
        perf_res = load_property_performance_dataset(scope, _access_token=token)
        pm_res = load_property_monthly_dataset(scope, _access_token=token)

    perf_ok = _render_table_access_notice("Property Performance", perf_res, persona.group_name)
    if not perf_ok:
        if pm_res.get("error"):
            _render_table_access_notice("Property Monthly", pm_res, persona.group_name)
        return

    df = perf_res["df"]
    pm_df = pm_res["df"] if not pm_res.get("error") else pd.DataFrame()

    with st.container(border=True):
        f1, f2, f3, f4 = st.columns([2.2, 1.3, 1.3, 1.1])
        with f1:
            search_prop = st.text_input(
                "Search Property ID, Market, or Type",
                key="asset_mgr_search",
                placeholder="Search Property ID, e.g. PROP-001...",
                label_visibility="collapsed",
            )
        with f2:
            markets = ["All Markets"] + sorted(df["market_name"].dropna().unique().tolist())
            selected_market = st.selectbox("Market", markets, key="asset_mgr_market", label_visibility="collapsed")
        with f3:
            types = ["All Types"] + sorted(df["property_type"].dropna().unique().tolist())
            selected_type = st.selectbox("Type", types, key="asset_mgr_type", label_visibility="collapsed")
        with f4:
            bedrooms = ["All"] + sorted(df["bedrooms"].dropna().unique().tolist())
            selected_bedrooms = st.selectbox(
                "Bedrooms",
                bedrooms,
                key="asset_mgr_beds",
                label_visibility="collapsed",
                format_func=lambda x: (
                    "All Bedrooms"
                    if x == "All"
                    else f"{int(x)} BR" if float(x).is_integer() else str(x)
                ),
            )

    filtered = apply_property_filters(
        df=df,
        search_query=search_prop,
        selected_market=selected_market,
        selected_type=selected_type,
        selected_bedrooms=selected_bedrooms,
    )
    if filtered.empty:
        render_empty_state(
            "No Properties Match Selected Filters",
            "Adjust search text, market, property type, or bedroom count to inspect assets.",
            tone="warning",
        )
        return

    _render_metrics_strip(persona, f"{len(filtered):,} Properties")
    render_kpi_row(compute_property_kpis(filtered, total_portfolio_count=len(df)))

    low_occ_df = filtered[filtered["overall_occupancy_pct"] < LOW_OCCUPANCY_THRESHOLD_PCT]
    neg_noi_df = filtered[filtered["total_noi"] <= 0]
    top_prop = filtered.nlargest(1, "total_noi").iloc[0]

    _render_three_col_decision_brief(
        [
            {
                "tone_cls": "tone-orange",
                "icon": "📉",
                "title": f"{len(low_occ_df)} Low-Occupancy Assets",
                "desc": f"Properties below {LOW_OCCUPANCY_THRESHOLD_PCT:.0f}% occupancy threshold.",
                "pill": "Property Intelligence →",
                "href": "Property_Intelligence",
            },
            {
                "tone_cls": "tone-blue",
                "icon": "⚠️",
                "title": f"{len(neg_noi_df)} Non-Positive NOI Assets",
                "desc": (
                    f"Assets with cumulative NOI <= $0 requiring OpEx/rent audit."
                    if not neg_noi_df.empty
                    else f"Lowest NOI asset: {filtered.nsmallest(1, 'total_noi').iloc[0]['property_id']}."
                ),
                "pill": "Review Watchlist →",
                "href": "Property_Intelligence",
            },
            {
                "tone_cls": "tone-emerald",
                "icon": "🏆",
                "title": f"Top Asset: {top_prop['property_id']}",
                "desc": f"${top_prop['total_noi']:,.0f} total NOI in {top_prop['market_name']} ({top_prop['overall_occupancy_pct']:.1f}% occ).",
                "pill": "Inspect Asset →",
                "href": "Property_Intelligence",
            },
        ]
    )

    render_top_and_underperforming_properties(filtered)

    # Monthly rent & NOI trend across filtered cohort from gold_property_monthly
    if pm_res.get("error"):
        _render_table_access_notice("Property Monthly", pm_res, persona.group_name)
    elif not pm_df.empty:
        filtered_ids = set(filtered["property_id"].astype(str))
        pm_cohort = pm_df[pm_df["property_id"].astype(str).isin(filtered_ids)].copy()
        if not pm_cohort.empty:
            monthly_agg = (
                pm_cohort.groupby(["month", "month_year"], as_index=False)
                .agg(
                    rental_revenue=("rental_revenue", "sum"),
                    noi=("noi", "sum"),
                    avg_monthly_rent=("monthly_rent", "mean"),
                    occupied_days=("occupied_days", "sum"),
                    service_days=("service_days", "sum"),
                )
                .sort_values("month")
            )
            monthly_agg["weighted_occupancy_pct"] = (
                monthly_agg["occupied_days"]
                / monthly_agg["service_days"].replace(0, pd.NA)
                * 100.0
            ).fillna(0.0)

            render_section_header(
                title="Monthly Rent, Revenue & NOI Trajectory",
                subtitle="Cohort monthly asset dynamics from gold_property_monthly.",
                badge=f"{len(monthly_agg)} Months",
                badge_tone="success",
            )
            mc1, mc2 = st.columns(2)
            idx_m = monthly_agg.set_index("month_year")
            with mc1:
                with chart_card(
                    title="Cohort Monthly Revenue vs. NOI ($)",
                    subtitle="Aggregated monthly rental revenue and NOI for selected properties",
                ):
                    st.line_chart(
                        idx_m[["rental_revenue", "noi"]].rename(
                            columns={"rental_revenue": "Revenue ($)", "noi": "NOI ($)"}
                        )
                    )
            with mc2:
                with chart_card(
                    title="Average Monthly Scheduled Rent ($)",
                    subtitle="Mean scheduled monthly_rent across filtered properties",
                ):
                    st.line_chart(
                        idx_m[["avg_monthly_rent"]].rename(
                            columns={"avg_monthly_rent": "Avg Monthly Rent ($)"}
                        ),
                        color="#3478C8",
                    )

    render_property_drilldown_and_insights(
        filtered,
        monthly_df=pm_df if not pm_df.empty else None,
        key_prefix="asset_mgr_drill",
    )

    _render_dataset_registry_card(
        [
            ("Property Performance", perf_res),
            ("Property Monthly", pm_res),
        ],
        refresh_key="refresh_asset_mgr_data",
        clear_fns=[load_property_performance_dataset, load_property_monthly_dataset],
    )


# ---------------------------------------------------------------------------
# Persona 4: Maintenance & CapEx
# Gold tables: workspace.gold.gold_maintenance_summary, workspace.gold.gold_capex_summary
# ---------------------------------------------------------------------------

def render_maintenance_capex(auth_ctx: AuthorizationContext) -> None:
    """Render Maintenance & CapEx dashboard using gold_maintenance_summary & gold_capex_summary."""
    persona = auth_ctx.active_persona
    token = auth_ctx.identity.access_token
    scope = auth_ctx.identity.cache_key

    with st.spinner("Loading Maintenance & CapEx intelligence from Gold layer..."):
        maint_res = load_maintenance_summary_dataset(scope, _access_token=token)
        capex_res = load_capex_summary_dataset(scope, _access_token=token)

    maint_ok = _render_table_access_notice("Maintenance Summary", maint_res, persona.group_name)
    capex_ok = _render_table_access_notice("CapEx Summary", capex_res, persona.group_name)
    if not maint_ok and not capex_ok:
        return

    maint_df = maint_res["df"] if maint_ok else pd.DataFrame()
    capex_df = capex_res["df"] if capex_ok else pd.DataFrame()

    all_markets = sorted(
        set(maint_df["market_name"].dropna().tolist() if not maint_df.empty else [])
        | set(capex_df["market_name"].dropna().tolist() if not capex_df.empty else [])
    )

    with st.container(border=True):
        f1, f2 = st.columns([1.6, 1.4])
        with f1:
            search_prop = st.text_input(
                "Search Property ID",
                key="maint_capex_search",
                placeholder="Search Property ID, e.g. PROP-010...",
                label_visibility="collapsed",
            )
        with f2:
            selected_market = st.selectbox(
                "Market Filter",
                ["All Markets"] + all_markets,
                key="maint_capex_market",
                label_visibility="collapsed",
            )

    filtered_maint = maint_df.copy()
    if not filtered_maint.empty:
        if selected_market != "All Markets":
            filtered_maint = filtered_maint[filtered_maint["market_name"] == selected_market]
        if search_prop.strip():
            filtered_maint = filtered_maint[
                filtered_maint["property_id"].astype(str).str.contains(search_prop.strip(), case=False, regex=False)
            ]

    filtered_capex = pd.DataFrame()
    if not capex_df.empty:
        filtered_capex = apply_capex_filters(
            capex_df,
            search_prop=search_prop,
            selected_market=selected_market,
            selected_category="All Categories",
        )

    maint_summary = (
        compute_maintenance_summary(filtered_maint)
        if not filtered_maint.empty
        else {
            "total_properties": 0,
            "total_work_orders": 0,
            "total_cost": 0.0,
            "open_orders": 0,
            "in_progress_orders": 0,
            "completed_orders": 0,
            "cancelled_orders": 0,
            "active_backlog": 0,
            "avg_cost": 0.0,
            "weighted_completion_days": 0.0,
            "completion_rate_pct": 0.0,
        }
    )
    capex_summary = (
        compute_capex_summary(filtered_capex)
        if not filtered_capex.empty
        else {"total_investment": 0.0, "total_count": 0, "weighted_avg": 0.0, "unique_props": 0}
    )

    _render_metrics_strip(persona, selected_market)
    combined_cards = [
        {
            "label": "Total Work Orders",
            "value": f"{maint_summary['total_work_orders']:,}",
            "delta": f"{maint_summary['completed_orders']:,} completed",
            "delta_tone": "success",
            "caption": f"{maint_summary['completion_rate_pct']:.1f}% resolution rate",
            "icon": "🔧",
        },
        {
            "label": "Pending Backlog",
            "value": f"{maint_summary['active_backlog']:,}",
            "delta": f"{maint_summary['open_orders']:,} open · {maint_summary['in_progress_orders']:,} active",
            "delta_tone": "warning" if maint_summary["active_backlog"] > 0 else "success",
            "caption": "Open + In-Progress orders",
            "icon": "⏱️",
        },
        {
            "label": "Avg Completion Days",
            "value": f"{maint_summary['weighted_completion_days']:.1f}d",
            "delta": "Completed Only",
            "delta_tone": "success" if maint_summary["weighted_completion_days"] <= 7 else "warning",
            "caption": "Weighted by completed orders",
            "icon": "📅",
        },
        {
            "label": "CapEx Invested",
            "value": f"${capex_summary['total_investment']:,.0f}",
            "delta": f"{capex_summary['total_count']:,} projects",
            "delta_tone": "info",
            "caption": "Separate from OpEx & Maint",
            "icon": "🏗️",
        },
    ]
    render_kpi_row(combined_cards)

    _render_three_col_decision_brief(
        [
            {
                "tone_cls": "tone-orange",
                "icon": "🔧",
                "title": f"{maint_summary['active_backlog']:,} Pending Work Orders",
                "desc": f"{maint_summary['open_orders']:,} open + {maint_summary['in_progress_orders']:,} in-progress across {maint_summary['total_properties']:,} assets.",
                "pill": "Maintenance Queue →",
                "href": "Maintenance_Intelligence",
            },
            {
                "tone_cls": "tone-blue",
                "icon": "⏱️",
                "title": f"Completion SLA: {maint_summary['weighted_completion_days']:.1f} Days",
                "desc": f"Total maintenance repair spend: ${maint_summary['total_cost']:,.0f} (separate from OpEx).",
                "pill": "Inspect SLA →",
                "href": "Maintenance_Intelligence",
            },
            {
                "tone_cls": "tone-emerald",
                "icon": "🏗️",
                "title": f"CapEx: ${capex_summary['total_investment']:,.0f}",
                "desc": f"Across {capex_summary['total_count']:,} capital investments on {capex_summary['unique_props']:,} properties.",
                "pill": "Investment & CapEx →",
                "href": "Investment_CapEx",
            },
        ]
    )

    if not filtered_maint.empty:
        render_section_header(
            title="Maintenance Attention & Work-Order Performance",
            subtitle="Backlog triage, repair expenditure, and SLA resolution across properties.",
            badge=f"{len(filtered_maint):,} Properties",
            badge_tone="warning" if maint_summary["active_backlog"] > 0 else "success",
        )
        m_c1, m_c2 = st.columns(2)
        with m_c1:
            with chart_card(
                title="Maintenance Spend by Market ($)",
                subtitle="Cumulative repair expenditure (separate from OpEx)",
            ):
                st.bar_chart(
                    filtered_maint.groupby("market_name")["total_maintenance_cost"]
                    .sum()
                    .sort_values(ascending=False),
                    color="#0F9D83",
                )
        with m_c2:
            with chart_card(
                title="Active Backlog by Market",
                subtitle="Open + in-progress work orders awaiting completion",
            ):
                st.bar_chart(
                    filtered_maint.groupby("market_name")["active_backlog"]
                    .sum()
                    .sort_values(ascending=False),
                    color="#3478C8",
                )

        attention_props = filtered_maint.sort_values(
            ["active_backlog", "total_maintenance_cost"], ascending=[False, False]
        ).head(15)
        with chart_card(
            title="Properties Requiring Maintenance Attention",
            subtitle="Top 15 properties ranked by active work-order backlog and maintenance spend",
        ):
            render_formatted_table(
                attention_props,
                column_labels={
                    "property_id": "Property ID",
                    "market_name": "Market",
                    "total_work_orders": "Total WOs",
                    "open_work_orders": "Open",
                    "in_progress_work_orders": "In Progress",
                    "completed_work_orders": "Completed",
                    "avg_completion_days": "Avg Days",
                    "total_maintenance_cost": "Maint Spend ($)",
                },
                formats={
                    "avg_completion_days": "{:.1f}",
                    "total_maintenance_cost": "${:,.0f}",
                },
            )

    if not filtered_capex.empty:
        render_section_header(
            title="Capital Expenditure (CapEx) Trends & Breakdown",
            subtitle="Capital project authorizations tracked strictly separate from OpEx and maintenance.",
            badge=f"${capex_summary['total_investment']:,.0f}",
            badge_tone="info",
        )
        cx1, cx2 = st.columns(2)
        with cx1:
            with chart_card(
                title="CapEx Trend by Month ($)",
                subtitle="Monthly capital investment deployment",
            ):
                trend_c = (
                    filtered_capex.groupby("capex_month", as_index=False)["total_capex_amount"]
                    .sum()
                    .sort_values("capex_month")
                    .set_index("capex_month")
                )
                st.line_chart(trend_c["total_capex_amount"], color="#0F9D83")
        with cx2:
            with chart_card(
                title="CapEx by Improvement Category ($)",
                subtitle="Capital allocation across asset upgrade categories",
            ):
                st.bar_chart(
                    filtered_capex.groupby("category")["total_capex_amount"]
                    .sum()
                    .sort_values(ascending=False),
                    color="#3478C8",
                )

    _render_dataset_registry_card(
        [
            ("Maintenance Summary", maint_res),
            ("CapEx Summary", capex_res),
        ],
        refresh_key="refresh_maint_capex_data",
        clear_fns=[load_maintenance_summary_dataset, load_capex_summary_dataset],
    )


PERSONA_RENDERERS = {
    "portfolio_exec": render_portfolio_executive,
    "market_ops": render_market_operations,
    "asset_manager": render_asset_manager,
    "maintenance_capex": render_maintenance_capex,
}


def render_persona_dashboard(auth_ctx: AuthorizationContext) -> None:
    """Dispatch server-validated active_persona to its isolated dashboard view."""
    if not auth_ctx.is_authorized or auth_ctx.active_persona is None:
        return
    renderer = PERSONA_RENDERERS.get(auth_ctx.active_persona.key)
    if renderer is None:
        render_empty_state(
            "Unsupported Persona Configuration",
            "No dashboard renderer is registered for the selected role.",
            tone="danger",
        )
        return
    renderer(auth_ctx)
