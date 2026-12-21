#!/usr/bin/env bash
# Build and start claude-seo-mcp in Docker on http://127.0.0.1:8080/mcp (bearer-token protected).
# First run creates .env with a fresh random token (mode 600; .env is git-ignored).
set -euo pipefail
cd "$(dirname "$0")"

command -v docker >/dev/null || { echo "Docker is not installed or not on PATH." >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "Docker Compose v2 is required (docker compose …)." >&2; exit 1; }

if [ ! -f .env ]; then
  command -v openssl >/dev/null || { echo "openssl is needed once, to generate a token." >&2; exit 1; }
  umask 077
  cat > .env <<ENV
SEO_MCP_AUTH_MODE=bearer
SEO_MCP_BEARER_TOKEN=$(openssl rand -hex 24)
# GOOGLE_API_KEY=          # optional: PageSpeed quota, CrUX field data, LCP subparts
ENV
  echo "Created .env with a new bearer token."
fi

docker compose up -d --build
PORT="${SEO_MCP_LOCAL_PORT:-8080}"
TOKEN="$(grep -E '^SEO_MCP_BEARER_TOKEN=' .env | head -1 | cut -d= -f2-)"

echo -n "Waiting for health"
for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:${PORT}/healthz" >/dev/null 2>&1; then echo " ok"; break; fi
  echo -n "."; sleep 1
done

cat <<MSG

Running at http://127.0.0.1:${PORT}/mcp
Connect Claude Code:
  claude mcp add --transport http claude-seo http://127.0.0.1:${PORT}/mcp \\
    --header "Authorization: Bearer ${TOKEN}"
Logs:  docker compose logs -f      Stop:  docker compose down
MSG
