"""
Tests for BatchAnalyzeService.

Verifies batch folder discovery, output path mirroring, per-folder failure
isolation, Search Coordinator project generation, and the summary report.
AnalyzeService is replaced with a lightweight fake for most tests so they do
not depend on real imagery or worker processes; the fake writes its results
file through the real XmlService so resume checks read what a real pass
leaves behind. The tests at the end of the file run the real AnalyzeService.
"""

import json
import os
import time
import pytest
from unittest.mock import patch, MagicMock
from PIL import Image as PILImage
from PySide6.QtCore import QObject, Signal, Qt

from core.services.BatchAnalyzeService import BatchAnalyzeService
from core.services.XmlService import XmlService


# --- Test helpers -----------------------------------------------------------

class FakeAnalyzeService(QObject):
    """Stand-in for AnalyzeService that simulates a per-folder analysis pass."""

    sig_msg = Signal(str)
    sig_done = Signal(int, int, str)
    sig_progress = Signal(int, int, float)

    IMAGES_PER_FOLDER = 4

    def __init__(self, behavior, images_with_aois, algorithm, input_dir, output_dir, min_area,
                 aoi_radius, hist_ref_path, kmeans_clusters, options, max_area,
                 processing_resolution, extra_settings):
        """Create a fake analysis service.

        Args:
            behavior: How the pass ends -- 'success', 'raise' (crashes),
                'incomplete' (returns without emitting sig_done), 'cancelled'
                (stopped part-way), 'some_failed' (one image errors),
                'all_failed' (every image errors) or 'no_images'.
            images_with_aois: Count reported on the sig_done signal.
            The remaining arguments are the settings the real service records
            in its results file.
        """
        super().__init__()
        self.behavior = behavior
        self.images_with_aois = images_with_aois
        self.algorithm = algorithm
        self.input_dir = input_dir
        self.output_dir = output_dir
        self.min_area = min_area
        self.aoi_radius = aoi_radius
        self.hist_ref_path = hist_ref_path
        self.kmeans_clusters = kmeans_clusters
        self.options = options
        self.max_area = max_area
        self.processing_resolution = processing_resolution
        self.extra_settings = extra_settings or {}
        # The outcome attributes BatchAnalyzeService reads after a pass.
        self.ttl_images = self.IMAGES_PER_FOLDER
        self.failed_images = 0
        self.was_cancelled = False

    def process_files(self):
        """Simulate a pass: write a results file and emit sig_done, fail, or stall."""
        if self.behavior == 'raise':
            raise RuntimeError("simulated analysis crash")
        if self.behavior == 'incomplete':
            return  # returns without ever emitting sig_done
        # One progress report per folder: 10 seconds left in this folder.
        self.sig_progress.emit(1, self.ttl_images, 10.0)
        if self.behavior == 'cancelled':
            self.was_cancelled = True
        elif self.behavior == 'some_failed':
            self.failed_images = 1
        elif self.behavior == 'all_failed':
            self.failed_images = self.ttl_images
        elif self.behavior == 'no_images':
            self.ttl_images = 0

        results_dir = os.path.join(self.output_dir, 'ADIAT_Results')
        os.makedirs(results_dir, exist_ok=True)
        xml_path = os.path.join(results_dir, 'ADIAT_Data.xml')
        xml = XmlService()
        xml.add_settings_to_xml(
            input_dir=self.input_dir, output_dir=self.output_dir, algorithm=self.algorithm['name'],
            min_area=self.min_area, max_area=self.max_area, aoi_radius=self.aoi_radius,
            hist_ref_path=self.hist_ref_path, kmeans_clusters=self.kmeans_clusters,
            options=self.options, processing_resolution=self.processing_resolution,
            **self.extra_settings
        )
        xml.set_run_status(self.was_cancelled, self.ttl_images, self.failed_images)
        xml.save_xml_file(xml_path)
        self.sig_done.emit(1, self.images_with_aois, xml_path)

    def process_cancel(self):
        """No-op cancel for the fake."""
        pass


def _make_analyze_factory(behaviors):
    """Build a patch side_effect that returns a FakeAnalyzeService per folder.

    Args:
        behaviors: Dict mapping a folder's basename to a FakeAnalyzeService
            behavior. Folders not listed default to 'success'.

    Returns:
        A callable matching the AnalyzeService constructor signature.
    """
    def factory(_id, algorithm, input_dir, output, _identifier_color, min_area, _num_processes,
                _max_aois, aoi_radius, hist_ref_path, kmeans_clusters, options, max_area,
                processing_resolution=1.0, recursive=True, extra_settings=None):
        name = os.path.basename(os.path.normpath(input_dir))
        return FakeAnalyzeService(
            behaviors.get(name, 'success'), 2, algorithm, input_dir, output, min_area, aoi_radius,
            hist_ref_path, kmeans_clusters, options, max_area, processing_resolution, extra_settings)
    return factory


def _run(service, behaviors=None):
    """Run process_batches() with AnalyzeService replaced by the fake."""
    with patch('core.services.BatchAnalyzeService.AnalyzeService',
               side_effect=_make_analyze_factory(behaviors or {})):
        service.process_batches()


def _write_results(output_dir, folder_name, content='<data><settings algorithm="ColorRange"/><images/></data>'):
    """Write an ADIAT_Data.xml into a batch's output location, as a previous run would."""
    results_dir = os.path.join(str(output_dir), folder_name, 'ADIAT_Results')
    os.makedirs(results_dir, exist_ok=True)
    xml_path = os.path.join(results_dir, 'ADIAT_Data.xml')
    with open(xml_path, 'w', encoding='utf-8') as f:
        f.write(content)
    return xml_path


