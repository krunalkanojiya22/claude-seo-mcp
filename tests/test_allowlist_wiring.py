"""A user who *can* sign in (valid OAuth token) but is not on the allow-list must be refused
by the real server middleware. Only the identity provider is faked; everything else is real."""
import asyncio, threading, time

import httpx, pytest, uvicorn
from fastmcp import Client
from fastmcp.server.auth import AccessToken, TokenVerifier

import claude_seo_mcp.server as server
from claude_seo_mcp.config import Settings
from conftest import free_port


class FakeIdP(TokenVerifier):
    USERS = {"tok-me": {"login": "me"}, "tok-mallory": {"login": "mallory"}}

    async def verify_token(self, token):
        claims = self.USERS.get(token)
        return AccessToken(token=token, client_id="x", scopes=[], claims=claims) if claims else None


@pytest.fixture()
def gh_server(monkeypatch):
    monkeypatch.setattr(server, "build_auth", lambda s: FakeIdP())
    s = Settings.from_env({"SEO_MCP_AUTH_MODE": "github", "SEO_MCP_OAUTH_CLIENT_ID": "a",
        "SEO_MCP_OAUTH_CLIENT_SECRET": "b", "SEO_MCP_PUBLIC_URL": "https://x.example.com",
        "SEO_MCP_ALLOWED_GITHUB_USERS": "me"})
    mcp = server.build_server(s)
    port = free_port()
    srv = uvicorn.Server(uvicorn.Config(mcp.http_app(path="/mcp", stateless_http=True),
                                        host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=srv.run, daemon=True); t.start()
    for _ in range(100):
        if srv.started: break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    srv.should_exit = True; t.join(5)


def test_allowed_user_sees_and_calls_tools(gh_server):
    async def go():
        async with Client(gh_server, auth="tok-me") as c:
            names = [t.name for t in await c.list_tools()]
            r = await c.call_tool("seo_google_updates", {"limit": 1})
            return names, r.structured_content
    names, res = asyncio.run(go())
    assert len(names) == 24 and "count" in res


def test_signed_in_but_not_allowed_is_denied(gh_server):
    async def go():
        async with Client(gh_server, auth="tok-mallory") as c:
            tools = await c.list_tools()
            prompts = await c.list_prompts()
            res = await c.list_resources()
            try:
                await c.call_tool("seo_google_updates", {"limit": 1})
                called = True
            except Exception:
                called = False
            return tools, prompts, res, called
    tools, prompts, res, called = asyncio.run(go())
    assert tools == [] and prompts == [] and res == []     # nothing is even listed
    assert called is False


def test_unknown_token_is_401(gh_server):
    r = httpx.post(gh_server, json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                   headers={"Authorization": "Bearer tok-evil", "Accept": "application/json, text/event-stream"})
    assert r.status_code == 401
