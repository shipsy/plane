# Python imports
from io import StringIO

# Django imports
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

# Third party imports
from rest_framework.test import APIClient

# Module imports
from plane.app.rate_limit import get_user_rate_override
from plane.db.models import User

LOCMEM_CACHE = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
}


@override_settings(CACHES=LOCMEM_CACHE, USER_THROTTLE_RATE=None)
class PerUserRateThrottleTest(TestCase):
    """Per-user rate limit on the web app API (INC 21474)"""

    url = "/api/users/me/"

    def setUp(self):
        cache.clear()
        self.user = User.objects.create(email="heavy@shipsy.io", username="heavy")
        self.other = User.objects.create(email="other@shipsy.io", username="other")

    def client_for(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def hit(self, client, times):
        return [client.get(self.url).status_code for _ in range(times)]

    def test_no_limit_without_override_or_default(self):
        self.assertNotIn(429, self.hit(self.client_for(self.user), 10))

    def test_override_limits_only_that_user(self):
        call_command("user_throttle", "set", self.user.email, "3/minute", stdout=StringIO())

        codes = self.hit(self.client_for(self.user), 5)
        self.assertEqual(codes[:3], [200, 200, 200])
        self.assertEqual(codes[3:], [429, 429])

        self.assertNotIn(429, self.hit(self.client_for(self.other), 5))

    def test_throttled_response_has_retry_after(self):
        call_command("user_throttle", "set", self.user.email, "1/minute", stdout=StringIO())
        client = self.client_for(self.user)
        client.get(self.url)
        response = client.get(self.url)
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response)

    @override_settings(USER_THROTTLE_RATE="2/minute")
    def test_default_rate_and_off_exemption(self):
        self.assertEqual(self.hit(self.client_for(self.other), 3)[2], 429)

        call_command("user_throttle", "set", self.user.email, "off", stdout=StringIO())
        self.assertNotIn(429, self.hit(self.client_for(self.user), 5))

    def test_clear_lifts_the_limit_at_once(self):
        call_command("user_throttle", "set", self.user.email, "1/minute", stdout=StringIO())
        client = self.client_for(self.user)
        self.assertEqual(self.hit(client, 2), [200, 429])

        call_command("user_throttle", "clear", self.user.email, stdout=StringIO())
        self.assertIsNone(get_user_rate_override(self.user.pk))
        self.assertEqual(client.get(self.url).status_code, 200)

    def patch(self, client, times):
        return [
            client.patch(self.url, {"first_name": "x"}, format="json").status_code
            for _ in range(times)
        ]

    def test_write_limit_counts_only_writes(self):
        call_command(
            "user_throttle", "set", self.user.email, "2/minute", "--writes", stdout=StringIO()
        )
        client = self.client_for(self.user)

        self.assertEqual(self.patch(client, 3), [200, 200, 429])
        # Reads, like page loads, are not limited by the write rate.
        self.assertNotIn(429, self.hit(client, 10))
        # Other users can still write.
        self.assertNotIn(429, self.patch(self.client_for(self.other), 3))

    @override_settings(USER_WRITE_THROTTLE_RATE="1/minute")
    def test_default_write_rate(self):
        self.assertEqual(self.patch(self.client_for(self.other), 2), [200, 429])

    def test_clear_writes_override(self):
        call_command(
            "user_throttle", "set", self.user.email, "1/minute", "--writes", stdout=StringIO()
        )
        client = self.client_for(self.user)
        self.assertEqual(self.patch(client, 2), [200, 429])

        call_command("user_throttle", "clear", self.user.email, "--writes", stdout=StringIO())
        self.assertIsNone(get_user_rate_override(self.user.pk, "writes"))
        self.assertEqual(self.patch(client, 1), [200])

    def test_command_rejects_bad_input(self):
        with self.assertRaises(CommandError):
            call_command("user_throttle", "set", self.user.email, "fast", stdout=StringIO())
        with self.assertRaises(CommandError):
            call_command("user_throttle", "set", self.user.email, stdout=StringIO())
        with self.assertRaises(CommandError):
            call_command("user_throttle", "set", "nobody@shipsy.io", "5/minute", stdout=StringIO())
