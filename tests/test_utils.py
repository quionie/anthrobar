"""Tests for pure helpers — especially the security-relevant key masking."""

from __future__ import annotations

import pytest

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
    # Opus 4.5 and later: $5/1M input + $25/1M output. 1M each -> $30.
    cost = utils.estimate_cost(
        "claude-opus-4-8", input_tokens=1_000_000, output_tokens=1_000_000
    )
    assert round(cost, 2) == 30.00


# Current per-1M input/output rates, checked against
# https://platform.claude.com/docs/en/about-claude/pricing.
# This is the test that catches the table going stale — the failure mode that
# matters most here is a model id silently falling through to the default rate.
CURRENT_RATES = [
    ("claude-fable-5", 10.00, 50.00),
    ("claude-mythos-5", 10.00, 50.00),
    ("claude-opus-5", 5.00, 25.00),
    ("claude-opus-4-8", 5.00, 25.00),
    ("claude-opus-4-7", 5.00, 25.00),
    ("claude-opus-4-6", 5.00, 25.00),
    ("claude-opus-4-5-20251101", 5.00, 25.00),
    ("claude-opus-4-1-20250805", 15.00, 75.00),
    ("claude-sonnet-5", 2.00, 10.00),
    ("claude-sonnet-4-6", 3.00, 15.00),
    ("claude-sonnet-4-5-20250929", 3.00, 15.00),
    ("claude-haiku-4-5-20251001", 1.00, 5.00),
]


@pytest.mark.parametrize("model,inp,out", CURRENT_RATES)
def test_current_models_are_priced_explicitly(model, inp, out):
    assert utils.is_known_model(model), f"{model} fell through to the default rate"
    rate = utils.rate_for_model(model)
    assert rate["input"] == inp
    assert rate["output"] == out


@pytest.mark.parametrize("model,inp,out", CURRENT_RATES)
def test_cache_rates_are_derived_multiples_of_input(model, inp, out):
    # 5m cache write is 1.25x input, 1h is 2x, and a cache read is 0.1x.
    rate = utils.rate_for_model(model)
    assert rate["cache_write_5m"] == pytest.approx(inp * 1.25)
    assert rate["cache_write_1h"] == pytest.approx(inp * 2)
    assert rate["cache_read"] == pytest.approx(inp * 0.1)


def test_opus_4_generations_are_not_confused_with_opus_4_0():
    # Prefix matching regression: "claude-opus-4" is a substring of
    # "claude-opus-4-8", and treating them alike bills Opus 4.8 at 3x.
    assert utils.rate_for_model("claude-opus-4-8")["input"] == 5.00
    assert utils.rate_for_model("claude-opus-4-20250514")["input"] == 15.00


def test_estimate_cost_unknown_model_errs_high_not_low():
    # An unreleased model must not be quietly priced cheap — under-reporting is
    # the worse failure for a cost tracker.
    cost = utils.estimate_cost("claude-something-6", input_tokens=1_000_000)
    assert round(cost, 2) == 10.00
    assert not utils.is_known_model("claude-something-6")


def test_1h_cache_writes_cost_more_than_5m():
    five_m = utils.estimate_cost("claude-opus-5", cache_write_tokens=1_000_000)
    one_h = utils.estimate_cost("claude-opus-5", cache_write_1h_tokens=1_000_000)
    assert round(five_m, 2) == 6.25
    assert round(one_h, 2) == 10.00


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
