"""Persona-isolated OBO data loaders, shared KPI helpers, and 4 dashboard views."""

from datetime import datetime, timezone
import hashlib
import html
from typing import Any, Collection, Dict, List, Optional, Tuple

import pandas as pd
import altair as alt
import streamlit as st

from utils import approval_store, notifications
from utils.authorization import AuthorizationContext, PERSONA_BY_KEY, PersonaSpec
from utils.database import (
    coerce_numeric,
    get_table_freshness,
    is_permission_denied_error,
    query_table,
    resolve_table_name,
    sanitize_sql_error,
)
from utils.genie import is_genie_configured
from utils.monitoring import record_event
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
from utils.theme import CHART_COLORS

LOW_OCCUPANCY_THRESHOLD_PCT = 85.0
PORTFOLIO_NOI_MARGIN_THRESHOLD_PCT = 70.0
MAINT_SLA_DAYS_THRESHOLD = 7.0
COST_P90_QUANTILE = 0.9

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


def _validate_cache_scope_key(cache_scope_key: str) -> str:
    """Ensure cached persona dataset keys are explicitly user/token scoped."""
    cleaned = (cache_scope_key or "").strip()
    if not cleaned:
        raise ValueError("User cache_scope_key is required for persona dataset caching.")
    return cleaned


