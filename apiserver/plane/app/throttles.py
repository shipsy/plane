# Python imports
import os

# Third party imports
from rest_framework.throttling import SimpleRateThrottle

# Comma-separated user ids to throttle, or "*" for every user. Empty = off.
THROTTLED_USER_IDS = {
    user_id.strip()
    for user_id in os.environ.get("THROTTLED_USER_IDS", "").split(",")
    if user_id.strip()
}


class WebUserWriteThrottle(SimpleRateThrottle):
    """
    Rate-limits writes (POST/PATCH/PUT/DELETE) made from a web session,
    per user, for the users listed in THROTTLED_USER_IDS. Reads are never
    throttled. Counts live in the default cache (Redis), so the limit holds
    across all API pods.
    """

    scope = "web_user_write"
    rate = os.environ.get("WEB_USER_WRITE_RATE", "30/minute")

    def get_cache_key(self, request, view):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None

        if not request.user or not request.user.is_authenticated:
            return None

        if (
            "*" not in THROTTLED_USER_IDS
            and str(request.user.id) not in THROTTLED_USER_IDS
        ):
            return None

        return self.cache_format % {
            "scope": self.scope,
            "ident": request.user.id,
        }
