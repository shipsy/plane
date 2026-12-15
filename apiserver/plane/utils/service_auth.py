# Django imports
from django.conf import settings

# Module imports
from plane.db.models import APIToken


def is_static_token(token):
    """True when token is the instance's static token"""
    return bool(
        token and settings.STATIC_API_TOKEN and token == settings.STATIC_API_TOKEN
    )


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
