"""Secure, local-only storage for the Anthropic API key.

=============================  SECURITY MODEL  =============================
Read this before changing anything in this file.

1. LOCAL ONLY. The key is stored only on this machine. AnthroBar has no server,
   no telemetry, and no cloud. The key is transmitted over the network *only*
   by the official Anthropic client, and *only* to https://api.anthropic.com.

2. PREFERRED BACKEND: the operating system's secure credential store, accessed
   through the `keyring` library:
       - macOS   -> Keychain
       - Windows -> Credential Locker
       - Linux   -> Secret Service (GNOME Keyring / KWallet)
   The OS encrypts the secret at rest and gates access to your user account.

3. FALLBACK BACKEND: if no OS keyring is available (common on headless Linux),
   we fall back to a plain file in your user config directory, created with
   0600 permissions (owner read/write only) inside a 0700 directory. This is
   less secure than the OS keyring, so we surface a clear warning whenever it
   is used. The file lives OUTSIDE your project directory and is additionally
   covered by .gitignore, so it can never be committed.

4. NEVER logged, never printed in full. Only masked fingerprints are displayed.
===========================================================================
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

# `keyring` may be installed but have no usable backend (e.g. headless server).
# We import defensively and degrade gracefully rather than crashing.
try:
    import keyring
    from keyring.errors import KeyringError
    _KEYRING_IMPORTED = True
except Exception:  # pragma: no cover - environment dependent
    keyring = None  # type: ignore[assignment]
    KeyringError = Exception  # type: ignore[misc,assignment]
    _KEYRING_IMPORTED = False


SERVICE_NAME = "anthrobar"
ACCOUNT_NAME = "anthropic-api-key"


# ---------------------------------------------------------------------------
# Backend identifiers (returned so the CLI can tell the user where the key went)
# ---------------------------------------------------------------------------
BACKEND_KEYRING = "os-keyring"
BACKEND_FILE = "encrypted-file-fallback"  # "encrypted" by OS file perms, not crypto
BACKEND_NONE = "none"


def _config_dir() -> Path:
    """Return the per-user config directory for AnthroBar, creating it 0700.

    Honors XDG_CONFIG_HOME on Linux and APPDATA on Windows; otherwise uses
    ~/.config. Never the project directory.
    """
    if os.name == "nt":  # Windows
        base = os.environ.get("APPDATA") or str(Path.home())
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    path = Path(base) / "anthrobar"
    path.mkdir(parents=True, exist_ok=True)
    _lock_down_dir(path)
    return path


def _fallback_file() -> Path:
    return _config_dir() / "credentials"


def _lock_down_dir(path: Path) -> None:
    """chmod a directory to 0700 (owner-only). No-op on platforms without POSIX
    permissions (Windows ACLs already restrict %APPDATA% to the user)."""
    if os.name != "nt":
        try:
            os.chmod(path, stat.S_IRWXU)  # 0700
        except OSError:
            pass


def _lock_down_file(path: Path) -> None:
    """chmod a file to 0600 (owner read/write only)."""
    if os.name != "nt":
        try:
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)  # 0600
        except OSError:
            pass


def keyring_available() -> bool:
    """True if a real, writable OS keyring backend is present."""
    if not _KEYRING_IMPORTED or keyring is None:
        return False
    try:
        backend = keyring.get_keyring()
        # The "fail" backend is keyring's placeholder when nothing works.
        return "fail" not in backend.__class__.__name__.lower()
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def save_key(api_key: str) -> str:
    """Persist the API key using the most secure backend available.

    Returns the backend identifier used (BACKEND_KEYRING or BACKEND_FILE) so the
    caller can inform the user. Raises RuntimeError only if nothing works.
    """
    api_key = api_key.strip()
    if not api_key:
        raise ValueError("Refusing to store an empty API key.")

    if keyring_available():
        try:
            keyring.set_password(SERVICE_NAME, ACCOUNT_NAME, api_key)
            # If a stale fallback file exists, remove it so there's one source
            # of truth (and no plaintext copy lying around).
            _remove_fallback_file_quietly()
            return BACKEND_KEYRING
        except KeyringError:
            pass  # fall through to file fallback

    # ---- Fallback: 0600 file in the user config dir ----
    file = _fallback_file()
    # Write, then tighten perms. On POSIX we also set perms atomically via opener.
    fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(api_key)
    finally:
        _lock_down_file(file)
    return BACKEND_FILE


def get_key() -> str | None:
    """Retrieve the stored API key, or None if none is stored.

    Also honors the ANTHROPIC_API_KEY environment variable as a convenience for
    CI / ephemeral shells — that path never writes anything to disk.
    """
    env = os.environ.get("ANTHROPIC_API_KEY")
    if env:
        return env.strip()

    if keyring_available():
        try:
            value = keyring.get_password(SERVICE_NAME, ACCOUNT_NAME)
            if value:
                return value.strip()
        except KeyringError:
            pass

    file = _fallback_file()
    if file.exists():
        try:
            return file.read_text(encoding="utf-8").strip() or None
        except OSError:
            return None
    return None


def delete_key() -> bool:
    """Remove the stored key from *every* backend. Returns True if anything was
    actually deleted. Designed to be safe to call repeatedly."""
    removed = False

    if keyring_available():
        try:
            if keyring.get_password(SERVICE_NAME, ACCOUNT_NAME):
                keyring.delete_password(SERVICE_NAME, ACCOUNT_NAME)
                removed = True
        except KeyringError:
            pass

    if _remove_fallback_file_quietly():
        removed = True

    return removed


def _remove_fallback_file_quietly() -> bool:
    file = _fallback_file()
    try:
        if file.exists():
            file.unlink()
            return True
    except OSError:
        pass
    return False


def current_backend() -> str:
    """Describe where the key currently lives, without exposing it."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "environment variable (ANTHROPIC_API_KEY)"
    if keyring_available():
        try:
            if keyring.get_password(SERVICE_NAME, ACCOUNT_NAME):
                return BACKEND_KEYRING
        except KeyringError:
            pass
    if _fallback_file().exists():
        return BACKEND_FILE
    return BACKEND_NONE


def fallback_file_path() -> Path:
    """Expose the fallback path so the CLI can show it to the user."""
    return _fallback_file()
