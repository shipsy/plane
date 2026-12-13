# Python imports
from types import SimpleNamespace
from unittest import mock

# Django imports
from django.test import RequestFactory, SimpleTestCase, override_settings

# Module imports
from plane.authentication.utils.host import reset_link_base
from plane.authentication.views.app.magic import MagicSignInEndpoint
from plane.utils import service_auth

FORM = ("acme", ["H1"], ["Hub 1"], True, ["x"], True)
NOTHING = ("", None, None, None, None, None)


class ResetLinkBaseTest(SimpleTestCase):
    def request(self, origin):
        return RequestFactory().post("/", HTTP_ORIGIN=origin)

    @override_settings(APP_BASE_URL="https://plane.example.com/")
    def test_configured_url_wins_over_the_origin_header(self):
        self.assertEqual(
            reset_link_base(self.request("https://evil.example")),
            "https://plane.example.com",
        )

    @override_settings(
        APP_BASE_URL=None, CORS_ALLOWED_ORIGINS=["https://plane.example.com"]
    )
    def test_origin_is_used_only_when_it_is_on_the_allow_list(self):
        self.assertEqual(
            reset_link_base(self.request("https://plane.example.com")),
            "https://plane.example.com",
        )
        self.assertIsNone(reset_link_base(self.request("https://evil.example")))

    @override_settings(APP_BASE_URL=None, CORS_ALLOWED_ORIGINS=[])
    def test_no_configuration_means_no_link(self):
        self.assertIsNone(reset_link_base(self.request("https://evil.example")))


class MagicSignInClaimsTest(SimpleTestCase):
    def resolve(self, claims, trusted):
        provider = SimpleNamespace(claims=claims, trusted=trusted)
        return MagicSignInEndpoint().resolve_login_claims(provider, FORM)

    def test_code_requested_by_the_public_provisions_nothing(self):
        self.assertEqual(self.resolve(None, False), NOTHING)

    def test_service_issued_code_without_claims_uses_the_form(self):
        self.assertEqual(self.resolve(None, True), FORM)

    @override_settings(MAGIC_SIGN_IN_REQUIRE_BOUND_CLAIMS=True)
    def test_form_is_ignored_once_bound_claims_are_required(self):
        self.assertEqual(self.resolve(None, True), NOTHING)

    def test_bound_claims_win_over_the_form(self):
        resolved = self.resolve(
            {"workspace": "Globex", "is_super_admin": "false"}, True
        )
        self.assertEqual(resolved[0], "globex")
        self.assertIs(resolved[3], False)
        # fields the caller did not bind still come from the form
        self.assertEqual(resolved[1], FORM[1])
        self.assertEqual(resolved[4], FORM[4])

    def test_untrusted_code_with_claims_ignores_the_form(self):
        resolved = self.resolve({"workspace": "globex"}, False)
        self.assertEqual(resolved, ("globex", None, None, None, None, None))

    @override_settings(MAGIC_SIGN_IN_REQUIRE_BOUND_CLAIMS=True)
    def test_only_bound_claims_once_they_are_required(self):
        resolved = self.resolve({"workspace": "globex"}, True)
        self.assertEqual(resolved, ("globex", None, None, None, None, None))


@override_settings(STATIC_API_TOKEN="static-token")
class WorkspaceProvisioningCallerTest(SimpleTestCase):
    def service_token(self, slug):
        return SimpleNamespace(workspace=SimpleNamespace(slug=slug))

    def test_static_token_may_provision_any_workspace(self):
        self.assertTrue(service_auth.may_provision_workspace("static-token", "acme"))

    def test_no_token_or_no_slug_may_not(self):
        self.assertFalse(service_auth.may_provision_workspace(None, "acme"))
        self.assertFalse(service_auth.may_provision_workspace("static-token", None))

    def test_service_token_only_for_its_own_workspace(self):
        with mock.patch.object(
            service_auth, "service_token_for", return_value=self.service_token("acme")
        ):
            self.assertTrue(service_auth.may_provision_workspace("svc", "acme"))
            self.assertFalse(service_auth.may_provision_workspace("svc", "globex"))

    def test_ordinary_api_key_may_not(self):
        with mock.patch.object(service_auth, "service_token_for", return_value=None):
            self.assertFalse(service_auth.may_provision_workspace("user-key", "acme"))
