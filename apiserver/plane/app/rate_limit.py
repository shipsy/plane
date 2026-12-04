# Django imports
from django.conf import settings

# Third party imports
from rest_framework.permissions import SAFE_METHODS
from rest_framework.throttling import SimpleRateThrottle

# Module imports
from plane.utils.exception_logger import log_exception

# A user's rate is kept in Redis (through Django's cache) under these keys,
# e.g. "20/minute". The value "off" exempts the user from the default rate.
USER_RATE_OVERRIDE_KEYS = {
    "all": "throttle:user:{user_id}",
    "writes": "throttle:user:writes:{user_id}",
}
RATE_OFF = "off"


def _override_key(user_id, kind):
    return USER_RATE_OVERRIDE_KEYS[kind].format(user_id=user_id)


def get_user_rate_override(user_id, kind="all"):
    return SimpleRateThrottle.cache.get(_override_key(user_id, kind))


def set_user_rate_override(user_id, rate, timeout=None, kind="all"):
    SimpleRateThrottle.cache.set(_override_key(user_id, kind), rate, timeout)


def clear_user_rate_override(user_id, kind="all"):
    SimpleRateThrottle.cache.delete(_override_key(user_id, kind))
    # Forget the requests already counted, so the user is let through at once.
    throttle = THROTTLES_BY_KIND[kind]
    SimpleRateThrottle.cache.delete(
        throttle.cache_format % {"scope": throttle.scope, "ident": user_id}
    )


class PerUserRateThrottle(SimpleRateThrottle):
    """
    Rate-limits every request of a signed-in user of the web app API.

    The rate comes from the user's override in Redis when one is set
    (see the `user_throttle` management command), else from the
    USER_THROTTLE_RATE setting. With neither, the request is not limited.
    Over the limit, DRF answers 429 with a Retry-After header.

    If Redis cannot be reached, requests are let through: a throttle must
    never take the app down.
    """

    scope = "user"
    kind = "all"
    default_rate_setting = "USER_THROTTLE_RATE"

    def __init__(self):
        # The rate is per user, so it is resolved in allow_request, not here
        # (SimpleRateThrottle.__init__ would demand a fixed rate).
        self.rate = None
        self.num_requests = None
        self.duration = None

    def applies_to(self, request):
        return True

    def get_cache_key(self, request, view):
        return self.cache_format % {
            "scope": self.scope,
            "ident": request.user.pk,
        }

    def get_user_rate(self, user_id):
        rate = get_user_rate_override(user_id, self.kind)
        if rate == RATE_OFF:
            return None
        return rate or getattr(settings, self.default_rate_setting, None)

    def allow_request(self, request, view):
        user = getattr(request, "user", None)
        if not (user and user.is_authenticated) or not self.applies_to(request):
            return True

        try:
            rate = self.get_user_rate(user.pk)
            if not rate:
                return True
            self.rate = rate
            self.num_requests, self.duration = self.parse_rate(rate)
            return super().allow_request(request, view)
        except Exception as e:
            log_exception(e)
            return True


class PerUserWriteRateThrottle(PerUserRateThrottle):
    """
    Same as PerUserRateThrottle, but counts only writes (POST, PUT, PATCH,
    DELETE), with its own override and the USER_WRITE_THROTTLE_RATE setting.
    Slows automation that updates tickets one by one, while page loads,
    which are reads, stay unlimited.
    """

    scope = "user_write"
    kind = "writes"
    default_rate_setting = "USER_WRITE_THROTTLE_RATE"

    def applies_to(self, request):
        return request.method not in SAFE_METHODS


THROTTLES_BY_KIND = {
    "all": PerUserRateThrottle,
    "writes": PerUserWriteRateThrottle,
}
