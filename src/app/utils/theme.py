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
    "brand": "#0F9D83",
    "brand-hover": "#0C806A",
    "brand-soft": "#E6F7F3",
    "brand-border": "#A9E3D6",
    "brand-text": "#0B7D67",
    "brand-deep": "#095D4D",
    # Ink & text
    "ink": "#16233A",
    "body": "#3D4C63",
    "secondary": "#5B6B7F",
    "muted": "#5F6E82",
    # Surfaces & structure
    "canvas": "#F6F8FB",
    "surface": "#FFFFFF",
    "surface-subtle": "#F8FAFC",
    "border": "#E4E9F0",
    "border-strong": "#CDD6E1",
    # Semantic (single source for ui.TONE_STYLES)
    "success": "#15803D",
    "warning": "#D97706",
    "warning-text": "#B45309",
    "danger": "#DC2626",
    "danger-text": "#B91C1C",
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
    # Elevation (subtle by design — no dramatic shadows)
    "shadow-card": "0 1px 2px rgba(22, 35, 58, 0.05)",
    "shadow-lift": "0 6px 18px rgba(22, 35, 58, 0.08)",
}

# Chart accents for st.bar_chart / st.line_chart (Streamlit requires a literal hex,
# so these are derived from TOKENS to keep a single source of truth).
CHART_COLORS: Dict[str, str] = {
    "brand": TOKENS["brand"],
    "info": TOKENS["info"],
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
    font-size: 0.62rem; font-weight: 750; letter-spacing: 0.10em;
    text-transform: uppercase; color: var(--edip-muted);
    padding: 14px 2px 6px 2px;
}
.saas-nav-empty {
    padding: 0.65rem 0.35rem;
    color: var(--edip-muted);
    font-size: 0.75rem;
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

/* Top bar utilities (class-based shell) */
.ai-breadcrumb {
    display: flex; align-items: center; flex-wrap: wrap;
    min-height: 32px; font-size: 0.80rem; color: var(--edip-secondary);
}
.ai-crumb { color: var(--edip-secondary); font-weight: 450; }
.ai-crumb-current { color: var(--edip-ink); font-weight: 650; }
.ai-crumb-sep { color: var(--edip-border-strong); margin: 0 6px; font-size: 0.80rem; }
.ai-crumb-home { margin-right: 6px; color: var(--edip-secondary); flex: 0 0 auto; }
.ai-topnav-user {
    display: flex; align-items: center; justify-content: flex-end; height: 32px;
}
.ai-topbar-spacer { height: 10px; }

/* Alert panel */
.ai-alert-panel-head {
    display: flex; justify-content: space-between; align-items: center;
    margin-bottom: 8px; gap: 10px;
}
.ai-alert-panel-title { font-size: 0.95rem; color: var(--edip-ink); }
.ai-alert-panel-sub { font-size: 0.80rem; color: var(--edip-secondary); }
.ai-alert-row {
    background: var(--edip-surface);
    border: 1px solid var(--edip-border);
    border-left: 4px solid var(--edip-secondary);
    border-radius: 8px;
    padding: 0.75rem 0.9rem;
    margin-bottom: 8px;
}
.ai-alert-row.tone-danger { border-left-color: var(--edip-danger); }
.ai-alert-row.tone-warning { border-left-color: var(--edip-warning); }
.ai-alert-row.tone-info { border-left-color: var(--edip-info); }
.ai-alert-row.tone-success { border-left-color: var(--edip-success); }
.ai-alert-head {
    display: flex; justify-content: space-between; align-items: center;
    gap: 8px; margin-bottom: 4px;
}
.ai-alert-title { font-size: 0.86rem; font-weight: 700; color: var(--edip-ink); }
.ai-alert-body { font-size: 0.80rem; color: var(--edip-secondary); margin-bottom: 6px; }
.ai-alert-metric { font-size: 0.76rem; color: var(--edip-ink); font-weight: 600; }

/* KPI metadata note chip (non-comparison context, distinct from delta badges) */
.ai-kpi-badges {
    display: flex; align-items: center; gap: 4px; flex: 0 0 auto;
}
.ai-kpi-note {
    font-size: 0.72rem; font-weight: 550; color: var(--edip-secondary);
    background: var(--edip-surface-subtle);
    border: 1px solid var(--edip-border);
    border-radius: 6px;
    padding: 2px 7px;
    white-space: nowrap;
}

/* Material Symbols — unified icon system alongside Material Icons in widgets */
.material-symbol {
    font-family: 'Material Symbols Outlined';
    font-weight: normal; font-style: normal; line-height: 1;
    font-size: 0.86rem; letter-spacing: normal; text-transform: none;
    display: inline-flex; white-space: nowrap; direction: ltr;
    font-variation-settings: 'FILL' 0, 'wght' 400, 'GRAD' 0, 'opsz' 24;
    -webkit-font-smoothing: antialiased;
}
.ai-kpi-circle-icon.material-symbol { font-size: 0.95rem; }

/* User menu popover (functional account chip replacing static avatar) */
div[data-testid="stPopover"] button[data-testid="stPopoverButton"],
div[data-testid="stPopover"] .stButton > button {
    background: var(--edip-brand-soft);
    border: 1px solid var(--edip-brand-border);
    color: var(--edip-brand-text);
    font-size: 0.76rem; font-weight: 700;
    border-radius: 999px;
    min-height: 32px;
    padding: 2px 10px;
}
.ai-user-menu {
    display: flex; flex-direction: column; gap: 2px;
    padding: 4px 2px 6px 2px;
}

/* Sidebar functional footer (platform + version) */
.ai-sidebar-foot {
    margin-top: 18px;
    padding: 10px 16px 8px 16px;
    border-top: 1px solid var(--edip-border);
    display: flex; justify-content: space-between; align-items: center;
    font-size: 0.66rem; font-weight: 650; letter-spacing: 0.02em;
    color: var(--edip-muted);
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

/* Page links rendered in the main container (top-nav utility row) */
div[data-testid="stMainBlockContainer"] div[data-testid="stPageLink"] a {
    color: var(--edip-secondary) !important;
    font-size: 0.82rem !important;
    text-decoration: none;
    border: 1px solid var(--edip-border);
    border-radius: 7px;
    background: var(--edip-surface);
    padding: 5px 10px !important;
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
    background: var(--edip-brand-text) !important;
    border-color: var(--edip-brand-text) !important;
    color: #FFFFFF !important;
}
div.stButton > button[kind="primary"]:hover {
    background: var(--edip-brand-deep) !important;
    border-color: var(--edip-brand-deep) !important;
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
    color: var(--edip-brand-text) !important;
}
div.stButton > button[key*="persona_btn_"][kind="primary"] span {
    color: var(--edip-brand-text) !important;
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
    background: var(--edip-brand-text) !important;
    color: #FFFFFF !important;
}
div[data-testid="stFormSubmitButton"] button[kind="primary"]:hover {
    background: var(--edip-brand-deep) !important;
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
    grid-template-columns: repeat(auto-fit, minmax(215px, 1fr));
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
    font-size: 0.74rem; font-weight: 700; letter-spacing: 0.05em;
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
    font-size: 0.74rem; color: var(--edip-muted); font-weight: 500;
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
    font-size: 0.70rem; font-weight: 700;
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
    font-size: 0.70rem; font-weight: 700; letter-spacing: 0.10em;
    text-transform: uppercase; color: var(--edip-brand-text);
    margin-bottom: 3px;
}
.ai-page-title {
    font-size: 1.32rem; font-weight: 750; color: var(--edip-ink);
    letter-spacing: -0.02em; line-height: 1.2; margin: 0;
}
.ai-page-desc {
    font-size: 0.85rem; color: var(--edip-secondary);
    margin: 4px 0 0 0; line-height: 1.45; max-width: 640px;
}
.ai-page-meta {
    display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
    padding-bottom: 3px;
}
.ai-period-pill {
    display: inline-flex; align-items: center;
    font-size: 0.74rem; font-weight: 650;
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
    font-size: 0.80rem; color: var(--edip-muted);
    margin-top: 2px; line-height: 1.4;
}
.ai-hairline {
    border: none; border-top: 1px solid var(--edip-border);
    margin: 12px 0;
}
.ai-micro-label {
    font-size: 0.68rem; font-weight: 700; letter-spacing: 0.08em;
    text-transform: uppercase; color: var(--edip-muted);
}
.ai-domain-inline-label {
    font-size: 0.72rem; font-weight: 650; color: var(--edip-secondary);
}
.ai-persona-mint-token {
    display: inline-flex; align-items: center;
    font-size: 0.70rem; font-weight: 650;
    color: var(--edip-brand-text);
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
    padding: 12px 14px;
    box-shadow: var(--edip-shadow-card);
}
.ai-insight-head {
    display: flex; align-items: center; justify-content: space-between;
    gap: 10px; margin-bottom: 4px;
}
.ai-insight-title {
    font-size: 0.88rem; font-weight: 700; color: var(--edip-ink);
}
.ai-insight-body {
    font-size: 0.84rem; color: var(--edip-body); line-height: 1.5;
}

.ai-decision-card.tone-blue { border-left-color: var(--edip-info); }
.ai-decision-card.tone-emerald { border-left-color: var(--edip-brand); }
.ai-decision-card.tone-orange { border-left-color: var(--edip-warning); }
.ai-decision-header {
    display: flex; align-items: flex-start; justify-content: space-between;
    gap: 10px; margin-bottom: 6px;
}
.ai-decision-title {
    font-size: 0.88rem; font-weight: 700; color: var(--edip-ink);
    line-height: 1.35;
}
.ai-decision-desc {
    font-size: 0.80rem; color: var(--edip-body); line-height: 1.5;
}
.ai-decision-pill {
    display: inline-flex; align-items: center; gap: 3px;
    font-size: 0.70rem; font-weight: 700;
    color: var(--edip-brand-text);
    background: var(--edip-brand-soft);
    border: 1px solid var(--edip-brand-border);
    border-radius: 999px;
    padding: 3px 10px;
    cursor: pointer;
    transition: background-color 0.12s ease;
}
.ai-decision-pill:hover { background: var(--edip-surface); }
.ai-decision-pill .material-symbol { font-size: 0.85rem; }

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
    font-size: 0.78rem; color: var(--edip-muted); margin-top: 2px;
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
.ai-stat-tile-label {
    font-size: 0.72rem; font-weight: 700; letter-spacing: 0.04em;
    text-transform: uppercase; color: var(--edip-secondary);
}
.ai-stat-tile-value {
    font-size: 1.22rem; font-weight: 800; color: var(--edip-ink);
    margin-top: 2px; letter-spacing: -0.01em;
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
    font-size: 0.82rem; color: var(--edip-secondary);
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
div[data-testid="stMetricValue"] span {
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

/* Equal-height columns so cards in a row stretch to the tallest sibling */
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
.ai-tile-meta::before {
    content: "";
    display: inline-block;
    width: 5px; height: 5px;
    border-radius: 50%;
    margin-right: 5px;
    background: currentColor;
    vertical-align: 1px;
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
    font-size: 1.15rem; font-weight: 700; color: var(--edip-ink);
    letter-spacing: -0.01em; margin: 2px 0 6px 0; line-height: 1.3;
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

/* ============ 18. Responsive adaptation ============ */
@media (max-width: 1200px) {
    .main .block-container,
    div[data-testid="stMainBlockContainer"],
    .stMainBlockContainer {
        padding-left: 1.1rem !important;
        padding-right: 1.1rem !important;
    }
    .ai-kpi-grid { grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); }
}
@media (max-width: 960px) {
    section[data-testid="stSidebar"]:not([aria-expanded="false"]) {
        min-width: 220px !important;
        max-width: 240px !important;
        width: 232px !important;
    }
    .ai-kpi-grid { grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: 10px; }
    .ai-page-header { flex-direction: column; align-items: flex-start; gap: 8px; }
    .ai-section-header { flex-wrap: wrap; }
}
@media (max-width: 760px) {
    .main .block-container,
    div[data-testid="stMainBlockContainer"],
    .stMainBlockContainer {
        padding-left: 0.85rem !important;
        padding-right: 0.85rem !important;
    }
    .ai-kpi-grid { grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); }
    .ai-kpi-value { font-size: 1.42rem; }
    .ai-page-title { font-size: 1.18rem; }
    div[data-testid="stTabs"] [data-baseweb="tab-list"] { overflow-x: auto; }
}

@media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
        transition: none !important;
        animation: none !important;
        scroll-behavior: auto !important;
    }
}
"""


def get_theme_css() -> str:
    """Return the full ``<style>`` payload injected by ``ui.apply_theme``."""
    return (
        "<style>\n"
        "@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');\n"
        "@import url('https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:opsz,wght,FILL,GRAD@20..48,400,0,0&display=block');\n\n"
        + _tokens_css()
        + "\n"
        + _BASE_CSS
        + "\n</style>"
    )
