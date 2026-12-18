"""Run user snippets in a Luxor Sandbox — the agent's computer.

Safety rules:
- User code NEVER runs on the agent host; only inside an isolated sandbox.
- Fixed small size (1 vCPU / 2 GiB), hard timeout, code-length cap.
- Sandbox is always terminated/closed, even on error.
- Without LUXOR_API_KEY, returns a clear not-configured message.
"""
from __future__ import annotations

import os

MAX_CODE_CHARS = 8_000
MAX_OUTPUT_CHARS = 4_000
DEFAULT_TIMEOUT_S = 60

NOT_CONFIGURED = (
    "Sandbox execution isn't configured yet (LUXOR_API_KEY is not set), "
    "so I can't run code right now. Cost math and free-tier comparisons "
    "still work — ask me how long your credits last."
)


def run_in_sandbox(code: str, timeout_s: int = DEFAULT_TIMEOUT_S) -> str:
    if not code or not code.strip():
        return "No code provided. Paste a Python snippet in a ```python block."
    if len(code) > MAX_CODE_CHARS:
        return f"Snippet too large ({len(code)} chars, cap {MAX_CODE_CHARS}). Trim it and retry."
    timeout_s = max(1, min(int(timeout_s), DEFAULT_TIMEOUT_S))

    api_key = os.environ.get("LUXOR_API_KEY")
    if not api_key:
        return NOT_CONFIGURED

    try:
        from luxor_ai import Client
    except ImportError:
        return "luxor-ai SDK is not installed; sandbox execution unavailable."

    sandbox = None
    try:
        client = Client(auth_token=api_key)
        sandbox = client.create(
            name="quota-steward-run",
            cpu_cores=1,
            memory_mb=2048,
            max_duration=timeout_s + 30,
            allow_inbound=False,
        )
        result = sandbox.exec(
            "python3", "-c", code, timeout=timeout_s, max_output_bytes=64_000
        )
        out = result.stdout.decode("utf-8","replace").strip() if isinstance(result.stdout, bytes) else (result.stdout or "").strip()
        err = result.stderr.decode("utf-8","replace").strip() if isinstance(result.stderr, bytes) else (result.stderr or "").strip()
        parts = [f"Ran in Luxor Sandbox (1 vCPU / 2 GiB), exit code {result.exit_code}."]
        if out:
            parts.append("stdout:\n" + out[:MAX_OUTPUT_CHARS])
        if err:
            parts.append("stderr:\n" + err[:MAX_OUTPUT_CHARS])
        if not out and not err:
            parts.append("(no output)")
        if getattr(result, "timed_out", False):
            parts.append(f"Timed out after {timeout_s}s.")
        return "\n".join(parts)
    except Exception as exc:  # never leak keys/stack traces to the user
        return f"Sandbox run failed ({type(exc).__name__}: {str(exc)[:300]}). Try again or simplify the snippet."
    finally:
        if sandbox is not None:
            for closer in ("terminate", "close"):
                try:
                    getattr(sandbox, closer)()
                except Exception:
                    pass
