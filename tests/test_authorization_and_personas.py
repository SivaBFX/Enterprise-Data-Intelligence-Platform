"""Stage 1 authentication, OBO SQL, and role-based authorization unit tests."""

import html
import os
import types
import unittest
from unittest.mock import patch

import pandas as pd

from tests._test_env import install_test_stubs, load_app_module

st_stub = install_test_stubs()
import utils.agents as agents  # noqa: E402
import utils.approvals as approvals  # noqa: E402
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
            expected_home_tables = (
                {
                    "workspace.gold.gold_portfolio_kpis",
                    "workspace.gold.gold_market_monthly",
                }
                if persona_key == "portfolio_exec"
                else set(ctx.allowed_tables)
            )
            self.assertEqual(queried_tables, expected_home_tables)
            self.assertTrue(queried_tables.issubset(set(ctx.allowed_tables)))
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
        mock_state = {
            "persona_key": "market_ops",
            "dataset_rows": [],
            "period_label": "2026-09",
            "decision_items": [],
            "actionable_count": 0,
            "any_usable": True,
        }
        with patch.object(app_mod, "resolve_authorization", return_value=mkt_ctx), patch.object(
            app_mod, "prepare_persona_decision_state", return_value=mock_state
        ) as mock_prep, patch.object(app_mod, "render_persona_dashboard") as mock_render:
            app_mod.main()
            mock_prep.assert_called_once_with(mkt_ctx)
            mock_render.assert_called_once_with(mkt_ctx)


class TestStep1OBOAndDecisionDataSafeguards(unittest.TestCase):
    """Validate strict OBO enforcement, zero SP fallback, cache scoping, and partial UC failure handling."""

    def setUp(self) -> None:
        st_stub.session_state.clear()
        st_stub.captured_markdown.clear()
        st_stub.captured_links.clear()
        if hasattr(st_stub, "context"):
            delattr(st_stub, "context")

    def test_missing_obo_token_fails_closed_without_sp_fallback(self) -> None:
        with patch.dict(
            os.environ,
            {
                "DATABRICKS_HOST": "https://adb-test.cloud.databricks.com",
                "DATABRICKS_WAREHOUSE_ID": "wh-obo",
                "DATABRICKS_TOKEN": "dapi-sp-should-never-be-used",
            },
            clear=True,
        ):
            with patch.object(db, "Config") as mock_cfg, patch.object(db.sql, "connect") as mock_connect:
                for empty_tok in (None, "", "   "):
                    with self.assertRaises(PermissionError):
                        db.get_connection(access_token=empty_tok, require_obo=True)
                    with self.assertRaises(PermissionError):
                        db.run_query(
                            "SELECT 1", access_token=empty_tok, require_obo=True
                        )
                    with self.assertRaises(PermissionError):
                        db.query_table(
                            "workspace.gold.gold_portfolio_kpis",
                            access_token=empty_tok,
                            require_obo=True,
                        )
                    self.assertIsNone(
                        db.get_table_row_count(
                            "workspace.gold.gold_portfolio_kpis",
                            access_token=empty_tok,
                            require_obo=True,
                        )
                    )
                    fresh = db.get_table_freshness(
                        "workspace.gold.gold_portfolio_kpis",
                        access_token=empty_tok,
                        require_obo=True,
                    )
                    self.assertEqual(fresh["status"], "unavailable")

                res = pv.load_portfolio_kpis_dataset("scope-missing", _access_token=None)
                self.assertTrue(res["df"].empty)
                self.assertIn("OBO access token is required", res["error"])
                self.assertFalse(res["permission_denied"])
                mock_cfg.assert_not_called()
                mock_connect.assert_not_called()

    def test_invalid_obo_token_does_not_fallback_to_service_principal(self) -> None:
        class FakeInvalidTokenError(Exception):
            def __init__(self) -> None:
                super().__init__("Error during request to server")
                self.context = {
                    "http-code": 401,
                    "error-message": "Invalid OAuth token",
                    "no-retry-reason": "unauthorized",
                }

        connect_calls = []

        def failing_connect(**kwargs):
            connect_calls.append(kwargs)
            raise FakeInvalidTokenError()

        with patch.dict(
            os.environ,
            {
                "DATABRICKS_HOST": "https://adb-test.cloud.databricks.com",
                "DATABRICKS_WAREHOUSE_ID": "wh-obo",
                "DATABRICKS_TOKEN": "dapi-sp-should-never-be-used",
            },
            clear=True,
        ):
            with patch.object(db, "Config") as mock_cfg, patch.object(
                db.sql, "connect", side_effect=failing_connect
            ):
                with self.assertRaises(FakeInvalidTokenError):
                    db.run_query(
                        "SELECT * FROM workspace.gold.gold_portfolio_kpis",
                        access_token="expired-oauth-tok",
                        require_obo=True,
                    )

                res = pv.load_portfolio_kpis_dataset(
                    "scope-expired", _access_token="expired-oauth-tok"
                )

        mock_cfg.assert_not_called()
        self.assertEqual(len(connect_calls), 2)
        for call_kwargs in connect_calls:
            self.assertEqual(call_kwargs["access_token"], "expired-oauth-tok")
            self.assertNotIn("credentials_provider", call_kwargs)
        self.assertTrue(res["df"].empty)
        self.assertTrue(res["permission_denied"])
        self.assertIn("HTTP 401", res["error"])

        events = monitoring.get_recent_events()
        self.assertTrue(any("auth=obo" in ev["detail"] and "http=401" in ev["detail"] for ev in events))

    def test_valid_obo_token_loads_dataset_and_cache_keys_distinguish_users(self) -> None:
        id_a = auth.get_authenticated_user(
            headers={
                "x-forwarded-email": "alice@company.com",
                "x-forwarded-user": "u-alice",
                "x-forwarded-access-token": "tok-alice-1",
            },
            enrich_from_scim=False,
        )
        id_a_rotated = auth.get_authenticated_user(
            headers={
                "x-forwarded-email": "alice@company.com",
                "x-forwarded-user": "u-alice",
                "x-forwarded-access-token": "tok-alice-2",
            },
            enrich_from_scim=False,
        )
        id_b = auth.get_authenticated_user(
            headers={
                "x-forwarded-email": "bob@company.com",
                "x-forwarded-user": "u-bob",
                "x-forwarded-access-token": "tok-bob-1",
            },
            enrich_from_scim=False,
        )
        self.assertEqual(len({id_a.cache_key, id_a_rotated.cache_key, id_b.cache_key}), 3)

        with self.assertRaises(ValueError):
            pv.load_portfolio_kpis_dataset("", _access_token="tok-alice-1")

        captured_tokens = []

        class FakeCursor:
            def __init__(self) -> None:
                self.sql_str = ""
                self.description = []

            def execute(self, q):
                self.sql_str = q
                if "DESCRIBE" in q:
                    self.description = [("version",), ("timestamp",), ("operation",)]
                else:
                    self.description = [
                        ("month_year",),
                        ("total_properties",),
                        ("total_occupied_days",),
                        ("total_service_days",),
                        ("total_rental_revenue",),
                        ("total_noi",),
                    ]

            def fetchall(self):
                if "DESCRIBE" in self.sql_str:
                    return [(3, "2026-12-01 00:00:00", "WRITE")]
                return [("2026-09", 300, 8295, 9000, 595612.0, 423144.0)]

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

        def fake_connect(**kwargs):
            captured_tokens.append(kwargs.get("access_token"))
            return FakeConn()

        with patch.dict(
            os.environ,
            {
                "DATABRICKS_HOST": "https://adb-test.cloud.databricks.com",
                "DATABRICKS_WAREHOUSE_ID": "wh-obo",
            },
            clear=True,
        ):
            with patch.object(db, "Config") as mock_cfg, patch.object(
                db.sql, "connect", side_effect=fake_connect
            ):
                res = pv.load_portfolio_kpis_dataset(
                    id_a.cache_key, _access_token=id_a.access_token
                )

        mock_cfg.assert_not_called()
        self.assertIsNone(res["error"])
        self.assertEqual(len(res["df"]), 1)
        # Connection reuse: two queries with the same OBO token open exactly
        # one SQL connection; a rotated or different token would open another.
        self.assertEqual(captured_tokens, ["tok-alice-1"])

    def test_untrusted_active_persona_is_blocked_from_dispatching(self) -> None:
        exec_persona = authz.PERSONA_BY_KEY["portfolio_exec"]
        capex_persona = authz.PERSONA_BY_KEY["maintenance_capex"]
        forged_ctx = authz.AuthorizationContext(
            identity=auth.UserIdentity(
                user_id="u-exec",
                email="exec@company.com",
                display_name="Exec User",
                initials="EU",
                access_token="obo-exec",
                auth_source="databricks_obo",
                is_authenticated=True,
                cache_key="scope-exec",
            ),
            authorized_groups=(exec_persona.group_name,),
            authorized_personas=(exec_persona,),
            active_persona=capex_persona,
            allowed_pages=frozenset(exec_persona.allowed_pages),
            allowed_tables=frozenset(exec_persona.tables),
            allowed_agents=frozenset(exec_persona.allowed_agents),
            resolution_method="sql_is_account_group_member",
        )
        with patch.object(pv, "query_table") as mock_q:
            pv.render_persona_dashboard(forged_ctx)
            mock_q.assert_not_called()

    def test_partial_table_permission_failure_does_not_crash_persona_views(self) -> None:
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()
        partial_deny_cases = [
            ("portfolio_exec", "workspace.gold.gold_market_monthly"),
            ("market_ops", "workspace.gold.gold_property_monthly"),
            ("asset_manager", "workspace.gold.gold_property_monthly"),
            ("maintenance_capex", "workspace.gold.gold_capex_summary"),
            ("maintenance_capex", "workspace.gold.gold_maintenance_summary"),
        ]
        for persona_key, denied_table in partial_deny_cases:
            persona = authz.PERSONA_BY_KEY[persona_key]
            ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona(
                persona_key, token=f"obo-{persona_key}"
            )

            def fake_partial_query(table_name, limit=10, columns=None, access_token=None, require_obo=False):
                self.assertTrue(require_obo)
                self.assertEqual(access_token, f"obo-{persona_key}")
                if table_name == denied_table:
                    raise RuntimeError(f"PERMISSION_DENIED: missing SELECT on {denied_table}")
                return samples[table_name].copy()

            st_stub.captured_markdown.clear()
            with patch.object(pv, "query_table", side_effect=fake_partial_query):
                with patch.object(
                    pv,
                    "get_table_freshness",
                    return_value={"status": "available", "version": 2, "timestamp": "2026-12-01 00:00 UTC"},
                ):
                    pv.render_persona_dashboard(ctx)

            joined = "\n".join(st_stub.captured_markdown)
            self.assertIn("YOUR METRICS", joined)
            self.assertIn("Unity Catalog Permission Pending", joined)
            self.assertIn(html.escape(persona.display_name), joined)


