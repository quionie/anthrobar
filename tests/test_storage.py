"""Tests for secure key storage — both the keyring path and the 0600 file path.

These never touch the real OS keyring or config directory: `fake_keyring`
injects an in-memory backend and `isolated_config` redirects the config dir to a
temp folder.
"""

from __future__ import annotations

import os
import stat

import pytest

from anthrobar import storage
from tests.conftest import FAKE_ADMIN_KEY


# --- Keyring backend ---------------------------------------------------------

def test_keyring_roundtrip(isolated_config, fake_keyring):
    backend = storage.save_key(FAKE_ADMIN_KEY)
    assert backend == storage.BACKEND_KEYRING
    assert storage.get_key() == FAKE_ADMIN_KEY
    assert storage.current_backend() == storage.BACKEND_KEYRING


def test_keyring_delete_removes_key(isolated_config, fake_keyring):
    storage.save_key(FAKE_ADMIN_KEY)
    assert storage.delete_key() is True
    assert storage.get_key() is None
    # Deleting again is safe and reports nothing removed.
    assert storage.delete_key() is False


# --- File fallback -----------------------------------------------------------

@pytest.fixture
def force_file_fallback(monkeypatch):
    monkeypatch.setattr(storage, "keyring_available", lambda: False)


def test_file_fallback_roundtrip(isolated_config, force_file_fallback):
    backend = storage.save_key(FAKE_ADMIN_KEY)
    assert backend == storage.BACKEND_FILE
    assert storage.get_key() == FAKE_ADMIN_KEY
    assert storage.fallback_file_path().exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions only")
def test_file_fallback_is_owner_only_0600(isolated_config, force_file_fallback):
    storage.save_key(FAKE_ADMIN_KEY)
    mode = stat.S_IMODE(storage.fallback_file_path().stat().st_mode)
    assert mode == 0o600, f"expected 0600, got {oct(mode)}"


def test_file_fallback_delete(isolated_config, force_file_fallback):
    storage.save_key(FAKE_ADMIN_KEY)
    assert storage.delete_key() is True
    assert not storage.fallback_file_path().exists()
    assert storage.get_key() is None


def test_key_is_never_written_into_project_dir(isolated_config, force_file_fallback):
    """The stored file must live under the temp config dir, not the cwd."""
    storage.save_key(FAKE_ADMIN_KEY)
    path = storage.fallback_file_path()
    assert str(isolated_config) in str(path)
    assert os.getcwd() not in str(path.parent)


# --- Environment variable convenience ----------------------------------------

def test_env_var_takes_precedence_and_writes_nothing(isolated_config, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_ADMIN_KEY)
    assert storage.get_key() == FAKE_ADMIN_KEY
    # Nothing should have been written to disk just by reading the env var.
    assert not storage.fallback_file_path().exists()


def test_refuses_empty_key(isolated_config, force_file_fallback):
    with pytest.raises(ValueError):
        storage.save_key("   ")
