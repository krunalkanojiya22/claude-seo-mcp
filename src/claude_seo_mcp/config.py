"""Environment-driven settings. Everything is read once, then validated."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping

AUTH_MODES = ("bearer", "jwt", "github", "google", "none")
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
MIN_TOKEN_LEN = 32


class ConfigError(RuntimeError):
    pass


def _csv(value: str | None) -> tuple[str, ...]:
    return tuple(x.strip() for x in (value or "").split(",") if x.strip())


def _int(env: Mapping[str, str], key: str, default: int, lo: int, hi: int) -> int:
    raw = env.get(key)
    if raw in (None, ""):
        return default
    try:
        val = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be an integer, got {raw!r}") from exc
    if not lo <= val <= hi:
        raise ConfigError(f"{key} must be between {lo} and {hi}, got {val}")
    return val


@dataclass(frozen=True)
class Settings:
    # network
    host: str = "0.0.0.0"
    port: int = 8000
    path: str = "/mcp"
    public_url: str | None = None          # https://seo-mcp.example.com (needed for OAuth)
    allowed_hosts: tuple[str, ...] = ()    # Host header allow-list (DNS-rebinding guard)

    # sign-in
    auth_mode: str = ""
    bearer_tokens: dict[str, str] = field(default_factory=dict)   # label -> token
    jwks_uri: str | None = None
    jwt_issuer: str | None = None
    jwt_audience: str | None = None
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = None
    oauth_signing_key: str | None = None
    allowed_redirect_uris: tuple[str, ...] = ()   # MCP-client callback allow-list (optional)
    allowed_users: tuple[str, ...] = ()    # GitHub logins (github mode)
    allowed_emails: tuple[str, ...] = ()   # Google mode
    allowed_email_domains: tuple[str, ...] = ()

    # behaviour
    tool_prefix: str = "seo_"
    google_api_key: str | None = None
    max_concurrency: int = 6
    browser_concurrency: int = 2
    timeout_s: int = 90
    browser_timeout_s: int = 120
    max_crawl_pages: int = 100
    rate_per_second: float = 5.0
    chromium_sandbox: str = "auto"        # auto | off | require

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        e = os.environ if env is None else env
        tokens: dict[str, str] = {}
        for i, item in enumerate(_csv(e.get("SEO_MCP_BEARER_TOKENS"))):
            label, sep, tok = item.partition(":")
            if not sep:                     # bare token, no label
                label, tok = f"token{i + 1}", item
            tokens[label.strip()] = tok.strip()
        if e.get("SEO_MCP_BEARER_TOKEN"):
            tokens.setdefault("default", e["SEO_MCP_BEARER_TOKEN"].strip())

        s = cls(
            host=e.get("SEO_MCP_HOST", "0.0.0.0"),
            # Railway injects PORT; Fly uses whatever internal_port says.
            port=_int(e, "PORT" if "PORT" in e else "SEO_MCP_PORT", 8000, 1, 65535),
            path=e.get("SEO_MCP_PATH", "/mcp"),
            public_url=(e.get("SEO_MCP_PUBLIC_URL") or "").rstrip("/") or None,
            allowed_hosts=_csv(e.get("SEO_MCP_ALLOWED_HOSTS")),
            auth_mode=(e.get("SEO_MCP_AUTH_MODE") or "").strip().lower(),
            bearer_tokens=tokens,
            jwks_uri=e.get("SEO_MCP_JWKS_URI") or None,
            jwt_issuer=e.get("SEO_MCP_JWT_ISSUER") or None,
            jwt_audience=e.get("SEO_MCP_JWT_AUDIENCE") or None,
            oauth_client_id=e.get("SEO_MCP_OAUTH_CLIENT_ID") or None,
            oauth_client_secret=e.get("SEO_MCP_OAUTH_CLIENT_SECRET") or None,
            oauth_signing_key=e.get("SEO_MCP_OAUTH_SIGNING_KEY") or None,
            allowed_redirect_uris=_csv(e.get("SEO_MCP_ALLOWED_REDIRECT_URIS")),
            allowed_users=tuple(u.lower() for u in _csv(e.get("SEO_MCP_ALLOWED_GITHUB_USERS"))),
            allowed_emails=tuple(u.lower() for u in _csv(e.get("SEO_MCP_ALLOWED_EMAILS"))),
            allowed_email_domains=tuple(
                d.lower().lstrip("@") for d in _csv(e.get("SEO_MCP_ALLOWED_EMAIL_DOMAINS"))),
            tool_prefix=e.get("SEO_MCP_TOOL_PREFIX", "seo_"),
            google_api_key=e.get("GOOGLE_API_KEY") or None,
            max_concurrency=_int(e, "SEO_MCP_MAX_CONCURRENCY", 6, 1, 64),
            browser_concurrency=_int(e, "SEO_MCP_BROWSER_CONCURRENCY", 2, 1, 16),
            timeout_s=_int(e, "SEO_MCP_TIMEOUT_S", 90, 5, 600),
            browser_timeout_s=_int(e, "SEO_MCP_BROWSER_TIMEOUT_S", 120, 10, 600),
            max_crawl_pages=_int(e, "SEO_MCP_MAX_CRAWL_PAGES", 100, 1, 500),
            rate_per_second=float(e.get("SEO_MCP_RATE_PER_SECOND", "5") or 5),
            chromium_sandbox=(e.get("SEO_MCP_CHROMIUM_SANDBOX") or "auto").strip().lower(),
        )
        s.validate()
        return s

    # -- validation: refuse to start in a configuration that is open or half-set
    def validate(self) -> None:
        if self.auth_mode not in AUTH_MODES:
            raise ConfigError(
                "SEO_MCP_AUTH_MODE must be set to one of "
                f"{', '.join(AUTH_MODES[:-1])} (or 'none' for loopback dev only). "
                "The server will not start unauthenticated by default.")
        if self.auth_mode == "none":
            if self.host not in LOOPBACK:
                raise ConfigError("SEO_MCP_AUTH_MODE=none is only allowed when "
                                  "SEO_MCP_HOST is a loopback address.")
        elif self.auth_mode == "bearer":
            if not self.bearer_tokens:
                raise ConfigError("bearer mode needs SEO_MCP_BEARER_TOKEN or "
                                  "SEO_MCP_BEARER_TOKENS ('label:token,label2:token2').")
            for label, tok in self.bearer_tokens.items():
                if "CHANGE_ME" in tok.upper():
                    raise ConfigError(f"bearer token {label!r} is still the .env.example placeholder.")
                if len(tok) < MIN_TOKEN_LEN:
                    raise ConfigError(
                        f"bearer token {label!r} is shorter than {MIN_TOKEN_LEN} "
                        "characters. Generate one with: openssl rand -base64 36")
        elif self.auth_mode == "jwt":
            if not (self.jwks_uri and self.jwt_issuer and self.jwt_audience):
                raise ConfigError("jwt mode needs SEO_MCP_JWKS_URI, SEO_MCP_JWT_ISSUER "
                                  "and SEO_MCP_JWT_AUDIENCE (all three).")
        else:  # github / google
            if not (self.oauth_client_id and self.oauth_client_secret and self.public_url):
                raise ConfigError(f"{self.auth_mode} mode needs SEO_MCP_OAUTH_CLIENT_ID, "
                                  "SEO_MCP_OAUTH_CLIENT_SECRET and SEO_MCP_PUBLIC_URL.")
            if not self.public_url.startswith("https://") and \
                    not self.public_url.startswith("http://localhost"):
                raise ConfigError("SEO_MCP_PUBLIC_URL must be https://…")
            # Any GitHub/Google account can complete the OAuth dance, so an
            # empty allow-list would mean "anyone with an account". Refuse.
            if self.auth_mode == "github" and not self.allowed_users:
                raise ConfigError("github mode needs SEO_MCP_ALLOWED_GITHUB_USERS.")
            if self.auth_mode == "google" and not (self.allowed_emails
                                                    or self.allowed_email_domains):
                raise ConfigError("google mode needs SEO_MCP_ALLOWED_EMAILS and/or "
                                  "SEO_MCP_ALLOWED_EMAIL_DOMAINS.")
        if self.chromium_sandbox not in ("auto", "off", "require"):
            raise ConfigError("SEO_MCP_CHROMIUM_SANDBOX must be auto, off or require.")
        if not self.path.startswith("/"):
            raise ConfigError("SEO_MCP_PATH must start with '/'.")
