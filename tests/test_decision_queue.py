"""Decision Queue: session resolution, audit logging, and state filtering."""

import os
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from tests._test_env import install_test_stubs

st_stub = install_test_stubs()

import utils.approval_store as approval_store  # noqa: E402
import utils.notifications as notifications  # noqa: E402
import utils.persona_views as pv  # noqa: E402


class _FakePersona:
    """Hashable stand-in for PersonaSpec (membership requires hashing)."""

    def __init__(self, key: str, display_name: str, full_title: str):
        self.key = key
        self.display_name = display_name
        self.full_title = full_title

    def __hash__(self):
        return hash(self.key)

    def __eq__(self, other):
        return isinstance(other, _FakePersona) and self.key == other.key


def _fake_auth(persona_key: str = "asset_manager"):
    persona = _FakePersona(
        key=persona_key,
        display_name="Asset Manager",
        full_title="Asset Manager",
    )
    return SimpleNamespace(
        is_authorized=True,
        active_persona=persona,
        authorized_personas={persona},
        identity=SimpleNamespace(cache_key="user-cache-1"),
        allowed_pages={"pages/02_Property_Intelligence.py"},
    ), persona


def _decision_item(item_id: str = "mkt_attention", **overrides):
    base = {
        "id": item_id,
        "title": "Review 2 markets trailing portfolio targets",
        "short_sub": "North, East",
        "owner": "Portfolio Exec · Regional Strategy",
        "badge_1": "Gold Triggered",
        "badge_2": "Market Risk",
        "tone": "warning",
        "summary": "Markets trailed portfolio occupancy targets.",
        "impact": "12 market properties",
        "threshold": "< 85% occ",
        "guardrail": "Rebalance market pricing & operating cost budgets",
        "genie_prompt": "Which markets drive the highest NOI?",
        "page_path": "pages/03_Market_Intelligence.py",
        "page_label": "Open Market Intelligence",
        "df": None,
        "is_actionable": True,
    }
    base.update(overrides)
    return base


