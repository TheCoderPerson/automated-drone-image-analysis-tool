"""
WaldoFlightLogDecisions - Remembered flight-log choices.

Remembers whether the operator attached a ForeFlight track log to a WALDO
image set (and which file), or asked never to be offered one, so re-opens
silently re-apply to any new files instead of re-asking. A track log covers
one sortie, so the folder-open flow offers one per image folder; the choice
is stored for every folder of the set it was made for. Scoping rules: see
WaldoDecisionStore.

Decision payload shape:
    {'decision': 'accepted', 'log_path': str}   or   {'decision': 'declined'}
    ('declined' is only ever written by "Don't ask again".)
"""

from typing import Iterable, Optional

from core.services.SettingsService import SettingsService
from core.services.waldo.WaldoDecisionStore import (  # noqa: F401  (re-exported)
    WaldoDecisionStore,
    folder_key_for,
    folder_keys_for,
)

FLIGHTLOG_DECISIONS_SETTING = 'WaldoFlightLogs'

_STORE = WaldoDecisionStore(FLIGHTLOG_DECISIONS_SETTING)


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


def lookup(paths: Iterable[str],
           settings_service: Optional[SettingsService] = None) -> Optional[dict]:
    """The remembered choice for a set of images, or None."""
    return _STORE.lookup(paths, None, settings_service)


def store_for(paths: Iterable[str], decision: dict,
              settings_service: Optional[SettingsService] = None):
    """Remember a choice for a set of images, under each of their folders."""
    _STORE.store_for(paths, decision, None, settings_service)


def clear_for(paths: Iterable[str],
              settings_service: Optional[SettingsService] = None):
    _STORE.clear_for(paths, None, settings_service)


def dismiss_for(paths: Iterable[str]):
    """"Not Now" for a folder's images: not offered again until ADIAT restarts."""
    _STORE.dismiss_for(paths, None)


def dismissed(paths: Iterable[str]) -> bool:
    return _STORE.dismissed(paths, None)


def forget_dismissals():
    _STORE.forget_dismissals()


def clear_all(settings_service: Optional[SettingsService] = None) -> int:
    """Forget every remembered flight-log choice; returns how many there were."""
    return _STORE.clear_all(settings_service)
