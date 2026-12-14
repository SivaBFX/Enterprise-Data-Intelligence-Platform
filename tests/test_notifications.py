"""Notification outbox tests: enqueue, drain/retry, fail-open hooks, engine wiring.

Covers durable enqueue (pending rows, system-actor exclusion), SMTP drain
semantics (send / retry with attempt cap / no-recipient failure / unconfigured
SMTP leaves rows pending), SQL shape guards, and the fail-open engine hooks:
a rejected / finally-approved request and every delegation grant/revoke enqueue
a notification for the right recipient, and a notification failure can never
block the workflow action itself.
"""

import os
import unittest
from unittest import mock

from tests._test_env import install_test_stubs

st_stub = install_test_stubs()

import utils.approval_store as approval_store  # noqa: E402
import utils.approvals as approvals  # noqa: E402
import utils.auth as auth  # noqa: E402
import utils.authorization as authz  # noqa: E402
import utils.notifications as notifications  # noqa: E402
from utils.database import validate_mutation_sql  # noqa: E402

PAGE_CAPEX = "pages/05_Investment_CapEx.py"
PAGE_MAINT = "pages/04_Maintenance_Intelligence.py"

_NOTIF_ENV_KEYS = (
    "NOTIFICATIONS_SMTP_HOST",
    "NOTIFICATIONS_SMTP_PORT",
    "NOTIFICATIONS_SMTP_USER",
    "NOTIFICATIONS_SMTP_PASSWORD",
    "NOTIFICATIONS_SMTP_FROM_ADDRESS",
    "NOTIFICATIONS_USER_EMAILS",
)


def _ctx(persona_key, user_id, name="Test User"):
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


