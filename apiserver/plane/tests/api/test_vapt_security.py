# Python imports
import json
import os
from unittest import mock

# Django imports
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

# Third party imports
from rest_framework.test import APIClient

# Module imports
from plane.api.serializers import StateSerializer as V1StateSerializer
from plane.app.serializers import WebhookSerializer
import requests

from plane.bgtasks.webhook_task import (
    deactivate_blocked_webhook,
    post_webhook,
    response_log_fields,
)
from plane.db.models import (
    IssueComment,
    Project,
    ProjectMember,
    State,
    User,
    Webhook,
    WebhookLog,
    Workspace,
    WorkspaceMember,
)
from plane.license.models import Instance
from plane.settings.redis import redis_instance
from plane.utils.html_sanitizer import sanitize_html
from plane.utils.url_validator import (
    BlockedURLError,
    is_blocked_ip,
    validate_outbound_url,
)


INTERNAL_SERVICE_HOST = "ticketing-tool.default.svc.cluster.local"
INTERNAL_SERVICE_IP = "10.100.161.191"
INTERNAL_SERVICE_PREFIX = f"http://{INTERNAL_SERVICE_HOST}:8000/ticketing-tool/"
INTERNAL_SERVICE_URL = f"{INTERNAL_SERVICE_PREFIX}org/issue_notification"


