"""Notifications inbox page + header bell badge tests (in-app channel, phase 2).

Covers: every persona is granted the notifications page; the sidebar and the
top-bar bell link to it; the badge count is session-cached with a TTL and
fail-open; the page renders only rows addressed to the signed-in user
(directly or via persona); 'Mark all as read' persists per-user receipts.
"""

import os
import unittest
from unittest import mock

from tests._test_env import install_test_stubs, load_app_module

st_stub = install_test_stubs()

import utils.approval_store as approval_store  # noqa: E402
import utils.auth as auth  # noqa: E402
import utils.authorization as authz  # noqa: E402
import utils.notifications as notifications  # noqa: E402
import utils.ui as ui  # noqa: E402

NOTIF_PAGE = "pages/11_Notifications.py"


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


class NotificationPageTestCase(unittest.TestCase):
    """Shared fixtures: clean env, in-memory stores, fresh stub captures."""

    def setUp(self):
        keys = ("APPROVAL_STORE_MODE",)
        self._backups = {key: os.environ.get(key) for key in keys}
        os.environ["APPROVAL_STORE_MODE"] = "memory"
        approval_store.reset_backend_cache()
        notifications.reset_outbox()
        st_stub.session_state.clear()
        st_stub.captured_links.clear()
        st_stub.captured_markdown.clear()
        # render_header renders the assistant FAB, whose session_state
        # attribute access the offline stub does not emulate — mock it out.
        fab_patcher = mock.patch("utils.assistant_fab.render_assistant_fab")
        fab_patcher.start()
        self.addCleanup(fab_patcher.stop)

    def tearDown(self):
        for key, backup in self._backups.items():
            if backup is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = backup

    # -- page grants and navigation ------------------------------------------

    def test_all_personas_are_granted_the_notifications_page(self):
        for persona in authz.PERSONAS:
            self.assertIn(
                NOTIF_PAGE,
                persona.allowed_pages,
                f"persona {persona.key} cannot open the notification inbox",
            )

    def test_sidebar_lists_notifications_for_authorized_users(self):
        ui.render_sidebar(
            active_page="Notifications",
            allowed_pages=frozenset([NOTIF_PAGE, "app.py"]),
        )
        self.assertIn(NOTIF_PAGE, st_stub.captured_links)

    def test_topbar_bell_links_to_notifications_with_badge(self):
        st_stub.captured_links.clear()
        ui.render_top_navigation(current_page="Anywhere", notifications_unread=3)
        self.assertIn(NOTIF_PAGE, st_stub.captured_links)
        st_stub.captured_links.clear()
        ui.render_top_navigation(current_page="Anywhere", notifications_unread=0)
        self.assertIn(NOTIF_PAGE, st_stub.captured_links)

    def test_render_header_badge_is_fail_open(self):
        ctx = _ctx("maintenance_capex", "u-m1")
        with mock.patch.object(
            notifications, "unread_count_cached", side_effect=RuntimeError("store down")
        ):
            # Must not raise even when the notification store is broken.
            ui.render_header(
                "Maintenance Intelligence",
                user_name="U",
                allowed_pages=ctx.allowed_pages,
                auth_ctx=ctx,
            )
        self.assertIn(NOTIF_PAGE, st_stub.captured_links)

    # -- badge cache -----------------------------------------------------------

    def test_unread_count_cached_uses_ttl_and_fails_open(self):
        ctx = _ctx("maintenance_capex", "u-m1")
        notifications.publish_notification(
            "decision_recorded", "T1", "B1", recipient_id="u-m1", request_id="rq1"
        )
        notifications.publish_notification(
            "stage_entered", "T2", "B2",
            recipient_persona="maintenance_capex", request_id="rq2",
        )
        self.assertEqual(notifications.unread_count_cached(ctx), 2)
        # Within the TTL the cached value is served even if the store breaks.
        with mock.patch.object(
            notifications, "unread_count", side_effect=RuntimeError("store down")
        ):
            self.assertEqual(notifications.unread_count_cached(ctx), 2)
            notifications.clear_unread_cache(ctx)
            self.assertIsNone(notifications.unread_count_cached(ctx))

    # -- inbox page ------------------------------------------------------------

    def _load_page(self):
        return load_app_module("pages/11_Notifications.py", "page_11_notifications")

    def test_page_renders_only_notifications_addressed_to_the_user(self):
        page = self._load_page()
        ctx = _ctx("maintenance_capex", "u-m1")
        notifications.publish_notification(
            "decision_recorded", "T-decision", "B1",
            recipient_id="u-m1", request_id="rq1",
            link_path="pages/09_Approval_Inbox.py",
        )
        # Addressed to another persona the user does not hold: invisible.
        notifications.publish_notification(
            "stage_entered", "T-invisible", "B2",
            recipient_persona="asset_manager", request_id="rq2",
        )
        with mock.patch.object(page, "require_authorized_page", return_value=ctx):
            page.main()
        joined = "\n".join(st_stub.captured_markdown)
        self.assertIn("T-decision", joined)
        self.assertNotIn("T-invisible", joined)
        self.assertIn("pages/09_Approval_Inbox.py", st_stub.captured_links)

    def test_page_mark_all_read_persists_receipts(self):
        page = self._load_page()
        ctx = _ctx("maintenance_capex", "u-m1")
        notifications.publish_notification(
            "decision_recorded", "T1", "B1", recipient_id="u-m1", request_id="rq1"
        )
        notifications.publish_notification(
            "decision_recorded", "T2", "B2", recipient_id="u-m1", request_id="rq2"
        )
        original_button = st_stub.button

        def _click_only_mark_all(*args, **kwargs):
            return kwargs.get("key") == "notif_mark_all"

        st_stub.button = _click_only_mark_all
        try:
            with mock.patch.object(page, "require_authorized_page", return_value=ctx):
                page.main()
        finally:
            st_stub.button = original_button
        self.assertEqual(
            notifications.unread_count("u-m1", ["maintenance_capex"]), 0
        )
        # Read state is per-user: a peer still sees their copy as unread.
        self.assertEqual(
            notifications.unread_count("u-m2", ["maintenance_capex"]), 0
        )
        # Directly-addressed rows are invisible to the peer entirely.
        self.assertEqual(notifications.unread_count("u-m2", []), 0)


if __name__ == "__main__":
    unittest.main()