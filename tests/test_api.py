"""Tests for the network layer's offline logic: usage normalization and the
HTTP error mapping. No real network calls are made."""

from __future__ import annotations

import httpx
import pytest

from anthrobar import api


def _resp(status_code: int, json_body: dict | None = None) -> httpx.Response:
    return httpx.Response(
        status_code,
        json=json_body if json_body is not None else {},
        request=httpx.Request("GET", api.USAGE_ENDPOINT),
    )


# --- HTTP status mapping -----------------------------------------------------

def test_401_explains_admin_key_requirement():
    with pytest.raises(api.AnthroBarAPIError, match="ADMIN"):
        api._raise_for_status(_resp(401))


def test_403_explains_admin_key_requirement():
    with pytest.raises(api.AnthroBarAPIError, match="ADMIN"):
        api._raise_for_status(_resp(403))


def test_404_explains_endpoint_missing():
    with pytest.raises(api.AnthroBarAPIError, match="404"):
        api._raise_for_status(_resp(404))


def test_500_surfaces_api_message_without_crashing():
    with pytest.raises(api.AnthroBarAPIError, match="boom"):
        api._raise_for_status(_resp(500, {"error": {"message": "boom"}}))


def test_2xx_does_not_raise():
    api._raise_for_status(_resp(200))  # should simply return None


# --- Usage normalization -----------------------------------------------------

def test_normalize_aggregates_tokens_and_models():
    buckets = [
        {
            "starting_at": "2026-07-17T00:00:00Z",
            "results": [
                {
                    "model": "claude-opus-4-8",
                    "uncached_input_tokens": 100_000,
                    "output_tokens": 50_000,
                    "cache_read_input_tokens": 2_000,
                    "cache_creation": {"ephemeral_5m_input_tokens": 300},
                },
                {
                    "model": "claude-haiku-4-5",
                    "uncached_input_tokens": 10_000,
                    "output_tokens": 5_000,
                },
            ],
        }
    ]
    days = api._normalize(buckets)
    assert len(days) == 1
    d = days[0]
    assert d.day == "2026-07-17"
    assert d.input_tokens == 110_000
    assert d.output_tokens == 55_000
    assert d.cache_read_tokens == 2_000
    assert d.cache_write_tokens == 300
    assert d.total_tokens == 167_300
    # Per-model breakdown retained for accurate cost estimation.
    assert set(d.per_model) == {"claude-opus-4-8", "claude-haiku-4-5"}
    assert d.estimated_cost() > 0


def test_normalize_keeps_5m_and_1h_cache_writes_separate():
    # The two TTLs are priced differently (1.25x vs 2x input), so they must stay
    # split in per_model even though the day total sums them.
    buckets = [
        {
            "starting_at": "2026-08-14T00:00:00Z",
            "results": [
                {
                    "model": "claude-opus-5",
                    "cache_creation": {
                        "ephemeral_5m_input_tokens": 1_000_000,
                        "ephemeral_1h_input_tokens": 1_000_000,
                    },
                }
            ],
        }
    ]
    d = api._normalize(buckets)[0]
    assert d.cache_write_tokens == 2_000_000
    assert d.per_model["claude-opus-5"]["cache_write"] == 1_000_000
    assert d.per_model["claude-opus-5"]["cache_write_1h"] == 1_000_000
    # $6.25 for the 5m write + $10.00 for the 1h write.
    assert round(d.estimated_cost(), 2) == 16.25


def test_normalize_flags_models_missing_from_the_price_table():
    buckets = [
        {
            "starting_at": "2026-08-14T00:00:00Z",
            "results": [
                {"model": "claude-opus-5", "output_tokens": 10},
                {"model": "claude-unreleased-9", "output_tokens": 10},
                # Zero-token entries shouldn't trigger a warning.
                {"model": "claude-also-unreleased-9", "output_tokens": 0},
            ],
        }
    ]
    d = api._normalize(buckets)[0]
    assert d.unknown_models() == {"claude-unreleased-9"}


def test_normalize_empty_results_list_is_not_treated_as_usage():
    # A bucket for a day with no traffic has results: [] — it must not fall back
    # to reading the bucket itself as a usage item.
    d = api._normalize([{"starting_at": "2026-08-14T00:00:00Z", "results": []}])[0]
    assert d.total_tokens == 0
    assert d.per_model == {}


def test_normalize_handles_flat_input_field_name():
    # Some responses may use "input_tokens" instead of "uncached_input_tokens".
    buckets = [
        {
            "starting_at": "2026-07-16T00:00:00Z",
            "results": [{"model": "claude-sonnet-4", "input_tokens": 42, "output_tokens": 8}],
        }
    ]
    d = api._normalize(buckets)[0]
    assert d.input_tokens == 42
    assert d.output_tokens == 8


def test_normalize_sorts_days_chronologically():
    buckets = [
        {"starting_at": "2026-07-17T00:00:00Z", "results": []},
        {"starting_at": "2026-07-15T00:00:00Z", "results": []},
    ]
    days = api._normalize(buckets)
    assert [d.day for d in days] == ["2026-07-15", "2026-07-17"]


def test_normalize_empty_returns_empty():
    assert api._normalize([]) == []