class TestStep2PersonaDecisionBuilders(unittest.TestCase):
    """Validate pure in-memory persona decision queue builders, thresholds, schemas, and isolation."""

    REQUIRED_KEYS = {
        "id",
        "title",
        "short_sub",
        "owner",
        "badge_1",
        "badge_2",
        "tone",
        "summary",
        "impact",
        "threshold",
        "guardrail",
        "genie_prompt",
        "page_path",
        "page_label",
        "df",
        "is_actionable",
    }

    TABLE_COLUMNS = {
        "gold_portfolio_kpis": set(pv.PORTFOLIO_KPI_COLS) | {"occupancy_pct", "noi_margin_pct"},
        "gold_market_monthly": set(pv.MARKET_MONTHLY_COLS)
        | {"occupancy_pct", "opex_ratio_pct", "expense_ratio_pct", "noi_margin_pct", "attention_driver"},
        "gold_property_performance": set(pv.PROPERTY_PERF_COLS),
        "gold_property_monthly": set(pv.PROPERTY_MONTHLY_COLS),
        "gold_maintenance_summary": set(pv.MAINTENANCE_COLS) | {"active_backlog"},
        "gold_capex_summary": set(pv.CAPEX_COLS),
    }

    def _assert_item_contract(self, item: dict, persona_key: str, allowed_table_keys: set) -> None:
        self.assertEqual(set(item.keys()), self.REQUIRED_KEYS)
        allowed_pages = set(authz.PERSONA_BY_KEY[persona_key].allowed_pages)
        if item["page_path"] is not None:
            self.assertIn(item["page_path"], allowed_pages)
        self.assertIsInstance(item["df"], pd.DataFrame)
        allowed_cols = set()
        for tkey in allowed_table_keys:
            allowed_cols |= self.TABLE_COLUMNS[tkey]
        self.assertTrue(
            set(item["df"].columns).issubset(allowed_cols),
            f"Unexpected supporting columns {set(item['df'].columns) - allowed_cols} for {persona_key}:{item['id']}",
        )

    def test_builders_are_pure_and_never_touch_database(self) -> None:
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()
        port_df = samples["workspace.gold.gold_portfolio_kpis"]
        mkt_df = samples["workspace.gold.gold_market_monthly"]
        perf_df = samples["workspace.gold.gold_property_performance"]
        pm_df = samples["workspace.gold.gold_property_monthly"]
        maint_df = samples["workspace.gold.gold_maintenance_summary"]
        capex_df = samples["workspace.gold.gold_capex_summary"]

        with patch.object(db, "run_query") as m_run, patch.object(
            db, "query_table"
        ) as m_qt, patch.object(db, "get_connection") as m_conn:
            exec_items = pv.build_portfolio_exec_decisions(port_df, mkt_df)
            mkt_items = pv.build_market_ops_decisions(mkt_df, pm_df)
            asset_items = pv.build_asset_manager_decisions(perf_df, pm_df)
            maint_items = pv.build_maint_capex_decisions(maint_df, capex_df)
            m_run.assert_not_called()
            m_qt.assert_not_called()
            m_conn.assert_not_called()

        for it in exec_items:
            self._assert_item_contract(it, "portfolio_exec", {"gold_portfolio_kpis", "gold_market_monthly"})
        for it in mkt_items:
            self._assert_item_contract(it, "market_ops", {"gold_market_monthly", "gold_property_monthly"})
        for it in asset_items:
            self._assert_item_contract(it, "asset_manager", {"gold_property_performance", "gold_property_monthly"})
        for it in maint_items:
            self._assert_item_contract(it, "maintenance_capex", {"gold_maintenance_summary", "gold_capex_summary"})

    def test_portfolio_exec_thresholds_and_calculations(self) -> None:
        # Portfolio latest NOI dipped MoM and margin is 60% (< 70%)
        port_df = pd.DataFrame(
            [
                {
                    "month_year": "2026-08",
                    "total_properties": 100,
                    "total_occupied_days": 2800,
                    "total_service_days": 3000,
                    "total_rental_revenue": 100000.0,
                    "total_noi": 75000.0,
                },
                {
                    "month_year": "2026-09",
                    "total_properties": 100,
                    "total_occupied_days": 2700,
                    "total_service_days": 3000,
                    "total_rental_revenue": 100000.0,
                    "total_noi": 60000.0,
                },
            ]
        )
        mkt_df = pd.DataFrame(
            [
                {
                    "month": "2026-09-01",
                    "market_name": "Atlanta",
                    "region": "South",
                    "property_count": 50,
                    "total_occupied_days": 1440,
                    "total_service_days": 1500,
                    "total_rental_revenue": 60000.0,
                    "total_opex": 12000.0,
                    "total_noi": 48000.0,
                    "net_operating_revenue": 60000.0,
                },
                {
                    "month": "2026-09-01",
                    "market_name": "Dallas",
                    "region": "South",
                    "property_count": 50,
                    "total_occupied_days": 1200,
                    "total_service_days": 1500,
                    "total_rental_revenue": 40000.0,
                    "total_opex": 24000.0,
                    "total_noi": 16000.0,
                    "net_operating_revenue": 40000.0,
                },
            ]
        )
        items = pv.build_portfolio_exec_decisions(port_df, mkt_df)
        by_id = {it["id"]: it for it in items}
        self.assertEqual(set(by_id.keys()), {"mkt_attention", "port_margin_watch", "mkt_opex_pressure"})
        self.assertEqual(by_id["port_margin_watch"]["badge_1"], "Gold Triggered")
        self.assertIn("60.0%", by_id["port_margin_watch"]["title"])
        self.assertEqual(by_id["mkt_attention"]["df"]["market_name"].tolist(), ["Dallas"])
        self.assertEqual(by_id["mkt_opex_pressure"]["df"]["market_name"].tolist(), ["Dallas"])
        self.assertNotIn("CapEx", str(by_id))

    def test_market_ops_thresholds_p90_and_page_restriction(self) -> None:
        mkt_df = TestStage2PersonaViewsAndEnforcement()._sample_tables()["workspace.gold.gold_market_monthly"]
        pm_df = pd.DataFrame(
            [
                {
                    "property_id": f"P-{i}",
                    "market_name": "Atlanta",
                    "property_type": "Single Family",
                    "month": "2026-09-01",
                    "month_year": "2026-09",
                    "rental_revenue": 3000.0,
                    "total_opex": 600.0 + i * 100.0,
                    "noi": 2400.0 - i * 100.0,
                    "occupancy_rate_pct": 92.0,
                    "operating_expense_ratio_pct": round((600.0 + i * 100.0) / 3000.0 * 100.0, 2),
                }
                for i in range(9)
            ]
            + [
                {
                    "property_id": "P-DRAG",
                    "market_name": "Phoenix",
                    "property_type": "Townhome",
                    "month": "2026-09-01",
                    "month_year": "2026-09",
                    "rental_revenue": 2000.0,
                    "total_opex": 2100.0,
                    "noi": -100.0,
                    "occupancy_rate_pct": 78.0,
                    "operating_expense_ratio_pct": 105.0,
                }
            ]
        )
        items = pv.build_market_ops_decisions(mkt_df, pm_df, period_label="September 2026", scope_label="All Markets")
        by_id = {it["id"]: it for it in items}
        self.assertEqual(set(by_id.keys()), {"mkt_ops_underperform", "mkt_prop_drag", "mkt_prop_opex_p90"})
        self.assertEqual(by_id["mkt_prop_drag"]["df"]["property_id"].tolist(), ["P-DRAG"])
        # P90 across [20.0, 23.33, ..., 46.67, 105.0] strictly includes top outlier P-DRAG
        self.assertIn("P-DRAG", by_id["mkt_prop_opex_p90"]["df"]["property_id"].tolist())
        # Market Ops must NEVER get link to Property Intelligence
        for it in items:
            self.assertNotEqual(it["page_path"], "pages/02_Property_Intelligence.py")
            self._assert_item_contract(it, "market_ops", {"gold_market_monthly", "gold_property_monthly"})

    def test_asset_manager_occupancy_noi_and_monthly_variance(self) -> None:
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()
        perf_df = samples["workspace.gold.gold_property_performance"]
        pm_df = samples["workspace.gold.gold_property_monthly"]
        items = pv.build_asset_manager_decisions(perf_df, pm_df)
        by_id = {it["id"]: it for it in items}
        self.assertEqual(set(by_id.keys()), {"asset_low_occ", "asset_low_noi", "asset_monthly_var"})
        self.assertEqual(by_id["asset_low_occ"]["df"]["property_id"].tolist(), ["PROP-002"])
        self.assertEqual(by_id["asset_low_noi"]["df"]["property_id"].tolist(), ["PROP-002"])
        self.assertEqual(by_id["asset_low_noi"]["badge_1"], "Gold Triggered")
        self.assertIn("PROP-002", by_id["asset_monthly_var"]["df"]["property_id"].tolist())

        # Healthy positive NOI assets produce watchlist (Within Policy), not false negative-NOI alert
        healthy_perf = perf_df[perf_df["property_id"] == "PROP-001"].copy()
        healthy_items = pv.build_asset_manager_decisions(healthy_perf, pd.DataFrame())
        self.assertEqual(len(healthy_items), 1)
        self.assertEqual(healthy_items[0]["id"], "asset_low_noi")
        self.assertEqual(healthy_items[0]["badge_1"], "Watchlist")
        self.assertEqual(healthy_items[0]["badge_2"], "Within Policy")
        self.assertFalse(healthy_items[0]["is_actionable"])
        self.assertEqual(pv.count_actionable_decisions(healthy_items), 0)

    def test_maint_capex_sla_p90_backlog_and_capex_separation(self) -> None:
        maint_df = pd.DataFrame(
            [
                {
                    "property_id": f"M-{i}",
                    "market_name": "Atlanta",
                    "total_work_orders": 4,
                    "total_maintenance_cost": 1000.0 + i * 200.0,
                    "avg_work_order_cost": 250.0,
                    "avg_completion_days": 4.0,
                    "open_work_orders": 0,
                    "in_progress_work_orders": 0,
                    "completed_work_orders": 4,
                }
                for i in range(9)
            ]
            + [
                {
                    "property_id": "M-HOT",
                    "market_name": "Dallas",
                    "total_work_orders": 12,
                    "total_maintenance_cost": 9500.0,
                    "avg_work_order_cost": 791.67,
                    "avg_completion_days": 11.5,
                    "open_work_orders": 3,
                    "in_progress_work_orders": 2,
                    "completed_work_orders": 7,
                }
            ]
        )
        capex_df = pd.DataFrame(
            [
                {
                    "property_id": "M-0",
                    "market_name": "Atlanta",
                    "capex_month": "2026-09",
                    "category": "HVAC",
                    "investment_count": 1,
                    "total_capex_amount": 5000.0,
                    "avg_capex_amount": 5000.0,
                },
                {
                    "property_id": "M-HOT",
                    "market_name": "Dallas",
                    "capex_month": "2026-09",
                    "category": "Roofing",
                    "investment_count": 2,
                    "total_capex_amount": 45000.0,
                    "avg_capex_amount": 22500.0,
                },
            ]
        )
        items = pv.build_maint_capex_decisions(maint_df, capex_df)
        by_id = {it["id"]: it for it in items}
        self.assertEqual(set(by_id.keys()), {"maint_p90_cost", "maint_backlog_sla", "capex_p90_alloc"})
        self.assertEqual(by_id["maint_p90_cost"]["df"]["property_id"].tolist(), ["M-HOT"])
        self.assertEqual(by_id["maint_backlog_sla"]["df"]["property_id"].tolist(), ["M-HOT"])
        self.assertIn("5 active", by_id["maint_backlog_sla"]["title"])
        self.assertIn("1 assets above 7d SLA", by_id["maint_backlog_sla"]["short_sub"])
        # Verify CapEx is isolated from Maint spend
        self.assertIn("$9,500 maint spend", by_id["maint_p90_cost"]["impact"])
        self.assertIn("$45,000 capitalized", by_id["capex_p90_alloc"]["impact"])
        self.assertNotIn("total_capex_amount", by_id["maint_p90_cost"]["df"].columns)
        self.assertNotIn("total_maintenance_cost", by_id["capex_p90_alloc"]["df"].columns)

    def test_empty_null_invalid_and_missing_column_safety(self) -> None:
        # Empty / None DataFrames produce 0 items and never fabricate metrics
        self.assertEqual(pv.build_portfolio_exec_decisions(None, pd.DataFrame()), [])
        self.assertEqual(pv.build_market_ops_decisions(pd.DataFrame(), None), [])
        self.assertEqual(pv.build_asset_manager_decisions(None, pd.DataFrame()), [])
        self.assertEqual(pv.build_maint_capex_decisions(pd.DataFrame(), None), [])

        # Missing/null/invalid NOI or occupancy must NEVER coerce to 0.0 and fire false alerts
        bad_asset_df = pd.DataFrame(
            [
                {
                    "property_id": "PROP-NULL",
                    "market_name": None,
                    "property_type": "Single Family",
                    "overall_occupancy_pct": None,
                    "total_rental_revenue": "not-a-number",
                    "total_noi": "bad-value",
                    "operating_expense_ratio_pct": None,
                }
            ]
        )
        self.assertEqual(pv.build_asset_manager_decisions(bad_asset_df, pd.DataFrame()), [])

        # Missing columns degrade safely without exceptions
        incomplete_maint = pd.DataFrame([{"property_id": "P-1", "market_name": "Atlanta"}])
        incomplete_capex = pd.DataFrame([{"property_id": "P-1"}])
        self.assertEqual(pv.build_maint_capex_decisions(incomplete_maint, incomplete_capex), [])

        # Custom narrow allowed_pages prevents restricted links
        restricted_items = pv.build_asset_manager_decisions(
            TestStage2PersonaViewsAndEnforcement()._sample_tables()["workspace.gold.gold_property_performance"],
            allowed_pages={"pages/07_AI_Business_Assistant.py"},
        )
        for it in restricted_items:
            self.assertEqual(it["page_path"], "pages/07_AI_Business_Assistant.py")


