"""Cross-site request check for changes made with the session cookie.

A browser sends the session cookie with any request to this site, including one
a page on another site starts. SameSite=Lax keeps it off most of those; this
refuses the rest. A POST, PUT, PATCH or DELETE that carries the session cookie
must name PUBLIC_ORIGIN in its Origin header, or carry Sec-Fetch-Site:
same-origin, or it gets 403 before any route runs.

A request with an API token ("Bearer dum_...") is exempt: it is signed in by
the token alone (get_current_user never reads the cookie when a bearer token is
sent), and a page on another site cannot add that header without the API's
consent. Any other Authorization value gets no exemption.
"""

from fastapi.security.utils import get_authorization_scheme_param
from starlette.datastructures import Headers
from starlette.requests import cookie_parser
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import settings
from app.services.api_tokens import TOKEN_PREFIX as API_TOKEN_PREFIX

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
REFUSED_DETAIL = "This request did not come from this site, so it was refused. Reload the page and try again."


def cross_site_refused(headers: Headers) -> bool:
    """Whether a state-changing request with these headers must be refused."""
    scheme, credentials = get_authorization_scheme_param(headers.get("authorization"))
    if scheme.lower() == "bearer" and credentials.startswith(API_TOKEN_PREFIX):
        return False
    if settings.session_cookie_name not in cookie_parser(headers.get("cookie", "")):
        return False
    if headers.get("sec-fetch-site") == "same-origin":
        return False
    origin = (headers.get("origin") or "").lower()
    return not (settings.PUBLIC_ORIGIN and origin == settings.PUBLIC_ORIGIN)


class OriginCheckMiddleware:
    """Refuses cross-site changes made with the session cookie (see the module)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (scope["type"] == "http" and scope["method"] in UNSAFE_METHODS
                and cross_site_refused(Headers(scope=scope))):
            await JSONResponse({"detail": REFUSED_DETAIL}, status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)
