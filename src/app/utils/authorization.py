"""Role-based persona authorization using Databricks account groups and OBO SQL."""

from dataclasses import dataclass
import os
import time
from typing import Dict, FrozenSet, List, Optional, Tuple

import streamlit as st

from utils.auth import UserIdentity, get_authenticated_user
from utils.database import resolve_table_name, run_query, sanitize_sql_error
from utils.monitoring import record_event


@dataclass(frozen=True)
class PersonaSpec:
    """Authoritative specification mapping a business persona to Databricks governance."""

    key: str
    display_name: str
    full_title: str
    description: str
    icon: str
    group_name: str
    table_specs: Tuple[Tuple[str, str], ...]
    allowed_pages: Tuple[str, ...]
    allowed_agents: Tuple[str, ...]

    @property
    def tables(self) -> Tuple[str, ...]:
        """Return resolved Unity Catalog Gold table identifiers for this persona."""
        return tuple(resolve_table_name(env_var, default_tbl) for env_var, default_tbl in self.table_specs)


PERSONAS: Tuple[PersonaSpec, ...] = (
    PersonaSpec(
        key="portfolio_exec",
        display_name="Portfolio Exec",
        full_title="Portfolio Executive",
        description="Portfolio KPIs, NOI margins, occupancy trajectory, and strategic market decisions",
        icon="📊",
        group_name="property_portfolio_exec",
        table_specs=(
            ("PORTFOLIO_KPIS_TABLE", "workspace.gold.gold_portfolio_kpis"),
            ("MARKET_MONTHLY_TABLE", "workspace.gold.gold_market_monthly"),
            ("CAPEX_TABLE", "workspace.gold.gold_capex_summary"),
        ),
        allowed_pages=(
            "app.py",
            "pages/02_Property_Intelligence.py",
            "pages/03_Market_Intelligence.py",
            "pages/04_Maintenance_Intelligence.py",
            "pages/05_Investment_CapEx.py",
            "pages/06_Performance_Analytics.py",
            "pages/07_AI_Business_Assistant.py",
            "pages/10_Portfolio_Dashboard.py",
            "pages/08_Data_Platform_Health.py",
            "pages/09_Approval_Inbox.py",
            "pages/11_Notifications.py",
        ),
        allowed_agents=("portfolio", "market"),
    ),
    PersonaSpec(
        key="market_ops",
        display_name="Market Ops",
        full_title="Market Operations",
        description="Regional occupancy, revenue, NOI, and OpEx dispersion across 5 markets",
        icon="⏱️",
        group_name="property_market_ops",
        table_specs=(
            ("MARKET_MONTHLY_TABLE", "workspace.gold.gold_market_monthly"),
            ("PROPERTY_MONTHLY_TABLE", "workspace.gold.gold_property_monthly"),
        ),
        allowed_pages=(
            "app.py",
            "pages/03_Market_Intelligence.py",
            "pages/07_AI_Business_Assistant.py",
            "pages/10_Portfolio_Dashboard.py",
            "pages/08_Data_Platform_Health.py",
            "pages/11_Notifications.py",
        ),
        allowed_agents=("market",),
    ),
    PersonaSpec(
        key="asset_manager",
        display_name="Asset Manager",
        full_title="Asset Manager",
        description="Property-level occupancy, monthly rent/NOI performance, and asset watchlist",
        icon="👥",
        group_name="property_asset_manager",
        table_specs=(
            ("PROPERTY_PERFORMANCE_TABLE", "workspace.gold.gold_property_performance"),
            ("PROPERTY_MONTHLY_TABLE", "workspace.gold.gold_property_monthly"),
        ),
        allowed_pages=(
            "app.py",
            "pages/02_Property_Intelligence.py",
            "pages/07_AI_Business_Assistant.py",
            "pages/10_Portfolio_Dashboard.py",
            "pages/08_Data_Platform_Health.py",
            "pages/09_Approval_Inbox.py",
            "pages/11_Notifications.py",
        ),
        allowed_agents=("portfolio",),
    ),
    PersonaSpec(
        key="maintenance_capex",
        display_name="Maint & CapEx",
        full_title="Maintenance & CapEx",
        description="Work-order backlogs, completion SLAs, maintenance spend, and CapEx trends",
        icon="🔧",
        group_name="property_maintenance_capex",
        table_specs=(
            ("MAINTENANCE_TABLE", "workspace.gold.gold_maintenance_summary"),
            ("CAPEX_TABLE", "workspace.gold.gold_capex_summary"),
        ),
        allowed_pages=(
            "app.py",
            "pages/04_Maintenance_Intelligence.py",
            "pages/05_Investment_CapEx.py",
            "pages/07_AI_Business_Assistant.py",
            "pages/10_Portfolio_Dashboard.py",
            "pages/08_Data_Platform_Health.py",
            "pages/09_Approval_Inbox.py",
            "pages/11_Notifications.py",
        ),
        allowed_agents=("maintenance", "capex"),
    ),
)

