"""Shared AI Studio UI design system and reusable components."""

from contextlib import contextmanager
import html
from pathlib import Path
from typing import Any, Collection, Dict, Iterable, List, Mapping, Optional

import pandas as pd
import streamlit as st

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
TONE_STYLES = {
    "success": {
        "bg": "#EBF8F0",
        "border": "#B4E3C7",
        "text": "#15803D",
        "dot": "#15803D",
        "accent": "#15803D",
    },
    "warning": {
        "bg": "#FEF7EA",
        "border": "#F8D8A0",
        "text": "#B45309",
        "dot": "#D97706",
        "accent": "#D97706",
    },
    "danger": {
        "bg": "#FEF2F2",
        "border": "#FECACA",
        "text": "#DC2626",
        "dot": "#DC2626",
        "accent": "#DC2626",
    },
    "info": {
        "bg": "#EFF6FF",
        "border": "#BFDBFE",
        "text": "#1D4ED8",
        "dot": "#3478C8",
        "accent": "#3478C8",
    },
    "neutral": {
        "bg": "#F1F5F9",
        "border": "#E2E8F0",
        "text": "#475569",
        "dot": "#64748B",
        "accent": "#64748B",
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
    """Inject the Enterprise SaaS light theme stylesheet with zero header overlap."""
    _render_html(
        """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

/* Inter is the primary enterprise typeface; system stack is the graceful fallback. */
:root {
    --saas-sidebar: #172536;
    --saas-sidebar-border: #223348;
    --saas-sidebar-hover: #1E2F42;
    --saas-sidebar-active: #1E2F42;
    --saas-sidebar-text: #8C9BAE;
    --saas-sidebar-text-hover: #FFFFFF;
    --saas-bg: #F7F9FC;
    --saas-card: #FFFFFF;
    --saas-border: #E2E8F0;
    --saas-border-strong: #CBD5E1;
    --saas-text-primary: #172B4D;
    --saas-text-secondary: #64748B;
    --saas-text-muted: #94A3B8;
    --saas-green: #0F9D83;
    --saas-green-hover: #0C806A;
    --saas-green-soft: #E6F7F3;
    --saas-green-border: #A3E4D7;
    --saas-blue: #3478C8;
    --saas-warning: #D97706;
    --saas-critical: #DC2626;
    --ai-bg: #F7F9FC;
    --ai-surface: #FFFFFF;
    --ai-surface-subtle: #F8FAFC;
    --ai-border: #E2E8F0;
    --ai-border-strong: #CBD5E1;
    --ai-navy: #172B4D;
    --ai-text: #172B4D;
    --ai-body: #334155;
    --ai-muted: #64748B;
    --ai-green: #0F9D83;
    --ai-green-hover: #0C806A;
    --ai-green-soft: #E6F7F3;
    --ai-green-border: #A3E4D7;
    --text-color: #172B4D;
    --background-color: #F7F9FC;
    --secondary-background-color: #FFFFFF;
    --primary-color: #0F9D83;
}

/* Base canvas and typography */
html, body, .stApp,
div[data-testid="stAppViewContainer"],
div[data-testid="stMain"] {
    background-color: var(--ai-bg) !important;
    color: var(--ai-text) !important;
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
}

/* Prevent Streamlit / Databricks Apps top toolbar from overlapping the custom app header */
header[data-testid="stHeader"] {
    background: transparent !important;
    height: 3.25rem !important;
    pointer-events: none;
    z-index: 100 !important;
}

header[data-testid="stHeader"] * {
    pointer-events: auto;
}

header[data-testid="stHeader"] svg,
header[data-testid="stHeader"] button,
header[data-testid="stHeader"] span {
    color: var(--ai-muted) !important;
}

.main .block-container,
div[data-testid="stMainBlockContainer"],
.stMainBlockContainer {
    max-width: 1440px !important;
    padding-top: 4.5rem !important;
    padding-bottom: 2.5rem !important;
    padding-left: 1.75rem !important;
    padding-right: 1.75rem !important;
}

/* Minimal Light Enterprise SaaS Sidebar (~265px width) */
section[data-testid="stSidebar"] {
    background-color: #FFFFFF !important;
    border-right: 1px solid #EAECF0 !important;
}

section[data-testid="stSidebar"]:not([aria-expanded="false"]) {
    min-width: 250px !important;
    max-width: 280px !important;
    width: 268px !important;
}

/* Eliminate the empty gap at the top of the sidebar */
section[data-testid="stSidebar"],
section[data-testid="stSidebar"] > div,
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"],
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] {
    padding-top: 0 !important;
    margin-top: 0 !important;
    background-color: #FFFFFF !important;
}

header[data-testid="stSidebarHeader"],
div[data-testid="stSidebarHeader"] {
    display: flex !important;
    align-items: center !important;
    justify-content: flex-end !important;
    background-color: #FFFFFF !important;
    height: 1.75rem !important;
    min-height: 1.75rem !important;
    padding: 0.2rem 0.65rem 0 0.65rem !important;
    margin: 0 !important;
}

section[data-testid="stSidebar"] > div:first-child,
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"] {
    background-color: #FFFFFF !important;
    padding-left: 0.85rem !important;
    padding-right: 0.85rem !important;
}

section[data-testid="stSidebar"] div[data-testid="stSidebarCollapseButton"] button {
    color: #64748B !important;
}

/* Sidebar branding header */
.saas-sidebar-brand {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 0.75rem 0.45rem 0.85rem 0.45rem;
    border-bottom: 1px solid #EAECF0;
    margin-bottom: 0.65rem;
}

.saas-brand-icon {
    width: 32px;
    height: 32px;
    border-radius: 8px;
    background: #0F9D83;
    color: #ffffff;
    display: flex;
    align-items: center;
    justify-content: center;
    box-shadow: 0 1px 3px rgba(15, 157, 131, 0.2);
    flex-shrink: 0;
}

.saas-brand-title {
    color: #0F172A;
    font-size: 0.90rem;
    font-weight: 700;
    line-height: 1.2;
    letter-spacing: -0.01em;
}

.saas-brand-subtitle {
    color: #059669;
    font-size: 0.63rem;
    font-weight: 650;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-top: 1px;
}

/* Nav group labels: strictly left-aligned */
.saas-nav-group-label {
    color: #94A3B8;
    font-size: 0.64rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    padding: 0.65rem 0.65rem 0.2rem 0.65rem;
    margin-top: 0.15rem;
    text-align: left !important;
}

/* Sidebar navigation links: strictly left-aligned */
section[data-testid="stSidebar"] div[data-testid="stPageLink"] {
    width: 100% !important;
    text-align: left !important;
}

section[data-testid="stSidebar"] div[data-testid="stPageLink"] a {
    background-color: transparent !important;
    border: 1px solid transparent !important;
    border-radius: 6px !important;
    padding: 0.32rem 0.65rem !important;
    min-height: 32px !important;
    height: 32px !important;
    color: #475569 !important;
    text-decoration: none !important;
    display: flex !important;
    align-items: center !important;
    justify-content: flex-start !important;
    text-align: left !important;
    gap: 9px !important;
    width: 100% !important;
    box-shadow: none !important;
    transition: all 0.15s ease !important;
}

section[data-testid="stSidebar"] div[data-testid="stPageLink"] a * {
    text-align: left !important;
    justify-content: flex-start !important;
}

section[data-testid="stSidebar"] div[data-testid="stPageLink"] a p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span {
    color: #475569 !important;
    font-weight: 500 !important;
    font-size: 0.80rem !important;
    text-align: left !important;
    justify-content: flex-start !important;
    margin: 0 !important;
    white-space: nowrap !important;
}

/* Fixed icon alignment column */
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span:first-child,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a svg {
    flex-shrink: 0 !important;
    width: 18px !important;
    min-width: 18px !important;
    text-align: center !important;
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
    margin-right: 2px !important;
}

section[data-testid="stSidebar"] div[data-testid="stPageLink"] a:hover {
    background-color: #F8FAFC !important;
    border-color: #F1F5F9 !important;
}

section[data-testid="stSidebar"] div[data-testid="stPageLink"] a:hover p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a:hover span {
    color: #0F172A !important;
}

/* Active page link in sidebar: soft mint capsule matching reference */
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] {
    background-color: #D1FAE5 !important;
    border: 1px solid #A7F3D0 !important;
    box-shadow: none !important;
    justify-content: flex-start !important;
}

section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] span {
    color: #065F46 !important;
    font-weight: 650 !important;
    text-align: left !important;
}

/* Sidebar planned pills: left aligned */
section[data-testid="stSidebar"] .ai-nav-pill-planned {
    justify-content: flex-start !important;
    text-align: left !important;
    padding-left: 0.65rem !important;
    min-height: 32px !important;
    height: 32px !important;
    border-radius: 6px !important;
    font-size: 0.80rem !important;
}

/* Sidebar bottom graphic and tagline */
.saas-sidebar-footer {
    padding: 1rem 0.5rem 0.5rem 0.5rem;
    margin-top: 1.5rem;
    border-top: 1px solid #EAECF0;
    display: flex;
    flex-direction: column;
    gap: 8px;
}

.saas-sidebar-tagline {
    color: #475569;
    font-size: 0.78rem;
    font-weight: 600;
    line-height: 1.35;
    letter-spacing: -0.01em;
}

/* Top bar avatar badge and live sync button */
.top-nav-avatar {
    width: 26px;
    height: 26px;
    border-radius: 999px;
    background: #0F172A;
    color: #FFFFFF;
    font-size: 0.68rem;
    font-weight: 650;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border: 1px solid #E2E8F0;
    cursor: default;
    gap: 2px;
}

.top-nav-avatar-chevron {
    font-size: 0.50rem;
    color: #94A3B8;
    margin-left: 2px;
}

div.stButton > button[key*="top_sync_"] {
    background-color: #FFFFFF !important;
    color: #059669 !important;
    border: 1px solid #EAECF0 !important;
    border-radius: 999px !important;
    font-size: 0.72rem !important;
    font-weight: 600 !important;
    height: 28px !important;
    min-height: 28px !important;
    padding: 0.15rem 0.65rem !important;
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
    box-shadow: none !important;
}

div.stButton > button[key*="top_sync_"]:hover {
    border-color: #A7F3D0 !important;
    background-color: #ECFDF5 !important;
}

/* Global accessible text contrast */
.stApp p,
.stApp li,
.stApp label,
.stApp td,
.stApp th {
    color: var(--ai-body);
}

.stApp h1,
.stApp h2,
.stApp h3,
.stApp h4,
.stApp h5,
.stApp h6 {
    color: var(--ai-navy) !important;
    letter-spacing: -0.02em;
}

div[data-testid="stMarkdownContainer"] p,
div[data-testid="stMarkdownContainer"] li {
    color: var(--ai-body) !important;
}

div[data-testid="stMarkdownContainer"] strong,
div[data-testid="stMarkdownContainer"] b {
    color: var(--ai-navy) !important;
}

div[data-testid="stMarkdownContainer"] code {
    background-color: var(--ai-surface-subtle);
    color: var(--ai-navy);
    border: 1px solid var(--ai-border);
    border-radius: 5px;
    padding: 0.1rem 0.35rem;
    font-size: 0.82em;
}

div[data-testid="stCaptionContainer"],
div[data-testid="stCaptionContainer"] p,
div[data-testid="stCaptionContainer"] span,
.stCaption {
    color: var(--ai-muted) !important;
    opacity: 1 !important;
}

div[data-testid="stWidgetLabel"],
div[data-testid="stWidgetLabel"] p,
div[data-testid="stWidgetLabel"] label,
div[data-testid="stWidgetLabel"] span {
    color: var(--ai-text) !important;
    font-weight: 600 !important;
    font-size: 0.82rem !important;
}

/* Top header brand & profile avatar */
.ai-brand {
    display: flex;
    align-items: center;
    gap: 11px;
    min-height: 40px;
}

.ai-brand-mark {
    width: 34px;
    height: 34px;
    border-radius: 9px;
    background: var(--ai-green);
    color: #ffffff;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 17px;
    font-weight: 700;
    flex-shrink: 0;
    box-shadow: 0 2px 6px rgba(12, 107, 83, 0.22);
}

.ai-brand-title {
    font-size: 1.05rem;
    font-weight: 700;
    color: var(--ai-navy);
    line-height: 1.15;
    letter-spacing: -0.02em;
}

.ai-brand-subtitle {
    font-size: 0.74rem;
    font-weight: 500;
    color: var(--ai-muted);
    margin-top: 1px;
}

.ai-user-chip {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 9px;
    padding: 2px 4px;
    margin-left: auto;
    width: fit-content;
}

.ai-user-avatar {
    width: 34px;
    height: 34px;
    border-radius: 999px;
    background: var(--ai-navy);
    color: #ffffff;
    font-size: 0.76rem;
    font-weight: 700;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    letter-spacing: 0.03em;
}

.ai-user-meta {
    display: flex;
    flex-direction: column;
    line-height: 1.15;
    text-align: right;
}

.ai-user-name {
    font-size: 0.78rem;
    font-weight: 650;
    color: var(--ai-navy);
}

.ai-user-role {
    font-size: 0.69rem;
    color: var(--ai-muted);
}

.ai-hairline {
    border-top: 1px solid var(--ai-border);
    margin: 0.5rem 0 0.6rem 0;
}

.ai-domain-inline-label {
    color: var(--ai-muted);
    font-size: 0.76rem;
    font-weight: 600;
    min-height: 36px;
    display: flex;
    align-items: center;
    white-space: nowrap;
}

/* Anchors for crisp baseline-aligned navigation rows */
.ai-nav-anchor {
    display: none;
}

div[data-testid="stPageLink"] {
    width: 100%;
}

/* Top workspace navigation: sleek minimalist borderless tabs */
div[data-testid="stVerticalBlock"]:has(#ai-topnav-anchor) div[data-testid="stHorizontalBlock"] div[data-testid="stPageLink"] a {
    width: 100% !important;
    min-height: 36px !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    padding: 0.32rem 0.7rem !important;
    background-color: transparent !important;
    border: 1px solid transparent !important;
    border-radius: 8px !important;
    box-shadow: none !important;
    text-decoration: none !important;
    transition: background-color 0.15s ease, color 0.15s ease;
}

div[data-testid="stVerticalBlock"]:has(#ai-topnav-anchor) div[data-testid="stHorizontalBlock"] div[data-testid="stPageLink"] a p,
div[data-testid="stVerticalBlock"]:has(#ai-topnav-anchor) div[data-testid="stHorizontalBlock"] div[data-testid="stPageLink"] a span {
    color: var(--ai-body) !important;
    font-weight: 550 !important;
    font-size: 0.86rem !important;
}

div[data-testid="stVerticalBlock"]:has(#ai-topnav-anchor) div[data-testid="stHorizontalBlock"] div[data-testid="stPageLink"] a:hover {
    background-color: #eceff4 !important;
    border-color: transparent !important;
}

/* Domain navigation & general page links: clean borderless pills with elevated active pill */
div[data-testid="stMain"] div[data-testid="stPageLink"] a,
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a {
    width: 100% !important;
    min-height: 30px;
    height: 30px;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    gap: 6px;
    padding: 0.18rem 0.65rem !important;
    background-color: transparent !important;
    border: 1px solid transparent !important;
    border-radius: 6px !important;
    color: var(--ai-body) !important;
    text-decoration: none !important;
    box-shadow: none !important;
    transition: all 0.15s ease;
}

div[data-testid="stMain"] div[data-testid="stPageLink"] a p,
div[data-testid="stMain"] div[data-testid="stPageLink"] a span,
div[data-testid="stMain"] div[data-testid="stPageLink"] a div,
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a p,
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a span,
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a div {
    color: var(--ai-body) !important;
    font-weight: 550 !important;
    font-size: 0.78rem !important;
    white-space: nowrap !important;
}

div[data-testid="stMain"] div[data-testid="stPageLink"] a:hover,
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a:hover {
    background-color: #eceff4 !important;
    border-color: transparent !important;
}

div[data-testid="stMain"] div[data-testid="stPageLink"] a:hover p,
div[data-testid="stMain"] div[data-testid="stPageLink"] a:hover span,
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a:hover p,
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a:hover span {
    color: var(--ai-navy) !important;
}

div[data-testid="stMain"] div[data-testid="stPageLink"] a[aria-current="page"],
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a[aria-current="page"] {
    background-color: var(--ai-surface) !important;
    border: 1px solid var(--ai-border) !important;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04) !important;
}

div[data-testid="stMain"] div[data-testid="stPageLink"] a[aria-current="page"] p,
div[data-testid="stMain"] div[data-testid="stPageLink"] a[aria-current="page"] span,
div[data-testid="stMain"] div[data-testid="stPageLink"] a[aria-current="page"] div,
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a[aria-current="page"] p,
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a[aria-current="page"] span,
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a[aria-current="page"] div {
    color: var(--ai-navy) !important;
    font-weight: 650 !important;
}

/* Planned navigation pills fallback */
.ai-nav-pill-planned {
    width: 100%;
    min-height: 36px;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    padding: 0.32rem 0.7rem;
    background-color: #f8fafc;
    border: 1px dashed var(--ai-border-strong);
    border-radius: 9px;
    color: var(--ai-muted);
    font-size: 0.82rem;
    font-weight: 600;
}

.ai-nav-soon-tag {
    font-size: 0.65rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    background: #e5e7eb;
    color: #374151;
    border-radius: 999px;
    padding: 1px 6px;
}

/* Consistent Page Header */
.ai-page-header {
    background: transparent;
    padding: 0.25rem 0 0.85rem 0;
    margin: 0.15rem 0 0.45rem 0;
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 1rem;
    flex-wrap: wrap;
}

.ai-page-header-main {
    flex: 1 1 460px;
    min-width: 0;
}

.ai-page-eyebrow {
    font-size: 0.72rem;
    font-weight: 750;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    color: var(--ai-green);
    margin-bottom: 0.2rem;
}

.ai-page-title {
    font-size: 1.35rem;
    font-weight: 700;
    color: #0F172A;
    letter-spacing: -0.02em;
    line-height: 1.25;
    margin: 0;
}

.ai-page-desc {
    font-size: 0.82rem;
    color: #64748B;
    margin: 0.25rem 0 0 0;
    line-height: 1.4;
}

.ai-page-meta {
    display: flex;
    align-items: center;
    gap: 0.45rem;
    flex-wrap: wrap;
    justify-content: flex-end;
    padding-top: 0.2rem;
}

.ai-period-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 0.22rem 0.6rem;
    border-radius: 999px;
    background: #FFFFFF;
    border: 1px solid #E2E8F0;
    color: #475569;
    font-size: 0.73rem;
    font-weight: 550;
}

/* Status badges */
.ai-badge {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 0.2rem 0.55rem;
    border-radius: 999px;
    font-size: 0.72rem;
    font-weight: 600;
    line-height: 1.2;
    border: 1px solid transparent;
    white-space: nowrap;
}

.ai-badge-dot {
    width: 6px;
    height: 6px;
    border-radius: 999px;
    flex-shrink: 0;
}

/* Section Headers */
.ai-section-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
    margin: 1.35rem 0 0.65rem 0 !important;
    clear: both !important;
    flex-wrap: wrap;
}

.ai-section-header.compact {
    margin: 0.35rem 0 0.45rem 0 !important;
}

.ai-section-title {
    font-size: 0.92rem !important;
    font-weight: 650 !important;
    color: #0F172A !important;
    letter-spacing: -0.01em;
    line-height: 1.25;
}

.ai-section-subtitle {
    font-size: 0.75rem !important;
    color: #64748B !important;
    margin-top: 3px;
    line-height: 1.35;
}

.ai-micro-label {
    font-size: 0.68rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #94A3B8;
    padding-left: 2px;
}

/* Reusable Minimal Pastel KPI Cards (Equal height, no clipping, restrained font) */
.ai-kpi-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 0.85rem;
    margin-top: 0.45rem !important;
    margin-bottom: 1.25rem !important;
    align-items: stretch;
}

.ai-kpi-card {
    background: #FFFFFF;
    border: 1px solid #EAECF0;
    border-radius: 8px;
    padding: 0.75rem 0.85rem;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
    display: flex !important;
    flex-direction: column !important;
    justify-content: space-between !important;
    min-height: 114px !important;
    height: 100% !important;
    box-sizing: border-box !important;
    transition: all 0.15s ease;
}

.ai-kpi-card:hover {
    box-shadow: 0 2px 6px rgba(15, 23, 42, 0.06);
}

/* 4 Pastel Tints matching reference */
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+1) {
    background-color: #FAF5FF !important;
    border-color: #E9D5FF !important;
}
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+1) .ai-kpi-circle-icon {
    background-color: #F3E8FF !important;
    color: #7C3AED !important;
}

.ai-kpi-grid > .ai-kpi-card:nth-child(4n+2) {
    background-color: #ECFDF5 !important;
    border-color: #A7F3D0 !important;
}
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+2) .ai-kpi-circle-icon {
    background-color: #D1FAE5 !important;
    color: #059669 !important;
}

.ai-kpi-grid > .ai-kpi-card:nth-child(4n+3) {
    background-color: #EFF6FF !important;
    border-color: #BFDBFE !important;
}
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+3) .ai-kpi-circle-icon {
    background-color: #DBEAFE !important;
    color: #2563EB !important;
}

.ai-kpi-grid > .ai-kpi-card:nth-child(4n+4) {
    background-color: #FFF1F2 !important;
    border-color: #FECDD3 !important;
}
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+4) .ai-kpi-circle-icon {
    background-color: #FFE4E6 !important;
    color: #E11D48 !important;
}

.ai-kpi-top {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 8px;
    min-height: 32px;
    width: 100%;
}

.ai-kpi-label {
    font-size: 0.74rem;
    font-weight: 600;
    color: #475569;
    line-height: 1.25;
    white-space: normal !important;
    overflow: visible !important;
    text-overflow: clip !important;
    word-break: normal !important;
    overflow-wrap: break-word !important;
    flex: 1 1 auto;
    min-width: 0;
}

.ai-kpi-card .ai-badge {
    font-size: 0.68rem !important;
    padding: 0.15rem 0.45rem !important;
    max-width: 58% !important;
    white-space: nowrap !important;
    overflow: hidden !important;
    text-overflow: ellipsis !important;
    flex-shrink: 0 !important;
    display: inline-flex !important;
    align-items: center !important;
}

.ai-kpi-value {
    font-size: 1.22rem !important;
    font-weight: 700 !important;
    color: #0F172A !important;
    letter-spacing: -0.02em;
    font-variant-numeric: tabular-nums;
    margin: 4px 0 6px 0 !important;
    line-height: 1.25;
    white-space: nowrap;
    overflow: visible;
}

.ai-kpi-footer {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 4px;
    margin-top: auto;
}

.ai-kpi-caption {
    font-size: 0.68rem;
    color: #94A3B8;
    line-height: 1.2;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    flex: 1;
}

.ai-kpi-circle-icon {
    width: 24px;
    height: 24px;
    min-width: 24px;
    border-radius: 999px;
    background: #E6F7F5;
    color: #0E7C66;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 0.76rem;
    flex-shrink: 0;
    margin-left: auto;
}

.ai-kpi-source {
    display: none;
}

/* Three-column Decision Brief cards */
.ai-decision-card {
    background: #FFFFFF;
    border: 1px solid #EAECF0;
    border-radius: 10px;
    padding: 0.9rem 1rem;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    min-height: 110px;
    height: 100%;
    position: relative;
    border-left-width: 4px !important;
}

.ai-decision-card.tone-emerald {
    border-left-color: #10B981 !important;
}

.ai-decision-card.tone-orange {
    border-left-color: #F59E0B !important;
}

.ai-decision-card.tone-blue {
    border-left-color: #3B82F6 !important;
}

.ai-decision-header {
    display: flex;
    align-items: center;
    gap: 7px;
    margin-bottom: 4px;
}

.ai-decision-title {
    font-size: 0.88rem;
    font-weight: 650;
    color: #0F172A;
}

.ai-decision-desc {
    font-size: 0.78rem;
    color: #64748B;
    margin-bottom: 10px;
    line-height: 1.38;
}

.ai-decision-pill {
    background-color: #ECFDF5;
    color: #065F46 !important;
    border: 1px solid #A7F3D0;
    border-radius: 999px;
    padding: 0.25rem 0.75rem;
    font-size: 0.74rem;
    font-weight: 600;
    text-decoration: none !important;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    width: fit-content;
    transition: all 0.15s ease;
}

.ai-decision-pill:hover {
    background-color: #D1FAE5;
    color: #064E3B !important;
    border-color: #6EE7B7;
}

/* Decision Queue & Sub-tiles */
.ai-stat-tile {
    background: var(--ai-surface-subtle);
    border: 1px solid var(--ai-border);
    border-radius: 10px;
    padding: 0.65rem 0.8rem;
    min-height: 68px;
    display: flex;
    flex-direction: column;
    justify-content: center;
}

.ai-stat-tile.tone-warning {
    background: #fef6e5;
    border-color: #f4ce82;
}

.ai-stat-tile.tone-success {
    background: #e7f5ee;
    border-color: #a7dcc0;
}

.ai-stat-tile-label {
    font-size: 0.72rem;
    font-weight: 600;
    color: var(--ai-muted);
    margin-bottom: 0.2rem;
}

.ai-stat-tile-value {
    font-size: 0.86rem;
    font-weight: 700;
    color: var(--ai-navy);
    line-height: 1.3;
}

/* Insight & Empty State Cards */
.ai-insight-card {
    background: var(--ai-surface);
    border: 1px solid var(--ai-border);
    border-left-width: 4px;
    border-radius: 10px;
    padding: 0.65rem 0.85rem;
    margin-bottom: 0.45rem;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.02);
}

.ai-insight-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    margin-bottom: 0.25rem;
    flex-wrap: wrap;
}

.ai-insight-title {
    font-size: 0.87rem;
    font-weight: 700;
    color: var(--ai-navy);
}

.ai-insight-body {
    font-size: 0.82rem;
    color: var(--ai-body);
    line-height: 1.44;
}

.ai-empty-state {
    background: var(--ai-surface);
    border: 1px dashed var(--ai-border-strong);
    border-radius: 12px;
    padding: 1.2rem;
    text-align: center;
    margin: 0.5rem 0;
}

.ai-empty-title {
    font-size: 0.94rem;
    font-weight: 700;
    color: var(--ai-navy);
    margin-bottom: 0.2rem;
}

.ai-empty-msg {
    font-size: 0.84rem;
    color: var(--ai-muted);
}

/* Contextual Approval Card (light Enterprise SaaS surface) */
.ai-approval-header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    margin-bottom: 14px;
}

.ai-approval-title {
    font-size: 1.08rem;
    font-weight: 700;
    color: var(--ai-navy);
    line-height: 1.3;
}

.ai-approval-sub {
    font-size: 0.78rem;
    color: var(--ai-muted);
    margin-top: 3px;
}

.ai-approval-meta-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 16px;
    margin-bottom: 14px;
}

.ai-approval-meta-label {
    font-size: 0.78rem;
    font-weight: 500;
    color: var(--ai-muted);
    margin-bottom: 4px;
}

.ai-approval-meta-value {
    font-size: 1.35rem;
    font-weight: 700;
    color: var(--ai-navy);
    line-height: 1.2;
}

.ai-approval-meta-value.priority {
    font-size: 1.05rem;
    padding-top: 4px;
}

.ai-approval-section-title {
    font-size: 0.88rem;
    font-weight: 700;
    color: var(--ai-navy);
    margin: 10px 0 4px 0;
}

.ai-approval-copy {
    font-size: 0.86rem;
    color: var(--ai-body);
    line-height: 1.48;
    margin-bottom: 6px;
}

.ai-approval-evidence {
    margin: 4px 0 10px 0;
    padding-left: 1.15rem;
    font-size: 0.84rem;
    color: var(--ai-body);
    line-height: 1.5;
}

.ai-approval-divider {
    border: none;
    border-top: 1px solid var(--ai-border);
    margin: 12px 0;
}

/* Native Streamlit Metric Cards - Full visibility with zero truncation */
div[data-testid="stMetric"] {
    background: var(--ai-surface);
    border: 1px solid var(--ai-border);
    border-radius: 12px;
    padding: 10px 14px !important;
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
}

div[data-testid="stMetricLabel"],
div[data-testid="stMetricLabel"] p,
div[data-testid="stMetricLabel"] label {
    color: var(--ai-muted) !important;
    font-size: 0.77rem !important;
    font-weight: 600 !important;
    white-space: nowrap !important;
    overflow: hidden !important;
    text-overflow: ellipsis !important;
}

div[data-testid="stMetricValue"],
div[data-testid="stMetricValue"] > div,
div[data-testid="stMetricValue"] span {
    color: var(--ai-navy) !important;
    font-size: clamp(1.1rem, 1.6vw, 1.35rem) !important;
    font-weight: 750 !important;
    font-variant-numeric: tabular-nums !important;
    white-space: nowrap !important;
    overflow: visible !important;
    text-overflow: clip !important;
    line-height: 1.25 !important;
}

/* Equal-height column cards across horizontal grid blocks */
div[data-testid="stHorizontalBlock"] {
    align-items: stretch !important;
}

div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
    display: flex !important;
    flex-direction: column !important;
}

div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] > div[data-testid="stVerticalBlock"] {
    flex: 1 1 auto !important;
    display: flex !important;
    flex-direction: column !important;
}

div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] > div[data-testid="stVerticalBlock"] > div[data-testid="stVerticalBlockBorderWrapper"] {
    flex: 1 1 auto !important;
    display: flex !important;
    flex-direction: column !important;
    height: 100% !important;
}

/* Style action page links inside columns to look like cohesive minimal secondary buttons */
div[data-testid="stColumn"] > div[data-testid="stPageLink"] a {
    background-color: #FFFFFF !important;
    border: 1px solid #EAECF0 !important;
    border-radius: 6px !important;
    min-height: 30px !important;
    height: 30px !important;
    padding: 0.15rem 0.65rem !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    color: #1E293B !important;
    font-weight: 550 !important;
    font-size: 0.76rem !important;
    box-shadow: none !important;
    text-decoration: none !important;
    transition: all 0.15s ease;
}

div[data-testid="stColumn"] > div[data-testid="stPageLink"] a:hover {
    background-color: #F8FAFC !important;
    border-color: #CBD5E1 !important;
    color: #0F172A !important;
}

/* Crisp minimal bordered containers */
div[data-testid="stVerticalBlockBorderWrapper"] {
    border-radius: 10px !important;
    border-color: #EAECF0 !important;
}

/* Buttons: compact, minimal, professional styling */
.stButton > button,
button[data-testid="stBaseButton-secondary"],
div[data-testid="stDownloadButton"] > button {
    background-color: #FFFFFF !important;
    border: 1px solid #E2E8F0 !important;
    border-radius: 6px !important;
    color: #1E293B !important;
    font-weight: 550 !important;
    font-size: 0.76rem !important;
    min-height: 30px !important;
    height: 30px !important;
    padding: 0.15rem 0.65rem !important;
    box-shadow: none !important;
    transition: all 0.15s ease;
}

.stButton > button p,
.stButton > button span,
button[data-testid="stBaseButton-secondary"] p,
button[data-testid="stBaseButton-secondary"] span,
div[data-testid="stDownloadButton"] > button p,
div[data-testid="stDownloadButton"] > button span {
    color: #1E293B !important;
    font-size: 0.76rem !important;
    font-weight: 550 !important;
}

.stButton > button:hover,
button[data-testid="stBaseButton-secondary"]:hover,
div[data-testid="stDownloadButton"] > button:hover {
    background-color: #F8FAFC !important;
    border-color: #CBD5E1 !important;
    color: #0F172A !important;
}

.stButton > button[kind="primary"],
button[data-testid="stBaseButton-primary"],
div[data-testid="stFormSubmitButton"] button[kind="primary"] {
    background-color: #0F9D83 !important;
    border: 1px solid #0F9D83 !important;
    border-radius: 6px !important;
    color: #ffffff !important;
    font-weight: 600 !important;
    font-size: 0.76rem !important;
    min-height: 30px !important;
    height: 30px !important;
    padding: 0.15rem 0.75rem !important;
    box-shadow: none !important;
}

.stButton > button[kind="primary"] p,
.stButton > button[kind="primary"] span,
button[data-testid="stBaseButton-primary"] p,
button[data-testid="stBaseButton-primary"] span,
div[data-testid="stFormSubmitButton"] button[kind="primary"] p,
div[data-testid="stFormSubmitButton"] button[kind="primary"] span {
    color: #ffffff !important;
    font-size: 0.76rem !important;
    font-weight: 600 !important;
}

.stButton > button[kind="primary"]:hover,
button[data-testid="stBaseButton-primary"]:hover,
div[data-testid="stFormSubmitButton"] button[kind="primary"]:hover {
    background-color: #0C806A !important;
    border-color: #0C806A !important;
}

/* Suggested question buttons: ultra-compact subtle mint pills */
div.stButton > button[key*="suggest"],
div.stButton > button[key*="genie_suggest"],
div.stButton > button[key*="genie_btn_"],
div.stButton > button[key*="followup_"] {
    background-color: #F0FDF4 !important;
    color: #065F46 !important;
    border: 1px solid #DCFCE7 !important;
    border-radius: 999px !important;
    min-height: 25px !important;
    height: 25px !important;
    font-size: 0.70rem !important;
    font-weight: 550 !important;
    line-height: 1.15 !important;
    text-align: center !important;
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
    padding: 0.1rem 0.55rem !important;
    white-space: nowrap !important;
    transition: all 0.15s ease !important;
    box-shadow: none !important;
}

div.stButton > button[key*="suggest"] p,
div.stButton > button[key*="genie_suggest"] p,
div.stButton > button[key*="genie_btn_"] p,
div.stButton > button[key*="followup_"] p,
div.stButton > button[key*="suggest"] span,
div.stButton > button[key*="genie_suggest"] span,
div.stButton > button[key*="genie_btn_"] span,
div.stButton > button[key*="followup_"] span {
    color: #065F46 !important;
    font-size: 0.70rem !important;
    font-weight: 550 !important;
}

div.stButton > button[key*="suggest"]:hover,
div.stButton > button[key*="genie_suggest"]:hover,
div.stButton > button[key*="genie_btn_"]:hover,
div.stButton > button[key*="followup_"]:hover {
    background-color: #DCFCE7 !important;
    border-color: #BBF7D0 !important;
    color: #047857 !important;
}

/* Perspective toggle buttons on Executive Overview: sleek executive segmented pills */
div[class*="st-key-persona_btn_"] button,
div.stButton > button[key*="persona_btn_"] {
    min-height: 36px !important;
    height: 36px !important;
    border-radius: 8px !important;
    padding: 0 0.55rem !important;
    font-size: 0.74rem !important;
    font-weight: 600 !important;
    line-height: normal !important;
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
    gap: 6px !important;
    white-space: nowrap !important;
    box-shadow: none !important;
    transition: all 0.15s ease !important;
}

div[class*="st-key-persona_btn_"] button p,
div[class*="st-key-persona_btn_"] button span,
div[class*="st-key-persona_btn_"] button div,
div.stButton > button[key*="persona_btn_"] p,
div.stButton > button[key*="persona_btn_"] span,
div.stButton > button[key*="persona_btn_"] div {
    white-space: nowrap !important;
    overflow: hidden !important;
    text-overflow: ellipsis !important;
    line-height: normal !important;
    margin: 0 !important;
    padding: 0 !important;
}

div[class*="st-key-persona_btn_"] button[kind="secondary"],
div[class*="st-key-persona_btn_"] button:not([kind="primary"]),
div.stButton > button[key*="persona_btn_"][kind="secondary"],
div.stButton > button[key*="persona_btn_"]:not([kind="primary"]) {
    background-color: #FFFFFF !important;
    border: 1px solid #E2E8F0 !important;
    color: #475569 !important;
    box-shadow: none !important;
}

div[class*="st-key-persona_btn_"] button[kind="secondary"] p,
div[class*="st-key-persona_btn_"] button[kind="secondary"] span,
div[class*="st-key-persona_btn_"] button:not([kind="primary"]) p,
div[class*="st-key-persona_btn_"] button:not([kind="primary"]) span,
div.stButton > button[key*="persona_btn_"][kind="secondary"] p,
div.stButton > button[key*="persona_btn_"][kind="secondary"] span,
div.stButton > button[key*="persona_btn_"]:not([kind="primary"]) p,
div.stButton > button[key*="persona_btn_"]:not([kind="primary"]) span {
    color: #475569 !important;
    font-size: 0.74rem !important;
    font-weight: 550 !important;
}

div[class*="st-key-persona_btn_"] button[kind="secondary"]:hover,
div[class*="st-key-persona_btn_"] button:not([kind="primary"]):hover,
div.stButton > button[key*="persona_btn_"][kind="secondary"]:hover,
div.stButton > button[key*="persona_btn_"]:not([kind="primary"]):hover {
    border-color: #CBD5E1 !important;
    color: #0F172A !important;
    background-color: #F8FAFC !important;
}

div[class*="st-key-persona_btn_"] button[kind="primary"],
div.stButton > button[key*="persona_btn_"][kind="primary"] {
    background-color: #0F9D83 !important;
    border: 1px solid #0F9D83 !important;
    color: #FFFFFF !important;
    font-weight: 650 !important;
    box-shadow: 0 1px 3px rgba(15, 157, 131, 0.25) !important;
}

div[class*="st-key-persona_btn_"] button[kind="primary"] p,
div[class*="st-key-persona_btn_"] button[kind="primary"] span,
div[class*="st-key-persona_btn_"] button[kind="primary"] div,
div.stButton > button[key*="persona_btn_"][kind="primary"] p,
div.stButton > button[key*="persona_btn_"][kind="primary"] span,
div.stButton > button[key*="persona_btn_"][kind="primary"] div {
    color: #FFFFFF !important;
    font-size: 0.74rem !important;
    font-weight: 650 !important;
}

/* Soft mint active capsule token compatibility */
.ai-persona-mint-token {
    background-color: #D1FAE5 !important;
    border: 1px solid #A7F3D0 !important;
    color: #065F46 !important;
}

/* Selectboxes, Dropdown Buttons, Inputs, Textareas, and Popovers */
div[data-testid="stSelectbox"] > div:nth-child(2),
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
div[data-baseweb="select"] > div {
    background-color: #FFFFFF !important;
    border: 1px solid #E2E8F0 !important;
    border-radius: 8px !important;
    min-height: 38px !important;
    height: 38px !important;
    box-sizing: border-box !important;
    box-shadow: none !important;
    display: flex !important;
    align-items: center !important;
    transition: all 0.15s ease !important;
    padding: 0 !important;
    overflow: hidden !important;
}

div[data-testid="stSelectbox"] > div:nth-child(2):hover,
div[data-baseweb="select"] > div:hover {
    border-color: #CBD5E1 !important;
}

div[data-testid="stSelectbox"] > div:nth-child(2):focus-within,
div[data-baseweb="select"] > div:focus-within {
    border-color: #0F9D83 !important;
    box-shadow: 0 0 0 1px #0F9D83 !important;
}

/* Ensure inner select input & value text are vertically centered */
div[data-testid="stSelectbox"] input,
div[data-testid="stSelectbox"] [data-testid="stSelectboxValue"],
div[data-baseweb="select"] input,
div[data-baseweb="select"] span,
div[data-baseweb="select"] div[role="combobox"] {
    display: flex !important;
    align-items: center !important;
    height: 36px !important;
    min-height: 36px !important;
    max-height: 36px !important;
    line-height: 36px !important;
    font-size: 0.8125rem !important;
    font-weight: 500 !important;
    color: #0F172A !important;
    -webkit-text-fill-color: #0F172A !important;
    padding: 0 10px !important;
    margin: 0 !important;
    border: none !important;
    outline: none !important;
    background: transparent !important;
    box-sizing: border-box !important;
    overflow: hidden !important;
    white-space: nowrap !important;
    text-overflow: ellipsis !important;
}

/* Dropdown arrow icon styling and centering */
div[data-testid="stSelectbox"] svg,
div[data-baseweb="select"] svg {
    fill: #64748B !important;
    color: #64748B !important;
    width: 16px !important;
    height: 16px !important;
    margin-right: 8px !important;
    flex-shrink: 0 !important;
}

/* Single-line text and search inputs: match 38px height and vertical alignment */
div[data-testid="stTextInput"] > div:nth-child(2),
div[data-testid="stTextInputRootElement"],
div[data-baseweb="input"],
div[data-baseweb="input"] > div {
    background-color: #FFFFFF !important;
    border: 1px solid #E2E8F0 !important;
    border-radius: 8px !important;
    min-height: 38px !important;
    height: 38px !important;
    box-sizing: border-box !important;
    box-shadow: none !important;
    display: flex !important;
    align-items: center !important;
    transition: all 0.15s ease !important;
    padding: 0 !important;
    overflow: hidden !important;
}

div[data-testid="stTextInputRootElement"]:hover,
div[data-baseweb="input"]:hover {
    border-color: #CBD5E1 !important;
}

div[data-testid="stTextInputRootElement"]:focus-within,
div[data-baseweb="input"]:focus-within {
    border-color: #0F9D83 !important;
    box-shadow: 0 0 0 1px #0F9D83 !important;
}

div[data-testid="stTextInput"] input,
div[data-testid="stTextInputField"],
div[data-baseweb="input"] input {
    height: 36px !important;
    min-height: 36px !important;
    max-height: 36px !important;
    line-height: 36px !important;
    font-size: 0.8125rem !important;
    font-weight: 500 !important;
    color: #0F172A !important;
    -webkit-text-fill-color: #0F172A !important;
    padding: 0 10px !important;
    margin: 0 !important;
    border: none !important;
    outline: none !important;
    background: transparent !important;
    box-sizing: border-box !important;
}

div[data-testid="stTextInput"] input::placeholder,
div[data-baseweb="input"] input::placeholder {
    color: #94A3B8 !important;
    -webkit-text-fill-color: #94A3B8 !important;
    font-size: 0.8125rem !important;
    line-height: 36px !important;
}

/* Multiline text areas */
div[data-baseweb="textarea"],
div[data-baseweb="textarea"] > div,
div[data-testid="stTextArea"] > div:nth-child(2) {
    background-color: #FFFFFF !important;
    border: 1px solid #E2E8F0 !important;
    border-radius: 8px !important;
    color: #0F172A !important;
    min-height: 72px !important;
    padding: 8px 10px !important;
    box-sizing: border-box !important;
}

div[data-baseweb="textarea"] textarea,
div[data-testid="stTextArea"] textarea {
    color: #0F172A !important;
    -webkit-text-fill-color: #0F172A !important;
    font-size: 0.8125rem !important;
    line-height: 1.4 !important;
}

div[data-baseweb="textarea"] textarea::placeholder,
div[data-testid="stTextArea"] textarea::placeholder {
    color: #94A3B8 !important;
    -webkit-text-fill-color: #94A3B8 !important;
    font-size: 0.8125rem !important;
}

/* Form submit buttons aligned with 38px inputs and dropdowns */
div[data-testid="stFormSubmitButton"] button {
    min-height: 38px !important;
    height: 38px !important;
    border-radius: 8px !important;
    font-size: 0.8125rem !important;
    font-weight: 600 !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    padding: 0 1rem !important;
    background-color: #0F9D83 !important;
    border: 1px solid #0F9D83 !important;
    color: #FFFFFF !important;
}

/* Dropdown popover list container */
div[data-testid="stSelectboxVirtualDropdown"],
div[data-baseweb="popover"],
div[data-baseweb="popover"] > div,
ul[data-testid="stSelectboxVirtualDropdown"],
ul[role="listbox"] {
    background-color: #FFFFFF !important;
    border: 1px solid #E2E8F0 !important;
    border-radius: 8px !important;
    box-shadow: 0 4px 16px rgba(15, 23, 42, 0.08) !important;
    color: #0F172A !important;
    padding: 4px !important;
}

/* Dropdown list option items */
div[data-testid="stSelectboxVirtualDropdown"] li,
div[data-testid="stSelectboxVirtualDropdown"] div[role="option"],
ul[role="listbox"] li,
li[role="option"] {
    color: #1E293B !important;
    background-color: #FFFFFF !important;
    font-size: 0.8125rem !important;
    font-weight: 500 !important;
    line-height: 1.4 !important;
    padding: 0.4rem 0.75rem !important;
    border-radius: 6px !important;
    display: flex !important;
    align-items: center !important;
    cursor: pointer !important;
    transition: background-color 0.1s ease !important;
}

div[data-testid="stSelectboxVirtualDropdown"] li span,
div[data-testid="stSelectboxVirtualDropdown"] div[role="option"] span,
ul[role="listbox"] li span,
li[role="option"] span {
    color: #1E293B !important;
    font-size: 0.8125rem !important;
    font-weight: 500 !important;
}

div[data-testid="stSelectboxVirtualDropdown"] li:hover,
div[data-testid="stSelectboxVirtualDropdown"] div[role="option"]:hover,
ul[role="listbox"] li:hover,
li[role="option"]:hover {
    background-color: #F8FAFC !important;
    color: #0F172A !important;
}

div[data-testid="stSelectboxVirtualDropdown"] li[aria-selected="true"],
div[data-testid="stSelectboxVirtualDropdown"] div[role="option"][aria-selected="true"],
ul[role="listbox"] li[aria-selected="true"],
li[role="option"][aria-selected="true"] {
    background-color: #ECFDF5 !important;
    color: #065F46 !important;
    font-weight: 600 !important;
}

div[data-testid="stSelectboxVirtualDropdown"] li[aria-selected="true"] span,
div[data-testid="stSelectboxVirtualDropdown"] div[role="option"][aria-selected="true"] span,
ul[role="listbox"] li[aria-selected="true"] span,
li[role="option"][aria-selected="true"] span {
    color: #065F46 !important;
    font-weight: 600 !important;
}

/* Expanders */
div[data-testid="stExpander"] {
    background-color: var(--ai-surface) !important;
    border: 1px solid var(--ai-border) !important;
    border-radius: 12px !important;
    overflow: hidden;
}

div[data-testid="stExpander"] summary,
div[data-testid="stExpander"] summary p,
div[data-testid="stExpander"] summary span,
div[data-testid="stExpander"] summary svg {
    color: var(--ai-navy) !important;
    fill: var(--ai-navy) !important;
    font-weight: 600 !important;
}

/* Alerts */
div[data-testid="stAlert"] {
    border-radius: 11px !important;
}

div[data-testid="stAlert"] p,
div[data-testid="stAlert"] span,
div[data-testid="stAlert"] div {
    color: var(--ai-text) !important;
}

/* Tabs */
button[data-baseweb="tab"] {
    color: var(--ai-muted) !important;
    font-weight: 600 !important;
    font-size: 0.85rem !important;
}

button[data-baseweb="tab"][aria-selected="true"] {
    color: var(--ai-green-hover) !important;
}

/* DataFrames & Charts */
div[data-testid="stDataFrame"] {
    background: var(--ai-surface);
    border: 1px solid var(--ai-border);
    border-radius: 12px;
    overflow: hidden;
}

div[data-testid="stVegaLiteChart"],
div[data-testid="stArrowVegaLiteChart"] {
    background: var(--ai-surface);
    border: 1px solid var(--ai-border);
    border-radius: 12px;
    padding: 10px;
}

hr {
    border-color: var(--ai-border) !important;
    margin: 0.9rem 0 !important;
}

/* Responsive behavior */
@media (max-width: 992px) {
    .main .block-container,
    div[data-testid="stMainBlockContainer"],
    .stMainBlockContainer {
        padding-left: 1.15rem !important;
        padding-right: 1.15rem !important;
    }

    .ai-page-title {
        font-size: 1.45rem;
    }
}

@media (max-width: 640px) {
    .main .block-container,
    div[data-testid="stMainBlockContainer"],
    .stMainBlockContainer {
        padding-left: 0.75rem !important;
        padding-right: 0.75rem !important;
        padding-top: 2.3rem !important;
    }

    .ai-user-chip {
        margin-left: 0;
    }

    .ai-kpi-grid {
        grid-template-columns: 1fr;
    }
}

/* ==========================================================================
   EXECUTIVE REFINEMENT LAYER (2026 dev redesign)
   Appended last so equal-specificity !important rules win: dark executive
   navigation rail, tabular numerals, elevated cards, refined controls.
   ========================================================================== */

/* --- Dark executive navigation rail --- */
section[data-testid="stSidebar"] {
    background-color: #0E1A2B !important;
    border-right: 1px solid #1C2B41 !important;
}
section[data-testid="stSidebar"] > div,
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"],
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] {
    background-color: #0E1A2B !important;
}
header[data-testid="stSidebarHeader"],
div[data-testid="stSidebarHeader"] {
    background-color: #0E1A2B !important;
}
section[data-testid="stSidebar"] div[data-testid="stSidebarCollapseButton"] button {
    color: #7E93AB !important;
}
.saas-sidebar-brand {
    border-bottom: 1px solid rgba(255, 255, 255, 0.08) !important;
}
.saas-brand-title {
    color: #F4F8FB !important;
}
.saas-brand-subtitle {
    color: #5EEAD4 !important;
}
.saas-nav-group-label {
    color: rgba(214, 226, 240, 0.42) !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a {
    background-color: rgba(255, 255, 255, 0.015) !important;
    border: 1px solid transparent !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span {
    color: #A9BACC !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a:hover {
    background-color: rgba(255, 255, 255, 0.06) !important;
    border-color: rgba(255, 255, 255, 0.06) !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a:hover p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a:hover span {
    color: #FFFFFF !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] {
    background-color: rgba(15, 157, 131, 0.16) !important;
    border: 1px solid rgba(94, 234, 212, 0.35) !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] span {
    color: #6EE7C7 !important;
    font-weight: 650 !important;
}
.saas-sidebar-footer {
    border-top: 1px solid rgba(255, 255, 255, 0.08) !important;
}
.saas-sidebar-tagline {
    color: #A9BACC !important;
}
section[data-testid="stSidebar"] .ai-nav-pill-planned {
    background: rgba(255, 255, 255, 0.045) !important;
    border-color: rgba(255, 255, 255, 0.09) !important;
    color: #8FA3B8 !important;
}
section[data-testid="stSidebar"] .ai-nav-soon-tag {
    background: rgba(255, 255, 255, 0.08) !important;
    color: #7E93AB !important;
}

/* --- Crisp numeric typography across every data surface --- */
.ai-kpi-value,
.ai-badge,
.ai-period-pill,
.stApp table,
.stApp [data-testid="stDataFrame"] {
    font-variant-numeric: tabular-nums !important;
    font-feature-settings: "tnum" 1 !important;
}

/* --- Elevated KPI cards with hover lift --- */
.ai-kpi-card {
    border: 1px solid #E8EDF3 !important;
    border-radius: 12px !important;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04), 0 8px 24px rgba(15, 23, 42, 0.05) !important;
    transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease !important;
}
.ai-kpi-card:hover {
    transform: translateY(-2px) !important;
    box-shadow: 0 2px 4px rgba(15, 23, 42, 0.05), 0 14px 34px rgba(15, 23, 42, 0.10) !important;
    border-color: #D6E0EC !important;
}
.ai-kpi-value {
    letter-spacing: -0.015em !important;
}

/* --- Refined page + section headers --- */
.ai-page-header {
    border-bottom: 1px solid #E8EDF3 !important;
    padding-bottom: 0.85rem !important;
    margin-bottom: 1.1rem !important;
}
.ai-section-title {
    letter-spacing: -0.01em !important;
}

/* --- Buttons: primary mint, secondary ghost --- */
.stApp div.stButton > button {
    border-radius: 8px !important;
    font-weight: 600 !important;
    border: 1px solid #E2E8F0 !important;
    box-shadow: none !important;
    transition: all 0.15s ease !important;
}
.stApp div.stButton > button:hover {
    border-color: #A7F3D0 !important;
    background-color: #F0FDF9 !important;
}
.stApp div.stButton > button[kind="primary"],
.stApp button[data-testid="stBaseButton-primary"] {
    background-color: #0F9D83 !important;
    color: #FFFFFF !important;
    border: 1px solid #0C806A !important;
}
.stApp div.stButton > button[kind="primary"]:hover,
.stApp button[data-testid="stBaseButton-primary"]:hover {
    background-color: #0C806A !important;
    border-color: #0A6B59 !important;
}

/* --- Inputs: crisp focus ring --- */
.stApp div[data-testid="stTextInput"] input,
.stApp div[data-testid="stNumberInput"] input {
    border-radius: 8px !important;
}
.stApp div[data-testid="stSelectbox"]:focus-within,
.stApp div[data-testid="stTextInput"]:focus-within,
.stApp div[data-testid="stNumberInput"]:focus-within {
    outline: none !important;
    box-shadow: 0 0 0 3px rgba(15, 157, 131, 0.14) !important;
    border-radius: 8px !important;
}

/* --- Data grids & tables --- */
.stApp [data-testid="stDataFrame"] {
    border: 1px solid #E8EDF3 !important;
    border-radius: 10px !important;
}
.stApp table {
    border-collapse: collapse !important;
}
.stApp thead th {
    font-size: 0.70rem !important;
    text-transform: uppercase !important;
    letter-spacing: 0.06em !important;
    color: #64748B !important;
    font-weight: 700 !important;
}

/* --- Insight + decision cards polish --- */
.ai-insight-card,
.ai-decision-card {
    border-radius: 12px !important;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04), 0 8px 24px rgba(15, 23, 42, 0.05) !important;
}

/* --- Approval workflow components (2026 approval redesign) --- */
.ai-approval-header-badges {
    display: flex !important;
    align-items: center !important;
    gap: 6px !important;
    flex-wrap: wrap !important;
    justify-content: flex-end !important;
}

.ai-appr-grid {
    display: grid !important;
    grid-template-columns: repeat(4, minmax(0, 1fr)) !important;
    gap: 12px !important;
    margin: 10px 0 4px 0 !important;
}

.ai-appr-metric-label {
    font-size: 0.66rem !important;
    font-weight: 700 !important;
    letter-spacing: 0.05em !important;
    text-transform: uppercase !important;
    color: #64748B !important;
    margin-bottom: 3px !important;
}

.ai-appr-metric-value {
    font-size: 1.02rem !important;
    font-weight: 700 !important;
    color: #172B4D !important;
    letter-spacing: -0.01em !important;
    font-variant-numeric: tabular-nums !important;
}

.ai-appr-chip-row {
    display: flex !important;
    flex-wrap: wrap !important;
    gap: 6px !important;
    margin: 8px 0 2px 0 !important;
}

/* Visual stage stepper */
.ai-appr-stepper {
    display: flex !important;
    align-items: flex-start !important;
    flex-wrap: wrap !important;
    gap: 0 !important;
    margin-top: 6px !important;
}

.ai-appr-step {
    display: flex !important;
    flex-direction: column !important;
    align-items: center !important;
    text-align: center !important;
    min-width: 110px !important;
    max-width: 150px !important;
    flex: 0 1 auto !important;
}

.ai-appr-step-circle {
    width: 28px !important;
    height: 28px !important;
    border-radius: 999px !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    font-size: 0.74rem !important;
    font-weight: 700 !important;
    border: 2px solid #CBD5E1 !important;
    background: #F8FAFC !important;
    color: #64748B !important;
    transition: all 0.15s ease !important;
}

.ai-appr-step.done .ai-appr-step-circle {
    background: #0F9D83 !important;
    border-color: #0F9D83 !important;
    color: #FFFFFF !important;
}

.ai-appr-step.active .ai-appr-step-circle {
    background: #FFFFFF !important;
    border-color: #0F9D83 !important;
    color: #0C806A !important;
    box-shadow: 0 0 0 3px rgba(15, 157, 131, 0.16) !important;
}

.ai-appr-step-label {
    font-size: 0.72rem !important;
    font-weight: 650 !important;
    color: #172B4D !important;
    margin-top: 6px !important;
    line-height: 1.25 !important;
}

.ai-appr-step-meta {
    font-size: 0.66rem !important;
    color: #64748B !important;
    margin-top: 2px !important;
    line-height: 1.3 !important;
}

.ai-appr-connector {
    flex: 1 1 22px !important;
    min-width: 22px !important;
    max-width: 90px !important;
    height: 2px !important;
    background: #E2E8F0 !important;
    border-radius: 2px !important;
    margin-top: 13px !important;
}

.ai-appr-connector.done {
    background: #0F9D83 !important;
}

/* Vertical decision timeline */
.ai-appr-timeline {
    display: flex !important;
    flex-direction: column !important;
}

.ai-appr-tl-item {
    display: flex !important;
    gap: 12px !important;
    padding: 8px 0 !important;
    position: relative !important;
}

.ai-appr-tl-item:not(:last-child)::before {
    content: "" !important;
    position: absolute !important;
    left: 5px !important;
    top: 26px !important;
    bottom: -6px !important;
    width: 2px !important;
    background: #E2E8F0 !important;
}

.ai-appr-tl-dot {
    width: 12px !important;
    height: 12px !important;
    border-radius: 999px !important;
    flex-shrink: 0 !important;
    margin-top: 4px !important;
}

.ai-appr-tl-head {
    font-size: 0.78rem !important;
    color: #172B4D !important;
    font-weight: 650 !important;
    line-height: 1.3 !important;
}

.ai-appr-tl-meta {
    font-size: 0.68rem !important;
    color: #64748B !important;
    margin-top: 1px !important;
}

.ai-appr-tl-comment {
    font-size: 0.76rem !important;
    color: #334155 !important;
    margin-top: 4px !important;
    background: #F8FAFC !important;
    border: 1px solid #E2E8F0 !important;
    border-radius: 8px !important;
    padding: 6px 10px !important;
    line-height: 1.45 !important;
}

/* Triage table rows (compact inbox queue) */
.ai-appr-triage-note {
    font-size: 0.72rem !important;
    color: #64748B !important;
}

@media (max-width: 640px) {
    .ai-appr-grid {
        grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
    }

    .ai-appr-step {
        min-width: 88px !important;
    }
}

/* Product polish: consistent surfaces, hierarchy, interaction states, and responsive spacing. */
:root {
    --ai-bg: #F5F7FA;
    --ai-surface: #FFFFFF;
    --ai-surface-subtle: #F8FAFC;
    --ai-border: #E5E9F0;
    --ai-border-strong: #D0D7E2;
    --ai-text: #172B4D;
    --ai-body: #334155;
    --ai-muted: #667085;
    --ai-green: #087E6B;
    --ai-green-hover: #066858;
    --ai-green-soft: #E7F5F1;
    --ai-green-border: #B7DED4;
    --saas-bg: #F5F7FA;
    --saas-card: #FFFFFF;
    --saas-border: #E5E9F0;
    --saas-border-strong: #D0D7E2;
    --saas-green: #087E6B;
    --saas-green-hover: #066858;
    --primary-color: #087E6B;
    color-scheme: light;
}

html { scroll-behavior: smooth; }
body, .stApp, div[data-testid="stAppViewContainer"], div[data-testid="stMain"] {
    background: var(--ai-bg) !important;
    color: var(--ai-text) !important;
    letter-spacing: -0.005em;
}
.main .block-container, div[data-testid="stMainBlockContainer"], .stMainBlockContainer {
    max-width: 1560px !important;
    padding: 2.25rem 2.25rem 3.25rem !important;
}
header[data-testid="stHeader"] { height: 2.75rem !important; }
section[data-testid="stSidebar"] {
    background: #FFFFFF !important;
    border-right: 1px solid var(--ai-border) !important;
    box-shadow: 1px 0 0 rgba(16, 24, 40, 0.015);
}
section[data-testid="stSidebar"] > div { padding: 1.1rem 0.9rem 1.25rem !important; }
.saas-sidebar-brand { padding: 0.55rem 0.35rem 1rem !important; margin-bottom: 0.8rem !important; }
.saas-brand-icon { border-radius: 10px !important; }
.saas-nav-group-label {
    margin: 1.2rem 0 0.45rem 0.65rem !important;
    color: #98A2B3 !important;
    font-size: 0.65rem !important;
    letter-spacing: 0.09em !important;
}
.saas-sidebar-footer { border-top: 1px solid var(--ai-border) !important; }

.ai-page-header {
    padding: 0.25rem 0 1.15rem !important;
    margin: 0 0 0.85rem !important;
    border-bottom: 1px solid var(--ai-border) !important;
    align-items: center !important;
}
.ai-page-eyebrow { font-size: 0.68rem !important; letter-spacing: 0.1em !important; margin-bottom: 0.4rem !important; }
.ai-page-title {
    color: #101828 !important;
    font-size: clamp(1.5rem, 2.2vw, 2rem) !important;
    font-weight: 680 !important;
    letter-spacing: -0.04em !important;
    line-height: 1.15 !important;
}
.ai-page-desc { color: #667085 !important; font-size: 0.9rem !important; line-height: 1.55 !important; margin-top: 0.45rem !important; }
.ai-section-header { margin: 1.65rem 0 0.75rem !important; }
.ai-section-title { font-size: 1rem !important; font-weight: 650 !important; letter-spacing: -0.02em !important; }
.ai-section-subtitle { font-size: 0.8rem !important; color: #667085 !important; }

.ai-kpi-grid > .ai-kpi-card,
.ai-kpi-card {
    background: #FFFFFF !important;
    border: 1px solid var(--ai-border) !important;
    border-radius: 12px !important;
    padding: 1rem 1.05rem !important;
    min-height: 128px !important;
    box-shadow: 0 1px 2px rgba(16, 24, 40, 0.035) !important;
    transition: border-color 150ms ease, box-shadow 150ms ease, transform 150ms ease !important;
}
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+1),
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+2),
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+3),
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+4) { background: #FFFFFF !important; border-color: var(--ai-border) !important; }
.ai-kpi-card:hover {
    border-color: #C7D0DC !important;
    box-shadow: 0 5px 16px rgba(16, 24, 40, 0.07) !important;
    transform: translateY(-1px);
}
.ai-kpi-value { font-size: 1.65rem !important; font-weight: 680 !important; letter-spacing: -0.04em !important; color: #101828 !important; }
.ai-kpi-label { color: #667085 !important; font-size: 0.75rem !important; font-weight: 600 !important; letter-spacing: 0.025em !important; }
.ai-insight-card, .ai-empty-state {
    border-radius: 12px !important;
    box-shadow: 0 1px 2px rgba(16, 24, 40, 0.035) !important;
}
.ai-insight-card { padding: 1rem 1.1rem !important; }
.ai-empty-state { padding: 1.5rem !important; }

div[data-testid="stVerticalBlockBorderWrapper"] {
    border-color: var(--ai-border) !important;
    border-radius: 12px !important;
    background: #FFFFFF !important;
}
div[data-testid="stMetric"] {
    background: #FFFFFF !important;
    border: 1px solid var(--ai-border) !important;
    border-radius: 12px !important;
    padding: 1rem 1.05rem !important;
    box-shadow: 0 1px 2px rgba(16, 24, 40, 0.035) !important;
}
div[data-testid="stMetricLabel"] { color: #667085 !important; font-weight: 550 !important; }
div[data-testid="stMetricValue"] { color: #101828 !important; font-weight: 680 !important; letter-spacing: -0.04em !important; }
div[data-testid="stDataFrame"], div[data-testid="stTable"] {
    border: 1px solid var(--ai-border) !important;
    border-radius: 10px !important;
    overflow: hidden !important;
}
div[data-testid="stPlotlyChart"], div[data-testid="stVegaLiteChart"], div[data-testid="stArrowVegaLiteChart"] {
    border-radius: 10px !important;
    overflow: hidden !important;
}
div[data-testid="stTabs"] button[role="tab"] {
    font-weight: 550 !important;
    color: #667085 !important;
    padding: 0.55rem 0.8rem !important;
}
div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
    color: var(--ai-green) !important;
    font-weight: 650 !important;
}
div[data-testid="stExpander"] {
    border: 1px solid var(--ai-border) !important;
    border-radius: 10px !important;
    background: #FFFFFF !important;
    overflow: hidden !important;
}
.stButton > button, div[data-testid="stFormSubmitButton"] button {
    min-height: 38px !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
    transition: transform 120ms ease, box-shadow 120ms ease, border-color 120ms ease !important;
}
.stButton > button[kind="primary"], button[data-testid="stBaseButton-primary"] {
    background: var(--ai-green) !important;
    border-color: var(--ai-green) !important;
}
.stButton > button[kind="primary"]:hover, button[data-testid="stBaseButton-primary"]:hover {
    background: var(--ai-green-hover) !important;
    border-color: var(--ai-green-hover) !important;
    box-shadow: 0 3px 8px rgba(8, 126, 107, 0.18) !important;
}
.stButton > button[kind="secondary"]:hover, button[data-testid="stBaseButton-secondary"]:hover {
    border-color: #AEB9C7 !important;
    background: #F8FAFC !important;
}
:where(button, a, input, textarea, [role="combobox"], [tabindex]):focus-visible {
    outline: 3px solid rgba(8, 126, 107, 0.28) !important;
    outline-offset: 2px !important;
}
div[data-testid="stAlert"] { border-radius: 10px !important; }
hr { border-color: var(--ai-border) !important; }
@media (max-width: 900px) {
    .main .block-container, div[data-testid="stMainBlockContainer"], .stMainBlockContainer {
        padding: 1.75rem 1.25rem 2.5rem !important;
    }
    .ai-page-title { font-size: 1.55rem !important; }
}
@media (max-width: 640px) {
    .main .block-container, div[data-testid="stMainBlockContainer"], .stMainBlockContainer {
        padding: 1.25rem 0.85rem 2rem !important;
    }
    .ai-page-header { align-items: flex-start !important; }
    .ai-kpi-grid > .ai-kpi-card, .ai-kpi-card { min-height: 112px !important; padding: 0.8rem !important; }
}
@media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { scroll-behavior: auto !important; transition-duration: 0.01ms !important; animation-duration: 0.01ms !important; }
}



/* Workspace app design system: navigation, hierarchy, surfaces, and responsive behavior. */
:root {
    --dbx-ink: #F7F7F8;
    --dbx-side: #1B1B1B;
    --dbx-side-hover: #292929;
    --dbx-side-active: #3A2724;
    --dbx-side-text: #D5D5D5;
    --dbx-muted: #8A8F98;
    --dbx-line: #E5E7EB;
    --dbx-canvas: #F6F7F8;
    --dbx-brand: #FF3621;
    --dbx-brand-hover: #E64B35;
    --dbx-text: #202124;
    --dbx-body: #41464D;
    --dbx-subtle: #707780;
    --ai-bg: #F6F7F8;
    --ai-surface: #FFFFFF;
    --ai-surface-subtle: #F4F5F7;
    --ai-border: #E5E7EB;
    --ai-border-strong: #CDD1D7;
    --ai-text: #202124;
    --ai-body: #41464D;
    --ai-muted: #707780;
    --ai-green: #FF5A36;
    --ai-green-hover: #E64B35;
    --ai-green-soft: #FFF0EC;
    --ai-green-border: #FFC4B5;
    --primary-color: #FF3621;
    color-scheme: light;
}
html, body, .stApp, div[data-testid="stAppViewContainer"], div[data-testid="stMain"] {
    background: var(--dbx-canvas) !important;
    color: var(--dbx-text) !important;
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif !important;
}
.main .block-container, div[data-testid="stMainBlockContainer"], .stMainBlockContainer {
    max-width: 1680px !important;
    padding: 1rem 2rem 3rem !important;
}
header[data-testid="stHeader"] {
    height: 0 !important;
    min-height: 0 !important;
    background: transparent !important;
}
header[data-testid="stHeader"] > div { height: 0 !important; }
div[class*="st-key-databricks_workspace_topbar"] {
    position: sticky !important;
    top: 0 !important;
    z-index: 110 !important;
    background: #FFFFFF !important;
    border: 1px solid var(--dbx-line) !important;
    border-top: 3px solid var(--dbx-brand) !important;
    border-radius: 8px !important;
    padding: 0.55rem 0.8rem !important;
    margin: 0 0 1rem !important;
    box-shadow: 0 2px 8px rgba(20, 24, 28, 0.06) !important;
}
.dbx-topbar-brand {
    min-height: 38px; display: flex; align-items: center; gap: 0.7rem;
    white-space: nowrap; overflow: hidden;
}
.dbx-brand-mark {
    width: 30px; height: 30px; display: inline-flex; flex: 0 0 30px;
    align-items: center; justify-content: center; color: var(--dbx-brand);
}
.dbx-topbar-app-name { color: var(--dbx-text); font-size: 0.87rem; font-weight: 680; letter-spacing: -0.02em; }
.dbx-topbar-divider { height: 22px; width: 1px; background: var(--dbx-line); }
.dbx-topbar-breadcrumbs { min-width: 0; display: inline-flex; align-items: center; gap: 0.4rem; overflow: hidden; font-size: 0.8rem; }
.dbx-crumb-workspace { color: #747A82; overflow: hidden; text-overflow: ellipsis; }
.dbx-crumb-separator { color: #B0B4BA; }
.dbx-crumb-current { color: #202124; font-weight: 650; overflow: hidden; text-overflow: ellipsis; }
.dbx-topbar-user { height: 38px; display: flex; align-items: center; justify-content: flex-end; }
.top-nav-avatar { width: 30px !important; height: 30px !important; background: #F0F1F2 !important; color: #373B40 !important; border: 1px solid #D9DDE2 !important; font-size: 0.7rem !important; }
div.stButton > button[key*="top_sync_"] { min-height: 32px !important; height: 32px !important; border: 1px solid #D9DDE2 !important; border-radius: 6px !important; color: #41464D !important; background: #FFF !important; font-size: 0.73rem !important; }
div.stButton > button[key*="top_sync_"]:hover { background: #F4F5F6 !important; border-color: #AEB4BC !important; }

/* Dark workspace navigation with clear page grouping and active state. */
section[data-testid="stSidebar"],
section[data-testid="stSidebar"] > div:first-child,
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"],
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] {
    background: var(--dbx-side) !important;
    color: var(--dbx-ink) !important;
}
section[data-testid="stSidebar"] {
    border-right: 1px solid #303030 !important; box-shadow: none !important;
}
section[data-testid="stSidebar"]:not([aria-expanded="false"]) {
    width: 264px !important; min-width: 264px !important; max-width: 264px !important;
}
section[data-testid="stSidebar"] > div:first-child,
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"] {
    padding-left: 0.8rem !important; padding-right: 0.8rem !important;
}
header[data-testid="stSidebarHeader"], div[data-testid="stSidebarHeader"] {
    background: var(--dbx-side) !important; border: 0 !important;
}
section[data-testid="stSidebar"] div[data-testid="stSidebarCollapseButton"] button { color: #C8C8C8 !important; }
.saas-sidebar-brand { padding: 0.9rem 0.45rem 1rem !important; margin: 0 0 0.65rem !important; border-bottom: 1px solid #343434 !important; }
.saas-brand-icon { width: 34px !important; height: 34px !important; border-radius: 7px !important; background: var(--dbx-brand) !important; box-shadow: none !important; }
.saas-brand-title { color: #F4F4F5 !important; font-size: 0.86rem !important; }
.saas-brand-subtitle { color: #9A9A9A !important; font-size: 0.66rem !important; }
.saas-nav-group-label {
    color: #929292 !important; font-size: 0.64rem !important; font-weight: 650 !important;
    letter-spacing: 0.08em !important; padding: 0.78rem 0.65rem 0.28rem !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] { margin: 1px 0 !important; }
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a {
    min-height: 36px !important; height: 36px !important; padding: 0 0.65rem !important;
    border: 1px solid transparent !important; border-radius: 6px !important;
    background: transparent !important; color: #D0D0D0 !important; gap: 0.62rem !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span {
    color: #D0D0D0 !important; font-size: 0.77rem !important; font-weight: 500 !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a svg { color: #A6A6A6 !important; }
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a:hover {
    background: var(--dbx-side-hover) !important; border-color: #3A3A3A !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] {
    background: var(--dbx-side-active) !important; border-color: #624039 !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] span,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] svg {
    color: #FF9C88 !important; fill: #FF9C88 !important; font-weight: 650 !important;
}
section[data-testid="stSidebar"] div[data-testid="stTextInputRootElement"],
section[data-testid="stSidebar"] div[data-baseweb="input"],
section[data-testid="stSidebar"] div[data-baseweb="input"] > div {
    background: #262626 !important; border: 1px solid #414141 !important; border-radius: 6px !important;
}
section[data-testid="stSidebar"] div[data-testid="stTextInput"] input,
section[data-testid="stSidebar"] div[data-baseweb="input"] input {
    color: #F0F0F0 !important; -webkit-text-fill-color: #F0F0F0 !important;
}
section[data-testid="stSidebar"] div[data-testid="stTextInput"] input::placeholder,
section[data-testid="stSidebar"] div[data-baseweb="input"] input::placeholder {
    color: #A0A0A0 !important; -webkit-text-fill-color: #A0A0A0 !important;
}
section[data-testid="stSidebar"] label { color: #D0D0D0 !important; }
.dbx-nav-empty { padding: 0.65rem; color: #A0A0A0; font-size: 0.75rem; }
.saas-sidebar-footer { border-top: 1px solid #343434 !important; margin-top: 1rem !important; padding: 0.85rem 0.55rem !important; }
.saas-sidebar-tagline { color: #A2A2A2 !important; font-size: 0.7rem !important; line-height: 1.55 !important; }
.dbx-footer-accent { height: 2px; width: 30px; background: var(--dbx-brand); margin: 0 0 0.65rem; border-radius: 3px; }

/* Structured page headers and clean data surfaces. */
.ai-page-header {
    background: #FFFFFF !important; border: 1px solid #E2E5E9 !important;
    border-left: 4px solid var(--dbx-brand) !important; border-radius: 7px !important;
    padding: 1.15rem 1.35rem !important; margin: 0 0 1.25rem !important;
    box-shadow: 0 1px 2px rgba(20, 24, 28, 0.035) !important;
}
.ai-page-title { color: #202124 !important; font-size: 1.6rem !important; font-weight: 650 !important; letter-spacing: -0.035em !important; }
.ai-page-eyebrow { color: #C24431 !important; font-size: 0.65rem !important; font-weight: 700 !important; letter-spacing: 0.1em !important; }
.ai-page-desc { color: #707780 !important; font-size: 0.84rem !important; line-height: 1.55 !important; }
.ai-section-header { margin: 1.6rem 0 0.75rem !important; }
.ai-section-title { color: #202124 !important; font-size: 0.98rem !important; font-weight: 650 !important; }
.ai-section-subtitle { color: #737981 !important; font-size: 0.78rem !important; }
.ai-kpi-card, .ai-kpi-grid > .ai-kpi-card, div[data-testid="stMetric"] {
    background: #FFFFFF !important; border: 1px solid #E2E5E9 !important;
    border-radius: 7px !important; box-shadow: 0 1px 2px rgba(20, 24, 28, 0.035) !important;
}
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+1),
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+2),
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+3),
.ai-kpi-grid > .ai-kpi-card:nth-child(4n+4) { background: #FFFFFF !important; border-color: #E2E5E9 !important; }
.ai-kpi-card:hover { border-color: #C7CBD1 !important; box-shadow: 0 4px 12px rgba(20, 24, 28, 0.07) !important; transform: translateY(-1px); }
.ai-kpi-value, div[data-testid="stMetricValue"] { color: #202124 !important; }
.ai-insight-card, .ai-empty-state, div[data-testid="stVerticalBlockBorderWrapper"], div[data-testid="stExpander"] {
    border-color: #E2E5E9 !important; border-radius: 7px !important;
}
div[data-testid="stDataFrame"], div[data-testid="stTable"] { border: 1px solid #E2E5E9 !important; border-radius: 7px !important; overflow: hidden !important; }
div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] { color: #B83E2B !important; }
div[data-testid="stTabs"] [data-baseweb="tab-highlight"] { background: var(--dbx-brand) !important; }
.stButton > button, div[data-testid="stFormSubmitButton"] button { border-radius: 6px !important; }
.stButton > button[kind="primary"], button[data-testid="stBaseButton-primary"], div[data-testid="stFormSubmitButton"] button {
    background: var(--dbx-brand) !important; border-color: var(--dbx-brand) !important;
    color: #FFFFFF !important; box-shadow: none !important;
}
.stButton > button[kind="primary"]:hover, button[data-testid="stBaseButton-primary"]:hover,
div[data-testid="stFormSubmitButton"] button:hover {
    background: var(--dbx-brand-hover) !important; border-color: var(--dbx-brand-hover) !important;
}
div[data-testid="stAlert"] { border-radius: 7px !important; }
:where(button, a, input, textarea, [role="combobox"], [tabindex]):focus-visible {
    outline: 3px solid rgba(255, 84, 55, 0.34) !important; outline-offset: 2px !important;
}
hr { border-color: #E2E5E9 !important; }
@media (max-width: 900px) {
    .main .block-container, div[data-testid="stMainBlockContainer"], .stMainBlockContainer { padding: 0.8rem 1rem 2rem !important; }
    div[class*="st-key-databricks_workspace_topbar"] { padding: 0.45rem 0.55rem !important; }
    .dbx-topbar-app-name { display: none; }
}
@media (max-width: 640px) {
    .main .block-container, div[data-testid="stMainBlockContainer"], .stMainBlockContainer { padding: 0.65rem 0.65rem 1.5rem !important; }
    .dbx-topbar-breadcrumbs, .dbx-topbar-divider { display: none; }
    .ai-page-header { padding: 0.9rem 1rem !important; }
    .ai-page-title { font-size: 1.3rem !important; }
}
@media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { scroll-behavior: auto !important; transition-duration: 0.01ms !important; animation-duration: 0.01ms !important; }
}


div[class*="st-key-executive_persona_hero"] {
    background: linear-gradient(118deg, #FFFFFF 0%, #FFFFFF 62%, #FFF6F3 100%) !important;
    border: 1px solid #E2E5E9 !important;
    border-top: 3px solid #FF3621 !important;
    border-radius: 8px !important;
    padding: 1.35rem 1.45rem !important;
    margin: 0.25rem 0 1.1rem !important;
    box-shadow: 0 2px 8px rgba(20, 24, 28, 0.045) !important;
}
.dbx-overview-eyebrow { color: #BC432F; font-size: 0.66rem; font-weight: 700; letter-spacing: 0.1em; margin: 0 0 0.55rem; }
.dbx-overview-title { color: #202124 !important; font-size: clamp(1.7rem, 2.5vw, 2.3rem) !important; line-height: 1.13 !important; font-weight: 650 !important; letter-spacing: -0.045em !important; margin: 0 !important; }
.dbx-overview-description { color: #707780; font-size: 0.88rem; line-height: 1.5; margin: 0.55rem 0 0.5rem; }
.dbx-overview-identity { color: #7A8087; font-size: 0.72rem; margin-top: 0.55rem; }
.dbx-overview-identity strong { color: #444A50; font-weight: 600; }
.dbx-persona-chip { display: inline-flex; align-items: center; gap: 0.5rem; margin-top: 0.25rem; padding: 0.55rem 0.75rem; border-radius: 6px; background: #FFF0EC; border: 1px solid #FFC9BC; color: #A33D2B; font-size: 0.78rem; }
.dbx-persona-title { font-weight: 650; }
.dbx-persona-group { color: #76635F; font-size: 0.7rem; }

</style>
        """
    )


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
    """Render the searchable workspace navigation, filtered by the user's page grants."""
    allowed_set = set(allowed_pages) if allowed_pages is not None else None
    with st.sidebar:
        _render_html(
            '<div class="saas-sidebar-brand">'
            '<div class="saas-brand-icon">'
            '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">'
            '<path d="M5 5.5h8.2a6.5 6.5 0 1 1 0 13H5"></path>'
            '<path d="M5 10h7.4"></path>'
            '<path d="M5 14.5h7.4"></path>'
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
                visible_items = [item for item in visible_items if search_query in item[0].casefold()]
            if not visible_items:
                continue
            any_match = True
            _render_html(f'<div class="saas-nav-group-label">{_escape(group["group"])}</div>')
            for label, path, icon in visible_items:
                if _page_exists(path):
                    st.page_link(path, label=label, icon=icon)
                else:
                    _render_html(
                        f'<div class="ai-nav-pill-planned">'
                        f'<span>{_escape(label)}</span>'
                        f'<span class="ai-nav-soon-tag">Planned</span>'
                        f'</div>'
                    )
        if search_query and not any_match:
            _render_html('<div class="dbx-nav-empty">No matching pages</div>')

        _render_html(
            '<div class="saas-sidebar-footer">'
            '<div class="dbx-footer-accent"></div>'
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
    """Render the workspace-style top bar with page context and live controls."""
    crumbs = breadcrumbs or ["Residential Property Intelligence", current_page]
    crumbs_html = " <span class='dbx-crumb-separator'>›</span> ".join(
        f"<span class='dbx-crumb-current'>{_escape(c)}</span>" if i == len(crumbs) - 1
        else f"<span class='dbx-crumb-workspace'>{_escape(c)}</span>"
        for i, c in enumerate(crumbs)
    )

    with st.container(key="databricks_workspace_topbar"):
        left_col, right_col = st.columns([2.4, 1.0])
        with left_col:
            _render_html(
                '<div class="dbx-topbar-brand">'
                '<span class="dbx-brand-mark" aria-hidden="true">'
                '<svg width="21" height="21" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">'
                '<path d="M5 5.5h8.2a6.5 6.5 0 1 1 0 13H5" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>'
                '<path d="M5 10h7.4" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>'
                '<path d="M5 14.5h7.4" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>'
                '</svg>'
                '</span>'
                '<span class="dbx-topbar-app-name">Property Intelligence</span>'
                '<span class="dbx-topbar-divider"></span>'
                f'<span class="dbx-topbar-breadcrumbs">{crumbs_html}</span>'
                '</div>'
            )
        with right_col:
            status_col, user_col = st.columns([2.8, 0.7])
            with status_col:
                safe_key = "".join(ch if ch.isalnum() else "_" for ch in current_page)
                sync_label = f"● {status_text}  ↻" if status_text else "● Live Sync  ↻"
                if st.button(sync_label, key=f"top_sync_{safe_key}", use_container_width=True):
                    if hasattr(st, "cache_data") and hasattr(st.cache_data, "clear"):
                        st.cache_data.clear()
                    st.rerun()
            with user_col:
                tooltip_parts = [p for p in (user_display, active_role_label) if p]
                tooltip_attr = (
                    f' title="{_escape(" · ".join(tooltip_parts))}"'
                    if tooltip_parts
                    else ""
                )
                _render_html(
                    f'<div class="dbx-topbar-user"><div class="top-nav-avatar"{tooltip_attr}>'
                    f'{_escape(user_initials)}<span class="top-nav-avatar-chevron">⌄</span>'
                    '</div></div>'
                )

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
            f'<strong style="font-size:0.95rem;color:#202B38;">{_escape(title)}</strong>'
            f'<div style="font-size:0.78rem;color:#758294;">{_escape(subtitle)}</div>'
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
                f'<div style="background:#ffffff;border:1px solid #E5EAF0;border-left:4px solid {_get_tone(tone)["accent"]};'
                f'border-radius:8px;padding:0.75rem 0.9rem;margin-bottom:8px;">'
                f'<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">'
                f'<strong style="font-size:0.86rem;color:#202B38;">{_escape(alert.get("title", ""))}</strong>'
                f'{badge}'
                f'</div>'
                f'<div style="font-size:0.78rem;color:#758294;margin-bottom:6px;">{_escape(alert.get("explanation", ""))}</div>'
                f'<div style="font-size:0.74rem;color:#202B38;font-weight:600;">{_escape(alert.get("metric_info", ""))}</div>'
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
            '<strong style="font-size:0.92rem;color:#202B38;">Quick Actions</strong>'
            '<div style="font-size:0.76rem;color:#758294;">Direct navigation to key operational workflows</div>'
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
        st.dataframe(styled, use_container_width=True, hide_index=True)
    except (AttributeError, ImportError):
        formatted = renamed.copy()
        for col, fmt in formats.items():
            if col in formatted.columns:
                formatted[col] = formatted[col].map(
                    lambda val: fmt.format(val) if pd.notna(val) else "—"
                )
        st.dataframe(formatted, use_container_width=True, hide_index=True)
