"""
Comprehensive tests for CalTopoCredentialHelper.

Tests credential encryption, storage, and retrieval.
"""

import pytest
from unittest.mock import patch, MagicMock
from PySide6.QtCore import QSettings
from core.services.export.CalTopoCredentialHelper import CalTopoCredentialHelper
from core.services.export.CalTopoSecretStore import MemorySecretStore


class PersistentFakeStore(MemorySecretStore):
    """Stands in for the OS credential store."""

    persistent = True


@pytest.fixture
def secret_store():
    return PersistentFakeStore()


@pytest.fixture
def credential_helper(isolated_qsettings, secret_store):
    """A credential helper backed by throwaway settings and a fake keychain.

    These tests call save_credentials(); against the default backing store
    that overwrites the developer's real CalTopo API credentials.
    """
    return CalTopoCredentialHelper(settings=isolated_qsettings, secret_store=secret_store)


@pytest.fixture
def sample_credentials():
    """Sample credentials for testing."""
    return {
        'team_id': 'ABC123',
        'credential_id': 'cred_id_123',
        'credential_secret': 'test_secret_key_12345678901234567890'
    }


def test_credential_helper_initialization(credential_helper):
    """Test CalTopoCredentialHelper initialization."""
    assert credential_helper is not None
    assert credential_helper.settings is not None
    assert credential_helper._encryption_key is not None
    assert len(credential_helper._encryption_key) == 32  # SHA-256 produces 32 bytes


def test_get_encryption_key(credential_helper):
    """Test encryption key generation."""
    key1 = credential_helper._get_encryption_key()
    key2 = credential_helper._get_encryption_key()

    # Same system should produce same key
    assert key1 == key2
    assert len(key1) == 32
    assert isinstance(key1, bytes)


def test_simple_encrypt_decrypt(credential_helper):
    """Test encryption and decryption round-trip."""
    plaintext = "test_secret_12345"

    encrypted = credential_helper._simple_encrypt(plaintext)
    assert encrypted != plaintext
    assert encrypted is not None
    assert len(encrypted) > 0

    decrypted = credential_helper._simple_decrypt(encrypted)
    assert decrypted == plaintext


def test_simple_encrypt_decrypt_empty_string(credential_helper):
    """Test encryption/decryption with empty string."""
    plaintext = ""

    encrypted = credential_helper._simple_encrypt(plaintext)
    assert encrypted == ""

    decrypted = credential_helper._simple_decrypt(encrypted)
    assert decrypted == ""


def test_simple_encrypt_decrypt_unicode(credential_helper):
    """Test encryption/decryption with unicode characters."""
    plaintext = "test_秘密_🔐_123"

    encrypted = credential_helper._simple_encrypt(plaintext)
    decrypted = credential_helper._simple_decrypt(encrypted)

    assert decrypted == plaintext


def test_simple_decrypt_invalid_base64(credential_helper):
    """Test decryption with invalid base64."""
    invalid_ciphertext = "not_valid_base64!!!"

    decrypted = credential_helper._simple_decrypt(invalid_ciphertext)
    assert decrypted == ""


def test_save_credentials(credential_helper, sample_credentials):
    """Test saving credentials."""
    credential_helper.save_credentials(
        sample_credentials['team_id'],
        sample_credentials['credential_id'],
        sample_credentials['credential_secret']
    )

    # Identifiers in the settings; the secret only in the credential store
    team_id = credential_helper.settings.value("team_id")
    credential_id = credential_helper.settings.value("credential_id")

    assert team_id == sample_credentials['team_id']
    assert credential_id == sample_credentials['credential_id']
    assert credential_helper.settings.value("credential_secret_encrypted") is None
    assert credential_helper.secret_store.get("credential_secret") == sample_credentials['credential_secret']
    assert sample_credentials['credential_secret'] not in str(
        [credential_helper.settings.value(key) for key in credential_helper.settings.allKeys()])


def test_get_credentials(credential_helper, sample_credentials):
    """Test retrieving credentials."""
    # Save credentials first
    credential_helper.save_credentials(
        sample_credentials['team_id'],
        sample_credentials['credential_id'],
        sample_credentials['credential_secret']
    )

    # Retrieve credentials
    team_id, credential_id, credential_secret = credential_helper.get_credentials()

    assert team_id == sample_credentials['team_id']
    assert credential_id == sample_credentials['credential_id']
    assert credential_secret == sample_credentials['credential_secret']