PERSONA_BY_KEY: Dict[str, PersonaSpec] = {p.key: p for p in PERSONAS}
PERSONA_BY_GROUP: Dict[str, PersonaSpec] = {p.group_name: p for p in PERSONAS}
PERSONA_BY_DISPLAY: Dict[str, PersonaSpec] = {p.display_name: p for p in PERSONAS}
PERSONA_BY_TITLE: Dict[str, PersonaSpec] = {p.full_title: p for p in PERSONAS}

_GROUP_CACHE_TTL_SECONDS = 120.0


@dataclass(frozen=True)
class GroupResolutionResult:
    """Result of resolving Databricks account-level group membership for an identity."""

    groups: Tuple[str, ...]
    method: str
    denial_reason: Optional[str] = None


@dataclass(frozen=True)
class AuthorizationContext:
    """Server-side validated authorization context for the current request."""

    identity: UserIdentity
    authorized_groups: Tuple[str, ...]
    authorized_personas: Tuple[PersonaSpec, ...]
    active_persona: Optional[PersonaSpec]
    allowed_pages: FrozenSet[str]
    allowed_tables: FrozenSet[str]
    allowed_agents: FrozenSet[str]
    resolution_method: str
    denial_reason: Optional[str] = None
    tamper_detected: bool = False

    @property
    def is_authorized(self) -> bool:
        """Return True when the authenticated user holds at least one authorized persona."""
        return self.identity.is_authenticated and len(self.authorized_personas) > 0


