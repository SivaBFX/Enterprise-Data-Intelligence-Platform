"""EDIP design system: consolidated visual tokens and base stylesheet.

Single source of truth for the Enterprise Data Intelligence Platform look
and feel. ``ui.apply_theme`` injects ``get_theme_css()`` on every page; all
component markup (the ``ai-*`` / ``saas-*`` classes emitted by ``utils.ui``
and the page renderers) is styled by the token-driven rules below. Never
hardcode hex values in components — extend :data:`TOKENS` instead.
"""

from typing import Dict

# ---------------------------------------------------------------------------
# Design tokens — the single palette.
# ---------------------------------------------------------------------------
TOKENS: Dict[str, str] = {
    # Brand
    "brand": "#FF3621",
    "brand-hover": "#E64B35",
    "brand-soft": "#FFF0EC",
    "brand-border": "#FFC4B5",
    # Ink & text
    "ink": "#202124",
    "body": "#41464D",
    "secondary": "#676D75",
    "muted": "#8A9098",
    # Surfaces & structure
    "canvas": "#F6F7F8",
    "surface": "#FFFFFF",
    "surface-subtle": "#F8FAFC",
    "border": "#E5E7EB",
    "border-strong": "#CDD1D7",
    # Semantic (single source for ui.TONE_STYLES)
    "success": "#15803D",
    "warning": "#D97706",
    "warning-text": "#B45309",
    "danger": "#DC2626",
    "info": "#3478C8",
    "info-text": "#1D4ED8",
    # Semantic soft surfaces (tone badge backgrounds / borders / dots)
    "success-soft": "#EBF8F0",
    "success-border": "#B4E3C7",
    "warning-soft": "#FEF7EA",
    "warning-border": "#F8D8A0",
    "danger-soft": "#FEF2F2",
    "danger-border": "#FECACA",
    "info-soft": "#EFF6FF",
    "info-border": "#BFDBFE",
    "neutral-soft": "#F1F5F9",
    "neutral-border": "#E2E8F0",
    "neutral-text": "#475569",
    "neutral-dot": "#64748B",
    # Sidebar skyline art accents (decorative footer graphic)
    "skyline-fill": "#3A2A27",
    "skyline-highlight": "#5A3029",
    "skyline-stroke": "#FF7158",
    "skyline-dot": "#FF9A86",
    # Elevation (subtle by design — no dramatic shadows)
    "shadow-card": "0 1px 2px rgba(22, 35, 58, 0.05)",
    "shadow-lift": "0 6px 18px rgba(22, 35, 58, 0.08)",
}

# Chart accents for st.bar_chart / st.line_chart (Streamlit requires a literal
# hex). The palette is fixed to exactly two approved colors: brand red for the
# primary series, deep teal for secondary/reference marks.
CHART_COLORS: Dict[str, str] = {
    "brand": "#eb2010",
    "info": "#245261",
    "warning": "#eb2010",
    "muted": "#245261",
}


def _tokens_css() -> str:
    """Emit the ``--edip-*`` custom properties plus Streamlit theme vars."""
    edip_vars = "\n".join(
        f"    --edip-{name}: {value};" for name, value in sorted(TOKENS.items())
    )
    streamlit_vars = (
        "    --background-color: var(--edip-canvas);\n"
        "    --secondary-background-color: var(--edip-surface);\n"
        "    --primary-color: var(--edip-brand);\n"
        "    --text-color: var(--edip-ink);"
    )
    return f":root, .stApp {{\n{edip_vars}\n{streamlit_vars}\n}}"