class TestStep3DecisionInspectionUI(unittest.TestCase):
    """Validate interactive Deep Decision Inspection drawer, Genie handoff, session isolation, and tiles."""

    def setUp(self) -> None:
        st_stub.session_state.clear()
        st_stub.captured_markdown.clear()
        st_stub.captured_links.clear()

    def test_drawer_renders_queues_tiles_and_matching_dataframe(self) -> None:
        ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona("asset_manager")
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()
        items = pv.build_asset_manager_decisions(
            samples["workspace.gold.gold_property_performance"],
            samples["workspace.gold.gold_property_monthly"],
        )
        self.assertGreaterEqual(len(items), 2)

        button_calls = []
        captured_dfs = []

        def fake_button(label, key=None, **kwargs):
            button_calls.append((label, key))
            # Select second queue item (idx=1)
            return key == f"decision_select_{ctx.active_persona.key}_1"

        with patch.object(pv.st, "button", side_effect=fake_button), patch.object(
            pv.st, "rerun"
        ) as mock_rerun, patch.object(
            pv.st, "dataframe", side_effect=lambda df, **kw: captured_dfs.append(df)
        ):
            pv.render_decision_inspection_drawer(ctx, items)
            mock_rerun.assert_called_once()

        # Rerun now reflects selected_decision_idx_asset_manager == 1
        self.assertEqual(st_stub.session_state["selected_decision_idx_asset_manager"], 1)
        st_stub.captured_markdown.clear()
        st_stub.captured_links.clear()
        captured_dfs.clear()
        button_calls.clear()

        with patch.object(
            pv.st, "button", side_effect=lambda lbl, key=None, **kw: bool(button_calls.append((lbl, key)) and False)
        ), patch.object(
            pv.st, "dataframe", side_effect=lambda df, **kw: captured_dfs.append(df)
        ):
            pv.render_decision_inspection_drawer(ctx, items)

        joined_html = "\n".join(st_stub.captured_markdown)
        self.assertIn("GOLD QUEUES", joined_html)
        self.assertIn("Calculated Impact", joined_html)
        self.assertIn("Gold Threshold", joined_html)
        self.assertIn("Policy Guardrail", joined_html)
        self.assertIn(html.escape(items[1]["impact"]), joined_html)
        self.assertIn(html.escape(items[1]["threshold"]), joined_html)
        self.assertIn(html.escape(items[1]["guardrail"]), joined_html)
        self.assertIn(("Inspecting", "decision_select_asset_manager_1"), button_calls)
        self.assertIn(("Ask Genie for Brief", "decision_ask_genie_asset_manager"), button_calls)
        self.assertEqual(len(captured_dfs), 1)
        pd.testing.assert_frame_equal(captured_dfs[0], items[1]["df"])
        self.assertEqual(st_stub.captured_links, [items[1]["page_path"]])

    def test_restricted_page_links_blocked_and_widget_keys_isolated_between_personas(self) -> None:
        mkt_ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona("market_ops")
        exec_ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona("portfolio_exec")
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()

        mkt_items = pv.build_market_ops_decisions(
            samples["workspace.gold.gold_market_monthly"],
            samples["workspace.gold.gold_property_monthly"],
        )
        exec_items = pv.build_portfolio_exec_decisions(
            samples["workspace.gold.gold_portfolio_kpis"],
            samples["workspace.gold.gold_market_monthly"],
        )
        # Simulate tampered restricted page_path on Market Ops item
        tampered_mkt_items = [dict(mkt_items[0], page_path="pages/05_Investment_CapEx.py")]

        with patch.object(pv.st, "button", return_value=False), patch.object(pv.st, "dataframe"):
            pv.render_decision_inspection_drawer(mkt_ctx, tampered_mkt_items)
        self.assertEqual(st_stub.captured_links, [])

        # Simulate queue index=1 selected for Portfolio Exec; Market Ops keeps its own index=0
        st_stub.session_state["selected_decision_idx_portfolio_exec"] = 1
        seen_keys = []
        with patch.object(
            pv.st,
            "button",
            side_effect=lambda lbl, key=None, **kw: bool(seen_keys.append(key) and False),
        ), patch.object(pv.st, "dataframe"):
            pv.render_decision_inspection_drawer(mkt_ctx, mkt_items)
            pv.render_decision_inspection_drawer(exec_ctx, exec_items)

        self.assertEqual(st_stub.session_state["selected_decision_idx_market_ops"], 0)
        self.assertEqual(st_stub.session_state["selected_decision_idx_portfolio_exec"], 1)
        self.assertIn("decision_ask_genie_market_ops", seen_keys)
        self.assertIn("decision_ask_genie_portfolio_exec", seen_keys)

    def test_ask_genie_for_brief_sets_pending_state_without_new_genie_client(self) -> None:
        ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona("maintenance_capex")
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()
        items = pv.build_maint_capex_decisions(
            samples["workspace.gold.gold_maintenance_summary"],
            samples["workspace.gold.gold_capex_summary"],
        )

        with patch.object(
            pv.st,
            "button",
            side_effect=lambda lbl, key=None, **kw: key == "decision_ask_genie_maintenance_capex",
        ), patch.object(pv.st, "rerun") as mock_rerun, patch.object(
            pv.st, "dataframe"
        ), patch.object(
            genie, "ask_genie"
        ) as mock_ask, patch.object(
            genie, "WorkspaceClient"
        ) as mock_wc:
            pv.render_decision_inspection_drawer(ctx, items)
            mock_rerun.assert_called_once()
            mock_ask.assert_not_called()
            mock_wc.assert_not_called()

        self.assertEqual(
            st_stub.session_state["genie_home_pending"], items[0]["genie_prompt"]
        )

    def test_actionable_count_excludes_watchlists_while_keeping_inspectable(self) -> None:
        ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona("portfolio_exec")
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()
        items = pv.build_portfolio_exec_decisions(
            samples["workspace.gold.gold_portfolio_kpis"],
            samples["workspace.gold.gold_market_monthly"],
        )
        # Sample portfolio_df has growing NOI (410k -> 423k) and >70% margin (71.0%), so port_margin_watch is watchlist
        watchlist_items = [it for it in items if not it["is_actionable"]]
        actionable_items = [it for it in items if it["is_actionable"]]
        self.assertEqual(len(watchlist_items), 1)
        self.assertEqual(watchlist_items[0]["id"], "port_margin_watch")
        self.assertEqual(pv.count_actionable_decisions(items), len(actionable_items))

        # Watchlist remains inspectable in drawer
        with patch.object(pv.st, "button", return_value=False), patch.object(pv.st, "dataframe"):
            pv.render_decision_inspection_drawer(ctx, watchlist_items)
        joined_html = "\n".join(st_stub.captured_markdown)
        self.assertIn(watchlist_items[0]["title"], joined_html)

    def test_platform_tiles_use_persona_authorized_metadata_only(self) -> None:
        mkt_ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona("market_ops")
        dataset_rows = [
            (
                "Market Monthly",
                {
                    "table_name": "workspace.gold.gold_market_monthly",
                    "df": pd.DataFrame([{"a": 1}]),
                    "freshness": {"status": "available", "version": 7, "timestamp": "2026-12-01"},
                    "error": None,
                    "permission_denied": False,
                },
            ),
            (
                "Property Monthly",
                {
                    "table_name": "workspace.gold.gold_property_monthly",
                    "df": pd.DataFrame([{"a": 2}]),
                    "freshness": {"status": "available", "version": 5, "timestamp": "2026-12-01"},
                    "error": None,
                    "permission_denied": False,
                },
            ),
        ]

        with patch.dict(os.environ, {"GENIE_SPACE_ID": "space-abc"}, clear=True), patch.object(
            db, "run_query"
        ) as m_run, patch.object(genie, "WorkspaceClient") as m_wc:
            pv.render_persona_platform_tiles(
                mkt_ctx, dataset_rows=dataset_rows, period_label="2026-09"
            )
            m_run.assert_not_called()
            m_wc.assert_not_called()

        joined_html = "\n".join(st_stub.captured_markdown)
        self.assertIn("Gold Layer Sync", joined_html)
        self.assertIn("v7", joined_html)
        self.assertIn("2 authorized Gold tables", joined_html)
        self.assertIn("1 authorized Gold analyst", joined_html)
        self.assertIn("2/2 Live", joined_html)
        self.assertNotIn("across 6 Unity Catalog tables", joined_html)
        self.assertNotIn("4 traceable Gold analysts", joined_html)
        self.assertEqual(
            set(st_stub.captured_links),
            {"pages/08_Data_Platform_Health.py", "pages/07_AI_Business_Assistant.py"},
        )

    def test_empty_decisions_and_unauthorized_context_render_safely(self) -> None:
        ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona("portfolio_exec")
        with patch.object(pv.st, "button", return_value=False):
            pv.render_decision_inspection_drawer(ctx, [])
        joined_html = "\n".join(st_stub.captured_markdown)
        self.assertIn("No Decision Inspection Queues Active", joined_html)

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
        st_stub.captured_markdown.clear()
        pv.render_decision_inspection_drawer(unauth_ctx, [{"title": "Should Not Render"}])
        pv.render_persona_platform_tiles(unauth_ctx, [], period_label="2026-09")
        self.assertEqual(st_stub.captured_markdown, [])


