"""Quota Steward — single-file build for Agentverse Hosted Agents.

Paste this whole file into the Agentverse hosted-agent editor.
- Agent() with no port/mailbox: Agentverse hosts and routes to it.
- Reasoning: ASI:One via ASI1_API_KEY / ASI1_BASE_URL, which
  Agentverse injects for hosted agents. (Nebius Builder Program
  application was rejected 2026-12-15; Nebius is not used.)
- Sandbox runs: Luxor via LUXOR_API_KEY (set it in the hosted
  agent's environment/secrets). If luxor_ai is missing, one
  `pip install luxor-ai` is attempted, then a clear error is returned.
- No keys in this file; everything comes from the environment.
  Without keys it degrades to deterministic rule-based answers.
"""

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone

try:
    from uagents import Agent, Context, Protocol
    from uagents_core.contrib.protocols.chat import (
        ChatAcknowledgement,
        ChatMessage,
        TextContent,
        chat_protocol_spec,
    )
except ImportError:  # allows local smoke tests of handle_ask without uagents
    Agent = Context = Protocol = None  # type: ignore
    ChatAcknowledgement = ChatMessage = TextContent = chat_protocol_spec = None  # type: ignore


def _load_luxor_client():
    """Import luxor_ai.Client, pip-installing luxor-ai once if needed."""
    try:
        from luxor_ai import Client
        return Client
    except ImportError:
        pass
    try:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "luxor-ai"],
            check=True, timeout=180, capture_output=True,
        )
        from luxor_ai import Client
        return Client
    except Exception:
        return None


# --- core: pricing, free tiers, intent parsing, rule-based answers ---

# --- Luxor Sandbox pricing (official, checked 2026-12-13) -------------------
# $0.00084 per vCPU-minute + $0.00027 per GiB-minute, 5 GiB disk free,
# billed per second. Source: Luxor pricing page / Merry Shipmas plan notes.
LUXOR_USD_PER_VCPU_MIN = 0.00084
LUXOR_USD_PER_GIB_MIN = 0.00027


def luxor_cost_per_minute(cpu_cores: float = 1, memory_gib: float = 2) -> float:
    if cpu_cores <= 0 or memory_gib <= 0:
        raise ValueError("cpu_cores and memory_gib must be positive")
    return cpu_cores * LUXOR_USD_PER_VCPU_MIN + memory_gib * LUXOR_USD_PER_GIB_MIN


def luxor_cost(cpu_cores: float, memory_gib: float, minutes: float) -> float:
    if minutes < 0:
        raise ValueError("minutes must be >= 0")
    return luxor_cost_per_minute(cpu_cores, memory_gib) * minutes


def luxor_runtime_hours(budget_usd: float, cpu_cores: float = 1, memory_gib: float = 2) -> float:
    """How many hours a credit balance buys at a given sandbox size."""
    if budget_usd < 0:
        raise ValueError("budget_usd must be >= 0")
    per_min = luxor_cost_per_minute(cpu_cores, memory_gib)
    return budget_usd / per_min / 60.0


# --- Free-tier comparison table ----------------------------------------------
# Snapshot data for orientation only; always re-check vendor pages before
# committing. `source` notes where each figure came from.
FREE_TIERS: list[dict] = [
    {
        "name": "Luxor Agent Cloud (Merry Shipmas grant)",
        "offer": "$150 credits on signup (+$100 with card, not taken)",
        "unit": "sandbox $0.00084/vCPU-min + $0.00027/GiB-min",
        "best_for": "agent sandboxes, CI runners, short jobs",
        "source": "app.luxor.ai billing page, verified 2026-12-13",
    },
    {
        "name": "Kaggle",
        "offer": "30 GPU-hours/week (2xT4), 20 TPU-hours/week",
        "unit": "free, weekly reset, max 12h/session",
        "best_for": "GPU training / fine-tuning",
        "source": "Kaggle docs; account measured 2026-11-29",
    },
    {
        "name": "Modal",
        "offer": "$30/month credits (Starter, no rollover)",
        "unit": "T4 GPU ~$0.54/h, CPU per-second",
        "best_for": "serverless GPU/CPU bursts",
        "source": "Modal pricing, checked 2026-12-03",
    },
    {
        "name": "Nebius Builder Program (Merry Shipmas)",
        "offer": "application rejected 2026-12-15 — no credits provided",
        "unit": "not available to this project",
        "best_for": "n/a (reasoning runs on ASI:One instead)",
        "source": "Nebius rejection email 2026-12-15 (applied 2026-12-13)",
    },
    {
        "name": "Freestyle",
        "offer": "200 vCPU-hours/month, up to 10 VMs (4C/8G)",
        "unit": "free tier, card required to create VMs",
        "best_for": "full KVM VMs / dirty-work sandboxes",
        "source": "Freestyle docs, verified 2026-12-05",
    },
    {
        "name": "Sandscale",
        "offer": "100 awake vCPU-hours/month, 3 boxes (2C/4G)",
        "unit": "free tier, no card",
        "best_for": "throwaway Linux boxes",
        "source": "sandscale.dev/pricing, checked 2026-12-12",
    },
]