def _safe_load_table(
    table_name: str,
    columns: List[str],
    limit: int,
    access_token: Optional[str],
    require_obo: bool = True,
) -> Dict[str, Any]:
    """Load an authorized Gold table via OBO token, capturing UC/SQL errors cleanly."""
    cleaned_token = (access_token or "").strip()
    if require_obo and not cleaned_token:
        record_event(
            category="authz",
            target=str(table_name).split(".")[-1],
            status="error",
            duration_ms=0.0,
            detail="missing_obo_token",
        )
        return {
            "table_name": table_name,
            "df": pd.DataFrame(),
            "freshness": {"status": "unavailable", "table": table_name},
            "error": (
                "User OBO access token is required to query persona Gold tables. "
                "Service Principal fallback is disabled."
            ),
            "permission_denied": False,
        }

    token_arg: Optional[str] = cleaned_token or None
    try:
        try:
            df = query_table(
                table_name,
                limit=limit,
                columns=columns,
                access_token=token_arg,
                require_obo=require_obo,
            )
        except TypeError:
            if require_obo and not token_arg:
                raise
            df = query_table(
                table_name,
                limit=limit,
                columns=columns,
                access_token=token_arg,
            )

        try:
            freshness = get_table_freshness(
                table_name,
                access_token=token_arg,
                require_obo=require_obo,
            )
        except TypeError:
            if require_obo and not token_arg:
                raise
            freshness = get_table_freshness(table_name, access_token=token_arg)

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
    _validate_cache_scope_key(cache_scope_key)
    table_name = resolve_table_name(
        "PORTFOLIO_KPIS_TABLE", "workspace.gold.gold_portfolio_kpis"
    )
    res = _safe_load_table(
        table_name,
        columns=PORTFOLIO_KPI_COLS,
        limit=1000,
        access_token=_access_token,
        require_obo=True,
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
    _validate_cache_scope_key(cache_scope_key)
    table_name = resolve_table_name(
        "MARKET_MONTHLY_TABLE", "workspace.gold.gold_market_monthly"
    )
    res = _safe_load_table(
        table_name,
        columns=MARKET_MONTHLY_COLS,
        limit=2000,
        access_token=_access_token,
        require_obo=True,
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
    _validate_cache_scope_key(cache_scope_key)
    table_name = resolve_table_name(
        "PROPERTY_PERFORMANCE_TABLE", "workspace.gold.gold_property_performance"
    )
    res = _safe_load_table(
        table_name,
        columns=PROPERTY_PERF_COLS,
        limit=2000,
        access_token=_access_token,
        require_obo=True,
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
    _validate_cache_scope_key(cache_scope_key)
    table_name = resolve_table_name(
        "PROPERTY_MONTHLY_TABLE", "workspace.gold.gold_property_monthly"
    )
    res = _safe_load_table(
        table_name,
        columns=PROPERTY_MONTHLY_COLS,
        limit=10000,
        access_token=_access_token,
        require_obo=True,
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
    _validate_cache_scope_key(cache_scope_key)
    table_name = resolve_table_name(
        "MAINTENANCE_TABLE", "workspace.gold.gold_maintenance_summary"
    )
    res = _safe_load_table(
        table_name,
        columns=MAINTENANCE_COLS,
        limit=2000,
        access_token=_access_token,
        require_obo=True,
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
    _validate_cache_scope_key(cache_scope_key)
    table_name = resolve_table_name(
        "CAPEX_TABLE", "workspace.gold.gold_capex_summary"
    )
    res = _safe_load_table(
        table_name,
        columns=CAPEX_COLS,
        limit=50000,
        access_token=_access_token,
        require_obo=True,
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
# Pure In-Memory Persona-Scoped Decision Queue Builders
# ---------------------------------------------------------------------------

def _coerce_numeric_na(df: pd.DataFrame, columns: Collection[str]) -> pd.DataFrame:
    """Convert numeric columns without turning missing or invalid values into zero."""
    cleaned = df.copy()
    for col in columns:
        if col in cleaned.columns:
            cleaned[col] = pd.to_numeric(cleaned[col], errors="coerce")
    return cleaned


def _has_required_cols(
    df: Optional[pd.DataFrame], required_cols: Collection[str]
) -> bool:
    """Return True when df is a non-empty DataFrame containing all required columns."""
    return (
        isinstance(df, pd.DataFrame)
        and not df.empty
        and all(col in df.columns for col in required_cols)
    )


def _select_supporting_cols(
    df: pd.DataFrame, desired_cols: List[str], max_rows: int = 25
) -> pd.DataFrame:
    """Project only permitted, existing supporting columns and bound row count."""
    cols = [col for col in desired_cols if col in df.columns]
    if not cols:
        return pd.DataFrame()
    return df[cols].head(max_rows).reset_index(drop=True)


def _resolve_decision_page_link(
    persona_key: str,
    preferred_path: str,
    preferred_label: str,
    allowed_pages: Optional[Collection[str]] = None,
) -> Tuple[Optional[str], str]:
    """Validate target drilldown path strictly against the persona's allowed_pages."""
    persona_spec = PERSONA_BY_KEY.get(persona_key)
    allowed = (
        set(allowed_pages)
        if allowed_pages is not None
        else set(persona_spec.allowed_pages if persona_spec else ())
    )
    if preferred_path in allowed:
        return preferred_path, preferred_label
    if "pages/07_AI_Business_Assistant.py" in allowed:
        return "pages/07_AI_Business_Assistant.py", "Open AI Assistant"
    if "app.py" in allowed:
        return "app.py", "Executive Overview"
    return None, ""


def _make_decision_item(
    persona_key: str,
    *,
    item_id: str,
    title: str,
    short_sub: str,
    owner: str,
    badge_1: str,
    badge_2: str,
    tone: str,
    summary: str,
    impact: str,
    threshold: str,
    guardrail: str,
    genie_prompt: str,
    page_path: str,
    page_label: str,
    supporting_df: pd.DataFrame,
    supporting_cols: List[str],
    is_actionable: bool = True,
    allowed_pages: Optional[Collection[str]] = None,
) -> Dict[str, Any]:
    """Construct a schema-complete, page-validated decision queue item."""
    safe_path, safe_label = _resolve_decision_page_link(
        persona_key, page_path, page_label, allowed_pages=allowed_pages
    )
    return {
        "id": item_id,
        "title": title,
        "short_sub": short_sub,
        "owner": owner,
        "badge_1": badge_1,
        "badge_2": badge_2,
        "tone": tone,
        "summary": summary,
        "impact": impact,
        "threshold": threshold,
        "guardrail": guardrail,
        "genie_prompt": genie_prompt,
        "page_path": safe_path,
        "page_label": safe_label,
        "df": _select_supporting_cols(supporting_df, supporting_cols),
        "is_actionable": bool(is_actionable),
    }


def count_actionable_decisions(
    decision_items: Optional[List[Dict[str, Any]]],
) -> int:
    """Count only actionable threshold-breach decision items, excluding watchlists."""
    return sum(1 for item in (decision_items or []) if bool(item.get("is_actionable", False)))


def _latest_month_slice(df: pd.DataFrame, date_col: str = "month") -> pd.DataFrame:
    """Extract the latest reporting month slice without dropping valid single-month cohorts."""
    if not isinstance(df, pd.DataFrame) or df.empty or date_col not in df.columns:
        return df.copy() if isinstance(df, pd.DataFrame) else pd.DataFrame()
    parsed = pd.to_datetime(df[date_col], errors="coerce")
    if parsed.notna().any():
        max_dt = parsed.max()
        return df[parsed == max_dt].copy()
    non_null = df[date_col].dropna()
    if non_null.empty:
        return pd.DataFrame()
    return df[df[date_col] == non_null.max()].copy()


def _compute_p90_slice(
    df: pd.DataFrame,
    value_col: str,
    positive_only: bool = True,
    require_dispersion: bool = False,
) -> Tuple[pd.DataFrame, Optional[float]]:
    """Compute quantile(0.9) slice cleanly while ignoring null/invalid metrics."""
    if value_col not in df.columns:
        return pd.DataFrame(), None
    valid_mask = df[value_col].notna()
    if positive_only:
        valid_mask = valid_mask & (df[value_col] > 0)
    valid = df[valid_mask]
    if valid.empty:
        return pd.DataFrame(), None
    if require_dispersion and (len(valid) < 2 or valid[value_col].nunique() < 2):
        return pd.DataFrame(), None
    threshold_val = float(valid[value_col].quantile(COST_P90_QUANTILE))
    flagged = valid[valid[value_col] >= threshold_val].sort_values(
        value_col, ascending=False
    )
    return flagged.copy(), threshold_val


def _prepare_market_decision_df(market_df: pd.DataFrame) -> pd.DataFrame:
    """Normalize gold_market_monthly numeric columns and ratios without zero-filling nulls."""
    work = _coerce_numeric_na(
        market_df,
        [
            "property_count",
            "total_occupied_days",
            "total_service_days",
            "total_rental_revenue",
            "total_noi",
            "total_opex",
            "net_operating_revenue",
            "occupancy_pct",
            "opex_ratio_pct",
            "expense_ratio_pct",
            "noi_margin_pct",
        ],
    )
    if "occupancy_pct" not in work.columns and {
        "total_occupied_days",
        "total_service_days",
    }.issubset(work.columns):
        denom = work["total_service_days"].where(work["total_service_days"] > 0)
        work["occupancy_pct"] = work["total_occupied_days"] / denom * 100.0
    if "opex_ratio_pct" not in work.columns and {
        "total_opex",
        "total_rental_revenue",
    }.issubset(work.columns):
        rev_denom = work["total_rental_revenue"].where(work["total_rental_revenue"] > 0)
        work["opex_ratio_pct"] = work["total_opex"] / rev_denom * 100.0
    if "expense_ratio_pct" not in work.columns:
        if {"total_opex", "net_operating_revenue"}.issubset(work.columns):
            net_denom = work["net_operating_revenue"].where(
                work["net_operating_revenue"] > 0
            )
            work["expense_ratio_pct"] = work["total_opex"] / net_denom * 100.0
        elif "opex_ratio_pct" in work.columns:
            work["expense_ratio_pct"] = work["opex_ratio_pct"]
    return work


def build_portfolio_exec_decisions(
    portfolio_df: Optional[pd.DataFrame] = None,
    market_df: Optional[pd.DataFrame] = None,
    allowed_pages: Optional[Collection[str]] = None,
) -> List[Dict[str, Any]]:
    """Build Portfolio Executive decision queues strictly from gold_portfolio_kpis and gold_market_monthly."""
    items: List[Dict[str, Any]] = []
    persona_key = "portfolio_exec"

    port_work = pd.DataFrame()
    portfolio_occ: Optional[float] = None
    if _has_required_cols(
        portfolio_df, ["month_year", "total_rental_revenue", "total_noi"]
    ):
        port_work = sort_portfolio_months(portfolio_df)
        port_work = _coerce_numeric_na(
            port_work,
            [
                "total_properties",
                "total_occupied_days",
                "total_service_days",
                "total_rental_revenue",
                "total_noi",
                "occupancy_pct",
                "noi_margin_pct",
            ],
        )
        if "occupancy_pct" not in port_work.columns and {
            "total_occupied_days",
            "total_service_days",
        }.issubset(port_work.columns):
            svc_denom = port_work["total_service_days"].where(
                port_work["total_service_days"] > 0
            )
            port_work["occupancy_pct"] = (
                port_work["total_occupied_days"] / svc_denom * 100.0
            )
        if "noi_margin_pct" not in port_work.columns:
            rev_denom = port_work["total_rental_revenue"].where(
                port_work["total_rental_revenue"] > 0
            )
            port_work["noi_margin_pct"] = port_work["total_noi"] / rev_denom * 100.0
        valid_occ = port_work["occupancy_pct"].dropna() if "occupancy_pct" in port_work.columns else pd.Series(dtype=float)
        if not valid_occ.empty:
            portfolio_occ = float(valid_occ.iloc[-1])

    latest_markets = pd.DataFrame()
    if _has_required_cols(market_df, ["market_name", "total_noi"]):
        mkt_work = _prepare_market_decision_df(market_df)
        latest_markets = _latest_month_slice(mkt_work, "month")

    # 1. Market Risk & Target Dispersion (gold_market_monthly)
    if not latest_markets.empty:
        occ_target = portfolio_occ
        if occ_target is None and "occupancy_pct" in latest_markets.columns:
            occ_mean = latest_markets["occupancy_pct"].mean(skipna=True)
            occ_target = float(occ_mean) if pd.notna(occ_mean) else None
        avg_exp = (
            float(latest_markets["expense_ratio_pct"].mean(skipna=True))
            if "expense_ratio_pct" in latest_markets.columns
            and latest_markets["expense_ratio_pct"].notna().any()
            else None
        )

        reasons_list: List[str] = []
        for _, row in latest_markets.iterrows():
            row_reasons = []
            occ_val = row.get("occupancy_pct")
            exp_val = row.get("expense_ratio_pct")
            noi_val = row.get("total_noi")
            if occ_target is not None and pd.notna(occ_val) and float(occ_val) < occ_target:
                row_reasons.append("Below portfolio occupancy")
            if avg_exp is not None and pd.notna(exp_val) and float(exp_val) > avg_exp:
                row_reasons.append("Above avg expense ratio")
            if pd.notna(noi_val) and float(noi_val) <= 0:
                row_reasons.append("Non-positive NOI")
            reasons_list.append(", ".join(row_reasons))

        flagged_mkts = latest_markets.copy()
        flagged_mkts["attention_driver"] = reasons_list
        att_mkts = flagged_mkts[flagged_mkts["attention_driver"] != ""].sort_values(
            "total_noi", ascending=True
        )
        if not att_mkts.empty:
            names = ", ".join(att_mkts["market_name"].astype(str).tolist())
            has_neg_noi = bool(att_mkts["total_noi"].dropna().le(0).any())
            prop_impact = (
                f"{int(att_mkts['property_count'].dropna().sum()):,} market properties"
                if "property_count" in att_mkts.columns and att_mkts["property_count"].notna().any()
                else f"{len(att_mkts)} markets flagged"
            )
            occ_txt = f"{occ_target:.2f}%" if occ_target is not None else "cohort avg"
            items.append(
                _make_decision_item(
                    persona_key,
                    item_id="mkt_attention",
                    title=f"Review {len(att_mkts)} markets trailing portfolio targets",
                    short_sub=names,
                    owner="Portfolio Exec · Regional Strategy",
                    badge_1="Gold Triggered",
                    badge_2="Margin & Occupancy" if has_neg_noi else "Market Risk",
                    tone="danger" if has_neg_noi else "warning",
                    summary=(
                        f"{names} trailed portfolio occupancy ({occ_txt}), exceeded cohort expense ratio, "
                        "or posted non-positive NOI."
                    ),
                    impact=prop_impact,
                    threshold=f"< {occ_txt} occ / > avg OpEx / NOI <= $0",
                    guardrail="Rebalance market pricing & operating cost budgets",
                    genie_prompt="Which markets are contributing the highest NOI and what are the biggest portfolio risks?",
                    page_path="pages/03_Market_Intelligence.py",
                    page_label="Open Market Intelligence",
                    supporting_df=att_mkts,
                    supporting_cols=[
                        "market_name",
                        "region",
                        "property_count",
                        "occupancy_pct",
                        "total_rental_revenue",
                        "total_noi",
                        "expense_ratio_pct",
                        "attention_driver",
                    ],
                    allowed_pages=allowed_pages,
                )
            )

    # 2. Portfolio NOI Margin / MoM Variance (gold_portfolio_kpis)
    if not port_work.empty:
        valid_port = port_work[
            port_work["total_rental_revenue"].notna() & port_work["total_noi"].notna()
        ]
        if not valid_port.empty:
            latest = valid_port.iloc[-1]
            prev = valid_port.iloc[-2] if len(valid_port) >= 2 else None
            latest_rev = float(latest["total_rental_revenue"])
            latest_noi = float(latest["total_noi"])
            noi_margin = latest.get("noi_margin_pct")
            noi_delta = (
                pct_change(latest_noi, float(prev["total_noi"]))
                if prev is not None and pd.notna(prev["total_noi"])
                else None
            )
            low_margin = (
                pd.notna(noi_margin) and float(noi_margin) < PORTFOLIO_NOI_MARGIN_THRESHOLD_PCT
            )
            declining_noi = noi_delta is not None and noi_delta < 0
            non_pos_noi = latest_noi <= 0
            margin_str = f"{float(noi_margin):.1f}%" if pd.notna(noi_margin) else "N/A"
            delta_str = f"{noi_delta:+.1f}% MoM" if noi_delta is not None else "Latest month"

            triggered = non_pos_noi or low_margin or declining_noi
            items.append(
                _make_decision_item(
                    persona_key,
                    item_id="port_margin_watch",
                    title=(
                        f"Address portfolio NOI margin compression ({margin_str})"
                        if triggered
                        else f"Monitor portfolio NOI margin trajectory ({margin_str})"
                    ),
                    short_sub=f"{latest['month_year']} · {delta_str}",
                    owner="Portfolio Exec · Finance",
                    badge_1="Gold Triggered" if triggered else "Watchlist",
                    badge_2="Margin Action" if triggered else "Within Policy",
                    tone="danger" if non_pos_noi else ("warning" if triggered else "info"),
                    summary=(
                        f"Portfolio NOI was ${latest_noi:,.0f} on ${latest_rev:,.0f} revenue "
                        f"({margin_str} margin, {delta_str})."
                    ),
                    impact=f"${latest_noi:,.0f} latest NOI",
                    threshold=f"Margin >= {PORTFOLIO_NOI_MARGIN_THRESHOLD_PCT:.0f}% & NOI MoM >= 0%",
                    guardrail="Audit portfolio revenue growth vs. OpEx escalation",
                    genie_prompt="12-month revenue & NOI trend?",
                    page_path="pages/06_Performance_Analytics.py",
                    page_label="Open Performance Analytics",
                    supporting_df=valid_port.tail(12).iloc[::-1],
                    supporting_cols=[
                        "month_year",
                        "total_properties",
                        "occupancy_pct",
                        "total_rental_revenue",
                        "total_noi",
                        "noi_margin_pct",
                    ],
                    is_actionable=bool(triggered),
                    allowed_pages=allowed_pages,
                )
            )

    # 3. High OpEx Ratio Markets (gold_market_monthly)
    if (
        not latest_markets.empty
        and "expense_ratio_pct" in latest_markets.columns
        and latest_markets["expense_ratio_pct"].notna().any()
    ):
        valid_exp = latest_markets[latest_markets["expense_ratio_pct"].notna()].copy()
        avg_exp_ratio = float(valid_exp["expense_ratio_pct"].mean())
        if valid_exp["expense_ratio_pct"].nunique() > 1:
            high_opex_mkts = valid_exp[
                valid_exp["expense_ratio_pct"] > avg_exp_ratio
            ].sort_values("expense_ratio_pct", ascending=False)
            if not high_opex_mkts.empty:
                lead = high_opex_mkts.iloc[0]
                opex_sum = (
                    float(high_opex_mkts["total_opex"].dropna().sum())
                    if "total_opex" in high_opex_mkts.columns
                    and high_opex_mkts["total_opex"].notna().any()
                    else 0.0
                )
                items.append(
                    _make_decision_item(
                        persona_key,
                        item_id="mkt_opex_pressure",
                        title=f"Contain OpEx ratio across {len(high_opex_mkts)} above-average markets",
                        short_sub=f"Highest: {lead['market_name']} ({float(lead['expense_ratio_pct']):.1f}%)",
                        owner="Portfolio Exec · Cost Governance",
                        badge_1="Gold Triggered",
                        badge_2="OpEx Pressure",
                        tone="warning",
                        summary=(
                            f"{len(high_opex_mkts)} markets exceeded the {avg_exp_ratio:.1f}% cohort average expense ratio, "
                            f"led by {lead['market_name']} at {float(lead['expense_ratio_pct']):.1f}%."
                        ),
                        impact=f"${opex_sum:,.0f} flagged OpEx" if opex_sum > 0 else f"{len(high_opex_mkts)} high-OpEx markets",
                        threshold=f"> {avg_exp_ratio:.1f}% cohort avg OpEx ratio",
                        guardrail="Review controllable property tax, insurance & OpEx drivers",
                        genie_prompt="Compare NOI and operating expense ratio across markets.",
                        page_path="pages/03_Market_Intelligence.py",
                        page_label="Inspect Market Costs",
                        supporting_df=high_opex_mkts,
                        supporting_cols=[
                            "market_name",
                            "region",
                            "property_count",
                            "total_rental_revenue",
                            "total_opex",
                            "total_noi",
                            "expense_ratio_pct",
                        ],
                        allowed_pages=allowed_pages,
                    )
                )

    return items


def build_market_ops_decisions(
    market_df: Optional[pd.DataFrame] = None,
    property_monthly_df: Optional[pd.DataFrame] = None,
    period_label: Optional[str] = None,
    scope_label: Optional[str] = None,
    allowed_pages: Optional[Collection[str]] = None,
) -> List[Dict[str, Any]]:
    """Build Market Operations decision queues strictly from gold_market_monthly and gold_property_monthly."""
    items: List[Dict[str, Any]] = []
    persona_key = "market_ops"
    scope_desc = scope_label or "selected markets"
    period_desc = period_label or "latest reporting month"

    # 1. Underperforming Markets (gold_market_monthly)
    if _has_required_cols(market_df, ["market_name", "total_noi"]):
        mkt_work = _prepare_market_decision_df(market_df)
        mkt_slice = _latest_month_slice(mkt_work, "month")
        valid_occ = mkt_slice["occupancy_pct"].dropna() if "occupancy_pct" in mkt_slice.columns else pd.Series(dtype=float)
        valid_opex = mkt_slice["opex_ratio_pct"].dropna() if "opex_ratio_pct" in mkt_slice.columns else pd.Series(dtype=float)
        avg_occ = float(valid_occ.mean()) if not valid_occ.empty else None
        avg_opex = float(valid_opex.mean()) if not valid_opex.empty else None

        mask = pd.Series(False, index=mkt_slice.index)
        if avg_occ is not None and mkt_slice["occupancy_pct"].notna().any():
            if len(valid_occ) > 1 and valid_occ.nunique() > 1:
                mask = mask | (mkt_slice["occupancy_pct"] < avg_occ)
            mask = mask | (mkt_slice["occupancy_pct"] < LOW_OCCUPANCY_THRESHOLD_PCT)
        if avg_opex is not None and len(valid_opex) > 1 and valid_opex.nunique() > 1:
            mask = mask | (mkt_slice["opex_ratio_pct"] > avg_opex)
        mask = mask | (mkt_slice["total_noi"].notna() & (mkt_slice["total_noi"] <= 0))

        under_mkts = mkt_slice[mask].sort_values("total_noi", ascending=True)
        if not under_mkts.empty:
            names = ", ".join(under_mkts["market_name"].astype(str).tolist())
            prop_sum = (
                int(under_mkts["property_count"].dropna().sum())
                if "property_count" in under_mkts.columns and under_mkts["property_count"].notna().any()
                else 0
            )
            occ_ref = f"{avg_occ:.2f}%" if avg_occ is not None else f"{LOW_OCCUPANCY_THRESHOLD_PCT:.0f}%"
            items.append(
                _make_decision_item(
                    persona_key,
                    item_id="mkt_ops_underperform",
                    title=f"Stabilize {len(under_mkts)} underperforming market(s) in {period_desc}",
                    short_sub=names,
                    owner="Market Ops · Regional Leads",
                    badge_1="Gold Triggered",
                    badge_2="Market Benchmark",
                    tone="warning",
                    summary=(
                        f"{names} trailed regional benchmarks (avg occupancy {occ_ref}) or exceeded "
                        f"cohort OpEx ratio in {period_desc}."
                    ),
                    impact=f"{prop_sum:,} market properties" if prop_sum > 0 else f"{len(under_mkts)} markets",
                    threshold=f"< {occ_ref} occ / > avg OpEx / < 85%",
                    guardrail="Deploy targeted leasing push & regional OpEx review",
                    genie_prompt="Which market needs operational attention and why?",
                    page_path="pages/03_Market_Intelligence.py",
                    page_label="Open Market Intelligence",
                    supporting_df=under_mkts,
                    supporting_cols=[
                        "market_name",
                        "region",
                        "property_count",
                        "occupancy_pct",
                        "total_rental_revenue",
                        "total_opex",
                        "total_noi",
                        "opex_ratio_pct",
                    ],
                    allowed_pages=allowed_pages,
                )
            )

    # Prepare gold_property_monthly slice (if authorized/available)
    pm_slice = pd.DataFrame()
    if _has_required_cols(property_monthly_df, ["property_id", "market_name"]):
        pm_work = _coerce_numeric_na(
            property_monthly_df,
            [
                "occupancy_rate_pct",
                "operating_expense_ratio_pct",
                "rental_revenue",
                "total_opex",
                "noi",
                "noi_margin_pct",
            ],
        )
        pm_slice = _latest_month_slice(pm_work, "month")
        if "operating_expense_ratio_pct" not in pm_slice.columns and {
            "total_opex",
            "rental_revenue",
        }.issubset(pm_slice.columns):
            rev_denom = pm_slice["rental_revenue"].where(pm_slice["rental_revenue"] > 0)
            pm_slice["operating_expense_ratio_pct"] = pm_slice["total_opex"] / rev_denom * 100.0

    # 2. Properties Dragging Market Performance (gold_property_monthly)
    if not pm_slice.empty:
        drag_mask = pd.Series(False, index=pm_slice.index)
        if "occupancy_rate_pct" in pm_slice.columns:
            drag_mask = drag_mask | (
                pm_slice["occupancy_rate_pct"].notna()
                & (pm_slice["occupancy_rate_pct"] < LOW_OCCUPANCY_THRESHOLD_PCT)
            )
        if "noi" in pm_slice.columns:
            drag_mask = drag_mask | (pm_slice["noi"].notna() & (pm_slice["noi"] <= 0))

        sort_cols = [c for c in ("occupancy_rate_pct", "noi") if c in pm_slice.columns]
        under_props = (
            pm_slice[drag_mask].sort_values(sort_cols, ascending=True)
            if sort_cols
            else pm_slice[drag_mask]
        )
        if not under_props.empty:
            top_drag = under_props.iloc[0]
            noi_sum = (
                float(under_props["noi"].dropna().sum())
                if "noi" in under_props.columns and under_props["noi"].notna().any()
                else 0.0
            )
            items.append(
                _make_decision_item(
                    persona_key,
                    item_id="mkt_prop_drag",
                    title=f"Remediate {len(under_props)} properties dragging {scope_desc}",
                    short_sub=f"Lowest: {top_drag['property_id']} ({top_drag['market_name']})",
                    owner="Market Ops · Field Leasing",
                    badge_1="Gold Triggered",
                    badge_2="Vacancy / NOI Drag",
                    tone="warning",
                    summary=(
                        f"{len(under_props)} monthly property records in {scope_desc} posted occupancy below "
                        f"{LOW_OCCUPANCY_THRESHOLD_PCT:.0f}% or NOI <= $0."
                    ),
                    impact=f"${noi_sum:,.0f} combined monthly NOI",
                    threshold=f"< {LOW_OCCUPANCY_THRESHOLD_PCT:.0f}% occ or NOI <= $0",
                    guardrail="Prioritize local leasing velocity and turn-time acceleration",
                    genie_prompt="Which market has the lowest occupancy and which properties are dragging it down?",
                    page_path="pages/03_Market_Intelligence.py",
                    page_label="Inspect Market Scorecard",
                    supporting_df=under_props,
                    supporting_cols=[
                        "property_id",
                        "market_name",
                        "property_type",
                        "month_year",
                        "occupancy_rate_pct",
                        "rental_revenue",
                        "total_opex",
                        "noi",
                    ],
                    allowed_pages=allowed_pages,
                )
            )

        # 3. Top-Decile OpEx Dispersion (gold_property_monthly)
        p90_props, p90_opex = _compute_p90_slice(
            pm_slice,
            "operating_expense_ratio_pct",
            positive_only=True,
            require_dispersion=True,
        )
        if not p90_props.empty and p90_opex is not None:
            top_opex = p90_props.iloc[0]
            total_opex_sum = (
                float(p90_props["total_opex"].dropna().sum())
                if "total_opex" in p90_props.columns and p90_props["total_opex"].notna().any()
                else 0.0
            )
            items.append(
                _make_decision_item(
                    persona_key,
                    item_id="mkt_prop_opex_p90",
                    title=f"Audit {len(p90_props)} top-decile OpEx ratio assets in {scope_desc}",
                    short_sub=f"Peak: {top_opex['property_id']} ({float(top_opex['operating_expense_ratio_pct']):.1f}%)",
                    owner="Market Ops · Cost Controls",
                    badge_1="Gold Triggered",
                    badge_2="P90 OpEx Outlier",
                    tone="info",
                    summary=(
                        f"Top-decile properties (>= {p90_opex:.1f}% OpEx ratio) accounted for "
                        f"${total_opex_sum:,.0f} in monthly operating expenses."
                    ),
                    impact=f"${total_opex_sum:,.0f} monthly OpEx",
                    threshold=f">= {p90_opex:.1f}% OpEx ratio (P90)",
                    guardrail="Inspect utility, turn, and vendor cost spikes",
                    genie_prompt="Compare OpEx ratios across markets and flag outlier properties.",
                    page_path="pages/03_Market_Intelligence.py",
                    page_label="Review Market OpEx",
                    supporting_df=p90_props,
                    supporting_cols=[
                        "property_id",
                        "market_name",
                        "month_year",
                        "operating_expense_ratio_pct",
                        "total_opex",
                        "rental_revenue",
                        "noi",
                    ],
                    allowed_pages=allowed_pages,
                )
            )

    return items


def build_asset_manager_decisions(
    property_perf_df: Optional[pd.DataFrame] = None,
    property_monthly_df: Optional[pd.DataFrame] = None,
    allowed_pages: Optional[Collection[str]] = None,
) -> List[Dict[str, Any]]:
    """Build Asset Manager decision queues strictly from gold_property_performance and gold_property_monthly."""
    items: List[Dict[str, Any]] = []
    persona_key = "asset_manager"

    perf_work = pd.DataFrame()
    if _has_required_cols(property_perf_df, ["property_id", "market_name"]):
        perf_work = _coerce_numeric_na(
            property_perf_df,
            [
                "overall_occupancy_pct",
                "total_rental_revenue",
                "total_noi",
                "avg_monthly_noi",
                "operating_expense_ratio_pct",
            ],
        )

    # 1. Low-Occupancy Assets (gold_property_performance)
    if not perf_work.empty and "overall_occupancy_pct" in perf_work.columns:
        low_occ = perf_work[
            perf_work["overall_occupancy_pct"].notna()
            & (perf_work["overall_occupancy_pct"] < LOW_OCCUPANCY_THRESHOLD_PCT)
        ].sort_values("overall_occupancy_pct", ascending=True)
        if not low_occ.empty:
            lead = low_occ.iloc[0]
            mkt_mode = low_occ["market_name"].dropna().mode()
            top_mkt = str(mkt_mode.iloc[0]) if not mkt_mode.empty else "multiple markets"
            items.append(
                _make_decision_item(
                    persona_key,
                    item_id="asset_low_occ",
                    title=f"Review {len(low_occ)} properties below {LOW_OCCUPANCY_THRESHOLD_PCT:.0f}% occupancy",
                    short_sub=f"Highest concentration in {top_mkt}",
                    owner="Asset Manager · Leasing Ops",
                    badge_1="Gold Triggered",
                    badge_2="Needs Review",
                    tone="warning",
                    summary=(
                        f"{len(low_occ)} residential properties are operating below the {LOW_OCCUPANCY_THRESHOLD_PCT:.0f}% "
                        f"occupancy threshold, led by {lead['property_id']} "
                        f"({float(lead['overall_occupancy_pct']):.1f}% in {lead['market_name']})."
                    ),
                    impact=f"{len(low_occ)} assets impacted",
                    threshold=f"< {LOW_OCCUPANCY_THRESHOLD_PCT:.0f}% occupancy",
                    guardrail="Prioritize rent concessions & renewal outreach",
                    genie_prompt="Which properties have the lowest occupancy?",
                    page_path="pages/02_Property_Intelligence.py",
                    page_label="Inspect in Properties",
                    supporting_df=low_occ,
                    supporting_cols=[
                        "property_id",
                        "market_name",
                        "property_type",
                        "overall_occupancy_pct",
                        "total_noi",
                    ],
                    allowed_pages=allowed_pages,
                )
            )

    # 2. Non-Positive / Bottom-10 NOI Assets (gold_property_performance)
    if not perf_work.empty and "total_noi" in perf_work.columns:
        valid_noi = perf_work[perf_work["total_noi"].notna()].sort_values(
            "total_noi", ascending=True
        )
        if not valid_noi.empty:
            neg_noi = valid_noi[valid_noi["total_noi"] <= 0]
            is_neg = not neg_noi.empty
            low_noi = neg_noi if is_neg else valid_noi.nsmallest(10, "total_noi")
            lead = low_noi.iloc[0]
            items.append(
                _make_decision_item(
                    persona_key,
                    item_id="asset_low_noi",
                    title=(
                        f"Audit {len(low_noi)} properties with non-positive NOI"
                        if is_neg
                        else "Review bottom-10 lowest-NOI properties"
                    ),
                    short_sub=f"Lowest asset: {lead['property_id']} (${float(lead['total_noi']):,.0f})",
                    owner="Asset Manager · Financial Control",
                    badge_1="Gold Triggered" if is_neg else "Watchlist",
                    badge_2="Margin Action" if is_neg else "Within Policy",
                    tone="danger" if is_neg else "info",
                    summary=(
                        f"{len(low_noi)} properties generated cumulative NOI <= $0 and require immediate OpEx/rent action."
                        if is_neg
                        else f"All evaluated properties have positive cumulative NOI; tracking bottom {len(low_noi)} starting at ${float(lead['total_noi']):,.0f}."
                    ),
                    impact=f"${float(low_noi['total_noi'].sum()):,.0f} combined NOI",
                    threshold="NOI <= $0" if is_neg else "Bottom 10 NOI",
                    guardrail="Expense & rent-roll variance audit",
                    genie_prompt="Low occupancy or negative NOI?",
                    page_path="pages/02_Property_Intelligence.py",
                    page_label="Open Property Watchlist",
                    supporting_df=low_noi,
                    supporting_cols=[
                        "property_id",
                        "market_name",
                        "overall_occupancy_pct",
                        "total_rental_revenue",
                        "total_noi",
                        "operating_expense_ratio_pct",
                    ],
                    is_actionable=bool(is_neg),
                    allowed_pages=allowed_pages,
                )
            )

    # 3. Latest-Month Asset Margin / Vacancy Watch (gold_property_monthly)
    if _has_required_cols(property_monthly_df, ["property_id", "market_name"]):
        pm_work = _coerce_numeric_na(
            property_monthly_df,
            [
                "monthly_rent",
                "rental_revenue",
                "total_opex",
                "noi",
                "occupancy_rate_pct",
                "noi_margin_pct",
            ],
        )
        pm_latest = _latest_month_slice(pm_work, "month")
        if not perf_work.empty:
            allowed_ids = set(perf_work["property_id"].astype(str).tolist())
            pm_latest = pm_latest[
                pm_latest["property_id"].astype(str).isin(allowed_ids)
            ].copy()

        if not pm_latest.empty:
            if "noi_margin_pct" not in pm_latest.columns and {
                "noi",
                "rental_revenue",
            }.issubset(pm_latest.columns):
                rev_denom = pm_latest["rental_revenue"].where(pm_latest["rental_revenue"] > 0)
                pm_latest["noi_margin_pct"] = pm_latest["noi"] / rev_denom * 100.0

            pm_mask = pd.Series(False, index=pm_latest.index)
            if "occupancy_rate_pct" in pm_latest.columns:
                pm_mask = pm_mask | (
                    pm_latest["occupancy_rate_pct"].notna()
                    & (pm_latest["occupancy_rate_pct"] < LOW_OCCUPANCY_THRESHOLD_PCT)
                )
            if "noi" in pm_latest.columns:
                pm_mask = pm_mask | (pm_latest["noi"].notna() & (pm_latest["noi"] <= 0))
            if (
                "noi_margin_pct" in pm_latest.columns
                and pm_latest["noi_margin_pct"].notna().any()
                and pm_latest["noi_margin_pct"].nunique() > 1
            ):
                med_margin = float(pm_latest["noi_margin_pct"].median(skipna=True))
                pm_mask = pm_mask | (
                    pm_latest["noi_margin_pct"].notna()
                    & (pm_latest["noi_margin_pct"] < med_margin)
                )

            sort_cols = [c for c in ("noi", "occupancy_rate_pct") if c in pm_latest.columns]
            flagged_pm = (
                pm_latest[pm_mask].sort_values(sort_cols, ascending=True)
                if sort_cols
                else pm_latest[pm_mask]
            )
            if not flagged_pm.empty:
                period_str = (
                    str(flagged_pm["month_year"].dropna().iloc[0])
                    if "month_year" in flagged_pm.columns and flagged_pm["month_year"].notna().any()
                    else "latest month"
                )
                lead_pm = flagged_pm.iloc[0]
                pm_noi_sum = (
                    float(flagged_pm["noi"].dropna().sum())
                    if "noi" in flagged_pm.columns and flagged_pm["noi"].notna().any()
                    else 0.0
                )
                items.append(
                    _make_decision_item(
                        persona_key,
                        item_id="asset_monthly_var",
                        title=f"Inspect {len(flagged_pm)} assets with monthly margin/vacancy variance",
                        short_sub=f"{period_str} · Watch {lead_pm['property_id']}",
                        owner="Asset Manager · Monthly P&L",
                        badge_1="Gold Triggered",
                        badge_2="Monthly Variance",
                        tone="info",
                        summary=(
                            f"{len(flagged_pm)} assets in {period_str} recorded occupancy < {LOW_OCCUPANCY_THRESHOLD_PCT:.0f}%, "
                            "non-positive monthly NOI, or below-median NOI margin."
                        ),
                        impact=f"${pm_noi_sum:,.0f} cohort monthly NOI",
                        threshold="< 85% occ, NOI <= $0, or < median margin",
                        guardrail="Review scheduled rent vs. realized revenue & OpEx",
                        genie_prompt="Which assets have declining monthly NOI and rent variance?",
                        page_path="pages/02_Property_Intelligence.py",
                        page_label="Open Unit Economics",
                        supporting_df=flagged_pm,
                        supporting_cols=[
                            "property_id",
                            "market_name",
                            "month_year",
                            "monthly_rent",
                            "rental_revenue",
                            "total_opex",
                            "noi",
                            "occupancy_rate_pct",
                            "noi_margin_pct",
                        ],
                        allowed_pages=allowed_pages,
                    )
                )

    return items


def build_maint_capex_decisions(
    maint_df: Optional[pd.DataFrame] = None,
    capex_df: Optional[pd.DataFrame] = None,
    allowed_pages: Optional[Collection[str]] = None,
) -> List[Dict[str, Any]]:
    """Build Maintenance & CapEx decision queues strictly from gold_maintenance_summary and gold_capex_summary.

    CapEx amounts remain strictly separate from OpEx and NOI metrics.
    """
    items: List[Dict[str, Any]] = []
    persona_key = "maintenance_capex"

    maint_work = pd.DataFrame()
    if _has_required_cols(maint_df, ["property_id", "market_name"]):
        maint_work = _coerce_numeric_na(
            maint_df,
            [
                "total_work_orders",
                "total_maintenance_cost",
                "avg_work_order_cost",
                "avg_completion_days",
                "open_work_orders",
                "in_progress_work_orders",
                "completed_work_orders",
            ],
        )
        if {
            "open_work_orders",
            "in_progress_work_orders",
        }.issubset(maint_work.columns):
            both_valid = (
                maint_work["open_work_orders"].notna()
                & maint_work["in_progress_work_orders"].notna()
            )
            maint_work["active_backlog"] = pd.NA
            maint_work.loc[both_valid, "active_backlog"] = (
                maint_work.loc[both_valid, "open_work_orders"]
                + maint_work.loc[both_valid, "in_progress_work_orders"]
            )
            maint_work["active_backlog"] = pd.to_numeric(
                maint_work["active_backlog"], errors="coerce"
            )

    # 1. Top-Decile Maintenance Cost (gold_maintenance_summary)
    if not maint_work.empty and "total_maintenance_cost" in maint_work.columns:
        high_maint, maint_p90 = _compute_p90_slice(
            maint_work, "total_maintenance_cost", positive_only=True
        )
        if not high_maint.empty and maint_p90 is not None:
            top_prop = high_maint.iloc[0]
            backlog_sum = (
                int(high_maint["active_backlog"].dropna().sum())
                if "active_backlog" in high_maint.columns
                and high_maint["active_backlog"].notna().any()
                else 0
            )
            items.append(
                _make_decision_item(
                    persona_key,
                    item_id="maint_p90_cost",
                    title=f"Triage {len(high_maint)} top-decile maintenance cost properties",
                    short_sub=f"{backlog_sum:,} active WOs · Lead: {top_prop['property_id']}",
                    owner="Maint & CapEx · Field Ops",
                    badge_1="Gold Triggered",
                    badge_2="Cost Concentration",
                    tone="warning",
                    summary=(
                        f"Top-decile properties (>= ${maint_p90:,.0f}) account for "
                        f"${float(high_maint['total_maintenance_cost'].sum()):,.0f} in repair spend, led by "
                        f"{top_prop['property_id']} (${float(top_prop['total_maintenance_cost']):,.0f})."
                    ),
                    impact=f"${float(high_maint['total_maintenance_cost'].sum()):,.0f} maint spend",
                    threshold=f">= ${maint_p90:,.0f} (P90)",
                    guardrail="Evaluate preventive CapEx replacement vs. repeat repairs",
                    genie_prompt="Which properties have the highest maintenance costs and open work orders?",
                    page_path="pages/04_Maintenance_Intelligence.py",
                    page_label="Open Maintenance Queue",
                    supporting_df=high_maint,
                    supporting_cols=[
                        "property_id",
                        "market_name",
                        "total_maintenance_cost",
                        "open_work_orders",
                        "in_progress_work_orders",
                        "avg_completion_days",
                    ],
                    allowed_pages=allowed_pages,
                )
            )

    # 2. Active Work-Order Backlog & SLA Breach (gold_maintenance_summary)
    if not maint_work.empty:
        backlog_mask = pd.Series(False, index=maint_work.index)
        if "active_backlog" in maint_work.columns:
            backlog_mask = backlog_mask | (
                maint_work["active_backlog"].notna() & (maint_work["active_backlog"] > 0)
            )
        if "avg_completion_days" in maint_work.columns:
            backlog_mask = backlog_mask | (
                maint_work["avg_completion_days"].notna()
                & (maint_work["avg_completion_days"] > MAINT_SLA_DAYS_THRESHOLD)
            )

        sort_cols = [
            c
            for c in ("active_backlog", "avg_completion_days")
            if c in maint_work.columns
        ]
        backlog_df = (
            maint_work[backlog_mask].sort_values(sort_cols, ascending=False)
            if sort_cols
            else maint_work[backlog_mask]
        )
        if not backlog_df.empty:
            total_backlog = (
                int(backlog_df["active_backlog"].dropna().sum())
                if "active_backlog" in backlog_df.columns
                and backlog_df["active_backlog"].notna().any()
                else 0
            )
            sla_breach_count = (
                int(
                    (
                        backlog_df["avg_completion_days"].notna()
                        & (backlog_df["avg_completion_days"] > MAINT_SLA_DAYS_THRESHOLD)
                    ).sum()
                )
                if "avg_completion_days" in backlog_df.columns
                else 0
            )
            items.append(
                _make_decision_item(
                    persona_key,
                    item_id="maint_backlog_sla",
                    title=f"Clear {total_backlog:,} active work orders across {len(backlog_df)} properties",
                    short_sub=f"{sla_breach_count} assets above {MAINT_SLA_DAYS_THRESHOLD:.0f}d SLA",
                    owner="Maint & CapEx · Dispatch SLA",
                    badge_1="Gold Triggered",
                    badge_2="Backlog & SLA",
                    tone="danger" if sla_breach_count > 0 else "warning",
                    summary=(
                        f"{len(backlog_df)} properties carry {total_backlog:,} open/in-progress work orders, "
                        f"with {sla_breach_count} exceeding the {MAINT_SLA_DAYS_THRESHOLD:.0f}-day completion SLA."
                    ),
                    impact=f"{total_backlog:,} open + in-progress WOs",
                    threshold=f"active_backlog > 0 or SLA > {MAINT_SLA_DAYS_THRESHOLD:.0f}d",
                    guardrail="Reassign vendor capacity to aged open work orders",
                    genie_prompt="What is the average work order completion time and active backlog by market?",
                    page_path="pages/04_Maintenance_Intelligence.py",
                    page_label="Inspect Backlog & SLA",
                    supporting_df=backlog_df,
                    supporting_cols=[
                        "property_id",
                        "market_name",
                        "open_work_orders",
                        "in_progress_work_orders",
                        "active_backlog",
                        "avg_completion_days",
                        "total_maintenance_cost",
                    ],
                    allowed_pages=allowed_pages,
                )
            )

    # 3. High-Intensity CapEx Concentration (gold_capex_summary; strictly separate from OpEx/NOI)
    if _has_required_cols(capex_df, ["property_id", "market_name", "total_capex_amount"]):
        capex_work = _coerce_numeric_na(
            capex_df,
            ["investment_count", "total_capex_amount", "avg_capex_amount"],
        )
        high_capex, capex_p90 = _compute_p90_slice(
            capex_work, "total_capex_amount", positive_only=True
        )
        if not high_capex.empty and capex_p90 is not None:
            top_cx = high_capex.iloc[0]
            cat_label = (
                str(top_cx["category"])
                if "category" in high_capex.columns and pd.notna(top_cx.get("category"))
                else "Capital Upgrade"
            )
            items.append(
                _make_decision_item(
                    persona_key,
                    item_id="capex_p90_alloc",
                    title=f"Review {len(high_capex)} top-decile CapEx allocations",
                    short_sub=f"Lead: {top_cx['property_id']} · {cat_label}",
                    owner="Maint & CapEx · Capital Planning",
                    badge_1="Gold Triggered",
                    badge_2="CapEx P90",
                    tone="info",
                    summary=(
                        f"Top-decile CapEx lines (>= ${capex_p90:,.0f}) total "
                        f"${float(high_capex['total_capex_amount'].sum()):,.0f} in capitalized investment "
                        "(tracked strictly separate from OpEx and NOI)."
                    ),
                    impact=f"${float(high_capex['total_capex_amount'].sum()):,.0f} capitalized",
                    threshold=f">= ${capex_p90:,.0f} (P90 CapEx)",
                    guardrail="Verify capital draw milestones without blending into OpEx",
                    genie_prompt="Which properties have the highest CapEx spending by category & market?",
                    page_path="pages/05_Investment_CapEx.py",
                    page_label="Open Investment & CapEx",
                    supporting_df=high_capex,
                    supporting_cols=[
                        "property_id",
                        "market_name",
                        "capex_month",
                        "category",
                        "investment_count",
                        "total_capex_amount",
                        "avg_capex_amount",
                    ],
                    allowed_pages=allowed_pages,
                )
            )

    return items


# ---------------------------------------------------------------------------
# Shared UI Rendering Helpers
# ---------------------------------------------------------------------------

def _render_metrics_strip(persona: PersonaSpec, period_label: str) -> None:
    """Render the consistent Your Metrics strip above persona KPI cards."""
    render_section_header(
        title="Your Metrics",
        subtitle=(
            f"Mapped to {persona.display_name} from authorized Gold views · {period_label}"
        ),
        compact=True,
    )


def _render_three_col_decision_brief(brief_cards: List[Dict[str, str]]) -> None:
    """Render the 3-column Decision Brief using existing AI Studio decision card styles."""
    n_focus = len(brief_cards[:3])
    render_section_header(
        title="Decision Brief",
        subtitle="Auto-ranked priorities from your authorized Gold tables",
        badge=f"{n_focus} focus area{'s' if n_focus != 1 else ''}",
        badge_tone="info" if n_focus else "neutral",
    )
    cards_html: List[str] = []
    for card in brief_cards[:3]:
        tone_cls = card.get("tone_cls", "tone-emerald")
        icon = card.get("icon", "📊")
        title = html.escape(card.get("title", ""))
        desc = html.escape(card.get("desc", ""))
        pill_label = html.escape(card.get("pill", ""))
        href = card.get("href")
        pill_html = (
            f'<div><a href="{html.escape(href)}" target="_self" class="ai-decision-pill">{pill_label}</a></div>'
            if href
            else f'<div><span class="ai-decision-pill">{pill_label}</span></div>'
        )
        cards_html.append(
            f'<div class="ai-decision-card {tone_cls}">'
            f'<div>'
            f'<div class="ai-decision-header">'
            f'<span class="ai-decision-icon">{icon}</span>'
            f'<span class="ai-decision-title">{title}</span>'
            f'</div>'
            f'<div class="ai-decision-desc">{desc}</div>'
            f'</div>'
            f'{pill_html}'
            f'</div>'
        )
    st.markdown(
        '<div class="ai-brief-grid">' + "".join(cards_html) + '</div>',
        unsafe_allow_html=True,
    )


def render_decision_inspection_drawer(
    auth_ctx: AuthorizationContext,
    decision_items: Optional[List[Dict[str, Any]]],
) -> None:
    """Render persona-scoped Deep Decision Inspection drawer, tiles, Genie brief handoff, and records."""
    if (
        not auth_ctx.is_authorized
        or auth_ctx.active_persona is None
        or auth_ctx.active_persona not in auth_ctx.authorized_personas
    ):
        return

    persona = auth_ctx.active_persona
    items = list(decision_items or [])

    with st.expander("🔍 Deep Decision Inspection & Supporting Gold Records"):
        if not items:
            render_empty_state(
                "No Decision Inspection Queues Active",
                "No decision inspection records are available for the currently loaded Gold tables.",
                tone="neutral",
            )
            return

        state_key = f"selected_decision_idx_{persona.key}"
        st.session_state.setdefault(state_key, 0)
        selected_idx = int(st.session_state.get(state_key, 0) or 0)
        if selected_idx < 0 or selected_idx >= len(items):
            selected_idx = 0
            st.session_state[state_key] = 0

        dec_col_q, dec_col_d = st.columns([1.1, 1.9])
        with dec_col_q:
            st.markdown(
                '<div class="ai-micro-label" style="margin-bottom:8px;">GOLD QUEUES</div>',
                unsafe_allow_html=True,
            )
            for idx, item in enumerate(items):
                is_active = selected_idx == idx
                with st.container(border=True):
                    badges_html = (
                        f"{status_badge_html(str(item.get('badge_1', '')), tone='neutral')} "
                        f"{status_badge_html(str(item.get('badge_2', '')), tone=str(item.get('tone', 'info')))}"
                    )
                    st.markdown(
                        f'<div class="ai-queue-title">{html.escape(str(item.get("title", "")))}</div>'
                        f'<div class="ai-queue-sub">{html.escape(str(item.get("short_sub", "")))}</div>'
                        f'<div style="margin-bottom:6px;">{badges_html}</div>',
                        unsafe_allow_html=True,
                    )
                    if st.button(
                        "Inspecting" if is_active else "Select Queue",
                        key=f"decision_select_{persona.key}_{idx}",
                        type="primary" if is_active else "secondary",
                        width="stretch",
                    ):
                        st.session_state[state_key] = idx
                        st.rerun()

        with dec_col_d:
            active_item = items[selected_idx]
            with st.container(border=True):
                st.caption(
                    f"Computed from Unity Catalog Gold · Owner: {active_item.get('owner', persona.full_title)}"
                )
                st.markdown(
                    f'<h4 class="ai-detail-title">'
                    f'{html.escape(str(active_item.get("title", "")))}</h4>',
                    unsafe_allow_html=True,
                )
                st.markdown(str(active_item.get("summary", "")))

                tile_specs = [
                    ("Calculated Impact", str(active_item.get("impact", "—")), ""),
                    ("Gold Threshold", str(active_item.get("threshold", "—")), "tone-success"),
                    ("Policy Guardrail", str(active_item.get("guardrail", "—")), "tone-warning"),
                ]
                tiles_html = "".join(
                    f'<div class="ai-stat-tile {tone_cls}">'
                    f'<div class="ai-stat-tile-label">{html.escape(lbl)}</div>'
                    f'<div class="ai-stat-tile-value">{html.escape(val)}</div>'
                    f"</div>"
                    for lbl, val, tone_cls in tile_specs
                )
                st.markdown(
                    f'<div class="ai-stat-tiles">{tiles_html}</div>',
                    unsafe_allow_html=True,
                )

                st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)
                b1, b2 = st.columns([1.2, 1.2])
                with b1:
                    genie_prompt = str(active_item.get("genie_prompt") or "").strip()
                    if st.button(
                        "Ask Genie for Brief",
                        key=f"decision_ask_genie_{persona.key}",
                        type="primary",
                        width="stretch",
                    ):
                        if genie_prompt:
                            st.session_state["genie_home_pending"] = genie_prompt
                            st.rerun()
                with b2:
                    page_path = active_item.get("page_path")
                    page_label = str(active_item.get("page_label") or "Open Detail View")
                    if page_path and page_path in auth_ctx.allowed_pages:
                        st.page_link(page_path, label=page_label)

                supporting_df = active_item.get("df")
                if isinstance(supporting_df, pd.DataFrame) and not supporting_df.empty:
                    st.dataframe(
                        supporting_df,
                        width="stretch",
                        hide_index=True,
                    )
                else:
                    st.caption("No supporting Gold records flagged for this decision queue.")


# ---------------------------------------------------------------------------
# Actionable Decision Queue — inline sign-off on rule-based proposals
# ---------------------------------------------------------------------------

# Reviewer roles offered on each decision card, keyed by persona.
_DECISION_REVIEW_ROLES: Dict[str, List[str]] = {
    "portfolio_exec": ["Portfolio Executive", "Sales head", "Finance Partner"],
    "market_operations": ["Market Ops Lead", "Sales head", "Regional Head"],
    "asset_manager": ["Asset Manager", "Sales head", "Leasing Director"],
    "maintenance_capex": ["Maintenance & CapEx Lead", "Operations Head", "Portfolio Executive"],
}

_DECISION_TO_STATUS = {
    "approve": "approved",
    "reject": "rejected",
    "defer": "deferred",
}

# Store statuses that retire a decision-queue proposal from every surface.
_DECISION_TERMINAL_STATUSES = {"approved", "rejected", "deferred", "withdrawn", "expired"}


def _ensure_decision_request(
    auth_ctx: AuthorizationContext,
    persona: PersonaSpec,
    item: Dict[str, Any],
    reset: bool = False,
) -> str:
    """Pre-seed an open decision proposal as a pending approval request.

    Keeps the Approval Inbox in sync with the persona Decision Queue: while the
    proposal is unsigned it exists as a pending ``decision_queue`` request, so
    it counts under 'Awaiting my review' for every persona allowed to sign it.
    Returns the stored status ('pending' or the terminal status once a decision
    lands on either surface).
    """
    item_id = str(item.get("id") or "")
    if not item_id:
        return ""
    request_id = f"decision_queue::{item_id}"
    try:
        existing = approval_store.load_request(request_id)
    except Exception:
        return ""
    status = str((existing or {}).get("status") or "")
    # reset=True (Undo decision) forces a terminal record back to pending.
    if not reset and existing is not None and status in _DECISION_TERMINAL_STATUSES:
        return status

    personas = [persona.key]
    if existing is not None:
        routing = existing.get("routing") or []
        stage = routing[0] if routing else {}
        personas = sorted(set((stage.get("personas") or []) + [persona.key]))

    try:
        approval_store.save_request(
            {
                "request_id": request_id,
                "domain": "decision_queue",
                "status": "pending",
                "current_stage": 0,
                "stage_approvals": {},
                "stage_delegates": {},
                "routing": [
                    {
                        "key": "decision_queue",
                        "label": "Decision Queue sign-off",
                        "personas": personas,
                        "quorum": 1,
                    }
                ],
                "payload": {
                    "id": request_id,
                    "domain": "decision_queue",
                    "title": str(item.get("title") or item_id),
                    "subtitle": str(item.get("summary") or ""),
                    "primary_metric_label": "Estimated Impact",
                    "primary_metric_value": str(item.get("impact") or "\u2014"),
                    "secondary_metric_label": "Review owner",
                    "secondary_metric_value": str(item.get("owner") or persona.full_title),
                    "recommendation": str(item.get("guardrail") or item.get("summary") or ""),
                    "page_label": str(item.get("page_label") or ""),
                    "page_path": str(item.get("page_path") or ""),
                    "persona": persona.key,
                },
                # System-proposed: leave submitted_by empty so the item never
                # shows under 'My open submissions'.
                "submitted_by": "",
                "amount": 0.0,
                "created_at": str(
                    (existing or {}).get("created_at")
                    or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                ),
            }
        )
    except Exception as exc:
        record_event(
            category="decision_queue",
            target=item_id,
            status="warning",
            duration_ms=0.0,
            detail=f"seed error={type(exc).__name__}",
        )
    else:
        # Fail-open: notify the persona once per newly opened proposal
        # (re-renders of the same pending proposal stay silent; an Undo
        # reset re-opens it and notifies again).
        if existing is None or reset:
            notifications.queue_decision_queue_proposal(
                persona.key, item, reopen=bool(reset)
            )
    return "pending"


def _resolved_decision_slot(persona_key: str) -> str:
    """Session-state key holding the persona's decision ids resolved this session."""
    return f"resolved_decision_ids_{persona_key}"


def resolved_decision_ids(persona_key: str) -> set:
    """Return (and lazily create) the session set of resolved decision ids."""
    return st.session_state.setdefault(_resolved_decision_slot(persona_key), set())


def filter_resolved_decisions(
    persona_key: str,
    decision_items: Optional[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """Drop decision items already approved/rejected/deferred in this session."""
    resolved = resolved_decision_ids(persona_key)
    if not resolved:
        return list(decision_items or [])
    return [
        item
        for item in list(decision_items or [])
        if str(item.get("id")) not in resolved
    ]


def _log_decision_action(
    auth_ctx: AuthorizationContext,
    persona: PersonaSpec,
    item: Dict[str, Any],
    action: str,
    role: str,
    review_date: Any,
    comment: str,
) -> bool:
    """Append one decision-queue sign-off to the shared approval audit log.

    Uses domain ``decision_queue`` in ``utils.approval_store``. Also persists a
    terminal request record (single row, no workflow stages) so the Approval
    Inbox can reflect decision-queue outcomes; it never creates a multi-stage
    workflow request of the kind governed by ``utils.approvals``.
    Returns True when the sign-off was persisted.
    """
    item_id = str(item.get("id") or "decision")
    request_id = f"decision_queue::{item_id}"
    date_txt = (
        review_date.strftime("%d-%m-%Y")
        if hasattr(review_date, "strftime")
        else str(review_date or "n/a")
    )
    try:
        approval_store.append_event(
            {
                "request_id": request_id,
                "domain": "decision_queue",
                "action": action,
                "actor_id": str(auth_ctx.identity.cache_key or "anonymous"),
                "actor_persona": persona.key,
                "actor_name": str(role or persona.display_name),
                "from_status": "proposed",
                "to_status": _DECISION_TO_STATUS.get(action, action),
                "stage_key": "decision_queue",
                "comment": f"review_by={date_txt}; {comment}".strip("; ")[:500],
            }
        )
        # Persist the outcome so list_inbox_requests() sees it; the inbox reads
        # approval_requests, and events alone were invisible there.
        approval_store.save_request(
            {
                "request_id": request_id,
                "domain": "decision_queue",
                "status": _DECISION_TO_STATUS.get(action, action),
                "current_stage": 0,
                "stage_approvals": {},
                "stage_delegates": {},
                "routing": [],
                "payload": {
                    "id": request_id,
                    "domain": "decision_queue",
                    "title": str(item.get("title") or item_id),
                    "summary": str(item.get("summary") or ""),
                    "impact": str(item.get("impact") or ""),
                    "primary_metric_value": str(item.get("impact") or ""),
                    "persona": persona.key,
                    "role": str(role or persona.display_name),
                },
                "submitted_by": str(auth_ctx.identity.cache_key or "anonymous"),
                "amount": 0.0,
                "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )
    except Exception as exc:
        record_event(
            category="decision_queue",
            target=item_id,
            status="error",
            duration_ms=0.0,
            detail=f"action={action} error={type(exc).__name__}",
        )
        st.warning("Decision could not be persisted to the audit store — it stays open.")
        return False
    record_event(
        category="decision_queue",
        target=item_id,
        status="ok",
        duration_ms=0.0,
        detail=f"action={action} role={role}",
    )
    # Fail-open: notify the persona of the outcome.
    notifications.queue_decision_queue_resolution(
        persona.key,
        item,
        action,
        str(role or persona.display_name),
        date_txt=date_txt,
        comment=comment,
    )
    return True


def _render_decided_proposals(
    auth_ctx: AuthorizationContext,
    persona: PersonaSpec,
    decided: List[Tuple[Dict[str, Any], str]],
    resolved: set,
) -> None:
    """Show proposals already decided in the approval store, with their status.

    Each decided card carries an ``Undo decision`` action that reopens the
    proposal: the store record returns to pending, an audit event records the
    undo, and the card re-enters the actionable queue.
    """
    status_tones = {"approved": "success", "rejected": "danger", "deferred": "warning"}
    for item, status in decided:
        item_id = str(item.get("id") or "")
        label = status.replace("_", " ").capitalize()
        tone = status_tones.get(status, "neutral")
        with st.container(border=True):
            st.markdown(
                '<div style="display:flex;align-items:center;gap:6px;margin-bottom:2px;">'
                f'{status_badge_html(label, tone=tone)} '
                f'{status_badge_html(str(item.get("badge_1", "Rule-based")), tone="neutral")}'
                "</div>"
                '<div class="ai-micro-label">Decided · logged to the approval audit trail</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<div class="ai-queue-title">{html.escape(str(item.get("title", "")))}</div>'
                f'<div class="ai-queue-sub">{html.escape(str(item.get("summary", "")))}</div>',
                unsafe_allow_html=True,
            )
            undo_col, _spacer = st.columns([0.55, 3])
            with undo_col:
                undo_clicked = st.button(
                    "Undo decision",
                    key=f"dq_undo_{persona.key}_{item_id}",
                    width="stretch",
                )
            if undo_clicked:
                request_id = f"decision_queue::{item_id}"
                try:
                    approval_store.append_event(
                        {
                            "request_id": request_id,
                            "domain": "decision_queue",
                            "action": "undo",
                            "actor_id": str(auth_ctx.identity.cache_key or "anonymous"),
                            "actor_persona": persona.key,
                            "actor_name": persona.display_name,
                            "from_status": status,
                            "to_status": "pending",
                            "stage_key": "decision_queue",
                            "comment": "Decision undone from the Decision Queue.",
                        }
                    )
                    # Force the terminal record back to pending (re-seeds
                    # routing/payload so the queue and inbox reopen it).
                    _ensure_decision_request(auth_ctx, persona, item, reset=True)
                    resolved.discard(item_id)
                    st.toast("Decision undone — proposal reopened for sign-off.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not undo the decision: {exc}")


def render_decision_queue(
    auth_ctx: AuthorizationContext,
    decision_items: Optional[List[Dict[str, Any]]],
) -> None:
    """Render the actionable Decision Queue for the active persona.

    Each card carries an ``Action needed`` badge and proposal source, the
    decision title and explanation, the proposed action and its impact, then a
    sign-off footer (reviewing role, review-by date, comment) with Approve /
    Reject / Defer and an ``Ask Genie why`` handoff. Approving, rejecting, or
    deferring logs the decision to the shared approval audit store and moves
    the card into the decided list below, still showing its status.
    """
    if (
        not auth_ctx.is_authorized
        or auth_ctx.active_persona is None
        or auth_ctx.active_persona not in auth_ctx.authorized_personas
    ):
        return

    persona = auth_ctx.active_persona
    resolved = resolved_decision_ids(persona.key)
    items: List[Dict[str, Any]] = []
    decided: List[Tuple[Dict[str, Any], str]] = []
    # Walk every actionable proposal (NOT the session-filtered list): items
    # decided in this session must still reach the decided section below.
    for item in list(decision_items or []):
        if not bool(item.get("is_actionable", False)):
            continue
        item_id = str(item.get("id") or "")
        # Mirror decisions made on either surface: seed pending proposals for
        # the Approval Inbox and retire items already decided in the store.
        store_status = _ensure_decision_request(auth_ctx, persona, item)
        if store_status in _DECISION_TERMINAL_STATUSES:
            resolved.add(item_id)
            # Keep the card visible, but as a decided record with its status.
            decided.append((item, store_status))
            continue
        items.append(item)

    render_section_header(
        title="Decision Queue",
        subtitle=(
            "Rule-based proposals from your authorized Gold tables — "
            "sign off, defer with a review date, or ask Genie why."
        ),
        badge=f"{len(items)} action needed" if items else "All clear",
        badge_tone="danger" if items else "success",
    )
    if not items and not decided:
        return

    roles = _DECISION_REVIEW_ROLES.get(persona.key, [persona.display_name, "Sales head"])

    for idx, item in enumerate(items):
        item_id = str(item.get("id") or f"decision_{idx}")
        tone = str(item.get("tone") or "warning")
        with st.container(border=True):
            badges_html = (
                f'{status_badge_html("Action needed", tone="danger")} '
                f'{status_badge_html(str(item.get("badge_1", "Rule-based")), tone="neutral")}'
            )
            extra_badge = str(item.get("badge_2") or "").strip()
            if extra_badge:
                badges_html += f' {status_badge_html(extra_badge, tone=tone)}'
            st.markdown(
                f'<div style="display:flex;align-items:center;gap:6px;margin-bottom:2px;">{badges_html}</div>'
                f'<div class="ai-micro-label">Proposed by {html.escape(str(item.get("owner") or persona.full_title))} · rule-based</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<div class="ai-queue-title">{html.escape(str(item.get("title", "")))}</div>'
                f'<div class="ai-queue-sub">{html.escape(str(item.get("summary", "")))}</div>',
                unsafe_allow_html=True,
            )

            action_col, impact_col = st.columns([1.6, 1])
            with action_col:
                st.markdown(
                    '<div class="ai-stat-tile">'
                    '<div class="ai-stat-tile-label">Proposed Action</div>'
                    f'<div class="ai-stat-tile-value" style="font-size:0.92rem;font-weight:600;">{html.escape(str(item.get("guardrail") or "—"))}</div>'
                    "</div>",
                    unsafe_allow_html=True,
                )
            with impact_col:
                st.markdown(
                    '<div class="ai-stat-tile">'
                    '<div class="ai-stat-tile-label">Impact</div>'
                    f'<div class="ai-stat-tile-value">{html.escape(str(item.get("impact") or "—"))}</div>'
                    "</div>",
                    unsafe_allow_html=True,
                )

            role_col, date_col, comment_col = st.columns([1.1, 0.9, 1.6])
            with role_col:
                role = st.selectbox(
                    "Decision owner",
                    roles,
                    key=f"dq_role_{persona.key}_{item_id}",
                )
            with date_col:
                review_date = st.date_input(
                    "Review by",
                    value="today",
                    format="DD/MM/YYYY",
                    key=f"dq_date_{persona.key}_{item_id}",
                )
            with comment_col:
                comment = st.text_input(
                    "Approver comment",
                    placeholder="Optional context for the audit trail",
                    key=f"dq_comment_{persona.key}_{item_id}",
                )

            approve_col, reject_col, defer_col, genie_col = st.columns([1, 1, 1, 1.5])
            with approve_col:
                approve_clicked = st.button(
                    "Approve",
                    key=f"dq_approve_{persona.key}_{item_id}",
                    type="primary",
                    width="stretch",
                )
            with reject_col:
                reject_clicked = st.button(
                    "Reject",
                    key=f"dq_reject_{persona.key}_{item_id}",
                    width="stretch",
                )
            with defer_col:
                defer_clicked = st.button(
                    "Defer",
                    key=f"dq_defer_{persona.key}_{item_id}",
                    width="stretch",
                )
            with genie_col:
                genie_clicked = st.button(
                    "Ask Genie why",
                    key=f"dq_genie_{persona.key}_{item_id}",
                    width="stretch",
                )

            action = None
            if approve_clicked:
                action = "approve"
            elif reject_clicked:
                if not str(comment or "").strip():
                    st.warning("Add an approver comment when rejecting a proposal.")
                else:
                    action = "reject"
            elif defer_clicked:
                action = "defer"

            if action is not None:
                if _log_decision_action(auth_ctx, persona, item, action, role, review_date, comment):
                    resolved.add(item_id)
                    verb = _DECISION_TO_STATUS.get(action, action)
                    st.toast(f"Decision {verb} — logged to the approval audit trail.")
                    st.rerun()

            if genie_clicked:
                genie_prompt = str(item.get("genie_prompt") or "").strip()
                if genie_prompt:
                    st.session_state["genie_home_pending"] = genie_prompt
                    st.rerun()

    if decided:
        _render_decided_proposals(auth_ctx, persona, decided, resolved)


def render_persona_platform_tiles(
    auth_ctx: AuthorizationContext,
    dataset_rows: Optional[List[Tuple[str, Dict[str, Any]]]] = None,
    period_label: Optional[str] = None,
) -> None:
    """Render the 3 platform status tiles strictly from the active persona's authorized metadata."""
    if (
        not auth_ctx.is_authorized
        or auth_ctx.active_persona is None
        or auth_ctx.active_persona not in auth_ctx.authorized_personas
    ):
        return

    persona = auth_ctx.active_persona
    rows = list(dataset_rows or [])
    persona_table_count = len(persona.tables)
    allowed_table_count = len(auth_ctx.allowed_tables)
    allowed_agent_count = len(auth_ctx.allowed_agents)

    sync_label = f"{period_label} · OBO" if period_label else "OBO Live"
    sync_tone = "success"
    any_denied = any(isinstance(p, dict) and p.get("permission_denied") for _, p in rows)
    for _, payload in rows:
        meta = payload.get("freshness") if isinstance(payload, dict) else None
        if isinstance(meta, dict) and meta.get("status") == "available" and meta.get("version") is not None:
            sync_label = f"v{meta.get('version')}"
            sync_tone = "success"
            break
    else:
        if any_denied:
            sync_label = "UC Pending"
            sync_tone = "warning"

    healthy_count = sum(
        1
        for _, payload in rows
        if isinstance(payload, dict)
        and not payload.get("error")
        and isinstance(payload.get("df"), pd.DataFrame)
        and not payload["df"].empty
    )

    st.markdown('<div style="height:10px;"></div>', unsafe_allow_html=True)
    orch_c1, orch_c2, orch_c3 = st.columns(3)

    with orch_c1:
        with st.container(border=True):
            period_txt = html.escape(period_label or "Authorized Views")
            tbl_noun = "table" if persona_table_count == 1 else "tables"
            st.markdown(
                f'<div class="ai-tile-head">'
                f'<span class="ai-tile-title">Gold Layer Sync</span>'
                f'{status_badge_html(sync_label, tone=sync_tone)}'
                f"</div>"
                f'<div class="ai-tile-sub">'
                f'{period_txt} across {persona_table_count} authorized Gold {tbl_noun}</div>'
                f'<div class="ai-tile-meta tone-success">● SQL Warehouse · OBO Auth</div>',
                unsafe_allow_html=True,
            )
            if "pages/08_Data_Platform_Health.py" in auth_ctx.allowed_pages:
                st.page_link("pages/08_Data_Platform_Health.py", label="View Table Catalog →")

    with orch_c2:
        with st.container(border=True):
            genie_badge = "Ready" if is_genie_configured() else "Check Env"
            genie_tone = "info" if is_genie_configured() else "warning"
            agent_noun = "analyst" if allowed_agent_count == 1 else "analysts"
            st.markdown(
                f'<div class="ai-tile-head">'
                f'<span class="ai-tile-title">Genie & Specialist Agents</span>'
                f'{status_badge_html(genie_badge, tone=genie_tone)}'
                f"</div>"
                f'<div class="ai-tile-sub">'
                f'Natural-language Q&A + {allowed_agent_count} authorized Gold {agent_noun}</div>'
                f'<div class="ai-tile-meta tone-info">● Databricks Genie · Active</div>',
                unsafe_allow_html=True,
            )
            if "pages/07_AI_Business_Assistant.py" in auth_ctx.allowed_pages:
                st.page_link("pages/07_AI_Business_Assistant.py", label="Open Specialist Agents →")

    with orch_c3:
        with st.container(border=True):
            health_badge = (
                f"{healthy_count}/{persona_table_count} Live"
                if rows
                else f"{allowed_table_count} Scoped"
            )
            health_tone = "warning" if any_denied else "neutral"
            all_tbl_noun = "table" if allowed_table_count == 1 else "tables"
            st.markdown(
                f'<div class="ai-tile-head">'
                f'<span class="ai-tile-title">Data & Platform Health</span>'
                f'{status_badge_html(health_badge, tone=health_tone)}'
                f"</div>"
                f'<div class="ai-tile-sub">'
                f'Schemas, row counts & freshness for {allowed_table_count} authorized {all_tbl_noun}</div>'
                f'<div class="ai-tile-meta">● Unity Catalog · OBO Scoped</div>',
                unsafe_allow_html=True,
            )
            if "pages/08_Data_Platform_Health.py" in auth_ctx.allowed_pages:
                st.page_link("pages/08_Data_Platform_Health.py", label="Inspect Platform Health →")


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
    height: Optional[int] = None,
) -> None:
    """Render scoped Delta freshness metadata for the active persona's Gold tables only."""
    with chart_card(
        title="Authorized Gold Table Freshness",
        subtitle="Unity Catalog Delta Lake metadata for tables accessible to this persona",
        badge="OBO Unity Catalog",
        badge_tone="success",
        height=height,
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
        # st.table renders a container-width HTML table; st.dataframe's glide
        # grid enforces ~150px minimum columns and overflows this narrow card.
        try:
            st.table(pd.DataFrame(rows), hide_index=True)
        except TypeError:  # older st.table without hide_index
            st.table(pd.DataFrame(rows))
        if st.button("Refresh Authorized Data", key=refresh_key, width="stretch"):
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
        st.bar_chart(top10["total_noi"], color=CHART_COLORS["brand"])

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
                f'<h2 class="ai-detail-title">'
                f'Property {html.escape(str(prop_row["property_id"]))} — {html.escape(str(prop_row["market_name"]))}</h2>'
                f'<div class="ai-detail-sub">'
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
                        ),
                        color=[
                            CHART_COLORS["brand"],
                            CHART_COLORS["info"],
                            CHART_COLORS["brand"],
                        ],
                    )
                with m2:
                    st.caption("Monthly Occupancy Rate (%)")
                    st.line_chart(
                        hist_idx[["occupancy_rate_pct"]].rename(
                            columns={"occupancy_rate_pct": "Occupancy (%)"}
                        ),
                        color=CHART_COLORS["brand"],
                    )


# ---------------------------------------------------------------------------
# Persona State & Decision Context Preparation (Single Load per Render)
# ---------------------------------------------------------------------------

_HANDOFF_SLOT = "_persona_view_handoff"


def _is_usable_result(table_res: Optional[Dict[str, Any]]) -> bool:
    """Return True when a loaded table payload succeeded with non-empty records."""
    return (
        isinstance(table_res, dict)
        and not table_res.get("error")
        and isinstance(table_res.get("df"), pd.DataFrame)
        and not table_res["df"].empty
    )


def _session_select_choice(key: str, options: List[Any], fallback_index: int = 0) -> Any:
    """Resolve current Streamlit widget choice safely against available options."""
    if not options:
        return None
    try:
        current = st.session_state.get(key)
    except Exception:
        current = None
    if current in options:
        return current
    return options[fallback_index]


def _session_text_value(key: str, default: str = "") -> str:
    """Read current Streamlit text input value safely without mutating state."""
    try:
        val = st.session_state.get(key, default)
        return str(val) if val is not None else default
    except Exception:
        return default


def _build_portfolio_exec_state(auth_ctx: AuthorizationContext) -> Dict[str, Any]:
    """Load Portfolio Executive OBO tables once and build scoped decision items."""
    token = auth_ctx.identity.access_token
    scope = auth_ctx.identity.cache_key
    with st.spinner("Loading Portfolio Executive metrics from Gold layer..."):
        port_res = load_portfolio_kpis_dataset(scope, _access_token=token)
        mkt_res = load_market_monthly_dataset(scope, _access_token=token)

    portfolio_df = port_res["df"] if _is_usable_result(port_res) else pd.DataFrame()
    market_df = mkt_res["df"] if not mkt_res.get("error") else pd.DataFrame()
    dataset_rows = [("Portfolio KPIs", port_res), ("Market Monthly", mkt_res)]

    if portfolio_df.empty:
        return {
            "persona_key": "portfolio_exec",
            "port_res": port_res,
            "mkt_res": mkt_res,
            "dataset_rows": dataset_rows,
            "period_label": None,
            "decision_items": [],
            "actionable_count": None,
            "any_usable": False,
        }

    period_label = str(portfolio_df.iloc[-1]["month_year"])
    decision_items = build_portfolio_exec_decisions(
        portfolio_df,
        market_df,
        allowed_pages=auth_ctx.allowed_pages,
    )
    return {
        "persona_key": "portfolio_exec",
        "port_res": port_res,
        "mkt_res": mkt_res,
        "dataset_rows": dataset_rows,
        "period_label": period_label,
        "decision_items": decision_items,
        "actionable_count": count_actionable_decisions(decision_items),
        "any_usable": True,
    }


def _build_market_ops_state(auth_ctx: AuthorizationContext) -> Dict[str, Any]:
    """Load Market Operations OBO tables once and build scoped decision items."""
    token = auth_ctx.identity.access_token
    scope = auth_ctx.identity.cache_key
    with st.spinner("Loading Market Operations metrics from Gold layer..."):
        mkt_res = load_market_monthly_dataset(scope, _access_token=token)
        pm_res = load_property_monthly_dataset(scope, _access_token=token)

    dataset_rows = [("Market Monthly", mkt_res), ("Property Monthly", pm_res)]
    if not _is_usable_result(mkt_res):
        return {
            "persona_key": "market_ops",
            "mkt_res": mkt_res,
            "pm_res": pm_res,
            "dataset_rows": dataset_rows,
            "period_label": None,
            "decision_items": [],
            "actionable_count": None,
            "any_usable": False,
        }

    df = mkt_res["df"]
    pm_df = pm_res["df"] if not pm_res.get("error") else pd.DataFrame()
    months = sorted([pd.Timestamp(m) for m in df["month"].dropna().unique()], reverse=True)
    market_names = ["All Markets"] + sorted(df["market_name"].dropna().unique().tolist())

    selected_month = _session_select_choice("mkt_ops_month", months)
    selected_market = _session_select_choice("mkt_ops_market", market_names) or "All Markets"

    if selected_month is None:
        return {
            "persona_key": "market_ops",
            "mkt_res": mkt_res,
            "pm_res": pm_res,
            "months": months,
            "market_names": market_names,
            "dataset_rows": dataset_rows,
            "period_label": None,
            "decision_items": [],
            "actionable_count": None,
            "any_usable": False,
        }

    period_label = pd.Timestamp(selected_month).strftime("%B %Y")
    monthly = df[df["month"] == selected_month].copy()
    pm_slice = pd.DataFrame()
    if not pm_df.empty:
        pm_slice = pm_df[pm_df["month"] == selected_month].copy()
        if selected_market != "All Markets":
            pm_slice = pm_slice[pm_slice["market_name"] == selected_market].copy()

    decision_items = build_market_ops_decisions(
        monthly,
        pm_slice,
        period_label=period_label,
        scope_label=selected_market,
        allowed_pages=auth_ctx.allowed_pages,
    )
    return {
        "persona_key": "market_ops",
        "mkt_res": mkt_res,
        "pm_res": pm_res,
        "months": months,
        "market_names": market_names,
        "selected_month": selected_month,
        "selected_market": selected_market,
        "monthly": monthly,
        "pm_df": pm_df,
        "pm_slice": pm_slice,
        "dataset_rows": dataset_rows,
        "period_label": period_label,
        "decision_items": decision_items,
        "actionable_count": count_actionable_decisions(decision_items),
        "any_usable": True,
    }


def _build_asset_manager_state(auth_ctx: AuthorizationContext) -> Dict[str, Any]:
    """Load Asset Manager OBO tables once and build scoped decision items."""
    token = auth_ctx.identity.access_token
    scope = auth_ctx.identity.cache_key
    with st.spinner("Loading Asset Manager property intelligence from Gold layer..."):
        perf_res = load_property_performance_dataset(scope, _access_token=token)
        pm_res = load_property_monthly_dataset(scope, _access_token=token)

    dataset_rows = [("Property Performance", perf_res), ("Property Monthly", pm_res)]
    if not _is_usable_result(perf_res):
        return {
            "persona_key": "asset_manager",
            "perf_res": perf_res,
            "pm_res": pm_res,
            "dataset_rows": dataset_rows,
            "period_label": None,
            "decision_items": [],
            "actionable_count": None,
            "any_usable": False,
        }

    df = perf_res["df"]
    pm_df = pm_res["df"] if not pm_res.get("error") else pd.DataFrame()
    markets = ["All Markets"] + sorted(df["market_name"].dropna().unique().tolist())
    types = ["All Types"] + sorted(df["property_type"].dropna().unique().tolist())
    bedrooms = ["All"] + sorted(df["bedrooms"].dropna().unique().tolist())

    search_prop = _session_text_value("asset_mgr_search", "")
    selected_market = _session_select_choice("asset_mgr_market", markets) or "All Markets"
    selected_type = _session_select_choice("asset_mgr_type", types) or "All Types"
    selected_bedrooms = _session_select_choice("asset_mgr_beds", bedrooms)
    if selected_bedrooms is None:
        selected_bedrooms = "All"

    filtered = apply_property_filters(
        df=df,
        search_query=search_prop,
        selected_market=selected_market,
        selected_type=selected_type,
        selected_bedrooms=selected_bedrooms,
    )
    decision_items = (
        build_asset_manager_decisions(
            filtered,
            pm_df,
            allowed_pages=auth_ctx.allowed_pages,
        )
        if not filtered.empty
        else []
    )
    return {
        "persona_key": "asset_manager",
        "perf_res": perf_res,
        "pm_res": pm_res,
        "df": df,
        "pm_df": pm_df,
        "markets": markets,
        "types": types,
        "bedrooms": bedrooms,
        "filtered": filtered,
        "dataset_rows": dataset_rows,
        "period_label": f"{len(filtered):,} Properties",
        "decision_items": decision_items,
        "actionable_count": count_actionable_decisions(decision_items) if not filtered.empty else 0,
        "any_usable": True,
    }


def _build_maint_capex_state(auth_ctx: AuthorizationContext) -> Dict[str, Any]:
    """Load Maintenance & CapEx OBO tables once and build scoped decision items."""
    token = auth_ctx.identity.access_token
    scope = auth_ctx.identity.cache_key
    with st.spinner("Loading Maintenance & CapEx intelligence from Gold layer..."):
        maint_res = load_maintenance_summary_dataset(scope, _access_token=token)
        capex_res = load_capex_summary_dataset(scope, _access_token=token)

    maint_usable = _is_usable_result(maint_res)
    capex_usable = _is_usable_result(capex_res)
    dataset_rows = [("Maintenance Summary", maint_res), ("CapEx Summary", capex_res)]
    if not maint_usable and not capex_usable:
        return {
            "persona_key": "maintenance_capex",
            "maint_res": maint_res,
            "capex_res": capex_res,
            "dataset_rows": dataset_rows,
            "period_label": None,
            "decision_items": [],
            "actionable_count": None,
            "any_usable": False,
        }

    maint_df = maint_res["df"] if maint_usable else pd.DataFrame()
    capex_df = capex_res["df"] if capex_usable else pd.DataFrame()
    all_markets = sorted(
        set(maint_df["market_name"].dropna().tolist() if not maint_df.empty else [])
        | set(capex_df["market_name"].dropna().tolist() if not capex_df.empty else [])
    )
    market_options = ["All Markets"] + all_markets
    search_prop = _session_text_value("maint_capex_search", "")
    selected_market = _session_select_choice("maint_capex_market", market_options) or "All Markets"

    filtered_maint = maint_df.copy()
    if not filtered_maint.empty:
        if selected_market != "All Markets":
            filtered_maint = filtered_maint[filtered_maint["market_name"] == selected_market]
        if search_prop.strip():
            filtered_maint = filtered_maint[
                filtered_maint["property_id"].astype(str).str.contains(
                    search_prop.strip(), case=False, regex=False
                )
            ]

    filtered_capex = pd.DataFrame()
    if not capex_df.empty:
        filtered_capex = apply_capex_filters(
            capex_df,
            search_prop=search_prop,
            selected_market=selected_market,
            selected_category="All Categories",
        )

    decision_items = build_maint_capex_decisions(
        filtered_maint,
        filtered_capex,
        allowed_pages=auth_ctx.allowed_pages,
    )
    return {
        "persona_key": "maintenance_capex",
        "maint_res": maint_res,
        "capex_res": capex_res,
        "maint_df": maint_df,
        "capex_df": capex_df,
        "all_markets": all_markets,
        "filtered_maint": filtered_maint,
        "filtered_capex": filtered_capex,
        "selected_market": selected_market,
        "dataset_rows": dataset_rows,
        "period_label": selected_market,
        "decision_items": decision_items,
        "actionable_count": count_actionable_decisions(decision_items),
        "any_usable": True,
    }


_PERSONA_STATE_BUILDERS = {
    "portfolio_exec": _build_portfolio_exec_state,
    "market_ops": _build_market_ops_state,
    "asset_manager": _build_asset_manager_state,
    "maintenance_capex": _build_maint_capex_state,
}


def prepare_persona_decision_state(auth_ctx: AuthorizationContext) -> Dict[str, Any]:
    """Load the active persona's authorized Gold datasets and compute scoped decisions once."""
    if (
        not auth_ctx.is_authorized
        or auth_ctx.active_persona is None
        or auth_ctx.active_persona not in auth_ctx.authorized_personas
    ):
        return {
            "persona_key": None,
            "dataset_rows": [],
            "period_label": None,
            "decision_items": [],
            "actionable_count": None,
            "any_usable": False,
        }
    builder = _PERSONA_STATE_BUILDERS.get(auth_ctx.active_persona.key)
    if builder is None:
        return {
            "persona_key": auth_ctx.active_persona.key,
            "dataset_rows": [],
            "period_label": None,
            "decision_items": [],
            "actionable_count": None,
            "any_usable": False,
        }
    state = builder(auth_ctx)
    # NOTE: the approval store is now the single source of truth for decided
    # proposals — do NOT filter session-resolved ids here. The Decision Queue
    # reads the store per item, so decided items render as decided cards (with
    # an Undo action). Filtering here would drop them before the queue can see
    # them, which silently broke Undo: the click's rerun re-filtered the list,
    # the button never re-rendered, and the handler never ran.
    return state


def _stash_persona_handoff(auth_ctx: AuthorizationContext, state: Dict[str, Any]) -> None:
    """Stash preloaded persona state for the immediate render_persona_dashboard call."""
    if not auth_ctx.is_authorized or auth_ctx.active_persona is None:
        return
    try:
        st.session_state[_HANDOFF_SLOT] = {
            "scope": f"{auth_ctx.identity.cache_key}|{auth_ctx.active_persona.key}",
            "state": state,
        }
    except Exception:
        pass


def _consume_persona_state(
    auth_ctx: AuthorizationContext,
    expected_persona_key: str,
) -> Dict[str, Any]:
    """Consume matching preloaded state from current run or compute via OBO loaders."""
    expected_scope = f"{auth_ctx.identity.cache_key}|{expected_persona_key}"
    try:
        handoff = st.session_state.pop(_HANDOFF_SLOT, None)
        if (
            isinstance(handoff, dict)
            and handoff.get("scope") == expected_scope
            and isinstance(handoff.get("state"), dict)
            and handoff["state"].get("persona_key") == expected_persona_key
        ):
            return handoff["state"]
    except Exception:
        pass
    return _PERSONA_STATE_BUILDERS[expected_persona_key](auth_ctx)


# ---------------------------------------------------------------------------
# Persona 1: Portfolio Executive
# Gold tables: workspace.gold.gold_portfolio_kpis, workspace.gold.gold_market_monthly
# ---------------------------------------------------------------------------

def render_portfolio_executive(auth_ctx: AuthorizationContext) -> None:
    """Render Portfolio Executive dashboard using only gold_portfolio_kpis & gold_market_monthly."""
    persona = auth_ctx.active_persona
    state = _consume_persona_state(auth_ctx, "portfolio_exec")
    port_res = state["port_res"]
    mkt_res = state["mkt_res"]
    dataset_rows = state["dataset_rows"]

    if not _render_table_access_notice("Portfolio KPIs", port_res, persona.group_name):
        render_persona_platform_tiles(auth_ctx, dataset_rows=dataset_rows)
        return

    portfolio_df = port_res["df"]
    market_df = mkt_res["df"] if not mkt_res.get("error") else pd.DataFrame()
    decision_items = state["decision_items"]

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
    render_decision_queue(auth_ctx, decision_items)
    render_decision_inspection_drawer(auth_ctx, decision_items)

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
            height=400,
        ):
            st.line_chart(
                trend_df[["total_rental_revenue", "total_noi"]].rename(
                    columns={
                        "total_rental_revenue": "Rental Revenue ($)",
                        "total_noi": "Net Operating Income ($)",
                    }
                ),
                color=[CHART_COLORS["brand"], CHART_COLORS["info"]],
                height=280,
            )
    with c_right:
        avg_occ = float(portfolio_df["occupancy_pct"].mean())
        with chart_card(
            title="Weighted Occupancy Trend",
            subtitle="Monthly weighted occupancy (%) with the portfolio average as reference",
            badge=f"Avg {avg_occ:.2f}%",
            badge_tone="success" if avg_occ >= 90 else "warning",
            height=400,
        ):
            occ_df = portfolio_df[["month_year", "occupancy_pct"]].sort_values("month_year")
            y_lo = max(0.0, float(occ_df["occupancy_pct"].min()) - 2.0)
            y_hi = min(100.0, float(occ_df["occupancy_pct"].max()) + 2.0)
            occ_line = alt.Chart(occ_df).mark_line(point=True).encode(
                x=alt.X("month_year:N", title=None, sort=None),
                y=alt.Y(
                    "occupancy_pct:Q",
                    title="Occupancy (%)",
                    scale=alt.Scale(domain=[y_lo, y_hi]),
                ),
                tooltip=[
                    alt.Tooltip("month_year:N", title="Month"),
                    alt.Tooltip("occupancy_pct:Q", title="Occupancy", format=".2f"),
                ],
            )
            avg_ref = (
                alt.Chart(pd.DataFrame({"avg": [avg_occ]}))
                .mark_rule(color=CHART_COLORS["muted"], strokeDash=[4, 3])
                .encode(y="avg:Q")
            )
            st.altair_chart(
                (occ_line + avg_ref).properties(height=280),
                use_container_width=True,
            )

    if not latest_markets.empty:
        m_left, m_right = st.columns([1.6, 1.0])
        with m_left:
            with chart_card(
                title="Market Performance Snapshot",
                subtitle="Latest reporting month comparison across all regional markets",
                badge=f"{len(latest_markets)} Markets",
                badge_tone="neutral",
                height=340,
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
                subtitle="Latest reporting month net operating income, ranked ($)",
                badge="Ranking",
                badge_tone="info",
                height=340,
            ):
                st.bar_chart(
                    latest_markets.sort_values("total_noi")
                    .set_index("market_name")[["total_noi"]]
                    .rename(columns={"total_noi": "NOI ($)"}),
                    horizontal=True,
                    color=CHART_COLORS["brand"],
                    height=220,
                )

        with chart_card(
            title="Revenue Composition by Market",
            subtitle="Latest month revenue split: NOI kept vs. operating expenses incurred ($)",
            badge="NOI vs. OpEx",
            badge_tone="neutral",
        ):
            composition = (
                latest_markets.sort_values("total_noi")
                .set_index("market_name")[["total_noi", "total_opex"]]
                .rename(columns={"total_noi": "NOI kept ($)", "total_opex": "OpEx incurred ($)"})
            )
            st.bar_chart(
                composition,
                horizontal=True,
                stack=True,
                color=[CHART_COLORS["info"], CHART_COLORS["warning"]],
                height=300,
            )

    i_col, r_col = st.columns([1.15, 0.85])
    with i_col:
        with chart_card(
            title="Executive Strategic Insights",
            subtitle="Deterministic calculations from Gold portfolio and market tables",
            badge="Strategic Risks",
            badge_tone="info",
            height=330,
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
            dataset_rows,
            refresh_key="refresh_portfolio_exec_data",
            clear_fns=[load_portfolio_kpis_dataset, load_market_monthly_dataset],
            height=330,
        )

    render_persona_platform_tiles(
        auth_ctx,
        dataset_rows=dataset_rows,
        period_label=state.get("period_label"),
    )


# ---------------------------------------------------------------------------
# Persona 2: Market Operations
# Gold tables: workspace.gold.gold_market_monthly, workspace.gold.gold_property_monthly
# ---------------------------------------------------------------------------

def render_market_operations(auth_ctx: AuthorizationContext) -> None:
    """Render Market Operations dashboard using gold_market_monthly & gold_property_monthly."""
    persona = auth_ctx.active_persona
    state = _consume_persona_state(auth_ctx, "market_ops")
    mkt_res = state["mkt_res"]
    pm_res = state["pm_res"]
    dataset_rows = state["dataset_rows"]

    if not _render_table_access_notice("Market Monthly", mkt_res, persona.group_name):
        render_persona_platform_tiles(auth_ctx, dataset_rows=dataset_rows)
        return

    df = mkt_res["df"]
    pm_df = state["pm_df"]
    months = state["months"]
    market_names = state["market_names"]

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
    if (
        selected_month == state.get("selected_month")
        and selected_market == state.get("selected_market")
    ):
        monthly = state["monthly"]
        pm_slice = state["pm_slice"]
        decision_items = state["decision_items"]
    else:
        monthly = df[df["month"] == selected_month].copy()
        pm_slice = pd.DataFrame()
        if not pm_df.empty:
            pm_slice = pm_df[pm_df["month"] == selected_month].copy()
            if selected_market != "All Markets":
                pm_slice = pm_slice[pm_slice["market_name"] == selected_market].copy()
        decision_items = build_market_ops_decisions(
            monthly,
            pm_slice,
            period_label=period_label,
            scope_label=selected_market,
            allowed_pages=auth_ctx.allowed_pages,
        )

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

    render_decision_queue(auth_ctx, decision_items)
    render_decision_inspection_drawer(auth_ctx, decision_items)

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
                color=CHART_COLORS["info"],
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
            st.bar_chart(
                comp_df,
                color=[CHART_COLORS["brand"], CHART_COLORS["info"]],
            )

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
                    dataset_rows,
                    refresh_key="refresh_market_ops_data",
                    clear_fns=[load_market_monthly_dataset, load_property_monthly_dataset],
                )

    render_persona_platform_tiles(
        auth_ctx,
        dataset_rows=dataset_rows,
        period_label=period_label,
    )


# ---------------------------------------------------------------------------
# Persona 3: Asset Manager
# Gold tables: workspace.gold.gold_property_performance, workspace.gold.gold_property_monthly
# ---------------------------------------------------------------------------

def render_asset_manager(auth_ctx: AuthorizationContext) -> None:
    """Render Asset Manager dashboard using gold_property_performance & gold_property_monthly."""
    persona = auth_ctx.active_persona
    state = _consume_persona_state(auth_ctx, "asset_manager")
    perf_res = state["perf_res"]
    pm_res = state["pm_res"]
    dataset_rows = state["dataset_rows"]

    perf_ok = _render_table_access_notice("Property Performance", perf_res, persona.group_name)
    if not perf_ok:
        if pm_res.get("error"):
            _render_table_access_notice("Property Monthly", pm_res, persona.group_name)
        render_persona_platform_tiles(auth_ctx, dataset_rows=dataset_rows)
        return

    df = perf_res["df"]
    pm_df = state["pm_df"]

    with st.container(border=True):
        f1, f2, f3, f4 = st.columns([2.2, 1.3, 1.3, 1.1])
        with f1:
            # Searchable dropdown of every available property ID (type-to-filter);
            # the filter applies immediately, no submit button needed.
            property_ids = ["All Properties"] + sorted(
                df["property_id"].dropna().astype(str).unique().tolist()
            )
            search_prop = st.selectbox(
                "Search Property ID",
                property_ids,
                key="asset_mgr_search",
                label_visibility="collapsed",
            )
        with f2:
            markets = state["markets"]
            selected_market = st.selectbox("Market", markets, key="asset_mgr_market", label_visibility="collapsed")
        with f3:
            types = state["types"]
            selected_type = st.selectbox("Type", types, key="asset_mgr_type", label_visibility="collapsed")
        with f4:
            bedrooms = state["bedrooms"]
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

    if (
        search_prop == _session_text_value("asset_mgr_search", "")
        and selected_market == (_session_select_choice("asset_mgr_market", markets) or "All Markets")
        and selected_type == (_session_select_choice("asset_mgr_type", types) or "All Types")
        and selected_bedrooms == (_session_select_choice("asset_mgr_beds", bedrooms) or "All")
    ):
        filtered = state["filtered"]
        decision_items = state["decision_items"]
    else:
        filtered = apply_property_filters(
            df=df,
            search_query="" if search_prop == "All Properties" else search_prop,
            selected_market=selected_market,
            selected_type=selected_type,
            selected_bedrooms=selected_bedrooms,
        )
        decision_items = (
            build_asset_manager_decisions(
                filtered,
                pm_df,
                allowed_pages=auth_ctx.allowed_pages,
            )
            if not filtered.empty
            else []
        )

    if filtered.empty:
        render_empty_state(
            "No Properties Match Selected Filters",
            "Adjust search text, market, property type, or bedroom count to inspect assets.",
            tone="warning",
        )
        render_persona_platform_tiles(auth_ctx, dataset_rows=dataset_rows, period_label="0 Properties")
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
    render_decision_queue(auth_ctx, decision_items)
    render_decision_inspection_drawer(auth_ctx, decision_items)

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
                        ),
                        color=[CHART_COLORS["brand"], CHART_COLORS["info"]],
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
                        color=CHART_COLORS["info"],
                    )

    render_property_drilldown_and_insights(
        filtered,
        monthly_df=pm_df if not pm_df.empty else None,
        key_prefix="asset_mgr_drill",
    )

    _render_dataset_registry_card(
        dataset_rows,
        refresh_key="refresh_asset_mgr_data",
        clear_fns=[load_property_performance_dataset, load_property_monthly_dataset],
    )

    render_persona_platform_tiles(
        auth_ctx,
        dataset_rows=dataset_rows,
        period_label=f"{len(filtered):,} Properties",
    )


# ---------------------------------------------------------------------------
# Persona 4: Maintenance & CapEx
# Gold tables: workspace.gold.gold_maintenance_summary, workspace.gold.gold_capex_summary
# ---------------------------------------------------------------------------

def render_maintenance_capex(auth_ctx: AuthorizationContext) -> None:
    """Render Maintenance & CapEx dashboard using gold_maintenance_summary & gold_capex_summary."""
    persona = auth_ctx.active_persona
    state = _consume_persona_state(auth_ctx, "maintenance_capex")
    maint_res = state["maint_res"]
    capex_res = state["capex_res"]
    dataset_rows = state["dataset_rows"]

    maint_ok = _render_table_access_notice("Maintenance Summary", maint_res, persona.group_name)
    capex_ok = _render_table_access_notice("CapEx Summary", capex_res, persona.group_name)
    if not maint_ok and not capex_ok:
        render_persona_platform_tiles(auth_ctx, dataset_rows=dataset_rows)
        return

    maint_df = maint_res["df"] if maint_ok else pd.DataFrame()
    capex_df = capex_res["df"] if capex_ok else pd.DataFrame()

    all_markets = state["all_markets"]
    market_options = ["All Markets"] + all_markets

    # Searchable dropdown of every available property ID (type-to-filter);
    # the filter applies immediately, no submit button needed.
    id_source = maint_df if not maint_df.empty else capex_df
    property_ids = ["All Properties"] + (
        sorted(id_source["property_id"].dropna().astype(str).unique().tolist())
        if not id_source.empty
        else []
    )
    with st.container(border=True):
        f1, f2 = st.columns([1.6, 1.4])
        with f1:
            search_prop = st.selectbox(
                "Search Property ID",
                property_ids,
                key="maint_capex_search",
                label_visibility="collapsed",
            )
        with f2:
            selected_market = st.selectbox(
                "Market Filter",
                market_options,
                key="maint_capex_market",
                label_visibility="collapsed",
            )

    if (
        search_prop == _session_text_value("maint_capex_search", "")
        and selected_market == (_session_select_choice("maint_capex_market", market_options) or "All Markets")
    ):
        filtered_maint = state["filtered_maint"]
        filtered_capex = state["filtered_capex"]
        decision_items = state["decision_items"]
    else:
        filtered_maint = maint_df.copy()
        if not filtered_maint.empty:
            if selected_market != "All Markets":
                filtered_maint = filtered_maint[filtered_maint["market_name"] == selected_market]
            if search_prop != "All Properties":
                filtered_maint = filtered_maint[
                    filtered_maint["property_id"].astype(str) == search_prop
                ]

        filtered_capex = pd.DataFrame()
        if not capex_df.empty:
            filtered_capex = apply_capex_filters(
                capex_df,
                search_prop="" if search_prop == "All Properties" else search_prop,
                selected_market=selected_market,
                selected_category="All Categories",
            )
        decision_items = build_maint_capex_decisions(
            filtered_maint,
            filtered_capex,
            allowed_pages=auth_ctx.allowed_pages,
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
    render_decision_queue(auth_ctx, decision_items)
    render_decision_inspection_drawer(auth_ctx, decision_items)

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
                    color=CHART_COLORS["brand"],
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
                    color=CHART_COLORS["info"],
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
                st.line_chart(trend_c["total_capex_amount"], color=CHART_COLORS["brand"])
        with cx2:
            with chart_card(
                title="CapEx by Improvement Category ($)",
                subtitle="Capital allocation across asset upgrade categories",
            ):
                st.bar_chart(
                    filtered_capex.groupby("category")["total_capex_amount"]
                    .sum()
                    .sort_values(ascending=False),
                    color=CHART_COLORS["info"],
                )

    _render_dataset_registry_card(
        dataset_rows,
        refresh_key="refresh_maint_capex_data",
        clear_fns=[load_maintenance_summary_dataset, load_capex_summary_dataset],
    )

    render_persona_platform_tiles(
        auth_ctx,
        dataset_rows=dataset_rows,
        period_label=selected_market,
    )


PERSONA_RENDERERS = {
    "portfolio_exec": render_portfolio_executive,
    "market_ops": render_market_operations,
    "asset_manager": render_asset_manager,
    "maintenance_capex": render_maintenance_capex,
}


def render_persona_dashboard(auth_ctx: AuthorizationContext) -> None:
    """Dispatch server-validated active_persona to its isolated dashboard view."""
    if (
        not auth_ctx.is_authorized
        or auth_ctx.active_persona is None
        or auth_ctx.active_persona not in auth_ctx.authorized_personas
    ):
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
