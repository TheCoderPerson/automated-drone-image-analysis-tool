"""
CalTopoCredentialHelper - Storage of the CalTopo API credentials.

The Team ID and Credential ID are identifiers and stay in the application
settings. The Credential Secret goes to the operating system's credential
store (see CalTopoSecretStore). Earlier versions XOR-ed it into the settings
as ``credential_secret_encrypted``; that value is still read, moved to the
credential store and deleted the first time it is found.
"""

import base64
import hashlib
import os
from PySide6.QtCore import QSettings

from core.services.LoggerService import LoggerService
from core.services.export import CalTopoSecretStore as secret_stores
from core.services.export.CalTopoAPIService import decode_credential_secret

# Name of the secret in the credential store.
SECRET_NAME = "credential_secret"
# Settings key of the obfuscated secret written by earlier versions.
LEGACY_SECRET_KEY = "credential_secret_encrypted"


class CalTopoCredentialHelper:
    """Helper class for managing CalTopo API credentials."""

    def __init__(self, settings=None, secret_store=None, logger=None):
        """Initialize the credential helper.

        Args:
            settings: Optional QSettings backing store. Defaults to the real
                per-user store. Tests must pass an isolated one: writing
                fixture credentials into the shared store overwrites whatever
                the user actually configured.
            secret_store: Where the secret is kept. Defaults to the OS
                credential store, or memory when there is none.
            logger: Optional LoggerService.
        """
        self.settings = settings if settings is not None else QSettings("ADIAT", "CalTopoAPI")
        self.logger = logger or LoggerService()
        self.secret_store = secret_store if secret_store is not None else \
            secret_stores.default_secret_store(self.logger)
        self._encryption_key = self._get_encryption_key()

    def _get_encryption_key(self):
        """Generate a system-specific encryption key.

        Returns:
            bytes: Encryption key derived from system information
        """
        # Use a combination of system-specific data to create a key
        # This ensures the key is consistent per system but not easily guessable
        system_data = (
            os.path.expanduser("~") +  # User home directory
            os.environ.get("COMPUTERNAME", "") +  # Windows computer name
            os.environ.get("USERNAME", "")  # Username
        ).encode('utf-8')

        # Create a 32-byte key using SHA-256
        key = hashlib.sha256(system_data).digest()
        return key

    def _simple_encrypt(self, plaintext):
        """The XOR obfuscation earlier versions stored the secret with.

        Not encryption: anyone who can read the settings can reverse it.
        Nothing is written with it any more; it remains so the legacy format
        can be produced in tests and read back for migration.

        Args:
            plaintext (str): Text to encrypt

        Returns:
            str: Base64-encoded encrypted text
        """
        if not plaintext:
            return ""

        key = self._encryption_key
        plaintext_bytes = plaintext.encode('utf-8')

        # XOR encryption with key cycling
        encrypted = bytearray()
        for i, byte in enumerate(plaintext_bytes):
            encrypted.append(byte ^ key[i % len(key)])

        # Return base64-encoded result
        return base64.b64encode(bytes(encrypted)).decode('utf-8')

    def _simple_decrypt(self, ciphertext):
        """Simple XOR-based decryption.

        Args:
            ciphertext (str): Base64-encoded encrypted text

        Returns:
            str: Decrypted text
        """
        if not ciphertext:
            return ""

        try:
            encrypted_bytes = base64.b64decode(ciphertext.encode('utf-8'))
            key = self._encryption_key

            # XOR decryption (same as encryption for XOR)
            decrypted = bytearray()
            for i, byte in enumerate(encrypted_bytes):
                decrypted.append(byte ^ key[i % len(key)])

            return bytes(decrypted).decode('utf-8')
        except Exception:
            return ""

    def save_credentials(self, team_id, credential_id, credential_secret):
        """Save the credentials; the secret goes to the credential store.

        Args:
            team_id (str): Team ID
            credential_id (str): Credential ID
            credential_secret (str): Credential Secret

        Returns:
            bool: True when the secret will survive a restart, False when it
            is held for this session only (no credential store available).
        """
        self.settings.setValue("team_id", team_id)
        self.settings.setValue("credential_id", credential_id)
        # Never written in the old form again, whatever happens below
        self.settings.remove(LEGACY_SECRET_KEY)
        self.settings.sync()
        return self._store_secret(credential_secret)

    def _store_secret(self, credential_secret):
        """Put the secret in the credential store, or memory if that fails.

        Returns:
            bool: True when it was stored persistently.
        """
        try:
            self.secret_store.set(SECRET_NAME, credential_secret)
            return bool(getattr(self.secret_store, 'persistent', False))
        except Exception as e:
            self.logger.warning(
                f"Could not save the CalTopo credential secret to the credential store; "
                f"keeping it for this session only: {e}")
            self.secret_store = secret_stores._session_store
            self.secret_store.set(SECRET_NAME, credential_secret)
            return False

    def is_secret_persistent(self):
        """Whether a saved secret will still be there after a restart."""
        return bool(getattr(self.secret_store, 'persistent', False))

    def get_credentials(self):
        """Retrieve the stored credentials.

        Returns:
            tuple: (team_id, credential_id, credential_secret) or (None, None, None) if not found
        """
        team_id = self.settings.value("team_id")
        credential_id = self.settings.value("credential_id")
        if not team_id or not credential_id:
            return None, None, None

        try:
            credential_secret = self.secret_store.get(SECRET_NAME)
        except Exception as e:
            self.logger.warning(f"Could not read the CalTopo credential secret: {e}")
            credential_secret = None
        if not credential_secret:
            credential_secret = self._migrate_legacy_secret()
        if not credential_secret:
            return None, None, None
        return team_id, credential_id, credential_secret

    def _migrate_legacy_secret(self):
        """Read a secret stored by an earlier version and move it.

        The legacy value is deleted once the credential store holds the
        secret. Without a credential store it is left in place - deleting it
        would lose the operator's credentials at the next restart - and it is
        removed when new credentials are saved or the operator signs out.

        Returns:
            str or None: The secret, or None when there is no legacy value.
        """
        encrypted_secret = self.settings.value(LEGACY_SECRET_KEY)
        if not encrypted_secret:
            return None
        credential_secret = self._simple_decrypt(encrypted_secret)
        if not credential_secret:
            return None
        if self.is_secret_persistent():
            try:
                self.secret_store.set(SECRET_NAME, credential_secret)
                self.settings.remove(LEGACY_SECRET_KEY)
                self.settings.sync()
                self.logger.info("Moved the CalTopo credential secret to the system credential store.")
            except Exception as e:
                self.logger.warning(f"Could not move the CalTopo credential secret: {e}")
        return credential_secret

    def has_credentials(self):
        """Check if a *usable* set of credentials is stored.

        A secret that cannot be decoded can never produce a valid request
        signature, so it is reported as absent. Callers gate the credential
        prompt on this: treating an unusable secret as present locks the user
        out of the only dialog that could correct it. Note that
        ``_simple_decrypt`` returns "" on failure, so a corrupt stored blob
        lands here too.

        Returns:
            bool: True if credentials exist and the secret is decodable.
        """
        team_id, credential_id, credential_secret = self.get_credentials()
        if not team_id or not credential_id or not credential_secret:
            return False

        try:
            decode_credential_secret(credential_secret)
        except ValueError:
            return False
        return True

    def clear_credentials(self):
        """Forget the credentials everywhere they may be kept.

        Returns:
            bool: True when everything was removed; False when the credential
            store refused (the identifiers and legacy value are gone anyway).
        """
        self.settings.remove("team_id")
        self.settings.remove("credential_id")
        self.settings.remove(LEGACY_SECRET_KEY)
        self.settings.sync()
        secret_stores._session_store.delete(SECRET_NAME)
        try:
            self.secret_store.delete(SECRET_NAME)
        except Exception as e:
            self.logger.error(f"Could not remove the CalTopo credential secret from the credential store: {e}")
            return False
        return True