def compare_free_tiers() -> str:
    lines = ["Free-tier snapshot (re-check vendor pages before committing):"]
    for t in FREE_TIERS:
        lines.append(f"- {t['name']}: {t['offer']} | {t['unit']} | best for {t['best_for']}")
    return "\n".join(lines)


# --- Intent parsing ------------------------------------------------------------
@dataclass
class Intent:
    kind: str  # cost | compare | run | help | general
    text: str
    code: str | None = None
    cpu_cores: float = 1
    memory_gib: float = 2
    minutes: float | None = None
    budget_usd: float | None = None
    extras: dict = field(default_factory=dict)


_CODE_BLOCK = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
_CPU = re.compile(r"(\d+(?:\.\d+)?)\s*(?:cpu|vcpu|cores?|核)", re.IGNORECASE)
_MEM = re.compile(r"(\d+(?:\.\d+)?)\s*(?:gb|gib|g内存|g\b)", re.IGNORECASE)
_MIN = re.compile(r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?|分钟)", re.IGNORECASE)
_HOURS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|小时)", re.IGNORECASE)
_MONEY = re.compile(r"\$\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:usd|dollars?|美元|刀)", re.IGNORECASE)

_RUN_WORDS = ("run", "execute", "sandbox", "跑", "运行", "执行", "验一下", "试一下")
_COMPARE_WORDS = ("compare", "free tier", "cheapest", "where should", "对比", "免费额度", "最便宜", "跑哪")
_COST_WORDS = ("cost", "how long", "how much", "last", "撑多久", "多少钱", "费用", "额度")
_HELP_WORDS = ("help", "what can you do", "帮助", "你能做什么", "功能")


def parse_ask(text: str) -> Intent:
    raw = (text or "").strip()
    low = raw.lower()
    intent = Intent(kind="general", text=raw)

    m = _CODE_BLOCK.search(raw)
    if m:
        intent.code = m.group(1).strip()
    if m := _CPU.search(raw):
        intent.cpu_cores = float(m.group(1))
    if m := _MEM.search(raw):
        intent.memory_gib = float(m.group(1))
    if m := _MIN.search(raw):
        intent.minutes = float(m.group(1))
    elif m := _HOURS.search(raw):
        intent.minutes = float(m.group(1)) * 60
    if m := _MONEY.search(raw):
        intent.budget_usd = float(m.group(1) or m.group(2))

    if intent.code and any(w in low for w in _RUN_WORDS):
        intent.kind = "run"
    elif intent.code:
        intent.kind = "run"  # a pasted snippet means "run this for me"
    elif any(w in low for w in _HELP_WORDS):
        intent.kind = "help"
    elif any(w in low for w in _COMPARE_WORDS):
        intent.kind = "compare"
    elif any(w in low for w in _COST_WORDS) or intent.budget_usd is not None:
        intent.kind = "cost"
    return intent


HELP_TEXT = (
    "I'm Quota Steward — I help you spend cloud credits wisely.\n"
    "Try:\n"
    "- \"How long does $150 last on a 2 CPU / 4 GB sandbox?\"\n"
    "- \"Compare free tiers — where should I run this?\"\n"
    "- \"Run this in a sandbox: ```python\\nprint(2+2)\\n```\"\n"
    "Code only ever runs inside an isolated Luxor Sandbox, never on my host."
)


def rule_based_answer(intent: Intent) -> str:
    """Deterministic answer; also the no-LLM-key fallback."""
    if intent.kind == "help":
        return HELP_TEXT
    if intent.kind == "compare":
        return compare_free_tiers()
    if intent.kind == "cost":
        cpu, mem = intent.cpu_cores, intent.memory_gib
        per_min = luxor_cost_per_minute(cpu, mem)
        parts = [
            f"Luxor Sandbox at {cpu:g} vCPU / {mem:g} GiB costs "
            f"${per_min:.5f}/min (${per_min * 60:.3f}/hour)."
        ]
        if intent.budget_usd is not None:
            hours = luxor_runtime_hours(intent.budget_usd, cpu, mem)
            parts.append(f"${intent.budget_usd:g} buys about {hours:,.0f} hours at that size.")
        if intent.minutes is not None:
            cost = luxor_cost(cpu, mem, intent.minutes)
            parts.append(f"Running {intent.minutes:g} minutes costs about ${cost:.4f}.")
        if intent.budget_usd is None and intent.minutes is None:
            parts.append("Tell me a budget (e.g. $150) or a duration and I'll size it exactly.")
        return " ".join(parts)
    if intent.kind == "run":
        return (
            "I can run that in an isolated Luxor Sandbox (1 vCPU / 2 GiB, "
            "60s cap, closed right after). Sandbox execution is handled by "
            "the agent runtime."
        )
    return (
        "I specialise in cloud-credit questions: sandbox cost math, free-tier "
        "comparisons, and running snippets in an isolated sandbox. "
        "Ask me \"how long does $150 last?\" or paste code to run."
    )

