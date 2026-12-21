"""Sign-in protection. Fail closed: no mode, no server (see Settings.validate).

bearer  Static tokens you hand out (``label:token``). Compared in constant time,
        stored only as SHA-256 digests in memory. Good for Claude Code, Cursor,
        scripts, and a first deploy.
jwt     Tokens signed by your identity provider (Auth0, Clerk, WorkOS, Keycloak…),
        verified against its JWKS: issuer + audience are mandatory.
github  Full OAuth sign-in (what Claude.ai / ChatGPT custom connectors need).
google  The server is the OAuth authorization server for MCP clients and proxies the
        login to GitHub/Google. An allow-list is mandatory, because "has a GitHub
        account" is not an access policy.
none    Loopback development only.
"""
from __future__ import annotations

import hashlib
import hmac
from typing import Any, Callable

from fastmcp.server.auth import AccessToken, AuthContext, TokenVerifier

from .config import Settings


class StaticBearerVerifier(TokenVerifier):
    """Constant-time comparison against several labelled tokens."""

    def __init__(self, tokens: dict[str, str]):
        super().__init__()
        self._digests = {label: hashlib.sha256(t.encode()).digest() for label, t in tokens.items()}

    async def verify_token(self, token: str) -> AccessToken | None:
        probe = hashlib.sha256(token.encode()).digest()
        hit: str | None = None
        for label, digest in self._digests.items():     # no early exit: same work for every guess
            if hmac.compare_digest(probe, digest):
                hit = label
        if hit is None:
            return None
        return AccessToken(token=token, client_id=hit, scopes=[], expires_at=None,
                           claims={"sub": hit, "auth": "bearer"})


def build_auth(s: Settings) -> Any | None:
    if s.auth_mode == "none":
        return None
    if s.auth_mode == "bearer":
        return StaticBearerVerifier(s.bearer_tokens)
    if s.auth_mode == "jwt":
        from fastmcp.server.auth.providers.jwt import JWTVerifier
        return JWTVerifier(jwks_uri=s.jwks_uri, issuer=s.jwt_issuer, audience=s.jwt_audience,
                           base_url=s.public_url)
    common = dict(client_id=s.oauth_client_id, client_secret=s.oauth_client_secret,
                  base_url=s.public_url, jwt_signing_key=s.oauth_signing_key,
                  allowed_client_redirect_uris=list(s.allowed_redirect_uris) or None)
    if s.auth_mode == "github":
        from fastmcp.server.auth.providers.github import GitHubProvider
        return GitHubProvider(**common)
    from fastmcp.server.auth.providers.google import GoogleProvider
    return GoogleProvider(**common, required_scopes=[
        "openid", "https://www.googleapis.com/auth/userinfo.email"])


def allowlist_check(s: Settings) -> Callable[[AuthContext], bool] | None:
    """Who, among people who can complete the OAuth login, may use the server."""
    if s.auth_mode == "github":
        allowed = set(s.allowed_users)

        def check(ctx: AuthContext) -> bool:
            login = str((ctx.token.claims if ctx.token else {}).get("login") or "").lower()
            return bool(login) and login in allowed
        return check
    if s.auth_mode == "google":
        emails, domains = set(s.allowed_emails), set(s.allowed_email_domains)

        def check(ctx: AuthContext) -> bool:
            c = ctx.token.claims if ctx.token else {}
            email = str(c.get("email") or "").lower()
            if not email or c.get("email_verified") is not True:
                return False
            return email in emails or email.rpartition("@")[2] in domains
        return check
    return None
