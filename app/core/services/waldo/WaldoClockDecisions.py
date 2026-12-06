"""
WaldoClockDecisions - Remembered camera clock-correction choices.

Stores the operator's accepted correction (or explicit "Don't ask again")
per camera for every folder of a WALDO image set, so the pre-pass neither
re-asks on every open nor loses the choice for images added later. Shared by
WaldoPrePassController (folder-open flow) and the Person Reference dialog's
manual "Adjust clock" flow. Scoping rules: see WaldoDecisionStore.

Decision payload shape:
    {'decision': 'accepted', 'face_shift_h': int, 'tz_text': str}
    {'decision': 'declined'}     (only ever written by "Don't ask again")
"""

from typing import Iterable, Optional

from core.services.SettingsService import SettingsService
from core.services.waldo.WaldoDecisionStore import (  # noqa: F401  (re-exported)
    WaldoDecisionStore,
    folder_key_for,
    folder_keys_for,
)

CLOCK_DECISIONS_SETTING = 'WaldoClockCorrections'

_STORE = WaldoDecisionStore(CLOCK_DECISIONS_SETTING)


def get_decisions(settings_service: Optional[SettingsService] = None) -> dict:
    """All stored decisions ({key: decision_dict})."""
    return _STORE.get_decisions(settings_service)


def get_decision(folder_key: str,
                 settings_service: Optional[SettingsService] = None) -> Optional[dict]:
    """The stored decision under one exact key, or None."""
    return _STORE.get_decision(folder_key, settings_service)


def store_decision(folder_key: str, decision: dict,
                   settings_service: Optional[SettingsService] = None):
    """Persist (or overwrite) the decision under one exact key."""
    _STORE.store_decision(folder_key, decision, settings_service)


def clear_decision(folder_key: str,
                   settings_service: Optional[SettingsService] = None):
    """Remove the decision stored under one exact key."""
    _STORE.clear_decision(folder_key, settings_service)


def lookup(paths: Iterable[str], camera: Optional[int] = None,
           settings_service: Optional[SettingsService] = None) -> Optional[dict]:
    """The remembered choice for a camera's images, or None."""
    return _STORE.lookup(paths, camera, settings_service)


def store_for(paths: Iterable[str], decision: dict, camera: Optional[int] = None,
              settings_service: Optional[SettingsService] = None):
    """Remember a choice for a camera's images, under each of their folders."""
    _STORE.store_for(paths, decision, camera, settings_service)


def clear_for(paths: Iterable[str], camera: Optional[int] = None,
              settings_service: Optional[SettingsService] = None):
    _STORE.clear_for(paths, camera, settings_service)


def dismiss_for(paths: Iterable[str], camera: Optional[int] = None):
    """"Not Now" for a camera's images: not offered again until ADIAT restarts."""
    _STORE.dismiss_for(paths, camera)


def dismissed(paths: Iterable[str], camera: Optional[int] = None) -> bool:
    return _STORE.dismissed(paths, camera)


def forget_dismissals():
    _STORE.forget_dismissals()


def clear_all(settings_service: Optional[SettingsService] = None) -> int:
    """Forget every remembered clock choice; returns how many there were."""
    return _STORE.clear_all(settings_service)
