# Quota Steward 🧮

**A hireable ASI:One agent that helps you spend cloud credits wisely** —
sandbox cost math, free-tier comparisons, and real code execution in an
isolated sandbox, all from one chat.

Built for **Merry Shipmas** (online hackathon, Dec 2026).

> "How long does $150 last on a 2 CPU / 4 GB sandbox?"
> → "$0.00276/min ($0.166/hour). $150 buys about 906 hours at that size."

## What it does

| Ask | What happens |
| --- | --- |
| "How long does $150 last?" / "What does 90 minutes cost?" | Exact Luxor Sandbox cost math (deterministic, never LLM-invented) |
| "Compare free tiers — where should I run this?" | Snapshot table: Luxor, Kaggle, Modal, Freestyle, Sandscale (Nebius: application rejected, no credits) |
| "Run this: ` ```python … ``` `" | Opens a 1 vCPU / 2 GiB Luxor Sandbox, runs the snippet (60s cap), returns stdout/stderr/exit code, closes the sandbox |
| Anything else about credits | LLM reasoning on ASI:One |

Safety: user code **only** ever runs inside an isolated Luxor Sandbox —
never on the agent host. Fixed small size, hard timeout, code-length cap,
sandbox always terminated after the run. No secrets in code or logs.

## Architecture

```
ASI:One chat ──Agent Chat Protocol──▶ Quota Steward (uAgents, mailbox)
                                          │
                    ┌─────────────────────┼──────────────────────┐
                    ▼                     ▼                      ▼
             core.py (pure)        llm.py                 sandbox_tool.py
             intent parser         ASI:One                Luxor Sandbox
             cost calculator       (reasoning)            1C/2G, 60s cap,
             free-tier table                              always closed
```

- `quota_steward/core.py` — pure, testable logic: pricing, parser, answers.
- `quota_steward/llm.py` — OpenAI-compatible client (stdlib only).
- `quota_steward/sandbox_tool.py` — Luxor execution with safety caps.
- `agent.py` — uAgents agent + Agent Chat Protocol handler (local/mailbox).
- `hosted_agent.py` — single-file build for Agentverse Hosted Agents (paste into the hosted editor; ASI variables injected by Agentverse, set `LUXOR_API_KEY` in its environment).

## Challenges, one project

| Challenge | How Quota Steward satisfies it |
| --- | --- |
| **Fetch.ai — "Get your agent hired"** (main) | uAgents agent speaking the Agent Chat Protocol, mailbox-ready for Agentverse, discoverable and chat-able from ASI:One; keywords: quota, cloud credits, sandbox, cost |
| **Nebius — "Run it on open models"** (Power-Up) | Not pursued: the Nebius Builder Program application was rejected on 2026-12-15, so no Nebius credits/inference are available; reasoning runs on ASI:One instead |
| **Luxor — "Give your agent a computer"** (Power-Up) | The agent literally gets a computer: every run request provisions a real Luxor Sandbox, executes, reports, and tears it down |

Graceful degradation: no ASI:One key → deterministic rule-based
answers; no Luxor key → clear "not configured" message instead of
a crash.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in keys, then export them
export $(grep -v '^#' .env | xargs)
python agent.py
```

Keys (all optional, agent degrades gracefully):

- `LUXOR_API_KEY` — Luxor workspace key (`lx_…`) for sandbox runs
- `ASI1_API_KEY` / `ASI1_MODEL` / `ASI1_BASE_URL` — ASI:One reasoning (injected by Agentverse for hosted agents)
- `AGENTVERSE_API_KEY` + `AGENT_SEED` — mailbox mode for ASI:One discovery

## Demo prompts

1. `How long does $150 last on a 2 CPU / 4 GB sandbox?`
2. `Compare free tiers — where should I run a GPU job?`
3. ``Run this in a sandbox: ```python print(sum(range(100)))``` ``
4. `I have $30 of Modal credits and a 2-hour T4 job — is that enough?`

## Tests

```bash
pip install pytest
python -m pytest -q
```

Covers the cost calculator (incl. the $150 ≈ 906h figure), intent
parsing, free-tier table, and no-key fallbacks.

## Screenshots

<!-- TODO before submission: ASI:One chat screenshots
     1. Agent found in ASI:One search ("quota")
     2. Cost question + answer
     3. Sandbox run + output
     4. Luxor billing page showing sandbox usage -->

Live on Agentverse: [@quota-steward](https://agentverse.ai/marketplace?search=quota-steward) (Active, ASI Available, hosted). Agent address: `agent1qw02937np8ygpc7yt542eqhyukka5ay0slheuhvkkh579szv3827su0qsk7`. Verified 2026-12-18: cost answer ($150 ≈ 906 h at 2 vCPU/4 GiB), free-tier comparison, and Luxor Sandbox runs (`print(6*7)` → stdout 42, exit 0).

## Pricing sources

Luxor Sandbox: $0.00084/vCPU-min + $0.00027/GiB-min, 5 GiB disk free,
per-second billing (Luxor pricing, checked 2026-12-13). Free-tier figures
are snapshots with per-row source notes in `quota_steward/core.py` —
re-check vendor pages before committing real workloads.
