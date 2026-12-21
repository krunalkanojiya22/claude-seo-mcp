# claude-seo MCP server: streamable HTTP, headless Chromium for the render/screenshot tools.
# Works on Railway and Fly.io (both build this file as-is; they inject / forward the port).
FROM python:3.13-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Browser lives outside any home dir so the non-root user and the scripts' throw-away
    # HOME can both find it.
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright \
    SEO_MCP_HOST=0.0.0.0

WORKDIR /app

# libatomic1: Playwright's bundled Node driver will not even start on python:slim without it
# (`playwright install --with-deps` runs that driver, so it cannot install this for itself).
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 \
 && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md LICENSE NOTICE.md ./
COPY src ./src
RUN pip install .

# Chromium + the OS libraries it needs. --only-shell is the small headless build the upstream
# renderer launches (headless=True); it skips the full headed browser (~300 MB less).
RUN playwright install --with-deps --only-shell chromium \
 && rm -rf /var/lib/apt/lists/* /root/.cache

# 3) Non-root. Chromium as root cannot use its sandbox and a renderer exploit would own the box.
RUN useradd --system --uid 10001 --create-home --home-dir /home/app app \
 && chmod -R a+rX /opt/ms-playwright
USER app

# Railway sets PORT; on Fly set internal_port to the same value (fly.toml uses 8080).
ENV PORT=8080
EXPOSE 8080

# /healthz is the one unauthenticated route and returns only {"status":"ok"}.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8080'), timeout=4)"

# Exec form: the server is PID 1's child-less process and receives SIGTERM on deploys.
CMD ["claude-seo-mcp"]