# ---------------------------------------------------------------------------
# Base stylesheet. Organized by layer; every selector used by app markup is
# covered here. Token references only — no literal hexes below this line.
# ---------------------------------------------------------------------------
_BASE_CSS = """
/* ============ 1. Canvas & typography ============ */
html, body, .stApp,
div[data-testid="stAppViewContainer"],
div[data-testid="stMain"] {
    background-color: var(--edip-canvas) !important;
    color: var(--edip-ink) !important;
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
    font-feature-settings: "cv11", "ss01";
}

/* Numbers never jitter as data refreshes. */
.ai-kpi-value, .ai-stat-tile-value, td, th, .stMetricValue span {
    font-variant-numeric: tabular-nums;
}

h1, h2, h3, h4 {
    color: var(--edip-ink);
    letter-spacing: -0.01em;
}

hr {
    border: none;
    border-top: 1px solid var(--edip-border);
    margin: 0.75rem 0;
}

/* ============ 2. Streamlit header overlap fix ============ */
header[data-testid="stHeader"] {
    background: transparent !important;
    height: 3.25rem !important;
    pointer-events: none;
    z-index: 100 !important;
}
header[data-testid="stHeader"] * { pointer-events: auto; }
header[data-testid="stHeader"] svg,
header[data-testid="stHeader"] button,
header[data-testid="stHeader"] span {
    color: var(--edip-muted) !important;
}

/* ============ 3. Main container ============ */
.main .block-container,
div[data-testid="stMainBlockContainer"],
.stMainBlockContainer {
    max-width: 1440px !important;
    padding-top: 4.25rem !important;
    padding-bottom: 2.25rem !important;
    padding-left: 1.6rem !important;
    padding-right: 1.6rem !important;
}

div[data-testid="stMarkdownContainer"] b { color: var(--edip-ink); }
div[data-testid="stMarkdownContainer"] code {
    background: var(--edip-surface-subtle);
    border: 1px solid var(--edip-border);
    border-radius: 4px;
    padding: 1px 5px;
    font-size: 0.82em;
    color: var(--edip-body);
}
div[data-testid="stMarkdownContainer"] li { color: var(--edip-body); }

/* ============ 4. Sidebar ============ */
section[data-testid="stSidebar"] {
    background-color: var(--edip-surface) !important;
    border-right: 1px solid var(--edip-border) !important;
}
section[data-testid="stSidebar"]:not([aria-expanded="false"]) {
    min-width: 250px !important;
    max-width: 280px !important;
    width: 268px !important;
}
section[data-testid="stSidebar"],
section[data-testid="stSidebar"] > div,
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"],
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] {
    padding-top: 0 !important;
}
div[data-testid="stSidebarHeader"] { min-height: 0 !important; }

/* Brand block */
.saas-sidebar-brand {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 14px 16px 12px 16px;
    border-bottom: 1px solid var(--edip-border);
    margin-bottom: 10px;
}
.saas-brand-icon {
    width: 30px; height: 30px;
    border-radius: 8px;
    background: var(--edip-brand);
    display: flex; align-items: center; justify-content: center;
    flex: 0 0 30px;
}
.saas-brand-title {
    font-size: 0.90rem; font-weight: 700; color: var(--edip-ink);
    letter-spacing: -0.01em; line-height: 1.2;
}
.saas-brand-subtitle {
    font-size: 0.68rem; color: var(--edip-muted); font-weight: 500;
    margin-top: 1px;
}
.saas-nav-group-label {
    font-size: 0.64rem; font-weight: 700; letter-spacing: 0.10em;
    text-transform: uppercase; color: var(--edip-muted);
    padding: 12px 16px 4px 16px;
}

/* Nav entries */
section[data-testid="stSidebar"] div[data-testid="stPageLink"] { margin-bottom: 1px; }
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a {
    display: flex; align-items: center;
    padding: 7px 12px 7px 10px !important;
    border-radius: 7px;
    border-left: 2px solid transparent;
    color: var(--edip-secondary) !important;
    font-size: 0.84rem !important;
    font-weight: 550;
    text-decoration: none;
    transition: background-color 0.12s ease, color 0.12s ease;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span {
    font-size: 0.84rem !important;
    color: inherit !important;
    padding: 0 !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a svg {
    width: 17px; height: 17px; opacity: 0.75;
    color: inherit !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a:hover {
    background: var(--edip-surface-subtle);
    color: var(--edip-ink) !important;
    border-left-color: var(--edip-border-strong);
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] {
    background: var(--edip-brand-soft);
    border-left: 2px solid var(--edip-brand);
    color: var(--edip-ink) !important;
    font-weight: 650;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] span,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] svg {
    color: var(--edip-brand-hover) !important;
    opacity: 1;
}
section[data-testid="stSidebar"] div[data-testid="stSidebarCollapseButton"] button {
    background: var(--edip-surface) !important;
    border: 1px solid var(--edip-border) !important;
    border-radius: 7px !important;
    color: var(--edip-secondary) !important;
}

/* Planned nav pills */
.ai-nav-pill-planned {
    display: flex; align-items: center; justify-content: space-between;
    gap: 6px;
    padding: 6px 10px;
    margin-bottom: 3px;
    border: 1px dashed var(--edip-border-strong);
    border-radius: 7px;
    background: var(--edip-surface-subtle);
    color: var(--edip-muted);
    font-size: 0.80rem;
    font-weight: 550;
}
.ai-nav-soon-tag {
    font-size: 0.60rem; font-weight: 700; letter-spacing: 0.06em;
    text-transform: uppercase;
    background: var(--edip-border);
    color: var(--edip-secondary);
    border-radius: 4px;
    padding: 2px 5px;
}

/* Sidebar footer */
.saas-sidebar-footer {
    margin-top: 18px;
    padding: 0 16px 10px 16px;
    border-top: 1px solid var(--edip-border);
    padding-top: 12px;
}
.saas-sidebar-tagline {
    font-size: 0.70rem; color: var(--edip-muted);
    font-weight: 600; letter-spacing: 0.02em;
    line-height: 1.45;
    margin-top: 6px;
}

/* ============ 5. Top navigation ============ */
.ai-nav-anchor { height: 0; }
.top-nav-avatar {
    display: inline-flex; align-items: center; gap: 4px;
    background: var(--edip-brand-soft);
    border: 1px solid var(--edip-brand-border);
    color: var(--edip-brand-hover);
    font-size: 0.76rem; font-weight: 700;
    border-radius: 999px;
    padding: 4px 10px;
    cursor: default;
}
.top-nav-avatar-chevron {
    font-size: 0.55rem; opacity: 0.7;
}

/* Page links rendered in the main container (top-nav utility row) */
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a {
    color: var(--edip-secondary) !important;
    font-size: 0.82rem !important;
    text-decoration: none;
    border: 1px solid var(--edip-border);
    border-radius: 7px;
    background: var(--edip-surface);
    padding: 5px 12px !important;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-height: 38px;
    text-align: center;
    transition: border-color 0.12s ease, color 0.12s ease;
}
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a div,
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a span {
    color: inherit !important;
    font-size: 0.82rem !important;
}
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a:hover {
    border-color: var(--edip-brand-border);
    color: var(--edip-brand-hover) !important;
}
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a[aria-current="page"] {
    background: var(--edip-brand-soft);
    border-color: var(--edip-brand-border);
    color: var(--edip-brand-hover) !important;
    font-weight: 650;
}

div[data-testid="stColumn"] > div[data-testid="stPageLink"] a {
    color: var(--edip-secondary) !important;
    font-size: 0.82rem !important;
    text-decoration: none;
}
div[data-testid="stColumn"] > div[data-testid="stPageLink"] a:hover {
    color: var(--edip-brand-hover) !important;
}

/* HTML anchor styled to match secondary st.button exactly (Genie bar row) */
.ai-action-link {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 100%;
    min-height: 2.4rem;
    box-sizing: border-box;
    border: 1px solid var(--edip-border-strong);
    border-radius: 7px;
    background: var(--edip-surface);
    color: var(--edip-body) !important;
    font-size: 0.82rem !important;
    font-weight: 600;
    text-decoration: none !important;
    white-space: nowrap;
    transition: border-color 0.12s ease, background-color 0.12s ease, color 0.12s ease;
}
.ai-action-link:hover {
    border-color: var(--edip-brand-border);
    background: var(--edip-surface-subtle);
    color: var(--edip-ink) !important;
}

/* ============ 6. Buttons ============ */
div.stButton > button {
    border-radius: 7px !important;
    border: 1px solid var(--edip-border-strong) !important;
    color: var(--edip-body) !important;
    font-weight: 600 !important;
    font-size: 0.82rem !important;
    background: var(--edip-surface) !important;
    box-shadow: none !important;
    transition: border-color 0.12s ease, background-color 0.12s ease;
}
div.stButton > button:hover {
    border-color: var(--edip-brand-border) !important;
    background: var(--edip-surface-subtle) !important;
    color: var(--edip-ink) !important;
}
div.stButton > button[kind="primary"] {
    background: var(--edip-brand) !important;
    border-color: var(--edip-brand) !important;
    color: #FFFFFF !important;
}
div.stButton > button[kind="primary"]:hover {
    background: var(--edip-brand-hover) !important;
    border-color: var(--edip-brand-hover) !important;
}
div.stButton > button span {
    color: inherit !important;
    font-size: 0.82rem !important;
    font-weight: 600 !important;
}

/* Persona switcher pills */
div.stButton > button[key*="persona_btn_"] {
    background: var(--edip-surface) !important;
    border: 1px solid var(--edip-border-strong) !important;
    border-radius: 999px !important;
    color: var(--edip-secondary) !important;
    font-size: 0.78rem !important;
    padding: 3px 12px !important;
}
div.stButton > button[key*="persona_btn_"] span { font-size: 0.78rem !important; }
div.stButton > button[key*="persona_btn_"]:hover {
    border-color: var(--edip-brand-border) !important;
    color: var(--edip-ink) !important;
}
div.stButton > button[key*="persona_btn_"][kind="primary"] {
    background: var(--edip-brand-soft) !important;
    border-color: var(--edip-brand-border) !important;
    color: var(--edip-brand-hover) !important;
}
div.stButton > button[key*="persona_btn_"][kind="primary"] span {
    color: var(--edip-brand-hover) !important;
    font-weight: 700 !important;
}

/* Top-nav sync button */
div.stButton > button[key*="top_sync_"] {
    background: var(--edip-surface) !important;
    border: 1px solid var(--edip-border) !important;
    border-radius: 999px !important;
    color: var(--edip-secondary) !important;
    font-size: 0.74rem !important;
    padding: 2px 10px !important;
}
div.stButton > button[key*="top_sync_"]:hover {
    border-color: var(--edip-brand-border) !important;
    color: var(--edip-brand-hover) !important;
}

/* Genie follow-up / suggested-question chips */
div.stButton > button[key*="followup_"],
div.stButton > button[key*="genie_suggest"],
div.stButton > button[key*="genie_btn_"] {
    background: var(--edip-surface) !important;
    border: 1px solid var(--edip-border) !important;
    border-radius: 999px !important;
    color: var(--edip-secondary) !important;
    font-size: 0.76rem !important;
    padding: 2px 11px !important;
}
div.stButton > button[key*="followup_"]:hover,
div.stButton > button[key*="genie_suggest"]:hover,
div.stButton > button[key*="genie_btn_"]:hover {
    border-color: var(--edip-brand-border) !important;
    color: var(--edip-brand-hover) !important;
    background: var(--edip-brand-soft) !important;
}
div.stButton > button[key*="followup_"] span,
div.stButton > button[key*="genie_suggest"] span,
div.stButton > button[key*="genie_btn_"] span { font-size: 0.76rem !important; }

/* Download / form submit */
div[data-testid="stDownloadButton"] > button {
    border: 1px solid var(--edip-border-strong) !important;
    border-radius: 7px !important;
    color: var(--edip-body) !important;
    font-size: 0.80rem !important;
    background: var(--edip-surface) !important;
}
div[data-testid="stDownloadButton"] > button:hover {
    border-color: var(--edip-brand-border) !important;
    color: var(--edip-brand-hover) !important;
}
div[data-testid="stDownloadButton"] > button span { font-size: 0.80rem !important; }
div[data-testid="stFormSubmitButton"] button {
    border-radius: 7px !important;
    border: 1px solid var(--edip-brand) !important;
    color: var(--edip-brand-hover) !important;
    background: var(--edip-surface) !important;
    font-weight: 650 !important;
}
div[data-testid="stFormSubmitButton"] button[kind="primary"] {
    background: var(--edip-brand) !important;
    color: #FFFFFF !important;
}
div[data-testid="stFormSubmitButton"] button[kind="primary"]:hover {
    background: var(--edip-brand-hover) !important;
}
div[data-testid="stFormSubmitButton"] button[kind="primary"] span { color: #FFFFFF !important; }

/* ============ 7. Form controls ============ */
div[data-baseweb="input"],
div[data-baseweb="select"] {
    border-radius: 7px !important;
}
div[data-baseweb="input"] > div,
div[data-baseweb="select"] > div {
    border-color: var(--edip-border-strong) !important;
    background: var(--edip-surface) !important;
}
div[data-baseweb="input"]:hover > div,
div[data-baseweb="select"]:hover > div {
    border-color: var(--edip-brand-border) !important;
}
div[data-baseweb="input"]:focus-within > div,
div[data-baseweb="select"]:focus-within > div {
    border-color: var(--edip-brand) !important;
}
div[data-baseweb="input"] input {
    color: var(--edip-ink) !important;
    font-size: 0.86rem !important;
}
div[data-baseweb="input"] input::placeholder { color: var(--edip-muted) !important; }
div[data-baseweb="select"] div[role="combobox"] {
    color: var(--edip-ink) !important;
    font-size: 0.86rem !important;
}
div[data-baseweb="select"] svg { fill: var(--edip-muted) !important; }

li[role="option"] span { color: var(--edip-body) !important; font-size: 0.86rem !important; }
li[role="option"]:hover { background: var(--edip-surface-subtle) !important; }
li[role="option"][aria-selected="true"] { background: var(--edip-brand-soft) !important; }
li[role="option"][aria-selected="true"] span { color: var(--edip-brand-hover) !important; font-weight: 600 !important; }

button[data-baseweb="tab"] {
    color: var(--edip-secondary) !important;
    font-size: 0.84rem !important;
    font-weight: 600 !important;
    border-radius: 7px 7px 0 0 !important;
}
button[data-baseweb="tab"]:hover { color: var(--edip-ink) !important; }
button[data-baseweb="tab"][aria-selected="true"] {
    color: var(--edip-brand-hover) !important;
}

div[data-testid="stWidgetLabel"] span {
    color: var(--edip-secondary) !important;
    font-size: 0.80rem !important;
    font-weight: 600 !important;
}

div[data-testid="stTextArea"] textarea {
    border-radius: 7px !important;
    border-color: var(--edip-border-strong) !important;
    color: var(--edip-ink) !important;
    font-size: 0.86rem !important;
}
div[data-testid="stTextArea"] textarea:focus {
    border-color: var(--edip-brand) !important;
}
div[data-testid="stTextArea"] textarea::placeholder { color: var(--edip-muted) !important; }

/* ============ 8. KPI cards ============ */
.ai-kpi-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(148px, 1fr));
    gap: 12px;
    margin-bottom: 14px;
}
.ai-kpi-card {
    background: var(--edip-surface);
    border: 1px solid var(--edip-border);
    border-radius: 8px;
    padding: 12px 14px 10px 14px;
    box-shadow: var(--edip-shadow-card);
    display: flex;
    flex-direction: column;
    min-height: 104px;
    transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.ai-kpi-card:hover {
    border-color: var(--edip-border-strong);
    box-shadow: var(--edip-shadow-lift);
}
.ai-kpi-top {
    display: flex; align-items: center; justify-content: space-between;
    gap: 8px; margin-bottom: 6px;
}
.ai-kpi-label {
    font-size: 0.72rem; font-weight: 700; letter-spacing: 0.05em;
    text-transform: uppercase; color: var(--edip-secondary);
    line-height: 1.25;
}
.ai-kpi-value {
    font-size: 1.62rem; font-weight: 800; color: var(--edip-ink);
    letter-spacing: -0.02em; line-height: 1.15;
}
.ai-kpi-footer {
    display: flex; align-items: center; justify-content: space-between;
    gap: 8px; margin-top: auto; padding-top: 6px;
    min-height: 22px;
}
.ai-kpi-caption {
    font-size: 0.72rem; color: var(--edip-muted); font-weight: 500;
}
.ai-kpi-source { font-size: 0.68rem; color: var(--edip-muted); }
.ai-kpi-circle-icon {
    display: inline-flex; align-items: center; justify-content: center;
    width: 24px; height: 24px; border-radius: 999px;
    background: var(--edip-brand-soft);
    color: var(--edip-brand-hover);
    font-size: 0.80rem; line-height: 1;
}
.ai-kpi-card .ai-badge { flex: 0 0 auto; }

/* ============ 9. Badges ============ */
.ai-badge {
    display: inline-flex; align-items: center; gap: 5px;
    font-size: 0.68rem; font-weight: 700;
    letter-spacing: 0.02em;
    padding: 2px 8px;
    border-radius: 999px;
    border-width: 1px; border-style: solid;
    line-height: 1.4;
    white-space: nowrap;
}
.ai-badge-dot {
    width: 5px; height: 5px; border-radius: 999px;
    display: inline-block;
}

/* ============ 10. Page header ============ */
.ai-page-header {
    display: flex; align-items: flex-end; justify-content: space-between;
    gap: 18px;
    padding: 2px 0 12px 0;
    margin-bottom: 14px;
    border-bottom: 1px solid var(--edip-border);
}
.ai-page-header-main { min-width: 0; }
.ai-page-eyebrow {
    font-size: 0.68rem; font-weight: 700; letter-spacing: 0.10em;
    text-transform: uppercase; color: var(--edip-brand);
    margin-bottom: 3px;
}
.ai-page-title {
    font-size: 1.32rem; font-weight: 750; color: var(--edip-ink);
    letter-spacing: -0.02em; line-height: 1.2; margin: 0;
}
.ai-page-desc {
    font-size: 0.85rem; color: var(--edip-secondary);
    margin: 4px 0 0 0 !important; line-height: 1.45; max-width: 640px;
}
.ai-page-meta {
    display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
    padding-bottom: 3px;
}
.ai-period-pill {
    display: inline-flex; align-items: center;
    font-size: 0.72rem; font-weight: 650;
    color: var(--edip-secondary);
    background: var(--edip-surface);
    border: 1px solid var(--edip-border);
    border-radius: 999px;
    padding: 3px 10px;
    white-space: nowrap;
}

/* ============ 11. Sections & labels ============ */
.ai-section-header {
    display: flex; align-items: center; justify-content: space-between;
    gap: 12px;
    margin-bottom: 10px;
}
.ai-section-header.compact { margin-bottom: 6px; }
.ai-section-title {
    font-size: 0.95rem; font-weight: 700; color: var(--edip-ink);
    letter-spacing: -0.01em; line-height: 1.3;
}
.ai-section-subtitle {
    font-size: 0.78rem; color: var(--edip-muted);
    margin-top: 2px; line-height: 1.4;
}
.ai-hairline {
    border: none; border-top: 1px solid var(--edip-border);
    margin: 12px 0;
}
.ai-micro-label {
    font-size: 0.66rem; font-weight: 700; letter-spacing: 0.08em;
    text-transform: uppercase; color: var(--edip-muted);
}
.ai-domain-inline-label {
    font-size: 0.72rem; font-weight: 650; color: var(--edip-secondary);
}
.ai-persona-mint-token {
    display: inline-flex; align-items: center;
    font-size: 0.70rem; font-weight: 650;
    color: var(--edip-brand-hover);
    background: var(--edip-brand-soft);
    border: 1px solid var(--edip-brand-border);
    border-radius: 999px;
    padding: 2px 8px;
}

/* ============ 12. Insight & decision cards ============ */
.ai-insight-card,
.ai-decision-card {
    background: var(--edip-surface);
    border: 1px solid var(--edip-border);
    border-left: 3px solid var(--edip-secondary);
    border-radius: 8px;
    padding: 16px 18px;
    box-shadow: var(--edip-shadow-card);
}
/* Roomier stacked insight cards inside the fixed-height insights card */
.ai-insight-card { margin-bottom: 14px; }
.ai-insight-card:last-child { margin-bottom: 0; }
/* Brief cards: equal height in a grid row, link pill pinned to the bottom */
.ai-decision-card {
    display: flex; flex-direction: column;
}
.ai-decision-card > div:first-child { flex: 1 1 auto; }
.ai-decision-card > div:last-child { margin-top: 8px; }
.ai-decision-icon {
    font-size: 1.05rem; line-height: 1; flex: 0 0 auto;
}
.ai-brief-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
    gap: 12px;
}
.ai-insight-head {
    display: flex; align-items: center; justify-content: space-between;
    gap: 10px; margin-bottom: 4px;
}
.ai-insight-title {
    font-size: 0.88rem; font-weight: 700; color: var(--edip-ink);
}
.ai-insight-body {
    font-size: 0.82rem; color: var(--edip-body); line-height: 1.5;
}

.ai-decision-card.tone-blue { border-left-color: var(--edip-info); }
.ai-decision-card.tone-emerald { border-left-color: var(--edip-brand); }
.ai-decision-card.tone-orange { border-left-color: var(--edip-warning); }
.ai-decision-header {
    display: flex; align-items: center; justify-content: flex-start;
    gap: 8px; margin-bottom: 6px;
}
.ai-decision-title {
    font-size: 0.88rem; font-weight: 700; color: var(--edip-ink);
    line-height: 1.35;
}
.ai-decision-desc {
    font-size: 0.80rem; color: var(--edip-body); line-height: 1.5;
}
.ai-decision-pill {
    display: inline-flex; align-items: center;
    font-size: 0.70rem !important; font-weight: 700;
    color: var(--edip-brand-hover) !important;
    background: var(--edip-brand-soft);
    border: 1px solid var(--edip-brand-border);
    border-radius: 999px;
    padding: 3px 10px !important;
    text-decoration: none !important;
    cursor: pointer;
    transition: background-color 0.12s ease;
}
.ai-decision-pill:hover { background: var(--edip-surface); }

/* ============ 13. Approval workflow cards ============ */
.ai-approval-header {
    display: flex; align-items: flex-start; justify-content: space-between;
    gap: 12px; margin-bottom: 8px;
}
.ai-approval-title {
    font-size: 0.90rem; font-weight: 700; color: var(--edip-ink);
    line-height: 1.3;
}
.ai-approval-sub {
    font-size: 0.76rem; color: var(--edip-muted); margin-top: 2px;
}
.ai-approval-divider {
    border: none; border-top: 1px solid var(--edip-border);
    margin: 10px 0;
}
.ai-approval-evidence {
    font-size: 0.78rem; color: var(--edip-body);
    line-height: 1.55;
}
.ai-approval-meta-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
    gap: 8px 14px;
}
.ai-approval-meta-label {
    font-size: 0.64rem; font-weight: 700; letter-spacing: 0.06em;
    text-transform: uppercase; color: var(--edip-muted);
}
.ai-approval-meta-value {
    font-size: 0.80rem; font-weight: 650; color: var(--edip-ink);
    margin-top: 1px;
}
.ai-approval-meta-value.priority { color: var(--edip-danger); }
.ai-approval-section-title {
    font-size: 0.68rem; font-weight: 700; letter-spacing: 0.07em;
    text-transform: uppercase; color: var(--edip-secondary);
    margin-bottom: 4px;
}
.ai-approval-copy { font-size: 0.80rem; color: var(--edip-body); line-height: 1.5; }

/* ============ 14. Stat tiles, user chip, brand ============ */
.ai-stat-tile {
    background: var(--edip-surface);
    border: 1px solid var(--edip-border);
    border-radius: 8px;
    padding: 10px 12px;
}
.ai-stat-tile.tone-success { border-left: 3px solid var(--edip-success); }
.ai-stat-tile.tone-warning { border-left: 3px solid var(--edip-warning); }
/* Equal-height stat tile row (detail panel: Impact / Threshold / Guardrail) */
.ai-stat-tiles {
    display: flex; align-items: stretch; gap: 10px;
    margin: 2px 0 6px; flex-wrap: wrap;
}
.ai-stat-tiles .ai-stat-tile {
    flex: 1 1 0; min-width: 140px;
    display: flex; flex-direction: column; justify-content: center;
}
@media (max-width: 640px) {
    .ai-stat-tiles .ai-stat-tile { min-width: 100%; }
}
.ai-stat-tile-label {
    font-size: 0.70rem; font-weight: 700; letter-spacing: 0.04em;
    text-transform: uppercase; color: var(--edip-secondary);
}
.ai-stat-tile-value {
    font-size: 0.98rem; font-weight: 700; color: var(--edip-ink);
    margin-top: 2px; letter-spacing: -0.01em; line-height: 1.35;
}

.ai-user-chip {
    display: flex; align-items: center; gap: 10px;
}
.ai-user-avatar {
    width: 32px; height: 32px; border-radius: 999px;
    background: var(--edip-brand-soft);
    border: 1px solid var(--edip-brand-border);
    color: var(--edip-brand-hover);
    display: inline-flex; align-items: center; justify-content: center;
    font-size: 0.72rem; font-weight: 700;
}
.ai-user-name { font-size: 0.82rem; font-weight: 700; color: var(--edip-ink); line-height: 1.2; }
.ai-user-role { font-size: 0.70rem; color: var(--edip-muted); font-weight: 550; }
.ai-user-meta { display: flex; flex-direction: column; min-width: 0; }

.ai-brand { display: flex; align-items: center; gap: 9px; }
.ai-brand-mark {
    width: 28px; height: 28px; border-radius: 7px;
    background: var(--edip-brand); color: #FFFFFF;
    display: inline-flex; align-items: center; justify-content: center;
    font-size: 0.85rem; font-weight: 800;
}
.ai-brand-title { font-size: 0.92rem; font-weight: 750; color: var(--edip-ink); letter-spacing: -0.01em; }
.ai-brand-subtitle { font-size: 0.68rem; color: var(--edip-muted); font-weight: 500; }

/* ============ 15. Empty states ============ */
.ai-empty-state {
    display: flex; flex-direction: column; align-items: center;
    justify-content: center;
    text-align: center;
    padding: 26px 18px;
    background: var(--edip-surface);
    border: 1px dashed var(--edip-border-strong);
    border-radius: 8px;
}
.ai-empty-title {
    font-size: 0.92rem; font-weight: 700; color: var(--edip-ink);
    margin-bottom: 4px;
}
.ai-empty-msg {
    font-size: 0.80rem; color: var(--edip-secondary);
    max-width: 460px; line-height: 1.5;
}

/* ============ 16. Streamlit data surfaces ============ */
div[data-testid="stAlert"] {
    border-radius: 8px !important;
    border-width: 1px !important;
}
div[data-testid="stAlert"] div { font-size: 0.84rem !important; }

div[data-testid="stDataFrame"] {
    border: 1px solid var(--edip-border);
    border-radius: 8px;
    overflow: hidden;
}
div[data-testid="stArrowVegaLiteChart"] {
    border: 1px solid var(--edip-border);
    border-radius: 8px;
    padding: 6px 4px;
    background: var(--edip-surface);
}

div[data-testid="stExpander"] {
    border: 1px solid var(--edip-border) !important;
    border-radius: 8px !important;
    background: var(--edip-surface) !important;
}
div[data-testid="stExpander"] summary { font-size: 0.84rem !important; }
div[data-testid="stExpander"] summary svg { fill: var(--edip-muted); }

div[data-testid="stMetric"] {
    background: var(--edip-surface);
    border: 1px solid var(--edip-border);
    border-radius: 8px;
    padding: 10px 12px;
}
div[data-testid="stMetricLabel"] label { font-size: 0.72rem !important; color: var(--edip-secondary); }
/* Streamlit 1.68 renders the metric value text in a child <div> (fontSize:
   inherit), not a <span> — target both so the rule always matches. */
div[data-testid="stMetricValue"], div[data-testid="stMetricValue"] > div {
    font-size: 1.35rem !important;
    color: var(--edip-ink);
    font-weight: 800;
    font-variant-numeric: tabular-nums !important;
    white-space: nowrap !important;
    overflow: visible !important;
    text-overflow: clip !important;
    line-height: 1.25 !important;
}

/* Borderless container cleanup (chart_card uses st.container(border=True)) */
div[data-testid="stVerticalBlockBorderWrapper"] {
    border: 1px solid var(--edip-border) !important;
    border-radius: 8px !important;
    padding: 0 !important;
}
div[data-testid="stVerticalBlockBorderWrapper"] > div {
    padding: 12px 14px !important;
}

/* Equal-height columns so cards in a row stretch to the tallest sibling.
   Streamlit 1.68 computes flex/height estimates for blocks; when an estimate
   is shorter than the real content, a bordered card inside a column is
   compressed and its text/buttons spill past the card border. Force blocks
   in columns to size from their actual content. */
div[data-testid="stHorizontalBlock"] {
    align-items: stretch !important;
    height: auto !important;
}
div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
    display: flex !important;
    flex-direction: column !important;
}
div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] > div[data-testid="stVerticalBlock"] {
    flex: 1 0 auto !important;
    height: auto !important;
    display: flex !important;
    flex-direction: column !important;
}
div[data-testid="stColumn"] div[data-testid="stVerticalBlock"] div[data-testid="stVerticalBlock"] {
    flex: 1 0 auto !important;
    height: auto !important;
}
/* Side-by-side cards match heights: in Streamlit 1.68 the bordered card IS
   the stVerticalBlock div, and arbitrary non-flex wrappers can sit between it
   and the column. Make every wrapper with a direct block child a flex column
   and let blocks grow, so the card stretches to the tallest sibling no matter
   how deep it is nested. */
div[data-testid="stColumn"] div:has(> div[data-testid="stVerticalBlock"]) {
    display: flex !important;
    flex-direction: column !important;
}
div[data-testid="stColumn"] div > div[data-testid="stVerticalBlock"] {
    flex: 1 0 auto !important;
    height: auto !important;
}

/* ============ 17. Persona workspace: tiles, queues, detail headers ============ */
.ai-tile-head {
    display: flex; justify-content: space-between; align-items: center; gap: 6px;
}
.ai-tile-title {
    font-size: 0.86rem; font-weight: 700; color: var(--edip-ink);
}
.ai-tile-sub {
    font-size: 0.75rem; color: var(--edip-secondary);
    line-height: 1.35; min-height: 34px; margin-top: 4px;
}
.ai-tile-meta {
    font-size: 0.70rem; font-weight: 600; margin: 6px 0 8px 0;
    color: var(--edip-secondary);
}
.ai-tile-meta.tone-success { color: var(--edip-success); }
.ai-tile-meta.tone-info { color: var(--edip-info-text); }
.ai-queue-title {
    font-size: 0.86rem; font-weight: 700; color: var(--edip-ink);
    line-height: 1.3; margin-bottom: 3px;
}
.ai-queue-sub {
    font-size: 0.76rem; color: var(--edip-secondary); margin-bottom: 6px;
}
.ai-detail-title {
    /* !important required: Streamlit 1.68 styles headings via nested wrapper
       selectors (& h2, specificity 0,1,1) that out-specify this class rule. */
    font-size: 1.15rem !important; font-weight: 700 !important; color: var(--edip-ink);
    letter-spacing: -0.01em; margin: 2px 0 6px 0 !important; line-height: 1.3 !important;
    padding: 0 !important;
}
.ai-detail-sub {
    font-size: 0.83rem; color: var(--edip-secondary);
}

/* Q/A transcript rows (AI Business Assistant) */
.ai-qa-head {
    display: flex; align-items: center; gap: 10px;
    margin-bottom: 12px; padding-bottom: 10px;
    border-bottom: 1px solid var(--edip-border);
}
.ai-qa-avatar {
    width: 28px; height: 28px; border-radius: 999px;
    background: var(--edip-brand-soft); color: var(--edip-brand-hover);
    display: flex; align-items: center; justify-content: center;
    font-size: 0.75rem; font-weight: 700; flex-shrink: 0;
}
.ai-qa-question {
    font-size: 0.95rem; font-weight: 700; color: var(--edip-ink);
    line-height: 1.35;
}
"""


