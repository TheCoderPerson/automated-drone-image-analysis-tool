"""
WaldoDecisionStore - Shared persistence for remembered WALDO operator choices.

The clock-correction and flight-log stages each remember the operator's
choice in a JSON dict in application settings, keyed by image folder. Three
rules hold for both:

* **A decision covers a set of images, not one folder.** The viewer lists a
  mission recursively, so one WALDO set can span several sortie folders. A
  choice is stored under the key of EVERY folder holding images of the set,
  and read back by looking those keys up in sorted order - so the folder-open
  flow and the Person Reference dialog, which both resolve the same set,
  always agree, and opening a single sortie later still finds it.
* **A clock is a camera's, not the aircraft's.** WALDO flies two camera
  bodies with independent clocks, so clock choices carry a camera index
  (``<folder>|cam<N>``). A folder-level entry written before cameras were
  separated still applies to both, so upgrading never re-asks.
* **Only an explicit "Don't ask again" is a standing refusal.** Dismissing an
  offer ("Not Now") is held in memory for this run of ADIAT only, never in
  settings: the same images are offered at analysis start and again when
  the results open, and one dismissal answers both. Every remembered choice
  can be forgotten from Preferences.
"""

import json
import os
from typing import Iterable, List, Optional

from core.services.SettingsService import SettingsService


def folder_key_for(path: str) -> str:
    """Canonical settings key for the folder containing an image path."""
    return os.path.normcase(os.path.abspath(os.path.dirname(path)))


def folder_keys_for(paths: Iterable[str]) -> List[str]:
    """Sorted, de-duplicated folder keys of every path in a set."""
    return sorted({folder_key_for(p) for p in paths if p})


def _scoped(folder_key: str, camera: Optional[int]) -> str:
    return folder_key if camera is None else f"{folder_key}|cam{int(camera)}"


class WaldoDecisionStore:
    """One JSON dict of decisions in one settings value."""

    def __init__(self, setting_name: str):
        self.setting_name = setting_name
        self._dismissed = set()  # scoped keys dismissed this session (never persisted)

    # -- raw dict -------------------------------------------------------

    def get_decisions(self, settings_service: Optional[SettingsService] = None) -> dict:
        settings_service = settings_service or SettingsService()
        raw = settings_service.get_setting(self.setting_name)
        if not raw:
            return {}
        try:
            decisions = json.loads(raw)
            return decisions if isinstance(decisions, dict) else {}
        except (TypeError, ValueError):
            return {}

    def _save(self, decisions: dict, settings_service: SettingsService):
        settings_service.set_setting(self.setting_name, json.dumps(decisions))

    # -- single key (kept for existing callers) -------------------------

    def get_decision(self, key: str,
                     settings_service: Optional[SettingsService] = None) -> Optional[dict]:
        return self.get_decisions(settings_service).get(key)

    def store_decision(self, key: str, decision: dict,
                       settings_service: Optional[SettingsService] = None):
        settings_service = settings_service or SettingsService()
        decisions = self.get_decisions(settings_service)
        decisions[key] = decision
        self._save(decisions, settings_service)

    def clear_decision(self, key: str,
                       settings_service: Optional[SettingsService] = None):
        settings_service = settings_service or SettingsService()
        decisions = self.get_decisions(settings_service)
        if key in decisions:
            del decisions[key]
            self._save(decisions, settings_service)

    # -- image sets -----------------------------------------------------

    def lookup(self, paths: Iterable[str], camera: Optional[int] = None,
               settings_service: Optional[SettingsService] = None) -> Optional[dict]:
        """The remembered decision for a set of images, or None.

        Folder keys are tried in sorted order; for each, the camera-scoped
        entry wins over a legacy folder-level one.
        """
        decisions = self.get_decisions(settings_service)
        for key in folder_keys_for(paths):
            for scoped in ((_scoped(key, camera), key) if camera is not None else (key,)):
                decision = decisions.get(scoped)
                if isinstance(decision, dict):
                    return decision
        return None

    def store_for(self, paths: Iterable[str], decision: dict, camera: Optional[int] = None,
                  settings_service: Optional[SettingsService] = None):
        """Remember ``decision`` under every folder of the set."""
        keys = folder_keys_for(paths)
        if not keys:
            return
        settings_service = settings_service or SettingsService()
        decisions = self.get_decisions(settings_service)
        for key in keys:
            decisions[_scoped(key, camera)] = decision
            if camera is not None:
                # A legacy folder-level entry would otherwise keep answering
                # for the OTHER camera after this one changes its mind.
                legacy = decisions.get(key)
                if isinstance(legacy, dict):
                    other = 1 - int(camera) if int(camera) in (0, 1) else None
                    if other is not None:
                        decisions.setdefault(_scoped(key, other), legacy)
                    del decisions[key]
        self._save(decisions, settings_service)

    def clear_for(self, paths: Iterable[str], camera: Optional[int] = None,
                  settings_service: Optional[SettingsService] = None):
        """Forget the set's decisions (camera-scoped, or every camera)."""
        settings_service = settings_service or SettingsService()
        decisions = self.get_decisions(settings_service)
        keys = set(folder_keys_for(paths))
        changed = False
        for stored in list(decisions):
            folder, _sep, cam = stored.partition('|')
            if folder not in keys:
                continue
            if camera is None or cam in ('', f"cam{int(camera)}"):
                del decisions[stored]
                changed = True
        if changed:
            self._save(decisions, settings_service)

    # -- this session only -----------------------------------------------

    def dismiss_for(self, paths: Iterable[str], camera: Optional[int] = None):
        """"Not Now": hold the offer back for these images until ADIAT restarts."""
        for key in folder_keys_for(paths):
            self._dismissed.add(_scoped(key, camera))

    def dismissed(self, paths: Iterable[str], camera: Optional[int] = None) -> bool:
        """True when every folder of the set was dismissed this session; a
        sortie folder added since brings the offer back."""
        keys = folder_keys_for(paths)
        return bool(keys) and all(_scoped(key, camera) in self._dismissed for key in keys)

    def forget_dismissals(self):
        self._dismissed.clear()

    def clear_all(self, settings_service: Optional[SettingsService] = None) -> int:
        """Forget every remembered decision (and this session's dismissals);
        returns how many were stored."""
        self.forget_dismissals()
        settings_service = settings_service or SettingsService()
        count = len(self.get_decisions(settings_service))
        if count:
            self._save({}, settings_service)
        return count
