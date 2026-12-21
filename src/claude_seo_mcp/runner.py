"""Run a vendored claude-seo script as an isolated subprocess and return its JSON.

Why a subprocess rather than importing the scripts:
  * the upstream scripts are CLIs that use sys.exit and module-level state;
  * a crash, hang or runaway browser cannot take the server down (we kill the
    whole process group on timeout);
  * the child gets an allow-listed environment, so OAuth secrets and bearer
    tokens held by the server never reach a process that parses hostile HTML.
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

from fastmcp.exceptions import ToolError

from .config import Settings

VENDOR = Path(__file__).resolve().parent / "vendor" / "claude_seo"
SCRIPTS = VENDOR / "scripts"

# Passed through to children. Nothing else from the server's environment is.
_PASSTHROUGH = (
    "PATH", "LANG", "LC_ALL", "TZ",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
    "http_proxy", "https_proxy", "no_proxy", "all_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
    "PLAYWRIGHT_BROWSERS_PATH",
)

MAX_STDOUT = 8 * 1024 * 1024
MAX_FIELD_CHARS = 20_000


class ScriptError(ToolError):
    """A script failed in a way that has no JSON result to hand back."""


def child_env(settings: Settings, workdir: str) -> dict[str, str]:
    env = {k: os.environ[k] for k in _PASSTHROUGH if k in os.environ}
    for k, v in os.environ.items():           # CLAUDE_SEO_* are upstream's own knobs
        if k.startswith("CLAUDE_SEO_"):
            env[k] = v
    env["HOME"] = workdir                      # no ~/.config/claude-seo credentials
    env["TMPDIR"] = workdir
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    # auto: upstream tries the Chromium sandbox first and falls back (with a warning) where the
    # host forbids it. off: skip the attempt. require: refuse to render without the sandbox.
    env.pop("CLAUDE_SEO_CHROMIUM_NO_SANDBOX", None)
    env.pop("CLAUDE_SEO_CHROMIUM_REQUIRE_SANDBOX", None)
    if settings.chromium_sandbox == "off":
        env["CLAUDE_SEO_CHROMIUM_NO_SANDBOX"] = "1"
    elif settings.chromium_sandbox == "require":
        env["CLAUDE_SEO_CHROMIUM_REQUIRE_SANDBOX"] = "1"
    if settings.google_api_key:
        env["GOOGLE_API_KEY"] = settings.google_api_key
    return env


def shrink(obj: Any, limit: int = MAX_FIELD_CHARS) -> Any:
    """Cap every string in a JSON structure so one huge field can't flood the client."""
    if isinstance(obj, str):
        if len(obj) <= limit:
            return obj
        return obj[:limit] + f"… [truncated {len(obj) - limit} chars]"
    if isinstance(obj, list):
        return [shrink(x, limit) for x in obj]
    if isinstance(obj, dict):
        return {k: shrink(v, limit) for k, v in obj.items()}
    return obj


def _parse(stdout: str) -> Any:
    text = stdout.strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    for i, ch in enumerate(text):              # tolerate a leading warning line
        if ch in "{[" and (i == 0 or text[i - 1] == "\n"):
            try:
                return json.loads(text[i:])
            except ValueError:
                continue
    raise ValueError("no JSON in output")


class Runner:
    def __init__(self, settings: Settings):
        self.s = settings
        self._sem = asyncio.Semaphore(settings.max_concurrency)
        self._browser_sem = asyncio.Semaphore(settings.browser_concurrency)

    async def run(
        self,
        script: str,
        args: Sequence[str] = (),
        *,
        stdin: str | None = None,
        browser: bool = False,
        timeout: int | None = None,
        field_limit: int = MAX_FIELD_CHARS,
        workdir: str | None = None,
    ) -> Any:
        path = SCRIPTS / script
        if not path.is_file():
            raise ScriptError(f"{script} is not vendored in this build.")
        timeout = timeout or (self.s.browser_timeout_s if browser else self.s.timeout_s)
        sems = [self._sem] + ([self._browser_sem] if browser else [])
        for sem in sems:
            await sem.acquire()
        try:
            if workdir is not None:
                return await self._exec(path, args, stdin, timeout, field_limit, workdir)
            with tempfile.TemporaryDirectory(prefix="seo-mcp-") as wd:
                return await self._exec(path, args, stdin, timeout, field_limit, wd)
        finally:
            for sem in reversed(sems):
                sem.release()

    async def _exec(self, path: Path, args, stdin, timeout, field_limit, workdir):
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-E", "-s", str(path), *args,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=workdir,
            env=child_env(self.s, workdir),
            start_new_session=True,            # own process group, so we can kill Chromium too
        )
        try:
            out, err = await asyncio.wait_for(
                proc.communicate(stdin.encode("utf-8") if stdin is not None else None),
                timeout)
        except asyncio.TimeoutError:
            self._kill(proc)
            await proc.wait()
            raise ScriptError(f"{path.name} timed out after {timeout}s.") from None
        except asyncio.CancelledError:
            self._kill(proc)
            raise
        if len(out) > MAX_STDOUT:
            raise ScriptError(f"{path.name} produced more than {MAX_STDOUT // 1024 // 1024} MiB "
                              "of output; narrow the request.")
        try:
            data = _parse(out.decode("utf-8", "replace"))
        except ValueError:
            tail = err.decode("utf-8", "replace").strip().splitlines()[-6:]
            msg = " | ".join(tail).replace(str(VENDOR), "<claude-seo>")[:800]
            raise ScriptError(f"{path.name} exited {proc.returncode} without a result"
                              f"{': ' + msg if msg else ''}") from None
        # Non-zero exit with JSON is normal for upstream ("findings present", "invalid input").
        return shrink(data, field_limit)

    @staticmethod
    def _kill(proc) -> None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
