import asyncio, subprocess, sys, time
import httpx, pytest
from conftest import ROOT, TOKEN, free_port, start_server

from claude_seo_mcp.auth import StaticBearerVerifier, allowlist_check
from claude_seo_mcp.config import ConfigError, Settings

INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
HDRS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


# ---- over real HTTP -----------------------------------------------------------------
def test_no_token_is_rejected(bearer_server):
    r = httpx.post(bearer_server + "/mcp", json=INIT, headers=HDRS)
    assert r.status_code == 401
    assert "bearer" in r.headers.get("www-authenticate", "").lower()


@pytest.mark.parametrize("hdr", ["Bearer nope", "Bearer " + "x" * 40, "Basic abc", TOKEN])
def test_bad_credentials_rejected(bearer_server, hdr):
    r = httpx.post(bearer_server + "/mcp", json=INIT, headers={**HDRS, "Authorization": hdr})
    assert r.status_code == 401


def test_good_token_gets_in(bearer_server):
    from fastmcp import Client

    async def go():
        async with Client(bearer_server + "/mcp", auth=TOKEN) as c:
            return [t.name for t in await c.list_tools()], len(await c.list_prompts())
    tools, prompts = asyncio.run(go())
    assert "seo_page_audit" in tools and len(tools) == 24 and prompts == 19


def test_second_token_also_works_and_unlisted_does_not(bearer_server):
    r = httpx.post(bearer_server + "/mcp", json=INIT, headers={**HDRS, "Authorization": "Bearer " + "b" * 40})
    assert r.status_code == 200
    r = httpx.post(bearer_server + "/mcp", json=INIT, headers={**HDRS, "Authorization": "Bearer " + "c" * 40})
    assert r.status_code == 401


