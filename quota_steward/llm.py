"""LLM reasoning via OpenAI-compatible APIs.

Primary: Nebius Token Factory (open models) — Nebius Power-Up.
Fallback: ASI:One — keeps the agent useful if Nebius review is pending.
No key configured -> returns None and the caller uses rule-based answers.
Keys come from the environment only; never logged.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

PROVIDERS = [
    {
        "name": "Nebius Token Factory",
        "base_url_env": "NEBIUS_BASE_URL",
        "base_url": "https://api.tokenfactory.nebius.com/v1/",
        "key_env": "NEBIUS_API_KEY",
        "model_env": "NEBIUS_MODEL",
        "default_model": "meta-llama/Llama-3.3-70B-Instruct",
    },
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
    """Return an LLM answer, or None if no provider is configured/reachable."""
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
