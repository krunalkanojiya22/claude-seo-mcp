"""FastMCP server over streamable HTTP, behind sign-in."""
from __future__ import annotations

import logging
import sys

from fastmcp import FastMCP
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import AuthMiddleware
from fastmcp.server.middleware.rate_limiting import RateLimitingMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import __version__
from .auth import allowlist_check, build_auth
from .config import ConfigError, Settings
from .prompts import CREDIT, register_prompts, register_resources
from .runner import Runner
from .tools import register_tools

log = logging.getLogger("claude_seo_mcp")

INSTRUCTIONS = (
    "SEO analysis tools: on-page audit, structured data, page speed / Core Web Vitals, "
    "technical checks, sitemap and crawl, AI-search and agent readiness, content quality. "
    "Tools fetch public URLs only. Prompts carry the claude-seo skill guides; start from the "
    "`seo` prompt if unsure. " + CREDIT + "."
)


def _client_id(_ctx) -> str:
    """Rate-limit per signed-in identity, not one global bucket a single client could drain."""
    tok = get_access_token()
    if tok is None:
        return "anonymous"
    c = tok.claims or {}
    return str(c.get("login") or c.get("email") or c.get("sub") or tok.client_id)


def build_server(settings: Settings | None = None) -> FastMCP:
    s = settings or Settings.from_env()
    middleware = [RateLimitingMiddleware(max_requests_per_second=s.rate_per_second,
                                         burst_capacity=int(s.rate_per_second * 4),
                                         get_client_id=_client_id)]
    check = allowlist_check(s)
    if check:
        middleware.append(AuthMiddleware(auth=check))

    mcp = FastMCP("claude-seo", version=__version__, instructions=INSTRUCTIONS,
                  auth=build_auth(s), middleware=middleware)
    register_tools(mcp, Runner(s), s)
    register_prompts(mcp, s.tool_prefix)
    register_resources(mcp)

    @mcp.custom_route("/healthz", methods=["GET"])      # unauthenticated, reveals nothing
    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    return mcp


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        s = Settings.from_env()
    except ConfigError as exc:
        print(f"claude-seo-mcp: refusing to start: {exc}", file=sys.stderr)
        raise SystemExit(2)
    mcp = build_server(s)
    kwargs = {}
    if s.allowed_hosts:                                  # DNS-rebinding / Host header guard
        kwargs.update(allowed_hosts=list(s.allowed_hosts), host_origin_protection=True)
    log.info("auth=%s listening on %s:%s%s", s.auth_mode, s.host, s.port, s.path)
    mcp.run(transport="http", host=s.host, port=s.port, path=s.path,
            stateless_http=True, show_banner=False, **kwargs)


if __name__ == "__main__":
    main()
