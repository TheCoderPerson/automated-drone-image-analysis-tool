"""
CalTopoSecretStore - where CalTopo secrets live on this computer.

The CalTopo API credential secret signs every request made as the team; it
used to be XOR-ed with a key derived from the home directory and user name
and written to the application settings, which anyone who can read those
settings can reverse. It now goes to the operating system's credential
store (Windows Credential Manager, macOS Keychain, the Secret Service on
Linux) through the ``keyring`` package.

Where no credential store is available - ``keyring`` missing, or a Linux
session without a Secret Service - secrets are held in memory for the rest
of the session instead of being written anywhere weaker. The operator then
enters them again after a restart.
"""

from core.services.LoggerService import LoggerService

SERVICE_NAME = "ADIAT CalTopo"


class MemorySecretStore:
    """Secrets held for this process only."""

    persistent = False

    def __init__(self):
        self._values = {}

    def get(self, name):
        """The secret stored under *name*, or None."""
        return self._values.get(name)

    def set(self, name, value):
        """Store *value* under *name*."""
        self._values[name] = value

    def delete(self, name):
        """Forget *name*; absent names are ignored."""
        self._values.pop(name, None)


class KeyringSecretStore:
    """Secrets in the operating system's credential store."""

    persistent = True

    def __init__(self, keyring_module):
        """
        Args:
            keyring_module: The ``keyring`` module, or anything with its
                ``get_password``/``set_password``/``delete_password``.
        """
        self._keyring = keyring_module

    def get(self, name):
        """The secret stored under *name*, or None."""
        return self._keyring.get_password(SERVICE_NAME, name)

    def set(self, name, value):
        """Store *value* under *name*."""
        self._keyring.set_password(SERVICE_NAME, name, value)

    def delete(self, name):
        """Forget *name*; absent names are ignored."""
        try:
            self._keyring.delete_password(SERVICE_NAME, name)
        except Exception:
            # keyring raises PasswordDeleteError for a missing entry; nothing
            # to forget is not a failure.
            if self.get(name) is not None:
                raise


# One per process, so every helper instance sees what another stored when
# there is no credential store to share through.
_session_store = MemorySecretStore()


def default_secret_store(logger=None):
    """The OS credential store when there is a usable one, else memory.

    Args:
        logger: Optional LoggerService for the fallback notice.

    Returns:
        KeyringSecretStore or MemorySecretStore
    """
    try:
        import keyring
        backend = keyring.get_keyring()
        # keyring's "fail" and "null" backends (priority <= 0) are what it
        # returns when nothing real is available.
        if getattr(backend, 'priority', 0) > 0:
            return KeyringSecretStore(keyring)
        reason = f"no usable credential store ({type(backend).__name__})"
    except Exception as e:
        reason = f"keyring unavailable ({e})"
    (logger or LoggerService()).warning(
        f"CalTopo secrets will be kept for this session only: {reason}")
    return _session_store
