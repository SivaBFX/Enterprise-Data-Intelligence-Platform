"""Approval workflow engine v2 tests: routing, stages, quorum, lifecycle, store, guards."""

import unittest

from tests._test_env import install_test_stubs

st_stub = install_test_stubs()

import utils.approval_store as approval_store  # noqa: E402
import utils.approvals as approvals  # noqa: E402
import utils.auth as auth  # noqa: E402
import utils.authorization as authz  # noqa: E402
import utils.database as db  # noqa: E402
from utils.database import validate_mutation_sql  # noqa: E402

PAGE_CAPEX = "pages/05_Investment_CapEx.py"
PAGE_MAINT = "pages/04_Maintenance_Intelligence.py"
PAGE_PROP = "pages/02_Property_Intelligence.py"


def _ctx(persona_key: str, user_id: str, name: str = "Test User", cache_key: str = "") -> authz.AuthorizationContext:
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
            cache_key=cache_key or f"scope-{user_id}",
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


class ApprovalEngineTestCase(unittest.TestCase):
    """Shared fixtures: fresh in-memory approval store per test."""

    def setUp(self) -> None:
        approval_store.reset_backend_cache()
        st_stub.session_state.clear()

    def test_routing_tiers_resolve_expected_chains(self) -> None:
        small = approvals.resolve_stages("capex", {"amount": 10000.0})
        mid = approvals.resolve_stages("capex", {"amount": 32000.0})
        large = approvals.resolve_stages("capex", {"amount": 250000.0})
        self.assertEqual([(s.key, s.quorum) for s in small], [("governance_review", 1)])
        self.assertEqual([(s.key, s.quorum) for s in mid], [("operational_review", 1), ("exec_signoff", 1)])
        self.assertEqual([(s.key, s.quorum) for s in large], [("operational_review", 1), ("exec_signoff", 2)])

        maint_small = approvals.resolve_stages("maintenance", {"amount": 5000.0})
        maint_big = approvals.resolve_stages("maintenance", {"amount": 80000.0})
        self.assertEqual([s.key for s in maint_small], ["ops_review"])
        self.assertEqual([s.key for s in maint_big], ["ops_review", "exec_signoff"])

        corrective_low = approvals.resolve_stages("corrective_action", {"amount": 1000.0, "priority": "High"})
        critical = approvals.resolve_stages("corrective_action", {"amount": 1000.0, "priority": "Critical"})
        self.assertEqual([s.key for s in corrective_low], ["asset_review"])
        self.assertEqual([s.key for s in critical], ["asset_review", "exec_signoff"])

    def test_store_roundtrip_preserves_record_and_events(self) -> None:
        record = approvals._new_record(_capex_item("capex_rt", 12000.0))
        approval_store.save_request(record)
        loaded = approval_store.load_request("capex_rt")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["status"], "pending")
        self.assertEqual(loaded["payload"]["title"], "CapEx Request — capex_rt")
        self.assertIn("governance_review", [s["key"] for s in loaded["routing"]])

        approval_store.append_event(
            {"request_id": "capex_rt", "domain": "capex", "action": "approve",
             "actor_id": "u1", "actor_persona": "portfolio_exec", "actor_name": "A",
             "from_status": "pending", "to_status": "approved", "stage_key": "governance_review",
             "comment": "ok", "created_at": "2026-01-01T00:00:00Z"}
        )
        events = approval_store.load_events("capex_rt")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["action"], "approve")
        all_records = approval_store.load_requests("capex")
        self.assertEqual(len(all_records), 1)

    def test_two_stage_chain_requires_each_persona_in_turn(self) -> None:
        item = _capex_item("capex_stage", 32000.0)
        maint = _ctx("maintenance_capex", "u-m1", "Maint One")
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")

        # exec cannot act while the operational stage is open
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(exec1, item, "approve", comment="early", page_path=PAGE_CAPEX)

        s1 = approvals.process_approval_action(maint, item, "approve", comment="ops ok", page_path=PAGE_CAPEX)
        self.assertEqual(s1["status"], approvals.STATUS_PENDING)
        self.assertEqual(s1["current_stage"], 1)
        self.assertIn("Executive Sign-off", s1["label"])

        # maintenance cannot act on the exec stage either
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(maint, item, "approve", comment="late", page_path=PAGE_CAPEX)

        s2 = approvals.process_approval_action(exec1, item, "approve", comment="exec ok", page_path=PAGE_CAPEX)
        self.assertEqual(s2["status"], approvals.STATUS_APPROVED)

        # terminal lock: further actions fail with ValueError
        with self.assertRaises(ValueError):
            approvals.process_approval_action(exec1, item, "approve", comment="again", page_path=PAGE_CAPEX)
        with self.assertRaises(ValueError):
            approvals.process_approval_action(exec1, item, "reject", comment="changed mind", page_path=PAGE_CAPEX)

    def test_exec_quorum_requires_two_distinct_execs(self) -> None:
        item = _capex_item("capex_quorum", 250000.0)
        maint = _ctx("maintenance_capex", "u-m1")
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        exec2 = _ctx("portfolio_exec", "u-e2", "Exec Two")

        approvals.process_approval_action(maint, item, "approve", comment="ops ok", page_path=PAGE_CAPEX)
        after_ops = approvals.process_approval_action(exec1, item, "approve", comment="first exec", page_path=PAGE_CAPEX)
        self.assertEqual(after_ops["status"], approvals.STATUS_PENDING)  # 1/2 quorum
        self.assertEqual(after_ops["current_stage"], 1)

        final = approvals.process_approval_action(exec2, item, "approve", comment="second exec", page_path=PAGE_CAPEX)
        self.assertEqual(final["status"], approvals.STATUS_APPROVED)
        self.assertEqual(len(final["stage_approvals"]["exec_signoff"]["actor_ids"]), 2)

    def test_delegate_grants_stage_authority_to_named_user(self) -> None:
        item = _capex_item("capex_del", 12000.0)
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        mkt = _ctx("market_ops", "u-mkt", "Market User")

        # market persona holds no stage authority
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(mkt, item, "approve", comment="x", page_path=PAGE_CAPEX)

        # delegate without a target raises
        with self.assertRaises(ValueError):
            approvals.process_approval_action(exec1, item, "delegate", comment="", page_path=PAGE_CAPEX)

        approvals.process_approval_action(
            exec1, item, "delegate", comment="covering for me",
            delegate_to_id="u-mkt", delegate_to_name="Market User", page_path=PAGE_CAPEX,
        )
        approved = approvals.process_approval_action(mkt, item, "approve", comment="on behalf", page_path=PAGE_CAPEX)
        self.assertEqual(approved["status"], approvals.STATUS_APPROVED)

        timeline = [e["action"] for e in approved["history"]]
        self.assertIn("delegate", timeline)
        self.assertIn("approve", timeline)

    def test_submitter_withdraw_and_sod(self) -> None:
        maint = _ctx("maintenance_capex", "u-m1", "Maint One")
        item = approvals.create_submitted_request(
            maint,
            domain=approvals.DOMAIN_MAINTENANCE,
            property_id="P-77",
            market_name="Phoenix",
            title="Emergency vendor repair",
            justification="Structural MEP override required after storm damage.",
            amount=4500.0,
            category="Emergency Vendor Repair",
            page_path=PAGE_MAINT,
        )

        # separation of duties: submitter cannot approve own request
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(maint, item, "approve", comment="mine", page_path=PAGE_MAINT)

        # a different maintenance reviewer can
        peer = _ctx("maintenance_capex", "u-m2", "Maint Two")
        allowed, _ = approvals.check_review_authority(peer, item, action="approve", page_path=PAGE_MAINT)
        self.assertTrue(allowed)

        # submitter withdraws
        withdrawn = approvals.process_approval_action(maint, item, "withdraw", comment="", page_path=PAGE_MAINT)
        self.assertEqual(withdrawn["status"], approvals.STATUS_WITHDRAWN)

        # auto-generated requests cannot be withdrawn
        auto = _capex_item("capex_auto_w", 16000.0)
        exec1 = _ctx("portfolio_exec", "u-e1")
        allowed, reason = approvals.check_review_authority(exec1, auto, action="withdraw", page_path=PAGE_CAPEX)
        self.assertFalse(allowed)
        self.assertIn("cannot be withdrawn", reason)

    def test_expiry_marks_stale_pending_requests(self) -> None:
        item = _capex_item("capex_old", 12000.0)
        record = approvals._new_record(item)
        record["expires_at"] = "2020-01-01T00:00:00Z"
        approval_store.save_request(record)

        state = approvals.get_request_state(_ctx("portfolio_exec", "u-e1"), "capex", "capex_old")
        self.assertEqual(state["status"], approvals.STATUS_EXPIRED)

        stored = approval_store.load_request("capex_old")
        self.assertEqual(stored["status"], "expired")
        self.assertTrue(any(e["action"] == "expire" for e in stored["history"]))

    def test_cross_session_visibility_of_submitted_requests(self) -> None:
        asset_mgr = _ctx("asset_manager", "u-a1", "Asset One")
        created = approvals.create_submitted_request(
            asset_mgr,
            domain=approvals.DOMAIN_CORRECTIVE_ACTION,
            property_id="P-900",
            market_name="Atlanta",
            title="Occupancy recovery plan",
            justification="Reprice concessions and accelerate leasing velocity.",
            priority="Critical",
            amount=0.0,
            category="Occupancy Recovery",
            page_path=PAGE_PROP,
        )
        # a fresh reviewer context (different user) sees the request pending
        other = _ctx("asset_manager", "u-a2", "Asset Two")
        buckets = approvals.list_inbox_requests(other)
        ids = [item.get("id") for item, _ in buckets["pending_my_review"]]
        self.assertIn(created["id"], ids)

    def test_batch_approvals_apply_with_quorum_rules(self) -> None:
        exec1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        items = [_capex_item("capex_b1", 10000.0), _capex_item("capex_b2", 12000.0)]
        results = approvals.process_batch_approvals(
            exec1, items, comment="batch ok", page_path="pages/09_Approval_Inbox.py", action="approve"
        )
        self.assertEqual([r[1] for r in results], ["approved", "approved"])

        # one request the reviewer holds no authority for fails, others succeed
        maint_item = {
            "id": "maint_auth_P_9",
            "domain": approvals.DOMAIN_MAINTENANCE,
            "title": "Extraordinary Maintenance — Property P-9",
            "amount": 5000.0,
            "submitted_by_id": "gold_monitor",
        }
        results = approvals.process_batch_approvals(
            exec1, [maint_item], comment="batch", page_path="pages/09_Approval_Inbox.py", action="approve"
        )
        self.assertIn("error", results[0][1])

    def test_mutation_sql_validation(self) -> None:
        allowed = (approval_store.REQUESTS_TABLE, approval_store.EVENTS_TABLE)
        good = validate_mutation_sql(
            f"INSERT INTO {approval_store.EVENTS_TABLE} (event_id) VALUES (?)", allowed
        )
        self.assertTrue(good.upper().startswith("INSERT"))
        with self.assertRaises(ValueError):
            validate_mutation_sql("INSERT INTO workspace.gold.gold_capex_summary (a) VALUES (?)", allowed)
        with self.assertRaises(ValueError):
            validate_mutation_sql("DROP TABLE workspace.approvals.approval_requests", allowed)
        with self.assertRaises(ValueError):
            validate_mutation_sql(
                f"SELECT * FROM {approval_store.REQUESTS_TABLE}; INSERT INTO x VALUES (1)", allowed
            )
        with self.assertRaises(ValueError):
            validate_mutation_sql("", allowed)
        with self.assertRaises(ValueError):
            validate_mutation_sql(
                f"INSERT INTO {approval_store.EVENTS_TABLE} (a) VALUES (?) -- comment", allowed
            )

    def test_read_only_guard_still_blocks_writes_in_run_query(self) -> None:
        with self.assertRaises(ValueError):
            db.validate_read_only_sql(f"DELETE FROM {approval_store.REQUESTS_TABLE}")

    def test_comment_rules_and_page_binding(self) -> None:
        exec1 = _ctx("portfolio_exec", "u-e1")
        item = _capex_item("capex_c1", 12000.0)
        with self.assertRaises(ValueError):
            approvals.process_approval_action(exec1, item, "reject", comment="   ", page_path=PAGE_CAPEX)
        with self.assertRaises(ValueError):
            approvals.process_approval_action(exec1, item, "request_changes", comment="", page_path=PAGE_CAPEX)

        # request_changes -> resubmit cycle requires comments and submit personas
        approvals.process_approval_action(exec1, item, "request_changes", comment="needs quotes", page_path=PAGE_CAPEX)
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(
                _ctx("asset_manager", "u-a1"), item, "resubmit", comment="updated", page_path=PAGE_CAPEX
            )
        ok = approvals.process_approval_action(exec1, item, "resubmit", comment="updated", page_path=PAGE_CAPEX)
        self.assertEqual(ok["status"], approvals.STATUS_PENDING)

        # wrong page binding fails closed
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(exec1, item, "approve", comment="x", page_path="pages/03_Market_Intelligence.py")

        # AI actors can never act
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(exec1, item, "approve", comment="x", page_path=PAGE_CAPEX, actor_type="ai_agent")

    def test_auto_items_persist_only_once(self) -> None:
        item = _capex_item("capex_persist", 16000.0)
        approvals._persist_auto_requests("capex", [item])
        first = approval_store.load_request("capex_persist")
        self.assertEqual(first["status"], "pending")
        exec1 = _ctx("portfolio_exec", "u-e1")
        approvals.process_approval_action(exec1, item, "approve", comment="ok", page_path=PAGE_CAPEX)
        # re-persisting the auto item must not resurrect the approved record
        approvals._persist_auto_requests("capex", [item])
        again = approval_store.load_request("capex_persist")
        self.assertEqual(again["status"], "approved")


