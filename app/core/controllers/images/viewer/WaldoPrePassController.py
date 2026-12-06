"""
WaldoPrePassController - Orchestrates the one-time WALDO metadata synthesis pass.

Runs when analysis starts (MainWindow, over the input tree, so GSD-based
algorithms read the synthesised altitude on the first analysis) and again in
the viewer's image-load sequence (results analysed elsewhere or before the
images were stamped): detects WALDO folders by filename
prefix plus EXIF camera maker, builds a TerrainService configured against the user's preferred DEM
provider, opens a modal WaldoPrePassDialog and blocks until the synthesis
finishes (or the user cancels). After this returns, the standard ImageService
metadata path will read the synthesised drone-dji XMP fields written to disk.

Also drives the operator-confirmed camera clock correction: when the pre-pass
audit detects the known clock-fault signature, a confirmation dialog offers a
non-destructive corrected capture time (stamped in the waldo XMP namespace).
Each camera body has its own clock, so detection, the offer and the
remembered choice are per camera across the whole image set; flight logs are
offered per sortie folder (see WaldoDecisionStore for the scoping rules).
"""

import os
from typing import Dict, List, Optional, Sequence

from core.services.LoggerService import LoggerService
from core.services.RecoverySessionService import RecoverySession
from core.services.SettingsService import SettingsService
from core.services.waldo import WaldoMetadataService
from core.services.waldo import WaldoClockDecisions
from core.services.waldo import WaldoFlightLogDecisions
from core.services.waldo.WaldoClockDecisions import CLOCK_DECISIONS_SETTING  # noqa: F401  (re-exported for tests)
from core.services.waldo.WaldoFlightLog import WaldoFlightLogService
from core.services.waldo import WaldoProcessResult
from helpers.PathHelper import iter_input_files
from core.views.images.viewer.dialogs.WaldoPrePassDialog import WaldoPrePassDialog
from core.views.images.viewer.dialogs.WaldoClockCorrectionDialog import WaldoClockCorrectionDialog
from core.views.images.viewer.dialogs.WaldoFlightLogDialog import WaldoFlightLogDialog


def invalidate_attitude_caches(viewer):
    """Best-effort invalidation of caches built from stamped attitude XMP.

    Needed after a MID-SESSION restamp (manual flight-log attach or clock
    amendment while the viewer is open): ImageService parses XMP once at
    construction, the GPS map caches per-image bearings and FOV parameters,
    and POD coverage products fingerprint only terrain settings - none of
    them notice the files changing underneath. Folder-open restamps run
    before any of these exist, so this is a no-op there.
    """
    if viewer is None:
        return
    if hasattr(viewer, 'current_image_service'):
        viewer.current_image_service = None
    # The AOI controller caches its own per-image AOIService (keyed only by
    # image index, which a restamp does not change); cursor-coordinate lookups
    # resolve through it, so a stale one shares GPS positions from the old
    # pose until the user changes images.
    aoi_controller = getattr(viewer, 'aoi_controller', None)
    if aoi_controller is not None:
        try:
            aoi_controller.invalidate_aoi_service_cache()
        except Exception:
            pass
    pod_cache = getattr(viewer, 'pod_result_cache', None)
    if pod_cache is not None:
        try:
            pod_cache.invalidate()
        except Exception:
            pass
    map_controller = getattr(viewer, 'gps_map_controller', None)
    map_dialog = getattr(map_controller, 'map_dialog', None)
    map_view = getattr(map_dialog, 'map_view', None)
    if map_view is not None:
        try:
            map_view._fov_cache = None
            for entry in getattr(map_view, 'gps_data', None) or []:
                if isinstance(entry, dict) and 'bearing' in entry:
                    entry['bearing'] = None
        except Exception:
            pass


