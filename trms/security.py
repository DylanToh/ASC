from django.utils.cache import add_never_cache_headers

# Content Security Policy
DIRECTIVES = [

    # Deny unspecified resource types
    "default-src 'none'",

    # Prevent unauthorized base URL changes
    "base-uri 'none'",

    # Disable embedded plugin objects
    "object-src 'none'",

    # Prevent framing and clickjacking
    "frame-ancestors 'none'",

    # Restrict form submissions
    "form-action 'self'",

    # Permit local JavaScript only
    "script-src 'self'",

    # Permit local CSS and the existing Bootstrap stylesheet
    "style-src 'self' https://cdn.jsdelivr.net/npm/bootstrap@5.3.9/dist/css/bootstrap.min.css",

    # Permit local images and embedded image resources
    "img-src 'self' data:",

    # Restrict font sources
    "font-src 'self'",

    # Restrict browser network connections
    "connect-src 'self'",

]

POLICY = "; ".join(DIRECTIVES)

def browser_security(get_response):

    def middleware(request):

        response = get_response(request)

        # Enforce Content Security Policy
        response["Content-Security-Policy"] = POLICY

        # Disable unnecessary browser permissions
        response["Permissions-Policy"] = (
            "camera=(), "
            "microphone=(), "
            "geolocation=(), "
            "payment=(), "
            "usb=()"
        )

        # Restrict cross-origin resource access
        response["Cross-Origin-Resource-Policy"] = (
            "same-origin"
        )

        # Prevent caching of HTML pages and downloads
        if (
            response.get(
                "Content-Type",
                ""
            ).startswith("text/html")

            or response.has_header(
                "Content-Disposition"
            )
        ):

            add_never_cache_headers(response)

        return response

    return middleware