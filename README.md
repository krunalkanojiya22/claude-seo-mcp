# claude-seo-mcp

An MCP server (FastMCP, streamable HTTP, sign-in protected) that exposes the analysis scripts of
[**claude-seo**](https://github.com/AgriciDaniel/claude-seo) as **24 tools**, its skill guides as
**19 prompts**, and its reference files as **resources**.

> **Credit.** The analysis logic and the skill guides are the work of **Daniel Agrici
> ([AgriciDaniel](https://github.com/AgriciDaniel))**, MIT licensed. They are vendored unmodified
> under `src/claude_seo_mcp/vendor/claude_seo/` (pinned: see `UPSTREAM.json`); see
> [NOTICE.md](NOTICE.md). This repository adds the MCP layer, sign-in, and packaging.

What maps to what, and what was deliberately left out (with reasons): [docs/MAPPING.md](docs/MAPPING.md).

## Run locally

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e .
playwright install chromium           # only for seo_render_page / seo_screenshot / seo_agent_ux
export SEO_MCP_AUTH_MODE=bearer SEO_MCP_BEARER_TOKEN="$(openssl rand -base64 36)"
claude-seo-mcp                        # http://localhost:8000/mcp
```

The server **will not start** without a sign-in mode (see below). There is no default-open setting.

Connect Claude Code:
```bash
claude mcp add --transport http claude-seo http://localhost:8000/mcp \
  --header "Authorization: Bearer $SEO_MCP_BEARER_TOKEN"
```

## Sign-in

| `SEO_MCP_AUTH_MODE` | For | How people sign in | Gate |
|---|---|---|---|
| `bearer` | Claude Code, Cursor, scripts, first deploy | `Authorization: Bearer <token>` | tokens in `SEO_MCP_BEARER_TOKENS` (`label:token,…`, ≥ 32 chars, constant-time compare, held as SHA-256) |
| `github` | Claude.ai / ChatGPT custom connectors | OAuth in the browser (the server is the OAuth authorization server for MCP clients, and proxies to GitHub) | **`SEO_MCP_ALLOWED_GITHUB_USERS` is mandatory** |
| `google` | same, Google accounts | OAuth | **`SEO_MCP_ALLOWED_EMAILS` and/or `SEO_MCP_ALLOWED_EMAIL_DOMAINS` mandatory**; email must be verified |
| `jwt` | You already run an IdP (Auth0, Clerk, WorkOS, Keycloak…) | IdP-issued JWT | JWKS + issuer + audience all mandatory |
| `none` | Local dev only | – | refuses to start unless `SEO_MCP_HOST` is loopback |

Why the allow-lists are mandatory: with GitHub/Google OAuth *anyone with an account* can finish the
login. The allow-list is enforced by server middleware on every list/call/get, so a signed-in but
unlisted user sees no tools, prompts or resources (tested over real HTTP).

OAuth setup: create a GitHub OAuth App (or Google OAuth client) with callback
`https://<your-host>/auth/callback`, then set `SEO_MCP_PUBLIC_URL`, `SEO_MCP_OAUTH_CLIENT_ID`,
`SEO_MCP_OAUTH_CLIENT_SECRET`, and a stable random `SEO_MCP_OAUTH_SIGNING_KEY`. Registered clients
are kept in memory unless you give FastMCP a client store, so connectors may need to reconnect
after a redeploy. Claude.ai connectors need an OAuth mode; a bearer token cannot be entered there.

Also on: per-identity rate limit, `/healthz` is the only open route (returns `{"status":"ok"}`),
optional Host-header allow-list (`SEO_MCP_ALLOWED_HOSTS`), stateless HTTP (no session state to lose
on restart or scale-to-zero).

## Run locally with Docker

```bash
./run-local.sh        # creates .env with a random token on first run, builds, starts, prints the connect command
docker compose logs -f
docker compose down
```
Serves `http://127.0.0.1:8080/mcp` (loopback only; change with `SEO_MCP_LOCAL_PORT`). Settings come
from `./.env` (git-ignored); with no `.env` or token the container refuses to start rather than
run open. The compose file runs the image with a read-only filesystem, all capabilities dropped,
`no-new-privileges`, 2 GB memory and a 1 GB `/dev/shm` for Chromium.

The tools refuse private and loopback addresses, so a site on your own machine is blocked by
default. To audit one, add `CLAUDE_SEO_LOCAL_TARGETS=host.docker.internal:3000` to `.env`, restart, then audit `http://host.docker.internal:3000/`. Upstream
honours only the named host:port, only for the first URL, never for redirects or subresources.

## Deploy (Railway / Fly.io)

One `Dockerfile` serves both: Python 3.13-slim, Chromium headless shell + system libraries
installed by Playwright, runs as non-root UID 10001, health check on `/healthz`.

**Railway**: new project → deploy from this repo (`railway.json` selects the Dockerfile) → set
variables from `.env.example` (at minimum `SEO_MCP_AUTH_MODE` and its credentials; Railway injects
`PORT`) → generate a domain. Give the service ≥ 1 GB RAM.

**Fly.io**:
```bash
fly launch --no-deploy --copy-config          # edit app name in fly.toml first
fly secrets set SEO_MCP_AUTH_MODE=bearer SEO_MCP_BEARER_TOKENS="alice:$(openssl rand -base64 36)"
fly deploy
```
`fly.toml` sets a 2 GB VM, scale-to-zero, and the health check.

### Browser notes
- `seo_render_page`, `seo_screenshot` and `seo_agent_ux` use headless Chromium. All of its traffic goes
  through upstream's local egress guard, which re-validates every hop and pins DNS, so a page can't
  redirect the browser to an internal address.
- Chromium's own sandbox needs user namespaces, which most PaaS containers forbid. With
  `SEO_MCP_CHROMIUM_SANDBOX=auto` (default) the sandbox is tried first and, if the host refuses, the
  render proceeds **without** it (upstream logs a warning on the script's stderr). When I ran the image
  in a container here, the sandbox could not start and `auto` did fall back; `require` then refused to
  render, as intended. Expect the same on Railway; Fly's microVMs may differ. `require` makes the
  fallback a hard error; `off` skips the attempt. The container boundary, non-root user and the secret-free child environment
  are what remain in the fallback case; keep `SEO_MCP_BROWSER_CONCURRENCY` low.
- If renders crash on heavy pages inside a small `/dev/shm`, raise the memory of the VM/service.

## Tools

Everything is read-only (`readOnlyHint`). Tools that take a URL fetch it through upstream's
`url_safety` module (private/loopback/metadata addresses refused, DNS pinned, redirects re-checked).
Every URL is also schema-checked as `http(s)://…` so it can never be read as a command-line flag.
Scripts run in a subprocess with a timeout (whole process group killed), a private temp dir as
`HOME`, and an allow-listed environment: **OAuth secrets and bearer tokens are never visible to the
process that parses hostile HTML.**

`GOOGLE_API_KEY` (server-side) is optional: without it PageSpeed Insights uses Google's shared
keyless quota, which is frequently exhausted (you will see a 429 in the result), and `seo_lcp_subparts`
plus field data in `seo_page_speed` are unavailable.

Full list with upstream script names: [docs/MAPPING.md](docs/MAPPING.md).

## Fold into DataFlowSEO's MCP

The tool layer has no dependency on this server's auth or process setup, and there are two ways in:

```python
# 1) register the tools on your existing FastMCP instance, with your own prefix
from claude_seo_mcp.config import Settings
from claude_seo_mcp.runner import Runner
from claude_seo_mcp.tools import register_tools
from claude_seo_mcp.prompts import register_prompts, register_resources

s = Settings.from_env()               # or Settings(auth_mode="none", host="127.0.0.1") – auth is not used by tools
register_tools(dataflowseo_mcp, Runner(s), s, prefix="audit_")
register_prompts(dataflowseo_mcp, tool_prefix="audit_")   # prompts name tools with the same prefix
register_resources(dataflowseo_mcp)

# 2) or mount the whole server as a namespaced sub-server
dataflowseo_mcp.mount(build_server(s), namespace="claude_seo")
```
Your server's auth then protects these tools like any others. Tool names are `<prefix><name>`
from `catalog.json`; none collide with a typical keyword/SERP tool set, but check yours. What you
would want to add on the DataFlowSEO side is the DataForSEO-backed steps that upstream's skills
call for and this server marks as unavailable.

## Updating from upstream

```bash
git clone --depth 1 https://github.com/AgriciDaniel/claude-seo /tmp/claude-seo
python tools/sync_upstream.py /tmp/claude-seo   # re-vendors; closure of imports is computed
python tools/gen_mapping.py && pytest           # fails if upstream added an unclassified script/skill
```
Read the diff of `vendor/` before committing: those scripts run on your server.

## Tests

`pytest` (~95 tests, ~30 s): sign-in over real HTTP (no/bad/good token, refuse-to-start matrix,
OAuth discovery, allow-list wiring, per-identity rate limit), SSRF targets, flag-injection,
subprocess isolation and timeout kill, catalog ↔ upstream classification, byte-identity of vendored
files, prompt translation, fold-in. `python tests/live_smoke.py` calls every tool once against a
real site (needs network).

## Verification status

Tested here: the full test suite; all 24 tools called live against real sites (the three
browser tools against a plain-HTTP site, because the test sandbox's TLS-intercepting proxy is not
trusted by Chromium); the Docker image built and run as UID 10001 with authenticated calls over
HTTP including render and screenshot. **Not** tested: an actual Railway or Fly deploy; GitHub/Google
OAuth against the real providers (discovery endpoints and the allow-list middleware are tested with
a fake identity provider); `GOOGLE_API_KEY`-dependent tools (`seo_lcp_subparts`, CrUX field data),
since no key was available. The image is about 1.5 GB (Chromium and its libraries).