def _make_config():
    """Return a minimal analysis_config dictionary for BatchAnalyzeService."""
    return {
        'algorithm': {
            'name': 'ColorRange', 'type': 'RGB',
            'service': 'ColorRangeService', 'combine_overlapping_aois': True
        },
        'identifier_color': (0, 255, 0),
        'min_area': 10,
        'max_area': 0,
        'num_processes': 1,
        'max_aois': 100,
        'aoi_radius': 15,
        'hist_ref_path': None,
        'kmeans_clusters': None,
        'options': {},
        'processing_resolution': 1.0,
    }


def _touch_image(folder, name='image.jpg'):
    """Create an empty image-extension file inside folder."""
    os.makedirs(folder, exist_ok=True)
    open(os.path.join(folder, name), 'w').close()


# --- discover_batch_folders -------------------------------------------------

def test_discover_finds_folders_with_images(tmp_path):
    """Only folders that directly contain images are returned as batches."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))
    _touch_image(str(parent / 'gridB'))
    # gridC has no direct images, only a subfolder that does.
    _touch_image(str(parent / 'gridC' / 'sub'))
    # A folder with no images at all is not a batch.
    os.makedirs(str(parent / 'empty'), exist_ok=True)

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    folders = service.discover_batch_folders()
    names = {os.path.relpath(f, str(parent)) for f in folders}

    assert names == {'gridA', 'gridB', os.path.join('gridC', 'sub')}


def test_discover_includes_loose_images_in_root(tmp_path):
    """Images directly in the input root make the root itself a batch."""
    parent = tmp_path / 'input'
    _touch_image(str(parent))

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    folders = service.discover_batch_folders()

    assert os.path.abspath(str(parent)) in folders


def test_discover_skips_output_tree(tmp_path):
    """Folders inside the output directory are never discovered as input."""
    parent = tmp_path / 'input'
    output = parent / 'results'  # output nested inside input
    _touch_image(str(parent / 'gridA'))
    _touch_image(str(output / 'old_batch'))  # pre-existing results

    service = BatchAnalyzeService(str(parent), str(output), _make_config())
    folders = service.discover_batch_folders()
    names = {os.path.relpath(f, str(parent)) for f in folders}

    assert 'gridA' in names
    assert os.path.join('results', 'old_batch') not in names


# --- _batch_output_dir ------------------------------------------------------

def test_batch_output_dir_mirrors_structure(tmp_path):
    """Batch output mirrors the folder's path relative to the input root."""
    service = BatchAnalyzeService(str(tmp_path / 'in'), str(tmp_path / 'out'), _make_config())

    flat = service._batch_output_dir(str(tmp_path / 'in' / 'gridA'))
    assert flat == str(tmp_path / 'out' / 'gridA')

    nested = service._batch_output_dir(str(tmp_path / 'in' / 'region' / 'gridA'))
    assert nested == str(tmp_path / 'out' / 'region' / 'gridA')


def test_batch_output_dir_for_root_images(tmp_path):
    """Loose images in the input root are written under a folder named for it."""
    service = BatchAnalyzeService(str(tmp_path / 'searcharea'), str(tmp_path / 'out'),
                                  _make_config())
    result = service._batch_output_dir(str(tmp_path / 'searcharea'))
    assert result == str(tmp_path / 'out' / 'searcharea')


def test_root_batch_and_same_named_child_have_distinct_outputs(tmp_path):
    """Mission/ (loose images) and Mission/Mission/ must never share an output
    directory: the second pass would rmtree the first's ADIAT_Results, and a
    resume would mistake the first batch's XML for the second's completion."""
    input_dir = tmp_path / 'Mission'
    _touch_image(str(input_dir))
    _touch_image(str(input_dir / 'Mission'))

    service = BatchAnalyzeService(str(input_dir), str(tmp_path / 'output'), _make_config())
    root_output = service._batch_output_dir(str(input_dir))
    child_output = service._batch_output_dir(str(input_dir / 'Mission'))

    assert root_output != child_output, (root_output, child_output)
    assert child_output == str(tmp_path / 'output' / 'Mission')
    assert root_output == str(tmp_path / 'output' / 'Mission_root')


def test_root_batch_output_is_stable_across_resume(tmp_path):
    """The disambiguated root path derives from the input tree alone, so a
    fresh service instance (a resume) computes the same mapping."""
    input_dir = tmp_path / 'Mission'
    _touch_image(str(input_dir))
    _touch_image(str(input_dir / 'Mission'))

    first = BatchAnalyzeService(str(input_dir), str(tmp_path / 'output'), _make_config())
    second = BatchAnalyzeService(str(input_dir), str(tmp_path / 'output'), _make_config())

    assert (first._batch_output_dir(str(input_dir))
            == second._batch_output_dir(str(input_dir)))


def test_root_batch_suffix_escalates_past_same_named_children(tmp_path):
    """A child literally named Mission_root cannot capture the root's slot."""
    input_dir = tmp_path / 'Mission'
    _touch_image(str(input_dir))
    _touch_image(str(input_dir / 'Mission'))
    _touch_image(str(input_dir / 'Mission_root'))

    service = BatchAnalyzeService(str(input_dir), str(tmp_path / 'output'), _make_config())

    assert (service._batch_output_dir(str(input_dir))
            == str(tmp_path / 'output' / 'Mission_root_root'))


def test_root_batch_without_collision_keeps_its_folder_name(tmp_path):
    """No same-named child: the root keeps the pre-existing output layout, so
    resuming an interrupted run from an older build still finds its results."""
    input_dir = tmp_path / 'Mission'
    _touch_image(str(input_dir))
    _touch_image(str(input_dir / 'FlightA'))

    service = BatchAnalyzeService(str(input_dir), str(tmp_path / 'output'), _make_config())

    assert service._batch_output_dir(str(input_dir)) == str(tmp_path / 'output' / 'Mission')


