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
