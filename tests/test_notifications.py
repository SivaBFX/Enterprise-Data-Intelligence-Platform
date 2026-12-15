"""Notification tests: in-app inbox, email outbox drain, fail-open engine wiring.

Covers the in-app channel (idempotent publish on dedupe_key, recipient-
scoped visibility, per-user read receipts, stage-entered hooks on submit /
advance / resubmit), the durable email outbox (pending rows, system-actor
exclusion), SMTP drain semantics (send / retry with attempt cap / no-recipient
failure / unconfigured SMTP leaves rows pending), SQL shape guards, and the
fail-open engine hooks: decisions, delegations, and stage entries publish
notifications for the right recipient, and a notification failure can never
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

    def _inapp_rows(self):
        return list(notifications._MEM_NOTIFICATIONS.values())

    # -- in-app channel -------------------------------------------------------

    def test_publish_dedupes_on_dedupe_key(self):
        first = notifications.publish_notification(
            "stage_entered", "T", "B",
            recipient_persona="maintenance_capex",
            request_id="rq1", dedupe_key="k1",
        )
        second = notifications.publish_notification(
            "stage_entered", "T", "B",
            recipient_persona="maintenance_capex",
            request_id="rq1", dedupe_key="k1",
        )
        self.assertEqual(first["notification_id"], second["notification_id"])
        self.assertEqual(len(self._inapp_rows()), 1)

        notifications.publish_notification(
            "stage_entered", "T2", "B2",
            recipient_persona="maintenance_capex",
            request_id="rq1", dedupe_key="k2",
        )
        self.assertEqual(len(self._inapp_rows()), 2)

        with self.assertRaises(ValueError):
            notifications.publish_notification("x", "T", "B")
        self.assertIsNone(
            notifications.publish_notification(
                "decision_recorded", "T", "B",
                recipient_id="gold_monitor", request_id="rq9",
            )
        )
        self.assertEqual(len(self._inapp_rows()), 2)

    def test_inapp_sql_shape(self):
        self.assertEqual(notifications._MERGE_NOTIFICATION_SQL.count("?"), 16)
        self.assertEqual(notifications._MERGE_READ_SQL.count("?"), 5)
        validate_mutation_sql(
            notifications._MERGE_NOTIFICATION_SQL,
            (notifications.NOTIFICATIONS_TABLE,),
        )
        validate_mutation_sql(
            notifications._MERGE_READ_SQL, (notifications.READS_TABLE,)
        )
        with self.assertRaises(ValueError):
            validate_mutation_sql(
                notifications._MERGE_READ_SQL, (notifications.OUTBOX_TABLE,)
            )

    def test_inbox_visibility_and_read_state_are_recipient_scoped(self):
        notifications.publish_notification(
            "decision_recorded", "T1", "B1",
            recipient_id="u-m1", request_id="rq1",
        )
        persona_row = notifications.publish_notification(
            "stage_entered", "T2", "B2",
            recipient_persona="maintenance_capex", request_id="rq2",
        )
        notifications.publish_notification(
            "stage_entered", "T3", "B3",
            recipient_persona="market_operations", request_id="rq3",
        )

        rows = notifications.list_inbox_notifications("u-m1", ["maintenance_capex"])
        self.assertEqual({r["title"] for r in rows}, {"T1", "T2"})
        self.assertEqual(notifications.unread_count("u-m1", ["maintenance_capex"]), 2)

        # Same-persona peer sees persona rows only; another persona sees its own.
        rows_peer = notifications.list_inbox_notifications(
            "u-m2", ["maintenance_capex"]
        )
        self.assertEqual({r["title"] for r in rows_peer}, {"T2"})
        rows_other = notifications.list_inbox_notifications(
            "u-m9", ["market_operations"]
        )
        self.assertEqual({r["title"] for r in rows_other}, {"T3"})

        # Read receipts are strictly per-user and never leak across users.
        nid = persona_row["notification_id"]
        self.assertTrue(
            notifications.mark_notification_read(nid, "u-m1", ["maintenance_capex"])
        )
        self.assertFalse(notifications.mark_notification_read(nid, "u-m9", []))
        self.assertEqual(notifications.unread_count("u-m1", ["maintenance_capex"]), 1)
        self.assertEqual(notifications.unread_count("u-m2", ["maintenance_capex"]), 1)

        self.assertEqual(notifications.mark_all_read("u-m2", ["maintenance_capex"]), 1)
        self.assertEqual(notifications.unread_count("u-m2", ["maintenance_capex"]), 0)
        self.assertEqual(notifications.unread_count("u-m1", ["maintenance_capex"]), 1)

    def test_stage_entered_notifies_on_submit_advance_and_resubmit(self):
        ctx_sub = _ctx("maintenance_capex", "u-m1", "Maint One")
        item = approvals.create_submitted_request(
            ctx_sub,
            approvals.DOMAIN_CAPEX,
            property_id="P-1",
            market_name="Dallas",
            title="Roof replacement",
            justification="Leaking into unit 3.",
            amount=30000.0,
            page_path=PAGE_CAPEX,
        )

        def _stage_rows():
            return [
                r for r in self._inapp_rows() if r["category"] == "stage_entered"
            ]

        # Submit: first stage reviewers (operational_review) are notified.
        self.assertEqual(
            {r["recipient_persona"] for r in _stage_rows()}, {"maintenance_capex"}
        )

        # Approve the first stage: the request advances to exec_signoff.
        state = approvals.process_approval_action(
            _ctx("maintenance_capex", "u-r1", "Maint Reviewer"),
            item,
            "approve",
            comment="",
            page_path=PAGE_CAPEX,
        )
        self.assertEqual(state["status"], approvals.STATUS_PENDING)
        self.assertEqual(
            {r["recipient_persona"] for r in _stage_rows()},
            {"maintenance_capex", "portfolio_exec"},
        )

        # Request changes, then resubmit: stage 0 re-entry notifies again.
        approvals.process_approval_action(
            _ctx("portfolio_exec", "u-e1", "Exec One"),
            item,
            "request_changes",
            comment="Need two vendor quotes.",
            page_path=PAGE_CAPEX,
        )
        approvals.process_approval_action(
            ctx_sub,
            item,
            "resubmit",
            comment="Two vendor quotes attached.",
            page_path=PAGE_CAPEX,
        )
        maint_rows = [
            r for r in _stage_rows() if r["recipient_persona"] == "maintenance_capex"
        ]
        self.assertEqual(len(maint_rows), 2)
        # Every stage_entered row links into the approval inbox.
        self.assertTrue(all(r["link_path"] for r in _stage_rows()))

    # -- enqueue (email outbox) ----------------------------------------------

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

    # -- fail-open publish helpers -------------------------------------------

    def test_fail_open_helpers_swallow_publish_errors(self):
        with mock.patch.object(
            notifications, "publish_notification", side_effect=ValueError("boom")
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
        self.assertEqual(self._inapp_rows(), [])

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
        rows = self._inapp_rows()
        decisions = [r for r in rows if r["category"] == "decision_recorded"]
        self.assertEqual(len(decisions), 1)
        row = decisions[0]
        self.assertEqual(row["recipient_id"], "u-m1")
        self.assertEqual(row["request_id"], item["id"])
        self.assertIn("Maint Two", row["body"])
        self.assertIn("Budget cycle closed.", row["body"])
        self.assertEqual(row["link_path"], notifications.APPROVAL_INBOX_LINK)
        # The submission itself also notified the first-stage reviewers.
        self.assertEqual(
            {r["recipient_persona"] for r in rows if r["category"] == "stage_entered"},
            {"maintenance_capex"},
        )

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
        rows = self._inapp_rows()
        decisions = [r for r in rows if r["category"] == "decision_recorded"]
        self.assertEqual(len(decisions), 1)
        self.assertEqual(decisions[0]["recipient_id"], "u-e1")
        self.assertEqual(decisions[0]["request_id"], item["id"])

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
        rows = self._inapp_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["category"], "delegation_granted")
        self.assertEqual(rows[0]["recipient_id"], "u-x")
        self.assertIn("Exec One", rows[0]["body"])
        self.assertIn("$20,000", rows[0]["body"])

        approvals.revoke_delegation(ctx_e1, delegation["delegation_id"])
        rows = self._inapp_rows()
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
            "publish_notification",
            side_effect=ValueError("publish exploded"),
        ):
            state = approvals.process_approval_action(
                _ctx("maintenance_capex", "u-m2", "Maint Two"),
                item,
                "reject",
                comment="Fix vendor first.",
                page_path=PAGE_MAINT,
            )
        self.assertEqual(state["status"], approvals.STATUS_REJECTED)
        self.assertEqual(
            [r for r in self._inapp_rows() if r["category"] == "decision_recorded"],
            [],
        )

    # -- email DeliveryChannel adapter + expiry notices (phase 3) --------

    def test_resolve_delivery_channel_default_none_and_unknown(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NOTIFICATIONS_EMAIL_CHANNEL", None)
            channel = notifications.resolve_delivery_channel()
            self.assertIsInstance(channel, notifications.SmtpDeliveryChannel)
            # Test env has no SMTP host, so the default channel is unconfigured.
            self.assertFalse(channel.is_configured())
        with mock.patch.dict(
            os.environ, {"NOTIFICATIONS_EMAIL_CHANNEL": "none"}, clear=False
        ):
            self.assertIsNone(notifications.resolve_delivery_channel())
        with mock.patch.dict(
            os.environ, {"NOTIFICATIONS_EMAIL_CHANNEL": "carrier-pigeon"}, clear=False
        ):
            self.assertIsNone(notifications.resolve_delivery_channel())

    def test_smtp_delivery_channel_wraps_settings(self):
        settings = {
            "host": "smtp.test",
            "port": 587,
            "user": "u",
            "password": "p",
            "from_address": "a@t",
        }
        channel = notifications.SmtpDeliveryChannel(settings)
        self.assertTrue(channel.is_configured())
        with mock.patch.object(notifications, "_smtp_sender") as sender_factory:
            sender_factory.return_value = mock.Mock(name="smtp_send")
            channel.deliver("to@t", "Subj", "Body")
            sender_factory.assert_called_once_with(settings)
            sender_factory.return_value.assert_called_once_with("to@t", "Subj", "Body")

        unconfigured = notifications.SmtpDeliveryChannel(None)
        with mock.patch.object(notifications, "smtp_settings", return_value=None):
            self.assertFalse(unconfigured.is_configured())
            with self.assertRaises(RuntimeError):
                unconfigured.deliver("to@t", "Subj", "Body")

    def test_drain_delivers_through_resolved_channel(self):
        notifications.reset_outbox()
        notifications.enqueue_notification(
            "decision_recorded", "u-1", "Subj", "Body", recipient_email="u-1@t"
        )
        delivered = []
        channel = mock.Mock(spec=notifications.DeliveryChannel)
        channel.is_configured.return_value = True
        channel.deliver.side_effect = (
            lambda to_email, subject, body: delivered.append((to_email, subject, body))
        )
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NOTIFICATIONS_EMAIL_CHANNEL", None)
            with mock.patch.object(
                notifications, "resolve_delivery_channel", return_value=channel
            ):
                summary = notifications.send_pending_notifications()
        self.assertTrue(summary["smtp_configured"])
        self.assertEqual(summary["sent"], 1)
        self.assertEqual(delivered, [("u-1@t", "Subj", "Body")])

    def test_queue_delegation_expiring_publishes_inapp_row(self):
        notifications.reset_outbox()
        kwargs = {
            "recipient_id": "u-junior",
            "to_user_name": "Junior Reviewer",
            "from_user_name": "Senior Reviewer",
            "domain": approvals.DOMAIN_MAINTENANCE,
            "stage_key": "ops_review",
            "expires_at": "2026-12-17T09:00:00Z",
            "days_left": 2,
            "dedupe_key": "delegation_expiring|dlg-1|u-junior|2026-12-15",
        }
        first = notifications.queue_delegation_expiring(**kwargs)
        rows = [
            r for r in self._inapp_rows() if r["category"] == "delegation_expiring"
        ]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["recipient_id"], "u-junior")
        self.assertIn("expires in 2 days", rows[0]["body"])
        self.assertEqual(rows[0]["link_path"], notifications.APPROVAL_INBOX_LINK)

        # Republishing with the same dedupe key returns the existing row.
        again = notifications.queue_delegation_expiring(**kwargs)
        self.assertEqual(again["notification_id"], first["notification_id"])
        self.assertEqual(
            len([
                r for r in self._inapp_rows()
                if r["category"] == "delegation_expiring"
            ]),
            1,
        )


    def test_sql_read_receipt_binds_every_merge_marker(self):
        # Regression guard for the live UNBOUND_SQL_PARAMETER failure: the
        # reads MERGE carries five '?' markers (two USING + three VALUES) and
        # the databricks-mode call must pass exactly one parameter per marker.
        captured = {}

        def fake_run_mutation(sql, params, allowed_tables=None, **kwargs):
            captured["sql"] = sql
            captured["params"] = list(params)
            return 1

        with mock.patch(
            "utils.approval_store.get_backend", return_value="databricks"
        ), mock.patch.object(
            notifications, "_notification_is_visible", return_value=True
        ), mock.patch.object(
            notifications, "run_mutation", side_effect=fake_run_mutation
        ):
            ok = notifications.mark_notification_read("ntf_1", "u-1")

        self.assertTrue(ok)
        self.assertEqual(captured["sql"], notifications._MERGE_READ_SQL)
        self.assertEqual(captured["sql"].count("?"), 5)
        self.assertEqual(len(captured["params"]), 5)
        self.assertEqual(captured["params"][0], "u-1")
        self.assertEqual(captured["params"][1], "ntf_1")
        self.assertEqual(captured["params"][2], "u-1")
        self.assertEqual(captured["params"][3], "ntf_1")
        self.assertTrue(captured["params"][4])

    def test_sql_publish_binds_every_merge_marker(self):
        # The in-app publish MERGE works live; this guards its 16-parameter
        # call against the same marker/parameter mismatch class.
        captured = {}

        def fake_run_mutation(sql, params, allowed_tables=None, **kwargs):
            captured["sql"] = sql
            captured["params"] = list(params)
            return 1

        with mock.patch(
            "utils.approval_store.get_backend", return_value="databricks"
        ), mock.patch.object(
            notifications, "run_mutation", side_effect=fake_run_mutation
        ):
            row = notifications.publish_notification(
                category="stage_entered",
                title="Stage needs review",
                body="Please review.",
                recipient_id="u-1",
                request_id="req_1",
                dedupe_key="guard|stage_entered|req_1|u-1",
            )

        self.assertIsNotNone(row)
        self.assertEqual(captured["sql"], notifications._MERGE_NOTIFICATION_SQL)
        self.assertEqual(
            captured["sql"].count("?"), len(captured["params"]), 16
        )


if __name__ == "__main__":
    unittest.main()