def test_process_batches_same_named_child_keeps_both_results(tmp_path):
    """End to end: both batches complete with their own ADIAT_Data.xml, and a
    resume count sees two completed batches, not one shadowing the other."""
    input_dir = tmp_path / 'Mission'
    _touch_image(str(input_dir))
    _touch_image(str(input_dir / 'Mission'))

    service = BatchAnalyzeService(str(input_dir), str(tmp_path / 'output'), _make_config())
    with patch('core.services.BatchAnalyzeService.AnalyzeService',
               side_effect=_make_analyze_factory({})):
        service.process_batches()

    assert len(service.results) == 2
    assert all(r['status'] == 'Completed' for r in service.results)
    xml_paths = {r['xml_path'] for r in service.results}
    assert len(xml_paths) == 2
    assert all(os.path.isfile(p) for p in xml_paths)

    resumed = BatchAnalyzeService(str(input_dir), str(tmp_path / 'output'), _make_config())
    completed, total = resumed.count_completed_batches()
    assert (completed, total) == (2, 2)


# --- _safe_filename ---------------------------------------------------------

def test_safe_filename():
    """Unsafe characters are stripped and spaces become underscores."""
    assert BatchAnalyzeService._safe_filename('My Search 2024') == 'My_Search_2024'
    assert BatchAnalyzeService._safe_filename('a/b\\c:d*e') == 'abcde'
    assert BatchAnalyzeService._safe_filename('') == 'Batch'


# --- process_batches --------------------------------------------------------

def test_process_batches_runs_every_folder(tmp_path):
    """Each discovered folder is analyzed and recorded as a completed batch."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB', 'gridC'):
        _touch_image(str(parent / name))

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    with patch('core.services.BatchAnalyzeService.AnalyzeService',
               side_effect=_make_analyze_factory({})):
        service.process_batches()

    assert len(service.results) == 3
    assert all(r['status'] == 'Completed' for r in service.results)


def test_process_batches_isolates_failures(tmp_path):
    """A failure in one folder does not stop the remaining folders."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB', 'gridC'):
        _touch_image(str(parent / name))

    done = []
    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    service.sig_done.connect(lambda s, f, p: done.append((s, f, p)))

    with patch('core.services.BatchAnalyzeService.AnalyzeService',
               side_effect=_make_analyze_factory({'gridB': 'raise'})):
        service.process_batches()

    statuses = {os.path.basename(r['folder']): r['status'] for r in service.results}
    assert statuses == {'gridA': 'Completed', 'gridB': 'Failed', 'gridC': 'Completed'}
    # sig_done reports 2 succeeded, 1 failed.
    assert done and done[0][0] == 2 and done[0][1] == 1


def test_process_batches_incomplete_pass_is_failed(tmp_path):
    """A pass that returns without emitting sig_done is recorded as failed."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    with patch('core.services.BatchAnalyzeService.AnalyzeService',
               side_effect=_make_analyze_factory({'gridA': 'incomplete'})):
        service.process_batches()

    assert service.results[0]['status'] == 'Failed'


def test_process_batches_creates_search_project(tmp_path):
    """A Search Coordinator project linking successful batches is written."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'

    service = BatchAnalyzeService(str(parent), str(output), _make_config())
    with patch('core.services.BatchAnalyzeService.AnalyzeService',
               side_effect=_make_analyze_factory({})):
        service.process_batches()

    assert service.search_project_path
    assert os.path.isfile(service.search_project_path)
    project_files = [f for f in os.listdir(str(output))
                     if f.startswith('ADIAT_Search_') and f.endswith('.xml')]
    assert len(project_files) == 1


def test_process_batches_writes_summary(tmp_path):
    """A batch_summary.txt report is written to the output root."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))
    output = tmp_path / 'output'

    service = BatchAnalyzeService(str(parent), str(output), _make_config())
    with patch('core.services.BatchAnalyzeService.AnalyzeService',
               side_effect=_make_analyze_factory({})):
        service.process_batches()

    summary = os.path.join(str(output), 'batch_summary.txt')
    assert os.path.isfile(summary)
    with open(summary, encoding='utf-8') as f:
        content = f.read()
    assert 'ADIAT Batch Processing Summary' in content
    assert 'gridA' in content


def test_process_batches_no_folders(tmp_path):
    """With no image folders, the run completes reporting zero batches."""
    parent = tmp_path / 'input'
    os.makedirs(str(parent), exist_ok=True)

    done = []
    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    service.sig_done.connect(lambda s, f, p: done.append((s, f, p)))
    service.process_batches()

    assert done == [(0, 0, '')]
    assert service.results == []


def test_no_search_project_when_disabled(tmp_path):
    """create_search_project=False suppresses the Coordinator project."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config(),
                                  create_search_project=False)
    with patch('core.services.BatchAnalyzeService.AnalyzeService',
               side_effect=_make_analyze_factory({})):
        service.process_batches()

    assert service.search_project_path == ''


def test_cancel_stops_remaining_folders(tmp_path):
    """Cancelling before the run starts leaves all folders unprocessed."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB'):
        _touch_image(str(parent / name))

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    service.cancelled = True  # request cancellation up front
    with patch('core.services.BatchAnalyzeService.AnalyzeService',
               side_effect=_make_analyze_factory({})):
        service.process_batches()

    assert service.results == []


# --- per-batch timing, resume, and ETA --------------------------------------

def test_process_batches_records_elapsed(tmp_path):
    """Each batch result records an elapsed time."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    with patch('core.services.BatchAnalyzeService.AnalyzeService',
               side_effect=_make_analyze_factory({})):
        service.process_batches()

    assert 'elapsed' in service.results[0]
    assert service.results[0]['elapsed'] >= 0


