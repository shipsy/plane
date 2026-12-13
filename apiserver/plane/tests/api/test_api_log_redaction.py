# Python imports
import json

# Django imports
from django.test import SimpleTestCase

# Module imports
from plane.middleware.api_log_middleware import (
    REDACTED,
    redact_body,
    is_auth_path,
    redact_headers,
    token_fingerprint,
)
from plane.utils.analytics_plot import (
    InvalidAnalyticsAxis,
    validate_analytics_axes,
)


class ApiLogRedactionTest(SimpleTestCase):
    def test_fingerprint_is_stable_and_is_not_the_key(self):
        key = "plane_api_0123456789abcdef"
        self.assertEqual(token_fingerprint(key), token_fingerprint(key))
        self.assertNotIn(key, token_fingerprint(key))
        self.assertNotEqual(token_fingerprint(key), token_fingerprint("x"))

    def test_credential_headers_are_redacted(self):
        logged = redact_headers(
            {
                "X-Api-Key": "plane_api_secret",
                "Cookie": "session-id=abc",
                "Authorization": "Bearer abc",
                "Content-Type": "application/json",
            }
        )
        self.assertNotIn("plane_api_secret", logged)
        self.assertNotIn("session-id=abc", logged)
        self.assertNotIn("Bearer abc", logged)
        self.assertIn("application/json", logged)

    def test_key_and_code_are_kept_outside_sign_in_routes(self):
        body = json.dumps(
            {
                "custom_properties": [{"key": "awb", "value": "123"}],
                "code": "E42",
                "api_token": "t",
            }
        ).encode()
        logged = json.loads(redact_body(body))
        self.assertEqual(logged["custom_properties"][0]["key"], "awb")
        self.assertEqual(logged["code"], "E42")
        self.assertEqual(logged["api_token"], REDACTED)
        self.assertTrue(is_auth_path("/auth/magic-generate/"))
        self.assertFalse(is_auth_path("/api/v1/workspaces/x/"))

    def test_deeply_nested_body_is_not_logged(self):
        self.assertEqual(
            redact_body(b"[" * 100000 + b"]" * 100000),
            "[not logged: body is not JSON]",
        )

    def test_credential_values_in_json_bodies_are_redacted(self):
        logged = json.loads(
            redact_body(
                json.dumps(
                    {
                        "key": "magic_user@example.com",
                        "code": "abc-def-ghi",
                        "email": "user@example.com",
                        "nested": [{"password": "p", "name": "n"}],
                        "secret_key": "s",
                        "access_token": "t",
                    }
                ).encode(),
                auth_path=True,
            )
        )
        self.assertEqual(logged["key"], REDACTED)
        self.assertEqual(logged["code"], REDACTED)
        self.assertEqual(logged["secret_key"], REDACTED)
        self.assertEqual(logged["access_token"], REDACTED)
        self.assertEqual(logged["nested"][0]["password"], REDACTED)
        self.assertEqual(logged["nested"][0]["name"], "n")
        self.assertEqual(logged["email"], "user@example.com")

    def test_other_bodies_are_not_stored(self):
        self.assertIsNone(redact_body(b""))
        self.assertIsNone(redact_body(None))
        self.assertNotIn("hunter2", redact_body(b"password=hunter2"))
        self.assertNotIn("x", redact_body(b"\xff\xfe"))


class AnalyticsAxisValidationTest(SimpleTestCase):
    def test_offered_axes_pass(self):
        validate_analytics_axes("state_id", "issue_count")
        validate_analytics_axes("priority", "estimate", "labels__id")
        validate_analytics_axes("created_at", "issue_count", False)

    def test_other_field_paths_are_rejected(self):
        for x_axis, y_axis, segment in (
            ("workspace__api_tokens__token", "issue_count", None),
            ("created_by__password", "issue_count", None),
            ("state_id", "issue_count", "created_by__password"),
            ("state_id", "created_by__password", None),
            ("state_id", "issue_count", "state_id"),
            (False, "issue_count", None),
        ):
            with self.assertRaises(InvalidAnalyticsAxis):
                validate_analytics_axes(x_axis, y_axis, segment)