class ApprovalRedesignTestCase(unittest.TestCase):
    """2026 redesign guards: concurrency, risk indicators, origins, inbox lifecycle."""

    def setUp(self) -> None:
        approval_store.reset_backend_cache()
        st_stub.session_state.clear()

    def test_store_cas_rejects_stale_writes(self) -> None:
        self.assertTrue(issubclass(approval_store.StaleStateError, ValueError))
        item = _capex_item("capex_cas", 12000.0)
        record = approvals._new_record(item)
        approval_store.save_request(record)
        version = approval_store.load_request("capex_cas")["updated_at"]

        # a fresh write under the current version succeeds (normal reviewer path);
        # versions carry second granularity, so use an explicitly later timestamp
        current = dict(approval_store.load_request("capex_cas"))
        current["updated_at"] = "2026-12-04T12:00:01Z"
        approval_store.save_request(current, expected_updated_at=version)

        # a stale write built against the old version must be refused
        stale = dict(approval_store.load_request("capex_cas"))
        stale["status"] = approvals.STATUS_PENDING
        with self.assertRaises(approval_store.StaleStateError):
            approval_store.save_request(stale, expected_updated_at=version)

        # the refused write must not have clobbered the newer decision
        survivor = approval_store.load_request("capex_cas")
        self.assertEqual(survivor["updated_at"], "2026-12-04T12:00:01Z")

    def test_engine_decisions_still_land_with_cas_enabled(self) -> None:
        item = _capex_item("capex_cas_ok", 32000.0)
        maint = _ctx("maintenance_capex", "u-m1")
        exec1 = _ctx("portfolio_exec", "u-e1")
        s1 = approvals.process_approval_action(maint, item, "approve", comment="ops", page_path=PAGE_CAPEX)
        self.assertEqual(s1["current_stage"], 1)
        s2 = approvals.process_approval_action(exec1, item, "approve", comment="exec", page_path=PAGE_CAPEX)
        self.assertEqual(s2["status"], approvals.STATUS_APPROVED)

    def test_risk_indicators_surface_governance_tiers(self) -> None:
        def state_for(request_item: dict) -> dict:
            return approvals._state_entry(approvals._new_record(request_item))

        mid = _capex_item("capex_risk_mid", 32000.0)
        chips = approvals.compute_risk_indicators(mid, state_for(mid))
        tones = {c["label"]: c["tone"] for c in chips}
        escalation = [label for label in tones if "25,000" in label]
        self.assertTrue(escalation, "expected an executive-escalation chip")
        self.assertEqual(tones[escalation[0]], "warning")

        big = _capex_item("capex_risk_big", 250000.0)
        chips_big = approvals.compute_risk_indicators(big, state_for(big))
        big_tones = {c["label"]: c["tone"] for c in chips_big}
        self.assertEqual(big_tones.get("Dual executive sign-off tier"), "info")

        small = _capex_item("capex_risk_small", 10000.0)
        self.assertEqual(approvals.compute_risk_indicators(small, state_for(small)), [])

        crit = {
            "id": "corr_risk",
            "domain": approvals.DOMAIN_CORRECTIVE_ACTION,
            "amount": 1000.0,
            "priority": "Critical",
            "title": "Corrective",
            "submitted_by_id": "asset_manager",
        }
        chips_crit = approvals.compute_risk_indicators(crit, state_for(crit))
        self.assertIn("Critical priority", [c["label"] for c in chips_crit])

    def test_aging_and_expiry_helpers(self) -> None:
        from datetime import datetime, timedelta, timezone  # noqa: E402

        item = _capex_item("capex_age", 10000.0)
        state = approvals._state_entry(approvals._new_record(item))
        self.assertEqual(approvals.compute_aging_days(state), 0)
        self.assertGreaterEqual(approvals.compute_days_to_expiry(state), 13)

        stale_state = dict(state)
        stale_state["created_at"] = (datetime.now(timezone.utc) - timedelta(days=9)).strftime("%Y-%m-%dT%H:%M:%SZ")
        stale_state["expires_at"] = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(approvals.compute_aging_days(stale_state), 9)
        chips = approvals.compute_risk_indicators(item, stale_state)
        self.assertIn("Expires soon", [c["label"] for c in chips])

    def test_origin_labels_distinguish_submissions(self) -> None:
        self.assertEqual(approvals.request_origin_label({"is_submitted": True}), "Submitted proposal")
        self.assertEqual(approvals.request_origin_label({"is_submitted": False}), "System-detected")

    def test_inbox_lifecycle_resubmit_and_withdraw(self) -> None:
        submitter = _ctx("maintenance_capex", "u-m9", "Submitter M")
        reviewer = _ctx("portfolio_exec", "u-e9", "Reviewer E")
        created = approvals.create_submitted_request(
            submitter,
            domain=approvals.DOMAIN_CAPEX,
            property_id="P-42",
            market_name="Dallas",
            title="CapEx — P-42 HVAC",
            justification="Aging HVAC drives maintenance cost.",
            priority="High",
            amount=12000.0,
            category="HVAC Replacement",
            page_path=PAGE_CAPEX,
        )
        req_id = created["id"]

        # separation of duties: the submitter cannot approve their own request
        with self.assertRaises(PermissionError):
            approvals.process_approval_action(submitter, created, "approve", comment="mine", page_path=None)

        # reviewer requests changes (inbox mode: no page binding)
        changed = approvals.process_approval_action(
            reviewer, created, "request_changes", comment="add vendor quotes", page_path=None
        )
        self.assertEqual(changed["status"], approvals.STATUS_CHANGES_REQUESTED)

        # submitter resubmits from the inbox; a comment is mandatory
        with self.assertRaises(ValueError):
            approvals.process_approval_action(submitter, created, "resubmit", comment="", page_path=None)
        resub = approvals.process_approval_action(submitter, created, "resubmit", comment="quotes attached", page_path=None)
        self.assertEqual(resub["status"], approvals.STATUS_PENDING)
        self.assertEqual(resub["current_stage"], 0)

        # submitter withdraws from the inbox
        gone = approvals.process_approval_action(submitter, created, "withdraw", comment="closing", page_path=None)
        self.assertEqual(gone["status"], approvals.STATUS_WITHDRAWN)

        # every lifecycle step is auditable
        actions = [e["action"] for e in approval_store.load_events(req_id)]
        for expected in ("request_created", "request_changes", "resubmit", "withdraw"):
            self.assertIn(expected, actions)

    def test_batch_request_changes_requires_comment(self) -> None:
        exec1 = _ctx("portfolio_exec", "u-e1")
        items = [_capex_item("capex_b1", 12000.0), _capex_item("capex_b2", 14000.0)]

        no_comment = approvals.process_batch_approvals(exec1, items, "", PAGE_CAPEX, action="request_changes")
        self.assertTrue(all("error" in res for _, res in no_comment))

        with_comment = approvals.process_batch_approvals(exec1, items, "please revise", PAGE_CAPEX, action="request_changes")
        self.assertTrue(all("error" not in res for _, res in with_comment))
        for rid, _ in with_comment:
            self.assertEqual(approval_store.load_request(rid)["status"], approvals.STATUS_CHANGES_REQUESTED)


if __name__ == "__main__":
    unittest.main()