def test_count_completed_batches(tmp_path):
    """count_completed_batches counts folders that already have results."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB', 'gridC'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'

    # Simulate gridB already finished by a previous run.
    _write_results(output, 'gridB')

    service = BatchAnalyzeService(str(parent), str(output), _make_config())
    completed, total = service.count_completed_batches()

    assert completed == 1
    assert total == 3


def test_resume_skips_completed_batches(tmp_path):
    """resume=True skips folders that already have results and runs the rest."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB', 'gridC'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'

    # Simulate gridA already finished by a previous run.
    _write_results(output, 'gridA')

    service = BatchAnalyzeService(str(parent), str(output), _make_config(), resume=True)
    with patch('core.services.BatchAnalyzeService.AnalyzeService',
               side_effect=_make_analyze_factory({})):
        service.process_batches()

    by_name = {os.path.basename(r['folder']): r for r in service.results}
    assert by_name['gridA'].get('skipped') is True
    assert by_name['gridB'].get('skipped') is not True
    assert by_name['gridC'].get('skipped') is not True
    assert all(r['status'] == 'Completed' for r in service.results)


def test_on_inner_progress_emits_batch_eta(tmp_path):
    """_on_inner_progress emits a status line with the batch position and ETAs."""
    service = BatchAnalyzeService(str(tmp_path / 'in'), str(tmp_path / 'out'), _make_config())
    service._current_index = 2
    service._current_total = 5
    service._current_folder_name = 'gridB'
    service._current_batch_start = time.time()

    received = []
    service.sig_progress.connect(received.append)
    service._on_inner_progress(10, 20, 30.0)

    assert received
    assert 'Batch 2/5' in received[0]
    assert 'gridB' in received[0]


# --- cancelled, failed and partially failed folders -------------------------

def _cancel_when_reaching(service, folder_name):
    """Request a cancel as the run reaches a folder, as a Cancel click would."""
    def on_progress(_index, _total, name):
        if name == folder_name:
            service.process_cancel()
    service.sig_batch_progress.connect(on_progress, Qt.DirectConnection)


def _read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def test_cancelled_folder_is_not_recorded_as_complete(tmp_path):
    """A folder stopped part-way is 'Cancelled', the run is reported as cut
    short, and no Search Coordinator project is built from partial results."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB', 'gridC'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'

    done = []
    service = BatchAnalyzeService(str(parent), str(output), _make_config())
    service.sig_done.connect(lambda s, f, p: done.append((s, f, p)))
    _cancel_when_reaching(service, 'gridB')
    _run(service, {'gridB': 'cancelled'})

    statuses = {os.path.basename(r['folder']): r['status'] for r in service.results}
    assert statuses == {'gridA': 'Completed', 'gridB': 'Cancelled'}  # gridC never started
    assert done == [(1, 0, '')]

    outcome = service.get_outcome()
    assert outcome['cancelled'] is True
    assert (outcome['total'], outcome['succeeded'], outcome['failed']) == (3, 1, 0)
    assert (outcome['cancelled_folders'], outcome['not_started']) == (1, 1)
    assert outcome['search_project_path'] == ''
    assert not [f for f in os.listdir(str(output)) if f.startswith('ADIAT_Search_')]

    summary = _read(os.path.join(str(output), 'batch_summary.txt'))
    assert 'CANCELLED' in summary
    assert '[Cancelled] gridB' in summary
    assert '[Not started] gridC' in summary
    assert '[Completed] gridA' in summary


def test_resume_redoes_a_cancelled_folder(tmp_path):
    """Regression: the partial results of a cancelled folder made a resume
    skip it for good. They must be recognised as unfinished and redone."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB', 'gridC'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'

    first = BatchAnalyzeService(str(parent), str(output), _make_config())
    _cancel_when_reaching(first, 'gridB')
    _run(first, {'gridB': 'cancelled'})
    # The cancelled pass left a results file behind, exactly like a finished one.
    assert os.path.isfile(os.path.join(str(output), 'gridB', 'ADIAT_Results', 'ADIAT_Data.xml'))

    resumed = BatchAnalyzeService(str(parent), str(output), _make_config(), resume=True)
    assert resumed.survey_existing_results() == {
        'total': 3, 'complete': 1, 'different': 0, 'incomplete': 1, 'none': 1}
    _run(resumed)

    by_name = {os.path.basename(r['folder']): r for r in resumed.results}
    assert by_name['gridA'].get('skipped') is True
    assert by_name['gridB'].get('skipped') is not True
    assert by_name['gridC'].get('skipped') is not True
    assert all(r['status'] == 'Completed' for r in resumed.results)
    assert resumed.get_outcome()['cancelled'] is False
    # Now that every folder is finished, the project links all three.
    assert os.path.isfile(resumed.search_project_path)
    assert resumed.count_completed_batches() == (3, 3)


def test_cancel_after_the_last_folder_is_not_a_cancelled_run(tmp_path):
    """A cancel that arrives once everything has finished cut nothing short."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    _run(service)
    service.process_cancel()

    assert service.get_outcome()['cancelled'] is False


def test_folder_whose_images_all_failed_is_failed(tmp_path):
    """Regression: a pass that analyzed nothing still wrote a results file and
    was counted as a success."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'

    done = []
    service = BatchAnalyzeService(str(parent), str(output), _make_config())
    service.sig_done.connect(lambda s, f, p: done.append((s, f)))
    _run(service, {'gridB': 'all_failed'})

    by_name = {os.path.basename(r['folder']): r for r in service.results}
    assert by_name['gridB']['status'] == 'Failed'
    assert 'could be analyzed' in by_name['gridB']['error']
    assert done == [(1, 1)]
    assert '[Failed] gridB' in _read(os.path.join(str(output), 'batch_summary.txt'))

    # Its results file is not finished results: a resume analyzes it again.
    resumed = BatchAnalyzeService(str(parent), str(output), _make_config(), resume=True)
    assert resumed.survey_existing_results()['incomplete'] == 1
    _run(resumed)
    by_name = {os.path.basename(r['folder']): r for r in resumed.results}
    assert by_name['gridA'].get('skipped') is True
    assert by_name['gridB'].get('skipped') is not True


