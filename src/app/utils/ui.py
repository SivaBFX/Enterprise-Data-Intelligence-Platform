"""Shared AI Studio UI design system and reusable components."""

from contextlib import contextmanager
import html
import re
from pathlib import Path
from typing import Any, Collection, Dict, Iterable, List, Mapping, Optional

import pandas as pd
import streamlit as st

from utils.cache_registry import clear_data_caches
from utils.theme import TOKENS, get_theme_css
# Backward compatibility wrappers for older Streamlit runtimes (e.g., Databricks Apps)
# where st.button() does not accept the 'icon' keyword argument (added in Streamlit 1.38).
_orig_st_button = st.button


def _safe_st_button(label: str, *args: Any, **kwargs: Any) -> bool:
    try:
        return _orig_st_button(label, *args, **kwargs)
    except TypeError as err:
        if "icon" in kwargs and "unexpected keyword argument 'icon'" in str(err):
            kwargs.pop("icon", None)
            return _orig_st_button(label, *args, **kwargs)
        if "width" in kwargs and "unexpected keyword argument 'width'" in str(err):
            kwargs.pop("width", None)
            return _orig_st_button(label, *args, **kwargs)
        raise


st.button = _safe_st_button

_orig_st_page_link = getattr(st, "page_link", None)
if _orig_st_page_link is not None:

    def _safe_st_page_link(page: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return _orig_st_page_link(page, *args, **kwargs)
        except TypeError as err:
            if "icon" in kwargs and "unexpected keyword argument 'icon'" in str(err):
                kwargs.pop("icon", None)
                return _orig_st_page_link(page, *args, **kwargs)
            raise

    st.page_link = _safe_st_page_link

APP_ROOT = Path(__file__).resolve().parent.parent

# Centralized tone palette for status badges, KPI deltas, and insight cards.
# Derived from theme.TOKENS — the single palette source.
TONE_STYLES = {
    "success": {
        "bg": TOKENS["success-soft"],
        "border": TOKENS["success-border"],
        "text": TOKENS["success"],
        "dot": TOKENS["success"],
        "accent": TOKENS["success"],
    },
    "warning": {
        "bg": TOKENS["warning-soft"],
        "border": TOKENS["warning-border"],
        "text": TOKENS["warning-text"],
        "dot": TOKENS["warning"],
        "accent": TOKENS["warning"],
    },
    "danger": {
        "bg": TOKENS["danger-soft"],
        "border": TOKENS["danger-border"],
        "text": TOKENS["danger-text"],
        "dot": TOKENS["danger"],
        "accent": TOKENS["danger"],
    },
    "info": {
        "bg": TOKENS["info-soft"],
        "border": TOKENS["info-border"],
        "text": TOKENS["info-text"],
        "dot": TOKENS["info"],
        "accent": TOKENS["info"],
    },
    "neutral": {
        "bg": TOKENS["neutral-soft"],
        "border": TOKENS["neutral-border"],
        "text": TOKENS["neutral-text"],
        "dot": TOKENS["neutral-dot"],
        "accent": TOKENS["neutral-dot"],
    },
}

SIDEBAR_NAV_GROUPS = [
    {
        "group": "OVERVIEW",
        "items": [
            ("Executive Overview", "app.py", ":material/dashboard:"),
        ],
    },
    {
        "group": "PORTFOLIO INTELLIGENCE",
        "items": [
            ("Property Intelligence", "pages/02_Property_Intelligence.py", ":material/apartment:"),
            ("Market Intelligence", "pages/03_Market_Intelligence.py", ":material/public:"),
            ("Maintenance Intelligence", "pages/04_Maintenance_Intelligence.py", ":material/build:"),
            ("Investment & CapEx", "pages/05_Investment_CapEx.py", ":material/account_balance:"),
        ],
    },
    {
        "group": "ANALYTICS & AI",
        "items": [
            ("Performance Analytics", "pages/06_Performance_Analytics.py", ":material/insights:"),
            ("AI Business Assistant", "pages/07_AI_Business_Assistant.py", ":material/auto_awesome:"),
        ],
    },
    {
        "group": "GOVERNANCE",
        "items": [
            ("Approval Inbox", "pages/09_Approval_Inbox.py", ":material/approval:"),
        ],
    },
    {
        "group": "SYSTEM & HEALTH",
        "items": [
            ("Data & Platform Health", "pages/08_Data_Platform_Health.py", ":material/health_and_safety:"),
        ],
    },
]

ALL_SAAS_PAGES = [item for group in SIDEBAR_NAV_GROUPS for item in group["items"]]

# Application version surfaced in the sidebar footer and user menu.
APP_VERSION = "2.1.0"


def _escape(value: object) -> str:
    """Escape dynamic text before embedding into HTML."""
    return html.escape(str(value), quote=True)


def _page_exists(relative_path: Optional[str]) -> bool:
    """Return True when a Streamlit page file exists relative to src/app."""
    if not relative_path:
        return False
    return (APP_ROOT / relative_path).is_file()


def _get_tone(tone: str) -> dict:
    """Return color tokens for a semantic tone with safe neutral fallback."""
    return TONE_STYLES.get(tone, TONE_STYLES["neutral"])


def _render_html(markup: str) -> None:
    """Render HTML without leading indentation so Markdown never treats it as code."""
    cleaned = "\n".join(line.lstrip() for line in markup.splitlines()).strip()
    st.markdown(cleaned, unsafe_allow_html=True)


def apply_theme() -> None:
    """Inject the consolidated EDIP design-system stylesheet (utils/theme.py)."""
    _render_html(get_theme_css())


def status_badge_html(label: str, tone: str = "neutral") -> str:
    """Return HTML for a consistent, accessible status badge."""
    palette = _get_tone(tone)
    return (
        f'<span class="ai-badge" style="background:{palette["bg"]};'
        f'border-color:{palette["border"]};color:{palette["text"]};">'
        f'<span class="ai-badge-dot" style="background:{palette["dot"]};"></span>'
        f"{_escape(label)}</span>"
    )


def render_status_badge(label: str, tone: str = "neutral") -> None:
    """Render a consistent status badge."""
    _render_html(status_badge_html(label, tone=tone))


def render_sidebar(
    active_page: str = "Executive Overview",
    allowed_pages: Optional[Collection[str]] = None,
) -> None:
    """Render the minimal light enterprise sidebar navigation, optionally filtered by role."""
    allowed_set = set(allowed_pages) if allowed_pages is not None else None
    with st.sidebar:
        _render_html(
            '<div class="saas-sidebar-brand">'
            '<div class="saas-brand-icon">'
            f'<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="{TOKENS["surface"]}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">'
            '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path>'
            '<polyline points="9 22 9 12 15 12 15 22"></polyline>'
            '</svg>'
            '</div>'
            '<div>'
            '<div class="saas-brand-title">Property Intelligence</div>'
            '<div class="saas-brand-subtitle">Enterprise SaaS · Databricks</div>'
            '</div>'
            '</div>'
        )

        search_query = st.text_input(
            "Search pages",
            key="workspace_nav_search",
            placeholder="Search pages",
            label_visibility="collapsed",
        ).strip().casefold()

        any_match = False
        for group in SIDEBAR_NAV_GROUPS:
            visible_items = (
                [item for item in group["items"] if item[1] in allowed_set]
                if allowed_set is not None
                else list(group["items"])
            )
            if search_query:
                visible_items = [
                    item for item in visible_items if search_query in item[0].casefold()
                ]
            if not visible_items:
                continue
            any_match = True
            _render_html(f'<div class="saas-nav-group-label">{_escape(group["group"])}</div>')
            for label, path, icon in visible_items:
                if _page_exists(path):
                    st.page_link(path, label=label, icon=icon)
                else:
                    _render_html(
                        '<div class="ai-nav-pill-planned">'
                        f'<span>{_escape(label)}</span>'
                        '<span class="ai-nav-soon-tag">Planned</span>'
                        f'</div>'
                    )

        if search_query and not any_match:
            _render_html('<div class="saas-nav-empty">No matching pages</div>')

        _render_html(
            '<div class="ai-sidebar-foot">'
            '<span>EDIP Platform</span>'
            f'<span>v{APP_VERSION}</span>'
            '</div>'
        )


def render_top_navigation(
    breadcrumbs: Optional[List[str]] = None,
    current_page: str = "Executive Overview",
    status_text: Optional[str] = "Gold Layer · Live Sync",
    status_tone: str = "success",
    user_initials: str = "SM",
    user_display: Optional[str] = None,
    active_role_label: Optional[str] = None,
) -> None:
    """Render the crisp minimal SaaS top navigation bar with breadcrumbs and utility controls."""
    crumbs = breadcrumbs or ["Residential Property Intelligence", current_page]
    crumbs_html = " ".join(
        (
            f'<span class="ai-crumb-current">{_escape(c)}</span>'
            if i == len(crumbs) - 1
            else f'<span class="ai-crumb">{_escape(c)}</span><span class="ai-crumb-sep">/</span>'
        )
        for i, c in enumerate(crumbs)
    )

    home_svg = (
        '<svg class="ai-crumb-home" width="14" height="14" viewBox="0 0 24 24" fill="none" '
        'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
        'aria-hidden="true">'
        '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path>'
        '<polyline points="9 22 9 12 15 12 15 22"></polyline>'
        '</svg>'
    )

    with st.container():
        left_col, right_col = st.columns([2.55, 1.45])
        with left_col:
            _render_html(f'<div class="ai-breadcrumb">{home_svg} {crumbs_html}</div>')
        with right_col:
            r1, r2 = st.columns([2.3, 0.7])
            with r1:
                safe_key = "".join(ch if ch.isalnum() else "_" for ch in current_page)
                if st.button(
                    "Refresh",
                    icon=":material/sync:",
                    key=f"top_sync_{safe_key}",
                    width="stretch",
                    help=status_text or "Reload the latest Gold data",
                ):
                    clear_data_caches()
                    st.rerun()
            with r2:
                tooltip_parts = [p for p in (user_display, active_role_label) if p]
                popover_fn = getattr(st, "popover", None)
                if popover_fn is not None:
                    with popover_fn(
                        user_initials,
                        icon=":material/account_circle:",
                        help=" · ".join(tooltip_parts) if tooltip_parts else "Account",
                    ):
                        _render_html(
                            '<div class="ai-user-menu">'
                            f'<div class="ai-user-name">{_escape(user_display or user_initials)}</div>'
                            f'<div class="ai-user-role">{_escape(active_role_label or "Signed in via Databricks OBO")}</div>'
                            '</div>'
                        )
                        st.caption(f"EDIP Property Intelligence · v{APP_VERSION}")
                        st.caption("Data is scoped to your authorized Databricks groups.")
                else:
                    tooltip_attr = (
                        f' title="{_escape(" · ".join(tooltip_parts))}"'
                        if tooltip_parts
                        else ""
                    )
                    _render_html(
                        f'<div class="ai-topnav-user">'
                        f'<div class="top-nav-avatar"{tooltip_attr}>{_escape(user_initials)}</div>'
                        f'</div>'
                    )

    _render_html('<div class="ai-topbar-spacer"></div>')


def render_alert_panel(
    alerts: List[Mapping[str, Any]],
    title: str = "Requires Attention",
    subtitle: str = "Operational and financial exceptions identified from Gold data",
) -> None:
    """Render IMMODESK-style actionable alert panel with severity tags and drill-downs."""
    with st.container(border=True):
        st.markdown(
            f'<div class="ai-alert-panel-head">'
            f'<div>'
            f'<strong class="ai-alert-panel-title">{_escape(title)}</strong>'
            f'<div class="ai-alert-panel-sub">{_escape(subtitle)}</div>'
            f'</div>'
            f'{status_badge_html(f"{len(alerts)} Active", tone="danger" if alerts else "success")}'
            f'</div>',
            unsafe_allow_html=True,
        )

        if not alerts:
            render_empty_state("All Systems Normal", "No portfolio thresholds or operational exceptions detected.", tone="success")
            return

        for alert in alerts:
            severity = str(alert.get("severity", "WARNING")).upper()
            tone = "danger" if severity == "CRITICAL" else ("warning" if severity == "WARNING" else "info")
            badge = status_badge_html(severity, tone=tone)
            page_target = str(alert.get("page_path", "app.py"))
            page_label = str(alert.get("page_label", "View Details"))

            st.markdown(
                f'<div class="ai-alert-row tone-{tone}">'
                f'<div class="ai-alert-head">'
                f'<strong class="ai-alert-title">{_escape(alert.get("title", ""))}</strong>'
                f'{badge}'
                f'</div>'
                f'<div class="ai-alert-body">{_escape(alert.get("explanation", ""))}</div>'
                f'<div class="ai-alert-metric">{_escape(alert.get("metric_info", ""))}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )
            if _page_exists(page_target):
                st.page_link(page_target, label=page_label, icon=":material/arrow_forward:")


def render_quick_actions(actions: List[Mapping[str, Any]]) -> None:
    """Render IMMODESK/UnitStack-style quick action shortcuts."""
    with st.container(border=True):
        st.markdown(
            '<div class="ai-alert-panel-head">'
            f'<strong class="ai-alert-panel-title">Quick Actions</strong>'
            f'<div class="ai-alert-panel-sub">Direct navigation to key operational workflows</div>'
            '</div>',
            unsafe_allow_html=True,
        )
        cols = st.columns(len(actions))
        for col, action in zip(cols, actions):
            with col:
                page_path = str(action.get("page_path", "app.py"))
                label = str(action.get("label", "Action"))
                icon = str(action.get("icon", ":material/arrow_forward:"))
                if _page_exists(page_path):
                    st.page_link(page_path, label=label, icon=icon)


def render_header(
    active_page: str = "Portfolio",
    active_section: str = "Today",
    user_name: Optional[str] = None,
    user_role: Optional[str] = None,
    user_initials: Optional[str] = None,
    allowed_pages: Optional[Collection[str]] = None,
) -> None:
    """Render the enterprise SaaS shell: light sidebar + top navigation."""
    render_sidebar(active_page=active_page, allowed_pages=allowed_pages)
    render_top_navigation(
        breadcrumbs=["Residential Property Intelligence", active_page],
        current_page=active_page,
        user_initials=user_initials or "SM",
        user_display=user_name,
        active_role_label=user_role,
    )


def render_page_header(
    title: str,
    description: str = "",
    domain_label: Optional[str] = None,
    reporting_period: Optional[str] = None,
    status_text: Optional[str] = None,
    status_tone: str = "success",
) -> None:
    """Render a consistent enterprise page header with optional period and status."""
    eyebrow_html = (
        f'<div class="ai-page-eyebrow">{_escape(domain_label)}</div>'
        if domain_label
        else ""
    )
    desc_html = (
        f'<p class="ai-page-desc">{_escape(description)}</p>'
        if description
        else ""
    )

    meta_parts = []
    if reporting_period:
        meta_parts.append(
            f'<span class="ai-period-pill">{_escape(reporting_period)}</span>'
        )
    if status_text:
        meta_parts.append(status_badge_html(status_text, tone=status_tone))

    meta_html = (
        f'<div class="ai-page-meta">{"".join(meta_parts)}</div>'
        if meta_parts
        else ""
    )

    _render_html(
        '<div class="ai-page-header">'
        '<div class="ai-page-header-main">'
        f"{eyebrow_html}"
        f'<h1 class="ai-page-title">{_escape(title)}</h1>'
        f"{desc_html}"
        "</div>"
        f"{meta_html}"
        "</div>"
    )


def render_section_header(
    title: str,
    subtitle: Optional[str] = None,
    badge: Optional[str] = None,
    badge_tone: str = "neutral",
    compact: bool = False,
) -> None:
    """Render a reusable section heading with optional subtitle and badge."""
    sub_html = (
        f'<div class="ai-section-subtitle">{_escape(subtitle)}</div>'
        if subtitle
        else ""
    )
    badge_html = status_badge_html(badge, tone=badge_tone) if badge else ""
    compact_cls = " compact" if compact else ""

    _render_html(
        f'<div class="ai-section-header{compact_cls}">'
        "<div>"
        f'<div class="ai-section-title">{_escape(title)}</div>'
        f"{sub_html}"
        "</div>"
        f"{badge_html}"
        "</div>"
    )


def _kpi_icon_html(icon: str) -> str:
    """Render a KPI icon chip — Material Symbols name or literal glyph fallback."""
    if re.fullmatch(r"[a-z][a-z0-9_]*", str(icon)):
        return (
            '<span class="ai-kpi-circle-icon material-symbol" aria-hidden="true">'
            f"{_escape(icon)}</span>"
        )
    return f'<span class="ai-kpi-circle-icon" aria-hidden="true">{_escape(icon)}</span>'


def kpi_card_html(
    label: str,
    value: str,
    delta: Optional[str] = None,
    delta_tone: str = "neutral",
    caption: Optional[str] = None,
    icon: Optional[str] = None,
    note: Optional[str] = None,
    source_table: Optional[str] = None,
) -> str:
    """Build HTML for a single enterprise KPI card styled after the minimal light reference.

    ``delta`` renders as a semantic badge for period-over-period comparisons;
    ``note`` renders as a quiet metadata chip for non-comparison context.
    """
    delta_html = status_badge_html(delta, tone=delta_tone) if delta else ""
    note_html = f'<span class="ai-kpi-note">{_escape(note)}</span>' if note else ""
    icon_chip = _kpi_icon_html(icon) if icon else ""
    caption_text = f'<span class="ai-kpi-caption">{_escape(caption)}</span>' if caption else ""
    footer_content = f'<div class="ai-kpi-footer">{caption_text}{icon_chip}</div>'

    return (
        '<div class="ai-kpi-card">'
        '<div class="ai-kpi-top">'
        f'<div class="ai-kpi-label">{_escape(label)}</div>'
        f'<div class="ai-kpi-badges">{delta_html}{note_html}</div>'
        "</div>"
        f'<div class="ai-kpi-value">{_escape(value)}</div>'
        f"{footer_content}"
        "</div>"
    )


def render_kpi_card(
    label: str,
    value: str,
    delta: Optional[str] = None,
    delta_tone: str = "neutral",
    caption: Optional[str] = None,
    icon: Optional[str] = None,
    note: Optional[str] = None,
    source_table: Optional[str] = None,
) -> None:
    """Render a single KPI card inside any Streamlit layout container."""
    _render_html(
        kpi_card_html(
            label=label,
            value=value,
            delta=delta,
            delta_tone=delta_tone,
            caption=caption,
            icon=icon,
            note=note,
            source_table=source_table,
        )
    )


def render_kpi_row(cards: Iterable[Mapping[str, object]]) -> None:
    """Render a responsive grid of KPI cards from a sequence of card dictionaries."""
    card_markup = "".join(
        kpi_card_html(
            label=str(card.get("label", "")),
            value=str(card.get("value", "")),
            delta=card.get("delta"),
            delta_tone=str(card.get("delta_tone", "neutral")),
            caption=card.get("caption"),
            icon=card.get("icon"),
            note=card.get("note"),
            source_table=card.get("source_table"),
        )
        for card in cards
    )
    _render_html(f'<div class="ai-kpi-grid">{card_markup}</div>')


@contextmanager
def chart_card(
    title: str,
    subtitle: Optional[str] = None,
    badge: Optional[str] = None,
    badge_tone: str = "neutral",
):
    """Context manager wrapping charts or tables inside a styled AI Studio card."""
    with st.container(border=True):
        render_section_header(
            title=title,
            subtitle=subtitle,
            badge=badge,
            badge_tone=badge_tone,
            compact=True,
        )
        yield


def render_insight_card(
    title: str,
    body: str,
    tone: str = "info",
    tag: Optional[str] = None,
) -> None:
    """Render a calculated insight or recommendation card with semantic accent."""
    palette = _get_tone(tone)
    tag_html = status_badge_html(tag, tone=tone) if tag else ""

    _render_html(
        f'<div class="ai-insight-card" style="border-left-color:{palette["accent"]};">'
        '<div class="ai-insight-head">'
        f'<div class="ai-insight-title">{_escape(title)}</div>'
        f"{tag_html}"
        "</div>"
        f'<div class="ai-insight-body">{_escape(body)}</div>'
        "</div>"
    )


def render_empty_state(title: str, message: str, tone: str = "neutral") -> None:
    """Render an accessible empty or informational state panel."""
    badge_html = status_badge_html("Notice", tone=tone)
    _render_html(
        '<div class="ai-empty-state">'
        f'<div style="margin-bottom:0.45rem;">{badge_html}</div>'
        f'<div class="ai-empty-title">{_escape(title)}</div>'
        f'<div class="ai-empty-msg">{_escape(message)}</div>'
        "</div>"
    )


def render_data_gate(
    *,
    title: str,
    description: str,
    domain_label: str,
    status_text: str,
    status_tone: str,
    empty_title: str,
    empty_message: str,
    tone: str = "warning",
) -> None:
    """Render the shared data-unavailable gate for domain pages, then stop the page.

    Used for query errors, permission-pending payloads, and zero-row datasets so
    every page presents these states with identical structure and copy.
    """
    render_page_header(
        title=title,
        description=description,
        domain_label=domain_label,
        status_text=status_text,
        status_tone=status_tone,
    )
    render_empty_state(empty_title, empty_message, tone=tone)
    st.stop()


def render_query_error_state(
    *,
    title: str,
    description: str,
    domain_label: str,
    error_detail: str,
) -> None:
    """Render the shared connection-issue fallback for domain page exception handlers."""
    render_page_header(
        title=title,
        description=description,
        domain_label=domain_label,
        status_text="Connection Issue",
        status_tone="danger",
    )
    st.error(error_detail)


def gold_freshness_badge(freshness: Mapping[str, Any]) -> str:
    """Build the Gold-layer freshness badge label from a dataset payload freshness block."""
    return (
        f"Gold Synced · {freshness['timestamp']}"
        if freshness.get("status") == "available"
        else "Gold Layer Connected"
    )


def pct_change(current: float, previous: float) -> Optional[float]:
    """Compute percentage change safely when previous value is non-zero."""
    if not previous:
        return None
    return ((current - previous) / abs(previous)) * 100.0


def render_formatted_table(
    df: pd.DataFrame,
    column_labels: Mapping[str, str],
    formats: Mapping[str, str],
) -> None:
    """Rename selected columns, apply display formatting, and render a dataframe."""
    renamed = df[list(column_labels.keys())].rename(columns=column_labels)
    try:
        styled = renamed.style.format(formats)
        st.dataframe(styled, width="stretch", hide_index=True)
    except (AttributeError, ImportError):
        formatted = renamed.copy()
        for col, fmt in formats.items():
            if col in formatted.columns:
                formatted[col] = formatted[col].map(
                    lambda val: fmt.format(val) if pd.notna(val) else "—"
                )
        st.dataframe(formatted, width="stretch", hide_index=True)
