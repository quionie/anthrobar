"""Pure helper functions: key validation, key masking, pricing, and formatting.

Nothing in this module touches the network or persistent storage — it is safe,
side-effect-free logic that the rest of the app builds on. Keeping it isolated
makes the security-sensitive parts (storage.py, api.py) small and easy to audit.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

# ---------------------------------------------------------------------------
# API key helpers
# ---------------------------------------------------------------------------

# All Anthropic keys share this prefix. Admin keys (needed for usage/cost
# reporting) look like "sk-ant-admin...", standard keys like "sk-ant-api03-...".
KEY_PREFIX = "sk-ant-"
ADMIN_KEY_PREFIX = "sk-ant-admin"


def looks_like_anthropic_key(key: str) -> bool:
    """Cheap sanity check on a key's *shape*. Never proves the key is valid —
    only the Anthropic API can do that — but catches obvious typos/paste errors
    before we bother storing anything."""
    key = (key or "").strip()
    return key.startswith(KEY_PREFIX) and len(key) > 20


def is_admin_key(key: str) -> bool:
    """Usage & cost reporting requires an *Admin* API key. This lets us warn the
    user early if they paste a standard key that won't be able to read usage."""
    return (key or "").strip().startswith(ADMIN_KEY_PREFIX)


def mask_key(key: str) -> str:
    """Return a display-safe fingerprint of a key, e.g. 'sk-ant-…a1b2'.

    We NEVER print a full key to the terminal or logs. This shows just enough
    for a human to recognize which key is stored without exposing the secret.
    """
    key = (key or "").strip()
    if len(key) <= 10:
        return "…" + key[-2:] if key else "(none)"
    return f"{key[:7]}…{key[-4:]}"


# ---------------------------------------------------------------------------
# Pricing (for *estimated* cost)
# ---------------------------------------------------------------------------
#
# Prices are USD per 1,000,000 tokens. These are ESTIMATES for convenience and
# may drift from Anthropic's official pricing — always treat the number in your
# Anthropic Console as the source of truth. Update this table from:
#   https://www.anthropic.com/pricing
#
# Matching is done by substring against the model id returned by the API, so
# order matters: more specific keys should come first.
PRICING_LAST_UPDATED = "2026-07-17"

# (input, output, cache_write_5m, cache_read) — USD per 1M tokens.
PRICING: dict[str, dict[str, float]] = {
    "claude-opus-4":   {"input": 15.00, "output": 75.00, "cache_write": 18.75, "cache_read": 1.50},
    "claude-opus":     {"input": 15.00, "output": 75.00, "cache_write": 18.75, "cache_read": 1.50},
    "claude-sonnet-4": {"input": 3.00,  "output": 15.00, "cache_write": 3.75,  "cache_read": 0.30},
    "claude-sonnet":   {"input": 3.00,  "output": 15.00, "cache_write": 3.75,  "cache_read": 0.30},
    "claude-haiku-4":  {"input": 1.00,  "output": 5.00,  "cache_write": 1.25,  "cache_read": 0.10},
    "claude-haiku":    {"input": 0.80,  "output": 4.00,  "cache_write": 1.00,  "cache_read": 0.08},
}

# Used when a model id doesn't match anything above. Deliberately conservative
# (Sonnet-tier) so estimates aren't wildly low for unknown models.
_DEFAULT_RATE = {"input": 3.00, "output": 15.00, "cache_write": 3.75, "cache_read": 0.30}


def rate_for_model(model: str) -> dict[str, float]:
    """Look up the per-1M-token rate for a model id (substring match)."""
    model_l = (model or "").lower()
    for key, rate in PRICING.items():
        if key in model_l:
            return rate
    return _DEFAULT_RATE


def estimate_cost(
    model: str,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_write_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float:
    """Estimate USD cost for a bundle of tokens on a given model."""
    r = rate_for_model(model)
    return (
        input_tokens / 1_000_000 * r["input"]
        + output_tokens / 1_000_000 * r["output"]
        + cache_write_tokens / 1_000_000 * r["cache_write"]
        + cache_read_tokens / 1_000_000 * r["cache_read"]
    )


# ---------------------------------------------------------------------------
# Date / formatting helpers
# ---------------------------------------------------------------------------

def utc_day_bounds(days: int) -> tuple[datetime, datetime]:
    """Return (start, end) UTC datetimes covering the last `days` days,
    inclusive of today. `days=1` means "today so far"."""
    now = datetime.now(timezone.utc)
    end = now
    start = (now - timedelta(days=days - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return start, end


def iso_utc(dt: datetime) -> str:
    """Format a datetime as an RFC 3339 / ISO 8601 UTC string for the API."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_bucket_date(value: str) -> date | None:
    """Best-effort parse of an API bucket's start timestamp into a date."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def fmt_int(n: int) -> str:
    """1234567 -> '1,234,567'."""
    return f"{n:,}"


def fmt_usd(amount: float) -> str:
    """Format a USD amount, using more precision for tiny values."""
    if amount and abs(amount) < 0.01:
        return f"${amount:.4f}"
    return f"${amount:,.2f}"
