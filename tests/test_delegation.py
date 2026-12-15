"""Delegation tests: stage authority config, guardrails, expiry, revocation, audit.

Covers configurable stage tiers, delegation lifecycle (create / revoke / expire /
permanent reassignment), scope and financial-limit enforcement, SoD and cycle
guardrails, redelegation escalation limits, quorum principal dedup, on-behalf
audit fields, and the Approval Inbox delegation buckets.
"""

import json
import os
import unittest

from tests._test_env import install_test_stubs

st_stub = install_test_stubs()

import utils.approval_store as approval_store  # noqa: E402
import utils.approvals as approvals  # noqa: E402
import utils.auth as auth  # noqa: E402
import utils.authorization as authz  # noqa: E402

PAGE_CAPEX = "pages/05_Investment_CapEx.py"
PAGE_MAINT = "pages/04_Maintenance_Intelligence.py"


def _ctx(persona_key: str, user_id: str, name: str = "Test User") -> authz.AuthorizationContext:
    persona = authz.PERSONA_BY_KEY[persona_key]
    return authz.AuthorizationContext(
        identity=auth.UserIdentity(
            user_id=user_id,
            email=f"{user_id}@company.com",
            display_name=name,
            initials="TU",
            access_token="tok",
            auth_source="databricks_obo",
            is_authenticated=True,
            cache_key=f"scope-{user_id}",
        ),
        authorized_groups=(persona.group_name,),
        authorized_personas=(persona,),
        active_persona=persona,
        allowed_pages=frozenset(persona.allowed_pages),
        allowed_tables=frozenset(persona.tables),
        allowed_agents=frozenset(persona.allowed_agents),
        resolution_method="sql_is_account_group_member",
    )


def _capex_item(req_id: str, amount: float) -> dict:
    return {
        "id": req_id,
        "domain": approvals.DOMAIN_CAPEX,
        "title": f"CapEx Request — {req_id}",
        "subtitle": "Dallas · HVAC Replacement · 2026-09",
        "property_id": "P-1",
        "market_name": "Dallas",
        "primary_metric_label": "Requested amount",
        "primary_metric_value": f"${amount:,.0f}",
        "secondary_metric_label": "Business priority",
        "secondary_metric_value": "High",
        "amount": amount,
        "priority": "High",
        "recommendation": "Replace aging HVAC system.",
        "supporting_evidence": ["Gold record evidence."],
        "submitted_by_id": "gold_monitor",
    }


def _maint_item(req_id: str, amount: float, market: str = "Dallas") -> dict:
    return {
        "id": req_id,
        "domain": approvals.DOMAIN_MAINTENANCE,
        "title": f"Extraordinary Maintenance — {req_id}",
        "property_id": "P-1",
        "market_name": market,
        "amount": amount,
        "priority": "High",
        "primary_metric_value": f"${amount:,.0f}",
        "submitted_by_id": "gold_monitor",
    }


