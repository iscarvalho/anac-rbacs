"""A fixed bearer token for the HTTP transport.

Every MCP client this server targets can send a fixed header: Claude (claude.ai, Desktop and
Code) under a connector's request headers, Cursor in mcp.json. The SDK's own auth support
expects an OAuth authorization server and advertises it to clients, which would send them
looking for a sign-in page that does not exist; a plain header check avoids that.
"""

import hmac
import ipaddress

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from anac_rbacs.settings import Settings


class BearerTokenMiddleware:
    """Rejects every HTTP request without `Authorization: Bearer <token>`."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.expected = token.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Only HTTP requests carry headers; "lifespan" (server start and stop) passes through.
        if scope["type"] == "http" and not self._authorized(Headers(scope=scope)):
            response = JSONResponse(
                {"error": "invalid_token", "error_description": "missing or wrong bearer token"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _authorized(self, headers: Headers) -> bool:
        scheme, _, supplied = headers.get("authorization", "").partition(" ")
        # compare_digest takes as long whether the first or the last character differs, so the
        # response time does not reveal how much of a guess was right.
        return scheme.lower() == "bearer" and hmac.compare_digest(
            supplied.strip().encode(), self.expected
        )


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def required_token(settings: Settings) -> str | None:
    """The token HTTP requests must carry; None only for a server bound to this machine.

    A server reachable from other machines without a token would let anyone with its URL
    spend the embedding API quota, so it refuses to start.
    """
    # An empty value (ANAC_API_TOKEN= copied from .env.example) counts as unset: used as a
    # token, it would accept a bare "Bearer ".
    token = settings.api_token.get_secret_value().strip() if settings.api_token else ""
    if token:
        if len(token) < 16:
            raise SystemExit("ANAC_API_TOKEN must be at least 16 characters long")
        return token
    if is_loopback(settings.host):
        return None
    raise SystemExit(f"ANAC_API_TOKEN must be set to serve HTTP on {settings.host}")