def test_folder_with_no_readable_images_is_failed(tmp_path):
    """Files with an image extension that are not images leave nothing to analyze."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    _run(service, {'gridA': 'no_images'})

    assert service.results[0]['status'] == 'Failed'
    assert 'No readable images' in service.results[0]['error']
    assert service.search_project_path == ''


def test_images_that_could_not_be_analyzed_are_reported(tmp_path):
    """A folder that mostly worked still completes, but the images it lost
    are counted in the result, the outcome and the summary."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'

    messages = []
    service = BatchAnalyzeService(str(parent), str(output), _make_config())
    service.sig_msg.connect(messages.append)
    _run(service, {'gridB': 'some_failed'})

    by_name = {os.path.basename(r['folder']): r for r in service.results}
    assert by_name['gridB']['status'] == 'Completed'
    assert (by_name['gridB']['images_failed'], by_name['gridB']['images_total']) == (1, 4)
    assert by_name['gridA']['images_failed'] == 0

    outcome = service.get_outcome()
    assert (outcome['succeeded'], outcome['failed']) == (2, 0)
    assert (outcome['images_failed'], outcome['folders_with_image_errors']) == (1, 1)
    assert any('1 of 4 image(s) could not be analyzed' in m for m in messages)

    summary = _read(os.path.join(str(output), 'batch_summary.txt'))
    assert 'Images not analyzed: 1 in 1 folder(s)' in summary
    assert '1 of 4 image(s) could not be analyzed' in summary


def test_get_outcome_for_a_clean_run(tmp_path):
    """The outcome of an uneventful run carries no warnings."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'

    service = BatchAnalyzeService(str(parent), str(output), _make_config())
    _run(service)

    outcome = service.get_outcome()
    assert outcome == {
        'total': 2, 'succeeded': 2, 'failed': 0, 'cancelled_folders': 0, 'not_started': 0,
        'skipped': 0, 'cancelled': False, 'images_failed': 0, 'folders_with_image_errors': 0,
        'search_project_path': service.search_project_path,
        'summary_path': os.path.join(str(output), 'batch_summary.txt'),
        'error': '',
    }


def test_missing_input_folder_is_reported_as_an_error(tmp_path):
    """A run that cannot start says why instead of looking like an empty success."""
    service = BatchAnalyzeService(str(tmp_path / 'missing'), str(tmp_path / 'output'), _make_config())
    done = []
    service.sig_done.connect(lambda s, f, p: done.append((s, f, p)))
    service.process_batches()

    assert done == [(0, 0, '')]
    assert 'does not exist' in service.get_outcome()['error']


# --- which existing results a resume may reuse ------------------------------

def _completed_run(parent, output, config):
    """Run every folder to completion with the fake and return the service."""
    service = BatchAnalyzeService(str(parent), str(output), config)
    _run(service)
    assert all(r['status'] == 'Completed' for r in service.results)
    return service


@pytest.mark.parametrize('change', [
    {'min_area': 25},
    {'max_area': 500},
    {'aoi_radius': 3},
    {'processing_resolution': 0.5},
    {'hist_ref_path': '/refs/reference.jpg'},
    {'algorithm': {'name': 'RXAnomaly', 'type': 'RGB', 'service': 'RXAnomalyService'}},
    {'options': {'sensitivity': 7}},
])
def test_results_made_with_other_settings_are_not_reused(tmp_path, change):
    """Regression: a resume trusted any results file, so results made with one
    algorithm or sensitivity were silently kept for a run asking for another."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'
    original = _make_config()
    original['options'] = {'sensitivity': 5}
    _completed_run(parent, output, original)

    changed = dict(original)
    changed.update(change)
    service = BatchAnalyzeService(str(parent), str(output), changed, resume=True)
    assert service.survey_existing_results() == {
        'total': 2, 'complete': 0, 'different': 2, 'incomplete': 0, 'none': 0}
    assert service.count_completed_batches() == (0, 2)

    _run(service)
    assert not any(r.get('skipped') for r in service.results)
    # The folders now hold results for the new settings.
    again = BatchAnalyzeService(str(parent), str(output), changed, resume=True)
    assert again.count_completed_batches() == (2, 2)


@pytest.mark.parametrize('change', [
    {'identifier_color': (255, 0, 255)},
    {'num_processes': 8},
    {'max_aois': 5},
])
def test_settings_that_do_not_change_detections_keep_results_reusable(tmp_path, change):
    """Highlight color, worker count and the warning limit do not alter what
    is detected, so changing them must not force a re-analysis."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))
    output = tmp_path / 'output'
    _completed_run(parent, output, _make_config())

    changed = _make_config()
    changed.update(change)
    service = BatchAnalyzeService(str(parent), str(output), changed, resume=True)
    assert service.count_completed_batches() == (1, 1)


def test_zero_and_false_options_survive_the_results_file(tmp_path):
    """Options equal to 0 or False are recorded as themselves, so a resume
    with the same settings recognises its own results and a resume with a
    different value does not."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))
    output = tmp_path / 'output'
    config = _make_config()
    config['options'] = {'minTemp': 0, 'maxTemp': 40.0, 'expand': False, 'colors': [(0, 0, 0)]}
    _completed_run(parent, output, config)

    same = BatchAnalyzeService(str(parent), str(output), config, resume=True)
    assert same.count_completed_batches() == (1, 1)

    other = dict(config)
    other['options'] = dict(config['options'], minTemp=5)
    assert BatchAnalyzeService(str(parent), str(output), other).survey_existing_results()['different'] == 1
    other['options'] = dict(config['options'], expand=True)
    assert BatchAnalyzeService(str(parent), str(output), other).survey_existing_results()['different'] == 1


