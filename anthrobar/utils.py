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
#   https://platform.claude.com/docs/en/about-claude/pricing
#
# Matching is by PREFIX against the model id returned by the usage report, and
# the table is ordered most-specific-first. Prefix (not substring) matching
# matters: "claude-opus-4" is a substring of "claude-opus-4-8", and pricing them
# alike would bill Opus 4.6/4.7/4.8 at retired Opus 4.0 rates — 3x too high.
PRICING_LAST_UPDATED = "2026-08-14"

# Rates per 1M tokens. Cache writes are 1.25x input for the 5-minute TTL and 2x
# input for the 1-hour TTL; cache reads are 0.1x input.
_RATE_FABLE = {"input": 10.00, "output": 50.00, "cache_write_5m": 12.50, "cache_write_1h": 20.00, "cache_read": 1.00}
_RATE_OPUS  = {"input": 5.00,  "output": 25.00, "cache_write_5m": 6.25,  "cache_write_1h": 10.00, "cache_read": 0.50}
_RATE_OPUS4 = {"input": 15.00, "output": 75.00, "cache_write_5m": 18.75, "cache_write_1h": 30.00, "cache_read": 1.50}
_RATE_SON5  = {"input": 2.00,  "output": 10.00, "cache_write_5m": 2.50,  "cache_write_1h": 4.00,  "cache_read": 0.20}
_RATE_SON4  = {"input": 3.00,  "output": 15.00, "cache_write_5m": 3.75,  "cache_write_1h": 6.00,  "cache_read": 0.30}
_RATE_HAIKU = {"input": 1.00,  "output": 5.00,  "cache_write_5m": 1.25,  "cache_write_1h": 2.00,  "cache_read": 0.10}
_RATE_HAIKU35 = {"input": 0.80, "output": 4.00, "cache_write_5m": 1.00,  "cache_write_1h": 1.60,  "cache_read": 0.08}

# Ordered most-specific-first. Each entry is (model-id prefix, rate).
PRICING: tuple[tuple[str, dict[str, float]], ...] = (
    # Frontier tier
    ("claude-fable-5",   _RATE_FABLE),
    ("claude-mythos",    _RATE_FABLE),   # mythos-5 and mythos-preview share Fable pricing
    # Opus 4.5 through 5 all sit at $5/$25 — only Opus 4.0/4.1 are the old $15/$75.
    ("claude-opus-5",    _RATE_OPUS),
    ("claude-opus-4-8",  _RATE_OPUS),
    ("claude-opus-4-7",  _RATE_OPUS),
    ("claude-opus-4-6",  _RATE_OPUS),
    ("claude-opus-4-5",  _RATE_OPUS),
    ("claude-opus-4-1",  _RATE_OPUS4),  # retired on the Claude API; still on Bedrock/Vertex
    ("claude-opus-4",    _RATE_OPUS4),
    ("claude-3-opus",    _RATE_OPUS4),
    # Sonnet 5 is $2/$10; Sonnet 4/4.5/4.6 are all $3/$15.
    ("claude-sonnet-5",  _RATE_SON5),
    ("claude-sonnet-4",  _RATE_SON4),
    ("claude-haiku-4-5", _RATE_HAIKU),
    ("claude-3-5-haiku", _RATE_HAIKU35),
)

# Used when a model id matches nothing above — a model released after this table
# was last updated. Priced at the most expensive current tier ON PURPOSE: for a
# cost tracker, quietly under-reporting is the worse failure, and the previous
# Sonnet-tier default made Fable-5 usage read 5x too cheap. Callers should also
# check is_known_model() and tell the user the estimate is soft.
_DEFAULT_RATE = _RATE_FABLE


def is_known_model(model: str) -> bool:
    """True if this model id has an explicit entry in PRICING.

    False means we're falling back to _DEFAULT_RATE and the estimate is a guess —
    surface that to the user rather than presenting a confident number.
    """
    model_l = (model or "").strip().lower()
    return any(model_l.startswith(prefix) for prefix, _ in PRICING)


def rate_for_model(model: str) -> dict[str, float]:
    """Look up the per-1M-token rate for a model id (most-specific prefix wins)."""
    model_l = (model or "").strip().lower()
    for prefix, rate in PRICING:
        if model_l.startswith(prefix):
            return rate
    return _DEFAULT_RATE


def estimate_cost(
    model: str,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_write_tokens: int = 0,
    cache_write_1h_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float:
    """Estimate USD cost for a bundle of tokens on a given model.

    `cache_write_tokens` is the 5-minute-TTL bucket (1.25x input);
    `cache_write_1h_tokens` is the 1-hour bucket, which costs 2x input.
    """
    r = rate_for_model(model)
    return (
        input_tokens / 1_000_000 * r["input"]
        + output_tokens / 1_000_000 * r["output"]
        + cache_write_tokens / 1_000_000 * r["cache_write_5m"]
        + cache_write_1h_tokens / 1_000_000 * r["cache_write_1h"]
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