class DecisionQueueTest(unittest.TestCase):
    def setUp(self):
        self._recipients_backup = os.environ.get("NOTIFICATIONS_DECISION_RECIPIENTS")
        os.environ.pop("NOTIFICATIONS_DECISION_RECIPIENTS", None)
        os.environ["APPROVAL_STORE_MODE"] = "memory"
        approval_store.reset_backend_cache()
        notifications.reset_outbox()
        st_stub.session_state.clear()

    def tearDown(self):
        if self._recipients_backup is None:
            os.environ.pop("NOTIFICATIONS_DECISION_RECIPIENTS", None)
        else:
            os.environ["NOTIFICATIONS_DECISION_RECIPIENTS"] = self._recipients_backup

    def test_resolved_ids_are_persona_scoped_and_lazy(self):
        first = pv.resolved_decision_ids("asset_manager")
        second = pv.resolved_decision_ids("asset_manager")
        other = pv.resolved_decision_ids("portfolio_exec")
        self.assertIs(first, second)
        self.assertIsNot(first, other)
        self.assertEqual(first, set())

    def test_filter_resolved_decisions(self):
        items = [_decision_item("a"), _decision_item("b")]
        self.assertEqual(len(pv.filter_resolved_decisions("asset_manager", items)), 2)
        pv.resolved_decision_ids("asset_manager").add("a")
        remaining = pv.filter_resolved_decisions("asset_manager", items)
        self.assertEqual([i["id"] for i in remaining], ["b"])

    def test_log_decision_action_appends_audit_event(self):
        auth_ctx, persona = _fake_auth()
        item = _decision_item("mkt_attention")
        ok = pv._log_decision_action(
            auth_ctx, persona, item, "approve", "Sales head", date(2026, 12, 10), "Agreed"
        )
        self.assertTrue(ok)
        events = [e for e in approval_store._MEM_EVENTS if e["domain"] == "decision_queue"]
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["request_id"], "decision_queue::mkt_attention")
        self.assertEqual(event["action"], "approve")
        self.assertEqual(event["to_status"], "approved")
        self.assertEqual(event["actor_persona"], "asset_manager")
        self.assertEqual(event["actor_name"], "Sales head")
        self.assertIn("review_by=10-12-2026", event["comment"])
        self.assertIn("Agreed", event["comment"])

    def test_log_decision_action_survives_store_failure(self):
        auth_ctx, persona = _fake_auth()
        item = _decision_item("capex_overrun")
        with patch.object(approval_store, "append_event", side_effect=RuntimeError("db down")):
            ok = pv._log_decision_action(
                auth_ctx, persona, item, "reject", "Asset Manager", date(2026, 12, 10), ""
            )
        self.assertFalse(ok)

    def test_prepare_persona_state_filters_resolved_and_recounts(self):
        auth_ctx, persona = _fake_auth("asset_manager")
        items = [
            _decision_item("a"),
            _decision_item("b", is_actionable=False),
            _decision_item("c"),
        ]
        fake_builder = lambda ctx: {  # noqa: E731
            "persona_key": "asset_manager",
            "decision_items": list(items),
            "actionable_count": 2,
        }
        with patch.dict(pv._PERSONA_STATE_BUILDERS, {"asset_manager": fake_builder}):
            pv.resolved_decision_ids("asset_manager").add("a")
            state = pv.prepare_persona_decision_state(auth_ctx)
        self.assertEqual([i["id"] for i in state["decision_items"]], ["b", "c"])
        self.assertEqual(state["actionable_count"], 1)

    def test_render_decision_queue_smoke(self):
        auth_ctx, persona = _fake_auth()
        items = [_decision_item("mkt_attention")]
        pv.render_decision_queue(auth_ctx, items)  # must not raise under stubs
        joined = "".join(st_stub.captured_markdown)
        self.assertIn("Action needed", joined)
        self.assertIn("Proposed by Portfolio Exec · Regional Strategy", joined)
        self.assertIn("Rebalance market pricing &amp; operating cost budgets", joined)

    def test_render_decision_queue_skips_resolved_and_unauthorized(self):
        auth_ctx, persona = _fake_auth()
        pv.resolved_decision_ids("asset_manager").add("mkt_attention")
        before = len(st_stub.captured_markdown)
        pv.render_decision_queue(auth_ctx, [_decision_item("mkt_attention")])
        joined = "".join(st_stub.captured_markdown[before:])
        self.assertNotIn("Action needed", joined)

        denied = SimpleNamespace(
            is_authorized=False,
            active_persona=None,
            authorized_personas=set(),
            identity=SimpleNamespace(cache_key="x"),
        )
        before = len(st_stub.captured_markdown)
        pv.render_decision_queue(denied, [_decision_item("mkt_attention")])
        joined = "".join(st_stub.captured_markdown[before:])
        self.assertNotIn("Action needed", joined)
    # -- decision-queue email notifications (outbox) --------------------------

    def _outbox_rows(self):
        return list(notifications._MEM_OUTBOX.values())

    def test_new_decision_proposal_notifies_recipients_once(self):
        auth_ctx, persona = _fake_auth()
        os.environ["NOTIFICATIONS_DECISION_RECIPIENTS"] = '{"asset_manager": ["u-am1"]}'
        item = _decision_item("mkt_attention")
        self.assertEqual(pv._ensure_decision_request(auth_ctx, persona, item), "pending")
        rows = self._outbox_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["category"], "decision_queue_proposal")
        self.assertEqual(rows[0]["recipient_id"], "u-am1")
        self.assertEqual(rows[0]["request_id"], "decision_queue::mkt_attention")
        self.assertIn("Review 2 markets trailing portfolio targets", rows[0]["subject"])
        # Re-render of the same pending proposal does not notify again.
        pv._ensure_decision_request(auth_ctx, persona, item)
        self.assertEqual(len(self._outbox_rows()), 1)
        # Undo/reset re-opens the proposal and notifies again.
        pv._ensure_decision_request(auth_ctx, persona, item, reset=True)
        self.assertEqual(len(self._outbox_rows()), 2)

    def test_decision_proposal_without_recipients_stays_silent(self):
        auth_ctx, persona = _fake_auth()
        self.assertEqual(
            pv._ensure_decision_request(auth_ctx, persona, _decision_item("x")),
            "pending",
        )
        self.assertEqual(self._outbox_rows(), [])
        self.assertTrue(
            pv._log_decision_action(
                auth_ctx, persona, _decision_item("x"), "approve", "Sales head",
                date(2026, 12, 10), "Agreed",
            )
        )
        self.assertEqual(self._outbox_rows(), [])

    def test_decision_signoff_notifies_recipients(self):
        auth_ctx, persona = _fake_auth()
        os.environ["NOTIFICATIONS_DECISION_RECIPIENTS"] = '{"asset_manager": ["u-am1", "u-am2"]}'
        item = _decision_item("capex_overrun")
        ok = pv._log_decision_action(
            auth_ctx, persona, item, "reject", "Asset Manager", date(2026, 12, 10), "Too risky"
        )
        self.assertTrue(ok)
        rows = self._outbox_rows()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["category"] == "decision_queue_resolution" for r in rows))
        self.assertEqual(sorted(r["recipient_id"] for r in rows), ["u-am1", "u-am2"])
        self.assertIn("Rejected", rows[0]["subject"])
        self.assertIn("Asset Manager", rows[0]["body"])
        self.assertIn("Too risky", rows[0]["body"])

    def test_notification_failure_never_breaks_decision_flow(self):
        auth_ctx, persona = _fake_auth()
        os.environ["NOTIFICATIONS_DECISION_RECIPIENTS"] = '{"asset_manager": ["u-am1"]}'
        with patch.object(
            notifications, "enqueue_notification", side_effect=ValueError("outbox down")
        ):
            self.assertEqual(
                pv._ensure_decision_request(auth_ctx, persona, _decision_item("y")),
                "pending",
            )
            self.assertTrue(
                pv._log_decision_action(
                    auth_ctx, persona, _decision_item("y"), "defer", "Asset Manager",
                    date(2026, 12, 10), "",
                )
            )
        self.assertEqual(self._outbox_rows(), [])


if __name__ == "__main__":
    unittest.main()