LEGACY_SETTINGS = (
    '<data><settings input_dir="{input_dir}" output_dir="{output_dir}" identifier_color="(0, 255, 0)" '
    'aoi_radius="15" algorithm="{algorithm}" thermal="" num_processes="4" min_area="10" max_area="" '
    'hist_ref_path="" kmeans_clusters="">{options}</settings><images/></data>'
)


def test_results_from_an_older_build_are_still_resumable(tmp_path):
    """Backward compatibility: results written before the run status and the
    extra settings existed - with every falsy value stored as "" - are still
    finished results for a resume with matching settings."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))
    output = tmp_path / 'output'
    config = _make_config()
    config['options'] = {'sensitivity': 5, 'expand': False, 'floor': 0}
    _write_results(output, 'gridA', LEGACY_SETTINGS.format(
        input_dir=str(parent / 'gridA'), output_dir=str(output / 'gridA'), algorithm='ColorRange',
        options='<options><option name="sensitivity" value="5"/><option name="expand" value=""/>'
                '<option name="floor" value=""/></options>'))

    service = BatchAnalyzeService(str(parent), str(output), config, resume=True)
    assert service.survey_existing_results() == {
        'total': 1, 'complete': 1, 'different': 0, 'incomplete': 0, 'none': 0}

    # ... and a different algorithm in the old file is still a mismatch.
    _write_results(output, 'gridA', LEGACY_SETTINGS.format(
        input_dir=str(parent / 'gridA'), output_dir=str(output / 'gridA'), algorithm='RXAnomaly',
        options=''))
    assert service.survey_existing_results()['different'] == 1


def test_results_for_another_input_folder_are_not_reused(tmp_path):
    """Results sitting where this folder's would go, but made from other
    imagery, are not results for this folder."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))
    output = tmp_path / 'output'
    _write_results(output, 'gridA', LEGACY_SETTINGS.format(
        input_dir=str(tmp_path / 'elsewhere' / 'gridA'), output_dir=str(output / 'gridA'),
        algorithm='ColorRange', options=''))

    service = BatchAnalyzeService(str(parent), str(output), _make_config(), resume=True)
    assert service.survey_existing_results()['different'] == 1


@pytest.mark.parametrize('content', ['', '<data><settings algorithm="ColorRange"', 'not xml at all'])
def test_unreadable_results_are_redone_and_do_not_block_the_project(tmp_path, content):
    """Regression: a zero-byte or truncated results file (an interrupted
    write) counted as finished, was skipped by a resume, and then made the
    Search Coordinator project fail to build for the whole run."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'
    _write_results(output, 'gridA', content)
    _write_results(output, 'gridB')

    service = BatchAnalyzeService(str(parent), str(output), _make_config(), resume=True)
    assert service.survey_existing_results() == {
        'total': 2, 'complete': 1, 'different': 0, 'incomplete': 1, 'none': 0}
    _run(service)

    by_name = {os.path.basename(r['folder']): r for r in service.results}
    assert by_name['gridA'].get('skipped') is not True
    assert by_name['gridB'].get('skipped') is True
    assert os.path.isfile(service.search_project_path)


def test_results_folder_without_a_results_file_is_unfinished(tmp_path):
    """An ADIAT_Results folder with no ADIAT_Data.xml is a pass that never finished."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))
    output = tmp_path / 'output'
    os.makedirs(str(output / 'gridA' / 'ADIAT_Results'))

    service = BatchAnalyzeService(str(parent), str(output), _make_config(), resume=True)
    assert service.survey_existing_results() == {
        'total': 1, 'complete': 0, 'different': 0, 'incomplete': 1, 'none': 0}


def test_without_resume_every_folder_is_analyzed_again(tmp_path):
    """A run that is not a resume replaces finished results rather than skipping them."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'
    _completed_run(parent, output, _make_config())

    service = BatchAnalyzeService(str(parent), str(output), _make_config(), resume=False)
    _run(service)
    assert len(service.results) == 2
    assert not any(r.get('skipped') for r in service.results)


def test_folder_results_record_the_batch_run_they_belong_to(tmp_path):
    """Each folder's results name the batch run's parent folders, so loading
    one of them can restore the whole run rather than a single subfolder."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'region' / 'gridA'))
    output = tmp_path / 'output'
    service = _completed_run(parent, output, _make_config())

    settings, _ = XmlService(service.results[0]['xml_path']).get_settings()
    assert settings['batch_input_dir'] == os.path.abspath(str(parent))
    assert settings['batch_output_dir'] == os.path.abspath(str(output))
    assert settings['input_dir'] == os.path.abspath(str(parent / 'region' / 'gridA'))


# --- discovery --------------------------------------------------------------