class OutboundURLValidationTest(SimpleTestCase):
    """Webhook SSRF (VAPT 3.1)"""

    def test_internal_destinations_are_blocked(self):
        for url in [
            "http://10.0.0.1/",
            "http://172.16.0.1/",
            "http://192.168.0.1/",
            "http://169.254.169.254/latest/meta-data/",
            "http://127.0.0.1/",
            "http://127.1/",
            "http://0x7f000001/",
            "http://0.0.0.0/",
            "http://[::1]/",
            "http://[::ffff:a00:1]/",
            "http://localhost:80/",
            "http://api.localhost/",
            "ftp://8.8.8.8/",
        ]:
            with self.subTest(url=url):
                with self.assertRaises(BlockedURLError):
                    validate_outbound_url(url)

    def test_public_destination_is_allowed(self):
        self.assertEqual(validate_outbound_url("https://8.8.8.8/hook"), "8.8.8.8")

    def test_blocked_domains(self):
        with self.assertRaises(BlockedURLError):
            validate_outbound_url("https://app.plane.so/", blocked_domains=["plane.so"])

    def test_delivery_revalidates_destination(self):
        with mock.patch("plane.bgtasks.webhook_task.requests.post") as post:
            with self.assertRaises(BlockedURLError):
                post_webhook("http://169.254.169.254/", {}, {})
            post.assert_not_called()

    def test_delivery_does_not_follow_redirects(self):
        with mock.patch("plane.bgtasks.webhook_task.requests.post") as post:
            post_webhook("https://8.8.8.8/hook", {}, {})
            self.assertFalse(post.call_args.kwargs["allow_redirects"])

    def test_nat64_address_of_internal_ip_is_blocked(self):
        self.assertTrue(is_blocked_ip("64:ff9b::a9fe:a9fe"))
        with self.assertRaises(BlockedURLError):
            validate_outbound_url("http://[64:ff9b::a9fe:a9fe]/latest/meta-data/")
        self.assertFalse(is_blocked_ip("64:ff9b::808:808"))

    def test_host_resolving_to_non_public_address_is_blocked(self):
        for ip in [
            "::",
            "64:ff9b::a9fe:a9fe",
            "64:ff9b:1::a9fe:a9fe",
            "2002:a9fe:a9fe::",
            "2001:0:4136:e378:8000:63bf:3fff:fdd2",
            "ff02::1",
            "100::1",
            "::1",
            "fd00::1",
            "fe80::1",
            "::ffff:127.0.0.1",
            "127.0.0.1",
            "10.0.0.1",
            "169.254.169.254",
        ]:
            with self.subTest(ip=ip), mock.patch(
                "plane.utils.url_validator.socket.getaddrinfo",
                return_value=[(10, 1, 6, "", (ip, 443))],
            ), self.assertRaisesMessage(BlockedURLError, "blocked IP address"):
                validate_outbound_url("https://hooks.example.com/x")

    def test_new_ipv6_ranges_are_only_logged(self):
        # Log-only until Mon 4 Jan 2027, revert this commit to enforce
        for ip, allowed in [
            ("::ffff:0:a9fe:a9fe", []),
            ("fec0::1", []),
            ("::7f00:1", []),
            ("2002:a9fe:a9fe::", [INTERNAL_SERVICE_PREFIX]),
            ("2001:0:4136:e378:8000:63bf:3fff:fdd2", [INTERNAL_SERVICE_PREFIX]),
            ("fd00:ec2::254", [INTERNAL_SERVICE_PREFIX]),
        ]:
            with self.subTest(ip=ip), mock.patch(
                "plane.utils.url_validator.socket.getaddrinfo",
                return_value=[(10, 1, 6, "", (ip, 8000))],
            ), self.assertLogs("plane", "ERROR") as logs:
                self.assertEqual(
                    validate_outbound_url(
                        f"{INTERNAL_SERVICE_URL}?token=secret", allowed_urls=allowed
                    ),
                    INTERNAL_SERVICE_HOST,
                )
                self.assertEqual(
                    [record.getMessage() for record in logs.records],
                    [f"SSRF_IPV6_CHECK host={INTERNAL_SERVICE_HOST} address={ip}"],
                )

    def test_host_resolving_to_public_address_is_allowed(self):
        for ip in ["8.8.8.8", "2606:4700::1111", "2001:4860:4860::8888"]:
            with self.subTest(ip=ip), mock.patch(
                "plane.utils.url_validator.socket.getaddrinfo",
                return_value=[(10, 1, 6, "", (ip, 443))],
            ), self.assertNoLogs("plane"):
                self.assertEqual(
                    validate_outbound_url("https://hooks.example.com/x"),
                    "hooks.example.com",
                )

    def test_allow_private_checks_the_embedded_ipv4_address(self):
        for prefix in ["::ffff:", "64:ff9b::"]:
            for ip in ["127.0.0.1", "169.254.169.254"]:
                with self.subTest(ip=prefix + ip):
                    self.assertTrue(is_blocked_ip(prefix + ip, allow_private=True))
            with self.subTest(ip=prefix + INTERNAL_SERVICE_IP):
                self.assertTrue(is_blocked_ip(prefix + INTERNAL_SERVICE_IP))
                self.assertFalse(
                    is_blocked_ip(prefix + INTERNAL_SERVICE_IP, allow_private=True)
                )

    def test_allow_private_still_blocks_special_ipv6_addresses(self):
        for ip in [
            "2002:a9fe:a9fe::",
            "2001:0:4136:e378:8000:63bf:3fff:fdd2",
            "fec0::1",
            "fd00:ec2::254",
            "::ffff:0:a00:1",
            "::7f00:1",
        ]:
            with self.subTest(ip=ip):
                self.assertTrue(is_blocked_ip(ip, allow_private=True))
        for ip in ["10.0.0.1", "fd00::1", "::ffff:10.0.0.1", "64:ff9b::a00:1"]:
            with self.subTest(ip=ip):
                self.assertFalse(is_blocked_ip(ip, allow_private=True))

    def test_dns_failure_is_retried_not_blocked(self):
        with mock.patch(
            "plane.utils.url_validator.socket.getaddrinfo",
            side_effect=__import__("socket").gaierror("temporary failure"),
        ), mock.patch("plane.bgtasks.webhook_task.requests.post") as post:
            with self.assertRaises(requests.ConnectionError):
                post_webhook("https://hooks.example.com/x", {}, {})
            post.assert_not_called()

    def test_serializer_rejects_internal_url(self):
        serializer = WebhookSerializer(data={"url": "http://169.254.169.254/"})
        self.assertFalse(serializer.is_valid())
        self.assertIn("url", serializer.errors)

    def test_allowed_internal_url_matches_scheme_host_port_and_path(self):
        allowed = [INTERNAL_SERVICE_PREFIX]
        with mock.patch(
            "plane.utils.url_validator.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", (INTERNAL_SERVICE_IP, 8000))],
        ):
            with self.assertRaises(BlockedURLError):
                validate_outbound_url(INTERNAL_SERVICE_URL)
            self.assertEqual(
                validate_outbound_url(INTERNAL_SERVICE_URL, allowed_urls=allowed),
                INTERNAL_SERVICE_HOST,
            )
            for url in [
                f"http://{INTERNAL_SERVICE_HOST}:9090/metrics",
                f"http://{INTERNAL_SERVICE_HOST}:8000/health",
                f"http://{INTERNAL_SERVICE_HOST}:8000/ticketing-tool/../health",
                f"https://{INTERNAL_SERVICE_HOST}:8000/ticketing-tool/x",
                f"http://evil.{INTERNAL_SERVICE_HOST}:8000/ticketing-tool/x",
                "http://redis.default.svc.cluster.local:8000/ticketing-tool/x",
            ]:
                with self.subTest(url=url), self.assertRaises(BlockedURLError):
                    validate_outbound_url(url, allowed_urls=allowed)

    def test_allowed_internal_url_still_blocks_loopback_and_metadata(self):
        for ip in ["127.0.0.1", "169.254.169.254", "0.0.0.0", "::1"]:
            with self.subTest(ip=ip), mock.patch(
                "plane.utils.url_validator.socket.getaddrinfo",
                return_value=[(2, 1, 6, "", (ip, 8000))],
            ), self.assertRaises(BlockedURLError):
                validate_outbound_url(
                    INTERNAL_SERVICE_URL, allowed_urls=[INTERNAL_SERVICE_PREFIX]
                )

    @override_settings(WEBHOOK_ALLOWED_INTERNAL_URLS=[INTERNAL_SERVICE_PREFIX])
    def test_allowed_internal_url_is_delivered_and_saved(self):
        with mock.patch(
            "plane.utils.url_validator.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", (INTERNAL_SERVICE_IP, 8000))],
        ), mock.patch("plane.bgtasks.webhook_task.requests.post") as post:
            post_webhook(INTERNAL_SERVICE_URL, {}, {})
            post.assert_called_once()
            serializer = WebhookSerializer(data={"url": INTERNAL_SERVICE_URL})
            serializer.is_valid()
            self.assertNotIn("url", serializer.errors)

    @override_settings(WEBHOOK_ALLOWED_INTERNAL_URLS=[INTERNAL_SERVICE_PREFIX])
    def test_internal_reply_is_not_logged(self):
        response = mock.Mock(headers={"server": "uvicorn"}, text="trace")
        self.assertEqual(
            response_log_fields(INTERNAL_SERVICE_URL, response), ("", "")
        )
        self.assertEqual(
            response_log_fields("https://hooks.example.com/x", response),
            ("{'server': 'uvicorn'}", "trace"),
        )


