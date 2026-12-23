"""Remote server passwords in the system's keyring (the Secret Service
of GNOME Keyring or KWallet, the macOS Keychain, the Windows Credential
Locker), through the keyring package, keyed by the server's guid.

Komodo kept them in Mozilla's password manager; qtedit had them in
servers.json. Where no keyring can be used (no Secret Service running,
say), servers.json keeps them as before, readable by the user only.
"""

import logging

log = logging.getLogger(__name__)

SERVICE = "qtedit remote servers"

_UNCHECKED = object()
_backend = _UNCHECKED


def _keyring():
    """The keyring backend, or None when there is none to use."""
    global _backend
    if _backend is _UNCHECKED:
        _backend = None
        try:
            import keyring
            from keyring.backends import fail
            backend = keyring.get_keyring()
        except Exception as error:  # noqa: BLE001 (a broken D-Bus, an import problem)
            log.info("no keyring: %s", error)
            return None
        name = type(backend).__module__
        if isinstance(backend, fail.Keyring) or name.endswith(".null") \
                or (hasattr(backend, "backends") and not backend.backends):
            log.info("no keyring: %s", type(backend).__name__)
        else:
            _backend = backend
    return _backend


def reset():
    """Look for the keyring again (tests)."""
    global _backend
    _backend = _UNCHECKED


def available():
    return _keyring() is not None


def get(key):
    """The password, or None (none stored, or no keyring)."""
    backend = _keyring()
    if backend is None or not key:
        return None
    try:
        return backend.get_password(SERVICE, key)
    except Exception as error:  # noqa: BLE001 (locked, dismissed, D-Bus gone)
        log.warning("reading a server password from the keyring failed: %s", error)
        return None


def set(key, password):
    """Stores the password; False if that failed."""
    backend = _keyring()
    if backend is None or not key:
        return False
    try:
        backend.set_password(SERVICE, key, password)
    except Exception as error:  # noqa: BLE001
        log.warning("storing a server password in the keyring failed: %s", error)
        return False
    return True


def delete(key):
    backend = _keyring()
    if backend is None or not key:
        return False
    try:
        backend.delete_password(SERVICE, key)
    except Exception:  # noqa: BLE001 (not there is fine)
        return False
    return True