def test_output_folder_equal_to_input_folder_still_finds_every_batch(tmp_path):
    """Regression: choosing the input folder as the output folder pruned the
    whole input tree and the run found nothing to do."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB'):
        _touch_image(str(parent / name))

    service = BatchAnalyzeService(str(parent), str(parent), _make_config())
    assert {os.path.basename(f) for f in service.discover_batch_folders()} == {'gridA', 'gridB'}
    _run(service)

    assert [r['status'] for r in service.results] == ['Completed', 'Completed']
    # Results sit inside each folder and are not picked up as input afterwards.
    assert os.path.isfile(str(parent / 'gridA' / 'ADIAT_Results' / 'ADIAT_Data.xml'))
    _touch_image(str(parent / 'gridA' / 'ADIAT_Results'), 'overlay.jpg')
    again = BatchAnalyzeService(str(parent), str(parent), _make_config(), resume=True)
    assert {os.path.basename(f) for f in again.discover_batch_folders()} == {'gridA', 'gridB'}
    assert again.count_completed_batches() == (2, 2)


def test_output_folder_above_input_folder_still_finds_every_batch(tmp_path):
    """An output root that contains the input root must not prune the input."""
    parent = tmp_path / 'mission' / 'imagery'
    for name in ('gridA', 'gridB'):
        _touch_image(str(parent / name))

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'mission'), _make_config())
    assert {os.path.basename(f) for f in service.discover_batch_folders()} == {'gridA', 'gridB'}
    _run(service)
    assert [r['status'] for r in service.results] == ['Completed', 'Completed']
    assert os.path.isfile(str(tmp_path / 'mission' / 'gridA' / 'ADIAT_Results' / 'ADIAT_Data.xml'))


def test_root_batch_is_stable_when_output_is_the_input_folder(tmp_path):
    """Loose images in the input root, written back into the input root: the
    folder created for their results must not change where a resume looks."""
    parent = tmp_path / 'Mission'
    _touch_image(str(parent))
    _touch_image(str(parent / 'gridA'))

    service = BatchAnalyzeService(str(parent), str(parent), _make_config())
    root_output = service._batch_output_dir(str(parent))
    _run(service)
    assert os.path.isdir(os.path.join(root_output, 'ADIAT_Results'))

    resumed = BatchAnalyzeService(str(parent), str(parent), _make_config(), resume=True)
    assert resumed._batch_output_dir(str(parent)) == root_output
    assert len(resumed.discover_batch_folders()) == 2
    assert resumed.count_completed_batches() == (2, 2)


def test_discover_skips_generated_hidden_and_system_folders(tmp_path):
    """Results, thumbnails, trash and indexing folders are never batches."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'))
    for skipped in ('ADIAT_Results', 'adiat_results_copy/ADIAT_RESULTS', '.thumbnails', '.Trashes',
                    '$RECYCLE.BIN', 'System Volume Information', 'gridA/.hidden'):
        _touch_image(str(parent / skipped))

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    names = {os.path.relpath(f, str(parent)) for f in service.discover_batch_folders()}

    assert names == {'gridA'}


def test_discover_recognises_every_supported_image_type(tmp_path):
    """Regression: folders holding only DNG, R-JPEG, WebP or BMP files were
    passed over because the batch test knew just four extensions."""
    parent = tmp_path / 'input'
    names = ('a.jpg', 'b.JPG', 'c.jpeg', 'd.rjpeg', 'e.png', 'f.tif', 'g.TIFF', 'h.dng',
             'i.bmp', 'j.gif', 'k.webp', 'l.jp2')
    for name in names:
        _touch_image(str(parent / name.split('.')[0]), name)
    # Not images: a sidecar, a document, a macOS resource fork, an extensionless file.
    for name in ('notes.txt', 'flight.srt', '._a.jpg', 'README'):
        _touch_image(str(parent / 'sidecars'), name)

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    found = {os.path.relpath(f, str(parent)) for f in service.discover_batch_folders()}

    assert found == {name.split('.')[0] for name in names}


def test_image_paths_lists_every_image_of_every_batch(tmp_path):
    """image_paths() gives the terrain pre-download the whole run's imagery."""
    parent = tmp_path / 'input'
    _touch_image(str(parent / 'gridA'), 'one.jpg')
    _touch_image(str(parent / 'gridA'), 'two.jpg')
    _touch_image(str(parent / 'region' / 'gridB'), 'three.jpg')
    _touch_image(str(parent / 'gridA'), 'notes.txt')

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _make_config())
    expected = sorted([
        os.path.abspath(str(parent / 'gridA' / 'one.jpg')),
        os.path.abspath(str(parent / 'gridA' / 'two.jpg')),
        os.path.abspath(str(parent / 'region' / 'gridB' / 'three.jpg')),
    ])
    assert sorted(service.image_paths()) == expected

    # After a survey the same answer comes from the survey, without a second walk.
    service.survey_existing_results()
    with patch.object(service, '_walk_batch_folders', side_effect=AssertionError('walked again')):
        assert sorted(service.image_paths()) == expected


# --- ETA --------------------------------------------------------------------

def _batch_etas(message):
    """Pull the (folder, whole batch) durations out of a progress line."""
    folder_part, batch_part = message.split(' - ', 1)[1].split(', ')
    return folder_part.split('~')[1].split(' left')[0], batch_part.split('~')[1].split(' left')[0]


def test_eta_counts_only_folders_still_to_be_analyzed(tmp_path):
    """The whole-batch estimate multiplies by the folders left to analyze."""
    service = BatchAnalyzeService(str(tmp_path / 'in'), str(tmp_path / 'out'), _make_config())
    service._current_index, service._current_total = 1, 4
    service._current_folder_name = 'gridA'
    service._current_batch_start = time.time()
    service.results = [{'elapsed': 100.0}]

    received = []
    service.sig_progress.connect(received.append)
    service._pending_after_current = 2
    service._on_inner_progress(1, 4, 30.0)
    service._pending_after_current = 0
    service._on_inner_progress(1, 4, 30.0)

    assert _batch_etas(received[0]) == ('30s', '3m 50s')  # 30 + 2 * 100
    assert _batch_etas(received[1]) == ('30s', '30s')