def test_get_credentials_not_found(credential_helper):
    """Test retrieving credentials when none are stored."""
    # Clear any existing credentials
    credential_helper.clear_credentials()

    team_id, credential_id, credential_secret = credential_helper.get_credentials()

    assert team_id is None
    assert credential_id is None
    assert credential_secret is None


def test_has_credentials_true(credential_helper, sample_credentials):
    """Test has_credentials when credentials exist."""
    credential_helper.save_credentials(
        sample_credentials['team_id'],
        sample_credentials['credential_id'],
        sample_credentials['credential_secret']
    )

    assert credential_helper.has_credentials() is True


def test_has_credentials_false(credential_helper):
    """Test has_credentials when no credentials exist."""
    credential_helper.clear_credentials()

    assert credential_helper.has_credentials() is False


def test_has_credentials_partial(credential_helper, sample_credentials):
    """Test has_credentials when only partial credentials exist."""
    credential_helper.clear_credentials()
    credential_helper.settings.setValue("team_id", sample_credentials['team_id'])
    # Missing credential_id and secret

    assert credential_helper.has_credentials() is False


def test_clear_credentials(credential_helper, sample_credentials):
    """Test clearing credentials."""
    # Save credentials first
    credential_helper.save_credentials(
        sample_credentials['team_id'],
        sample_credentials['credential_id'],
        sample_credentials['credential_secret']
    )

    # Verify they exist
    assert credential_helper.has_credentials() is True

    # Clear them
    credential_helper.clear_credentials()

    # Verify they're gone
    assert credential_helper.has_credentials() is False
    team_id, credential_id, credential_secret = credential_helper.get_credentials()
    assert team_id is None
    assert credential_id is None
    assert credential_secret is None


def test_credential_storage_is_isolated_from_real_user_settings(credential_helper):
    """Saving fixture credentials must not touch the developer's own config.

    This suite calls save_credentials() with fixture values. Against the real
    QSettings backend (HKCU\\Software\\ADIAT\\CalTopoAPI on Windows) that
    silently overwrites the user's actual CalTopo API credentials, which then
    fail to authenticate until they are re-entered by hand. conftest redirects
    QSettings into a temp directory; this test guards that redirection.
    """
    assert credential_helper.settings.format() == QSettings.IniFormat
    location = credential_helper.settings.fileName().replace("\\", "/")
    assert "adiat-test-qsettings-" in location
    assert "HKEY_CURRENT_USER" not in location

    # And the real store is genuinely a different object/location.
    real_helper = CalTopoCredentialHelper()
    assert real_helper.settings.fileName() != credential_helper.settings.fileName()


def test_has_credentials_false_when_secret_is_not_base64(credential_helper):
    """A stored secret that can never sign a request counts as absent.

    Reproduces the field failure: a non-base64 value in the Secret field made
    has_credentials() report True, so the credential dialog never reappeared
    and the only way to correct it was editing QSettings by hand.
    """
    credential_helper.clear_credentials()
    credential_helper.save_credentials('ABC123', 'cred_id_123', '2GmR7xQp!wZ#4kLd')

    # The value round-trips through storage unchanged...
    _, _, stored_secret = credential_helper.get_credentials()
    assert stored_secret == '2GmR7xQp!wZ#4kLd'

    # ...but it is not usable, so the app must prompt again.
    assert credential_helper.has_credentials() is False


def test_has_credentials_true_for_valid_base64_secret(credential_helper):
    """A real base64 secret is still reported as present (no regression)."""
    import base64

    credential_helper.clear_credentials()
    secret = base64.b64encode(b'a-real-looking-hmac-key-0123456789').decode()
    credential_helper.save_credentials('ABC123', 'cred_id_123', secret)

    assert credential_helper.has_credentials() is True


def test_has_credentials_false_when_secret_decrypts_empty(credential_helper):  # legacy format
    """A corrupt stored blob decrypts to "" and must not count as present."""
    credential_helper.clear_credentials()
    credential_helper.settings.setValue("team_id", 'ABC123')
    credential_helper.settings.setValue("credential_id", 'cred_id_123')
    credential_helper.settings.setValue("credential_secret_encrypted", "not_valid_base64!!!")
    credential_helper.settings.sync()

    assert credential_helper._simple_decrypt("not_valid_base64!!!") == ""
    assert credential_helper.has_credentials() is False


