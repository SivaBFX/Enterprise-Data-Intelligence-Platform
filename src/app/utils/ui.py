"""Shared AI Studio UI design system and reusable components."""

from contextlib import contextmanager
import html
from pathlib import Path
from typing import Any, Collection, Dict, Iterable, List, Mapping, Optional

import pandas as pd
import streamlit as st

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
        "text": TOKENS["danger"],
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

TOP_NAV_ITEMS = [
    ("Executive Overview", "app.py", ":material/dashboard:"),
    ("Performance Analytics", "pages/06_Performance_Analytics.py", ":material/insights:"),
    ("Data & Platform Health", "pages/08_Data_Platform_Health.py", ":material/health_and_safety:"),
]

DOMAIN_NAV_ITEMS = [
    ("Executive Overview", "app.py", ":material/dashboard:"),
    ("Property Intelligence", "pages/02_Property_Intelligence.py", ":material/apartment:"),
    ("Market Intelligence", "pages/03_Market_Intelligence.py", ":material/public:"),
    ("Maintenance Intelligence", "pages/04_Maintenance_Intelligence.py", ":material/build:"),
    ("Investment & CapEx", "pages/05_Investment_CapEx.py", ":material/account_balance:"),
]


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


def _render_nav_item(
    label: str,
    page_path: Optional[str],
    icon: str,
) -> None:
    """Render a baseline-aligned page link when available, or a planned pill otherwise."""
    if _page_exists(page_path):
        st.page_link(page_path, label=label)
        return

    _render_html(
        f'<div class="ai-nav-pill-planned" title="Scheduled in upcoming milestone">'
        f'<span>{_escape(label)}</span>'
        f'<span class="ai-nav-soon-tag">Planned</span>'
        f"</div>"
    )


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

        for group in SIDEBAR_NAV_GROUPS:
            visible_items = (
                [item for item in group["items"] if item[1] in allowed_set]
                if allowed_set is not None
                else list(group["items"])
            )
            if not visible_items:
                continue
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

        _render_html(
            '<div class="saas-sidebar-footer">'
            '<svg width="100%" height="40" viewBox="0 0 200 40" fill="none" xmlns="http://www.w3.org/2000/svg">'
            f'<rect x="8" y="18" width="14" height="22" rx="1" fill="{TOKENS["skyline-fill"]}" stroke="{TOKENS["skyline-stroke"]}" stroke-opacity="0.5" stroke-width="1"/>'
            f'<rect x="26" y="9" width="20" height="31" rx="1" fill="{TOKENS["skyline-fill"]}" stroke="{TOKENS["skyline-stroke"]}" stroke-opacity="0.6" stroke-width="1"/>'
            f'<rect x="50" y="14" width="16" height="26" rx="1" fill="{TOKENS["skyline-fill"]}" stroke="{TOKENS["skyline-stroke"]}" stroke-opacity="0.45" stroke-width="1"/>'
            f'<rect x="70" y="5" width="24" height="35" rx="1.5" fill="{TOKENS["skyline-highlight"]}" stroke="{TOKENS["skyline-dot"]}" stroke-opacity="0.7" stroke-width="1"/>'
            f'<path d="M82 2 L82 5" stroke="{TOKENS["skyline-dot"]}" stroke-width="1.5"/>'
            f'<rect x="98" y="13" width="18" height="27" rx="1" fill="{TOKENS["skyline-fill"]}" stroke="{TOKENS["skyline-stroke"]}" stroke-opacity="0.5" stroke-width="1"/>'
            f'<rect x="120" y="8" width="22" height="32" rx="1" fill="{TOKENS["skyline-fill"]}" stroke="{TOKENS["skyline-stroke"]}" stroke-opacity="0.6" stroke-width="1"/>'
            f'<rect x="146" y="16" width="16" height="24" rx="1" fill="{TOKENS["skyline-fill"]}" stroke="{TOKENS["skyline-stroke"]}" stroke-opacity="0.45" stroke-width="1"/>'
            f'<circle cx="36" cy="15" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.75"/>'
            f'<circle cx="36" cy="21" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.75"/>'
            f'<circle cx="36" cy="27" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.75"/>'
            f'<circle cx="78" cy="12" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.85"/>'
            f'<circle cx="86" cy="12" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.85"/>'
            f'<circle cx="78" cy="18" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.85"/>'
            f'<circle cx="86" cy="18" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.85"/>'
            f'<circle cx="78" cy="24" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.85"/>'
            f'<circle cx="86" cy="24" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.85"/>'
            f'<circle cx="127" cy="14" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.8"/>'
            f'<circle cx="135" cy="14" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.8"/>'
            f'<circle cx="127" cy="20" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.8"/>'
            f'<circle cx="135" cy="20" r="1.1" fill="{TOKENS["skyline-dot"]}" fill-opacity="0.8"/>'
            '</svg>'
            '<div class="saas-sidebar-tagline">'
            '<div>Smarter Insights.</div>'
            '<div>Greater Impact.</div>'
            '</div>'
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
    crumbs_html = f" <span style='color:{TOKENS['border-strong']};margin:0 6px;font-size:0.80rem;'>/</span> ".join(
        f"<span style='color:{TOKENS['ink']};font-weight:650;'>{_escape(c)}</span>" if i == len(crumbs) - 1
        else f"<span style='color:{TOKENS['secondary']};font-weight:450;'>{_escape(c)}</span>"
        for i, c in enumerate(crumbs)
    )

    home_svg = (
        f'<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="{TOKENS["secondary"]}" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
        'style="margin-right:6px;vertical-align:-2px;">'
        '<path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path>'
        '<polyline points="9 22 9 12 15 12 15 22"></polyline>'
        '</svg>'
    )

    with st.container():
        left_col, right_col = st.columns([2.55, 1.45])
        with left_col:
            _render_html(
                f'<div style="display:flex;align-items:center;min-height:32px;font-size:0.80rem;">'
                f'{home_svg} {crumbs_html}'
                f'</div>'
            )
        with right_col:
            r1, r2 = st.columns([2.3, 0.7])
            with r1:
                safe_key = "".join(ch if ch.isalnum() else "_" for ch in current_page)
                sync_label = f"● {status_text} 🔄" if status_text else "● Live Sync 🔄"
                if st.button(sync_label, key=f"top_sync_{safe_key}", width="stretch"):
                    if hasattr(st, "cache_data") and hasattr(st.cache_data, "clear"):
                        st.cache_data.clear()
                    st.rerun()
            with r2:
                tooltip_parts = [p for p in (user_display, active_role_label) if p]
                tooltip_attr = (
                    f' title="{_escape(" · ".join(tooltip_parts))}"'
                    if tooltip_parts
                    else ""
                )
                _render_html(
                    f'<div style="display:flex;align-items:center;justify-content:flex-end;height:32px;">'
                    f'<div class="top-nav-avatar"{tooltip_attr}>{_escape(user_initials)} <span class="top-nav-avatar-chevron">▼</span></div>'
                    f'</div>'
                )

    _render_html('<div style="height:4px;"></div>')


def render_alert_panel(
    alerts: List[Mapping[str, Any]],
    title: str = "Requires Attention",
    subtitle: str = "Operational and financial exceptions identified from Gold data",
) -> None:
    """Render IMMODESK-style actionable alert panel with severity tags and drill-downs."""
    with st.container(border=True):
        st.markdown(
            f'<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">'
            f'<div>'
            f'<strong style="font-size:0.95rem;color:{TOKENS["ink"]};">{_escape(title)}</strong>'
            f'<div style="font-size:0.78rem;color:{TOKENS["secondary"]};">{_escape(subtitle)}</div>'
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
                f'<div style="background:{TOKENS["surface"]};border:1px solid {TOKENS["border"]};border-left:4px solid {_get_tone(tone)["accent"]};'
                f'border-radius:8px;padding:0.75rem 0.9rem;margin-bottom:8px;">'
                f'<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">'
                f'<strong style="font-size:0.86rem;color:{TOKENS["ink"]};">{_escape(alert.get("title", ""))}</strong>'
                f'{badge}'
                f'</div>'
                f'<div style="font-size:0.78rem;color:{TOKENS["secondary"]};margin-bottom:6px;">{_escape(alert.get("explanation", ""))}</div>'
                f'<div style="font-size:0.74rem;color:{TOKENS["ink"]};font-weight:600;">{_escape(alert.get("metric_info", ""))}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )
            if _page_exists(page_target):
                st.page_link(page_target, label=page_label, icon=":material/arrow_forward:")


def render_quick_actions(actions: List[Mapping[str, Any]]) -> None:
    """Render IMMODESK/UnitStack-style quick action shortcuts."""
    with st.container(border=True):
        st.markdown(
            '<div style="margin-bottom:8px;">'
            f'<strong style="font-size:0.92rem;color:{TOKENS["ink"]};">Quick Actions</strong>'
            f'<div style="font-size:0.76rem;color:{TOKENS["secondary"]};">Direct navigation to key operational workflows</div>'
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


def kpi_card_html(
    label: str,
    value: str,
    delta: Optional[str] = None,
    delta_tone: str = "neutral",
    caption: Optional[str] = None,
    icon: Optional[str] = None,
    source_table: Optional[str] = None,
) -> str:
    """Build HTML for a single enterprise KPI card styled after the minimal light reference."""
    delta_html = status_badge_html(delta, tone=delta_tone) if delta else ""
    icon_chip = (
        f'<span class="ai-kpi-circle-icon">{_escape(icon)}</span>'
        if icon
        else ""
    )
    caption_text = f'<span class="ai-kpi-caption">{_escape(caption)}</span>' if caption else ""
    footer_content = f'<div class="ai-kpi-footer">{caption_text}{icon_chip}</div>'

    return (
        '<div class="ai-kpi-card">'
        '<div class="ai-kpi-top">'
        f'<div class="ai-kpi-label">{_escape(label)}</div>'
        f"{delta_html}"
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
