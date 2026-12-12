# Python imports
import hashlib
import hmac

# Django imports
from django.conf import settings

# Module imports
from plane.db.models import APIToken


def static_api_tokens():
    """
    The accepted static API tokens. STATIC_API_TOKEN may hold several,
    comma-separated, so a token can be rotated without a cut-over: the first
    is the current one, the rest stay valid until they are removed.
    """
    raw = settings.STATIC_API_TOKEN or ""
    return [token.strip() for token in raw.split(",") if token.strip()]


def is_static_api_token(token):
    """True when token is one of the static API tokens (constant time)."""
    if not token:
        return False
    given = token.encode()
    matched = False
    # Compare against every token, so the time taken does not reveal which.
    for static_token in static_api_tokens():
        matched |= hmac.compare_digest(given, static_token.encode())
    return matched


def hash_api_token(token):
    """A stable, non-reversible id for logging an API token."""
    return "sha256:" + hashlib.sha256(token.encode()).hexdigest()


def is_service_caller(request):
    """True when the request carries the static token or a service API token"""
    token = request.headers.get("X-Api-Key")
    if not token:
        return False
    if is_static_api_token(token):
        return True
    return APIToken.objects.filter(
        token=token, is_service=True, is_active=True
    ).exists()