def _to_bool(value: object) -> bool:
    """Safely coerce Databricks SQL boolean/string/numeric cell into Python bool."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    return str(value).strip().lower() in {"true", "1", "t", "yes"}


def _build_group_membership_sql() -> str:
    """Build a parameterized-safe read-only SQL check for known account groups."""
    select_parts = [
        f"is_account_group_member('{p.group_name}') AS {p.group_name}"
        for p in PERSONAS
    ]
    return "SELECT " + ", ".join(select_parts)


def resolve_user_groups(
    identity: UserIdentity,
    use_session_cache: bool = True,
) -> GroupResolutionResult:
    """Determine authorized Databricks account-level groups for the authenticated user."""
    if not identity.is_authenticated:
        return GroupResolutionResult(
            groups=(),
            method="unauthenticated",
            denial_reason="Authenticated Databricks user identity was not detected in request headers.",
        )

    if identity.auth_source == "local_dev":
        raw_groups = os.getenv("LOCAL_DEV_USER_GROUPS", "")
        matched = tuple(
            g.strip()
            for g in raw_groups.split(",")
            if g.strip() in PERSONA_BY_GROUP
        )
        denial = (
            None
            if matched
            else "No authorized persona groups configured in LOCAL_DEV_USER_GROUPS."
        )
        return GroupResolutionResult(
            groups=matched,
            method="local_dev",
            denial_reason=denial,
        )

    if not identity.access_token:
        return GroupResolutionResult(
            groups=(),
            method="missing_obo_token",
            denial_reason=(
                "User OBO access token (x-forwarded-access-token) is unavailable. "
                "Enable User Authorization on the Databricks App."
            ),
        )

    cache_slot = "_authz_group_cache"
    now = time.time()
    if use_session_cache:
        try:
            cached = st.session_state.get(cache_slot)
            if (
                isinstance(cached, dict)
                and cached.get("cache_key") == identity.cache_key
                and (now - float(cached.get("ts", 0.0))) < _GROUP_CACHE_TTL_SECONDS
            ):
                groups = tuple(cached.get("groups", ()))
                return GroupResolutionResult(
                    groups=groups,
                    method=str(cached.get("method", "sql_is_account_group_member")),
                    denial_reason=cached.get("denial_reason"),
                )
        except Exception:
            pass

    started = time.perf_counter()
    try:
        df = run_query(
            _build_group_membership_sql(),
            access_token=identity.access_token,
            require_obo=True,
        )
        matched_groups: List[str] = []
        if not df.empty:
            row = df.iloc[0]
            for persona in PERSONAS:
                col = persona.group_name
                if col in df.columns and _to_bool(row[col]):
                    matched_groups.append(col)

        groups_tuple = tuple(matched_groups)
        denial = (
            None
            if groups_tuple
            else "Your Databricks account is not a member of any authorized Property Intelligence group."
        )
        result = GroupResolutionResult(
            groups=groups_tuple,
            method="sql_is_account_group_member",
            denial_reason=denial,
        )
        record_event(
            category="authz",
            target=identity.cache_key[:10],
            status="ok" if groups_tuple else "warning",
            duration_ms=(time.perf_counter() - started) * 1000.0,
            detail=f"method=sql groups={len(groups_tuple)}",
        )
        if use_session_cache:
            try:
                st.session_state[cache_slot] = {
                    "cache_key": identity.cache_key,
                    "ts": now,
                    "groups": list(groups_tuple),
                    "method": result.method,
                    "denial_reason": result.denial_reason,
                }
            except Exception:
                pass
        return result
    except Exception as exc:
        err_msg = sanitize_sql_error(exc)
        method = (
            "missing_sql_scope"
            if "scope" in err_msg.lower()
            else "sql_group_lookup_failed"
        )
        record_event(
            category="authz",
            target=identity.cache_key[:10],
            status="error",
            duration_ms=(time.perf_counter() - started) * 1000.0,
            detail=f"method={method} err={type(exc).__name__}",
        )
        return GroupResolutionResult(
            groups=(),
            method=method,
            denial_reason=err_msg,
        )


def _match_persona(candidate: Optional[str]) -> Optional[PersonaSpec]:
    """Match a persona key, display label, or full title to a PersonaSpec."""
    if not candidate:
        return None
    cleaned = str(candidate).strip()
    return (
        PERSONA_BY_KEY.get(cleaned)
        or PERSONA_BY_DISPLAY.get(cleaned)
        or PERSONA_BY_TITLE.get(cleaned)
    )


def resolve_authorization(
    identity: Optional[UserIdentity] = None,
    requested_persona: Optional[str] = None,
    use_session_cache: bool = True,
) -> AuthorizationContext:
    """Resolve authenticated user identity, authorized personas, and active persona safely.

    Always validates requested or session-stored persona against server-resolved groups.
    """
    resolved_identity = identity or get_authenticated_user()
    group_res = resolve_user_groups(
        resolved_identity, use_session_cache=use_session_cache
    )

    authorized_personas = tuple(
        PERSONA_BY_GROUP[g] for g in group_res.groups if g in PERSONA_BY_GROUP
    )

    allowed_pages_set = set()
    allowed_tables_set = set()
    allowed_agents_set = set()
    for p in authorized_personas:
        allowed_pages_set.update(p.allowed_pages)
        allowed_tables_set.update(p.tables)
        allowed_agents_set.update(p.allowed_agents)

    candidate_name = requested_persona
    if candidate_name is None:
        try:
            candidate_name = st.session_state.get("ai_active_persona")
        except Exception:
            candidate_name = None

    active_persona: Optional[PersonaSpec] = None
    tamper_detected = False

    if authorized_personas:
        matched = _match_persona(candidate_name)
        if matched is not None and matched in authorized_personas:
            active_persona = matched
        else:
            if candidate_name is not None and str(candidate_name).strip():
                tamper_detected = True
                record_event(
                    category="authz",
                    target=resolved_identity.cache_key[:10],
                    status="warning",
                    duration_ms=0.0,
                    detail="unauthorized_persona_override_blocked",
                )
            active_persona = authorized_personas[0]

        try:
            st.session_state["ai_active_persona"] = active_persona.display_name
        except Exception:
            pass
    else:
        if candidate_name is not None and str(candidate_name).strip():
            tamper_detected = True
        try:
            st.session_state.pop("ai_active_persona", None)
        except Exception:
            pass

    return AuthorizationContext(
        identity=resolved_identity,
        authorized_groups=group_res.groups,
        authorized_personas=authorized_personas,
        active_persona=active_persona,
        allowed_pages=frozenset(allowed_pages_set),
        allowed_tables=frozenset(allowed_tables_set),
        allowed_agents=frozenset(allowed_agents_set),
        resolution_method=group_res.method,
        denial_reason=group_res.denial_reason,
        tamper_detected=tamper_detected,
    )


def is_persona_authorized(auth_ctx: AuthorizationContext, persona_identifier: str) -> bool:
    """Return True if the specified persona key/label/title is authorized in auth_ctx."""
    if not auth_ctx.is_authorized:
        return False
    matched = _match_persona(persona_identifier)
    return matched is not None and matched in auth_ctx.authorized_personas


def is_page_authorized(auth_ctx: AuthorizationContext, page_path: str) -> bool:
    """Return True if page_path is authorized for the user's validated roles."""
    return auth_ctx.is_authorized and page_path in auth_ctx.allowed_pages


