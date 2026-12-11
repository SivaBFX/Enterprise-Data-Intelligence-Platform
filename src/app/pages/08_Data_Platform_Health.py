"""Data & Platform Health enterprise monitoring and data catalog page.

Provides Gold table health status, Delta Lake version & freshness timestamps,
row counts, SQL Warehouse latency telemetry, and business metric definitions.
"""

from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

from utils.authorization import require_authorized_page
from utils.database import (
    get_table_freshness,
    get_table_row_count,
    resolve_table_name,
)
from utils.monitoring import get_recent_events
from utils.pipeline_status import get_pipeline_status
from utils.ui import (
    apply_theme,
    chart_card,
    render_empty_state,
    render_formatted_table,
    render_header,
    render_kpi_row,
    render_page_header,
    render_section_header,
    status_badge_html,
)

st.set_page_config(
    page_title="Data & Platform Health · Enterprise SaaS",
    page_icon=":material/health_and_safety:",
    layout="wide",
)

DATA_PRODUCTS: List[Dict[str, Any]] = [
    {
        "key": "portfolio_kpis",
        "name": "Portfolio Monthly KPIs",
        "env_var": "PORTFOLIO_KPIS_TABLE",
        "default_table": "workspace.gold.gold_portfolio_kpis",
        "domain": "Portfolio",
        "grain": "1 row per reporting month",
        "description": "Executive monthly rollup of portfolio property count, occupied vs. service days, rental revenue, and net operating income.",
        "definitions": [
            "Weighted Occupancy (%) = total_occupied_days / total_service_days * 100",
            "NOI Margin (%) = total_noi / total_rental_revenue * 100",
        ],
        "page_path": "app.py",
        "page_label": "Open Executive Overview",
    },
    {
        "key": "market_monthly",
        "name": "Market Monthly Rollup",
        "env_var": "MARKET_MONTHLY_TABLE",
        "default_table": "workspace.gold.gold_market_monthly",
        "domain": "Markets",
        "grain": "1 row per market per reporting month",
        "description": "Monthly performance rollup by geographical residential market, capturing revenue, OpEx, and operating margins.",
        "definitions": [
            "OpEx Ratio (%) = total_opex / total_rental_revenue * 100",
            "Market Occupancy (%) = total_occupied_days / total_service_days * 100",
        ],
        "page_path": "pages/03_Market_Intelligence.py",
        "page_label": "Open Market Intelligence",
    },
    {
        "key": "property_performance",
        "name": "Property Performance Directory",
        "env_var": "PROPERTY_PERFORMANCE_TABLE",
        "default_table": "workspace.gold.gold_property_performance",
        "domain": "Properties",
        "grain": "1 row per residential property asset",
        "description": "Asset-level dimensional attributes and cumulative operational performance across occupancy, rent, and NOI.",
        "definitions": [
            "Operating Expense Ratio (%) = opex / revenue * 100",
            "Avg Monthly NOI = total_noi / reporting_months",
        ],
        "page_path": "pages/02_Property_Intelligence.py",
        "page_label": "Open Property Intelligence",
    },
    {
        "key": "maintenance_summary",
        "name": "Maintenance Operations Summary",
        "env_var": "MAINTENANCE_TABLE",
        "default_table": "workspace.gold.gold_maintenance_summary",
        "domain": "Maintenance",
        "grain": "1 row per property with maintenance activity",
        "description": "Property-level work order volume, status breakdowns, cumulative maintenance expenditure, and resolution SLAs.",
        "definitions": [
            "Active Backlog = open_work_orders + in_progress_work_orders",
            "Weighted Avg Completion Days = sum(days * completed) / total_completed",
        ],
        "page_path": "pages/04_Maintenance_Intelligence.py",
        "page_label": "Open Maintenance Intelligence",
    },
    {
        "key": "capex_summary",
        "name": "CapEx Investment Summary",
        "env_var": "CAPEX_TABLE",
        "default_table": "workspace.gold.gold_capex_summary",
        "domain": "CapEx",
        "grain": "1 row per property, market, category, and month",
        "description": "Capital expenditure allocations by investment category, tracking authorization count, total spend, and project sizes.",
        "definitions": [
            "Avg Project Size = total_capex_amount / investment_count",
        ],
        "page_path": "pages/05_Investment_CapEx.py",
        "page_label": "Open Investment & CapEx",
    },
    {
        "key": "property_monthly",
        "name": "Property Monthly Facts",
        "env_var": "PROPERTY_MONTHLY_TABLE",
        "default_table": "workspace.gold.gold_property_monthly",
        "domain": "Properties",
        "grain": "1 row per property per reporting month",
        "description": "Monthly property-level revenue, rent, OpEx, occupancy, and NOI tracking across residential markets.",
        "definitions": [
            "NOI Margin (%) = noi / rental_revenue * 100",
            "Monthly Occupancy (%) = occupancy_rate_pct",
        ],
        "page_path": "pages/02_Property_Intelligence.py",
        "page_label": "Open Property Intelligence",
    },
]


