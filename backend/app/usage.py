"""Token usage -> estimated USD cost (QA-09, D21 telemetry). Pure: no I/O, no SDK imports.

Prices come from `config.MODEL_PRICES` (the single price table). `input_tokens` includes cache-read and
cache-write tokens, as Pydantic AI normalises them for every provider; cache reads are billed at the
cache-read price and cache writes at the cache-write price when the model has them (Anthropic, D67).
A model without a price entry (scripted or test models) has no estimate (`None`), never 0.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from app.config import MODEL_PRICES, ModelPrice
from app.contracts import UsageView

_MTOK = Decimal(1_000_000)


def model_name(model_id: str) -> str:
    """`google:gemini-4-hydrogen` -> `gemini-4-hydrogen` (the price key has no provider prefix)."""
    return model_id.rsplit(":", 1)[-1].strip()


def price_for(model_id: str, prices: Mapping[str, ModelPrice] = MODEL_PRICES) -> ModelPrice | None:
    return prices.get(model_name(model_id))


def estimate_cost_usd(
    model_id: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    prices: Mapping[str, ModelPrice] = MODEL_PRICES,
) -> Decimal | None:
    """Exact (Decimal) estimated cost, or None when the model has no price entry."""
    if min(input_tokens, output_tokens, cache_read_tokens, cache_write_tokens) < 0:
        raise ValueError("token counts cannot be negative")
    if cache_read_tokens + cache_write_tokens > input_tokens:
        raise ValueError("cache read and write tokens are part of input_tokens and cannot exceed it")
    price = price_for(model_id, prices)
    if price is None:
        return None
    read_price = price.cache_read_per_mtok if price.cache_read_per_mtok is not None else price.input_per_mtok
    write_price = (
        price.cache_write_per_mtok if price.cache_write_per_mtok is not None else price.input_per_mtok
    )
    cost = (
        (input_tokens - cache_read_tokens - cache_write_tokens) * price.input_per_mtok
        + cache_read_tokens * read_price
        + cache_write_tokens * write_price
        + output_tokens * price.output_per_mtok
    )
    return cost / _MTOK


def usage_view(
    model_id: str,
    *,
    requests: int,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    prices: Mapping[str, ModelPrice] = MODEL_PRICES,
) -> UsageView:
    """The `RunView.trace.usage` block with the estimated cost (M5b wires it into the run)."""
    cost = estimate_cost_usd(
        model_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
        prices=prices,
    )
    return UsageView(
        model_id=model_id,
        requests=requests,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=float(cost) if cost is not None else None,
    )