def render_access_denied_panel(
    auth_ctx: AuthorizationContext,
    required_resource: Optional[str] = None,
) -> None:
    """Render a sanitized access-denied panel without leaking tokens, SQL, or PII."""
    from utils.ui import render_empty_state, render_page_header

    detail = auth_ctx.denial_reason or (
        "Your authenticated Databricks account is not authorized to access this workspace view."
    )
    if required_resource and auth_ctx.is_authorized:
        detail = (
            f"Access to '{required_resource}' is restricted to authorized personas. "
            "Your current Databricks group membership does not include this view."
        )

    render_page_header(
        title="Access Restricted",
        description="Role-based access control enforced via Databricks identity and Unity Catalog.",
        domain_label="Security & Governance",
        status_text="Access Denied",
        status_tone="danger",
    )
    render_empty_state(
        "Authorization Required",
        detail,
        tone="danger",
    )
    st.info(
        "If you believe you should have access, ask a Databricks workspace administrator to "
        "assign your account to one of the authorized persona groups (`property_portfolio_exec`, "
        "`property_market_ops`, `property_asset_manager`, or `property_maintenance_capex`) "
        "and verify the app's `sql` user authorization scope."
    )


def require_authorized_page(
    page_path: str,
    page_label: Optional[str] = None,
) -> AuthorizationContext:
    """Enforce server-side authorization for a Streamlit page; stop immediately if denied."""
    auth_ctx = resolve_authorization()
    if not is_page_authorized(auth_ctx, page_path):
        record_event(
            category="authz",
            target=auth_ctx.identity.cache_key[:10],
            status="warning",
            duration_ms=0.0,
            detail=f"page_denied={page_path}",
        )
        render_access_denied_panel(auth_ctx, required_resource=page_label or page_path)
        st.stop()
    return auth_ctx