def test_save_and_retrieve_multiple_times(credential_helper, sample_credentials):
    """Test saving and retrieving credentials multiple times."""
    # Save first set
    credential_helper.save_credentials(
        sample_credentials['team_id'],
        sample_credentials['credential_id'],
        sample_credentials['credential_secret']
    )

    team_id1, cred_id1, cred_secret1 = credential_helper.get_credentials()

    # Save different credentials
    credential_helper.save_credentials(
        "XYZ789",
        "cred_id_456",
        "different_secret"
    )

    team_id2, cred_id2, cred_secret2 = credential_helper.get_credentials()

    assert team_id2 == "XYZ789"
    assert cred_id2 == "cred_id_456"
    assert cred_secret2 == "different_secret"
    assert team_id2 != team_id1


# ---------------------------------------------------------------------------
# The secret leaves the settings: credential store, migration, fallback
# ---------------------------------------------------------------------------

def _write_legacy(helper, team_id, credential_id, secret):
    """The settings exactly as an earlier version left them."""
    helper.settings.setValue("team_id", team_id)
    helper.settings.setValue("credential_id", credential_id)
    helper.settings.setValue("credential_secret_encrypted", helper._simple_encrypt(secret))
    helper.settings.sync()


def test_a_legacy_secret_is_read_and_moved_to_the_credential_store(credential_helper, secret_store):
    _write_legacy(credential_helper, 'ABC123', 'cred_id_123', 'legacy_secret')

    assert credential_helper.get_credentials() == ('ABC123', 'cred_id_123', 'legacy_secret')

    assert secret_store.get("credential_secret") == 'legacy_secret'
    assert credential_helper.settings.value("credential_secret_encrypted") is None
    # ...and it keeps working from the new location
    assert credential_helper.get_credentials() == ('ABC123', 'cred_id_123', 'legacy_secret')


def test_without_a_credential_store_a_legacy_secret_is_kept_not_lost(isolated_qsettings):
    """Deleting it with nowhere better to put it would lock the operator out
    at the next restart."""
    helper = CalTopoCredentialHelper(settings=isolated_qsettings, secret_store=MemorySecretStore())
    _write_legacy(helper, 'ABC123', 'cred_id_123', 'legacy_secret')

    assert helper.get_credentials() == ('ABC123', 'cred_id_123', 'legacy_secret')
    assert helper.settings.value("credential_secret_encrypted") is not None


def test_saving_replaces_a_legacy_secret(credential_helper, secret_store):
    _write_legacy(credential_helper, 'ABC123', 'cred_id_123', 'legacy_secret')

    assert credential_helper.save_credentials('ABC123', 'cred_id_123', 'new_secret') is True

    assert credential_helper.settings.value("credential_secret_encrypted") is None
    assert credential_helper.get_credentials()[2] == 'new_secret'


def test_without_a_credential_store_the_secret_is_kept_for_the_session_only(isolated_qsettings):
    helper = CalTopoCredentialHelper(settings=isolated_qsettings, secret_store=MemorySecretStore())

    assert helper.save_credentials('ABC123', 'cred_id_123', 'secret') is False
    assert helper.is_secret_persistent() is False
    assert helper.get_credentials() == ('ABC123', 'cred_id_123', 'secret')
    assert helper.settings.value("credential_secret_encrypted") is None


def test_a_failing_credential_store_falls_back_to_the_session(isolated_qsettings):
    class RefusingStore(PersistentFakeStore):
        def set(self, name, value):
            raise RuntimeError("keychain locked")

    helper = CalTopoCredentialHelper(settings=isolated_qsettings, secret_store=RefusingStore())

    assert helper.save_credentials('ABC123', 'cred_id_123', 'secret') is False
    assert helper.get_credentials() == ('ABC123', 'cred_id_123', 'secret')
    assert helper.settings.value("credential_secret_encrypted") is None


def test_clearing_forgets_the_secret_everywhere(credential_helper, secret_store):
    _write_legacy(credential_helper, 'ABC123', 'cred_id_123', 'legacy_secret')
    secret_store.set("credential_secret", 'stored_secret')

    assert credential_helper.clear_credentials() is True

    assert secret_store.get("credential_secret") is None
    assert credential_helper.settings.value("credential_secret_encrypted") is None
    assert credential_helper.get_credentials() == (None, None, None)


def test_the_default_store_is_never_the_real_keychain_in_tests(isolated_qsettings):
    """conftest swaps the default for memory; a test saving fixture
    credentials must not reach the developer's own keychain."""
    helper = CalTopoCredentialHelper(settings=isolated_qsettings)
    assert isinstance(helper.secret_store, MemorySecretStore)