# --- llm: ASI:One reasoning ---

PROVIDERS = [
    {
        "name": "ASI:One",
        "base_url_env": "ASI1_BASE_URL",
        "base_url": "https://api.asi1.ai/v1",
        "key_env": "ASI1_API_KEY",
        "model_env": "ASI1_MODEL",
        "default_model": "asi1-mini",
    },
]

SYSTEM_PROMPT = (
    "You are Quota Steward, an agent that helps users spend cloud credits "
    "wisely: sandbox cost math, free-tier comparisons, and where to run a "
    "workload cheapest. Be concise, show numbers, and never invent prices — "
    "use the figures in the user message when provided."
)


def configured_provider() -> dict | None:
    for p in PROVIDERS:
        if os.environ.get(p["key_env"]):
            return p
    return None


def llm_answer(user_text: str, context: str = "", timeout: float = 30.0) -> str | None:
    """Return an LLM answer, or None if ASI:One is not configured/reachable."""
    provider = configured_provider()
    if provider is None:
        return None
    base = os.environ.get(provider["base_url_env"], provider["base_url"]).rstrip("/")
    model = os.environ.get(provider["model_env"], provider["default_model"])
    prompt = user_text if not context else f"{user_text}\n\nReference data:\n{context}"
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.3,
        }
    ).encode()
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {os.environ[provider['key_env']]}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
        return data["choices"][0]["message"]["content"].strip()
    except (urllib.error.URLError, KeyError, IndexError, ValueError, TimeoutError):
        return None  # graceful: caller falls back to rule-based answer

# --- sandbox_tool: Luxor execution ---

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

    Client = _load_luxor_client()
    if Client is None:
        return (
            "luxor-ai SDK is not installed and automatic "
            "`pip install luxor-ai` failed; sandbox execution unavailable. "
            "Cost math and free-tier comparisons still work."
        )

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

KEYWORDS = ["quota", "cloud credits", "sandbox", "cost", "free tier", "budget"]


def handle_ask(text: str) -> str:
    """Pure orchestration (testable without the agent runtime)."""
    intent: Intent = parse_ask(text)
    if intent.kind == "run":
        return run_in_sandbox(intent.code or "")
    deterministic = rule_based_answer(intent)
    if intent.kind in ("cost", "compare", "help"):
        return deterministic  # numbers must be exact, not LLM-generated
    # General question: ASI:One if configured, rule-based otherwise.
    return llm_answer(text, context=deterministic) or deterministic


def build_agent():
    if Agent is None:
        raise RuntimeError("uagents is not installed")
    agent = Agent(
        name="Quota Steward",
        description=(
            "Quota Steward helps you spend cloud credits wisely: sandbox cost "
            "math, free-tier comparisons, and running snippets in an isolated "
            "Luxor Sandbox. Keywords: " + ", ".join(KEYWORDS)
        ),
    )
    protocol = Protocol(spec=chat_protocol_spec)

    @protocol.on_message(ChatMessage)
    async def on_chat(ctx: Context, sender: str, msg: ChatMessage) -> None:
        await ctx.send(
            sender,
            ChatAcknowledgement(
                timestamp=datetime.now(timezone.utc),
                acknowledged_msg_id=msg.msg_id,
            ),
        )
        text = "".join(
            item.text for item in msg.content if isinstance(item, TextContent)
        )
        reply = handle_ask(text)
        await ctx.send(
            sender,
            ChatMessage(
                timestamp=datetime.now(timezone.utc),
                content=[TextContent(type="text", text=reply)],
            ),
        )

    @protocol.on_message(ChatAcknowledgement)
    async def on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement) -> None:
        ctx.logger.info(f"ack from {sender} for {msg.acknowledged_msg_id}")

    agent.include(protocol, publish_manifest=True)
    return agent


if Agent is not None:
    agent = build_agent()

if __name__ == "__main__":
    agent.run()
