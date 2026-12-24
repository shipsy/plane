# Python imports
from io import StringIO

# Django imports
from django.core.management import CommandError, call_command
from django.test import RequestFactory, TestCase, override_settings

# Third party imports
from rest_framework.test import APIClient

# Module imports
from plane.db.models import User
from plane.license.models import InstanceConfiguration
from plane.license.utils.encryption import decrypt_data, encrypt_data
from plane.utils.service_auth import is_service_caller, is_static_token

OLD_KEY = "old-secret-key-" + "x" * 40
NEW_KEY = "new-secret-key-" + "y" * 40


def revoke(token, **extra):
    return APIClient().post(
        "/api/v1/users/sessions/revoke/",
        {"email": "nobody@shipsy.io"},
        format="json",
        HTTP_X_API_KEY=token,
        **extra,
    )


class StaticApiTokenRotationTest(TestCase):
    """The static token rotates with an overlap, like SECRET_KEY (ISS-299407)"""

    @override_settings(STATIC_API_TOKEN="new-token", STATIC_API_TOKEN_FALLBACKS=["old-token"])
    def test_current_and_fallback_tokens_are_accepted(self):
        self.assertTrue(is_static_token("new-token"))
        self.assertTrue(is_static_token("old-token"))
        self.assertFalse(is_static_token("other-token"))
        self.assertFalse(is_static_token("new-tok"))
        self.assertFalse(is_static_token(""))
        self.assertFalse(is_static_token(None))

    @override_settings(STATIC_API_TOKEN="new-token", STATIC_API_TOKEN_FALLBACKS=[])
    def test_removed_token_is_refused(self):
        self.assertFalse(is_static_token("old-token"))

    @override_settings(STATIC_API_TOKEN=None, STATIC_API_TOKEN_FALLBACKS=[])
    def test_unset_accepts_nothing(self):
        self.assertFalse(is_static_token("anything"))
        request = RequestFactory().get("/", HTTP_X_API_KEY="anything")
        self.assertFalse(is_service_caller(request))

    @override_settings(STATIC_API_TOKEN="new-token,old-token", STATIC_API_TOKEN_FALLBACKS=[])
    def test_static_token_is_one_exact_value(self):
        # A comma-joined value is not split: the fallbacks have their own setting
        self.assertFalse(is_static_token("new-token"))

    @override_settings(STATIC_API_TOKEN="new-token", STATIC_API_TOKEN_FALLBACKS=["old-token"])
    def test_both_tokens_work_on_the_public_api(self):
        User.objects.create(email="admin@shipsy.io", username="admin", is_superuser=True)
        for token in ("new-token", "old-token"):
            self.assertEqual(revoke(token).status_code, 200, token)
        self.assertIn(revoke("wrong-token").status_code, (401, 403))


class SecretKeyRotationTest(TestCase):
    """SECRET_KEY rotates without logging users out or losing settings (ISS-299407)"""

    def make_setting(self, key, plain):
        return InstanceConfiguration.objects.create(
            key=key, value=encrypt_data(plain), is_encrypted=True
        )

    def test_values_encrypted_with_old_key_decrypt_through_fallback(self):
        with override_settings(SECRET_KEY=OLD_KEY):
            encrypted = encrypt_data("smtp-password")

        with override_settings(SECRET_KEY=NEW_KEY, SECRET_KEY_FALLBACKS=[OLD_KEY]):
            self.assertEqual(decrypt_data(encrypted), "smtp-password")

        with override_settings(SECRET_KEY=NEW_KEY, SECRET_KEY_FALLBACKS=[]):
            self.assertEqual(decrypt_data(encrypted), "")

    def test_command_reencrypts_with_new_key(self):
        with override_settings(SECRET_KEY=OLD_KEY):
            self.make_setting("EMAIL_HOST_PASSWORD", "smtp-password")
            self.make_setting("GOOGLE_CLIENT_SECRET", "google-secret")

        with override_settings(SECRET_KEY=NEW_KEY, SECRET_KEY_FALLBACKS=[OLD_KEY]):
            call_command("rotate_secret_key", stdout=StringIO())

        # The old key is no longer needed.
        with override_settings(SECRET_KEY=NEW_KEY, SECRET_KEY_FALLBACKS=[]):
            values = {
                row.key: decrypt_data(row.value)
                for row in InstanceConfiguration.objects.filter(is_encrypted=True)
            }
        self.assertEqual(
            values,
            {"EMAIL_HOST_PASSWORD": "smtp-password", "GOOGLE_CLIENT_SECRET": "google-secret"},
        )

    def test_dry_run_changes_nothing(self):
        with override_settings(SECRET_KEY=OLD_KEY):
            row = self.make_setting("EMAIL_HOST_PASSWORD", "smtp-password")

        with override_settings(SECRET_KEY=NEW_KEY, SECRET_KEY_FALLBACKS=[OLD_KEY]):
            call_command("rotate_secret_key", "--dry-run", stdout=StringIO())

        row.refresh_from_db()
        with override_settings(SECRET_KEY=OLD_KEY, SECRET_KEY_FALLBACKS=[]):
            self.assertEqual(decrypt_data(row.value), "smtp-password")

    def test_command_changes_nothing_when_a_value_is_unreadable(self):
        with override_settings(SECRET_KEY=OLD_KEY):
            readable = self.make_setting("EMAIL_HOST_PASSWORD", "smtp-password")
        with override_settings(SECRET_KEY="some-other-key-" + "z" * 40):
            self.make_setting("GOOGLE_CLIENT_SECRET", "google-secret")
        before = readable.value

        with override_settings(SECRET_KEY=NEW_KEY, SECRET_KEY_FALLBACKS=[OLD_KEY]):
            with self.assertRaises(CommandError):
                call_command("rotate_secret_key", stdout=StringIO())

        readable.refresh_from_db()
        self.assertEqual(readable.value, before)

    def test_sessions_signed_with_old_key_stay_valid(self):
        user = User.objects.create(email="ops@shipsy.io", username="ops")
        client = APIClient()
        with override_settings(SECRET_KEY=OLD_KEY, SECRET_KEY_FALLBACKS=[]):
            client.force_login(user)
            self.assertEqual(client.get("/api/users/me/").status_code, 200)

        with override_settings(SECRET_KEY=NEW_KEY, SECRET_KEY_FALLBACKS=[OLD_KEY]):
            self.assertEqual(client.get("/api/users/me/").status_code, 200)