class NotificationOutboxTestCase(unittest.TestCase):
    """Shared fixtures: fresh in-memory outbox and clean notification env per test."""

    def setUp(self):
        keys = (approvals._STAGE_CONFIG_ENV_VAR, "APPROVAL_STORE_MODE") + _NOTIF_ENV_KEYS
        self._backups = {key: os.environ.get(key) for key in keys}
        os.environ.pop(approvals._STAGE_CONFIG_ENV_VAR, None)
        # Force the in-memory backend so suite-order environment pollution
        # (e.g. DATABRICKS_WAREHOUSE_ID left by other test modules) cannot
        # flip the store or outbox into the Databricks path mid-suite.
        os.environ["APPROVAL_STORE_MODE"] = "memory"
        for key in _NOTIF_ENV_KEYS:
            os.environ.pop(key, None)
        approval_store.reset_backend_cache()
        notifications.reset_outbox()
        st_stub.session_state.clear()

    def tearDown(self):
        for key, backup in self._backups.items():
            if backup is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = backup

    def _outbox_rows(self):
        return notifications.load_pending_notifications(limit=500)

    def _all_outbox_rows(self):
        return [row for row in notifications._MEM_OUTBOX.values()]

    # -- enqueue --------------------------------------------------------------

    def test_enqueue_writes_pending_row(self):
        row = notifications.enqueue_notification(
            "decision_recorded",
            recipient_id="u-m1",
            subject="[Approvals] HVAC — Approved",
            body="Decision: Approved",
            request_id="capex_ntf",
            domain="capex",
        )
        self.assertTrue(row["notification_id"].startswith("ntf_"))
        self.assertEqual(row["status"], notifications.STATUS_PENDING)
        self.assertEqual(row["attempts"], 0)
        pending = self._outbox_rows()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["recipient_id"], "u-m1")

    def test_enqueue_rejects_missing_recipient_and_skips_system_actors(self):
        with self.assertRaises(ValueError):
            notifications.enqueue_notification("x", recipient_id="", subject="s", body="b")
        self.assertIsNone(
            notifications.enqueue_notification(
                "decision_recorded", recipient_id="gold_monitor", subject="s", body="b"
            )
        )
        self.assertEqual(self._outbox_rows(), [])

    def test_outbox_sql_shape(self):
        self.assertEqual(notifications._INSERT_OUTBOX_SQL.count("?"), 14)
        self.assertEqual(notifications._MERGE_OUTBOX_STATUS_SQL.count("?"), 5)
        validate_mutation_sql(
            notifications._INSERT_OUTBOX_SQL, (notifications.OUTBOX_TABLE,)
        )
        validate_mutation_sql(
            notifications._MERGE_OUTBOX_STATUS_SQL, (notifications.OUTBOX_TABLE,)
        )
        with self.assertRaises(ValueError):
            validate_mutation_sql(
                f"DROP TABLE {notifications.OUTBOX_TABLE}",
                (notifications.OUTBOX_TABLE,),
            )

    # -- drain -------------------------------------------------------------

    def test_drain_sends_with_injected_sender(self):
        notifications.enqueue_notification(
            "decision_recorded",
            recipient_id="u-m1",
            recipient_email="u-m1@company.com",
            subject="s1",
            body="b1",
        )
        os.environ["NOTIFICATIONS_USER_EMAILS"] = '{"u-x": "u-x@company.com"}'
        notifications.enqueue_notification(
            "delegation_granted", recipient_id="u-x", subject="s2", body="b2"
        )
        delivered = []
        summary = notifications.send_pending_notifications(
            sender=lambda to, subject, body: delivered.append(to)
        )
        self.assertEqual(summary["sent"], 2)
        self.assertEqual(summary["failed"], 0)
        self.assertEqual(sorted(delivered), ["u-m1@company.com", "u-x@company.com"])
        rows = self._all_outbox_rows()
        self.assertTrue(all(r["status"] == "sent" for r in rows))
        self.assertTrue(all(r["sent_at"] for r in rows))

    def test_drain_without_smtp_leaves_rows_pending(self):
        notifications.enqueue_notification(
            "decision_recorded", recipient_id="u-m1", subject="s", body="b"
        )
        summary = notifications.send_pending_notifications()
        self.assertFalse(summary["smtp_configured"])
        self.assertEqual(summary["sent"], 0)
        self.assertEqual(summary["left_pending"], 1)
        pending = self._outbox_rows()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["status"], notifications.STATUS_PENDING)
        self.assertEqual(pending[0]["attempts"], 0)

    def test_drain_retries_then_parks_as_failed(self):
        notifications.enqueue_notification(
            "decision_recorded",
            recipient_id="u-m1",
            recipient_email="u-m1@company.com",
            subject="s",
            body="b",
        )

        def _boom(to, subject, body):
            raise RuntimeError("smtp down")

        for expected_status in (
            notifications.STATUS_PENDING,
            notifications.STATUS_PENDING,
            notifications.STATUS_FAILED,
        ):
            summary = notifications.send_pending_notifications(sender=_boom)
            rows = self._all_outbox_rows()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["status"], expected_status)
            self.assertIn("RuntimeError", rows[0]["last_error"])
        rows = self._all_outbox_rows()
        self.assertEqual(rows[0]["attempts"], 3)
        self.assertEqual(self._outbox_rows(), [])

    def test_drain_without_recipient_email_marks_failed(self):
        notifications.enqueue_notification(
            "decision_recorded", recipient_id="u-ghost", subject="s", body="b"
        )
        summary = notifications.send_pending_notifications(
            sender=lambda to, subject, body: None
        )
        self.assertEqual(summary["failed"], 1)
        rows = self._all_outbox_rows()
        self.assertEqual(rows[0]["status"], notifications.STATUS_FAILED)
        self.assertIn("email", rows[0]["last_error"].lower())

    # -- fail-open enqueue helpers -------------------------------------------

    def test_fail_open_helpers_swallow_enqueue_errors(self):
        with mock.patch.object(
            notifications, "enqueue_notification", side_effect=ValueError("boom")
        ):
            self.assertIsNone(
                notifications.queue_decision_notice(
                    recipient_id="u-m1",
                    title="T",
                    status_label="Approved",
                    actor_name="A",
                    request_id="rq",
                    domain="capex",
                )
            )
            self.assertIsNone(
                notifications.queue_delegation_granted(
                    to_user_id="u-x",
                    to_user_name="X",
                    from_user_name="A",
                    domain="capex",
                    stage_key="governance_review",
                    scope_desc="market Dallas",
                    limit_desc="no financial limit",
                    expires_desc="permanent reassignment",
                )
            )
        self.assertEqual(self._all_outbox_rows(), [])

    # -- engine hooks ---------------------------------------------------------

    def test_reject_decision_notifies_submitter(self):
        ctx_sub = _ctx("maintenance_capex", "u-m1", "Maint One")
        item = approvals.create_submitted_request(
            ctx_sub,
            approvals.DOMAIN_MAINTENANCE,
            property_id="P-1",
            market_name="Dallas",
            title="Chiller replacement",
            justification="Failed twice this quarter.",
            amount=4500.0,
            page_path=PAGE_MAINT,
        )
        state = approvals.process_approval_action(
            _ctx("maintenance_capex", "u-m2", "Maint Two"),
            item,
            "reject",
            comment="Budget cycle closed.",
            page_path=PAGE_MAINT,
        )
        self.assertEqual(state["status"], approvals.STATUS_REJECTED)
        rows = self._all_outbox_rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["category"], "decision_recorded")
        self.assertEqual(row["recipient_id"], "u-m1")
        self.assertEqual(row["request_id"], item["id"])
        self.assertIn("Maint Two", row["body"])
        self.assertIn("Budget cycle closed.", row["body"])

    def test_final_approval_notifies_submitter(self):
        ctx_sub = _ctx("portfolio_exec", "u-e1", "Exec One")
        item = approvals.create_submitted_request(
            ctx_sub,
            approvals.DOMAIN_CAPEX,
            property_id="P-1",
            market_name="Dallas",
            title="HVAC Replacement",
            justification="Aging system.",
            amount=10000.0,
            page_path=PAGE_CAPEX,
        )
        state = approvals.process_approval_action(
            _ctx("maintenance_capex", "u-m2", "Maint Two"),
            item,
            "approve",
            comment="",
            page_path=PAGE_CAPEX,
        )
        self.assertEqual(state["status"], approvals.STATUS_APPROVED)
        rows = self._all_outbox_rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["recipient_id"], "u-e1")
        self.assertEqual(row["category"], "decision_recorded")
        self.assertEqual(row["request_id"], item["id"])

    def test_delegation_grant_and_revoke_notify_delegate(self):
        ctx_e1 = _ctx("portfolio_exec", "u-e1", "Exec One")
        delegation = approvals.create_delegation(
            ctx_e1,
            domain=approvals.DOMAIN_CAPEX,
            stage_key="governance_review",
            to_user_id="u-x",
            to_user_name="Market Ops",
            scope_type="market",
            scope_value="Dallas",
            max_amount=20000.0,
            expires_at=approvals.delegation_expiry_from_days(7),
            reason="Travel coverage.",
        )
        rows = self._all_outbox_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["category"], "delegation_granted")
        self.assertEqual(rows[0]["recipient_id"], "u-x")
        self.assertIn("Exec One", rows[0]["body"])
        self.assertIn("$20,000", rows[0]["body"])

        approvals.revoke_delegation(ctx_e1, delegation["delegation_id"])
        rows = self._all_outbox_rows()
        self.assertEqual(len(rows), 2)
        revoked = [r for r in rows if r["category"] == "delegation_revoked"]
        self.assertEqual(len(revoked), 1)
        self.assertEqual(revoked[0]["recipient_id"], "u-x")

    def test_notification_failure_never_blocks_the_workflow(self):
        ctx_sub = _ctx("maintenance_capex", "u-m1", "Maint One")
        item = approvals.create_submitted_request(
            ctx_sub,
            approvals.DOMAIN_MAINTENANCE,
            property_id="P-1",
            market_name="Dallas",
            title="Boiler repair",
            justification="No heat.",
            amount=4500.0,
            page_path=PAGE_MAINT,
        )
        with mock.patch.object(
            notifications,
            "enqueue_notification",
            side_effect=ValueError("outbox exploded"),
        ):
            state = approvals.process_approval_action(
                _ctx("maintenance_capex", "u-m2", "Maint Two"),
                item,
                "reject",
                comment="Fix vendor first.",
                page_path=PAGE_MAINT,
            )
        self.assertEqual(state["status"], approvals.STATUS_REJECTED)
        self.assertEqual(self._all_outbox_rows(), [])


if __name__ == "__main__":
    unittest.main()
