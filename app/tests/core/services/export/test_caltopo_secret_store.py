"""Tests for CalTopoSecretStore: the OS credential store and its fallback."""

import sys
import types

import pytest

from core.services.export import CalTopoSecretStore as stores

# Captured at import, before conftest's per-test replacement of the default
_real_default_secret_store = stores.default_secret_store


class FakeKeyring:
    """The three keyring calls the store uses."""

    def __init__(self):
        self.values = {}

    def get_password(self, service, name):
        return self.values.get((service, name))

    def set_password(self, service, name, value):
        self.values[(service, name)] = value

    def delete_password(self, service, name):
        if (service, name) not in self.values:
            raise RuntimeError("PasswordDeleteError")
        del self.values[(service, name)]


def test_keyring_store_round_trip():
    keyring = FakeKeyring()
    store = stores.KeyringSecretStore(keyring)

    store.set("credential_secret", "s3cret")

    assert keyring.values == {(stores.SERVICE_NAME, "credential_secret"): "s3cret"}
    assert store.get("credential_secret") == "s3cret"
    assert store.persistent is True


def test_deleting_a_missing_secret_is_not_an_error():
    store = stores.KeyringSecretStore(FakeKeyring())
    store.delete("credential_secret")
    assert store.get("credential_secret") is None


def test_a_real_delete_failure_is_raised():
    class StuckKeyring(FakeKeyring):
        def delete_password(self, service, name):
            raise RuntimeError("access denied")

    keyring = StuckKeyring()
    keyring.set_password(stores.SERVICE_NAME, "credential_secret", "s3cret")

    with pytest.raises(RuntimeError, match="access denied"):
        stores.KeyringSecretStore(keyring).delete("credential_secret")


def test_memory_store_is_not_persistent():
    store = stores.MemorySecretStore()
    store.set("a", "1")
    assert store.get("a") == "1"
    store.delete("a")
    store.delete("a")
    assert store.get("a") is None
    assert store.persistent is False


def _fake_keyring_module(monkeypatch, priority):
    backend = types.SimpleNamespace(priority=priority)
    module = types.ModuleType("keyring")
    module.get_keyring = lambda: backend
    module.get_password = lambda *a: None
    module.set_password = lambda *a: None
    module.delete_password = lambda *a: None
    monkeypatch.setitem(sys.modules, "keyring", module)
    return module


def test_a_usable_keyring_backend_is_used(monkeypatch):
    module = _fake_keyring_module(monkeypatch, priority=5)
    store = _real_default_secret_store()
    assert isinstance(store, stores.KeyringSecretStore)
    assert store._keyring is module


def test_keyrings_fail_backend_means_memory(monkeypatch):
    _fake_keyring_module(monkeypatch, priority=0)
    assert _real_default_secret_store() is stores._session_store


def test_no_keyring_package_means_memory(monkeypatch):
    monkeypatch.setitem(sys.modules, "keyring", None)  # import raises ImportError
    assert _real_default_secret_store() is stores._session_store
