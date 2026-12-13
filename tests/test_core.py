import pytest

from quota_steward.core import (
    FREE_TIERS,
    compare_free_tiers,
    luxor_cost,
    luxor_cost_per_minute,
    luxor_runtime_hours,
    parse_ask,
    rule_based_answer,
)


def test_luxor_pricing_2cpu_4gib():
    # Official: $0.00084/vCPU-min + $0.00027/GiB-min -> 2/4 = $0.00276/min
    assert luxor_cost_per_minute(2, 4) == pytest.approx(0.00276)


def test_150_usd_runtime():
    # $150 at 2C/4G ≈ 906 hours; at 1C/2G ≈ 1,811 hours
    assert luxor_runtime_hours(150, 2, 4) == pytest.approx(906, rel=0.01)
    assert luxor_runtime_hours(150, 1, 2) == pytest.approx(1811, rel=0.01)


def test_luxor_cost_duration():
    assert luxor_cost(1, 2, 60) == pytest.approx(0.00138 * 60)


def test_calculator_rejects_bad_input():
    with pytest.raises(ValueError):
        luxor_cost_per_minute(0, 2)
    with pytest.raises(ValueError):
        luxor_runtime_hours(-5)


def test_free_tiers_table_has_sources():
    assert len(FREE_TIERS) >= 5
    assert all(t["source"] for t in FREE_TIERS)
    text = compare_free_tiers()
    assert "Kaggle" in text and "Modal" in text and "Luxor" in text


def test_parse_cost_question():
    intent = parse_ask("How long does $150 last on a 2 CPU / 4 GB sandbox?")
    assert intent.kind == "cost"
    assert intent.budget_usd == 150
    assert intent.cpu_cores == 2
    assert intent.memory_gib == 4


def test_parse_run_with_code_block():
    intent = parse_ask("Run this:\n```python\nprint(2+2)\n```")
    assert intent.kind == "run"
    assert intent.code == "print(2+2)"


def test_parse_compare_and_help_and_general():
    assert parse_ask("Compare free tiers, where should I run this?").kind == "compare"
    assert parse_ask("help").kind == "help"
    assert parse_ask("what is the weather").kind == "general"


def test_rule_based_cost_answer_has_numbers():
    ans = rule_based_answer(parse_ask("How long does $150 last?"))
    assert "hours" in ans and "$" in ans
