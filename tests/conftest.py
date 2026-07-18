"""Shared test fixtures and constants.

IMPORTANT: every fake key used in the test suite contains the marker "FAKEKEY".
The CI secret-scan step allowlists any line containing "FAKEKEY", so these
fixtures never trip the "did someone commit a real key?" guard. Do NOT use a
realistic-looking token here.
"""

from __future__ import annotations

import pytest

# Fake keys — note the FAKEKEY marker (see module docstring).
FAKE_ADMIN_KEY = "sk-ant-admin-FAKEKEY000000000000000000"
FAKE_STANDARD_KEY = "sk-ant-api03-FAKEKEY000000000000000000"


class FakeKeyring:
    """In-memory stand-in for an OS keyring backend."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, account: str, value: str) -> None:
        self.store[(service, account)] = value

    def get_password(self, service: str, account: str):
        return self.store.get((service, account))

    def delete_password(self, service: str, account: str) -> None:
        del self.store[(service, account)]


@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    """Point AnthroBar's config dir at a temp folder and clear the env key,
    so no test ever touches the real Keychain, config dir, or environment."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return tmp_path


@pytest.fixture
def fake_keyring(monkeypatch):
    """Install an in-memory keyring backend into the storage module."""
    from anthrobar import storage

    fk = FakeKeyring()
    monkeypatch.setattr(storage, "keyring", fk)
    monkeypatch.setattr(storage, "keyring_available", lambda: True)
    return fk
