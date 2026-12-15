from plane.db.models import APIActivityLog
from plane.utils.service_auth import hash_api_token
from django.urls import resolve

# Never written to the log: they would let a log reader act as the caller.
SECRET_HEADERS = {"x-api-key", "authorization", "cookie", "x-csrftoken"}
# Auth responses carry sign-in codes (magic-generate returns key + token).
SECRET_RESPONSE_PATH_PREFIX = "/auth/"


def redacted_headers(headers):
    return str(
        {
            name: ("[redacted]" if name.lower() in SECRET_HEADERS else value)
            for name, value in headers.items()
        }
    )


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
                APIActivityLog.objects.create(
                    token_identifier=hash_api_token(api_key),
                    path=request.path,
                    method=request.method,
                    query_params=request.META.get("QUERY_STRING", ""),
                    headers=redacted_headers(request.headers),
                    body=(
                        request_body.decode("utf-8") if request_body else None
                    ),
                    response_body=(
                        response.content.decode("utf-8")
                        if response.content
                        and not request.path.startswith(SECRET_RESPONSE_PATH_PREFIX)
                        else None
                    ),
                    response_code=response.status_code,
                    ip_address=request.META.get("REMOTE_ADDR", None),
                    user_agent=request.META.get("HTTP_USER_AGENT", None),
                )

            except Exception as e:
                print(e)
                # If the token does not exist, you can decide whether to log this as an invalid attempt

        return None