def test_health_is_open_and_minimal(bearer_server):
    r = httpx.get(bearer_server + "/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_other_paths_not_open(bearer_server):
    for path in ("/", "/mcp/", "/sse", "/admin"):
        assert httpx.get(bearer_server + path, headers={"Accept": "text/event-stream"}).status_code in (401, 404, 405, 307)


# ---- refuse to start open -----------------------------------------------------------
@pytest.mark.parametrize("env,needle", [
    ({}, "SEO_MCP_AUTH_MODE"),
    ({"SEO_MCP_AUTH_MODE": "bearer"}, "TOKEN"),
    ({"SEO_MCP_AUTH_MODE": "bearer", "SEO_MCP_BEARER_TOKEN": "short"}, "shorter than 32"),
    ({"SEO_MCP_AUTH_MODE": "bearer", "SEO_MCP_BEARER_TOKEN": "CHANGE_ME_at_least_32_characters_long_xxxxxxxx"}, "placeholder"),
    ({"SEO_MCP_AUTH_MODE": "none", "SEO_MCP_HOST": "0.0.0.0"}, "loopback"),
    ({"SEO_MCP_AUTH_MODE": "github", "SEO_MCP_OAUTH_CLIENT_ID": "a", "SEO_MCP_OAUTH_CLIENT_SECRET": "b",
      "SEO_MCP_PUBLIC_URL": "https://x.example.com"}, "ALLOWED_GITHUB_USERS"),
    ({"SEO_MCP_AUTH_MODE": "google", "SEO_MCP_OAUTH_CLIENT_ID": "a", "SEO_MCP_OAUTH_CLIENT_SECRET": "b",
      "SEO_MCP_PUBLIC_URL": "https://x.example.com"}, "ALLOWED_EMAIL"),
    ({"SEO_MCP_AUTH_MODE": "github", "SEO_MCP_OAUTH_CLIENT_ID": "a", "SEO_MCP_OAUTH_CLIENT_SECRET": "b",
      "SEO_MCP_PUBLIC_URL": "http://insecure.example.com", "SEO_MCP_ALLOWED_GITHUB_USERS": "me"}, "https"),
    ({"SEO_MCP_AUTH_MODE": "jwt"}, "JWKS_URI"),
    ({"SEO_MCP_AUTH_MODE": "magic"}, "SEO_MCP_AUTH_MODE"),
])
def test_refuses_to_start(env, needle):
    proc, _ = start_server({"SEO_MCP_HOST": "127.0.0.1", **env} if "SEO_MCP_HOST" not in env else env)
    out, err = proc.communicate(timeout=20)
    assert proc.returncode == 2, (out, err)
    assert "refusing to start" in err and needle in err


# ---- allow-list for OAuth modes -----------------------------------------------------
class Ctx:
    def __init__(self, claims): 
        from fastmcp.server.auth import AccessToken
        self.token = AccessToken(token="t", client_id="c", scopes=[], claims=claims) if claims is not None else None
        self.component = None


def gh(users): return Settings.from_env({"SEO_MCP_AUTH_MODE": "github", "SEO_MCP_OAUTH_CLIENT_ID": "a",
    "SEO_MCP_OAUTH_CLIENT_SECRET": "b", "SEO_MCP_PUBLIC_URL": "https://x.example.com", "SEO_MCP_ALLOWED_GITHUB_USERS": users})

def goog(**kw): return Settings.from_env({"SEO_MCP_AUTH_MODE": "google", "SEO_MCP_OAUTH_CLIENT_ID": "a",
    "SEO_MCP_OAUTH_CLIENT_SECRET": "b", "SEO_MCP_PUBLIC_URL": "https://x.example.com", **kw})


def test_github_allowlist():
    chk = allowlist_check(gh("Krunal, ada"))
    assert chk(Ctx({"login": "krunal"})) and chk(Ctx({"login": "ADA"}))
    assert not chk(Ctx({"login": "mallory"}))
    assert not chk(Ctx({})) and not chk(Ctx({"login": ""})) and not chk(Ctx(None))


def test_google_allowlist_needs_verified_email():
    chk = allowlist_check(goog(SEO_MCP_ALLOWED_EMAILS="a@x.com", SEO_MCP_ALLOWED_EMAIL_DOMAINS="corp.com"))
    assert chk(Ctx({"email": "a@x.com", "email_verified": True}))
    assert chk(Ctx({"email": "z@corp.com", "email_verified": True}))
    assert not chk(Ctx({"email": "a@x.com", "email_verified": False}))      # unverified
    assert not chk(Ctx({"email": "a@x.com"}))
    assert not chk(Ctx({"email": "evil@corp.com.attacker.io", "email_verified": True}))
    assert not chk(Ctx({"email": "me@notcorp.com", "email_verified": True}))


def test_oauth_server_advertises_discovery_and_still_401s():
    """github mode: Claude.ai-style clients discover OAuth endpoints; /mcp stays closed."""
    proc, port = start_server({"SEO_MCP_AUTH_MODE": "github", "SEO_MCP_OAUTH_CLIENT_ID": "id",
        "SEO_MCP_OAUTH_CLIENT_SECRET": "secret", "SEO_MCP_PUBLIC_URL": "http://localhost:%d" % 0,
        "SEO_MCP_ALLOWED_GITHUB_USERS": "me"})
    proc.kill(); proc.wait()
    port = free_port()
    proc, _ = start_server({"SEO_MCP_AUTH_MODE": "github", "SEO_MCP_OAUTH_CLIENT_ID": "id",
        "SEO_MCP_OAUTH_CLIENT_SECRET": "secret", "SEO_MCP_PUBLIC_URL": f"http://localhost:{port}",
        "SEO_MCP_ALLOWED_GITHUB_USERS": "me"}, port=port)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                httpx.get(base + "/healthz", timeout=0.5); break
            except httpx.HTTPError: time.sleep(0.1)
        assert httpx.post(base + "/mcp", json=INIT, headers=HDRS).status_code == 401
        meta = httpx.get(base + "/.well-known/oauth-authorization-server").json()
        assert meta["authorization_endpoint"].endswith("/authorize") and "registration_endpoint" in meta
        assert httpx.get(base + "/.well-known/oauth-protected-resource/mcp").status_code == 200
    finally:
        proc.terminate(); proc.wait(5)


# ---- unit ---------------------------------------------------------------------------
def test_static_verifier_unit():
    v = StaticBearerVerifier({"a": "A" * 40, "b": "B" * 40})
    r = asyncio.run(v.verify_token("A" * 40)); assert r and r.client_id == "a"
    assert asyncio.run(v.verify_token("A" * 39)) is None
    assert asyncio.run(v.verify_token("")) is None


def test_rate_limit_is_per_identity_not_global(bearer_server):
    """bob hammering the server gets throttled; alice, a different identity, is unaffected."""
    def hit(tok, i=1):
        return httpx.post(bearer_server + "/mcp", json={"jsonrpc": "2.0", "id": i, "method": "tools/list"},
                          headers={**HDRS, "Authorization": "Bearer " + tok}).text
    bob = [hit("b" * 40, i) for i in range(80)]
    assert any("Rate limit" in t for t in bob), "bob was never throttled"
    assert "Rate limit" not in hit(TOKEN)
