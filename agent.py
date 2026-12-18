"""Quota Steward — a hireable ASI:One agent (Fetch.ai uAgents).

Merry Shipmas mapping:
- Fetch.ai main challenge: uAgents + Agent Chat Protocol, mailbox-ready,
  discoverable and chat-able from ASI:One.
- Reasoning: ASI:One model. (Nebius Builder Program application was
  rejected 2026-12-15, so no Nebius credits/inference are used.)
- Luxor Power-Up: real execution in a Luxor Sandbox, closed after each run.

Run:  python agent.py            (local; mailbox if AGENTVERSE_API_KEY set)
Env:  see .env.example. No keys -> rule-based answers, no sandbox runs.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    TextContent,
    chat_protocol_spec,
)

from quota_steward.core import Intent, parse_ask, rule_based_answer
from quota_steward.llm import llm_answer
from quota_steward.sandbox_tool import run_in_sandbox

KEYWORDS = ["quota", "cloud credits", "sandbox", "cost", "free tier", "budget"]


def handle_ask(text: str) -> str:
    """Pure orchestration (testable without the agent runtime)."""
    intent: Intent = parse_ask(text)
    if intent.kind == "run":
        return run_in_sandbox(intent.code or "")
    deterministic = rule_based_answer(intent)
    if intent.kind in ("cost", "compare", "help"):
        return deterministic  # numbers must be exact, not LLM-generated
    # General question: LLM if configured, rule-based otherwise.
    return llm_answer(text, context=deterministic) or deterministic


def build_agent() -> Agent:
    mailbox = bool(os.environ.get("AGENTVERSE_API_KEY"))
    agent = Agent(
        name="Quota Steward",
        seed=os.environ.get("AGENT_SEED", "quota-steward-dev-seed-change-me"),
        port=int(os.environ.get("AGENT_PORT", "8000")),
        mailbox=mailbox,
        agentverse=os.environ.get("AGENTVERSE_API_KEY") or None,
        description=(
            "Quota Steward helps you spend cloud credits wisely: sandbox cost "
            "math, free-tier comparisons, and running snippets in an isolated "
            "Luxor Sandbox. Keywords: " + ", ".join(KEYWORDS)
        ),
        metadata={"keywords": KEYWORDS, "category": "cloud-credits"},
        readme_path="README.md" if os.path.exists("README.md") else None,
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


if __name__ == "__main__":
    build_agent().run()
