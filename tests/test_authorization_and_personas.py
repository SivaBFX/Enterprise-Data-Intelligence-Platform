"""Stage 1 authentication, OBO SQL, and role-based authorization unit tests."""

import os
import types
import unittest
from unittest.mock import patch

import pandas as pd

from tests._test_env import install_test_stubs, load_app_module

st_stub = install_test_stubs()
import utils.agents as agents  # noqa: E402
import utils.auth as auth  # noqa: E402
import utils.authorization as authz  # noqa: E402
import utils.database as db  # noqa: E402
import utils.genie as genie  # noqa: E402
import utils.monitoring as monitoring  # noqa: E402
import utils.persona_views as pv  # noqa: E402
import utils.ui as ui  # noqa: E402

app_mod = load_app_module("app.py", "test_stage2_app_mod")


class _FakeCurrentUserService:
    def __init__(self, user_id="101", user_name="alex@example.com", display_name="Alex Morgan", groups=None):
        self._user_id = user_id
        self._user_name = user_name
        self._display_name = display_name
        self._groups = groups or []

    def me(self):
        return types.SimpleNamespace(
            id=self._user_id,
            user_name=self._user_name,
            display_name=self._display_name,
            groups=self._groups,
        )


class TestStage1AuthAndOBOAuthorization(unittest.TestCase):
    """Validate proxy identity extraction, OBO SQL connections, and RBAC enforcement."""

    def setUp(self) -> None:
        st_stub.session_state.clear()
        st_stub.captured_markdown.clear()
        if hasattr(st_stub, "context"):
            delattr(st_stub, "context")

    def tearDown(self) -> None:
        st_stub.session_state.clear()
        if hasattr(st_stub, "context"):
            delattr(st_stub, "context")

    def test_database_obo_connection_and_column_projection(self) -> None:
        captured_connect = {}
        captured_queries = []

        class FakeCursor:
            description = [("month_year",), ("total_noi",)]

            def execute(self, q):
                captured_queries.append(q)

            def fetchall(self):
                return [("2026-09", 423144.0)]

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class FakeConn:
            def cursor(self):
                return FakeCursor()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_sql_connect(**kwargs):
            captured_connect.update(kwargs)
            return FakeConn()

        with patch.dict(
            os.environ,
            {
                "DATABRICKS_HOST": "https://adb-test.cloud.databricks.com",
                "DATABRICKS_WAREHOUSE_ID": "wh-obo",
            },
            clear=True,
        ):
            with patch.object(db.sql, "connect", side_effect=fake_sql_connect):
                df = db.query_table(
                    "workspace.gold.gold_portfolio_kpis",
                    limit=12,
                    columns=["month_year", "total_noi"],
                    access_token="obo-secret-token-123",
                )

        self.assertEqual(len(df), 1)
        self.assertEqual(captured_connect["access_token"], "obo-secret-token-123")
        self.assertNotIn("credentials_provider", captured_connect)
        self.assertEqual(
            captured_queries[0],
            "SELECT month_year, total_noi FROM workspace.gold.gold_portfolio_kpis LIMIT 12",
        )

        with self.assertRaises(ValueError):
            db.query_table(
                "workspace.gold.gold_portfolio_kpis",
                columns=["month_year; DROP TABLE x"],
            )

    def test_sanitize_sql_error_hides_raw_sql_and_detects_uc_or_scope_errors(self) -> None:
        perm_err = RuntimeError(
            "PERMISSION_DENIED: User does not have SELECT on workspace.gold.gold_capex_summary"
        )
        self.assertTrue(db.is_permission_denied_error(perm_err))
        sanitized_perm = db.sanitize_sql_error(perm_err)
        self.assertNotIn("SELECT", sanitized_perm)
        self.assertNotIn("gold_capex_summary", sanitized_perm)
        self.assertIn("Unity Catalog", sanitized_perm)

        scope_err = RuntimeError("403 insufficient_scope: missing sql scope")
        sanitized_scope = db.sanitize_sql_error(scope_err)
        self.assertIn("sql", sanitized_scope.lower())
        self.assertIn("scope", sanitized_scope.lower())

        # Simulate databricks.sql.exc.RequestError style exception with .context
        class FakeRequestError(Exception):
            def __init__(self, msg, context):
                super().__init__(msg)
                self.context = context

        fake_req = FakeRequestError(
            "Error during request to server",
            {"http-code": 403, "error-message": "Forbidden"},
        )
        sanitized_req = db.sanitize_sql_error(fake_req)
        self.assertIn("HTTP 403", sanitized_req)
        self.assertIn("sql", sanitized_req.lower())

    def test_missing_headers_fails_closed(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            identity = auth.get_authenticated_user(headers={})
        self.assertFalse(identity.is_authenticated)
        self.assertEqual(identity.auth_source, "unauthenticated")
        self.assertIsNone(identity.access_token)

        ctx = authz.resolve_authorization(identity=identity)
        self.assertFalse(ctx.is_authorized)
        self.assertEqual(ctx.authorized_personas, ())
        self.assertEqual(ctx.allowed_pages, frozenset())

    def test_proxy_headers_and_scim_enrichment_redact_tokens_and_pii(self) -> None:
        st_stub.context = types.SimpleNamespace(
            headers={
                "X-Forwarded-Email": "analyst@company.com",
                "X-Forwarded-Preferred-Username": "analyst@company.com",
                "X-Forwarded-Access-Token": "tok-super-secret-value",
            }
        )
        fake_client = types.SimpleNamespace(
            current_user=_FakeCurrentUserService(
                user_id="u-42",
                user_name="analyst@company.com",
                display_name="Jamie Chen",
                groups=[types.SimpleNamespace(display="property_market_ops")],
            )
        )
        with patch.dict(
            os.environ,
            {"DATABRICKS_HOST": "https://adb-test.cloud.databricks.com"},
            clear=True,
        ):
            with patch.object(auth, "WorkspaceClient", return_value=fake_client) as mock_wc:
                identity = auth.get_authenticated_user()

        self.assertTrue(identity.is_authenticated)
        self.assertEqual(identity.email, "analyst@company.com")
        self.assertEqual(identity.display_name, "Jamie Chen")
        self.assertEqual(identity.initials, "JC")
        self.assertEqual(identity.auth_source, "databricks_obo")
        self.assertEqual(identity.scim_groups, ("property_market_ops",))
        mock_wc.assert_called_once_with(
            host="https://adb-test.cloud.databricks.com",
            token="tok-super-secret-value",
            auth_type="pat",
        )
        # Ensure repr and telemetry never expose raw token or email PII
        self.assertNotIn("tok-super-secret-value", repr(identity))
        for ev in monitoring.get_recent_events():
            self.assertNotIn("tok-super-secret-value", str(ev))
            self.assertNotIn("analyst@company.com", str(ev))

    def test_single_group_authorization_for_each_persona(self) -> None:
        for persona in authz.PERSONAS:
            identity = auth.UserIdentity(
                user_id="u-1",
                email="user@company.com",
                display_name="Test User",
                initials="TU",
                access_token="obo-token",
                auth_source="databricks_obo",
                is_authenticated=True,
                cache_key=f"cache-{persona.key}",
            )
            row = {p.group_name: (p.group_name == persona.group_name) for p in authz.PERSONAS}
            with patch.object(authz, "run_query", return_value=pd.DataFrame([row])) as mock_q:
                ctx = authz.resolve_authorization(identity=identity, use_session_cache=False)

            mock_q.assert_called_once()
            self.assertTrue(ctx.is_authorized)
            self.assertEqual(ctx.authorized_groups, (persona.group_name,))
            self.assertEqual(ctx.authorized_personas, (persona,))
            self.assertEqual(ctx.active_persona, persona)
            self.assertEqual(ctx.allowed_tables, frozenset(persona.tables))
            self.assertEqual(ctx.allowed_pages, frozenset(persona.allowed_pages))

    def test_zero_authorized_groups_denied(self) -> None:
        identity = auth.UserIdentity(
            user_id="u-0",
            email="none@company.com",
            display_name="No Role",
            initials="NR",
            access_token="obo-token",
            auth_source="databricks_obo",
            is_authenticated=True,
            cache_key="cache-none",
        )
        row = {p.group_name: False for p in authz.PERSONAS}
        with patch.object(authz, "run_query", return_value=pd.DataFrame([row])):
            ctx = authz.resolve_authorization(identity=identity, use_session_cache=False)

        self.assertFalse(ctx.is_authorized)
        self.assertEqual(ctx.authorized_personas, ())
        self.assertIsNone(ctx.active_persona)
        self.assertIn("not a member", ctx.denial_reason)

    def test_multiple_groups_and_session_state_tampering_blocked(self) -> None:
        identity = auth.UserIdentity(
            user_id="u-multi",
            email="lead@company.com",
            display_name="Ops Lead",
            initials="OL",
            access_token="obo-token",
            auth_source="databricks_obo",
            is_authenticated=True,
            cache_key="cache-multi",
        )
        row = {
            "property_portfolio_exec": True,
            "property_market_ops": True,
            "property_asset_manager": False,
            "property_maintenance_capex": False,
        }
        # Attempt to tamper session_state with an unauthorized persona
        st_stub.session_state["ai_active_persona"] = "Maint & CapEx"
        with patch.object(authz, "run_query", return_value=pd.DataFrame([row])):
            ctx = authz.resolve_authorization(identity=identity, use_session_cache=False)

        self.assertTrue(ctx.is_authorized)
        self.assertTrue(ctx.tamper_detected)
        self.assertEqual(len(ctx.authorized_personas), 2)
        self.assertEqual(ctx.active_persona.key, "portfolio_exec")
        self.assertEqual(st_stub.session_state["ai_active_persona"], "Portfolio Exec")
        self.assertFalse(authz.is_persona_authorized(ctx, "Maint & CapEx"))
        self.assertTrue(authz.is_persona_authorized(ctx, "Market Ops"))

        # Switching to an authorized second persona succeeds
        with patch.object(authz, "run_query", return_value=pd.DataFrame([row])):
            ctx2 = authz.resolve_authorization(
                identity=identity,
                requested_persona="Market Ops",
                use_session_cache=False,
            )
        self.assertFalse(ctx2.tamper_detected)
        self.assertEqual(ctx2.active_persona.key, "market_ops")

    def test_missing_sql_scope_or_missing_obo_token_fails_closed(self) -> None:
        no_tok = auth.UserIdentity(
            user_id="u-hdr",
            email="hdr@company.com",
            display_name="Header Only",
            initials="HO",
            access_token=None,
            auth_source="databricks_headers",
            is_authenticated=True,
            cache_key="cache-hdr",
        )
        ctx_no_tok = authz.resolve_authorization(identity=no_tok, use_session_cache=False)
        self.assertFalse(ctx_no_tok.is_authorized)
        self.assertEqual(ctx_no_tok.resolution_method, "missing_obo_token")

        with_tok = auth.UserIdentity(
            user_id="u-scope",
            email="scope@company.com",
            display_name="Scope Missing",
            initials="SM",
            access_token="obo-token",
            auth_source="databricks_obo",
            is_authenticated=True,
            cache_key="cache-scope",
        )
        with patch.object(
            authz,
            "run_query",
            side_effect=RuntimeError("403 insufficient_scope: missing sql"),
        ):
            ctx_scope = authz.resolve_authorization(identity=with_tok, use_session_cache=False)
        self.assertFalse(ctx_scope.is_authorized)
        self.assertEqual(ctx_scope.resolution_method, "missing_sql_scope")

    def test_require_authorized_page_blocks_direct_navigation(self) -> None:
        identity = auth.UserIdentity(
            user_id="u-mkt",
            email="mkt@company.com",
            display_name="Market User",
            initials="MU",
            access_token="obo-token",
            auth_source="databricks_obo",
            is_authenticated=True,
            cache_key="cache-mkt",
        )
        row = {p.group_name: (p.group_name == "property_market_ops") for p in authz.PERSONAS}

        with patch.object(authz, "get_authenticated_user", return_value=identity):
            with patch.object(authz, "run_query", return_value=pd.DataFrame([row])):
                allowed_ctx = authz.require_authorized_page(
                    "pages/03_Market_Intelligence.py", "Market Intelligence"
                )
                self.assertEqual(allowed_ctx.active_persona.key, "market_ops")

                with self.assertRaises(RuntimeError) as stop_exc:
                    authz.require_authorized_page(
                        "pages/05_Investment_CapEx.py", "Investment & CapEx"
                    )
                self.assertIn("st.stop", str(stop_exc.exception))

    def test_local_dev_override_disabled_in_databricks_app(self) -> None:
        with patch.dict(
            os.environ,
            {
                "DATABRICKS_APP_NAME": "enterprise-data-app",
                "ALLOW_LOCAL_DEV_AUTH": "true",
                "LOCAL_DEV_USER_EMAIL": "dev@company.com",
            },
            clear=True,
        ):
            identity = auth.get_authenticated_user(headers={})
        self.assertFalse(identity.is_authenticated)


class TestStage2PersonaViewsAndEnforcement(unittest.TestCase):
    """Validate persona-isolated views, Genie prompts, sidebar filtering, and UC errors."""

    def setUp(self) -> None:
        st_stub.session_state.clear()
        st_stub.captured_markdown.clear()
        st_stub.captured_links.clear()
        if hasattr(st_stub, "context"):
            delattr(st_stub, "context")

    def _ctx_for_persona(self, persona_key: str, token: str = "tok-obo") -> authz.AuthorizationContext:
        persona = authz.PERSONA_BY_KEY[persona_key]
        identity = auth.UserIdentity(
            user_id=f"user-{persona_key}",
            email=f"{persona_key}@company.com",
            display_name=f"{persona.full_title} User",
            initials="PU",
            access_token=token,
            auth_source="databricks_obo",
            is_authenticated=True,
            cache_key=f"scope-{persona_key}",
        )
        return authz.AuthorizationContext(
            identity=identity,
            authorized_groups=(persona.group_name,),
            authorized_personas=(persona,),
            active_persona=persona,
            allowed_pages=frozenset(persona.allowed_pages),
            allowed_tables=frozenset(persona.tables),
            allowed_agents=frozenset(persona.allowed_agents),
            resolution_method="sql_is_account_group_member",
        )

    def _sample_tables(self):
        portfolio_df = pd.DataFrame(
            [
                {
                    "month_year": "2026-08",
                    "total_properties": 300,
                    "total_occupied_days": 8200,
                    "total_service_days": 9000,
                    "total_rental_revenue": 580000.0,
                    "total_noi": 410000.0,
                },
                {
                    "month_year": "2026-09",
                    "total_properties": 300,
                    "total_occupied_days": 8295,
                    "total_service_days": 9000,
                    "total_rental_revenue": 595612.0,
                    "total_noi": 423144.0,
                },
            ]
        )
        market_df = pd.DataFrame(
            [
                {
                    "month": "2026-09-01",
                    "market_name": "Atlanta",
                    "region": "South",
                    "property_count": 60,
                    "total_occupied_days": 1700,
                    "total_service_days": 1800,
                    "total_rental_revenue": 125000.0,
                    "total_opex": 35000.0,
                    "total_noi": 90000.0,
                    "net_operating_revenue": 125000.0,
                },
                {
                    "month": "2026-09-01",
                    "market_name": "Phoenix",
                    "region": "West",
                    "property_count": 60,
                    "total_occupied_days": 1500,
                    "total_service_days": 1800,
                    "total_rental_revenue": 110000.0,
                    "total_opex": 42000.0,
                    "total_noi": 68000.0,
                    "net_operating_revenue": 110000.0,
                },
            ]
        )
        prop_perf_df = pd.DataFrame(
            [
                {
                    "property_id": "PROP-001",
                    "market_name": "Atlanta",
                    "region": "South",
                    "property_type": "Single Family",
                    "bedrooms": 3,
                    "total_occupied_days": 340,
                    "total_service_days": 365,
                    "overall_occupancy_pct": 93.15,
                    "total_rental_revenue": 36000.0,
                    "total_noi": 25000.0,
                    "avg_monthly_noi": 2083.33,
                    "operating_expense_ratio_pct": 30.5,
                },
                {
                    "property_id": "PROP-002",
                    "market_name": "Phoenix",
                    "region": "West",
                    "property_type": "Townhome",
                    "bedrooms": 2,
                    "total_occupied_days": 280,
                    "total_service_days": 365,
                    "overall_occupancy_pct": 76.71,
                    "total_rental_revenue": 24000.0,
                    "total_noi": -500.0,
                    "avg_monthly_noi": -41.67,
                    "operating_expense_ratio_pct": 102.0,
                },
            ]
        )
        prop_monthly_df = pd.DataFrame(
            [
                {
                    "market_id": 1,
                    "property_id": "PROP-001",
                    "month": "2026-09-01",
                    "month_year": "2026-09",
                    "market_name": "Atlanta",
                    "region": "South",
                    "property_type": "Single Family",
                    "bedrooms": 3,
                    "monthly_rent": 3000,
                    "property_status": "Occupied",
                    "occupied_days": 29,
                    "service_days": 30,
                    "rental_revenue": 3000.0,
                    "total_opex": 900.0,
                    "noi": 2100.0,
                    "net_operating_revenue": 3000.0,
                    "occupancy_rate_pct": 96.67,
                    "operating_expense_ratio_pct": 30.0,
                    "noi_margin_pct": 70.0,
                },
                {
                    "market_id": 2,
                    "property_id": "PROP-002",
                    "month": "2026-09-01",
                    "month_year": "2026-09",
                    "market_name": "Phoenix",
                    "region": "West",
                    "property_type": "Townhome",
                    "bedrooms": 2,
                    "monthly_rent": 2200,
                    "property_status": "Vacant",
                    "occupied_days": 20,
                    "service_days": 30,
                    "rental_revenue": 1600.0,
                    "total_opex": 1700.0,
                    "noi": -100.0,
                    "net_operating_revenue": 1600.0,
                    "occupancy_rate_pct": 66.67,
                    "operating_expense_ratio_pct": 106.25,
                    "noi_margin_pct": -6.25,
                },
            ]
        )
        maint_df = pd.DataFrame(
            [
                {
                    "property_id": "PROP-001",
                    "market_name": "Atlanta",
                    "region": "South",
                    "total_work_orders": 5,
                    "total_maintenance_cost": 1800.0,
                    "avg_work_order_cost": 360.0,
                    "avg_completion_days": 3.0,
                    "open_work_orders": 1,
                    "in_progress_work_orders": 1,
                    "completed_work_orders": 3,
                    "cancelled_work_orders": 0,
                }
            ]
        )
        capex_df = pd.DataFrame(
            [
                {
                    "market_id": 1,
                    "market_name": "Atlanta",
                    "region": "South",
                    "property_id": "PROP-001",
                    "capex_month": "2026-09",
                    "category": "Roofing",
                    "investment_count": 2,
                    "total_capex_amount": 18000.0,
                    "avg_capex_amount": 9000.0,
                }
            ]
        )
        return {
            "workspace.gold.gold_portfolio_kpis": portfolio_df,
            "workspace.gold.gold_market_monthly": market_df,
            "workspace.gold.gold_property_performance": prop_perf_df,
            "workspace.gold.gold_property_monthly": prop_monthly_df,
            "workspace.gold.gold_maintenance_summary": maint_df,
            "workspace.gold.gold_capex_summary": capex_df,
        }

    def test_persona_renderers_enforce_table_isolation_and_obo_token(self) -> None:
        tables = self._sample_tables()
        for persona_key in ("portfolio_exec", "market_ops", "asset_manager", "maintenance_capex"):
            ctx = self._ctx_for_persona(persona_key, token=f"obo-{persona_key}")
            queried: list = []

            def fake_query(table_name, limit=10, columns=None, access_token=None):
                queried.append((table_name, columns, access_token))
                self.assertIn(table_name, ctx.allowed_tables)
                self.assertIsNotNone(columns)
                self.assertEqual(access_token, f"obo-{persona_key}")
                return tables[table_name].copy()

            st_stub.captured_markdown.clear()
            with patch.object(pv, "query_table", side_effect=fake_query):
                with patch.object(
                    pv,
                    "get_table_freshness",
                    return_value={"status": "available", "version": 1, "timestamp": "2026-12-01 00:00 UTC"},
                ):
                    pv.render_persona_dashboard(ctx)

            queried_tables = {q[0] for q in queried}
            self.assertEqual(queried_tables, set(ctx.allowed_tables))
            joined_html = "\n".join(st_stub.captured_markdown)
            self.assertIn("YOUR METRICS", joined_html)

    def test_persona_views_handle_empty_datasets_and_pending_uc_permissions(self) -> None:
        for persona_key in ("portfolio_exec", "market_ops", "asset_manager", "maintenance_capex"):
            ctx = self._ctx_for_persona(persona_key)
            with patch.object(pv, "query_table", return_value=pd.DataFrame()):
                with patch.object(pv, "get_table_freshness", return_value={"status": "unavailable"}):
                    pv.render_persona_dashboard(ctx)

        # Simulate UC PERMISSION_DENIED on pending Asset Manager & Maintenance & CapEx tables
        for pending_role in ("asset_manager", "maintenance_capex"):
            ctx = self._ctx_for_persona(pending_role)
            st_stub.captured_markdown.clear()
            with patch.object(
                pv,
                "query_table",
                side_effect=RuntimeError("PERMISSION_DENIED: User does not have SELECT privilege"),
            ):
                pv.render_persona_dashboard(ctx)
            rendered = "\n".join(st_stub.captured_markdown)
            self.assertIn("Unity Catalog Permission Pending", rendered)
            self.assertNotIn("SELECT", rendered)

    def test_genie_suggested_questions_and_sidebar_filtering(self) -> None:
        for p in authz.PERSONAS:
            qs = genie.get_suggested_questions_for_persona(p.key)
            self.assertEqual(len(qs), 4)

        mkt_ctx = self._ctx_for_persona("market_ops")
        st_stub.captured_links.clear()
        ui.render_sidebar("Market Intelligence", allowed_pages=mkt_ctx.allowed_pages)
        self.assertEqual(set(st_stub.captured_links), set(mkt_ctx.allowed_pages))
        self.assertNotIn("pages/05_Investment_CapEx.py", st_stub.captured_links)
        self.assertNotIn("pages/02_Property_Intelligence.py", st_stub.captured_links)

    def test_agents_enforce_allowed_tables_and_pass_obo_token(self) -> None:
        exec_ctx = self._ctx_for_persona("portfolio_exec", token="obo-exec")
        authorized_specs = agents.get_authorized_agents(exec_ctx.allowed_agents)
        self.assertEqual([s.key for s in authorized_specs], ["portfolio", "market"])

        # Unauthorized maintenance agent returns restricted result without querying DB
        with patch.object(agents, "query_table") as mock_q:
            res = agents.run_agent_analysis(
                "maintenance",
                "Which properties have high maintenance?",
                access_token="obo-exec",
                allowed_tables=exec_ctx.allowed_tables,
            )
            mock_q.assert_not_called()
        self.assertIn("restricted", res.summary.lower())

        # Portfolio agent under Portfolio Exec must NOT query gold_property_performance
        tables = self._sample_tables()
        queried_tables = []

        def fake_agent_query(table_name, limit=10, columns=None, access_token=None):
            queried_tables.append(table_name)
            return tables[table_name].copy()

        with patch.object(agents, "query_table", side_effect=fake_agent_query):
            res_ok = agents.run_agent_analysis(
                "portfolio",
                "Which properties pose occupancy risk?",
                access_token="obo-exec",
                allowed_tables=exec_ctx.allowed_tables,
            )
        self.assertEqual(queried_tables, ["workspace.gold.gold_portfolio_kpis"])
        self.assertEqual(res_ok.source_tables, ["workspace.gold.gold_portfolio_kpis"])

    def test_app_main_denies_unauthorized_and_dispatches_authorized(self) -> None:
        unauth_ctx = authz.resolve_authorization(
            identity=auth.UserIdentity(
                user_id="",
                email="",
                display_name="Anon",
                initials="--",
                access_token=None,
                auth_source="unauthenticated",
                is_authenticated=False,
                cache_key="anon",
            )
        )
        with patch.object(app_mod, "resolve_authorization", return_value=unauth_ctx):
            with self.assertRaises(RuntimeError) as stop_exc:
                app_mod.main()
            self.assertIn("st.stop", str(stop_exc.exception))

        mkt_ctx = self._ctx_for_persona("market_ops")
        with patch.object(app_mod, "resolve_authorization", return_value=mkt_ctx):
            with patch.object(app_mod, "render_persona_dashboard") as mock_render:
                app_mod.main()
                mock_render.assert_called_once_with(mkt_ctx)


if __name__ == "__main__":
    unittest.main()