class HTMLSanitizerTest(SimpleTestCase):
    """Stored XSS (VAPT 3.7)"""

    def test_vapt_payload_is_removed(self):
        payload = ".<iframe srcdoc='&lt;body onload=prompt&lpar;1&rpar;&gt;'>."
        self.assertNotIn("iframe", sanitize_html(payload))

    def test_unsafe_markup_is_removed(self):
        for payload, forbidden in [
            ("<p>hi<script>alert(1)</script></p>", "script"),
            ('<img src="x" onerror="alert(1)">', "onerror"),
            ('<a href="javascript:alert(1)">x</a>', "javascript"),
            ('<a href=" javascript:alert(1)">x</a>', "javascript"),
            ("<svg onload=alert(1)></svg>", "onload"),
            ('<span style="background-image:url(javascript:x)">t</span>', "javascript"),
        ]:
            with self.subTest(payload=payload):
                self.assertNotIn(forbidden, sanitize_html(payload))

    def test_unsafe_mention_link_is_removed(self):
        mention = (
            '<mention-component id="1" target="users" entity_identifier="u1" '
            'redirect_uri="{}"></mention-component>'
        )
        for uri in [
            "javascript:alert(1)",
            " JavaScript:alert(1)",
            "data:text/html,x",
            "//evil.com",
            "/\\evil.example",
        ]:
            with self.subTest(uri=uri):
                self.assertNotIn("redirect_uri", sanitize_html(mention.format(uri)))
        for uri in ["/ws/profile/u1", "https://planedemo.shipsy.io/ws/profile/u1"]:
            with self.subTest(uri=uri):
                self.assertIn(f'redirect_uri="{uri}"', sanitize_html(mention.format(uri)))

    def test_editor_markup_is_kept(self):
        for html in [
            '<p>Hi <mention-component id="abc" label="R" target="users" '
            'entity_identifier="u1" entity_name="user_mention"></mention-component></p>',
            '<image-component src="/api/assets/v2/x.png" id="1" width="35%"></image-component>',
            '<ul data-type="taskList"><li data-type="taskItem" data-checked="true"><p>do</p></li></ul>',
            '<pre><code class="language-python">x=1</code></pre>',
        ]:
            with self.subTest(html=html):
                cleaned = sanitize_html(html)
                for marker in ("mention-component", "image-component", "taskItem", "language-python"):
                    if marker in html:
                        self.assertIn(marker, cleaned)