def test_eta_ignores_folders_a_resume_will_skip(tmp_path):
    """Regression: folders a resume skips in an instant were still counted as
    a full folder's work each, inflating the estimate."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB', 'gridC'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'
    _write_results(output, 'gridB')
    _write_results(output, 'gridC')

    progress = []
    service = BatchAnalyzeService(str(parent), str(output), _make_config(), resume=True)
    service.sig_progress.connect(progress.append)
    _run(service)

    # Only gridA is analyzed; the two folders after it take no time.
    assert len(progress) == 1
    assert 'Batch 1/3' in progress[0]
    assert _batch_etas(progress[0]) == ('10s', '10s')


def test_eta_counts_folders_after_skipped_ones(tmp_path):
    """Folders still to be analyzed count even when skipped ones sit between."""
    parent = tmp_path / 'input'
    for name in ('gridA', 'gridB', 'gridC'):
        _touch_image(str(parent / name))
    output = tmp_path / 'output'
    _write_results(output, 'gridB')

    pending = []
    service = BatchAnalyzeService(str(parent), str(output), _make_config(), resume=True)
    service.sig_progress.connect(lambda _text: pending.append(service._pending_after_current))
    _run(service)

    assert pending == [1, 0]  # during gridA one folder (gridC) is left; during gridC none


# --- with the real AnalyzeService -------------------------------------------

def _real_config(num_processes=1):
    """Analysis settings for a real ColorRange pass that finds a red square."""
    conf_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'algorithms.conf')
    with open(conf_path, encoding='utf-8') as f:
        algorithms = json.load(f)['algorithms']
    return {
        'algorithm': next(a for a in algorithms if a['name'] == 'ColorRange'),
        'identifier_color': (0, 255, 0),
        'min_area': 10,
        'max_area': 0,
        'num_processes': num_processes,
        'max_aois': 100,
        'aoi_radius': 15,
        'hist_ref_path': None,
        'kmeans_clusters': None,
        'options': {'color_ranges': [{
            'selected_color': (255, 0, 0), 'range_values': (40, 40, 40),
            'color_range': [(215, 0, 0), (255, 40, 40)]}]},
        'processing_resolution': 1.0,
    }


def _write_real_images(folder, count=3):
    """Write small grey images, each with a red square for ColorRange to find."""
    os.makedirs(folder, exist_ok=True)
    for i in range(count):
        image = PILImage.new('RGB', (160, 120), (90, 90, 90))
        image.paste((255, 0, 0), (60, 40, 90, 70))
        image.save(os.path.join(folder, f'img_{i:02d}.png'))


def test_real_run_completes_and_is_resumable(tmp_path):
    """End to end with the real analysis pass: both folders complete, their
    results record the run, and a resume recognises them - unless a setting
    that changes detections is different."""
    parent = tmp_path / 'input'
    _write_real_images(str(parent / 'gridA'))
    _write_real_images(str(parent / 'gridB'))
    output = tmp_path / 'output'

    service = BatchAnalyzeService(str(parent), str(output), _real_config())
    service.process_batches()

    assert [r['status'] for r in service.results] == ['Completed', 'Completed']
    assert [r['images_with_aois'] for r in service.results] == [3, 3]
    assert [(r['images_total'], r['images_failed']) for r in service.results] == [(3, 0), (3, 0)]
    assert os.path.isfile(service.search_project_path)

    xml = XmlService(service.results[0]['xml_path'])
    assert xml.get_run_status() == {'cancelled': False, 'images_total': 3, 'images_failed': 0}
    settings, image_count = xml.get_settings()
    assert image_count == 3
    assert settings['batch_input_dir'] == os.path.abspath(str(parent))
    assert settings['processing_resolution'] == 1.0

    resumed = BatchAnalyzeService(str(parent), str(output), _real_config(), resume=True)
    assert resumed.count_completed_batches() == (2, 2)

    narrower = _real_config()
    narrower['options'] = {'color_ranges': [{
        'selected_color': (255, 0, 0), 'range_values': (10, 10, 10),
        'color_range': [(245, 0, 0), (255, 10, 10)]}]}
    assert BatchAnalyzeService(str(parent), str(output), narrower).survey_existing_results()['different'] == 2


def test_real_cancel_mid_folder_then_resume(tmp_path):
    """Regression, end to end: cancel after the first image of the first
    folder. The folder must end 'Cancelled', its partial results must not be
    mistaken for finished ones, and a resume must analyze all of its images."""
    parent = tmp_path / 'input'
    _write_real_images(str(parent / 'gridA'), count=4)
    _write_real_images(str(parent / 'gridB'), count=2)
    output = tmp_path / 'output'

    service = BatchAnalyzeService(str(parent), str(output), _real_config())
    state = {'cancelled': False}

    def cancel_after_first_image(text):
        # The per-image log line ends with the folder's percent complete.
        if not state['cancelled'] and 'img_' in text and '%' in text:
            state['cancelled'] = True
            service.process_cancel()
    service.sig_msg.connect(cancel_after_first_image, Qt.DirectConnection)
    done = []
    service.sig_done.connect(lambda s, f, p: done.append((s, f, p)))
    service.process_batches()

    assert state['cancelled']
    assert [(os.path.basename(r['folder']), r['status']) for r in service.results] == [('gridA', 'Cancelled')]
    assert done == [(0, 0, '')]
    outcome = service.get_outcome()
    assert outcome['cancelled'] is True and outcome['not_started'] == 1
    partial_xml = os.path.join(str(output), 'gridA', 'ADIAT_Results', 'ADIAT_Data.xml')
    assert XmlService(partial_xml).get_run_status()['cancelled'] is True

    resumed = BatchAnalyzeService(str(parent), str(output), _real_config(), resume=True)
    assert resumed.count_completed_batches() == (0, 2)
    resumed.process_batches()

    assert [(os.path.basename(r['folder']), r['status'], r.get('skipped', False))
            for r in resumed.results] == [('gridA', 'Completed', False), ('gridB', 'Completed', False)]
    _settings, image_count = XmlService(partial_xml).get_settings()
    assert image_count == 4  # every image of the folder, not just the one reached before the cancel
    assert os.path.isfile(resumed.search_project_path)


def test_real_run_with_no_worker_processes_fails_the_folder(tmp_path):
    """Regression: with zero worker processes nothing was analyzed, yet the
    folder was reported as a success."""
    parent = tmp_path / 'input'
    _write_real_images(str(parent / 'gridA'), count=1)

    service = BatchAnalyzeService(str(parent), str(tmp_path / 'output'), _real_config(num_processes=0))
    service.process_batches()

    assert service.results[0]['status'] == 'Failed'
    assert service.get_outcome()['failed'] == 1
    assert service.search_project_path == ''