class TestStep4WiringAndEndToEndFlow(unittest.TestCase):
    """Validate wired hero decision count, inspection drawer, platform tiles, Genie flow, and isolation."""

    def setUp(self) -> None:
        st_stub.session_state.clear()
        st_stub.captured_markdown.clear()
        st_stub.captured_links.clear()
        if hasattr(st_stub, "context"):
            delattr(st_stub, "context")

    def test_main_wires_only_matching_builder_single_table_load_and_non_duplicate_brief(self) -> None:
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()
        builder_names = {
            "portfolio_exec": "build_portfolio_exec_decisions",
            "market_ops": "build_market_ops_decisions",
            "asset_manager": "build_asset_manager_decisions",
            "maintenance_capex": "build_maint_capex_decisions",
        }

        for persona_key, expected_builder in builder_names.items():
            ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona(
                persona_key, token=f"obo-{persona_key}"
            )
            queried_tables = []

            def fake_query(table_name, limit=10, columns=None, access_token=None, require_obo=False):
                self.assertTrue(require_obo)
                self.assertIn(table_name, ctx.allowed_tables)
                queried_tables.append(table_name)
                return samples[table_name].copy()

            builder_calls = {name: 0 for name in builder_names.values()}

            def make_spy(bname, orig_fn):
                def _spy(*args, **kwargs):
                    builder_calls[bname] += 1
                    return orig_fn(*args, **kwargs)
                return _spy

            st_stub.session_state.clear()
            st_stub.captured_markdown.clear()
            st_stub.captured_links.clear()

            with patch.object(app_mod, "resolve_authorization", return_value=ctx), patch.object(
                pv, "query_table", side_effect=fake_query
            ), patch.object(
                pv,
                "get_table_freshness",
                return_value={"status": "available", "version": 4, "timestamp": "2026-12-01"},
            ), patch.object(
                pv, "build_portfolio_exec_decisions", side_effect=make_spy("build_portfolio_exec_decisions", pv.build_portfolio_exec_decisions)
            ), patch.object(
                pv, "build_market_ops_decisions", side_effect=make_spy("build_market_ops_decisions", pv.build_market_ops_decisions)
            ), patch.object(
                pv, "build_asset_manager_decisions", side_effect=make_spy("build_asset_manager_decisions", pv.build_asset_manager_decisions)
            ), patch.object(
                pv, "build_maint_capex_decisions", side_effect=make_spy("build_maint_capex_decisions", pv.build_maint_capex_decisions)
            ), patch.object(
                pv.st, "dataframe"
            ), patch.object(
                genie, "WorkspaceClient"
            ) as mock_wc:
                app_mod.main()
                mock_wc.assert_not_called()

            # Each Home table loaded at most once across Hero + Dashboard + Tiles and is authorized
            expected_home_tables = (
                [
                    "workspace.gold.gold_market_monthly",
                    "workspace.gold.gold_portfolio_kpis",
                ]
                if persona_key == "portfolio_exec"
                else sorted(ctx.allowed_tables)
            )
            self.assertEqual(sorted(queried_tables), expected_home_tables)
            self.assertTrue(set(queried_tables).issubset(set(ctx.allowed_tables)))
            for bname, cnt in builder_calls.items():
                if bname == expected_builder:
                    self.assertEqual(cnt, 1, f"{persona_key} should call {expected_builder} once")
                else:
                    self.assertEqual(cnt, 0, f"{persona_key} must not call {bname}")

            # Every rendered link belongs strictly to ctx.allowed_pages
            self.assertTrue(set(st_stub.captured_links).issubset(set(ctx.allowed_pages)))

            # Decision Brief appears once (3 brief cards, not duplicated) + Inspection & Tiles present
            joined_html = "\n".join(st_stub.captured_markdown)
            self.assertEqual(joined_html.count('class="ai-decision-card '), 3)
            self.assertIn("GOLD QUEUES", joined_html)
            self.assertIn("Gold Layer Sync", joined_html)
            self.assertIn("Genie & Specialist Agents", joined_html)
            self.assertIn("Data & Platform Health", joined_html)

    def test_hero_decision_count_matches_actionable_decisions_and_excludes_watchlists(self) -> None:
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()
        # Scenario 1: Portfolio Exec with 2 actionable market decisions + 1 Within Policy watchlist
        exec_ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona("portfolio_exec")
        st_stub.captured_markdown.clear()
        with patch.object(app_mod, "resolve_authorization", return_value=exec_ctx), patch.object(
            pv, "query_table", side_effect=lambda tbl, **kw: samples[tbl].copy()
        ), patch.object(
            pv, "get_table_freshness", return_value={"status": "available", "version": 3}
        ), patch.object(
            pv.st, "dataframe"
        ):
            app_mod.main()

        joined = "\n".join(st_stub.captured_markdown)
        # Expect exact actionable count (2) in Hero, while watchlist ("Monitor portfolio NOI margin") stays in drawer
        self.assertIn("2 decisions need you today", joined)
        self.assertIn("Monitor portfolio NOI margin trajectory", joined)

        # Scenario 2: Portfolio Exec with healthy portfolio only and empty market risks -> 0 actionable (watchlist remains inspectable)
        st_stub.session_state.clear()
        st_stub.captured_markdown.clear()
        healthy_mkt = samples["workspace.gold.gold_market_monthly"].iloc[[0]].copy()
        with patch.object(app_mod, "resolve_authorization", return_value=exec_ctx), patch.object(
            pv,
            "query_table",
            side_effect=lambda tbl, **kw: (
                healthy_mkt.copy()
                if tbl == "workspace.gold.gold_market_monthly"
                else samples[tbl].copy()
            ),
        ), patch.object(
            pv, "get_table_freshness", return_value={"status": "available", "version": 3}
        ), patch.object(
            pv.st, "dataframe"
        ):
            app_mod.main()

        joined_healthy = "\n".join(st_stub.captured_markdown)
        self.assertIn("Portfolio Executive metrics within baseline", joined_healthy)
        self.assertIn("Monitor portfolio NOI margin trajectory", joined_healthy)

    def test_genie_brief_handoff_consumed_by_existing_genie_bar_on_rerun(self) -> None:
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()
        maint_ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona("maintenance_capex")

        # Run 1: user clicks "Ask Genie for Brief" in Maintenance & CapEx drawer
        with patch.object(app_mod, "resolve_authorization", return_value=maint_ctx), patch.object(
            pv, "query_table", side_effect=lambda tbl, **kw: samples[tbl].copy()
        ), patch.object(
            pv, "get_table_freshness", return_value={"status": "available", "version": 1}
        ), patch.object(
            pv.st, "dataframe"
        ), patch.object(
            pv.st,
            "button",
            side_effect=lambda lbl, key=None, **kw: key == "decision_ask_genie_maintenance_capex",
        ), patch.object(
            pv.st, "rerun"
        ) as mock_rerun, patch.object(
            app_mod, "ask_genie"
        ) as mock_ask:
            app_mod.main()
            mock_rerun.assert_called_once()
            mock_ask.assert_not_called()

        pending_prompt = st_stub.session_state.get("genie_home_pending")
        self.assertTrue(bool(pending_prompt))

        # Run 2: existing render_genie_bar consumes genie_home_pending and invokes ask_genie once
        fake_resp = genie.GenieResponse(
            success=True,
            question=pending_prompt,
            conversation_id="conv-step4",
            text_answers=["Maintenance summary response."],
        )
        with patch.object(app_mod, "resolve_authorization", return_value=maint_ctx), patch.object(
            pv, "query_table", side_effect=lambda tbl, **kw: samples[tbl].copy()
        ), patch.object(
            pv, "get_table_freshness", return_value={"status": "available", "version": 1}
        ), patch.object(
            pv.st, "dataframe"
        ), patch.object(
            pv.st, "button", return_value=False
        ), patch.object(
            app_mod, "ask_genie", return_value=fake_resp
        ) as mock_ask2, patch.object(
            app_mod, "render_genie_response", return_value=None
        ) as mock_render_resp:
            app_mod.main()
            mock_ask2.assert_called_once_with(question=pending_prompt, conversation_id=None)
            mock_render_resp.assert_called_once()
        self.assertIsNone(st_stub.session_state.get("genie_home_pending"))
        self.assertEqual(st_stub.session_state.get("genie_conversation_id"), "conv-step4")

        # Switching authorized personas clears Genie conversation state cleanly
        p_exec = authz.PERSONA_BY_KEY["portfolio_exec"]
        p_mkt = authz.PERSONA_BY_KEY["market_ops"]
        multi_ctx = authz.AuthorizationContext(
            identity=maint_ctx.identity,
            authorized_groups=(p_exec.group_name, p_mkt.group_name),
            authorized_personas=(p_exec, p_mkt),
            active_persona=p_exec,
            allowed_pages=frozenset(p_exec.allowed_pages) | frozenset(p_mkt.allowed_pages),
            allowed_tables=frozenset(p_exec.tables) | frozenset(p_mkt.tables),
            allowed_agents=frozenset(p_exec.allowed_agents) | frozenset(p_mkt.allowed_agents),
            resolution_method="sql_is_account_group_member",
        )
        with patch.object(app_mod, "resolve_authorization", return_value=multi_ctx), patch.object(
            pv, "query_table", side_effect=lambda tbl, **kw: samples[tbl].copy()
        ), patch.object(
            pv, "get_table_freshness", return_value={"status": "available", "version": 1}
        ), patch.object(
            pv.st, "dataframe"
        ), patch.object(
            app_mod.st,
            "button",
            side_effect=lambda lbl, key=None, **kw: key == "persona_btn_market_ops",
        ), patch.object(
            app_mod.st, "rerun"
        ):
            app_mod.main()
        self.assertEqual(st_stub.session_state.get("ai_active_persona"), p_mkt.display_name)
        self.assertIsNone(st_stub.session_state.get("genie_last_response"))
        self.assertIsNone(st_stub.session_state.get("genie_conversation_id"))

    def test_unauthorized_context_blocked_across_state_prep_and_main(self) -> None:
        exec_persona = authz.PERSONA_BY_KEY["portfolio_exec"]
        maint_persona = authz.PERSONA_BY_KEY["maintenance_capex"]
        forged_ctx = authz.AuthorizationContext(
            identity=auth.UserIdentity(
                user_id="u-forged",
                email="exec@company.com",
                display_name="Exec",
                initials="EX",
                access_token="tok-exec",
                auth_source="databricks_obo",
                is_authenticated=True,
                cache_key="scope-forged",
            ),
            authorized_groups=(exec_persona.group_name,),
            authorized_personas=(exec_persona,),
            active_persona=maint_persona,
            allowed_pages=frozenset(exec_persona.allowed_pages),
            allowed_tables=frozenset(exec_persona.tables),
            allowed_agents=frozenset(exec_persona.allowed_agents),
            resolution_method="sql_is_account_group_member",
        )
        with patch.object(pv, "query_table") as mock_q:
            state = pv.prepare_persona_decision_state(forged_ctx)
            mock_q.assert_not_called()
        self.assertIsNone(state["actionable_count"])
        self.assertEqual(state["decision_items"], [])


