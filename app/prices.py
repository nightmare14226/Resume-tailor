"""What Claude costs, in dollars per million tokens.

From https://platform.claude.com/docs/en/about-claude/pricing, read on 2026-12-29.
"""

from app.models import Usage

# Input, written to the 5-minute cache, read from the cache, output.
PRICES = {
    "claude-fable-5-2": (8, 10, 0.20, 40),
    "claude-opus-5-6": (4, 5, 0.20, 20),
    "claude-opus-5-5": (4, 5, 0.20, 20),
    "claude-opus-5": (5, 6.25, 0.50, 25),
    "claude-opus-4-8": (5, 6.25, 0.50, 25),
    "claude-opus-4-7": (5, 6.25, 0.50, 25),
    "claude-sonnet-5-6": (2, 2.50, 0.10, 10),
    "claude-sonnet-5-5": (2, 2.50, 0.10, 10),
    "claude-sonnet-5": (2, 2.50, 0.20, 10),
    # For prompts up to 100,000 tokens. This app's prompts are far shorter.
    "claude-haiku-5-5": (0.10, 0.125, 0.01, 0.50),
}


def saved(usage: Usage) -> float | None:
    """Dollars saved by reusing tokens, less what it cost to store them."""
    if usage.estimated:  # How many tokens were stored is a guess.
        return None
    fresh = usage.model_copy(update={"cached_tokens": 0, "written_tokens": 0})
    full, paid = cost(fresh), cost(usage)
    return None if full is None or paid is None else full - paid


def cost(usage: Usage) -> float | None:
    """Dollars, or None for a model that is not in the table."""
    for name, (fresh, written, cached, output) in PRICES.items():
        if usage.model == name or usage.model.startswith(f"{name}-20"):  # A dated name.
            new = usage.input_tokens - usage.cached_tokens - usage.written_tokens
            return (
                new * fresh
                + usage.written_tokens * written
                + usage.cached_tokens * cached
                + usage.output_tokens * output
            ) / 1_000_000
    return None
