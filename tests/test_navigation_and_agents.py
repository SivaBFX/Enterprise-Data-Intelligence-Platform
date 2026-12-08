"""Navigation route integrity, UI contrast helper, and agent safety tests."""

import unittest

import pandas as pd

from tests._test_env import APP_DIR, install_test_stubs, load_app_module

st_stub = install_test_stubs()
import utils.agents as agents  # noqa: E402
import utils.ui as ui  # noqa: E402

dp_mod = load_app_module("pages/08_Data_Platform_Health.py", "test_dp_mod")


class TestNavigationAndAgents(unittest.TestCase):
    """Verify all navigation page targets exist and specialist agents degrade safely."""

    def setUp(self) -> None:
        st_stub.captured_links.clear()
        st_stub.captured_markdown.clear()

    def test_all_configured_page_files_exist(self) -> None:
        expected_paths = (
            [path for _, path, _ in ui.ALL_SAAS_PAGES]
            + [item["page_path"] for item in dp_mod.DATA_PRODUCTS]
        )
        for rel_path in expected_paths:
            self.assertTrue(
                (APP_DIR / rel_path).is_file(),
                f"Missing Streamlit page target: {rel_path}",
            )

    def test_render_header_links_all_top_and_domain_pages(self) -> None:
        ui.apply_theme()
        ui.render_header("Executive Overview")

        expected = {path for _, path, _ in ui.ALL_SAAS_PAGES}
        self.assertTrue(expected.issubset(set(st_stub.captured_links)))

        for html_block in st_stub.captured_markdown:
            for line in html_block.splitlines():
                self.assertFalse(
                    line.startswith("    "),
                    f"Unexpected 4-space indented HTML line: {line!r}",
                )

    def test_agents_handle_empty_tables_gracefully(self) -> None:
        original_query = agents.query_table
        try:
            agents.query_table = lambda table_name, limit=10: pd.DataFrame()
            for key in ["portfolio", "market", "maintenance", "capex"]:
                res = agents.run_agent_analysis(key, "Test empty table")
                self.assertIn("Implemented", res.implementation_mode)
                self.assertTrue(res.source_tables)
        finally:
            agents.query_table = original_query


    def test_button_backward_compatibility_with_older_streamlit(self) -> None:
        """Simulate older Streamlit runtime rejecting 'icon' and ensure safe wrapper degrades gracefully."""
        called_without_icon = []
        original_btn = ui._orig_st_button

        def legacy_button(label, *args, **kwargs):
            if "icon" in kwargs:
                raise TypeError("ButtonMixin.button() got an unexpected keyword argument 'icon'")
            called_without_icon.append(label)
            return True

        try:
            ui._orig_st_button = legacy_button
            res = ui._safe_st_button("Test Button", icon=":material/refresh:")
            self.assertTrue(res)
            self.assertEqual(called_without_icon, ["Test Button"])
        finally:
            ui._orig_st_button = original_btn

    def test_metric_css_and_kpi_visibility_rules(self) -> None:
        """Verify CSS contains anti-truncation and equal-height flex rules."""
        st_stub.captured_markdown.clear()
        ui.apply_theme()
        full_css = "\n".join(st_stub.captured_markdown)
        self.assertIn("div[data-testid=\"stMetricValue\"]", full_css)
        self.assertIn("overflow: visible !important", full_css)
        self.assertIn("padding-top: 4.25rem !important", full_css)
        self.assertIn("div[data-testid=\"stHorizontalBlock\"]", full_css)
        self.assertIn("align-items: stretch !important", full_css)

    def test_design_tokens_and_sidebar_spec(self) -> None:
        """Verify consolidated EDIP design tokens and sidebar dimensions."""
        st_stub.captured_markdown.clear()
        ui.apply_theme()
        full_css = "\n".join(st_stub.captured_markdown)
        self.assertIn("--edip-canvas: #F6F8FB", full_css)
        self.assertIn("--edip-brand: #0F9D83", full_css)
        self.assertIn("--edip-brand-hover: #0C806A", full_css)
        self.assertIn("--edip-brand-soft: #E6F7F3", full_css)
        self.assertIn("--edip-ink: #16233A", full_css)
        self.assertIn("--edip-secondary: #5B6B7F", full_css)
        self.assertIn("--edip-muted: #5F6E82", full_css)  # WCAG AA-compliant muted text (on canvas + surface)
        self.assertIn("--edip-border: #E4E9F0", full_css)
        self.assertIn("min-width: 250px !important", full_css)
        self.assertIn("key*=\"genie_suggest\"", full_css)
        self.assertIn("key*=\"persona_btn_\"", full_css)
        self.assertIn("key*=\"top_sync_\"", full_css)
        self.assertIn(".ai-decision-card", full_css)
        self.assertIn(".ai-kpi-circle-icon", full_css)
        # Legacy duplicate token namespaces are fully retired from the live theme.
        self.assertNotIn("--saas-", full_css)
        self.assertNotIn("--ai-", full_css)

    def test_kpi_card_circle_icon_and_footer(self) -> None:
        """Verify KPI card renders circular teal icon chip in footer."""
        html = ui.kpi_card_html(
            label="Rental Revenue",
            value="$595,612",
            delta="+0.0% MoM",
            delta_tone="success",
            caption="12M cumulative: $7,124,000",
            icon="$",
        )
        self.assertIn("ai-kpi-circle-icon", html)
        self.assertIn("$", html)
        self.assertIn("ai-kpi-footer", html)
        self.assertIn("$595,612", html)

    def test_sidebar_brand_and_account_menu(self) -> None:
        """Verify sidebar brand block renders and skyline footer is retired."""
        st_stub.captured_markdown.clear()
        ui.render_sidebar("Executive Overview")
        sidebar_html = "\n".join(st_stub.captured_markdown)
        self.assertIn("saas-sidebar-brand", sidebar_html)
        self.assertIn("saas-nav-group-label", sidebar_html)
        self.assertIn("ai-sidebar-foot", sidebar_html)
        self.assertIn(ui.APP_VERSION, sidebar_html)
        # Decorative skyline footer removed in the premium refinement pass.
        self.assertNotIn("Smarter Insights.", sidebar_html)
        self.assertNotIn("saas-sidebar-footer", sidebar_html)

    def test_top_nav_breadcrumbs_and_popover_account(self) -> None:
        """Verify class-based breadcrumbs and functional popover account menu."""
        st_stub.captured_markdown.clear()
        st_stub.captured_popovers.clear()
        ui.render_top_navigation(current_page="Executive Overview")
        top_html = "\n".join(st_stub.captured_markdown)
        self.assertIn("ai-breadcrumb", top_html)
        self.assertIn("ai-crumb-current", top_html)
        # Account chip renders as a popover with the user's initials.
        self.assertIn("SM", st_stub.captured_popovers)
        self.assertIn("ai-user-menu", top_html)

    def test_minimal_light_theme_and_font_sizes(self) -> None:
        """Verify light minimal theme, token-based styling, and restrained font sizing rules."""
        st_stub.captured_markdown.clear()
        ui.apply_theme()
        full_css = "\n".join(st_stub.captured_markdown)
        # Light sidebar on tokenized surface
        self.assertIn('section[data-testid="stSidebar"]', full_css)
        self.assertIn("background-color: var(--edip-surface) !important", full_css)
        self.assertIn("border-right: 1px solid var(--edip-border) !important", full_css)
        # Brand-tinted active capsule for the current page
        self.assertIn("var(--edip-brand-soft)", full_css)
        self.assertIn("var(--edip-brand-border)", full_css)
        self.assertIn("var(--edip-brand-hover)", full_css)
        # Restrained font sizing hierarchy
        self.assertIn(".ai-page-title", full_css)
        self.assertIn("font-size: 1.32rem", full_css)
        self.assertIn(".ai-section-title", full_css)
        self.assertIn("font-size: 0.95rem", full_css)
        # Pill-shaped utility buttons and chips
        self.assertIn("border-radius: 999px !important", full_css)
        # Legacy pastel KPI tint cycling is retired in the premium redesign
        self.assertNotIn("#FAF5FF", full_css)
        self.assertNotIn("#FFF1F2", full_css)


if __name__ == "__main__":
    unittest.main()

