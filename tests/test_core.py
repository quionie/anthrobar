"""Tests for the business-logic layer. Network and storage are stubbed."""

from __future__ import annotations

import pytest

from anthrobar import api, core, storage
from tests.conftest import FAKE_ADMIN_KEY, FAKE_STANDARD_KEY


# --- save_api_key ------------------------------------------------------------

def test_save_api_key_rejects_bad_format(monkeypatch):
    # Should fail before any storage/network work happens.
    with pytest.raises(ValueError, match="doesn't look like"):
        core.save_api_key("garbage", validate=False)


def test_save_api_key_stores_and_returns_masked(monkeypatch):
    saved = {}
    monkeypatch.setattr(storage, "save_key", lambda k: saved.setdefault("k", k) or storage.BACKEND_KEYRING)
    result = core.save_api_key(FAKE_ADMIN_KEY, validate=False)
    assert saved["k"] == FAKE_ADMIN_KEY
    assert result["is_admin"] is True
    assert FAKE_ADMIN_KEY not in result["masked"]  # never leak the full key


def test_save_api_key_flags_standard_key_as_non_admin(monkeypatch):
    monkeypatch.setattr(storage, "save_key", lambda k: storage.BACKEND_KEYRING)
    result = core.save_api_key(FAKE_STANDARD_KEY, validate=False)
    assert result["is_admin"] is False


def test_save_api_key_raises_when_validation_fails(monkeypatch):
    monkeypatch.setattr(api, "validate_key", lambda k: (False, "rejected"))
    with pytest.raises(ValueError, match="rejected"):
        core.save_api_key(FAKE_ADMIN_KEY, validate=True)


# --- get_usage ---------------------------------------------------------------

def test_get_usage_without_key_raises_nokey(monkeypatch):
    monkeypatch.setattr(storage, "get_key", lambda: None)
    with pytest.raises(core.NoKeyError):
        core.get_usage(days=1)


def test_get_usage_aggregates_days(monkeypatch):
    monkeypatch.setattr(storage, "get_key", lambda: FAKE_ADMIN_KEY)

    day1 = api.DayUsage(day="2026-07-16", input_tokens=100, output_tokens=10)
    day2 = api.DayUsage(day="2026-07-17", input_tokens=200, output_tokens=20)
    monkeypatch.setattr(api, "fetch_usage", lambda key, start, end: [day1, day2])

    summary = core.get_usage(days=7)
    assert summary.input_tokens == 300
    assert summary.output_tokens == 30
    assert summary.total_tokens == 330


# --- key_status --------------------------------------------------------------

def test_key_status_reports_present_and_masked(monkeypatch):
    monkeypatch.setattr(storage, "get_key", lambda: FAKE_ADMIN_KEY)
    monkeypatch.setattr(storage, "current_backend", lambda: storage.BACKEND_KEYRING)
    st = core.key_status()
    assert st["present"] is True
    assert st["is_admin"] is True
    assert FAKE_ADMIN_KEY not in (st["masked"] or "")


def test_key_status_reports_absent(monkeypatch):
    monkeypatch.setattr(storage, "get_key", lambda: None)
    st = core.key_status()
    assert st["present"] is False
    assert st["masked"] is None
