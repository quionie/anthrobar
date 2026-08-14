"""Business logic: ties together storage, api, and utils.

This layer is UI-agnostic — it returns plain data structures and raises
exceptions with friendly messages. cli.py is responsible for rendering. Keeping
the logic here (and out of cli.py) makes it testable and keeps the CLI thin.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import api, storage, utils


class NoKeyError(Exception):
    """Raised when an operation needs a key but none is stored."""


@dataclass
class UsageSummary:
    """Aggregated usage over a window of days, ready to render."""

    days: list[api.DayUsage]

    @property
    def input_tokens(self) -> int:
        return sum(d.input_tokens for d in self.days)

    @property
    def output_tokens(self) -> int:
        return sum(d.output_tokens for d in self.days)

    @property
    def cache_write_tokens(self) -> int:
        return sum(d.cache_write_tokens for d in self.days)

    @property
    def cache_read_tokens(self) -> int:
        return sum(d.cache_read_tokens for d in self.days)

    @property
    def total_tokens(self) -> int:
        return sum(d.total_tokens for d in self.days)

    @property
    def estimated_cost(self) -> float:
        return sum(d.estimated_cost() for d in self.days)

    @property
    def unknown_models(self) -> list[str]:
        """Models in this window that aren't in the local price table, so their
        cost is a fallback guess. The CLI warns when this is non-empty — a silent
        wrong number is worse than an admitted approximation."""
        seen: set[str] = set()
        for day in self.days:
            seen |= day.unknown_models()
        return sorted(seen)


# ---------------------------------------------------------------------------
# Setup / reset
# ---------------------------------------------------------------------------

def save_api_key(api_key: str, *, validate: bool = True) -> dict:
    """Validate (optionally) and store an API key.

    Returns a dict describing what happened, for the CLI to display. Never
    returns the key itself.
    """
    api_key = (api_key or "").strip()
    if not utils.looks_like_anthropic_key(api_key):
        raise ValueError(
            "That doesn't look like an Anthropic API key (expected it to start "
            f"with '{utils.KEY_PREFIX}'). Nothing was stored."
        )

    validation_message = "Skipped live validation."
    validated_ok = None
    if validate:
        validated_ok, validation_message = api.validate_key(api_key)
        if validated_ok is False:
            raise ValueError(validation_message)

    backend = storage.save_key(api_key)
    return {
        "backend": backend,
        "masked": utils.mask_key(api_key),
        "is_admin": utils.is_admin_key(api_key),
        "validated": validated_ok,
        "validation_message": validation_message,
        "fallback_path": str(storage.fallback_file_path()),
    }


def reset_api_key() -> bool:
    """Delete the stored key from all backends. Returns True if one existed."""
    return storage.delete_key()


def has_key() -> bool:
    return storage.get_key() is not None


def key_status() -> dict:
    """Describe the currently stored key without exposing it."""
    key = storage.get_key()
    return {
        "present": key is not None,
        "masked": utils.mask_key(key) if key else None,
        "is_admin": utils.is_admin_key(key) if key else False,
        "backend": storage.current_backend(),
    }


# ---------------------------------------------------------------------------
# Usage
# ---------------------------------------------------------------------------

def get_usage(days: int) -> UsageSummary:
    """Fetch and aggregate usage for the last `days` days."""
    key = storage.get_key()
    if not key:
        raise NoKeyError(
            "No API key found. Run `anthrobar setup` first (you'll need an "
            "Anthropic Admin API key to read usage)."
        )
    start, end = utils.utc_day_bounds(days)
    day_usages = api.fetch_usage(key, start, end)
    return UsageSummary(days=day_usages)