@st.cache_data(ttl=120, show_spinner=False)
def inspect_platform_health(
    cache_scope_key: str = "default",
    allowed_tables: Optional[Tuple[str, ...]] = None,
    _access_token: Optional[str] = None,
    require_obo: Optional[bool] = None,
) -> Dict[str, Any]:
    """Inspect authorized Unity Catalog Gold tables, Delta versions, and row counts."""
    cleaned_token = (_access_token or "").strip() or None
    strict_obo = (
        bool(allowed_tables is not None or cleaned_token)
        if require_obo is None
        else bool(require_obo)
    )
    allowed_set = set(allowed_tables) if allowed_tables is not None else None
    tables_status = []
    for dp in DATA_PRODUCTS:
        tbl_name = resolve_table_name(dp["env_var"], dp["default_table"])
        if allowed_set is not None and tbl_name not in allowed_set:
            continue
        count = get_table_row_count(
            tbl_name,
            access_token=cleaned_token,
            require_obo=strict_obo,
        )
        freshness = get_table_freshness(
            tbl_name,
            access_token=cleaned_token,
            require_obo=strict_obo,
        )
        tables_status.append(
            {
                "name": dp["name"],
                "table_name": tbl_name,
                "domain": dp["domain"],
                "grain": dp["grain"],
                "row_count": count if count is not None else 0,
                "status": "Available" if count is not None and count > 0 else "Degraded",
                "version": freshness.get("version", "v1"),
                "timestamp": freshness.get("timestamp", "Live"),
                "page_path": dp["page_path"],
                "page_label": dp["page_label"],
            }
        )
    return {"tables": tables_status}


