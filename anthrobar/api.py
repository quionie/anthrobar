"""All network calls to Anthropic. This is the ONLY module that talks to the
internet, which keeps the trust boundary small and auditable.

Two things happen here:

1. validate_key()  -> uses the official `anthropic` SDK to confirm a key works.
2. fetch_usage()   -> reads token usage from the Anthropic Admin "Usage & Cost"
                      reporting endpoint.

IMPORTANT — why an Admin key is required for usage:
Anthropic exposes organization usage/cost only through the Admin API
(https://api.anthropic.com/v1/organizations/usage_report/messages), which
requires an *Admin* API key (sk-ant-admin...). A standard key can send messages
but cannot read org-wide usage. If a standard key is used, the usage call
returns a clear permission error instead of silently faking numbers.

The key is sent ONLY to api.anthropic.com, over HTTPS, in the standard
`x-api-key` header — never to any third party, never logged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import httpx

from . import utils

ANTHROPIC_BASE = "https://api.anthropic.com"
API_VERSION = "2023-06-01"
USAGE_ENDPOINT = f"{ANTHROPIC_BASE}/v1/organizations/usage_report/messages"
_TIMEOUT = httpx.Timeout(30.0)


class AnthroBarAPIError(Exception):
    """Raised for any user-facing API failure, with a friendly message."""


@dataclass
class DayUsage:
    """Normalized usage for a single day, aggregated across models."""

    day: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    # Per-model token breakdown, kept so cost can be estimated model-by-model.
    per_model: dict[str, dict[str, int]] = field(default_factory=dict)

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_write_tokens
            + self.cache_read_tokens
        )

    def estimated_cost(self) -> float:
        """Sum estimated cost across each model's tokens (more accurate than
        pricing the aggregate with a single guessed rate)."""
        total = 0.0
        for model, toks in self.per_model.items():
            total += utils.estimate_cost(
                model,
                input_tokens=toks.get("input", 0),
                output_tokens=toks.get("output", 0),
                cache_write_tokens=toks.get("cache_write", 0),
                cache_write_1h_tokens=toks.get("cache_write_1h", 0),
                cache_read_tokens=toks.get("cache_read", 0),
            )
        return total

    def unknown_models(self) -> set[str]:
        """Models seen this day that aren't in the local price table, i.e. whose
        cost is a fallback guess. Only counts models that actually used tokens."""
        return {
            model
            for model, toks in self.per_model.items()
            if any(toks.values()) and not utils.is_known_model(model)
        }


def _headers(api_key: str) -> dict[str, str]:
    return {
        "x-api-key": api_key,
        "anthropic-version": API_VERSION,
        "content-type": "application/json",
    }


def validate_key(api_key: str) -> tuple[bool, str]:
    """Confirm a key is accepted by Anthropic using the official SDK.

    Returns (ok, message). This makes a minimal, read-only request (listing
    models) so it works for both standard and admin keys.
    """
    try:
        from anthropic import Anthropic  # imported lazily to keep startup fast
    except Exception:  # pragma: no cover
        # SDK missing shouldn't block storage; treat as "unverified".
        return True, "anthropic SDK not installed — skipped live validation."

    try:
        client = Anthropic(api_key=api_key)
        client.models.list(limit=1)
        return True, "Key accepted by Anthropic."
    except Exception as exc:  # anthropic.AuthenticationError etc.
        name = exc.__class__.__name__
        if "Authentication" in name or "PermissionDenied" in name:
            return False, "Anthropic rejected this key (authentication failed)."
        # Network hiccups etc. — don't hard-fail setup over a transient issue.
        return True, f"Could not fully verify the key ({name}); stored anyway."


def fetch_usage(api_key: str, start: datetime, end: datetime) -> list[DayUsage]:
    """Fetch daily token usage between `start` and `end` from the Admin API.

    Groups by day and by model. Raises AnthroBarAPIError with a clear message on
    permission problems (e.g. a non-admin key) or network failures.
    """
    params = [
        ("starting_at", utils.iso_utc(start)),
        ("ending_at", utils.iso_utc(end)),
        ("bucket_width", "1d"),
        ("group_by[]", "model"),
        ("limit", "31"),
    ]

    buckets: list[dict] = []
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            page_params = list(params)
            # The endpoint paginates; follow `next_page` until exhausted.
            while True:
                resp = client.get(
                    USAGE_ENDPOINT, headers=_headers(api_key), params=page_params
                )
                _raise_for_status(resp)
                payload = resp.json()
                buckets.extend(payload.get("data", []))
                if not payload.get("has_more"):
                    break
                token = payload.get("next_page")
                if not token:
                    break
                page_params = list(params) + [("page", token)]
    except httpx.HTTPError as exc:
        raise AnthroBarAPIError(f"Network error contacting Anthropic: {exc}") from exc

    return _normalize(buckets)


def _raise_for_status(resp: httpx.Response) -> None:
    if resp.status_code < 400:
        return
    if resp.status_code in (401, 403):
        raise AnthroBarAPIError(
            "Anthropic returned 'permission denied'. Usage & cost reporting "
            "requires an ADMIN API key (sk-ant-admin...). A standard key can "
            "send messages but cannot read organization usage.\n"
            "Create one at: Anthropic Console → Settings → Admin keys."
        )
    if resp.status_code == 404:
        raise AnthroBarAPIError(
            "Usage endpoint not found (404). Your Anthropic account may not have "
            "the Usage & Cost API enabled, or the API path has changed."
        )
    # Fall back to whatever detail the API gave us, without dumping secrets.
    detail = ""
    try:
        detail = resp.json().get("error", {}).get("message", "")
    except Exception:
        detail = resp.text[:200]
    raise AnthroBarAPIError(f"Anthropic API error {resp.status_code}: {detail}")


# Field names the usage report may use for each token category. We map several
# possibilities so minor API shape changes don't break the tool silently.
_INPUT_FIELDS = ("uncached_input_tokens", "input_tokens")
_OUTPUT_FIELDS = ("output_tokens",)
_CACHE_READ_FIELDS = ("cache_read_input_tokens",)


def _split_cache_write(item: dict) -> tuple[int, int]:
    """Return (5m_tokens, 1h_tokens) of cache-creation input.

    The two TTLs are priced differently — a 5-minute cache write costs 1.25x the
    input rate, a 1-hour write costs 2x — so they must not be summed before
    pricing. The report nests them under `cache_creation`; a flat
    `cache_creation_input_tokens` is treated as 5m, which is the common case.
    """
    five_m = int(item.get("cache_creation_input_tokens", 0) or 0)
    one_h = 0
    nested = item.get("cache_creation")
    if isinstance(nested, dict):
        for key, value in nested.items():
            try:
                tokens = int(value or 0)
            except (TypeError, ValueError):
                continue
            if "1h" in key:
                one_h += tokens
            else:
                five_m += tokens
    return five_m, one_h


def _first_int(item: dict, fields: tuple[str, ...]) -> int:
    for f in fields:
        if f in item and item[f] is not None:
            try:
                return int(item[f])
            except (TypeError, ValueError):
                continue
    return 0


def _normalize(buckets: list[dict]) -> list[DayUsage]:
    """Turn the API's bucket list into one DayUsage per calendar day."""
    by_day: dict[str, DayUsage] = {}

    for bucket in buckets:
        start_raw = bucket.get("starting_at") or bucket.get("start_time") or ""
        day = utils.parse_bucket_date(start_raw)
        day_key = day.isoformat() if day else start_raw[:10] or "unknown"

        du = by_day.setdefault(day_key, DayUsage(day=day_key))

        # A bucket with no usage has an empty `results` list; fall back to the
        # bucket itself only when the key is absent entirely.
        items = bucket.get("results")
        if items is None:
            items = [bucket]

        for item in items:
            model = item.get("model") or "unknown"
            inp = _first_int(item, _INPUT_FIELDS)
            out = _first_int(item, _OUTPUT_FIELDS)
            c_read = _first_int(item, _CACHE_READ_FIELDS)
            c_write_5m, c_write_1h = _split_cache_write(item)

            du.input_tokens += inp
            du.output_tokens += out
            du.cache_read_tokens += c_read
            du.cache_write_tokens += c_write_5m + c_write_1h

            m = du.per_model.setdefault(
                model,
                {"input": 0, "output": 0, "cache_write": 0, "cache_write_1h": 0, "cache_read": 0},
            )
            m["input"] += inp
            m["output"] += out
            m["cache_read"] += c_read
            m["cache_write"] += c_write_5m
            m["cache_write_1h"] += c_write_1h

    return [by_day[k] for k in sorted(by_day)]