class DelegationTestCase(unittest.TestCase):
    """Shared fixtures: fresh in-memory approval store and clean env per test."""

    def setUp(self) -> None:
        self._env_backup = os.environ.get(approvals._STAGE_CONFIG_ENV_VAR)
        os.environ.pop(approvals._STAGE_CONFIG_ENV_VAR, None)
        # Force the documented in-memory backend so suite-order environment
        # pollution (e.g. DATABRICKS_WAREHOUSE_ID left by other test modules)
        # cannot flip the store into the Databricks path mid-suite.
        self._mode_backup = os.environ.get("APPROVAL_STORE_MODE")
        os.environ["APPROVAL_STORE_MODE"] = "memory"
        approval_store.reset_backend_cache()
        st_stub.session_state.clear()

    def tearDown(self) -> None:
        for key, backup in (
            (approvals._STAGE_CONFIG_ENV_VAR, self._env_backup),
            ("APPROVAL_STORE_MODE", self._mode_backup),
        ):
            if backup is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = backup

    # -- configurable stage authority --------------------------------------

    def test_stage_config_override_and_fail_closed(self) -> None:
        override = {
            "capex": {
                "tiers": [
                    {
                        "min_amount": 0,
                        "stages": [
                            {"key": "custom_stage", "label": "Custom", "personas": ["portfolio_exec"], "quorum": 1}
                        ],
                    }
                ]
            }
        }
        os.environ[approvals._STAGE_CONFIG_ENV_VAR] = json.dumps(override)
        stages = approvals.resolve_stages("capex", {"amount": 30000.0})
        self.assertEqual([(s.key, s.quorum) for s in stages], [("custom_stage", 1)])
        # other domains keep their defaults
        self.assertEqual(
            [s.key for s in approvals.resolve_stages("maintenance", {"amount": 5000.0})],
            ["ops_review"],
        )
        # malformed JSON fails closed
        os.environ[approvals._STAGE_CONFIG_ENV_VAR] = "{not json"
        with self.assertRaises(ValueError):
            approvals.resolve_stages("capex", {"amount": 100.0})
        # unknown persona fails closed
        os.environ[approvals._STAGE_CONFIG_ENV_VAR] = json.dumps(
            {
                "capex": {
                    "tiers": [
                        {"stages": [{"key": "x", "personas": ["nonexistent_persona"], "quorum": 1}]}
                    ]
                }
            }
        )
        with self.assertRaises(ValueError):
            approvals.resolve_stages("capex", {"amount": 100.0})

    def test_defaults_match_legacy_routing(self) -> None:
        self.assertEqual(
            [s.key for s in approvals.resolve_stages("capex", {"amount": 10000.0})],
            ["governance_review"],
        )
        self.assertEqual(
            [(s.key, s.quorum) for s in approvals.resolve_stages("capex", {"amount": 250000.0})],
            [("operational_review", 1), ("exec_signoff", 2)],
        )
        capex_stages = {s["key"] for s in approvals.list_domain_stages("capex")}
        self.assertEqual(capex_stages, {"operational_review", "exec_signoff", "governance_review"})
        maint_stages = approvals.list_domain_stages("maintenance")
        self.assertEqual(len(maint_stages), 2)
        self.assertEqual(maint_stages[0]["quorum"], 1)

    def test_delegation_expiry_from_days(self) -> None:
        self.assertIsNone(approvals.delegation_expiry_from_days(0))
        soon = approvals.delegation_expiry_from_days(7)
        self.assertIsNotNone(soon)
        parsed = approvals._parse_iso(soon)
        self.assertIsNotNone(parsed)

    def test_delegation_mutation_sql_shape(self) -> None:
        from utils.database import validate_mutation_sql

        sql = approval_store._MERGE_DELEGATION_SQL
        # 3 MERGE-key/revocation params + 15 inserted values
        self.assertEqual(sql.count("?"), 18)
        self.assertTrue(
            validate_mutation_sql(sql, (approval_store.DELEGATIONS_TABLE,)).upper().startswith("MERGE")
        )
        with self.assertRaises(ValueError):
            validate_mutation_sql(
                "DROP TABLE workspace.approvals.approval_delegations",
                (approval_store.DELEGATIONS_TABLE,),
            )

    # -- creation guardrails -----------------------------------------------

    def test_unauthorized_or_invalid_delegation_rejected(self) -> None:
        mkt = _ctx("market_ops", "u-mkt")
        # persona holds no stage authority and has no incoming delegation
        with self.assertRaises(PermissionError):
            approvals.create_delegation(mkt, "capex", "governance_review", "u-x", "External X")
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        # invalid domain, stage, scope, or missing scope value fail closed
        with self.assertRaises(ValueError):
            approvals.create_delegation(exec1, "decision_queue", "governance_review", "u-x", "X")
        with self.assertRaises(ValueError):
            approvals.create_delegation(exec1, "capex", "no_such_stage", "u-x", "X")
        with self.assertRaises(ValueError):
            approvals.create_delegation(exec1, "capex", "governance_review", "u-x", "X", scope_type="galaxy")
        with self.assertRaises(ValueError):
            approvals.create_delegation(exec1, "capex", "governance_review", "u-x", "X", scope_type="market")
        # missing delegate identity
        with self.assertRaises(ValueError):
            approvals.create_delegation(exec1, "capex", "governance_review", "", "External X")
        # past expiry
        with self.assertRaises(ValueError):
            approvals.create_delegation(
                exec1, "capex", "governance_review", "u-x", "X",
                expires_at="2020-01-01T00:00:00Z",
            )
        # negative financial limit
        with self.assertRaises(ValueError):
            approvals.create_delegation(exec1, "capex", "governance_review", "u-x", "X", max_amount=-5.0)

    def test_self_delegation_rejected(self) -> None:
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        with self.assertRaises(ValueError):
            approvals.create_delegation(exec1, "capex", "governance_review", "u-e1", "Exec One")

    def test_sod_blocks_delegation_to_and_from_submitter(self) -> None:
        maint1 = _ctx("maintenance_capex", "u-m1", "Maint One")
        item = approvals.create_submitted_request(
            maint1,
            domain=approvals.DOMAIN_MAINTENANCE,
            property_id="P-77",
            market_name="Phoenix",
            title="Emergency vendor repair",
            justification="Structural MEP override required after storm damage.",
            amount=4500.0,
            category="Emergency Vendor Repair",
            page_path=PAGE_MAINT,
        )
        peer = _ctx("maintenance_capex", "u-m2", "Maint Two")
        # delegating authority TO the submitter hands them self-approval
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(
                peer, item, "delegate", comment="covering",
                delegate_to_id="u-m1", delegate_to_name="Maint One", page_path=PAGE_MAINT,
            )
        # the submitter cannot delegate authority on their own request
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(
                maint1, item, "delegate", comment="mine",
                delegate_to_id="u-x", delegate_to_name="External X", page_path=PAGE_MAINT,
            )

    def test_circular_delegation_rejected(self) -> None:
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        approvals.create_delegation(exec1, "capex", "governance_review", "u-x", "External X")
        delegate_ctx = _ctx("portfolio_exec", "u-x", "External X")
        with self.assertRaises(PermissionError):
            approvals.create_delegation(delegate_ctx, "capex", "governance_review", "u-e1", "Exec One")

    def test_redelegation_cannot_escalate(self) -> None:
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        approvals.create_delegation(
            exec1, "capex", "governance_review", "u-x", "External X",
            scope_type="market", scope_value="Dallas",
            max_amount=20000.0, expires_at=approvals.delegation_expiry_from_days(7),
        )
        u_x = _ctx("market_ops", "u-x", "External X")  # no direct stage authority
        base = dict(scope_type="market", scope_value="Dallas",
                    max_amount=10000.0, expires_at=approvals.delegation_expiry_from_days(3))
        for escalation in (
            {"scope_type": "all", "scope_value": ""},
            {"scope_type": "market", "scope_value": "Phoenix"},
            {"scope_type": "property", "scope_value": "P-1"},
            {"max_amount": 50000.0},
            {"expires_at": approvals.delegation_expiry_from_days(30)},
        ):
            kwargs = dict(base)
            kwargs.update(escalation)
            with self.assertRaises(PermissionError, msg=str(escalation)):
                approvals.create_delegation(u_x, "capex", "governance_review", "u-y", "Y", **kwargs)
        # a strictly narrower redelegation succeeds
        ok = approvals.create_delegation(
            u_x, "capex", "governance_review", "u-y", "Y",
            scope_type="market", scope_value="Dallas",
            max_amount=10000.0, expires_at=approvals.delegation_expiry_from_days(3),
        )
        self.assertEqual(ok["scope_type"], "market")
        self.assertEqual(ok["max_amount"], 10000.0)

    # -- enforcement --------------------------------------------------------

    def test_financial_limit_enforced_with_on_behalf_audit(self) -> None:
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        approvals.create_delegation(
            exec1, "capex", "governance_review", "u-x", "External X", max_amount=20000.0
        )
        u_x = _ctx("market_ops", "u-x", "External X")
        ok_item = _capex_item("capex_lim_ok", 12000.0)
        big = _capex_item("capex_lim_big", 22000.0)
        approvals._persist_auto_requests("capex", [ok_item, big])
        state = approvals.process_approval_action(
            u_x, ok_item, "approve", comment="covering", page_path=None
        )
        self.assertEqual(state["status"], approvals.STATUS_APPROVED)
        events = [e for e in approval_store.load_events("capex_lim_ok") if e["action"] == "approve"]
        self.assertTrue(events)
        self.assertEqual(events[-1]["on_behalf_of_id"], "u-e1")
        self.assertEqual(events[-1]["on_behalf_of_name"], "Exec One")
        # over the limit fails closed
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(u_x, big, "approve", comment="x", page_path=None)

    def test_scope_market_and_property_enforced(self) -> None:
        maint = _ctx("maintenance_capex", "u-m1", "Maint One")
        approvals.create_delegation(
            maint, "maintenance", "ops_review", "u-x", "External X",
            scope_type="market", scope_value="Dallas",
        )
        u_x = _ctx("market_ops", "u-x", "External X")
        dallas = _maint_item("maint_dal", 4500.0, market="Dallas")
        phoenix = _maint_item("maint_phx", 4500.0, market="Phoenix")
        approvals._persist_auto_requests("maintenance", [dallas, phoenix])
        state = approvals.process_approval_action(
            u_x, dallas,
            "approve", comment="ok", page_path=None,
        )
        self.assertEqual(state["status"], approvals.STATUS_APPROVED)
        # a request outside the delegated market fails closed
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(u_x, phoenix, "approve", comment="x", page_path=None)
        # property-scoped delegation covers only its property
        approvals.create_delegation(
            maint, "maintenance", "ops_review", "u-y", "External Y",
            scope_type="property", scope_value="P-1",
        )
        u_y = _ctx("market_ops", "u-y", "External Y")
        p1 = _maint_item("maint_p1", 4500.0, market="Austin")
        other = dict(_maint_item("maint_p9", 4500.0, market="Austin"))
        other["property_id"] = "P-9"
        approvals._persist_auto_requests("maintenance", [p1, other])
        state = approvals.process_approval_action(
            u_y, p1,
            "approve", comment="ok", page_path=None,
        )
        self.assertEqual(state["status"], approvals.STATUS_APPROVED)
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(u_y, other, "approve", comment="x", page_path=None)

    def test_expired_delegation_blocks_approval(self) -> None:
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        d = approvals.create_delegation(
            exec1, "capex", "governance_review", "u-x", "External X",
            expires_at=approvals.delegation_expiry_from_days(2),
        )
        self.assertEqual(approvals.delegation_status(d), "active")
        # simulate time passing by aging the stored registry row
        aged = approval_store.load_delegation(d["delegation_id"])
        aged["expires_at"] = "2020-01-01T00:00:00Z"
        approval_store.save_delegation(aged)
        self.assertEqual(
            approvals.delegation_status(approval_store.load_delegation(d["delegation_id"])),
            "expired",
        )
        u_x = _ctx("market_ops", "u-x", "External X")
        item = _capex_item("capex_exp", 12000.0)
        approvals._persist_auto_requests("capex", [item])
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(u_x, item, "approve", comment="late", page_path=None)

    def test_revocation_blocks_and_only_creator_may_revoke(self) -> None:
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        exec2 = _ctx("portfolio_exec", "u-e2", "Exec Two")
        u_x = _ctx("market_ops", "u-x", "External X")
        d = approvals.create_delegation(exec1, "capex", "governance_review", "u-x", "External X")
        with self.assertRaises(PermissionError):  # another exec is not the creator
            approvals.revoke_delegation(exec2, d["delegation_id"])
        with self.assertRaises(PermissionError):  # the delegate cannot revoke it either
            approvals.revoke_delegation(u_x, d["delegation_id"])
        revoked = approvals.revoke_delegation(exec1, d["delegation_id"])
        self.assertEqual(approvals.delegation_status(revoked), "revoked")
        self.assertEqual(revoked["revoked_by"], "u-e1")
        rev_item = _capex_item("capex_rev", 12000.0)
        approvals._persist_auto_requests("capex", [rev_item])
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(u_x, rev_item, "approve", comment="late", page_path=None)
        with self.assertRaises(ValueError):  # double revoke
            approvals.revoke_delegation(exec1, d["delegation_id"])
        with self.assertRaises(ValueError):  # unknown id
            approvals.revoke_delegation(exec1, "dlg_missing")

    def test_permanent_reassignment_and_listing(self) -> None:
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        d = approvals.create_delegation(exec1, "capex", "governance_review", "u-x", "External X")
        self.assertEqual(d["expires_at"], "")
        self.assertEqual(approvals.delegation_status(d), "active")
        mine = approvals.list_my_delegations(exec1)
        self.assertEqual(len(mine["by_me"]), 1)
        self.assertEqual(mine["by_me"][0]["status"], "active")
        theirs = approvals.list_my_delegations(_ctx("market_ops", "u-x"))
        self.assertEqual(len(theirs["to_me"]), 1)
        # permanent reassignment still works end to end
        u_x = _ctx("market_ops", "u-x", "External X")
        item = _capex_item("capex_perm", 12000.0)
        approvals._persist_auto_requests("capex", [item])
        state = approvals.process_approval_action(
            u_x, item, "approve", comment="covering", page_path=None
        )
        self.assertEqual(state["status"], approvals.STATUS_APPROVED)

    def test_request_scoped_delegation_via_engine(self) -> None:
        item = _capex_item("capex_rq", 12000.0)
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        u_x = _ctx("market_ops", "u-x", "External X")
        approvals.process_approval_action(
            exec1, item, "delegate", comment="covering for me",
            delegate_to_id="u-x", delegate_to_name="External X",
            delegate_expires_at=approvals.delegation_expiry_from_days(3) or "",
            delegate_max_amount=15000.0,
            page_path=PAGE_CAPEX,
        )
        state = approvals.process_approval_action(
            u_x, item, "approve", comment="on behalf", page_path=PAGE_CAPEX
        )
        self.assertEqual(state["status"], approvals.STATUS_APPROVED)
        timeline = [e["action"] for e in state["history"]]
        self.assertIn("delegate", timeline)
        self.assertIn("approve", timeline)
        events = approval_store.load_events("capex_rq")
        self.assertTrue(
            any(e["action"] == "delegate" and "External X" in (e.get("comment") or "") for e in events)
        )
        self.assertTrue(
            any(e["action"] == "approve" and e.get("on_behalf_of_id") == "u-e1" for e in events)
        )
        # the engine delegate action registered a request-scoped delegation row
        regs = approval_store.load_delegations(to_user_id="u-x")
        self.assertEqual(len(regs), 1)
        self.assertEqual(regs[0]["scope_type"], "request")
        self.assertEqual(regs[0]["scope_value"], "capex_rq")
        self.assertEqual(regs[0]["max_amount"], 15000.0)

    def test_quorum_counts_principals_not_actors(self) -> None:
        item = _capex_item("capex_qd", 250000.0)
        maint = _ctx("maintenance_capex", "u-m1", "Maint One")
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        exec2 = _ctx("portfolio_exec", "u-e2", "Exec Two")
        u_x = _ctx("market_ops", "u-x", "External X")
        approvals.process_approval_action(maint, item, "approve", comment="ops ok", page_path=PAGE_CAPEX)
        first = approvals.process_approval_action(
            exec1, item, "approve", comment="first exec", page_path=PAGE_CAPEX
        )
        self.assertEqual(first["status"], approvals.STATUS_PENDING)  # 1/2 quorum
        approvals.process_approval_action(
            exec1, item, "delegate", comment="coverage",
            delegate_to_id="u-x", delegate_to_name="External X", page_path=PAGE_CAPEX,
        )
        # the delegate cannot re-sign a stage the delegator already signed
        with self.assertRaises(ValueError):
            approvals.process_approval_action(
                u_x, item, "approve", comment="dupe", page_path=PAGE_CAPEX
            )
        final = approvals.process_approval_action(
            exec2, item, "approve", comment="second exec", page_path=PAGE_CAPEX
        )
        self.assertEqual(final["status"], approvals.STATUS_APPROVED)
        signoff = final["stage_approvals"]["exec_signoff"]
        self.assertEqual(len(signoff["actor_ids"]), 2)
        self.assertEqual(len(signoff["principal_ids"]), 2)

    # -- inbox buckets ------------------------------------------------------

    def test_inbox_buckets_include_delegations(self) -> None:
        item = _capex_item("capex_ib", 12000.0)
        approvals._persist_auto_requests("capex", [item])
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        approvals.create_delegation(exec1, "capex", "governance_review", "u-x", "External X")
        u_x = _ctx("market_ops", "u-x", "External X")

        x_buckets = approvals.list_inbox_requests(u_x)
        self.assertIn("capex_ib", [i.get("id") for i, _ in x_buckets["delegated_to_me"]])
        self.assertIn("capex_ib", [i.get("id") for i, _ in x_buckets["pending_my_review"]])

        exec_buckets = approvals.list_inbox_requests(exec1)
        self.assertEqual(len(exec_buckets["delegated_by_me"]), 1)
        self.assertEqual(exec_buckets["delegated_by_me"][0]["status"], "active")
        # history tracks requests the user submitted or acted on directly
        self.assertNotIn("capex_ib", [i.get("id") for i, _ in exec_buckets["approval_history"]])

        # the delegate approves; the submitter's own history and submissions work
        approvals.process_approval_action(u_x, item, "approve", comment="covering", page_path=None)
        maint1 = _ctx("maintenance_capex", "u-m1", "Maint One")
        created = approvals.create_submitted_request(
            maint1,
            domain=approvals.DOMAIN_MAINTENANCE,
            property_id="P-77",
            market_name="Phoenix",
            title="Emergency vendor repair",
            justification="Structural MEP override required after storm damage.",
            amount=4500.0,
            category="Emergency Vendor Repair",
            page_path=PAGE_MAINT,
        )
        m_buckets = approvals.list_inbox_requests(maint1)
        self.assertIn(created["id"], [i.get("id") for i, _ in m_buckets["my_submissions"]])
        self.assertIn(created["id"], [i.get("id") for i, _ in m_buckets["approval_history"]])

    # -- delegation expiry sweep (phase 3) ---------------------------------

    def _save_sweep_delegation(
        self,
        delegation_id: str,
        from_user: str = "u-senior",
        to_user: str = "u-junior",
        expires_at: str = "",
        revoked_at: str = "",
    ) -> None:
        """Save a raw delegation record for the daily expiry sweep."""
        approval_store.save_delegation(
            {
                "delegation_id": delegation_id,
                "from_user_id": from_user,
                "from_user_name": "Senior Reviewer",
                "to_user_id": to_user,
                "to_user_name": "Junior Reviewer",
                "domain": approvals.DOMAIN_MAINTENANCE,
                "stage_key": "ops_review",
                "scope_type": "all",
                "scope_value": "",
                "max_amount": None,
                "created_at": "2026-12-01T00:00:00Z",
                "expires_at": expires_at,
                "revoked_at": revoked_at,
                "revoked_by": "",
                "reason": "",
            }
        )

    def test_expiry_sweep_notifies_both_parties_once_per_day(self):
        import utils.notifications as notifications
        from datetime import datetime, timedelta, timezone

        notifications.reset_outbox()
        reference = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)
        expiring = (reference + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._save_sweep_delegation("dlg_sweep_1", expires_at=expiring)

        def sweep_rows():
            return [
                r for r in notifications._MEM_NOTIFICATIONS.values()
                if r["category"] == "delegation_expiring"
            ]

        first = approvals.notify_expiring_delegations(lead_days=3, now=reference)
        self.assertEqual(first["considered"], 1)
        self.assertEqual(first["notified"], 2)  # delegate + delegator
        rows = sweep_rows()
        self.assertEqual(len(rows), 2)
        self.assertEqual({r["recipient_id"] for r in rows}, {"u-senior", "u-junior"})
        self.assertTrue(all(r["link_path"] for r in rows))
        self.assertTrue(all("2026-12-15" in r["dedupe_key"] for r in rows))
        self.assertTrue(all("expires" in r["title"].lower() for r in rows))

        # Rerun on the same UTC day stays silent (day-scoped dedupe keys).
        second = approvals.notify_expiring_delegations(
            lead_days=3, now=reference + timedelta(hours=1)
        )
        self.assertEqual(second["notified"], 0)
        self.assertEqual(second["already_notified"], 2)
        self.assertEqual(len(sweep_rows()), 2)

        # The next UTC day re-reminds both parties (fresh dedupe keys).
        third = approvals.notify_expiring_delegations(
            lead_days=3, now=reference + timedelta(days=1)
        )
        self.assertEqual(third["notified"], 2)
        self.assertEqual(len(sweep_rows()), 4)

    def test_expiry_sweep_skips_non_expiring_delegations(self):
        import utils.notifications as notifications
        from datetime import datetime, timedelta, timezone

        notifications.reset_outbox()
        reference = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)
        soon = (reference + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        past = (reference - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        far = (reference + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._save_sweep_delegation("dlg_perm", expires_at="")
        self._save_sweep_delegation(
            "dlg_revoked", expires_at=soon, revoked_at="2026-12-14T00:00:00Z"
        )
        self._save_sweep_delegation("dlg_expired", expires_at=past)
        self._save_sweep_delegation("dlg_far", expires_at=far)

        summary = approvals.notify_expiring_delegations(lead_days=3, now=reference)
        self.assertEqual(summary["considered"], 4)
        self.assertEqual(summary["skipped"], 4)
        self.assertEqual(summary["notified"], 0)
        self.assertEqual(
            [
                r for r in notifications._MEM_NOTIFICATIONS.values()
                if r["category"] == "delegation_expiring"
            ],
            [],
        )

    def test_expiry_sweep_swallows_publish_failures(self):
        from unittest import mock

        import utils.notifications as notifications
        from datetime import datetime, timedelta, timezone

        notifications.reset_outbox()
        reference = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)
        expiring = (reference + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._save_sweep_delegation("dlg_boom", expires_at=expiring)
        with mock.patch.object(
            notifications,
            "queue_delegation_expiring",
            side_effect=ValueError("queue exploded"),
        ):
            summary = approvals.notify_expiring_delegations(lead_days=3, now=reference)
        self.assertEqual(summary["considered"], 1)
        self.assertEqual(summary["failures"], 1)
        self.assertEqual(summary["notified"], 0)


if __name__ == "__main__":
    unittest.main()
