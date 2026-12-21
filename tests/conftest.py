import os, socket, subprocess, sys, time
from pathlib import Path
import httpx, pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

TOKEN = "t" * 12 + "-test-token-" + "0123456789abcdef" * 2     # >= 32 chars


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(extra_env: dict, port: int | None = None):
    port = port or free_port()
    env = {"PATH": os.environ["PATH"], "SEO_MCP_HOST": "127.0.0.1", "PORT": str(port),
           "HOME": "/tmp", **extra_env}
    proc = subprocess.Popen([sys.executable, "-m", "claude_seo_mcp"], env={**env, "PYTHONPATH": str(ROOT / "src")},
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return proc, port


@pytest.fixture(scope="session")
def bearer_server():
    proc, port = start_server({"SEO_MCP_AUTH_MODE": "bearer",
                               "SEO_MCP_BEARER_TOKENS": f"alice:{TOKEN},bob:{'b' * 40}"})
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(base + "/healthz", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proc.kill()
        raise RuntimeError(proc.stderr.read())
    yield base
    proc.terminate()
    proc.wait(5)