_APP_REDESIGN_CSS = r'''/* Databricks-inspired workspace UI refresh */
:root, .stApp {
    --edip-nav:#131519; --edip-nav-hover:#1D2025; --edip-nav-active:#1F2227;
    --edip-brand:#FF3621; --edip-brand-hover:#E64B35; --edip-brand-soft:#FFF0EC;
    --edip-brand-border:#FFC4B5; --edip-ink:#202124; --edip-body:#41464D;
    --edip-secondary:#676D75; --edip-muted:#8A9098; --edip-canvas:#F6F7F8;
    --edip-border:#E5E7EB; --edip-border-strong:#CDD1D7; color-scheme:light;
}
html,body,.stApp,div[data-testid="stAppViewContainer"],div[data-testid="stMain"]{background:var(--edip-canvas)!important;color:var(--edip-ink)!important}
.main .block-container,div[data-testid="stMainBlockContainer"],.stMainBlockContainer{max-width:1680px!important;padding:1rem 2rem 3rem!important}
header[data-testid="stHeader"]{height:0!important;min-height:0!important;background:transparent!important}
header[data-testid="stHeader"]>div{height:0!important}
div[class*="st-key-databricks_workspace_topbar"]{position:sticky!important;top:0!important;z-index:110!important;background:#fff!important;border:1px solid #E4E6EA!important;border-top:3px solid var(--edip-brand)!important;border-radius:8px!important;padding:.3rem .7rem!important;margin:0 0 1rem!important;box-shadow:0 2px 8px rgba(20,24,28,.06)!important}
/* Keep the brand/logo text vertically centered in the slim bar: Streamlit's
   stMarkdown + stVerticalBlock wrappers add default margins/gaps that push the
   raw-HTML brand row off-center. */
div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stMarkdown"],div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stMarkdownContainer"]{margin:0!important;padding:0!important}
div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stVerticalBlock"]{gap:0!important}
div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stElementContainer"]{margin:0!important;padding:0!important}
.dbx-topbar-brand{min-height:32px;display:flex;align-items:center;gap:.7rem;white-space:nowrap;overflow:hidden}
.dbx-brand-mark{width:30px;height:30px;display:inline-flex;flex:0 0 30px;align-items:center;justify-content:center;color:var(--edip-brand)}
.dbx-topbar-app-name{color:#202124;font-size:.87rem;font-weight:680;letter-spacing:-.02em}
.dbx-topbar-divider{height:22px;width:1px;background:#E5E7EB}
.dbx-topbar-breadcrumbs{min-width:0;display:inline-flex;align-items:center;gap:.4rem;overflow:hidden;font-size:.8rem}
.dbx-crumb-workspace{color:#747A82;overflow:hidden;text-overflow:ellipsis}.dbx-crumb-separator{color:#B0B4BA}.dbx-crumb-current{color:#202124;font-weight:650;overflow:hidden;text-overflow:ellipsis}
.dbx-topbar-user{height:32px;display:flex;align-items:center;justify-content:flex-end}
.top-nav-avatar{width:30px!important;height:30px!important;background:#F0F1F2!important;color:#373B40!important;border:1px solid #D9DDE2!important;font-size:.7rem!important}
/* "Refresh Gold Layer" chip: soft-green live pill with a status dot (the dot
   is CSS-drawn, not text, so it always renders in the right color). */
div.stButton>button[key*="top_sync_"]{display:inline-flex!important;align-items:center!important;justify-content:center!important;min-height:24px!important;height:24px!important;padding:0 .6rem!important;border:1px solid #CBE7D4!important;border-radius:999px!important;color:#1F7A44!important;background:#E9F6EE!important;font-size:.68rem!important;font-weight:600!important}
div.stButton>button[key*="top_sync_"]::before{content:"";flex:0 0 7px;width:7px;height:7px;border-radius:50%;background:#22A55B;margin-right:6px}
div.stButton>button[key*="top_sync_"]:hover{border-color:#A8D8BC!important;background:#DFF0E5!important}

/* Topbar notification bell: real icon-button chrome sized a touch larger than
   the sync chip for comfortable tapping (28px). Streamlit 1.68 renders the
   material icon as a
   span[data-testid=stIconMaterial] ligature span (sized via font-size) and the
   unread count as the link's <p> label, which we style as a red count pill. */
div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stPageLink"] a[data-testid="stPageLink-NavLink"]{display:inline-flex!important;align-items:center!important;justify-content:center!important;gap:.28rem!important;height:32px!important;min-height:32px!important;width:32px!important;min-width:32px!important;padding:0!important;box-sizing:border-box!important;border:none!important;background:transparent!important;color:#41464D!important;text-decoration:none!important;position:relative!important;overflow:visible!important;margin-left:-.35rem!important}
div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stPageLink"] a[data-testid="stPageLink-NavLink"] span[data-testid="stIconMaterial"]{font-size:20px!important;line-height:1!important;color:#41464D!important}
div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stPageLink"] a[data-testid="stPageLink-NavLink"]:hover{background:var(--edip-surface-subtle)!important}
div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stPageLink"] a[data-testid="stPageLink-NavLink"]:hover span[data-testid="stIconMaterial"]{color:var(--edip-brand-hover)!important}
/* No unread count: hide the empty label <p> entirely — otherwise it still
   renders as a bare red pill (Python fills label=None with the page name only
   when a page object is passed; empty string stays empty in the DOM, so the
   frontend renders an empty <p> that :empty can hide). */
div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stPageLink"] a[data-testid="stPageLink-NavLink"] p:empty{display:none!important}
/* Unread state: the count is taken OUT OF FLOW (absolute badge below), so the
   32px hit area and the centered bell glyph never change size or clip. The earlier
   in-flow pill squeezed the icon (span + p adjacency also failed :has(), since
   the label <p> is not a direct sibling of the icon span) — do not restore it. */
div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stPageLink"] a[data-testid="stPageLink-NavLink"]:has(p:not(:empty)) span[data-testid="stIconMaterial"]{color:var(--edip-brand)!important}
div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stPageLink"] a[data-testid="stPageLink-NavLink"] p{position:absolute!important;top:-4px!important;right:-5px!important;z-index:2!important;background:var(--edip-danger)!important;color:#FFF!important;border-radius:999px!important;font-size:.58rem!important;font-weight:700!important;line-height:1!important;padding:1px 4px!important;min-width:14px!important;text-align:center!important;margin:0!important;box-shadow:0 0 0 2px #FFFFFF!important}
/* Vertically center the right-hand cluster (sync chip · bell · avatar). */
div[class*="st-key-databricks_workspace_topbar"] div[data-testid="stHorizontalBlock"]{align-items:center!important}

/* Dark grouped navigation with a real page search */
section[data-testid="stSidebar"],section[data-testid="stSidebar"]>div:first-child,section[data-testid="stSidebar"] div[data-testid="stSidebarContent"],section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"]{background:var(--edip-nav)!important;color:#F7F7F8!important}
section[data-testid="stSidebar"]{border-right:1px solid #2A2B30!important;box-shadow:none!important}
section[data-testid="stSidebar"]:not([aria-expanded="false"]){width:264px!important;min-width:264px!important;max-width:264px!important}
section[data-testid="stSidebar"]>div:first-child,section[data-testid="stSidebar"] div[data-testid="stSidebarContent"]{padding-left:.8rem!important;padding-right:.8rem!important}
header[data-testid="stSidebarHeader"],div[data-testid="stSidebarHeader"]{background:var(--edip-nav)!important;border:0!important}
.saas-sidebar-brand{padding:.9rem .45rem 1rem!important;margin:0 0 .65rem!important;border-bottom:1px solid #343434!important}
.saas-brand-icon{width:34px!important;height:34px!important;border-radius:7px!important;background:var(--edip-brand)!important;box-shadow:none!important}
.saas-brand-title{color:#F4F4F5!important;font-size:.86rem!important}.saas-brand-subtitle{color:#9A9A9A!important;font-size:.66rem!important}
.saas-nav-group-label{color:#8A919C!important;font-size:.72rem!important;font-weight:500!important;letter-spacing:.02em!important;text-transform:none!important;padding:.85rem .65rem .4rem!important}
section[data-testid="stSidebar"] div[data-testid="stPageLink"]{margin:2px 0!important}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a{min-height:34px!important;height:34px!important;padding:0 .7rem!important;border:1px solid transparent!important;border-radius:6px!important;background:transparent!important;color:#C7CBD1!important;gap:.65rem!important}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a p,section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span{color:#C7CBD1!important;font-size:.8rem!important;font-weight:500!important}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a svg{color:#9AA0A8!important}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a:hover{background:var(--edip-nav-hover)!important;border-color:transparent!important}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"]{background:var(--edip-nav-active)!important;border-color:transparent!important}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] p,section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] span,section[data-testid="stSidebar"] div[data-testid="stPageLink"] a[aria-current="page"] svg{color:#FF5A45!important;fill:#FF5A45!important;font-weight:650!important}
section[data-testid="stSidebar"] div[data-testid="stTextInputRootElement"],section[data-testid="stSidebar"] div[data-baseweb="input"],section[data-testid="stSidebar"] div[data-baseweb="input"]>div{background:#262626!important;border:1px solid #414141!important;border-radius:6px!important}
section[data-testid="stSidebar"] div[data-testid="stTextInput"] input,section[data-testid="stSidebar"] div[data-baseweb="input"] input{color:#F0F0F0!important;-webkit-text-fill-color:#F0F0F0!important}
section[data-testid="stSidebar"] div[data-testid="stTextInput"] input::placeholder,section[data-testid="stSidebar"] div[data-baseweb="input"] input::placeholder{color:#A0A0A0!important;-webkit-text-fill-color:#A0A0A0!important}
section[data-testid="stSidebar"] label{color:#D0D0D0!important}
.dbx-nav-empty{padding:.65rem;color:#A0A0A0;font-size:.75rem}
.saas-sidebar-footer{border-top:1px solid #343434!important;margin-top:1rem!important;padding:.85rem .55rem!important}
.saas-sidebar-tagline{color:#A2A2A2!important;font-size:.7rem!important;line-height:1.55!important}
.dbx-footer-accent{height:2px;width:30px;background:var(--edip-brand);margin:0 0 .65rem;border-radius:3px}

/* Shared page hierarchy and content surfaces across all app pages */
.ai-page-header{background:#FFF!important;border:1px solid #E2E5E9!important;border-left:4px solid var(--edip-brand)!important;border-radius:7px!important;padding:.8rem 1.1rem!important;margin:0 0 1rem!important;box-shadow:0 1px 2px rgba(20,24,28,.035)!important}
.ai-page-title{color:#202124!important;font-size:1.32rem!important;font-weight:650!important;letter-spacing:-.03em!important;line-height:1.2!important}
.ai-page-eyebrow{color:#BC432F!important;font-size:.65rem!important;font-weight:700!important;letter-spacing:.1em!important}
.ai-page-desc{color:#707780!important;font-size:.84rem!important;line-height:1.55!important}
.ai-page-meta{display:flex!important;align-items:center!important;gap:.45rem!important;flex-wrap:wrap!important}
.ai-section-header{margin:1.55rem 0 .72rem!important;padding:0 0 .58rem!important;border-bottom:1px solid #E5E7EB!important;align-items:flex-start!important}
.ai-section-header.compact{margin:.3rem 0 .55rem!important;border-bottom:0!important;padding-bottom:0!important}
.ai-section-title{color:#202124!important;font-size:.98rem!important;font-weight:650!important;letter-spacing:-.015em!important}
.ai-section-subtitle{color:#737981!important;font-size:.78rem!important;line-height:1.45!important}
.ai-kpi-grid{display:grid!important;grid-template-columns:repeat(auto-fit,minmax(148px,1fr))!important;gap:.8rem!important;margin:.35rem 0 1.25rem!important}
/* Forced column counts (render_kpi_row(columns=N)), e.g. 8 cards as 2 rows of 4. */
.ai-kpi-grid.cols-4{grid-template-columns:repeat(4,1fr)!important}
.ai-kpi-card,div[data-testid="stMetric"]{background:#FFF!important;border:1px solid #E2E5E9!important;border-radius:7px!important;box-shadow:0 1px 2px rgba(20,24,28,.035)!important}
.ai-kpi-card{min-height:118px!important;padding:0.7rem 0.85rem!important}
.ai-kpi-grid>.ai-kpi-card:nth-child(4n+1),.ai-kpi-grid>.ai-kpi-card:nth-child(4n+2),.ai-kpi-grid>.ai-kpi-card:nth-child(4n+3),.ai-kpi-grid>.ai-kpi-card:nth-child(4n+4){background:#FFF!important;border-color:#E2E5E9!important}
.ai-kpi-card:hover{border-color:#C7CBD1!important;box-shadow:0 4px 12px rgba(20,24,28,.07)!important;transform:translateY(-1px)}
.ai-kpi-value,div[data-testid="stMetricValue"]{color:#202124!important;font-weight:700!important}
.ai-insight-card,.ai-empty-state{border-radius:7px!important;box-shadow:0 1px 2px rgba(20,24,28,.035)!important}
div[data-testid="stVerticalBlockBorderWrapper"],div[data-testid="stExpander"]{border:1px solid #E2E5E9!important;border-radius:7px!important;background:#FFF!important}
div[data-testid="stVerticalBlockBorderWrapper"]>div{padding:14px 16px!important}
div[data-testid="stDataFrame"],div[data-testid="stTable"]{border:1px solid #E2E5E9!important;border-radius:7px!important;overflow:hidden!important;background:#FFF!important}
div[data-testid="stPlotlyChart"],div[data-testid="stVegaLiteChart"],div[data-testid="stArrowVegaLiteChart"]{border-radius:7px!important;overflow:hidden!important}
div[data-testid="stTabs"] button[role="tab"]{font-weight:550!important;color:#646A72!important}
div[data-testid="stTabs"] button[role="tab"][aria-selected="true"]{color:#B83E2B!important}
div[data-testid="stTabs"] [data-baseweb="tab-highlight"]{background:var(--edip-brand)!important}
div[data-testid="stExpander"] summary{font-weight:600!important}
.stButton>button,div[data-testid="stFormSubmitButton"] button{border-radius:6px!important;min-height:36px!important;font-weight:600!important}
.stButton>button[kind="primary"],button[data-testid="stBaseButton-primary"],div[data-testid="stFormSubmitButton"] button{background:var(--edip-brand)!important;border-color:var(--edip-brand)!important;color:#FFF!important;box-shadow:none!important}
.stButton>button[kind="primary"]:hover,button[data-testid="stBaseButton-primary"]:hover,div[data-testid="stFormSubmitButton"] button:hover{background:var(--edip-brand-hover)!important;border-color:var(--edip-brand-hover)!important}
:where(button,a,input,textarea,[role="combobox"],[tabindex]):focus-visible{outline:3px solid rgba(255,84,55,.34)!important;outline-offset:2px!important}
@media(max-width:900px){.main .block-container,div[data-testid="stMainBlockContainer"],.stMainBlockContainer{padding:.75rem 1rem 2rem!important}.dbx-topbar-app-name{display:none}}
@media(max-width:640px){.main .block-container,div[data-testid="stMainBlockContainer"],.stMainBlockContainer{padding:.55rem .65rem 1.5rem!important}.dbx-topbar-breadcrumbs,.dbx-topbar-divider{display:none}.ai-page-header{padding:.9rem 1rem!important}.ai-page-title{font-size:1.3rem!important}.ai-kpi-grid{grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:.55rem!important}.ai-kpi-card{min-height:112px!important;padding:.8rem!important}}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{scroll-behavior:auto!important;transition-duration:.01ms!important;animation-duration:.01ms!important}}

/* Keep every authorized destination in view; the sidebar itself never scrolls. */
section[data-testid="stSidebar"] > div:first-child,
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"],
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] {
    height: 100vh !important;
    max-height: 100vh !important;
    min-height: 0 !important;
    overflow: hidden !important;
    overflow-y: hidden !important;
    scrollbar-width: none !important;
}
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"]::-webkit-scrollbar,
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"]::-webkit-scrollbar {
    display: none !important;
}
.saas-sidebar-brand {
    flex: 0 0 auto !important;
    padding: .58rem .4rem .62rem !important;
    margin: 0 0 .28rem !important;
}
.saas-nav-group-label {
    padding: .62rem .62rem .28rem !important;
    line-height: 1 !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] {
    margin: 2px 0 !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a {
    min-height: 34px !important;
    height: 34px !important;
    padding: 0 .7rem !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span {
    font-size: .8rem !important;
    line-height: 1.1 !important;
}
.saas-sidebar-footer {
    flex: 0 0 auto !important;
    margin-top: auto !important;
    padding: .48rem .5rem .2rem !important;
}
.saas-sidebar-tagline { font-size: .65rem !important; line-height: 1.3 !important; }
.dbx-footer-accent { margin-bottom: .35rem !important; }
@media (max-height: 720px) {
    .saas-sidebar-brand { padding: .42rem .35rem .45rem !important; }
    .saas-brand-icon { width: 29px !important; height: 29px !important; }
    .saas-nav-group-label { padding-top: .28rem !important; padding-bottom: .1rem !important; }
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] a { min-height: 27px !important; height: 27px !important; }
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] a p,
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span { font-size: .72rem !important; }
    .saas-sidebar-footer { padding-top: .3rem !important; }
}

/* Final layout fixes from the review: keep the Streamlit toolbar usable, anchor sidebar furniture, and prevent KPI collisions. */
header[data-testid="stHeader"] {
    height: 0 !important;
    min-height: 0 !important;
    background: transparent !important;
    pointer-events: none !important;
    z-index: 120 !important;
    /* The zero-height header still renders the engine's kebab menu, which
       pokes out clipped at the top edge — hide it completely. */
    visibility: hidden !important;
    overflow: hidden !important;
}
header[data-testid="stHeader"] > div {
    height: 0 !important;
    min-height: 0 !important;
}
header[data-testid="stHeader"] * { pointer-events: auto !important; }
.main .block-container,
div[data-testid="stMainBlockContainer"],
.stMainBlockContainer {
    padding-top: 0.5rem !important;
}
div[class*="st-key-databricks_workspace_topbar"] { top: 0.35rem !important; }

header[data-testid="stSidebarHeader"] button,
div[data-testid="stSidebarHeader"] button,
section[data-testid="stSidebar"] button[data-testid="stSidebarCollapseButton"] {
    background: #262626 !important;
    color: #F3F4F6 !important;
    border: 1px solid #3D3D3D !important;
    border-radius: 6px !important;
    box-shadow: none !important;
}
header[data-testid="stSidebarHeader"] button:hover,
div[data-testid="stSidebarHeader"] button:hover,
section[data-testid="stSidebar"] button[data-testid="stSidebarCollapseButton"]:hover {
    background: #333333 !important;
    border-color: #555555 !important;
}
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] {
    position: relative !important;
    padding-bottom: 70px !important;
}
section[data-testid="stSidebar"] .saas-sidebar-footer {
    position: absolute !important;
    left: 0.8rem !important;
    right: 0.8rem !important;
    bottom: 0.7rem !important;
    width: auto !important;
    margin: 0 !important;
    padding: 0.55rem 0.4rem 0.1rem !important;
    background: #1B1B1B !important;
    z-index: 5 !important;
}

/* KPI header content stacks so long status pills never collide with labels. */
.ai-kpi-card {
    display: flex !important;
    flex-direction: column !important;
    /* Compact cards: only tall enough for label + badge + value + footer. */
    min-height: 118px !important;
}
.ai-kpi-top {
    display: flex !important;
    flex-direction: column !important;
    align-items: flex-start !important;
    justify-content: flex-start !important;
    gap: 0.28rem !important;
    min-width: 0 !important;
}
.ai-kpi-label {
    width: 100% !important;
    line-height: 1.28 !important;
    overflow-wrap: anywhere !important;
}
.ai-kpi-top .ai-badge {
    display: inline-flex !important;
    align-items: flex-start !important;
    flex-wrap: wrap !important;
    gap: 0.25rem !important;
    max-width: 100% !important;
    min-width: 0 !important;
    width: fit-content !important;
    white-space: normal !important;
    overflow-wrap: anywhere !important;
    line-height: 1.25 !important;
    font-size: 0.64rem !important;
}
.ai-kpi-top .ai-badge-dot { flex: 0 0 6px !important; margin-top: 0.16rem !important; }
.ai-kpi-value { margin-top: 0.2rem !important; line-height: 1.15 !important; }
.ai-kpi-footer { margin-top: auto !important; }

@media (max-height: 720px) {
    section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] { padding-bottom: 58px !important; }
    section[data-testid="stSidebar"] .saas-sidebar-footer { bottom: 0.35rem !important; padding-top: 0.35rem !important; }
    section[data-testid="stSidebar"] .saas-sidebar-tagline { font-size: 0.61rem !important; line-height: 1.2 !important; }
}
@media (max-width: 640px) {
    .main .block-container,
    div[data-testid="stMainBlockContainer"],
    .stMainBlockContainer { padding-top: 0.5rem !important; }
}

/* Sidebar spacing and avatar refinements from visual review */
header[data-testid="stSidebarHeader"], div[data-testid="stSidebarHeader"] {
    position: absolute !important;
    top: 0.35rem !important;
    right: 0.55rem !important;
    width: 28px !important;
    height: 28px !important;
    min-height: 28px !important;
    padding: 0 !important;
    margin: 0 !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    z-index: 20 !important;
}
section[data-testid="stSidebar"] > div:first-child,
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"] {
    height: 100vh !important;
    max-height: 100vh !important;
    padding-top: 0 !important;
    margin-top: 0 !important;
    overflow: hidden !important;
    overflow-y: hidden !important;
}
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] {
    height: 100% !important;
    max-height: 100% !important;
    padding: 0.25rem 0.75rem 0 !important;
    overflow: hidden !important;
}
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] > div[data-testid="stVerticalBlock"] {
    height: 100% !important;
    min-height: 100% !important;
    display: flex !important;
    flex-direction: column !important;
    gap: 0 !important;
}
section[data-testid="stSidebar"] .saas-sidebar-brand {
    flex: 0 0 auto !important;
    padding: 0.3rem 0.35rem 0.6rem !important;
    margin: 0 0 0.2rem !important;
}
section[data-testid="stSidebar"] .saas-brand-icon { width: 31px !important; height: 31px !important; }
section[data-testid="stSidebar"] .saas-brand-title { font-size: 0.82rem !important; }
section[data-testid="stSidebar"] .saas-brand-subtitle { font-size: 0.62rem !important; }
section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_groups"] {
    flex: 1 1 auto !important;
    min-height: 0 !important;
    display: flex !important;
    flex-direction: column !important;
}
section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_groups"] > div[data-testid="stVerticalBlock"] {
    flex: 1 1 auto !important;
    min-height: 0 !important;
    display: flex !important;
    flex-direction: column !important;
    justify-content: space-between !important;
    gap: 0 !important;
    padding: 0.15rem 0 0.3rem !important;
}
section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_group_"] {
    flex: 0 0 auto !important;
    min-height: 0 !important;
}
section[data-testid="stSidebar"] .saas-nav-group-label {
    padding: 0.35rem 0.55rem 0.12rem !important;
    line-height: 1 !important;
    font-size: 0.6rem !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] { margin: 0 !important; }
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a {
    min-height: 28px !important;
    height: 28px !important;
    padding: 0 0.55rem !important;
    gap: 0.48rem !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span {
    font-size: 0.72rem !important;
    line-height: 1.05 !important;
}
section[data-testid="stSidebar"] .saas-sidebar-footer { display: none !important; }

.dbx-profile-button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 0.28rem;
    padding: 2px 4px;
    border-radius: 999px;
    cursor: default;
}
.dbx-profile-avatar {
    width: 34px;
    height: 34px;
    border-radius: 999px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: linear-gradient(145deg, #FFF1ED, #FFE1D9);
    border: 1px solid #FFC4B5;
    color: #A63A28;
    font-size: 0.72rem;
    font-weight: 750;
    letter-spacing: 0.015em;
    box-shadow: 0 1px 2px rgba(31,35,40,.08);
}
.dbx-profile-chevron { color: #707780; font-size: 0.7rem; line-height: 1; }
@media (max-height: 720px) {
    section[data-testid="stSidebar"] .saas-sidebar-brand { padding: 0.22rem 0.35rem 0.42rem !important; }
    section[data-testid="stSidebar"] .saas-nav-group-label { padding-top: 0.24rem !important; padding-bottom: 0.08rem !important; }
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] a { min-height: 25px !important; height: 25px !important; }
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] a p,
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span { font-size: 0.7rem !important; }
}

/* Sidebar fit: fill the available height with navigation and remove collapse UI. */
section[data-testid="stSidebar"] header[data-testid="stSidebarHeader"],
section[data-testid="stSidebar"] div[data-testid="stSidebarHeader"],
header[data-testid="stSidebarHeader"],
div[data-testid="stSidebarHeader"],
section[data-testid="stSidebar"] button[data-testid="stSidebarCollapseButton"],
section[data-testid="stSidebar"] div[data-testid="stSidebarCollapseButton"] {
    display: none !important;
    width: 0 !important;
    height: 0 !important;
    min-height: 0 !important;
    max-height: 0 !important;
    padding: 0 !important;
    margin: 0 !important;
    border: 0 !important;
    overflow: hidden !important;
}
section[data-testid="stSidebar"] > div:first-child,
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"] {
    padding-top: 0 !important;
    margin-top: 0 !important;
    overflow: hidden !important;
    overflow-y: hidden !important;
}
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] {
    position: relative !important;
    height: 100vh !important;
    max-height: 100vh !important;
    min-height: 100vh !important;
    padding: 0 .75rem !important;
    overflow: hidden !important;
}
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] > div[data-testid="stVerticalBlock"] {
    position: relative !important;
    height: 100% !important;
    min-height: 100% !important;
    display: block !important;
    overflow: hidden !important;
}
section[data-testid="stSidebar"] .saas-sidebar-brand {
    position: relative !important;
    height: 48px !important;
    min-height: 48px !important;
    padding: .42rem .35rem .5rem !important;
    margin: 0 !important;
    border-bottom: 1px solid #343434 !important;
}
section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_groups"] {
    position: absolute !important;
    top: 3.25rem !important;
    bottom: .55rem !important;
    left: .75rem !important;
    right: .75rem !important;
    width: auto !important;
    height: auto !important;
    min-height: 0 !important;
    flex: none !important;
    display: flex !important;
    overflow: hidden !important;
}
section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_groups"] > div[data-testid="stVerticalBlock"] {
    width: 100% !important;
    height: 100% !important;
    min-height: 0 !important;
    display: flex !important;
    flex-direction: column !important;
    justify-content: space-between !important;
    gap: 0 !important;
    padding: .25rem 0 0 !important;
    overflow: hidden !important;
}
section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_group_"] {
    flex: 0 0 auto !important;
    min-height: 0 !important;
    margin: 0 !important;
}
section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_group_"] > div[data-testid="stVerticalBlock"] {
    gap: 0 !important;
}
section[data-testid="stSidebar"] .saas-nav-group-label {
    padding: .28rem .55rem .08rem !important;
    line-height: 1 !important;
    font-size: .59rem !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] {
    margin: 0 !important;
    padding: 0 !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a {
    min-height: 27px !important;
    height: 27px !important;
    padding: 0 .55rem !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span {
    font-size: .71rem !important;
    line-height: 1 !important;
}
section[data-testid="stSidebar"] .saas-sidebar-footer { display: none !important; }
@media (max-height: 620px) {
    section[data-testid="stSidebar"] .saas-sidebar-brand { height: 42px !important; min-height: 42px !important; }
    section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_groups"] { top: 2.9rem !important; }
    section[data-testid="stSidebar"] .saas-nav-group-label { font-size: .56rem !important; padding-top: .18rem !important; }
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] a { min-height: 23px !important; height: 23px !important; }
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] a p,
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span { font-size: .67rem !important; }
}

/* Sidebar refinement: keep branding in flow and distribute existing nav groups
   through the remaining sidebar height without viewport offsets or spacer nodes. */
section[data-testid="stSidebar"] > div:first-child,
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"] {
    height: 100dvh !important;
    max-height: 100dvh !important;
    display: flex !important;
    flex-direction: column !important;
    overflow: hidden !important;
}
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] {
    height: 100% !important;
    min-height: 0 !important;
    max-height: 100% !important;
    display: flex !important;
    flex: 1 1 auto !important;
    flex-direction: column !important;
    padding: 0 0.75rem !important;
    overflow: hidden !important;
}
section[data-testid="stSidebar"] div[data-testid="stSidebarUserContent"] > div[data-testid="stVerticalBlock"] {
    height: 100% !important;
    min-height: 0 !important;
    display: flex !important;
    flex: 1 1 auto !important;
    flex-direction: column !important;
    gap: 0 !important;
    overflow: hidden !important;
}
section[data-testid="stSidebar"] .saas-sidebar-brand {
    position: static !important;
    flex: 0 0 auto !important;
    height: auto !important;
    min-height: 0 !important;
    /* Brand block starts just below the sidebar's top edge. */
    padding: 2.2rem 0.35rem 0.55rem !important;
    margin: 0 0 0.2rem !important;
    border-bottom: 1px solid #343434 !important;
}
/* No extra headroom above the sidebar content, so the brand sits on the
   sidebar's very top line. */
section[data-testid="stSidebar"] div[data-testid="stSidebarContent"] { padding-top: 0 !important; }
section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_groups"] {
    position: relative !important;
    inset: auto !important;
    width: auto !important;
    height: auto !important;
    min-height: 0 !important;
    display: flex !important;
    flex: 1 1 auto !important;
    flex-direction: column !important;
    margin: 0 !important;
    overflow: hidden !important;
    background: transparent !important;
}
section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_groups"] > div[data-testid="stVerticalBlock"] {
    width: 100% !important;
    height: 100% !important;
    min-height: 0 !important;
    display: flex !important;
    flex: 1 1 auto !important;
    flex-direction: column !important;
    /* Cluster groups at the top (like the Databricks nav) with a steady
       gap instead of stretching them across the full sidebar height. */
    justify-content: flex-start !important;
    align-items: stretch !important;
    gap: 1.05rem !important;
    padding: 0.1rem 0 0.25rem !important;
    overflow: hidden !important;
}
section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_group_"] {
    position: static !important;
    flex: 0 0 auto !important;
    height: auto !important;
    min-height: 0 !important;
    margin: 0 !important;
}
section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_group_"] > div[data-testid="stVerticalBlock"] {
    display: flex !important;
    flex-direction: column !important;
    gap: 0 !important;
}
section[data-testid="stSidebar"] .saas-nav-group-label {
    padding: 0.5rem 0.55rem 0.26rem !important;
    line-height: 1.1 !important;
    font-size: 0.68rem !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] {
    margin: 2px 0 !important;
    padding: 0 !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a {
    min-height: 34px !important;
    height: 34px !important;
    padding: 0 0.7rem !important;
    gap: 0.6rem !important;
}
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a p,
section[data-testid="stSidebar"] div[data-testid="stPageLink"] a span {
    font-size: 0.8rem !important;
    line-height: 1.1 !important;
}
section[data-testid="stSidebar"] .saas-sidebar-footer { display: none !important; }
section[data-testid="stSidebar"] .dbx-sidebar-fill { display: none !important; }
@media (max-height: 700px) {
    section[data-testid="stSidebar"] .saas-sidebar-brand {
        padding-top: 1.2rem !important;
        padding-bottom: 0.38rem !important;
    }
    section[data-testid="stSidebar"] .saas-nav-group-label {
        padding-top: 0.3rem !important;
        padding-bottom: 0.12rem !important;
        font-size: 0.62rem !important;
    }
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] a {
        min-height: 30px !important;
        height: 30px !important;
        font-size: 0.74rem !important;
    }
}
/* Short viewports: step the roomy rows down so Governance and System & Health
   stay visible (the sidebar never scrolls, it clips). */
@media (max-height: 640px) {
    section[data-testid="stSidebar"] .saas-nav-group-label {
        padding-top: 0.22rem !important;
        padding-bottom: 0.08rem !important;
        font-size: 0.6rem !important;
    }
    section[data-testid="stSidebar"] div[class*="st-key-workspace_sidebar_groups"] > div[data-testid="stVerticalBlock"] { gap: 0.55rem !important; }
    section[data-testid="stSidebar"] div[data-testid="stPageLink"] a {
        min-height: 26px !important;
        height: 26px !important;
        font-size: 0.72rem !important;
    }
}

/* All KPIs of a row must fit on one line: the 148px column minimum lets six
   cards sit side by side, and a container query shrinks the value text only
   when an individual card is narrow, so long numbers like $7,124,000 never
   overflow their card. Cards on sparse pages keep the full 1.62rem value. */
.ai-kpi-card { container-type: inline-size; }
@container (max-width: 220px) {
    .ai-kpi-value { font-size: 1.28rem !important; }
    .ai-kpi-label { font-size: 0.66rem !important; letter-spacing: 0.04em !important; }
    .ai-kpi-top .ai-badge { font-size: 0.58rem !important; }
}
@container (max-width: 150px) {
    /* Eight-card rows (Maintenance Intelligence): ~116px cards need tighter
       padding and smaller text so long values like $1,234,567 still fit. */
    .ai-kpi-card { padding: 0.55rem 0.6rem !important; }
    .ai-kpi-value { font-size: 1.05rem !important; }
    .ai-kpi-label { font-size: 0.6rem !important; letter-spacing: 0.03em !important; }
    .ai-kpi-top .ai-badge { font-size: 0.54rem !important; }
    .ai-kpi-caption, .ai-kpi-source { font-size: 0.6rem !important; }
}

/* ============ Floating AI Assistant (bottom-right pill + chat popup) ============ */
/* Databricks-themed pill: #FF3621 → darker red gradient, white sparkle icon,
   white semibold label with a trailing arrow, soft shadow, refined hover,
   pressed and keyboard-focus states. Explicit hex so Streamlit's emotion
   styles can never win the cascade. */
.st-key-assistant_fab {
    position: fixed;
    right: 1.35rem;
    bottom: 1.25rem;
    z-index: 1002;
    width: fit-content !important;
}
.st-key-assistant_fab button {
    background-color: #ff3621 !important;
    background-image: linear-gradient(135deg, #ff5238 0%, #ff3621 45%, #d42a15 100%) !important;
    background-repeat: no-repeat !important;
    border: 1px solid #e02e17 !important;
    color: #ffffff !important;
    border-radius: 999px !important;
    padding: 0.62rem 1.15rem 0.62rem 1.05rem !important;
    font-weight: 600 !important;
    font-size: 0.92rem !important;
    letter-spacing: 0.01em;
    width: fit-content !important;
    min-height: 2.5rem !important;
    box-shadow:
        0 8px 20px rgba(255, 54, 33, 0.32),
        0 2px 6px rgba(0, 0, 0, 0.18) !important;
    transition: transform 0.16s ease, box-shadow 0.16s ease, filter 0.16s ease;
}
/* The label must never collapse: the 1.68 button renders with
   containerWidth styles, so pin its width to the text. */
.st-key-assistant_fab button p {
    display: block !important;
    min-width: max-content !important;
    width: auto !important;
    white-space: nowrap !important;
    overflow: visible !important;
    color: #ffffff !important;
}
/* In-chat typing indicator: three bouncing dots shown in the assistant
   popup while Genie works (replaces the main-page st.spinner). */
.edip-assist-typing {
    display: inline-flex;
    gap: 5px;
    align-items: center;
    padding: 0.35rem 0.15rem;
}
.edip-assist-typing span {
    width: 7px;
    height: 7px;
    border-radius: 999px;
    background: var(--edip-brand, #ff3621);
    opacity: 0.45;
    animation: edipTyping 1.2s infinite ease-in-out;
}
.edip-assist-typing span:nth-child(2) { animation-delay: 0.15s; }
.edip-assist-typing span:nth-child(3) { animation-delay: 0.3s; }
@keyframes edipTyping {
    0%, 60%, 100% { transform: translateY(0); opacity: 0.45; }
    30% { transform: translateY(-4px); opacity: 1; }
}
/* Trailing right-arrow after the label, kept crisp and quiet. */
.st-key-assistant_fab button p::after {
    content: "\2192";
    margin-left: 0.55rem;
    font-size: 0.95em;
    opacity: 0.85;
    transition: transform 0.16s ease;
}
.st-key-assistant_fab button:hover {
    filter: brightness(1.06);
    transform: translateY(-1px);
    box-shadow:
        0 11px 26px rgba(255, 54, 33, 0.4),
        0 3px 8px rgba(0, 0, 0, 0.22) !important;
}
.st-key-assistant_fab button:hover p::after {
    transform: translateX(2px);
}
.st-key-assistant_fab button:active {
    filter: brightness(0.96);
    transform: translateY(0);
    box-shadow:
        0 5px 14px rgba(255, 54, 33, 0.35),
        0 1px 4px rgba(0, 0, 0, 0.2) !important;
}
/* Accessible keyboard focus: crisp white ring inside the red pill. */
.st-key-assistant_fab button:focus-visible {
    outline: 2px solid #ffffff !important;
    outline-offset: -4px;
}
.st-key-assistant_fab button p,
.st-key-assistant_fab button span {
    color: #ffffff !important;
}
@media (max-width: 640px) {
    .st-key-assistant_fab button {
        padding: 0.55rem 0.95rem 0.55rem 0.85rem !important;
        font-size: 0.86rem !important;
    }
}
/* Chat popup: the drawer container carries the st-key-assistant_drawer class,
   so it can be pinned directly (no :has() needed). The panel scrolls; the
   header row and the chat input stay pinned. */
.st-key-assistant_drawer {
    position: fixed !important;
    right: 1.35rem;
    bottom: 4.55rem;
    width: min(430px, calc(100vw - 2.4rem)) !important;
    max-height: min(600px, 74vh);
    z-index: 1001;
    background: var(--edip-surface);
    border: 1px solid var(--edip-border-strong) !important;
    border-radius: 16px;
    box-shadow: 0 18px 50px rgba(0, 0, 0, 0.45);
    padding: 0.85rem 0.95rem;
    overflow-y: auto;
    overflow-x: hidden;
}
.st-key-assistant_drawer > div[data-testid="stElementContainer"]:first-child {
    position: sticky;
    top: 0;
    z-index: 3;
    background: var(--edip-surface);
    padding-bottom: 0.4rem;
    margin-bottom: 0.25rem;
    border-bottom: 1px solid var(--edip-border);
}
.st-key-assistant_drawer div[data-testid="stElementContainer"]:has([data-testid="stChatInput"]) {
    position: sticky;
    bottom: 0;
    z-index: 3;
    background: var(--edip-surface);
    padding-top: 0.35rem;
}
@media (max-width: 640px) {
    .st-key-assistant_drawer {
        right: 0.7rem;
        left: 0.7rem;
        width: auto !important;
    }
}
'''
def get_theme_css() -> str:
    """Return the full ``<style>`` payload injected by ``ui.apply_theme``."""
    return (
        "<style>\n"
        "@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');\n\n"
        + _tokens_css()
        + "\n"
        + _BASE_CSS
        + "\n"
        + _APP_REDESIGN_CSS
        + "</style>"
    )
