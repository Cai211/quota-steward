"""Quota Steward core logic: pure, testable, no network, no secrets.

Tools:
1. Luxor Sandbox cost calculator + free-tier comparison table.
2. Intent parser for user asks (cost / compare / run / help / general).
3. Rule-based answers used when no LLM key is configured.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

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
