"""WingtraDataController - the operator's side of loading Wingtra geotags.

Prompts for the file, reports what matched, and writes the result into the
viewer's image dicts so every downstream consumer (rotation, the GPS map,
AOI positions, exports, coverage, POD) picks it up through the ordinary
``image['bearing']`` / ``ImageService.pose_kwargs`` / ``wingtra_agl_ft`` path.

The CSVs are found for the operator when the results open
(:meth:`WingtraDataController.auto_load_on_open`); Shift+W loads one by hand,
or - once geotags are loaded - loads another flight's or removes them.

Several CSVs can be loaded at once (a results folder spanning several
flights). A CSV covering images another loaded CSV covers replaces it; one
covering different images is added beside it. Every apply recomputes the
image dicts from the full set, so nothing from an earlier load lingers.

The reading, matching and altitude work lives in
:mod:`core.services.image.WingtraDataService` (CLAUDE.md 2.1).

The DEM data the AGL needs is downloaded on a worker thread, both when a CSV
loads and when the elevation source changes: a frame per image, which on a
large flight held the UI behind a wait cursor for as long as the network
took. The arithmetic stays on the UI thread, cache-only, because the geoid
it needs is PROJ state that thread owns.
"""

import os
from typing import List, Optional, Sequence

from PySide6.QtCore import QEventLoop, QObject, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QInputDialog, QMessageBox, QProgressDialog, QWidget
)

from core.services.LoggerService import LoggerService
from core.services.image import WingtraDataService as wingtra_service
from core.services.image.FrameGeometry import GEOTAG_PITCH_KEY, GEOTAG_ROLL_KEY
from core.services.image.WingtraDataService import (
    AGL_CANCELLED,
    AGL_NO_TERRAIN,
    GEOTAGS_DECLINED,
    GEOTAGS_LOADED,
    WINGTRA_AGL_KEY,
    GeotagAssignment,
    GeotagSource,
    WingtraCsvCandidate,
    apply_assignment,
    assign_geotags,
    build_load_report,
    clear_geotag,
    compute_agl,
    coverage_of,
    find_wingtra_csvs,
    has_geotag,
    image_key,
    imagery_needs_geotags,
    is_wingtra_image,
    link_csv_paths,
    load_sources,
    plan_geotag_csvs,
    summarize_errors,
    terrain_points,
)
from core.views.images.viewer.dialogs.WingtraDataDialog import WingtraDataDialog
from helpers.TranslationMixin import TranslationMixin

# Example names shown when nothing matched; enough to spot a naming
# mismatch, few enough to stay readable in a message box.
_EXAMPLE_NAMES = 3

# Answers from the Shift+W menu shown while geotags are loaded.
ACTION_LOAD_ANOTHER = 'load'
ACTION_REMOVE = 'remove'


class AglTerrainWorker(QThread):
    """Downloads the DEM beneath each geotagged frame, off the UI thread.

    Only the download: the AGL arithmetic needs the geoid (the CSV altitude
    is ellipsoidal), and geoid work on a worker thread beside the UI
    thread's own crashed a real session (PROJ state is thread-affine; see
    TelemetryEnrichmentService._build_terrain_service). The UI thread does
    the arithmetic cache-only once this has filled the cache
    (``compute_agl(..., offline_only=True)``).

    Progress is a signal; connected to a slot of a UI-thread object it is
    delivered queued, so no widget is touched from this thread. ``reached``
    counts the points looked up before a cancel or an interruption.
    """

    progressed = Signal(int)

    def __init__(self, points, logger, parent=None):
        super().__init__(parent)
        self._points = list(points)
        self._logger = logger
        self._cancelled = False
        self.reached = 0
        self.error = None

    def cancel(self):
        """Stop after the lookup in progress (the operator's Cancel)."""
        self._cancelled = True

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def run(self):
        if not self._points:
            return
        terrain = None
        try:
            from core.services.terrain import TerrainService
            from core.services.terrain.CacheFirstTerrain import CacheFirstTerrain
            # Built on this thread, without the geoid (see the class doc).
            terrain = TerrainService(enable_geoid=False)
            reader = CacheFirstTerrain(terrain)
            for done, (lat, lon) in enumerate(self._points):
                if self._cancelled or self.isInterruptionRequested():
                    return
                reader.get_elevation(lat, lon)
                self.reached = done + 1
                self.progressed.emit(self.reached)
        except Exception as e:  # noqa: BLE001 - the AGL is then computed from what is cached
            self.error = e
            self._logger.warning(f"Wingtra AGL: downloading elevation data failed: {e}")
        finally:
            if terrain is not None:
                terrain.close()


