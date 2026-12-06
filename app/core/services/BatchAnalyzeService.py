"""
BatchAnalyzeService.py -- orchestrates folder-by-folder ("batch") image analysis.

An ADIAT analysis is normally a single run over one input directory. For large
search areas (thousands of images) it is more practical to split the imagery
into folders and analyze each folder on its own. This service walks a parent
directory, treats every folder that directly contains images as a separate
batch, and runs a standard AnalyzeService pass on each one. A failure in any
single folder is isolated so the remaining folders still complete.
"""

import math
import os
import time
import traceback
from datetime import datetime

from PySide6.QtCore import QObject, Signal, Slot, Qt

from core.services.AnalyzeService import AnalyzeService
from core.services.LoggerService import LoggerService
from core.services.XmlService import XmlService
from core.services.coordinator.SearchProjectService import SearchProjectService
from helpers.FormatHelper import FormatHelper


# File extensions used to decide whether a folder counts as a batch. The actual
# per-image validation is still performed by AnalyzeService, which accepts any
# file the imaging libraries can open; this list names the formats the analysis
# pass can decode so a folder holding only those is not silently passed over.
IMAGE_EXTENSIONS = (
    '.jpg', '.jpeg', '.rjpeg', '.png', '.tif', '.tiff', '.dng',
    '.bmp', '.gif', '.webp', '.jp2',
)

# Folders never searched for batches: ADIAT's own output, and operating-system
# housekeeping folders that can hold deleted or indexed copies of images. Any
# folder whose name starts with a dot (.thumbnails, .Trashes, ...) is skipped
# as well. Compared case-insensitively.
SKIPPED_FOLDER_NAMES = ('adiat_results', '$recycle.bin', 'system volume information')

# Outcome of one batch folder in a run.
STATUS_COMPLETED = 'Completed'
STATUS_FAILED = 'Failed'
STATUS_CANCELLED = 'Cancelled'

# What a batch folder's output location already holds before a run starts.
RESULTS_NONE = 'none'              # nothing
RESULTS_INCOMPLETE = 'incomplete'  # left by a pass that was cancelled, crashed or analyzed nothing
RESULTS_DIFFERENT = 'different'    # finished results, made with other settings or other input
RESULTS_COMPLETE = 'complete'      # finished results for this folder and these settings


