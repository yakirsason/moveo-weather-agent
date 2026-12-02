"""[M5] Token usage -> estimated cost (app/usage.py) against the single price table (config.MODEL_PRICES)."""

from decimal import Decimal

import pytest

from app.config import MODEL_PRICES, ModelPrice
from app.usage import estimate_cost_usd, model_name, price_for, usage_view

GEMINI = "google:gemini-4-hydrogen"

# Golden values: the four live scenarios of the M0 compat report
# (backend/reports/compat-20261202T115243Z.json),
# whose `cost_usd` Pydantic AI computed for gemini-4-hydrogen.
COMPAT_REPORT = [
    (1266, 425, Decimal("0.0050865")),
    (1214, 347, Decimal("0.0044235")),
    (1942, 344, Decimal("0.005493")),
    (2150, 312, Decimal("0.005565")),
]


@pytest.mark.parametrize(("input_tokens", "output_tokens", "cost"), COMPAT_REPORT)
def test_cost_matches_the_m0_compat_report(input_tokens, output_tokens, cost):
    assert estimate_cost_usd(GEMINI, input_tokens=input_tokens, output_tokens=output_tokens) == cost


def test_cached_input_is_billed_at_the_cache_read_price():
    # 600k uncached x $1.50 + 400k cached x $0.075 + 100k output x $7.50 = 0.9 + 0.03 + 0.75
    cost = estimate_cost_usd(GEMINI, input_tokens=1_000_000, cache_read_tokens=400_000, output_tokens=100_000)
    assert cost == Decimal("1.68")


def test_model_without_cache_price_bills_cached_input_at_the_input_price():
    prices = {"m": ModelPrice(input_per_mtok=Decimal(2), output_per_mtok=Decimal(4))}
    cost = estimate_cost_usd(
        "x:m", input_tokens=1_000_000, cache_read_tokens=500_000, output_tokens=0, prices=prices
    )
    assert cost == Decimal(2)


def test_unknown_or_scripted_model_has_no_estimate_not_zero():
    assert estimate_cost_usd("function:scripted", input_tokens=10, output_tokens=10) is None
    assert estimate_cost_usd("test", input_tokens=0, output_tokens=0) is None


def test_model_id_prefix_is_ignored_for_the_price_key():
    assert model_name(GEMINI) == "gemini-4-hydrogen" == model_name("gemini-4-hydrogen")
    assert price_for(GEMINI) is MODEL_PRICES["gemini-4-hydrogen"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"input_tokens": -1, "output_tokens": 0},
        {"input_tokens": 0, "output_tokens": -1},
        {"input_tokens": 10, "output_tokens": 0, "cache_read_tokens": 11},
    ],
)
def test_invalid_token_counts_are_rejected(kwargs):
    with pytest.raises(ValueError):
        estimate_cost_usd(GEMINI, **kwargs)


def test_usage_view_carries_the_estimate():
    view = usage_view(GEMINI, requests=2, input_tokens=1266, output_tokens=425)
    assert view.model_id == GEMINI and view.requests == 2
    assert (
        view.input_tokens == 1266 and view.output_tokens == 425 and view.cost_usd == pytest.approx(0.0050865)
    )
    assert usage_view("function:scripted", requests=1, input_tokens=5, output_tokens=5).cost_usd is None


def test_price_table_matches_the_price_data_pydantic_ai_uses():
    """Single source of truth: the table must equal genai-prices (Pydantic AI's `usage.cost`), per 1M tokens.
    Measured on a 10K-token request: every request here is far below Anthropic's 100K-token tier boundary
    (Claude Haiku 5.5 is priced higher above it); the result is scaled to a per-1M price."""
    genai_prices = pytest.importorskip("genai_prices")
    k, scale = 10_000, 100
    for name, price in MODEL_PRICES.items():
        provider = "anthropic" if name.startswith("claude-") else "google"
        checks = [
            (genai_prices.Usage(input_tokens=k), price.input_per_mtok),
            (genai_prices.Usage(output_tokens=k), price.output_per_mtok),
            (genai_prices.Usage(input_tokens=k, cache_read_tokens=k), price.cache_read_per_mtok),
        ]
        if price.cache_write_per_mtok is not None:
            checks.append(
                (genai_prices.Usage(input_tokens=k, cache_write_tokens=k), price.cache_write_per_mtok)
            )
        for usage, ours in checks:
            theirs = genai_prices.calc_price(usage, name, provider_id=provider).total_price * scale
            assert theirs == ours, (name, usage, theirs, ours)


def test_anthropic_cache_writes_are_priced_above_input():
    """D67: a cache write costs 1.25x input and a cache read 0.1x on Claude; Gemini (no write price) bills
    writes at the input price."""
    cost = estimate_cost_usd(
        "anthropic:claude-sonnet-5-5",
        input_tokens=30_000,
        output_tokens=1_000,
        cache_read_tokens=10_000,
        cache_write_tokens=10_000,
    )
    assert cost == (10_000 * 2 + 10_000 * Decimal("0.10") + 10_000 * Decimal("2.5") + 1_000 * 10) / Decimal(
        1_000_000
    )
    with pytest.raises(ValueError):
        estimate_cost_usd("anthropic:claude-haiku-5-5", input_tokens=5, output_tokens=0, cache_write_tokens=6)