class TestStep5BLegacyCleanupAndOBOHardening(unittest.TestCase):
    """Validate Step 5B dead code removal, Genie bar auth link guard, input reset, and OBO hardening."""

    def setUp(self) -> None:
        st_stub.session_state.clear()
        st_stub.captured_markdown.clear()
        st_stub.captured_links.clear()

    def test_unused_legacy_global_functions_removed_from_app(self) -> None:
        removed_symbols = (
            "load_dashboard_data",
            "compute_portfolio_summary",
            "build_decision_queues",
            "_build_decision_items",
            "PERSONA_CARDS",
            "_render_decision_orchestration_center",
            "render_performance_section",
            "render_insights_and_operations",
        )
        for sym in removed_symbols:
            self.assertFalse(hasattr(app_mod, sym), f"Legacy symbol still exists in app.py: {sym}")

    def test_genie_bar_full_assistant_link_enforces_allowed_pages(self) -> None:
        # Hidden when allowed_pages is None or omits 07_AI_Business_Assistant.py
        st_stub.captured_links.clear()
        app_mod.render_genie_bar(
            persona_key="market_ops",
            persona_title="Market Operations",
            allowed_pages=frozenset({"app.py", "pages/03_Market_Intelligence.py"}),
        )
        self.assertEqual(st_stub.captured_links, [])

        st_stub.captured_links.clear()
        app_mod.render_genie_bar(persona_key="market_ops", persona_title="Market Operations")
        self.assertEqual(st_stub.captured_links, [])

        # Visible when authorized
        app_mod.render_genie_bar(
            persona_key="market_ops",
            persona_title="Market Operations",
            allowed_pages=frozenset({"app.py", "pages/07_AI_Business_Assistant.py"}),
        )
        self.assertEqual(st_stub.captured_links, ["pages/07_AI_Business_Assistant.py"])

    def test_persona_switch_clears_unsent_genie_question_input(self) -> None:
        p_exec = authz.PERSONA_BY_KEY["portfolio_exec"]
        p_mkt = authz.PERSONA_BY_KEY["market_ops"]
        multi_ctx = authz.AuthorizationContext(
            identity=TestStage2PersonaViewsAndEnforcement()._ctx_for_persona("portfolio_exec").identity,
            authorized_groups=(p_exec.group_name, p_mkt.group_name),
            authorized_personas=(p_exec, p_mkt),
            active_persona=p_exec,
            allowed_pages=frozenset(p_exec.allowed_pages) | frozenset(p_mkt.allowed_pages),
            allowed_tables=frozenset(p_exec.tables) | frozenset(p_mkt.tables),
            allowed_agents=frozenset(p_exec.allowed_agents) | frozenset(p_mkt.allowed_agents),
            resolution_method="sql_is_account_group_member",
        )
        st_stub.session_state["genie_question_input"] = "Unsent Executive question"
        st_stub.session_state["genie_conversation_id"] = "conv-exec"
        st_stub.session_state["genie_last_response"] = "old"
        st_stub.session_state["genie_home_pending"] = "pending"

        with patch.object(
            app_mod.st,
            "button",
            side_effect=lambda lbl, key=None, **kw: key == "persona_btn_market_ops",
        ), patch.object(app_mod.st, "rerun") as mock_rerun:
            app_mod._render_authorized_hero_and_personas(multi_ctx, decision_count=1)
            mock_rerun.assert_called_once()

        self.assertEqual(st_stub.session_state.get("ai_active_persona"), p_mkt.display_name)
        self.assertIsNone(st_stub.session_state.get("genie_question_input"))
        self.assertIsNone(st_stub.session_state.get("genie_last_response"))
        self.assertIsNone(st_stub.session_state.get("genie_conversation_id"))
        self.assertIsNone(st_stub.session_state.get("genie_home_pending"))

    def test_agents_and_platform_health_enforce_require_obo_on_persona_paths(self) -> None:
        exec_ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona("portfolio_exec", token="obo-exec")

        # Missing OBO token under allowed_tables must fail closed without calling query_table
        with patch.object(agents, "query_table") as mock_q:
            res_missing = agents.run_agent_analysis(
                "market",
                "Compare NOI across markets",
                access_token=None,
                allowed_tables=exec_ctx.allowed_tables,
            )
            mock_q.assert_not_called()
        self.assertIn("OBO access token is required", res_missing.summary)

        # Valid OBO token enforces require_obo=True when calling agents.query_table
        captured_obo_flags = []
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()

        def fake_strict_agent_query(table_name, limit=10, columns=None, access_token=None, require_obo=False):
            captured_obo_flags.append((table_name, access_token, require_obo))
            return samples[table_name].copy()

        with patch.object(agents, "query_table", side_effect=fake_strict_agent_query):
            res_ok = agents.run_agent_analysis(
                "market",
                "Compare NOI across markets",
                access_token="obo-exec",
                allowed_tables=exec_ctx.allowed_tables,
            )
        self.assertEqual(
            captured_obo_flags,
            [("workspace.gold.gold_market_monthly", "obo-exec", True)],
        )
        self.assertIn("Evaluated 2 regional markets", res_ok.summary)
        self.assertIn("Atlanta", "\n".join(res_ok.findings))

        # Platform health inspect_platform_health enforces require_obo=True for authorized tables
        dp_mod = load_app_module("pages/08_Data_Platform_Health.py", "test_step5b_dp_mod")
        with patch.object(dp_mod, "get_table_row_count", return_value=12) as mock_cnt, patch.object(
            dp_mod, "get_table_freshness", return_value={"status": "available", "version": 2, "timestamp": "2026-12-01"}
        ) as mock_fresh:
            health_ok = dp_mod.inspect_platform_health(
                cache_scope_key=exec_ctx.identity.cache_key,
                allowed_tables=tuple(sorted(exec_ctx.allowed_tables)),
                _access_token="obo-exec",
            )
        self.assertEqual(len(health_ok["tables"]), len(exec_ctx.allowed_tables))
        for call_obj in mock_cnt.call_args_list:
            self.assertEqual(call_obj.kwargs.get("access_token"), "obo-exec")
            self.assertTrue(call_obj.kwargs.get("require_obo"))
        for call_obj in mock_fresh.call_args_list:
            self.assertEqual(call_obj.kwargs.get("access_token"), "obo-exec")
            self.assertTrue(call_obj.kwargs.get("require_obo"))

        # Missing OBO token in platform health with allowed_tables never falls back to SP (sql.connect not called)
        with patch.object(db, "Config") as mock_cfg, patch.object(db.sql, "connect") as mock_conn:
            health_missing = dp_mod.inspect_platform_health(
                cache_scope_key="no-token-scope",
                allowed_tables=tuple(sorted(exec_ctx.allowed_tables)),
                _access_token=None,
            )
            mock_cfg.assert_not_called()
            mock_conn.assert_not_called()
        self.assertTrue(all(t["status"] == "Degraded" and t["row_count"] == 0 for t in health_missing["tables"]))