class _AglRecomputeRelay(QObject):
    """Brings a worker's end back to the UI thread.

    The controller is not a QObject; a slot on one that lives on the UI
    thread is what makes the cross-thread ``finished`` a queued call there.
    The callback is given the worker that ended.
    """

    def __init__(self, on_finished):
        super().__init__()
        self._on_finished = on_finished

    @Slot()
    def finished(self):
        self._on_finished(self.sender())


class WingtraDataController(TranslationMixin):
    """Loads, reports, and removes Wingtra geotags for the open results."""

    # How long a load's download may run before its progress dialog
    # appears: a load from a warm cache should not flash one.
    LOAD_PROGRESS_DELAY_MS = 500

    def __init__(self, parent_viewer):
        """Initialize the Wingtra data controller."""
        self.parent = parent_viewer
        self.logger = LoggerService()

        # Session state. Only the CSV paths are persisted (in ADIAT_Data.xml);
        # the data is re-read from them on each open.
        self.sources: List[GeotagSource] = []
        self.assignment: Optional[GeotagAssignment] = None
        self._discovered: Optional[List[WingtraCsvCandidate]] = None

        # A load's own download (waited for behind a progress dialog).
        self._load_worker: Optional[AglTerrainWorker] = None
        # The AGL recompute after an elevation-source change: its download
        # runs on a worker, one at a time (see recompute_agl).
        self._agl_relay = _AglRecomputeRelay(self._on_agl_terrain_fetched)
        self._agl_worker: Optional[AglTerrainWorker] = None
        self._agl_worker_assignment: Optional[GeotagAssignment] = None
        self._agl_rerun = False
        self._agl_stopped = False

    # ------------------------------------------------------------------
    # state
    # ------------------------------------------------------------------

    @property
    def is_active(self) -> bool:
        """True while geotags are applied."""
        return bool(self.sources)

    @property
    def csv_paths(self) -> List[str]:
        return [source.path for source in self.sources]

    def _get_distance_unit(self) -> str:
        """Get user's preferred distance unit."""
        if hasattr(self.parent, 'settings_service'):
            unit = self.parent.settings_service.get_setting('DistanceUnit', 'Feet')
            if unit in ('Meters', 'm'):
                return 'm'
        return 'ft'

    def _use_terrain(self) -> bool:
        """The operator's terrain-elevation preference, read now: it can
        change in Preferences while the results are open."""
        settings = getattr(self.parent, 'settings_service', None)
        if settings is not None:
            try:
                return bool(settings.get_bool_setting('UseTerrainElevation', True))
            except Exception:  # noqa: BLE001 - fall back to the viewer's copy
                pass
        return bool(getattr(self.parent, 'use_terrain_elevation', True))

    def _image_dicts(self) -> List[dict]:
        """Every image dict a geotag can land in: the results, then the
        flight's other frames (``parent.source_images``) - coverage and POD
        are computed over the whole flight. A frame in both lists is yielded
        once per dict object."""
        seen = set()
        result = []
        source_images = getattr(self.parent, 'source_images', None) or []
        for image in list(self.parent.images) + list(source_images):
            if id(image) not in seen:
                seen.add(id(image))
                result.append(image)
        return result

    def _image_paths(self) -> List[str]:
        return [image['path'] for image in self._image_dicts() if image.get('path')]

    # ------------------------------------------------------------------
    # entry points
    # ------------------------------------------------------------------

    def on_shortcut(self):
        """Shift+W: load a CSV; with geotags already loaded, load another
        flight's or remove them."""
        if not self.is_active:
            self.prompt_and_load_csv()
            return
        action = self._ask_loaded_action()
        if action == ACTION_LOAD_ANOTHER:
            self.prompt_and_load_csv()
        elif action == ACTION_REMOVE:
            self.remove_geotags()

    def prompt_and_load_csv(self, start_dir: Optional[str] = None) -> bool:
        """Show the file dialog and load the chosen geotags CSV.

        Args:
            start_dir: Folder to open the dialog in; the last folder a CSV was
                picked from when None.
        """
        initial_dir = ""
        if start_dir and os.path.isdir(start_dir):
            initial_dir = start_dir
        elif hasattr(self.parent, 'settings_service'):
            initial_dir = self.parent.settings_service.get_setting('LastWingtraFolder', '')
            if initial_dir and not os.path.exists(initial_dir):
                initial_dir = ""

        file_path, _ = QFileDialog.getOpenFileName(
            self.parent,
            self.tr("Select Wingtra Geotags CSV"),
            initial_dir,
            self.tr("CSV files (*.csv);;All files (*.*)")
        )
        if not file_path:
            return False  # User cancelled

        if hasattr(self.parent, 'settings_service'):
            self.parent.settings_service.set_setting('LastWingtraFolder', os.path.dirname(file_path))

        return self.load_csvs([file_path], confirm=True)

    def geotags_expected(self) -> bool:
        """Whether :meth:`auto_load_on_open` will supply headings, so the
        bearing-recovery dialog (which asks for a track log) is not shown
        first for imagery whose geotags CSV is about to be loaded or offered.
        """
        if not self.parent.images:
            return False
        link = self._get_geotags_link()
        if link is not None:
            if link.get('status') == GEOTAGS_DECLINED:
                return False
            if link.get('status') == GEOTAGS_LOADED and any(
                    os.path.isfile(path) for path in link_csv_paths(link)):
                return True
        paths = self._result_paths()
        if not paths or not imagery_needs_geotags(paths):
            return False
        return bool(self._candidates()) or is_wingtra_image(paths[0])

    def auto_load_on_open(self):
        """Load, or offer, the run's Wingtra geotags when the results open.

        Shift+W is undiscoverable, and without the geotags every Wingtra
        footprint, heading and AGL is quietly wrong. So, in order:

        - results already linked to CSVs reload them without asking (or stay
          quiet, if the operator declined before);
        - otherwise, for imagery that cannot be oriented or sized from its own
          metadata, the geotags CSVs beside the source images are offered;
        - otherwise, for imagery that says it is Wingtra, the operator is
          asked whether to browse for the CSV.
        """
        if not self.parent.images:
            return

        link = self._get_geotags_link()
        if link is not None:
            if link.get('status') == GEOTAGS_DECLINED:
                return
            if link.get('status') == GEOTAGS_LOADED:
                linked = link_csv_paths(link)
                present = [path for path in linked if os.path.isfile(path)]
                missing = [path for path in linked if path not in present]
                if missing:
                    self.logger.warning(f"Wingtra geotags: linked CSV(s) not found: {', '.join(missing)}")
                if present:
                    self.load_csvs(present, confirm=False, quiet=True, replace_all=True)
                    if missing:
                        self._show_toast(self.tr(
                            "{count} linked Wingtra geotags file(s) not found; press Shift+W "
                            "to load them again").format(count=len(missing)), 6000, color="#FFA726")
                    return
                # Every linked CSV has moved: fall through to a fresh search.

        paths = self._result_paths()
        if not paths or not imagery_needs_geotags(paths):
            return
        candidates = self._candidates()
        if not candidates:
            if is_wingtra_image(paths[0]):
                self._ask_to_browse(os.path.dirname(paths[0]))
            return

        selected, alternatives = plan_geotag_csvs(candidates)
        chosen = self._ask_to_load(selected, alternatives)
        if not chosen:
            self._set_geotags_link([], GEOTAGS_DECLINED)
            return
        self.load_csvs([candidate.path for candidate in chosen], confirm=False)

    def load_csvs(self, file_paths: Sequence[str], confirm: bool, quiet: bool = False,
                  replace_all: bool = False) -> bool:
        """Read geotags CSVs, match them to the images and apply them.

        A row that cannot be used is skipped and reported; the rest of the
        file still applies.

        The AGL needs the DEM beneath every frame. What the cache holds is
        used at once; what it lacks is downloaded on a worker thread, behind
        a progress dialog the operator can skip, and the load completes when
        the download ends - so the geotags are never applied without the
        AGLs the elevation source can give.

        Args:
            file_paths: The geotags CSVs.
            confirm: Show the summary and let the operator cancel.
            quiet: Reloading a saved link on open: report problems in a toast
                and the log rather than a dialog.
            replace_all: Drop every loaded CSV first (a reload). Otherwise a
                new CSV replaces only loaded CSVs covering the same images.

        Returns:
            True when geotags were applied.
        """
        new_sources, errors = load_sources(file_paths, logger=self.logger)
        if not new_sources:
            self._report_unusable(errors, quiet)
            return False

        images = self._image_dicts()
        new_paths = {os.path.normcase(source.path) for source in new_sources}
        kept: List[GeotagSource] = []
        replaced: List[str] = []
        if not replace_all:
            new_cover = frozenset()
            for source in new_sources:
                new_cover |= coverage_of(source.path, list(source.rows), images)
            for source in self.sources:
                if os.path.normcase(source.path) in new_paths:
                    continue
                if coverage_of(source.path, list(source.rows), images) & new_cover:
                    replaced.append(source.path)
                else:
                    kept.append(source)

        sources = new_sources + kept
        assignment = assign_geotags(sources, images)
        new_cover_matched = [key for key, (path, _) in assignment.matches.items()
                             if os.path.normcase(path) in new_paths]
        if not new_cover_matched:
            self._report_no_matches(assignment, new_sources, quiet)
            return False

        # Only the new files' rows need terrain lookups; kept files keep theirs.
        new_rows = [data for path, data in assignment.matches.values()
                    if os.path.normcase(path) in new_paths]
        self._compute_agl_async(_unique(new_rows))

        report = build_load_report(assignment, sources, self.parent.images, errors, replaced)
        if confirm:
            dialog = WingtraDataDialog(self.parent, report, distance_unit=self._get_distance_unit())
            if dialog.exec() != QDialog.Accepted:
                return False

        self._apply(sources, assignment)
        self._set_geotags_link(self.csv_paths, GEOTAGS_LOADED)
        self._announce(report, quiet)
        if errors:
            self.logger.warning(f"Wingtra geotags: rows skipped:\n{summarize_errors(errors)}")
        return True

    def remove_geotags(self):
        """Take the geotags off every image and remember the decision."""
        for image in self._image_dicts():
            clear_geotag(image)
        self.sources = []
        self.assignment = None
        self._after_change()
        self._set_geotags_link([], GEOTAGS_DECLINED)
        self._show_toast(self.tr("Wingtra geotags removed"), 3000, color="#00C853")

    # ------------------------------------------------------------------
    # applying
    # ------------------------------------------------------------------

    def _apply(self, sources: List[GeotagSource], assignment: GeotagAssignment):
        """Recompute every image dict from *assignment*: images it covers get
        their geotag, every other image is restored to its own values."""
        apply_assignment(self._image_dicts(), assignment)
        self.sources = sources
        self.assignment = assignment
        self._after_change()

    def _after_change(self):
        """Let every cache that read the old pose or altitude see the new one."""
        self._sync_gps_data()
        aoi_controller = getattr(self.parent, 'aoi_controller', None)
        if aoi_controller is not None and hasattr(aoi_controller, 'invalidate_aoi_service_cache'):
            aoi_controller.invalidate_aoi_service_cache()
        if hasattr(self.parent, 'image_load_controller'):
            self.parent.image_load_controller.load_image()

    def _sync_gps_data(self):
        """The GPS map keeps its own copy of each image's pose and AGL."""
        gps_controller = getattr(self.parent, 'gps_map_controller', None)
        if gps_controller is None:
            return
        by_key = {}
        for image in self._image_dicts():
            key = image_key(image)
            if key is not None:
                by_key.setdefault(key, image)
        for entry in getattr(gps_controller, 'gps_data', None) or []:
            index = entry.get('index')
            image = None
            if index is not None and 0 <= index < len(self.parent.images):
                image = self.parent.images[index]
            elif entry.get('image_path'):
                image = by_key.get(image_key({'path': entry['image_path']}))
            if image is None:
                continue
            if index is not None or has_geotag(image):
                entry['bearing'] = image.get('bearing')
            else:
                entry['bearing'] = None
            entry[WINGTRA_AGL_KEY] = image.get(WINGTRA_AGL_KEY)
            entry[GEOTAG_PITCH_KEY] = image.get(GEOTAG_PITCH_KEY)
            entry[GEOTAG_ROLL_KEY] = image.get(GEOTAG_ROLL_KEY)

    def _compute_agl_async(self, rows):
        """The AGL for a load's new rows.

        What the DEM cache holds is used at once. Rows it cannot answer for
        are downloaded on a worker thread, when a download could add
        anything (:meth:`_can_download_terrain`), behind a progress dialog
        that appears only if the download lingers and that the operator can
        skip; the window keeps painting while the loop waits for the
        worker's ``finished`` signal. The arithmetic then runs here again,
        cache-only (:meth:`_compute_agl_cached`).
        """
        if not rows:
            return
        use_terrain = self._use_terrain()
        self._compute_agl_cached(rows, use_terrain)
        if not use_terrain:
            return
        # Only a missing DEM answer can be fixed by a download; a missing
        # geoid or an implausible result cannot.
        missing = [data for data in rows
                   if data.altitude_agl is None and data.agl_issue == AGL_NO_TERRAIN]
        if not missing or not self._can_download_terrain():
            return

        worker = AglTerrainWorker(terrain_points(missing), self.logger)
        parent = self.parent if isinstance(self.parent, QWidget) else None
        progress = QProgressDialog(
            self.tr("Downloading elevation data for the Wingtra AGL...\n\n"
                    "Skip to load the geotags now: images whose elevation data "
                    "has not arrived get no AGL."),
            self.tr("Skip"), 0, len(missing), parent)
        progress.setWindowTitle(self.tr("Wingtra Geotags"))
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(self.LOAD_PROGRESS_DELAY_MS)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)

        loop = QEventLoop()
        worker.progressed.connect(progress.setValue)
        progress.canceled.connect(worker.cancel)
        worker.finished.connect(loop.quit)
        self._load_worker = worker
        worker.start()
        if not worker.isFinished():
            loop.exec()
        worker.wait()
        self._load_worker = None
        # closeEvent emits canceled(); the download is over either way.
        progress.canceled.disconnect(worker.cancel)
        progress.close()
        progress.deleteLater()

        self._compute_agl_cached(rows, use_terrain)
        if worker.cancelled:
            # Rows the operator's Skip left unread say so, rather than
            # reading as terrain the DEM could not answer for.
            for data in missing[worker.reached:]:
                if data.altitude_agl is None and data.agl_issue == AGL_NO_TERRAIN:
                    data.agl_issue = AGL_CANCELLED

    @staticmethod
    def _can_download_terrain() -> bool:
        """Whether a download could add anything: a terrain source, on, online."""
        terrain = wingtra_service.get_terrain_service()
        return (terrain is not None and bool(getattr(terrain, 'enabled', False))
                and not getattr(terrain, 'offline_only', False))

    def _compute_agl_cached(self, rows, use_terrain: bool) -> int:
        """The AGL arithmetic, on the UI thread, from the DEM cache.

        Here rather than on the worker because it needs the geoid, and the
        shared terrain service whose geoid this thread owns is the one every
        other altitude in the viewer reads. A failure costs the AGL only:
        the headings still apply.
        """
        try:
            # No terrain_service: compute_agl reads the viewer's shared one.
            return compute_agl(rows, logger=self.logger, use_terrain=use_terrain,
                               offline_only=True)
        except Exception as e:  # noqa: BLE001 - the headings still apply
            self.logger.warning(f"Wingtra geotags: AGL not computed: {e}")
            for data in rows:
                data.altitude_agl = None
                data.agl_issue = AGL_NO_TERRAIN
            return 0

    # ------------------------------------------------------------------
    # recomputing after an elevation-source change
    # ------------------------------------------------------------------

    def recompute_agl(self) -> bool:
        """Recompute the loaded geotags' AGL from the current elevation source.

        The AGL is the CSV altitude less the DEM elevation beneath each
        frame, worked out when a CSV loads. When the operator changes the
        elevation source in Preferences, AGLs from the old DEM would sit
        beside GSDs and AOI positions computed from the new one; this redoes
        them. An image the new source cannot answer for loses its AGL rather
        than keeping the old source's.

        The new source's data is downloaded on a worker thread. The current
        AGLs stand until it lands; then they are recomputed here,
        cache-only, and the viewer is told (``on_wingtra_agl_recomputed``)
        so it redraws what depends on them. A change made while a download
        runs is downloaded again when it ends.

        Returns:
            True when a recompute was started or queued; False with nothing
            loaded.
        """
        if not self.is_active or self.assignment is None:
            return False
        self._agl_stopped = False
        if self._agl_worker is not None:
            self._agl_rerun = True
            return True
        self._start_agl_worker()
        return True

    def is_recomputing(self) -> bool:
        """Whether an AGL recompute's download is running or queued."""
        return self._agl_worker is not None

    def stop(self):
        """Abandon any download and wait for it to end.

        For the viewer's close: Qt aborts the process if a running thread is
        destroyed. Each wait is cut short at the next frame.
        """
        self._agl_stopped = True
        self._agl_rerun = False
        for worker in (self._agl_worker, self._load_worker):
            if worker is not None and worker.isRunning():
                worker.cancel()
                worker.requestInterruption()
                worker.wait()

    def _start_agl_worker(self):
        rows = self.assignment.rows()
        points = terrain_points(rows) if self._use_terrain() else []
        worker = AglTerrainWorker(points, self.logger, parent=self._agl_relay)
        worker.finished.connect(self._agl_relay.finished)
        self._agl_worker = worker
        self._agl_worker_assignment = self.assignment
        worker.start()

    def _on_agl_terrain_fetched(self, _worker=None):
        worker, self._agl_worker = self._agl_worker, None
        assignment, self._agl_worker_assignment = self._agl_worker_assignment, None
        if worker is not None:
            worker.deleteLater()
        if self._agl_stopped:
            return
        if not self.is_active or self.assignment is None:
            # Removed meanwhile.
            self._agl_rerun = False
            return
        if self._agl_rerun or self.assignment is not assignment:
            # The source changed again (this download may be for the old
            # one), or a load changed the set: the CSVs it kept still carry
            # AGLs from before the change.
            self._agl_rerun = False
            self._start_agl_worker()
            return
        self._apply_recomputed_agl()
        notify = getattr(self.parent, 'on_wingtra_agl_recomputed', None)
        if callable(notify):
            notify()

    def _apply_recomputed_agl(self):
        rows = self.assignment.rows()
        computed = self._compute_agl_cached(rows, self._use_terrain())
        apply_assignment(self._image_dicts(), self.assignment)
        self._sync_gps_data()
        aoi_controller = getattr(self.parent, 'aoi_controller', None)
        if aoi_controller is not None and hasattr(aoi_controller, 'invalidate_aoi_service_cache'):
            aoi_controller.invalidate_aoi_service_cache()
        self.logger.info(
            f"Wingtra AGL recomputed for a new elevation source: {computed} of {len(rows)} images")

    # ------------------------------------------------------------------
    # discovery
    # ------------------------------------------------------------------

    def _result_paths(self) -> List[str]:
        return [image['path'] for image in self.parent.images if image.get('path')]

    def _candidates(self) -> List[WingtraCsvCandidate]:
        """Geotags CSVs beside the imagery, found once per open."""
        if self._discovered is None:
            self._discovered = find_wingtra_csvs(self._image_paths())
        return self._discovered

    # ------------------------------------------------------------------
    # questions
    # ------------------------------------------------------------------

    def _ask_loaded_action(self) -> Optional[str]:
        """Shift+W with geotags loaded: load another CSV, or remove them."""
        box = QMessageBox(self.parent)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(self.tr("Wingtra Geotags"))
        box.setText(self.tr(
            "Geotags are loaded from:\n{files}\n\n"
            "Load another geotags CSV (another flight's, or a replacement), or remove "
            "the geotags from these results?").format(files="\n".join(self.csv_paths)))
        load_button = box.addButton(self.tr("Load Another CSV..."), QMessageBox.AcceptRole)
        remove_button = box.addButton(self.tr("Remove Geotags"), QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is load_button:
            return ACTION_LOAD_ANOTHER
        if clicked is remove_button:
            return ACTION_REMOVE
        return None

    def _ask_to_load(self, selected: List[WingtraCsvCandidate],
                     alternatives: List[WingtraCsvCandidate]) -> Optional[List[WingtraCsvCandidate]]:
        """Ask whether to load the geotags found, and which when files compete.

        Returns:
            The candidates to load, or None when the operator declined.
        """
        total = len(self.parent.images)
        title = self.tr("Wingtra Geotags Found")
        later = self.tr("You can also load geotags later with Shift+W.")

        if not alternatives:
            matched = sum(c.matched_count for c in selected)
            files = "\n".join(c.path for c in selected)
            text = self.tr(
                "Wingtra geotags found - Load?\n\n"
                "{files}\n"
                "{matched} images of this flight match ({total} results).\n\n"
                "{later}"
            ).format(files=files, matched=matched, total=total, later=later)
            answer = QMessageBox.question(
                self.parent, title, text,
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            return list(selected) if answer == QMessageBox.Yes else None

        options = [list(selected)] + [[c] for c in selected + alternatives]
        items = []
        for group in options:
            names = ", ".join(os.path.basename(c.path) for c in group)
            matched = sum(c.matched_count for c in group)
            items.append(self.tr("{files} ({matched} images match)").format(files=names, matched=matched))
        text = self.tr(
            "Wingtra geotags found - Load?\n\n"
            "More than one geotags file names the same images. Choose which to "
            "load, or Cancel to skip.\n\n"
            "{later}"
        ).format(later=later)
        item, ok = QInputDialog.getItem(self.parent, title, text, items, 0, False)
        if not ok or item not in items:
            return None
        return options[items.index(item)]

    def _ask_to_browse(self, start_dir: str):
        """Wingtra imagery with no geotags CSV nearby: offer to pick one.

        Declining is remembered so reopening the results does not ask again;
        cancelling the file dialog is not, since the operator wanted the file
        and may simply not have found it yet.
        """
        answer = QMessageBox.question(
            self.parent,
            self.tr("Wingtra Imagery"),
            self.tr(
                "Load the Wingtra geotags CSV?\n\n"
                "These results are Wingtra imagery, which records no heading or "
                "altitude of its own. The geotags CSV exported by WingtraHub supplies "
                "each photo's orientation and altitude, needed for accurate footprints, "
                "headings, GSD and AOI positions.\n\n"
                "You can also load it later with Shift+W."
            ),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if answer != QMessageBox.Yes:
            self._set_geotags_link([], GEOTAGS_DECLINED)
            return
        self.prompt_and_load_csv(start_dir)

    # ------------------------------------------------------------------
    # persistence
    # ------------------------------------------------------------------

    def _get_geotags_link(self) -> Optional[dict]:
        """The CSVs these results are linked to in ADIAT_Data.xml, if any."""
        xml_service = getattr(self.parent, 'xml_service', None)
        if xml_service is None:
            return None
        try:
            return xml_service.get_wingtra_geotags()
        except Exception as e:  # noqa: BLE001 - an unreadable link is no link
            self.logger.warning(f"Could not read Wingtra geotags link: {e}")
            return None

    def _set_geotags_link(self, csv_paths: Sequence[str], status: str):
        """Record the CSV link in ADIAT_Data.xml so the next open honours it.

        A write failure costs only the convenience on reopen, so it is
        logged rather than shown.
        """
        xml_service = getattr(self.parent, 'xml_service', None)
        xml_path = getattr(self.parent, 'xml_path', None)
        if xml_service is None or not xml_path:
            return
        try:
            xml_service.set_wingtra_geotags(list(csv_paths), status)
        except Exception as e:  # noqa: BLE001 - persistence is best-effort
            self.logger.error(f"Could not record Wingtra geotags link in {xml_path}: {e}")
            return
        self.parent.save_results("recording the Wingtra geotags link", notify=False)

    # ------------------------------------------------------------------
    # reporting
    # ------------------------------------------------------------------

    def _announce(self, report, quiet: bool):
        msg = self.tr("Wingtra geotags loaded: {matched} of {total} images matched").format(
            matched=report.matched_results, total=report.result_count)
        if report.agl.computed:
            msg += self.tr(", {agl} with AGL").format(agl=report.agl.computed)
        if not report.has_problems:
            self._show_toast(msg, 3000, color="#00C853")
            return
        problems = []
        if report.errors:
            problems.append(self.tr("{count} row(s) skipped").format(count=len(report.errors)))
        if report.ambiguous:
            problems.append(self.tr("{count} ambiguous row(s)").format(count=report.ambiguous))
        if report.agl.missing:
            problems.append(self.tr("{count} image(s) without AGL").format(count=report.agl.missing))
        msg += " - " + ", ".join(problems)
        self.logger.warning(f"Wingtra geotags: {msg}; issues: {report.agl.issues}")
        self._show_toast(msg, 8000, color="#FFA726")

    def _show_toast(self, text: str, msec: int, color: str):
        if hasattr(self.parent, 'status_controller'):
            self.parent.status_controller.show_toast(text, msec, color=color)

    def _report_unusable(self, errors: List[str], quiet: bool):
        """No file had a usable row."""
        detail = summarize_errors(errors) if errors else self.tr("The CSV file contains no data rows.")
        self.logger.warning(f"Wingtra geotags not loaded:\n{detail}")
        if quiet:
            self._show_toast(self.tr("Wingtra geotags could not be loaded - see the log"),
                             6000, color="#FFA726")
            return
        QMessageBox.critical(
            self.parent,
            self.tr("Wingtra Geotags Not Loaded"),
            self.tr("The geotags CSV could not be used:\n\n{errors}").format(errors=detail)
        )

    def _report_no_matches(self, assignment: GeotagAssignment, sources, quiet: bool):
        """Nothing in the new files matched an image."""
        csv_names = [name for source in sources for name in assignment.unmatched_csv.get(source.path, [])]
        csv_examples = csv_names[:_EXAMPLE_NAMES]
        result_names = [os.path.basename(image.get('path', '')) or image.get('name', '')
                        for image in self.parent.images]
        img_examples = result_names[:_EXAMPLE_NAMES]

        msg = self.tr(
            "No images in the CSV match the current results.\n\n"
            "CSV images: {csv_count}\n"
            "Result images: {image_count}\n\n"
        ).format(csv_count=sum(len(s.rows) for s in sources), image_count=len(result_names))
        if assignment.ambiguous:
            msg += self.tr(
                "{count} row(s) name images in more than one folder and were not applied.\n"
            ).format(count=len(assignment.ambiguous))
        if csv_examples:
            msg += self.tr("CSV examples: {names}\n").format(names=', '.join(csv_examples))
        if img_examples:
            msg += self.tr("Result examples: {names}\n").format(names=', '.join(img_examples))
        msg += self.tr("\nEnsure image filenames in the CSV match exactly.")

        self.logger.warning(f"Wingtra geotags: no images matched {', '.join(s.path for s in sources)}")
        if quiet:
            self._show_toast(self.tr("Wingtra geotags: no images matched - see the log"),
                             6000, color="#FFA726")
            return
        QMessageBox.warning(self.parent, self.tr("No Matching Images"), msg)


def _unique(rows):
    seen = set()
    result = []
    for row in rows:
        if id(row) not in seen:
            seen.add(id(row))
            result.append(row)
    return result
