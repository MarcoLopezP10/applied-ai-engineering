"""Paid-tier prices of the chat models we measure, in USD per million tokens.

Read on https://aistudio.google.com/docs/pricing (Standard tier, text input) on
1 Jan 2027. Output prices include thinking tokens. On the free tier these calls cost
nothing: the cost in a result is what the same traffic would cost on the paid tier.

Only models whose price was read on that page are here. Any other model (a local
one through Ollama, say) gets no cost, reported as unknown, never a guessed number.
Prices change: check the page before comparing with an old result.
"""

from typing import NamedTuple

from app.config import Settings
from app.llm import Usage


class Price(NamedTuple):
    input: float  # USD per million input tokens
    output: float  # USD per million output tokens


PRICES: dict[str, Price] = {
    "gemini-3.1-flash-lite": Price(input=0.25, output=1.50),
    "gemini-3.5-flash-lite": Price(input=0.30, output=2.50),
}


def cost_usd(usage: Usage, price: Price) -> float:
    """What one call with `usage` costs at `price`."""
    return (usage.input_tokens * price.input + usage.output_tokens * price.output) / 1_000_000


def price_for(settings: Settings) -> Price | None:
    """The price of the configured chat model, or None if it is unknown.

    Unknown also when CHAT_BASE_URL sends the answers elsewhere: these are Gemini's
    prices, and another provider can serve a model of the same name at another price.
    """
    if settings.chat_base_url:
        return None
    return PRICES.get(settings.chat_model)