class TestContextualApprovalWorkflow(unittest.TestCase):
    """Validate domain-scoped contextual approvals on Pages 05, 04, 02 and their absence on Home."""

    def setUp(self) -> None:
        st_stub.session_state.clear()
        st_stub.captured_markdown.clear()
        st_stub.captured_links.clear()
        approvals.approval_store.reset_backend_cache()
        monitoring._EVENT_BUFFER.clear() if hasattr(monitoring, "_EVENT_BUFFER") else None

    def _ctx_with_id(
        self,
        persona_key: str,
        user_id: str,
        email: str,
        display_name: str,
        cache_key: str,
        token: str = "tok-obo",
    ) -> authz.AuthorizationContext:
        persona = authz.PERSONA_BY_KEY[persona_key]
        return authz.AuthorizationContext(
            identity=auth.UserIdentity(
                user_id=user_id,
                email=email,
                display_name=display_name,
                initials="TU",
                access_token=token,
                auth_source="databricks_obo",
                is_authenticated=True,
                cache_key=cache_key,
            ),
            authorized_groups=(persona.group_name,),
            authorized_personas=(persona,),
            active_persona=persona,
            allowed_pages=frozenset(persona.allowed_pages),
            allowed_tables=frozenset(persona.tables),
            allowed_agents=frozenset(persona.allowed_agents),
            resolution_method="sql_is_account_group_member",
        )

    def test_home_decision_drawer_contains_no_generic_approval_controls(self) -> None:
        samples = TestStage2PersonaViewsAndEnforcement()._sample_tables()
        for persona_key, builder, t1, t2 in (
            (
                "portfolio_exec",
                pv.build_portfolio_exec_decisions,
                "workspace.gold.gold_portfolio_kpis",
                "workspace.gold.gold_market_monthly",
            ),
            (
                "market_ops",
                pv.build_market_ops_decisions,
                "workspace.gold.gold_market_monthly",
                "workspace.gold.gold_property_monthly",
            ),
        ):
            ctx = TestStage2PersonaViewsAndEnforcement()._ctx_for_persona(persona_key)
            items = builder(samples[t1], samples[t2], allowed_pages=ctx.allowed_pages)
            st_stub.captured_markdown.clear()
            with patch.object(pv.st, "button", return_value=False), patch.object(pv.st, "dataframe"):
                pv.render_decision_inspection_drawer(ctx, items)
            rendered = "\n".join(st_stub.captured_markdown)
            self.assertNotIn("Decision Approval", rendered)
            self.assertNotIn("ai-approval-header", rendered)
            self.assertFalse(hasattr(pv, "_render_decision_approval_controls"))

    def test_domain_qualification_rules_filter_out_routine_records(self) -> None:
        # CapEx: only >= $15,000 rows qualify
        capex_df = pd.DataFrame(
            [
                {
                    "property_id": "P-100",
                    "market_name": "Atlanta",
                    "category": "Paint",
                    "investment_count": 1,
                    "total_capex_amount": 4200.0,
                    "avg_capex_amount": 4200.0,
                    "capex_month": "2026-09",
                },
                {
                    "property_id": "P-1024",
                    "market_name": "Dallas",
                    "category": "HVAC Replacement",
                    "investment_count": 1,
                    "total_capex_amount": 18500.0,
                    "avg_capex_amount": 18500.0,
                    "capex_month": "2026-09",
                },
                {
                    "property_id": "P-2050",
                    "market_name": "Atlanta",
                    "category": "Roofing",
                    "investment_count": 2,
                    "total_capex_amount": 32000.0,
                    "avg_capex_amount": 16000.0,
                    "capex_month": "2026-09",
                },
            ]
        )
        capex_reqs = approvals.build_capex_approval_requests(capex_df)
        self.assertEqual([r["property_id"] for r in capex_reqs], ["P-2050", "P-1024"])
        self.assertEqual(capex_reqs[0]["secondary_metric_value"], "Critical")
        self.assertEqual(capex_reqs[1]["secondary_metric_value"], "High")

        # Maintenance: routine orders produce empty request list; outliers trigger authorization
        maint_routine = pd.DataFrame(
            [
                {
                    "property_id": "P-10",
                    "market_name": "Phoenix",
                    "total_work_orders": 5,
                    "open_work_orders": 1,
                    "in_progress_work_orders": 0,
                    "total_maintenance_cost": 1800.0,
                    "avg_work_order_cost": 360.0,
                    "avg_completion_days": 3.2,
                }
            ]
        )
        self.assertEqual(approvals.build_maintenance_approval_requests(maint_routine), [])

        maint_outlier = pd.DataFrame(
            [
                {
                    "property_id": "P-901",
                    "market_name": "Atlanta",
                    "total_work_orders": 14,
                    "open_work_orders": 4,
                    "in_progress_work_orders": 2,
                    "total_maintenance_cost": 29500.0,
                    "avg_work_order_cost": 2107.0,
                    "avg_completion_days": 12.5,
                }
            ]
        )
        maint_reqs = approvals.build_maintenance_approval_requests(maint_outlier)
        self.assertEqual(len(maint_reqs), 1)
        self.assertEqual(maint_reqs[0]["domain"], approvals.DOMAIN_MAINTENANCE)

        # Property Corrective Action: only low occupancy / negative NOI / high OpEx qualify
        prop_df = pd.DataFrame(
            [
                {
                    "property_id": "P-GOOD",
                    "market_name": "Denver",
                    "property_type": "Single Family",
                    "overall_occupancy_pct": 95.0,
                    "total_rental_revenue": 42000.0,
                    "total_noi": 28000.0,
                    "operating_expense_ratio_pct": 31.0,
                },
                {
                    "property_id": "P-WATCH",
                    "market_name": "Atlanta",
                    "property_type": "Townhouse",
                    "overall_occupancy_pct": 78.5,
                    "total_rental_revenue": 18000.0,
                    "total_noi": 6500.0,
                    "operating_expense_ratio_pct": 48.0,
                },
            ]
        )
        prop_reqs = approvals.build_corrective_action_requests(prop_df)
        self.assertEqual([r["property_id"] for r in prop_reqs], ["P-WATCH"])

    def test_contextual_workflow_transitions_comments_and_terminal_lock(self) -> None:
        exec_ctx = self._ctx_with_id(
            "portfolio_exec", "u-exec", "exec@company.com", "Alex Exec", "scope-exec-1", token="tok-exec-secret"
        )
        capex_req = {
            "id": "capex_P_1024_HVAC_2026_09",
            "domain": approvals.DOMAIN_CAPEX,
            "title": "CapEx Request — Property P-1024",
            "subtitle": "Dallas · HVAC Replacement · 2026-09",
            "property_id": "P-1024",
            "market_name": "Dallas",
            "primary_metric_label": "Requested amount",
            "primary_metric_value": "$18,500",
            "secondary_metric_label": "Business priority",
            "secondary_metric_value": "High",
            "amount": 18500.0,
            "priority": "High",
            "recommendation": "Replace aging HVAC system.",
            "supporting_evidence": ["Property performance and maintenance history."],
            "submitted_by_id": "gold_monitor",
        }

        # Reject and Request Changes require non-empty reviewer comments
        with self.assertRaises(ValueError):
            approvals.process_approval_action(
                exec_ctx, capex_req, "reject", comment="   ", page_path="pages/05_Investment_CapEx.py"
            )
        with self.assertRaises(ValueError):
            approvals.process_approval_action(
                exec_ctx, capex_req, "request_changes", comment="", page_path="pages/05_Investment_CapEx.py"
            )

        # Request Changes -> Resubmit -> Approve
        s1 = approvals.process_approval_action(
            exec_ctx,
            capex_req,
            "request_changes",
            comment="Attach 2 vendor HVAC quotes.",
            page_path="pages/05_Investment_CapEx.py",
        )
        self.assertEqual(s1["status"], approvals.STATUS_CHANGES_REQUESTED)

        s2 = approvals.process_approval_action(
            exec_ctx,
            capex_req,
            "resubmit",
            comment="Updated with 2 competitive bids.",
            page_path="pages/05_Investment_CapEx.py",
        )
        self.assertEqual(s2["status"], approvals.STATUS_PENDING)

        s3 = approvals.process_approval_action(
            exec_ctx,
            capex_req,
            "approve",
            comment="Approved within Q4 capital budget.",
            page_path="pages/05_Investment_CapEx.py",
        )
        self.assertEqual(s3["status"], approvals.STATUS_APPROVED)
        # history: request_created + request_changes + resubmit + approve
        self.assertEqual(len(s3["history"]), 4)

        # Duplicate / conflicting actions blocked once terminal state is reached
        with self.assertRaises(ValueError):
            approvals.process_approval_action(
                exec_ctx, capex_req, "approve", page_path="pages/05_Investment_CapEx.py"
            )
        with self.assertRaises(ValueError):
            approvals.process_approval_action(
                exec_ctx, capex_req, "reject", comment="Changed mind", page_path="pages/05_Investment_CapEx.py"
            )

        # Card UI renders screenshot-aligned light-SaaS sections
        st_stub.captured_markdown.clear()
        with patch.object(approvals.st, "button", return_value=False), patch.object(approvals.st, "dataframe"):
            approvals._render_approval_card(
                exec_ctx, capex_req, approvals.DOMAIN_CAPEX, "pages/05_Investment_CapEx.py"
            )
        card_html = "\n".join(st_stub.captured_markdown)
        self.assertIn("Requested amount", card_html)
        self.assertIn("$18,500", card_html)
        self.assertIn("Business priority", card_html)
        self.assertIn("Supporting evidence", card_html)
        self.assertIn("Reviewer comments", card_html)

        # Telemetry never exposes OBO tokens or PII email
        wf_events = [e for e in monitoring.get_recent_events() if e["category"] == "workflow_approval"]
        self.assertGreaterEqual(len(wf_events), 3)
        for ev in wf_events:
            self.assertNotIn("tok-exec-secret", str(ev))
            self.assertNotIn("exec@company.com", str(ev))

    def test_authority_limits_separation_of_duties_and_ai_guard(self) -> None:
        exec_ctx = self._ctx_with_id("portfolio_exec", "u-exec", "exec@company.com", "Exec", "scope-exec")
        maint_a = self._ctx_with_id("maintenance_capex", "u-ma", "ma@company.com", "Maint A", "scope-ma")
        maint_b = self._ctx_with_id("maintenance_capex", "u-mb", "mb@company.com", "Maint B", "scope-mb")
        mkt_ctx = self._ctx_with_id("market_ops", "u-mkt", "mkt@company.com", "Mkt", "scope-mkt")

        # 1. Significant CapEx >= $25,000 routes through a two-stage chain:
        #    operational review (maintenance_capex) then executive sign-off.
        #    The executive cannot act while the operational stage is open.
        big_capex = {
            "id": "capex_P_300_Roof",
            "domain": approvals.DOMAIN_CAPEX,
            "title": "CapEx Request — Property P-300",
            "amount": 32000.0,
            "submitted_by_id": "gold_monitor",
        }
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(
                exec_ctx, big_capex, "approve", page_path="pages/05_Investment_CapEx.py"
            )
        s_maint = approvals.process_approval_action(
            maint_a, big_capex, "approve", comment="Ops verified", page_path="pages/05_Investment_CapEx.py"
        )
        self.assertEqual(s_maint["status"], approvals.STATUS_PENDING)
        self.assertEqual(s_maint["current_stage"], 1)
        res_exec = approvals.process_approval_action(
            exec_ctx, big_capex, "approve", comment="Exec approved", page_path="pages/05_Investment_CapEx.py"
        )
        self.assertEqual(res_exec["status"], approvals.STATUS_APPROVED)

        # 2. Separation of duties: submitter cannot self-approve their own < $25k CapEx request
        submitted = approvals.create_submitted_request(
            maint_a,
            domain=approvals.DOMAIN_CAPEX,
            property_id="P-1024",
            market_name="Dallas",
            title="CapEx Request — Property P-1024",
            justification="Replace aging HVAC compressor.",
            amount=18500.0,
            category="HVAC Replacement",
            page_path="pages/05_Investment_CapEx.py",
        )
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(
                maint_a, submitted, "approve", page_path="pages/05_Investment_CapEx.py"
            )
        # Another Maint & CapEx reviewer can approve it cleanly
        res_peer = approvals.process_approval_action(
            maint_b, submitted, "approve", comment="Peer verified", page_path="pages/05_Investment_CapEx.py"
        )
        self.assertEqual(res_peer["status"], approvals.STATUS_APPROVED)

        # 3. Wrong page binding, wrong role, and AI auto-approval fail closed
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(
                exec_ctx, big_capex, "approve", page_path="pages/03_Market_Intelligence.py"
            )
        maint_req = {
            "id": "maint_auth_P_9",
            "domain": approvals.DOMAIN_MAINTENANCE,
            "title": "Extraordinary Maintenance — Property P-9",
            "amount": 5000.0,
            "submitted_by_id": "gold_monitor",
        }
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(
                exec_ctx, maint_req, "approve", page_path="pages/04_Maintenance_Intelligence.py"
            )
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(
                mkt_ctx, submitted, "approve", page_path="pages/05_Investment_CapEx.py"
            )
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(
                maint_b,
                maint_req,
                "approve",
                page_path="pages/04_Maintenance_Intelligence.py",
                actor_type="ai_agent",
            )

    def test_contextual_placement_on_pages_05_04_02_only_and_exec_page05_access(self) -> None:
        from pathlib import Path

        app_dir = Path(__file__).resolve().parent.parent / "src" / "app"
        exec_persona = authz.PERSONA_BY_KEY["portfolio_exec"]
        self.assertIn("pages/05_Investment_CapEx.py", exec_persona.allowed_pages)
        self.assertIn("workspace.gold.gold_capex_summary", exec_persona.tables)

        # Target pages render contextual approvals; non-approval pages never reference approvals module
        for rel in (
            "pages/05_Investment_CapEx.py",
            "pages/04_Maintenance_Intelligence.py",
            "pages/02_Property_Intelligence.py",
        ):
            src = (app_dir / rel).read_text(encoding="utf-8")
            self.assertIn("render_contextual_approval_section", src)

        for non_target in (
            "app.py",
            "pages/03_Market_Intelligence.py",
            "pages/06_Performance_Analytics.py",
            "pages/07_AI_Business_Assistant.py",
            "pages/08_Data_Platform_Health.py",
        ):
            src = (app_dir / non_target).read_text(encoding="utf-8")
            self.assertNotIn("render_contextual_approval_section", src)
            self.assertNotIn("utils.approvals", src)

        # Calling Page 04 section with routine maintenance renders clean empty notice instead of approval buttons
        maint_ctx = self._ctx_with_id("maintenance_capex", "u-m", "m@company.com", "Maint", "scope-m")
        routine_df = pd.DataFrame(
            [
                {
                    "property_id": "P-55",
                    "market_name": "Phoenix",
                    "total_work_orders": 2,
                    "open_work_orders": 0,
                    "in_progress_work_orders": 0,
                    "total_maintenance_cost": 420.0,
                    "avg_work_order_cost": 210.0,
                    "avg_completion_days": 2.0,
                }
            ]
        )
        st_stub.captured_markdown.clear()
        approvals.render_contextual_approval_section(
            maint_ctx,
            approvals.DOMAIN_MAINTENANCE,
            routine_df,
            "pages/04_Maintenance_Intelligence.py",
        )
        rendered = "\n".join(st_stub.captured_markdown)
        self.assertIn("No Extraordinary Maintenance Authorizations Required", rendered)
        self.assertNotIn("ai-approval-header", rendered)


if __name__ == "__main__":
    unittest.main()
