"""Tests for pure helpers — especially the security-relevant key masking."""

from __future__ import annotations

from anthrobar import utils
from tests.conftest import FAKE_ADMIN_KEY, FAKE_STANDARD_KEY


# --- Key masking is a SECURITY GUARANTEE: never reveal the full key ----------

def test_mask_never_contains_full_key():
    masked = utils.mask_key(FAKE_ADMIN_KEY)
    assert FAKE_ADMIN_KEY not in masked
    # The bulk of the secret must not appear.
    assert FAKE_ADMIN_KEY[7:-4] not in masked


def test_mask_shows_recognizable_prefix_and_suffix():
    masked = utils.mask_key("sk-ant-admin-FAKEKEYabcd1234")
    assert masked.startswith("sk-ant-")
    assert masked.endswith("1234")
    assert "…" in masked


def test_mask_empty_key():
    assert utils.mask_key("") == "(none)"


# --- Key shape validation ----------------------------------------------------

def test_looks_like_key_accepts_valid_shape():
    assert utils.looks_like_anthropic_key(FAKE_STANDARD_KEY)
    assert utils.looks_like_anthropic_key(FAKE_ADMIN_KEY)


def test_looks_like_key_rejects_garbage():
    assert not utils.looks_like_anthropic_key("not-a-key")
    assert not utils.looks_like_anthropic_key("")
    assert not utils.looks_like_anthropic_key("sk-ant-")  # prefix only, too short


def test_is_admin_key():
    assert utils.is_admin_key(FAKE_ADMIN_KEY)
    assert not utils.is_admin_key(FAKE_STANDARD_KEY)


# --- Cost estimation ---------------------------------------------------------

def test_estimate_cost_opus_input_output():
    # Opus: $15/1M input + $75/1M output. 1M each -> $90.
    cost = utils.estimate_cost(
        "claude-opus-4-8", input_tokens=1_000_000, output_tokens=1_000_000
    )
    assert round(cost, 2) == 90.00


def test_estimate_cost_unknown_model_uses_default_rate():
    # Falls back to Sonnet-tier ($3/$15) rather than zero.
    cost = utils.estimate_cost("some-future-model", input_tokens=1_000_000)
    assert round(cost, 2) == 3.00


def test_estimate_cost_zero_tokens_is_zero():
    assert utils.estimate_cost("claude-haiku-4-5") == 0.0


# --- Formatting --------------------------------------------------------------

def test_fmt_int_thousands_separator():
    assert utils.fmt_int(1234567) == "1,234,567"


def test_fmt_usd_small_values_get_more_precision():
    assert utils.fmt_usd(0.0004) == "$0.0004"
    assert utils.fmt_usd(12.5) == "$12.50"


def test_utc_day_bounds_span():
    start, end = utils.utc_day_bounds(7)
    assert (end - start).days >= 6