class BatchAnalyzeService(QObject):
    """Service that runs image analysis one folder at a time.

    Each folder under the parent input directory that directly contains image
    files is analyzed as an independent batch with its own ADIAT_Results
    output. Batches run sequentially; an exception in one batch is caught and
    recorded so the remaining batches still run.

    Attributes:
        sig_msg: Signal emitted with status/log messages (str).
        sig_batch_progress: Signal emitted when a batch starts, carrying
            (current_index, total_batches, folder_name).
        sig_done: Signal emitted when the run ends, carrying
            (succeeded_count, failed_count, search_project_path). The full
            outcome, including a cancelled run and images that could not be
            analyzed, is available from get_outcome().
    """

    # Signals to send info back to the GUI / CLI
    sig_msg = Signal(str)
    sig_batch_progress = Signal(int, int, str)
    sig_done = Signal(int, int, str)
    # Emitted during a batch with a ready-to-display status line carrying the
    # current folder's ETA and the whole-batch ETA.
    sig_progress = Signal(str)

    def __init__(self, input_dir, output_dir, analysis_config,
                 create_search_project=True, project_name=None, coordinator_name='',
                 resume=False):
        """Initialize the BatchAnalyzeService.

        Args:
            input_dir: Parent directory whose subfolders are analyzed as batches.
            output_dir: Output root. Each batch writes results to a subfolder
                here that mirrors its location under input_dir. May be the
                input directory itself, in which case each folder's results
                are written inside that folder.
            analysis_config: Dictionary of analysis settings shared by every
                batch. Required keys: 'algorithm', 'identifier_color',
                'min_area', 'max_area', 'num_processes', 'max_aois',
                'aoi_radius', 'hist_ref_path', 'kmeans_clusters', 'options'.
                Optional key: 'processing_resolution' (defaults to 1.0).
            create_search_project: When True, a Search Coordinator project
                linking every successful batch is written to the output root.
            project_name: Name for the search project. Defaults to the input
                directory name.
            coordinator_name: Optional name stored as the project creator.
            resume: When True, batch folders that already have finished
                results for these settings are skipped instead of re-processed.
        """
        super().__init__()
        self.logger = LoggerService()
        self.input_dir = input_dir
        self.output_dir = output_dir
        self.config = analysis_config
        self.create_search_project = create_search_project
        self.project_name = project_name or os.path.basename(os.path.normpath(input_dir))
        self.coordinator_name = coordinator_name
        self.resume = resume

        self.cancelled = False
        self.results = []            # one result dict per batch (see _process_single_batch)
        self.search_project_path = ''
        self.summary_path = ''
        # The AnalyzeService for the batch currently running, so it can be
        # cancelled. None whenever no batch is in progress.
        self._current_service = None
        # Tracking for the batch currently running, used to build ETA messages.
        self._current_index = 0
        self._current_total = 0
        self._current_folder_name = ''
        self._current_batch_start = 0.0
        # Folders still to be analyzed after the one now running. Folders a
        # resume skips are not counted, so they add nothing to the ETA.
        self._pending_after_current = 0
        # Every batch folder of the run in progress (see _scan), the most
        # recent scan made for a caller, and any error that ended the run.
        self._plan = []
        self._last_scan = None
        self._run_error = ''

    # --- discovery ----------------------------------------------------------

    @staticmethod
    def _is_image_file(name):
        """Return True if a file name looks like an image a batch can hold.

        Hidden files are ignored: macOS writes a "._<name>.jpg" companion
        beside every image on non-Apple volumes, and those are not images.

        Args:
            name: File name without its directory.
        """
        if name.startswith('.'):
            return False
        return os.path.splitext(name)[1].lower() in IMAGE_EXTENSIONS

    @staticmethod
    def _is_skipped_folder(name):
        """Return True if a folder is never searched for batches.

        Args:
            name: Folder name without its parent directory.
        """
        return name.startswith('.') or name.lower() in SKIPPED_FOLDER_NAMES

    @staticmethod
    def _path_key(path):
        """Return a path in a form that compares equal for the same location."""
        return os.path.normcase(os.path.abspath(path))

    def _output_is_inside_input(self):
        """Return True if the output root is a subfolder of the input root.

        Only then can it be pruned from discovery. When the output root is the
        input root itself, or a folder above it, pruning it would discard the
        whole input; generated results are skipped by folder name instead.
        """
        input_root = self._path_key(self.input_dir)
        output_root = self._path_key(self.output_dir)
        return output_root != input_root and output_root.startswith(input_root.rstrip(os.sep) + os.sep)

    def _walk_batch_folders(self):
        """Find every batch folder and the image files directly inside it.

        Returns:
            list: (absolute_folder_path, [image_file_names]) tuples, sorted by
                folder path.
        """
        output_root = self._path_key(self.output_dir)
        prune_output = self._output_is_inside_input()
        found = []
        for subdir, dirs, files in os.walk(self.input_dir):
            abs_subdir = os.path.abspath(subdir)
            # Never descend into an output tree nested in the input -- anything
            # saved there (results, exports) would otherwise be discovered as
            # input on a re-run.
            if prune_output and self._path_key(abs_subdir) == output_root:
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if not self._is_skipped_folder(d)]
            images = sorted(f for f in files if self._is_image_file(f))
            if images:
                found.append((abs_subdir, images))
        return sorted(found)

    def discover_batch_folders(self):
        """Find every folder under the input directory that is its own batch.

        A batch folder is any directory that directly contains at least one
        image file. ADIAT-generated output folders and hidden or system
        folders are skipped so results, thumbnails and deleted files are never
        picked up and analyzed.

        Returns:
            list: Absolute folder paths, sorted, each analyzed as one batch.
        """
        return [folder for folder, _images in self._walk_batch_folders()]

    def _is_batch_folder(self, path):
        """Return True if a directory directly contains at least one image."""
        try:
            names = os.listdir(path)
        except OSError:
            return False
        return any(
            self._is_image_file(name) and os.path.isfile(os.path.join(path, name))
            for name in names
        )

    def _batch_output_dir(self, batch_folder):
        """Compute the output directory for a single batch folder.

        The batch's location relative to the input directory is mirrored under
        the output root so nested folders keep unique, predictable paths.

        Args:
            batch_folder: Absolute path to the batch's input folder.

        Returns:
            str: Output directory for this batch (AnalyzeService appends an
                'ADIAT_Results' folder inside it).
        """
        rel = os.path.relpath(batch_folder, self.input_dir)
        if rel == '.':
            # Loose images directly in the input root -- name the batch after
            # the input folder itself.
            rel = os.path.basename(os.path.normpath(self.input_dir)) or 'Batch'
            # A direct child batch with that same name mirrors to this exact
            # output path (its relpath IS the bare name). Two batches sharing
            # one output directory destroy each other: the second pass removes
            # the first's ADIAT_Results, and a resume mistakes the first
            # batch's XML for the second's completion. Suffix the root batch
            # until it cannot collide. The check asks whether the child is
            # itself a batch (holds images) rather than merely exists: when
            # the output root is the input root, this method's own result is
            # created as a child folder holding nothing but ADIAT_Results, and
            # a resume must recompute the same answer.
            while self._is_batch_folder(os.path.join(self.input_dir, rel)):
                rel += '_root'
        return os.path.join(self.output_dir, rel)

    # --- results already on disk --------------------------------------------

    def _results_xml_path(self, batch_folder):
        """Return where this batch folder's ADIAT_Data.xml is (or would be) written."""
        return os.path.join(self._batch_output_dir(batch_folder), 'ADIAT_Results', 'ADIAT_Data.xml')

    @staticmethod
    def _same_setting(stored_text, value):
        """Return True if stored settings text represents the given value.

        Args:
            stored_text: The attribute text read from a results file.
            value: The value the current run would use.
        """
        if stored_text == XmlService.setting_text(value):
            return True
        if stored_text == "":
            # Results written by older builds stored every falsy value
            # (0, False, None) as an empty string.
            return not value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                return math.isclose(float(stored_text), float(value), rel_tol=1e-9, abs_tol=1e-9)
            except ValueError:
                return False
        return False

    def _settings_match(self, batch_folder, attributes, options):
        """Return True if a results file was made from this folder with these settings.

        Only settings that change what is detected are compared; highlight
        color and worker count are not. A setting the file does not record
        (results from an older build) cannot disagree and is not compared.

        Args:
            batch_folder: Absolute path to the batch's input folder.
            attributes: Settings attributes as stored (XmlService.get_raw_settings).
            options: Algorithm options as stored, or None if not recorded.
        """
        algorithm = self.config.get('algorithm') or {}
        expected = {
            'algorithm': algorithm.get('name'),
            'min_area': self.config.get('min_area'),
            'max_area': self.config.get('max_area'),
            'aoi_radius': self.config.get('aoi_radius'),
            'hist_ref_path': self.config.get('hist_ref_path'),
            'kmeans_clusters': self.config.get('kmeans_clusters'),
            'processing_resolution': self.config.get('processing_resolution', 1.0),
        }
        for name, value in expected.items():
            if name in attributes and not self._same_setting(attributes[name], value):
                return False

        # Results for a different folder that happens to mirror to the same
        # output location are not results for this one.
        stored_input = attributes.get('input_dir')
        if stored_input and self._path_key(stored_input) != self._path_key(batch_folder):
            return False

        if options is not None:
            current = self.config.get('options') or {}
            if set(options) != set(current):
                return False
            for name, value in current.items():
                if not self._same_setting(options[name], value):
                    return False
        return True

    def _existing_results(self, batch_folder):
        """Classify what this batch folder's output location already holds.

        An ADIAT_Data.xml on its own proves nothing: a cancelled pass writes
        one for the images it reached, an interrupted write leaves a truncated
        one, and an earlier run with other settings leaves a complete one that
        answers a different question.

        Args:
            batch_folder: Absolute path to the batch's input folder.

        Returns:
            tuple: (state, images_with_aois) where state is one of the
                RESULTS_* constants and images_with_aois is the count recorded
                in a readable results file (0 otherwise).
        """
        xml_path = self._results_xml_path(batch_folder)
        if not os.path.isdir(os.path.dirname(xml_path)):
            return RESULTS_NONE, 0
        if not os.path.isfile(xml_path):
            return RESULTS_INCOMPLETE, 0
        try:
            xml_service = XmlService(xml_path)
            attributes, options = xml_service.get_raw_settings()
            run_status = xml_service.get_run_status()
            _settings, image_count = xml_service.get_settings()
        except Exception as e:
            # Unreadable for any reason (truncated, empty, not XML, malformed
            # values): whatever it is, it is not finished results.
            self.logger.warning(f"Batch results are unreadable and will be redone: {xml_path}: {e}")
            return RESULTS_INCOMPLETE, 0

        if run_status is not None:
            analyzed = run_status['images_total'] - run_status['images_failed']
            if run_status['cancelled'] or analyzed <= 0:
                return RESULTS_INCOMPLETE, image_count
        if not self._settings_match(batch_folder, attributes, options):
            return RESULTS_DIFFERENT, image_count
        return RESULTS_COMPLETE, image_count

    def _batch_is_complete(self, batch_folder):
        """Return True if this batch folder already has finished, reusable results.

        Args:
            batch_folder: Absolute path to the batch's input folder.

        Returns:
            bool: True if a resume can skip this folder.
        """
        return self._existing_results(batch_folder)[0] == RESULTS_COMPLETE

    def _scan(self):
        """Discover every batch folder and what its output location holds.

        Returns:
            list: One dict per batch folder, sorted by folder path, with keys
                'folder' (absolute path), 'images' (absolute image paths),
                'state' (a RESULTS_* constant) and 'images_with_aois' (count
                recorded in existing results, 0 if none).
        """
        scan = []
        for folder, image_names in self._walk_batch_folders():
            state, images_with_aois = self._existing_results(folder)
            scan.append({
                'folder': folder,
                'images': [os.path.join(folder, name) for name in image_names],
                'state': state,
                'images_with_aois': images_with_aois,
            })
        return scan

    def survey_existing_results(self):
        """Count the batch folders by what their output location already holds.

        Lets a caller detect an interrupted previous run and offer to resume,
        and warn before finished results are replaced.

        Returns:
            dict: 'total' plus a count for each of 'complete' (finished,
                reusable on resume), 'different' (finished, but made with
                other settings or input -- replaced if the run goes ahead),
                'incomplete' (left by a cancelled or failed pass) and 'none'.
        """
        scan = self._scan()
        self._last_scan = scan
        counts = {
            'total': len(scan),
            RESULTS_COMPLETE: 0,
            RESULTS_DIFFERENT: 0,
            RESULTS_INCOMPLETE: 0,
            RESULTS_NONE: 0,
        }
        for entry in scan:
            counts[entry['state']] += 1
        return counts

    def count_completed_batches(self):
        """Count discovered batch folders that already have finished results.

        Returns:
            tuple: (completed_count, total_count).
        """
        counts = self.survey_existing_results()
        return counts[RESULTS_COMPLETE], counts['total']

    def image_paths(self):
        """Return the path of every image in every batch folder.

        Uses the most recent survey when there is one, so a caller that has
        just surveyed does not walk the input tree a second time.

        Returns:
            list: Absolute image file paths.
        """
        scan = self._last_scan if self._last_scan is not None else self._scan()
        return [path for entry in scan for path in entry['images']]

    # --- running ------------------------------------------------------------

    def _skipped_result(self, entry):
        """Build a result entry for a batch skipped during a resume.

        The folder is treated as already completed so it is still linked into
        the Search Coordinator project and listed in the summary.

        Args:
            entry: The folder's scan entry (see _scan).

        Returns:
            dict: A result dict with status 'Completed' and 'skipped' True.
        """
        return {
            'folder': entry['folder'],
            'status': STATUS_COMPLETED,
            'images_with_aois': entry['images_with_aois'],
            'images_total': 0,
            'images_failed': 0,
            'xml_path': self._results_xml_path(entry['folder']),
            'error': '',
            'elapsed': 0.0,
            'skipped': True,
        }

    def _will_skip(self, entry):
        """Return True if this run leaves a folder's existing results in place."""
        return self.resume and entry['state'] == RESULTS_COMPLETE

    @Slot()
    def process_batches(self):
        """Analyze every batch folder sequentially.

        Discovers batch folders, runs an AnalyzeService pass on each, isolates
        per-folder failures, optionally builds a Search Coordinator project,
        writes a summary report, and emits sig_done.
        """
        self.results = []
        self._plan = []
        self._run_error = ''
        self.search_project_path = ''
        self.summary_path = ''
        try:
            start_time = time.time()

            if not os.path.isdir(self.input_dir):
                self._run_error = self.tr("Batch input folder does not exist: {path}").format(path=self.input_dir)
                self.sig_msg.emit(self._run_error)
                self.sig_done.emit(0, 0, '')
                return

            self._plan = self._scan()
            if not self._plan:
                self.sig_msg.emit(self.tr("No folders containing images were found to process."))
                self.sig_done.emit(0, 0, '')
                return

            total = len(self._plan)
            to_analyze = sum(1 for entry in self._plan if not self._will_skip(entry))
            if to_analyze < total:
                self.sig_msg.emit(
                    self.tr("Batch processing started: {count} folder(s) to analyze, {skipped} already complete").format(
                        count=to_analyze, skipped=total - to_analyze)
                )
            else:
                self.sig_msg.emit(
                    self.tr("Batch processing started: {count} folder(s) to analyze").format(count=total)
                )
            self._pending_after_current = to_analyze

            for index, entry in enumerate(self._plan, start=1):
                if self.cancelled:
                    self.sig_msg.emit(self.tr("--- Batch processing cancelled ---"))
                    break

                batch_folder = entry['folder']
                folder_name = os.path.relpath(batch_folder, self.input_dir)
                self._current_index = index
                self._current_total = total
                self._current_folder_name = folder_name
                self.sig_batch_progress.emit(index, total, folder_name)

                if self._will_skip(entry):
                    self.sig_msg.emit(
                        self.tr("--- Batch {index}/{total}: {folder} -- already complete, skipping ---").format(
                            index=index, total=total, folder=folder_name)
                    )
                    self.results.append(self._skipped_result(entry))
                    continue

                self._pending_after_current -= 1
                self.sig_msg.emit(
                    self.tr("--- Batch {index}/{total}: {folder} ---").format(
                        index=index, total=total, folder=folder_name)
                )

                result = self._process_single_batch(batch_folder)
                self.results.append(result)
                self._report_batch_result(index, total, result)

            outcome = self.get_outcome()

            # Link every successful batch into one Search Coordinator project.
            # A run that was cut short gets its project when it is resumed.
            if self.create_search_project and not outcome['cancelled']:
                self._create_search_project()

            self._write_summary(round(time.time() - start_time, 2))

            self.sig_msg.emit(
                self.tr("--- Batch processing finished: {succeeded} succeeded, {failed} failed ---").format(
                    succeeded=outcome['succeeded'], failed=outcome['failed'])
            )
            self.sig_done.emit(outcome['succeeded'], outcome['failed'], self.search_project_path)

        except Exception as e:
            # The orchestrator itself must never crash the whole run.
            self.logger.error(traceback.format_exc())
            self._run_error = str(e) or type(e).__name__
            self.sig_msg.emit(self.tr("Batch processing error: {error}").format(error=self._run_error))
            outcome = self.get_outcome()
            self.sig_done.emit(outcome['succeeded'], outcome['failed'], self.search_project_path)

    def _report_batch_result(self, index, total, result):
        """Emit the log lines describing how one batch folder ended.

        Args:
            index: 1-based position of the folder in the run.
            total: Number of folders in the run.
            result: The folder's result dict (see _process_single_batch).
        """
        duration = FormatHelper.format_duration(result['elapsed'])
        if result['status'] == STATUS_COMPLETED:
            self.sig_msg.emit(
                self.tr("Batch {index}/{total} complete in {duration}: {count} image(s) with areas of interest").format(
                    index=index, total=total, duration=duration, count=result['images_with_aois'])
            )
            if result['images_failed']:
                self.sig_msg.emit(
                    self.tr("Batch {index}/{total}: {failed} of {count} image(s) could not be analyzed").format(
                        index=index, total=total, failed=result['images_failed'], count=result['images_total'])
                )
        elif result['status'] == STATUS_CANCELLED:
            self.sig_msg.emit(
                self.tr("Batch {index}/{total} cancelled after {duration}; it will be analyzed again on resume").format(
                    index=index, total=total, duration=duration)
            )
        else:
            self.sig_msg.emit(
                self.tr("Batch {index}/{total} FAILED after {duration}: {error}").format(
                    index=index, total=total, duration=duration, error=result['error'])
            )

    def _process_single_batch(self, batch_folder):
        """Run one AnalyzeService pass for a single batch folder.

        Any exception is caught and recorded so the overall run continues with
        the remaining folders.

        Args:
            batch_folder: Absolute path to the batch's input folder.

        Returns:
            dict: Batch result with keys 'folder', 'status', 'images_with_aois',
                'images_total', 'images_failed', 'xml_path', 'error' and
                'elapsed'. 'status' is 'Completed', 'Cancelled' (the pass was
                stopped before every image was processed) or 'Failed' (the
                pass did not finish, or analyzed no image at all).
        """
        result = {
            'folder': batch_folder,
            'status': STATUS_FAILED,
            'images_with_aois': 0,
            'images_total': 0,
            'images_failed': 0,
            'xml_path': '',
            'error': '',
            'elapsed': 0.0
        }
        batch_start = time.time()
        self._current_batch_start = batch_start
        service = None
        try:
            batch_output = self._batch_output_dir(batch_folder)
            # Populated by the AnalyzeService.sig_done handler below; its
            # presence is how we know the pass actually completed.
            completion = {}

            service = AnalyzeService(
                1,
                self.config['algorithm'],
                batch_folder,
                batch_output,
                self.config['identifier_color'],
                self.config['min_area'],
                self.config['num_processes'],
                self.config['max_aois'],
                self.config['aoi_radius'],
                self.config['hist_ref_path'],
                self.config['kmeans_clusters'],
                self.config['options'],
                self.config['max_area'],
                self.config.get('processing_resolution', 1.0),
                recursive=False,
                # Recorded in the folder's results so they can be traced back
                # to the batch run (and its parent folders) they belong to.
                extra_settings={
                    'batch_input_dir': os.path.abspath(self.input_dir),
                    'batch_output_dir': os.path.abspath(self.output_dir),
                }
            )
            self._current_service = service

            # Forward per-image log lines straight through. A direct connection
            # re-emits immediately on the thread running the pass so messages
            # are not held up behind the blocking process_files() call.
            service.sig_msg.connect(self.sig_msg, Qt.DirectConnection)
            service.sig_progress.connect(self._on_inner_progress, Qt.DirectConnection)
            service.sig_done.connect(
                lambda _id, count, path: completion.update(done=True, count=count, path=path),
                Qt.DirectConnection
            )

            # Runs synchronously: AnalyzeService manages its own worker processes.
            service.process_files()

            if not completion.get('done'):
                # process_files() returned without emitting sig_done, meaning it
                # hit its own internal error handler.
                result['error'] = self.tr("Analysis did not complete (see log for details).")
                return result

            result['images_with_aois'] = completion.get('count', 0)
            result['xml_path'] = completion.get('path', '')
            result['images_total'] = service.ttl_images
            result['images_failed'] = service.failed_images
            analyzed = service.ttl_images - service.failed_images

            # sig_done only says the pass returned and wrote a results file.
            # A cancelled pass does that for the images it reached, and a pass
            # whose every image errored does it with nothing in it.
            if service.was_cancelled:
                result['status'] = STATUS_CANCELLED
            elif service.ttl_images <= 0:
                result['error'] = self.tr("No readable images were found in this folder.")
            elif analyzed <= 0:
                result['error'] = self.tr(
                    "None of the {count} image(s) could be analyzed (see log for details)."
                ).format(count=service.ttl_images)
            else:
                result['status'] = STATUS_COMPLETED

        except Exception as e:
            self.logger.error(traceback.format_exc())
            result['error'] = str(e)
        finally:
            self._current_service = None
            result['elapsed'] = round(time.time() - batch_start, 2)

        return result

    def _on_inner_progress(self, completed, total, folder_eta):
        """Build a whole-batch ETA from the current folder's progress.

        Connected to the running batch's AnalyzeService.sig_progress. Combines
        the current folder's ETA with the average duration of finished batches
        to estimate time remaining for the entire batch run. Folders that a
        resume skips take no time and are left out of the estimate.

        Args:
            completed: Images completed in the current folder.
            total: Total images in the current folder.
            folder_eta: Estimated seconds left for the current folder.
        """
        done_times = [r['elapsed'] for r in self.results if r.get('elapsed')]
        if done_times:
            avg_batch = sum(done_times) / len(done_times)
        else:
            # No batch has finished yet -- estimate this batch's full length
            # from how long it has run plus its own ETA.
            folder_elapsed = time.time() - self._current_batch_start
            avg_batch = folder_elapsed + folder_eta
        total_eta = folder_eta + max(0, self._pending_after_current) * avg_batch
        self.sig_progress.emit(
            self.tr("Batch {index}/{total} ({folder}) - folder ~{folder_eta} left, whole batch ~{total_eta} left").format(
                index=self._current_index,
                total=self._current_total,
                folder=self._current_folder_name,
                folder_eta=FormatHelper.format_duration(folder_eta),
                total_eta=FormatHelper.format_duration(total_eta),
            )
        )

    def get_outcome(self):
        """Describe how the run ended (or stands, if it is still going).

        Returns:
            dict: 'total' (batch folders in the run), 'succeeded', 'failed',
                'cancelled_folders' (stopped part-way), 'not_started',
                'skipped' (left in place by a resume, counted in
                'succeeded'), 'cancelled' (True if a cancel cut the run
                short), 'images_failed' and 'folders_with_image_errors'
                (images that could not be analyzed in folders that otherwise
                completed), 'search_project_path', 'summary_path' and 'error'
                (message of an error that ended the run, '' otherwise).
        """
        completed = [r for r in self.results if r['status'] == STATUS_COMPLETED]
        cancelled_folders = sum(1 for r in self.results if r['status'] == STATUS_CANCELLED)
        reached = {r['folder'] for r in self.results}
        not_started = sum(1 for entry in self._plan if entry['folder'] not in reached)
        with_image_errors = [r for r in completed if r['images_failed']]
        return {
            'total': len(self._plan),
            'succeeded': len(completed),
            'failed': sum(1 for r in self.results if r['status'] == STATUS_FAILED),
            'cancelled_folders': cancelled_folders,
            'not_started': not_started,
            'skipped': sum(1 for r in self.results if r.get('skipped')),
            'cancelled': bool(self.cancelled and (cancelled_folders or not_started)),
            'images_failed': sum(r['images_failed'] for r in with_image_errors),
            'folders_with_image_errors': len(with_image_errors),
            'search_project_path': self.search_project_path,
            'summary_path': self.summary_path,
            'error': self._run_error,
        }

    def _create_search_project(self):
        """Write a Search Coordinator project linking every successful batch.

        The project file is saved in the output root and its path is stored on
        self.search_project_path.
        """
        xml_paths = [
            r['xml_path'] for r in self.results
            if r['status'] == STATUS_COMPLETED and r['xml_path'] and os.path.exists(r['xml_path'])
        ]
        if not xml_paths:
            return
        try:
            project = SearchProjectService()
            if not project.create_new_project(self.project_name, xml_paths, self.coordinator_name):
                self.sig_msg.emit(self.tr("Could not build the Search Coordinator project."))
                return
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            safe_name = self._safe_filename(self.project_name)
            project_path = os.path.join(
                self.output_dir, f"ADIAT_Search_{safe_name}_{timestamp}.xml"
            )
            if project.save_project(project_path):
                self.search_project_path = project_path
                self.sig_msg.emit(
                    self.tr("Search Coordinator project saved: {path}").format(path=project_path)
                )
            else:
                self.sig_msg.emit(self.tr("Could not save the Search Coordinator project."))
        except Exception as e:
            self.logger.error(traceback.format_exc())
            self.sig_msg.emit(self.tr("Error creating Search Coordinator project: {error}").format(error=e))

    def _summary_line(self, result):
        """Return the summary report line for one batch folder's result."""
        folder = os.path.relpath(result['folder'], self.input_dir)
        if result.get('skipped'):
            return self.tr("[Completed] {folder} -- skipped, already complete -- {count} image(s) with AOIs").format(
                folder=folder, count=result['images_with_aois'])
        duration = FormatHelper.format_duration(result['elapsed'])
        if result['status'] == STATUS_COMPLETED:
            line = self.tr("[Completed] {folder} ({duration}) -- {count} image(s) with AOIs").format(
                folder=folder, duration=duration, count=result['images_with_aois'])
            if result['images_failed']:
                line += self.tr("; {failed} of {count} image(s) could not be analyzed").format(
                    failed=result['images_failed'], count=result['images_total'])
            return line
        if result['status'] == STATUS_CANCELLED:
            return self.tr("[Cancelled] {folder} ({duration}) -- stopped part-way; will be analyzed again on resume").format(
                folder=folder, duration=duration)
        line = self.tr("[Failed] {folder} ({duration})").format(folder=folder, duration=duration)
        if result['error']:
            line += f" -- {result['error']}"
        return line

    def _write_summary(self, elapsed_seconds):
        """Write a human-readable batch_summary.txt to the output root.

        Args:
            elapsed_seconds: Total wall-clock time for the batch run.
        """
        try:
            os.makedirs(self.output_dir, exist_ok=True)
            summary_path = os.path.join(self.output_dir, 'batch_summary.txt')
            outcome = self.get_outcome()
            algorithm = self.config.get('algorithm') or {}

            counts = self.tr("{succeeded} succeeded, {failed} failed").format(
                succeeded=outcome['succeeded'], failed=outcome['failed'])
            if outcome['cancelled']:
                counts += self.tr(", {cancelled} cancelled part-way, {not_started} not started").format(
                    cancelled=outcome['cancelled_folders'], not_started=outcome['not_started'])

            lines = [
                self.tr("ADIAT Batch Processing Summary"),
                '=' * 40,
                self.tr("Date: {date}").format(date=datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
                self.tr("Input folder: {path}").format(path=self.input_dir),
                self.tr("Output folder: {path}").format(path=self.output_dir),
                self.tr("Algorithm: {name}").format(name=algorithm.get('name', 'Unknown')),
            ]
            if outcome['cancelled']:
                lines.append(self.tr("Status: CANCELLED before every folder was analyzed"))
            lines.append(self.tr("Batches: {total} ({counts})").format(total=outcome['total'], counts=counts))
            if outcome['images_failed']:
                lines.append(
                    self.tr("Images not analyzed: {count} in {folders} folder(s) that otherwise completed").format(
                        count=outcome['images_failed'], folders=outcome['folders_with_image_errors'])
                )
            lines.append(self.tr("Total time: {seconds} seconds").format(seconds=elapsed_seconds))
            if self.search_project_path:
                lines.append(self.tr("Search project: {path}").format(path=self.search_project_path))
            lines.append('')
            lines.append(self.tr("Per-folder results:"))
            lines.append('-' * 40)
            for result in self.results:
                lines.append(self._summary_line(result))
            reached = {r['folder'] for r in self.results}
            for entry in self._plan:
                if entry['folder'] not in reached:
                    lines.append(
                        self.tr("[Not started] {folder}").format(
                            folder=os.path.relpath(entry['folder'], self.input_dir))
                    )

            with open(summary_path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines) + '\n')
            self.summary_path = summary_path
            self.sig_msg.emit(self.tr("Batch summary written: {path}").format(path=summary_path))
        except Exception as e:
            self.logger.error(f"Error writing batch summary: {e}")

    @staticmethod
    def _safe_filename(name):
        """Return a filesystem-safe version of a name for use in a file name.

        Args:
            name: The raw name to sanitize.

        Returns:
            str: A name containing only letters, digits, hyphens and
                underscores, never empty.
        """
        keep = []
        for ch in name:
            if ch.isalnum() or ch in ('-', '_'):
                keep.append(ch)
            elif ch == ' ':
                keep.append('_')
        return ''.join(keep) or 'Batch'

    @Slot()
    def process_cancel(self):
        """Request cancellation of the batch run.

        The folder currently being analyzed is terminated and no further
        folders are started.
        """
        self.cancelled = True
        self.sig_msg.emit(self.tr("--- Cancelling batch processing ---"))
        service = self._current_service
        if service is not None:
            service.process_cancel()