class WaldoPrePassController:
    """Blocking-modal driver for WaldoMetadataService.process_folder."""

    def __init__(self, parent_viewer):
        self.parent = parent_viewer
        self.logger = LoggerService()
        self.settings_service = SettingsService()

    @staticmethod
    def is_waldo_folder(images: List[dict]) -> bool:
        """True if any image is a WALDO capture.

        A `0_*` / `1_*` filename prefix alone is not enough: the EXIF camera
        must be a WALDO body too, so renamed drone imagery never triggers
        the pre-pass (which would overwrite its real metadata).
        """
        if not images:
            return False
        for img in images:
            path = img.get('path') or ''
            if WaldoMetadataService.is_waldo_capture(path) is not None:
                return True
        return False

    def run_for_input_folder(self, input_dir: str, recursive: bool = True,
                             exclude_roots: Sequence[str] = ()) -> Optional[WaldoProcessResult]:
        """Pre-pass over an analysis input, enumerated as AnalyzeService will.

        Called before analysis starts, so the images the algorithms read
        already carry the synthesised altitude and attitude (#15: a GSD
        algorithm otherwise found no altitude on a folder's first run).
        """
        paths = list(iter_input_files(input_dir, recursive=recursive,
                                      exclude_roots=exclude_roots))
        return self.run_pre_pass_if_needed([{'path': p} for p in paths])

    def run_pre_pass_if_needed(self, images: List[dict]) -> Optional[WaldoProcessResult]:
        """Open the modal pre-pass dialog if any WALDO image needs synthesis.

        Returns silently (after the clock / flight-log offers) when every
        WALDO image already carries a current stamp made from the current
        inputs. Returns the synthesis result (an empty one when nothing
        needed writing), or None when the images hold no WALDO capture.
        """
        waldo_paths: List[str] = WaldoMetadataService.waldo_capture_paths(
            [img.get('path') or '' for img in images or []])
        if not waldo_paths:
            return None

        # Does any image need (re)synthesis? Not only "unstamped": a stamp
        # made with another DEM provider, or before a trigger log was found,
        # is stale too (WaldoMetadataService.synthesis_pending).
        kml_candidates = self._session_kml_candidates()
        dem_id = self._configured_dem_id()
        detect_service = WaldoMetadataService(
            terrain_service=None, extra_trigger_kml_paths=kml_candidates, dem_id=dem_id)
        try:
            any_pending = detect_service.synthesis_pending(waldo_paths)
        except Exception as e:
            self.logger.error(f"WaldoPrePassController: synthesis check failed - {e}")
            any_pending = True

        # Detect the clock fault BEFORE any stamping: the pre-pass rewrites
        # the files, which resets their mtime and destroys the file-time
        # evidence the detection relies on.
        proposals = self._detect_clock_faults(detect_service, waldo_paths)

        if not any_pending:
            self.logger.info("WaldoPrePassController: all WALDO images already processed.")
            self._offer_clock_corrections(waldo_paths, proposals, service=detect_service)
            # Strictly after the clock offer: the flight-log fit reads the
            # corrected capture times the offer may just have stamped.
            self._offer_flight_logs(waldo_paths, service=detect_service)
            return WaldoProcessResult(already_current=len(waldo_paths))

        # Build a TerrainService that respects the configured provider preference.
        try:
            from core.services.terrain import TerrainService
            terrain_service = TerrainService(settings_service=self.settings_service)
        except Exception as e:
            self.logger.error(f"WaldoPrePassController: failed to init TerrainService - {e}")
            terrain_service = None

        service = WaldoMetadataService(
            terrain_service=terrain_service,
            extra_trigger_kml_paths=kml_candidates, dem_id=dem_id)
        dialog = WaldoPrePassDialog(self.parent, service, waldo_paths)
        dialog.exec()
        result = dialog.result_data
        self.logger.info(
            "WaldoPrePassController: processed=%d already_current=%d errors=%d cancelled=%s"
            % (result.processed, result.already_current, len(result.errors), result.cancelled)
        )
        if not result.cancelled:
            self._offer_clock_corrections(waldo_paths, proposals, service=service)
            self._offer_flight_logs(waldo_paths, service=service)
        return result

    def _detect_clock_faults(self, service, waldo_paths: List[str]) -> Dict[int, object]:
        """Per-camera clock-fault proposals ({cam_idx: proposal or None}).

        Each body keeps its own clock: sampling the set as one let camera
        0's fault be "corrected" on camera 1's healthy images too.
        """
        proposals: Dict[int, object] = {}
        for cam, cam_paths in WaldoMetadataService.group_by_camera(waldo_paths).items():
            try:
                proposals[cam] = service.propose_clock_correction(cam_paths)
            except Exception as e:
                proposals[cam] = None
                self.logger.error(
                    f"WaldoPrePassController: clock-fault detection failed for camera {cam} - {e}")
        return proposals

    def _offer_clock_corrections(self, waldo_paths: List[str], proposals: Dict[int, object],
                                 service: Optional[WaldoMetadataService] = None):
        """Run the clock-correction offer once per camera."""
        for cam, cam_paths in WaldoMetadataService.group_by_camera(waldo_paths).items():
            self._offer_clock_correction(cam_paths, (proposals or {}).get(cam),
                                         service=service, camera=cam)

    def _offer_flight_logs(self, waldo_paths: List[str],
                           service: Optional[WaldoMetadataService] = None):
        """Run the flight-log offer once per sortie folder."""
        for folder_paths in WaldoMetadataService.group_by_folder(waldo_paths).values():
            self._offer_flight_log(folder_paths, service=service)

    # ------------------------------------------------------------------
    # Flight-log attitude
    # ------------------------------------------------------------------

    def _offer_flight_log(self, waldo_paths: List[str],
                          service: Optional[WaldoMetadataService] = None):
        """Discover, calibrate, and offer a ForeFlight track log for the folder.

        Runs strictly AFTER the clock-correction offer in both pre-pass
        branches: the fit resolves capture times through any correction just
        stamped, and its signature records the correction it used - a later
        clock change retriggers the restamp on the next open.

        A remembered acceptance re-applies silently (auto mode); a stored
        "Don't ask again" suppresses the offer; "Not Now" is held for this
        run of ADIAT only (never stored), so the viewer opening right after
        an analysis-start offer does not ask again. With no memory, only a candidate
        whose clock-offset fit actually matches these images opens the
        dialog. ``waldo_paths`` is one sortie folder's images.
        """
        if not waldo_paths:
            return
        try:
            decision = WaldoFlightLogDecisions.lookup(waldo_paths, self.settings_service)
            if decision and decision.get('decision') == 'declined':
                return

            flight_service = WaldoFlightLogService()
            candidates: List[str] = []
            remembered_path = (decision or {}).get('log_path')
            if remembered_path and os.path.isfile(remembered_path):
                candidates.append(remembered_path)
            auto = bool(decision and decision.get('decision') == 'accepted' and candidates)
            if not auto and WaldoFlightLogDecisions.dismissed(waldo_paths):
                return
            if not candidates:
                candidates = flight_service.candidate_files(os.path.dirname(waldo_paths[0]))
            if not candidates:
                return

            if service is None:
                service = WaldoMetadataService(terrain_service=None)
            dialog = WaldoFlightLogDialog(
                self.parent, service, flight_service, waldo_paths, candidates,
                auto_apply=auto)
            dialog.exec()

            if dialog.applied and dialog.fit is not None and not auto:
                if dialog.remember_choice:
                    WaldoFlightLogDecisions.store_for(waldo_paths, {
                        'decision': 'accepted',
                        'log_path': dialog.fit.log_path,
                    }, self.settings_service)
                else:
                    # Applied without "re-apply automatically": a stale
                    # remembered log must not overwrite this choice later.
                    WaldoFlightLogDecisions.clear_for(waldo_paths, self.settings_service)
            elif dialog.declined and getattr(dialog, 'never_ask', False):
                WaldoFlightLogDecisions.store_for(
                    waldo_paths, {'decision': 'declined'}, self.settings_service)
            elif dialog.declined:
                WaldoFlightLogDecisions.dismiss_for(waldo_paths)

            result = dialog.result_data
            self.logger.info(
                "WaldoPrePassController: flight log stamped=%d current=%d "
                "errors=%d declined=%s"
                % (result.processed, result.already_current, len(result.errors),
                   dialog.declined))
        except Exception as e:
            self.logger.error(f"WaldoPrePassController: flight-log offer failed - {e}")

    def _configured_dem_id(self) -> str:
        """The DEM provider stamps are checked against (from settings)."""
        try:
            from core.services.terrain import TerrainService
            return TerrainService.configured_provider_id(self.settings_service)
        except Exception as e:
            self.logger.warning(f"WaldoPrePassController: DEM provider lookup failed - {e}")
            return 'none'

    def _session_kml_candidates(self):
        """KML files found under the results-folder scan session, if one exists.

        A WALDO ``*_Triggers.kml`` normally sits near the images, but a
        relocated result set may keep it anywhere in the scanned tree.
        Handing every session KML to trigger discovery means the user is not
        asked to help locate it; discovery's name+GPS validation rejects
        wrong-flight files, so over-supplying candidates is safe.
        """
        session = getattr(self.parent, 'recovery_session', None)
        if not isinstance(session, RecoverySession):
            return []
        try:
            return session.find_files_by_extension(('.kml',))
        except Exception as e:
            self.logger.warning(f"WaldoPrePassController: session KML sweep failed - {e}")
            return []

    # ------------------------------------------------------------------
    # Clock correction
    # ------------------------------------------------------------------

    def _offer_clock_correction(self, waldo_paths: List[str], proposal,
                                service: Optional[WaldoMetadataService] = None,
                                camera: Optional[int] = None):
        """Drive the clock offer for ONE camera's images.

        ``proposal`` is detected by the caller BEFORE the pre-pass stamps
        anything (stamping resets mtimes and weakens detection). In order:

        1. An APPLIED correction that fails the physical sanity check (sun
           below the horizon on daylight imagery) offers an amendment,
           overriding any remembered choice - the evidence contradicts it.
        2. A remembered acceptance stamps its values on every image of the
           camera that has no correction yet (images added since), silently
           with progress only. It does not wait for detection to fire: the
           sample used to be the first three files, which were the already
           corrected ones, so new images never received the correction.
        3. A stored "Don't ask again" suppresses the offer.
        4. Otherwise a detected fault is offered. "Not Now" holds the offer
           back for this run of ADIAT only (never stored).
        """
        if not waldo_paths:
            return
        try:
            if service is None:
                service = WaldoMetadataService(terrain_service=None)
            if camera is None:
                cams = {WaldoMetadataService.is_waldo_image(p) for p in waldo_paths}
                camera = cams.pop() if len(cams) == 1 else None
            decision = WaldoClockDecisions.lookup(waldo_paths, camera, self.settings_service)
            accepted = bool(decision and decision.get('decision') == 'accepted')

            amend_reason = None
            target_paths = waldo_paths
            auto = False
            if proposal is None or accepted:
                amend_reason = service.stamped_correction_suspect(waldo_paths)
            if amend_reason is not None:
                proposal = service.propose_amendment(waldo_paths)
                if proposal is None:
                    return
                proposal.evidence.insert(0, amend_reason)
            elif accepted:
                target_paths = service.paths_without_clock_stamp(waldo_paths)
                if not target_paths:
                    return
                proposal = service.proposal_from_values(
                    target_paths, decision.get('face_shift_h', 0), decision.get('tz_text'))
                if proposal is None:
                    self.logger.warning(
                        "WaldoPrePassController: remembered clock correction "
                        f"is unusable ({decision!r}); not re-applied.")
                    return
                auto = True
            elif decision and decision.get('decision') == 'declined':
                self.logger.info(
                    "WaldoPrePassController: clock fault detected but the operator "
                    "chose not to be asked again for these images.")
                return
            elif proposal is None:
                return
            if not auto and WaldoClockDecisions.dismissed(waldo_paths, camera):
                return

            dialog = WaldoClockCorrectionDialog(
                self.parent, service, target_paths, proposal, auto_apply=auto,
                camera_label=WaldoMetadataService.camera_label(camera))
            dialog.exec()

            if dialog.applied and not auto:
                if dialog.remember_choice:
                    WaldoClockDecisions.store_for(waldo_paths, {
                        'decision': 'accepted',
                        'face_shift_h': dialog.accepted_face_shift_h,
                        'tz_text': dialog.accepted_tz_text,
                    }, camera, self.settings_service)
                else:
                    # Applied without "also correct images added later":
                    # remembered values from before must not re-apply over
                    # the correction just chosen.
                    WaldoClockDecisions.clear_for(waldo_paths, camera, self.settings_service)
            elif dialog.declined and getattr(dialog, 'never_ask', False):
                WaldoClockDecisions.store_for(
                    waldo_paths, {'decision': 'declined'}, camera, self.settings_service)
            elif dialog.declined:
                WaldoClockDecisions.dismiss_for(waldo_paths, camera)

            result = dialog.result_data
            self.logger.info(
                "WaldoPrePassController: clock correction (camera %s) corrected=%d "
                "current=%d errors=%d declined=%s"
                % (camera, result.processed, result.already_current, len(result.errors),
                   dialog.declined)
            )
        except Exception as e:
            self.logger.error(f"WaldoPrePassController: clock correction failed - {e}")
