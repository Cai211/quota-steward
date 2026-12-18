import agent as agent_module
from quota_steward.llm import configured_provider, llm_answer
from quota_steward.sandbox_tool import NOT_CONFIGURED, run_in_sandbox


def test_no_keys_llm_fallback(monkeypatch):
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    monkeypatch.delenv("ASI1_API_KEY", raising=False)
    assert configured_provider() is None
    assert llm_answer("hello") is None


def test_asi1_is_reasoning_provider(monkeypatch):
    # Nebius application was rejected 2026-12-15; ASI:One is the provider.
    monkeypatch.setenv("ASI1_API_KEY", "test-asi1")
    assert configured_provider()["name"] == "ASI:One"


def test_sandbox_not_configured(monkeypatch):
    monkeypatch.delenv("LUXOR_API_KEY", raising=False)
    assert run_in_sandbox("print(1)") == NOT_CONFIGURED


def test_sandbox_caps(monkeypatch):
    monkeypatch.delenv("LUXOR_API_KEY", raising=False)
    assert "No code" in run_in_sandbox("  ")
    assert "too large" in run_in_sandbox("x" * 9000)


def test_handle_ask_without_keys(monkeypatch):
    for var in ("NEBIUS_API_KEY", "ASI1_API_KEY", "LUXOR_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    assert "hours" in agent_module.handle_ask("How long does $150 last?")
    assert "Kaggle" in agent_module.handle_ask("Compare free tiers")
    assert "not set" in agent_module.handle_ask("Run:\n```python\nprint(1)\n```")
    assert "Quota Steward" in agent_module.handle_ask("help")


def test_agent_builds_without_keys(monkeypatch):
    for var in ("AGENTVERSE_API_KEY", "NEBIUS_API_KEY", "ASI1_API_KEY", "LUXOR_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    agent = agent_module.build_agent()
    assert agent.name == "Quota Steward"
