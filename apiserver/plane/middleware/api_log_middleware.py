# Python imports
import hashlib
import json

# Django imports
from django.urls import resolve

# Module imports
from plane.db.models import APIActivityLog

REDACTED = "[redacted]"

# Request headers whose value is a credential
SENSITIVE_HEADERS = frozenset(
    {
        "x-api-key",
        "authorization",
        "proxy-authorization",
        "cookie",
        "x-csrftoken",
    }
)

# JSON keys whose value is a credential, in request and response bodies
SENSITIVE_KEY_PARTS = (
    "password",
    "token",
    "secret",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "session",
)
# Short names that hold a credential only on the sign-in routes; elsewhere
# "key" and "code" are ordinary fields (custom properties, estimate points)
AUTH_PATH_SENSITIVE_KEYS = frozenset({"key", "code", "otp"})


def token_fingerprint(api_key):
    """A stable identifier for a key that cannot be used as the key"""
    digest = hashlib.sha256(str(api_key).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def redact_headers(headers):
    return str(
        {
            name: (REDACTED if name.lower() in SENSITIVE_HEADERS else value)
            for name, value in headers.items()
        }
    )


def _is_sensitive_key(key, auth_path):
    key = str(key).lower()
    if auth_path and key in AUTH_PATH_SENSITIVE_KEYS:
        return True
    return any(part in key for part in SENSITIVE_KEY_PARTS)


def _redact(value, auth_path):
    if isinstance(value, dict):
        return {
            key: (
                REDACTED
                if _is_sensitive_key(key, auth_path)
                else _redact(item, auth_path)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact(item, auth_path) for item in value]
    return value


def is_auth_path(path):
    return str(path or "").startswith("/auth/")


def redact_body(raw, auth_path=False):
    """
    Keep JSON bodies with credential values removed; drop anything else.
    auth_path: the request is for a sign-in route, where "key", "code" and
    "otp" are credentials too.
    """
    if not raw:
        return None
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        return json.dumps(_redact(json.loads(text), auth_path))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return "[not logged: body is not JSON]"


class APITokenLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request_body = request.body
        response = self.get_response(request)
        rewriten_path = self.project_rewiter(request)
        request.path = rewriten_path
        request.path_info = rewriten_path
        resolver_match = resolve(request.path_info)
        request.resolver_match = resolver_match  # Update resolver_match with the new path_info
        request.kwargs = resolver_match.kwargs 
        # print(request.__dict__)
        self.process_request(request, response, request_body)
        return response

    # def process_view(self, request, view_func, view_args, view_kwargs):
    #     path_split  = request.path.split('/')
    #     print(len(path_split))
    #     if len(path_split) <= 6:
    #         return request.path
    #     if request.path.split('/')[6] == 'DEFAULT':
    #         path_parts = request.path.split('/')
    #         view_kwargs['project_id'] = '9f54ba83-aa85-43ce-9ce6-b2968f066e85'
            
        
        return request.path
    def project_rewiter(self, request):
        # Modify `kwargs` as needed
        # path_split  = request.path.split('/')
        # print(len(path_split))
        # if len(path_split) <= 6:
        #     return request.path
        # if request.path.split('/')[6] == 'DEFAULT':
        #     path_parts = request.path.split('/')
        #     path_parts[6] = 'dab178af-a6bb-4bfb-a0a8-ae8fd702b587'
        #     return '/'.join(path_parts)
        
        return request.path
        
        

    def process_request(self, request, response, request_body):
        api_key_header = "X-Api-Key"
        api_key = request.headers.get(api_key_header)
        # If the API key is present, log the request
        if api_key:
            try:
                auth_path = is_auth_path(request.path)
                APIActivityLog.objects.create(
                    token_identifier=token_fingerprint(api_key),
                    path=request.path,
                    method=request.method,
                    query_params=request.META.get("QUERY_STRING", ""),
                    headers=redact_headers(request.headers),
                    body=redact_body(request_body, auth_path),
                    response_body=redact_body(
                        getattr(response, "content", None), auth_path
                    ),
                    response_code=response.status_code,
                    ip_address=request.META.get("REMOTE_ADDR", None),
                    user_agent=request.META.get("HTTP_USER_AGENT", None),
                )

            except Exception as e:
                print(e)
                # If the token does not exist, you can decide whether to log this as an invalid attempt

        return None