class WorkspaceFixtureMixin:
    def create_member(self, email, role):
        user = User.objects.create(email=email, username=email.split("@")[0])
        WorkspaceMember.objects.create(workspace=self.workspace, member=user, role=role)
        ProjectMember.objects.create(project=self.project, member=user, role=role)
        return user

    def setUp(self):
        self.owner = User.objects.create(
            email="owner@shipsy.io", username="owner", is_superuser=True
        )
        self.workspace = Workspace.objects.create(
            name="Delta", slug="delta", owner=self.owner
        )
        self.project = Project.objects.create(
            name="TICKET", identifier="TICKET", workspace=self.workspace
        )


class UserSelfServiceFieldsTest(WorkspaceFixtureMixin, TestCase):
    """Self-promotion to super admin (P0.1)"""

    def test_access_control_fields_are_read_only(self):
        user = self.create_member("ops@shipsy.io", 15)
        client = APIClient()
        client.force_authenticate(user)
        response = client.patch(
            "/api/users/me/",
            {
                "is_super_admin": True,
                "hub_codes": ["ALL"],
                "employee_permissions": ["VIEW_NO_HUB_TICKETS_IN_PLANE"],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_super_admin)
        self.assertNotEqual(user.hub_codes, ["ALL"])
        self.assertNotIn("VIEW_NO_HUB_TICKETS_IN_PLANE", user.employee_permissions or [])


class ProtectedStateTest(WorkspaceFixtureMixin, TestCase):
    """Protected states can be unprotected (VAPT 3.6)"""

    def setUp(self):
        super().setUp()
        self.state = State.objects.create(
            name="Closed",
            group="completed",
            project=self.project,
            workspace=self.workspace,
            is_protected=True,
        )

    def test_is_protected_is_read_only(self):
        serializer = V1StateSerializer(
            self.state, data={"is_protected": False}, partial=True
        )
        self.assertTrue(serializer.is_valid())
        serializer.save()
        self.state.refresh_from_db()
        self.assertTrue(self.state.is_protected)

    @override_settings(STATIC_API_TOKEN="service-token")
    def test_v1_patch_of_protected_state_is_forbidden(self):
        member = self.create_member("ops@shipsy.io", 15)
        client = APIClient()
        response = client.patch(
            f"/api/v1/workspaces/delta/projects/{self.project.id}/states/{self.state.id}/",
            {"name": "Renamed", "is_protected": False},
            format="json",
            HTTP_X_API_KEY="service-token",
            HTTP_X_ASSUME_ROLE=member.username,
        )
        self.assertEqual(response.status_code, 403)
        self.state.refresh_from_db()
        self.assertEqual(self.state.name, "Closed")
        self.assertTrue(self.state.is_protected)

    def test_app_patch_of_protected_state_is_forbidden(self):
        member = self.create_member("ops@shipsy.io", 15)
        normal = State.objects.create(
            name="Open", group="backlog", project=self.project, workspace=self.workspace
        )
        client = APIClient()
        client.force_authenticate(member)
        url = f"/api/workspaces/delta/projects/{self.project.id}/states/{{}}/"

        response = client.patch(url.format(self.state.id), {"name": "Renamed"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.state.refresh_from_db()
        self.assertEqual(self.state.name, "Closed")

        # Normal states are still editable
        response = client.patch(url.format(normal.id), {"color": "#ff0000"}, format="json")
        self.assertEqual(response.status_code, 200)


class MemberEmailDisclosureTest(WorkspaceFixtureMixin, TestCase):
    """Members API discloses emails (VAPT 3.10)"""

    def list_members(self, user):
        client = APIClient()
        client.force_authenticate(user)
        response = client.get("/api/workspaces/delta/members/")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_member_does_not_see_emails(self):
        member = self.create_member("ops@shipsy.io", 15)
        self.create_member("other@shipsy.io", 15)
        for row in self.list_members(member):
            self.assertNotIn("email", row["member"])

    def test_admin_sees_emails(self):
        admin = self.create_member("admin@shipsy.io", 20)
        self.assertTrue(all("email" in row["member"] for row in self.list_members(admin)))

    def test_project_member_detail_is_admin_only(self):
        member = self.create_member("ops@shipsy.io", 15)
        admin = self.create_member("admin@shipsy.io", 20)
        other = self.create_member("other@shipsy.io", 15)
        other_pm = ProjectMember.objects.get(project=self.project, member=other)
        url = f"/api/workspaces/delta/projects/{self.project.id}/members/{other_pm.id}/"

        client = APIClient()
        client.force_authenticate(member)
        self.assertEqual(client.get(url).status_code, 403)

        client.force_authenticate(admin)
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["member"]["email"], "other@shipsy.io")


class CommentSanitizationTest(WorkspaceFixtureMixin, TestCase):
    """Stored XSS is removed before comments are saved (VAPT 3.7)"""

    def test_comment_activity_html_is_sanitized(self):
        from plane.bgtasks.issue_activities_task import sanitize_activity_html
        from plane.db.models import IssueActivity

        payload = "<p>hi</p><iframe srcdoc='<body onload=prompt(1)>'></iframe>"
        activities = [
            IssueActivity(field="comment", old_value=payload, new_value=payload),
            IssueActivity(field="description", old_value=None, new_value=payload),
            IssueActivity(field="name", old_value="a<b", new_value="c<d"),
        ]
        sanitize_activity_html(activities)

        self.assertEqual(activities[0].old_value, "<p>hi</p>")
        self.assertEqual(activities[0].new_value, "<p>hi</p>")
        self.assertIsNone(activities[1].old_value)
        self.assertEqual(activities[1].new_value, "<p>hi</p>")
        # Non-HTML fields are untouched
        self.assertEqual(activities[2].new_value, "c<d")

    def test_comment_html_is_sanitized_on_save(self):
        from plane.db.models import Issue

        state = State.objects.create(
            name="Open", group="backlog", project=self.project,
            workspace=self.workspace, default=True,
        )
        issue = Issue.objects.create(
            name="Ticket", project=self.project, workspace=self.workspace, state=state
        )
        comment = IssueComment.objects.create(
            issue=issue,
            project=self.project,
            workspace=self.workspace,
            comment_html="<p>hi</p><iframe srcdoc='<body onload=prompt(1)>'></iframe>",
        )
        comment.refresh_from_db()
        self.assertEqual(comment.comment_html, "<p>hi</p>")


@override_settings(SKIP_ENV_VAR=False, STATIC_API_TOKEN="service-token")
class MagicLoginTrustTest(WorkspaceFixtureMixin, TestCase):
    """Ops Dashboard magic login (P0.3) and self registration (VAPT 3.2)"""

    def setUp(self):
        super().setUp()
        Instance.objects.create(
            instance_name="test",
            instance_id="test-instance",
            current_version="0.23.1",
            last_checked_at=timezone.now(),
            is_setup_done=True,
        )
        self.email = "ops__42@plane-shipsy.com"
        redis_instance().delete(f"magic_{self.email}")

    def generate(self, api_key, **claims):
        return APIClient().post(
            "/auth/magic-generate/",
            {"username": "ops__42", **claims},
            format="json",
            HTTP_X_API_KEY=api_key,
        )

    def sign_in(self, code, **form):
        return self.client.post(
            "/auth/magic-sign-in/",
            {"email": self.email, "code": code, **form},
            HTTP_USER_AGENT="plane/test",
        )

    def test_generate_requires_service_token(self):
        self.assertIn(self.generate("not-a-token").status_code, (401, 403))

    @mock.patch.dict(os.environ, {"ENABLE_SIGNUP": "0"})
    def test_new_employee_can_sign_in_with_signup_disabled(self):
        response = self.generate("service-token", workspace="delta")
        self.assertEqual(response.status_code, 200)
        self.sign_in(response.json()["token"], workspace="delta")
        self.assertTrue(User.objects.filter(email=self.email).exists())

    @mock.patch.dict(os.environ, {"ENABLE_SIGNUP": "0"})
    def test_untrusted_code_cannot_sign_up(self):
        # A code not issued through the service endpoint (e.g. space login)
        redis_instance().set(
            f"magic_{self.email}",
            json.dumps({
                "current_attempt": 0,
                "email": self.email,
                "token": "aaaa-bbbb-cccc",
                "username": "ops__42",
            }),
            ex=600,
        )
        response = self.sign_in("aaaa-bbbb-cccc", workspace="delta")
        self.assertIn("SIGNUP_DISABLED", response.url)
        self.assertFalse(User.objects.filter(email=self.email).exists())

    def test_server_claims_override_form_claims(self):
        Workspace.objects.create(name="Other", slug="other-org", owner=self.owner)
        response = self.generate(
            "service-token",
            workspace="delta",
            is_super_admin=False,
            hub_list=[{"code": "BLR", "name": "Bangalore"}],
        )
        self.sign_in(
            response.json()["token"],
            workspace="other-org",
            is_super_admin="true",
            hub_list=json.dumps([{"code": "ALL", "name": "All"}]),
        )
        user = User.objects.get(email=self.email)
        self.assertFalse(user.is_super_admin)
        self.assertEqual(user.hub_codes, ["BLR"])
        self.assertTrue(
            WorkspaceMember.objects.filter(member=user, workspace__slug="delta").exists()
        )
        self.assertFalse(
            WorkspaceMember.objects.filter(member=user, workspace__slug="other-org").exists()
        )


class BlockedWebhookTest(WorkspaceFixtureMixin, TestCase):
    """Blocked webhook deliveries are explained in the logs (VAPT 3.1)"""

    def test_blocked_webhook_is_logged_and_deactivated(self):
        webhook = Webhook.objects.create(
            workspace=self.workspace, url="https://8.8.8.8/hook", issue=True
        )
        deactivate_blocked_webhook(webhook, "issue", "update", {}, {}, 0)
        webhook.refresh_from_db()
        self.assertFalse(webhook.is_active)
        log = WebhookLog.objects.get(webhook=webhook)
        self.assertIn("blocked", log.response_body)