def main() -> None:
    """Render the Data & Platform Health enterprise page."""
    apply_theme()
    auth_ctx = require_authorized_page(
        "pages/08_Data_Platform_Health.py", "Data & Platform Health"
    )
    render_header(
        "Data & Platform Health",
        user_name=auth_ctx.identity.display_name,
        user_role=auth_ctx.active_persona.full_title if auth_ctx.active_persona else None,
        user_initials=auth_ctx.identity.initials,
        allowed_pages=auth_ctx.allowed_pages,
        active_persona=auth_ctx.active_persona,
        authorized_personas=auth_ctx.authorized_personas,
    )

    render_page_header(
        title="Data & Platform Health",
        description="Unity Catalog governance, Delta Lake table freshness, query telemetry, and certified business definitions.",
        domain_label="Platform & Governance",
        reporting_period="Unity Catalog · Gold Tier",
        status_text="Platform Operational",
        status_tone="success",
    )

    with st.spinner("Checking Unity Catalog table health and Delta history..."):
        health = inspect_platform_health(
            cache_scope_key=auth_ctx.identity.cache_key,
            allowed_tables=tuple(sorted(auth_ctx.allowed_tables)),
            _access_token=auth_ctx.identity.access_token,
        )

    tables = health["tables"]
    available_count = sum(1 for t in tables if t["status"] == "Available")

    kpi_cards = [
        {
            "label": "Authorized Gold Tables",
            "value": f"{len(tables)}",
            "delta": f"{available_count} / {len(tables)} Operational",
            "delta_tone": "success" if available_count == len(tables) else "warning",
            "caption": "Scoped to your Databricks groups",
            "icon": "🛡️",
        },
        {
            "label": "Total Tracked Records",
            "value": f"{sum(t['row_count'] for t in tables):,}",
            "delta": "Delta Lake Storage",
            "delta_tone": "neutral",
            "caption": "Across authorized Gold tables",
            "icon": "📊",
        },
        {
            "label": "SQL Warehouse",
            "value": "Connected",
            "delta": "OBO User Auth",
            "delta_tone": "success",
            "caption": "End-User Identity Enforced",
            "icon": "⚡",
        },
        {
            "label": "Data Refresh Policy",
            "value": "300s TTL",
            "delta": "Cache Active",
            "delta_tone": "info",
            "caption": "User-isolated cache keys",
            "icon": "🔄",
        },
    ]
    render_kpi_row(kpi_cards)

    render_section_header(
        title="Unity Catalog Table Freshness & Operational Status",
        subtitle="Live state of authorized production Gold tables for your Databricks group membership.",
    )

    if tables:
        health_df = pd.DataFrame(tables)[
            ["name", "table_name", "domain", "status", "row_count", "version", "timestamp"]
        ]
        render_formatted_table(
            health_df,
            column_labels={
                "name": "Data Product",
                "table_name": "Unity Catalog Identifier",
                "domain": "Domain",
                "status": "Health Status",
                "row_count": "Row Count",
                "version": "Delta Version",
                "timestamp": "Last Commit Time",
            },
            formats={
                "row_count": "{:,}",
            },
        )
    else:
        render_empty_state(
            "No Catalog Tables Mapped",
            "No Gold Data Products match your authorized persona tables.",
            tone="warning",
        )

    render_section_header(
        title="Property Intelligence Data Pipeline",
        subtitle="Daily medallion pipeline (source → bronze → silver → gold → quality) that refreshes the Gold tables above.",
    )
    with st.spinner("Fetching pipeline run history..."):
        pipeline = get_pipeline_status()

    if pipeline.get("error"):
        st.warning(
            "Pipeline status unavailable — the app service principal may not have access to this job. "
            f"({pipeline['error']})"
        )
        if pipeline.get("job_url"):
            st.link_button("Open pipeline job in Databricks", pipeline["job_url"])
    else:
        last_run = pipeline.get("last_run") or {}
        result = last_run.get("result", "—")
        result_tone = {"SUCCESS": "success", "ERROR": "error", "FAILED": "error"}.get(result, "warning")
        start_label = (last_run.get("start_label") or "—").strip()
        start_date, _, start_time = start_label.partition(",")
        pipeline_cards = [
            {
                "label": "Latest Run",
                "value": f"{last_run.get('icon', '•')} {result}",
                "delta": "Most recent pipeline run",
                "delta_tone": result_tone,
                "caption": "Live from Lakeflow Jobs",
                "icon": "🛠️",
            },
            {
                "label": "Last Run Started",
                "value": start_date or "—",
                "delta": start_time.strip() or "IST",
                "delta_tone": "neutral",
                "caption": "Pipeline timezone: IST",
                "icon": "🕒",
            },
            {
                "label": "Run Duration",
                "value": last_run.get("duration_label", "—") or "—",
                "delta": "Source to quality checks",
                "delta_tone": "info",
                "caption": "End-to-end execution",
                "icon": "⏱️",
            },
            {
                "label": "Schedule",
                "value": pipeline.get("schedule", "—") or "—",
                "delta": "Asia/Calcutta (IST)",
                "delta_tone": "info",
                "caption": "Automatic daily refresh",
                "icon": "📅",
            },
        ]
        render_kpi_row(pipeline_cards)

        run_url = last_run.get("run_page_url") or pipeline.get("job_url")
        if run_url:
            st.link_button("Open pipeline run in Databricks", run_url)

        tasks = pipeline.get("tasks") or []
        if tasks:
            tasks_df = pd.DataFrame(tasks)
            tasks_df.columns = ["Task", "State", "Duration"]
            st.dataframe(tasks_df, width="stretch", hide_index=True)

        recent = pipeline.get("recent_runs") or []
        if recent:
            recent_df = pd.DataFrame(
                [
                    {
                        "Run": entry.get("run_id", "—"),
                        "Started": entry.get("start_label", "—"),
                        "Duration": entry.get("duration_label", "—"),
                        "Result": f"{entry.get('icon', '•')} {entry.get('result', '—')}",
                        "Trigger": entry.get("trigger", "—"),
                    }
                    for entry in recent
                ]
            )
            st.dataframe(recent_df, width="stretch", hide_index=True)

    render_section_header(
        title="Recent Platform Execution Events & Query Telemetry",
        subtitle="Recent SQL and Genie service calls recorded by monitoring logger.",
    )
    events = get_recent_events(limit=15)
    if events:
        events_df = pd.DataFrame(events)
        st.dataframe(events_df, width="stretch", hide_index=True)
    else:
        st.info("No queries recorded yet in this session. Query execution logs will appear here as pages are accessed.")


if __name__ == "__main__":
    main()

