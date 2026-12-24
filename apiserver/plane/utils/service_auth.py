# Python imports
import hmac

# Django imports
from django.conf import settings

# Module imports
from plane.db.models import APIToken


def static_api_tokens():
    """
    The accepted static tokens: STATIC_API_TOKEN (the one callers send) and,
    while it is rotated, STATIC_API_TOKEN_FALLBACKS (earlier tokens that stay
    valid until removed), like SECRET_KEY and SECRET_KEY_FALLBACKS.
    """
    tokens = [settings.STATIC_API_TOKEN]
    tokens.extend(getattr(settings, "STATIC_API_TOKEN_FALLBACKS", None) or [])
    return [token for token in tokens if token]


def is_static_token(token):
    """True when token is one of the instance's static tokens"""
    if not token:
        return False
    given = str(token).encode()
    matched = False
    # Compare with every token, so the time taken does not reveal which matched
    for static_token in static_api_tokens():
        matched |= hmac.compare_digest(given, static_token.encode())
    return matched


def service_token_for(token):
    """The active service API token row for token, or None"""
    if not token or is_static_token(token):
        return None
    return (
        APIToken.objects.filter(token=token, is_service=True, is_active=True)
        .select_related("workspace")
        .first()
    )


def is_service_caller(request):
    """True when the request carries the static token or a service API token"""
    token = request.headers.get("X-Api-Key")
    if not token:
        return False
    if is_static_token(token):
        return True
    return service_token_for(token) is not None


def may_provision_workspace(token, slug):
    """
    Who may have a workspace, its default project and memberships created
    on their behalf: the static token for any workspace, a service token
    for its own workspace only.
    """
    if not token or not slug:
        return False
    if is_static_token(token):
        return True
    service_token = service_token_for(token)
    return bool(
        service_token
        and service_token.workspace
        and service_token.workspace.slug == slug
    )
