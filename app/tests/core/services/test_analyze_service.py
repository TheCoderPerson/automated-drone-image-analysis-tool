"""
Comprehensive tests for AnalyzeService.

Tests the core image analysis orchestration service.
"""

import pytest
import tempfile
import os
import numpy as np
from unittest.mock import patch, MagicMock
from PIL import Image as PILImage
from PySide6.QtCore import QObject
from core.services.AnalyzeService import AnalyzeService


@pytest.fixture
def analyze_service():
    """Fixture providing an AnalyzeService instance."""
    algorithm = {
        'name': 'ColorRange',
        'type': 'RGB',
        'service': 'ColorRangeService'
    }
    options = {
        'color_ranges': [
            {'color_range': [(100, 150, 200), (120, 170, 220)]}
        ]
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        input_dir = os.path.join(tmpdir, 'input')
        output_dir = os.path.join(tmpdir, 'output')
        os.makedirs(input_dir, exist_ok=True)
        os.makedirs(output_dir, exist_ok=True)

        service = AnalyzeService(
            id=1,
            algorithm=algorithm,
            input=input_dir,
            output=output_dir,
            identifier_color=(100, 150, 200),
            min_area=10,
            num_processes=1,
            max_aois=100,
            aoi_radius=5,
            histogram_reference_path=None,
            kmeans_clusters=None,
            options=options,
            max_area=1000,
            processing_resolution=1.0
        )
        yield service


def test_analyze_service_initialization(analyze_service):
    """Test AnalyzeService initialization."""
    assert analyze_service.algorithm is not None
    assert analyze_service.min_area == 10
    assert analyze_service.max_area == 1000
    assert analyze_service.num_processes == 1
    assert analyze_service.processing_resolution == 1.0


def test_analyze_service_thermal_detection():
    """Test that thermal algorithms are properly detected."""
    algorithm = {
        'name': 'ThermalRange',
        'type': 'Thermal',
        'service': 'ThermalRangeService'
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        input_dir = os.path.join(tmpdir, 'input')
        output_dir = os.path.join(tmpdir, 'output')
        os.makedirs(input_dir, exist_ok=True)
        os.makedirs(output_dir, exist_ok=True)

        service = AnalyzeService(
            id=1,
            algorithm=algorithm,
            input=input_dir,
            output=output_dir,
            identifier_color=(255, 0, 0),
            min_area=10,
            num_processes=1,
            max_aois=100,
            aoi_radius=5,
            histogram_reference_path=None,
            kmeans_clusters=None,
            options={'minTemp': 20.0, 'maxTemp': 30.0},
            max_area=1000,
            processing_resolution=1.0
        )

        assert service.is_thermal is True


def test_analyze_service_processing_resolution():
    """Test processing resolution scaling."""
    algorithm = {
        'name': 'ColorRange',
        'type': 'RGB',
        'service': 'ColorRangeService'
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        input_dir = os.path.join(tmpdir, 'input')
        output_dir = os.path.join(tmpdir, 'output')
        os.makedirs(input_dir, exist_ok=True)
        os.makedirs(output_dir, exist_ok=True)

        service = AnalyzeService(
            id=1,
            algorithm=algorithm,
            input=input_dir,
            output=output_dir,
            identifier_color=(100, 150, 200),
            min_area=10,
            num_processes=1,
            max_aois=100,
            aoi_radius=5,
            histogram_reference_path=None,
            kmeans_clusters=None,
            options={},
            max_area=1000,
            processing_resolution=0.5  # 50% resolution
        )

        assert service.processing_resolution == 0.5


def test_analyze_service_signals(analyze_service):
    """Test that signals are properly defined."""
    assert hasattr(analyze_service, 'sig_msg')
    assert hasattr(analyze_service, 'sig_aois')
    assert hasattr(analyze_service, 'sig_done')


def test_analyze_service_cancellation(analyze_service):
    """Test cancellation functionality."""
    assert analyze_service.cancelled is False
    analyze_service.cancelled = True
    assert analyze_service.cancelled is True


def test_analyze_service_recursive_default(analyze_service):
    """Recursive image collection is enabled by default."""
    assert analyze_service.recursive is True


def test_analyze_service_non_recursive():
    """recursive=False scopes image collection to the input directory only."""
    algorithm = {
        'name': 'ColorRange',
        'type': 'RGB',
        'service': 'ColorRangeService'
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        input_dir = os.path.join(tmpdir, 'input')
        output_dir = os.path.join(tmpdir, 'output')
        os.makedirs(input_dir, exist_ok=True)
        os.makedirs(output_dir, exist_ok=True)

        service = AnalyzeService(
            id=1,
            algorithm=algorithm,
            input=input_dir,
            output=output_dir,
            identifier_color=(100, 150, 200),
            min_area=10,
            num_processes=1,
            max_aois=100,
            aoi_radius=5,
            histogram_reference_path=None,
            kmeans_clusters=None,
            options={},
            max_area=1000,
            processing_resolution=1.0,
            recursive=False
        )

        assert service.recursive is False


def test_process_complete_stamps_the_persisted_cache_identity(analyze_service):
    """Each successful image carries its dataset-relative cache identity into
    the XML data, so relocated datasets resolve cache keys from the persisted
    value instead of inferring them from the new location."""
    from algorithms.AlgorithmService import AnalysisResult
    from helpers.PathHelper import build_image_cache_identities, cross_platform_path_key

    input_path = os.path.join(analyze_service.input, 'FlightA', 'DJI_0001.JPG')
    analyze_service._image_identities = build_image_cache_identities(
        [input_path], input_root=analyze_service.input)
    analyze_service.images_with_aois = []
    analyze_service.ttl_images = 1
    analyze_service._completed_images = 0
    analyze_service._total_aois = 0

    result = AnalysisResult(input_path=input_path)
    result.output_path = input_path + '.tif'
    result.areas_of_interest = [{'center': (10, 10), 'radius': 5, 'area': 50}]
    result.image_width = 100
    result.image_height = 100
    analyze_service._process_complete(result)

    assert len(analyze_service.images_with_aois) == 1
    assert analyze_service.images_with_aois[0]['cache_id'] == 'flighta/dji_0001.jpg'
    # The same value the identity map computed - writer and XML agree.
    assert (analyze_service.images_with_aois[0]['cache_id']
            == analyze_service._image_identities[cross_platform_path_key(input_path)])


def test_process_complete_handles_none_result(analyze_service):
    """A None result must not raise.

    process_file returns None on a caught error; a None reaching
    _process_complete used to raise an AttributeError that hung the run.
    """
    analyze_service._completed_images = 0
    # Must simply return without raising.
    analyze_service._process_complete(None)
    assert analyze_service._completed_images == 0


def test_handle_failed_image_counts_toward_progress(analyze_service):
    """A failed image still advances the completion counter so progress stays accurate."""
    analyze_service.ttl_images = 4
    analyze_service._completed_images = 0
    analyze_service._handle_failed_image(os.path.join('imgs', 'bad.jpg'), 'Timed out')
    assert analyze_service._completed_images == 1


def test_emit_progress_emits_signal(analyze_service):
    """_emit_progress emits sig_progress carrying the completed and total counts."""
    analyze_service.ttl_images = 10
    analyze_service._completed_images = 4
    received = []
    analyze_service.sig_progress.connect(lambda c, t, e: received.append((c, t, e)))
    analyze_service._emit_progress()
    assert received
    assert received[0][0] == 4
    assert received[0][1] == 10


@patch('core.services.AnalyzeService.cv2.imdecode')
@patch('core.services.AnalyzeService.np.fromfile')
def test_process_file_unknown_algorithm_service_returns_error(mock_fromfile, mock_imdecode):
    """Unknown algorithm services should return an explicit error result."""
    mock_fromfile.return_value = np.array([1], dtype=np.uint8)
    mock_imdecode.return_value = np.zeros((20, 20, 3), dtype=np.uint8)

    algorithm = {
        'name': 'ColorRange',
        'type': 'RGB',
        'service': 'MissingService',
        'combine_overlapping_aois': True
    }

    result = AnalyzeService.process_file(
        algorithm=algorithm,
        identifier_color=(100, 150, 200),
        min_area=10,
        max_area=1000,
        aoi_radius=5,
        options={},
        full_path='/tmp/fake.jpg',
        input_dir='/tmp/input',
        output_dir='/tmp/output',
        hist_ref_path=None,
        kmeans_clusters=None,
        thermal=False,
        processing_resolution=1.0
    )

    assert result is not None
    assert result.input_path == '/tmp/fake.jpg'
    assert result.error_message is not None
    assert 'Unknown algorithm service: MissingService' in result.error_message


class _RecordingService:
    """Stands in for an algorithm service and records what it was built with."""

    built = []

    def __init__(self, identifier, min_area, max_area, aoi_radius, combine_aois, options):
        self.record = {'min_area': min_area, 'max_area': max_area, 'scale_factor': 1.0}
        type(self).built.append(self.record)

    def set_scale_factor(self, scale_factor):
        self.record['scale_factor'] = scale_factor

    def process_image(self, img, full_path, input_dir, output_dir):
        from algorithms.AlgorithmService import AnalysisResult
        return AnalysisResult(input_path=full_path)


@pytest.mark.parametrize('resolution, min_area, max_area', [
    (0.25, 10, 10),     # scaling used to truncate both to 0, switching both filters off
    (0.25, 10, 0),      # no maximum stays no maximum
    (0.5, 200, 4000),
    (1.0, 10, 500),
])
@patch('core.services.AnalyzeService.cv2.imdecode')
@patch('core.services.AnalyzeService.np.fromfile')
def test_process_file_keeps_area_limits_at_reduced_resolution(
        mock_fromfile, mock_imdecode, resolution, min_area, max_area):
    """The limits reach the service as entered, in original-image pixels, with
    the scale factor it converts each detection's area by
    (AlgorithmService.area_within_limits). They are not scaled down here."""
    mock_fromfile.return_value = np.array([1], dtype=np.uint8)
    mock_imdecode.return_value = np.zeros((400, 400, 3), dtype=np.uint8)
    _RecordingService.built = []

    with patch.object(AnalyzeService, '_resolve_algorithm_service_class', return_value=_RecordingService):
        result = AnalyzeService.process_file(
            algorithm={'name': 'MRMap', 'type': 'RGB', 'service': 'MRMapService', 'combine_overlapping_aois': True},
            identifier_color=(255, 0, 0),
            min_area=min_area,
            max_area=max_area,
            aoi_radius=5,
            options={},
            full_path='/tmp/fake.jpg',
            input_dir='/tmp/input',
            output_dir='/tmp/output',
            hist_ref_path=None,
            kmeans_clusters=None,
            thermal=False,
            processing_resolution=resolution,
        )

    assert result.error_message is None
    assert _RecordingService.built == [{'min_area': min_area, 'max_area': max_area, 'scale_factor': resolution}]


@patch('core.services.AnalyzeService.cv2.imdecode')
@patch('core.services.AnalyzeService.np.fromfile')
def test_process_file_reports_a_bad_mrmap_option_with_its_name(mock_fromfile, mock_imdecode):
    """An unusable option value fails the image with an error that says
    which option, instead of running with something else in its place."""
    mock_fromfile.return_value = np.array([1], dtype=np.uint8)
    mock_imdecode.return_value = np.zeros((40, 40, 3), dtype=np.uint8)

    result = AnalyzeService.process_file(
        algorithm={'name': 'MRMap', 'type': 'RGB', 'service': 'MRMapService', 'combine_overlapping_aois': True},
        identifier_color=(255, 0, 0),
        min_area=10,
        max_area=0,
        aoi_radius=5,
        options={'colorspace': 'CMYK'},
        full_path='/tmp/fake.jpg',
        input_dir='/tmp/input',
        output_dir='/tmp/output',
        hist_ref_path=None,
        kmeans_clusters=None,
        thermal=False,
        processing_resolution=1.0,
    )

    assert result.input_path == '/tmp/fake.jpg'
    assert "colorspace" in result.error_message
    assert "CMYK" in result.error_message


@patch('core.services.AnalyzeService.cv2.imdecode')
@patch('core.services.AnalyzeService.np.fromfile')
def test_process_file_runs_mrmap_with_only_the_options_given(mock_fromfile, mock_imdecode):
    """What a batch run supplies: a config naming one option, or none."""
    mock_fromfile.return_value = np.array([1], dtype=np.uint8)
    mock_imdecode.return_value = np.zeros((40, 40, 3), dtype=np.uint8)

    for options in ({}, {'threshold': '50'}):
        result = AnalyzeService.process_file(
            algorithm={'name': 'MRMap', 'type': 'RGB', 'service': 'MRMapService', 'combine_overlapping_aois': True},
            identifier_color=(255, 0, 0),
            min_area=10,
            max_area=0,
            aoi_radius=5,
            options=options,
            full_path='/tmp/fake.jpg',
            input_dir='/tmp/input',
            output_dir='/tmp/output',
            hist_ref_path=None,
            kmeans_clusters=None,
            thermal=False,
            processing_resolution=1.0,
        )
        assert result.error_message is None


# ---------------------------------------------------------------------------
# _resolve_algorithm_service_class
# ---------------------------------------------------------------------------

def test_resolve_algorithm_service_class_for_known_algorithm():
    algorithm = {"name": "MRMap", "service": "MRMapService"}
    cls = AnalyzeService._resolve_algorithm_service_class(algorithm)
    assert cls.__name__ == "MRMapService"


def test_resolve_algorithm_service_class_missing_fields():
    with pytest.raises(ValueError, match="missing required fields"):
        AnalyzeService._resolve_algorithm_service_class({"name": "X"})


def test_resolve_algorithm_service_class_unknown_service():
    with pytest.raises(ValueError, match="Unknown algorithm service"):
        AnalyzeService._resolve_algorithm_service_class(
            {"name": "MRMap", "service": "DoesNotExistService"}
        )


def test_resolve_algorithm_service_handles_legacy_typo():
    algorithm = {"name": "AIPersonDetetor", "service": "AIPersonDetectorService"}
    cls = AnalyzeService._resolve_algorithm_service_class(algorithm)
    assert cls.__name__ == "AIPersonDetectorService"


# ---------------------------------------------------------------------------
# process_cancel
# ---------------------------------------------------------------------------

def _write_images(service, count):
    for i in range(count):
        PILImage.new("RGB", (4, 4)).save(os.path.join(service.input, f"img{i}.png"))


def test_cancelled_run_still_reports_done(analyze_service):
    """Regression: a cancel left the run without sig_done, so View Results never
    enabled. Cancelling before work starts must still finish the run."""
    _write_images(analyze_service, 1)
    done = []
    analyze_service.sig_done.connect(lambda *args: done.append(args))

    analyze_service.process_cancel()
    assert analyze_service.cancelled is True
    assert analyze_service._cancel_reader.poll()  # wakes the worker loop

    analyze_service.process_files()
    assert len(done) == 1


def test_cancel_mid_run_stops_at_once_and_closes_the_workers(analyze_service, monkeypatch):
    """A cancel stops taking results immediately - it does not wait for images
    still in progress - and closing the generator is what kills their workers."""
    import core.services.AnalyzeService as analyze_module
    events = []

    def fake_run_in_workers(tasks, *args):
        try:
            for file, _ in tasks:
                events.append("result")
                analyze_service.process_cancel()
                yield file, None
        finally:
            events.append("closed")

    monkeypatch.setattr(analyze_module, "run_in_workers", fake_run_in_workers)
    _write_images(analyze_service, 3)
    done = []
    analyze_service.sig_done.connect(lambda *args: done.append(args))

    analyze_service.process_files()
    assert events == ["result", "closed"]
    assert len(done) == 1


def test_failed_worker_is_recorded_and_run_continues(analyze_service, monkeypatch):
    """A crashed or timed-out worker costs only its own image."""
    import core.services.AnalyzeService as analyze_module

    def fake_run_in_workers(tasks, *args):
        (first, _), (second, _) = tasks
        yield first, TimeoutError("Processing exceeded 300s and was skipped")
        yield second, None

    monkeypatch.setattr(analyze_module, "run_in_workers", fake_run_in_workers)
    _write_images(analyze_service, 2)
    analyze_service._handle_failed_image = MagicMock()

    analyze_service.process_files()
    reasons = [call.args[1] for call in analyze_service._handle_failed_image.call_args_list]
    assert "exceeded" in reasons[0]
    assert len(reasons) == 2  # the run went on to the second image


# ---------------------------------------------------------------------------
# How a pass ended, recorded on the service and in its results file
# ---------------------------------------------------------------------------

def _results_file(service):
    from core.services.XmlService import XmlService
    return XmlService(os.path.join(service.output, "ADIAT_Data.xml"))


def _no_results(tasks, *args):
    """Stand-in for run_in_workers (a generator) that yields no results."""
    yield from ()


def test_finished_run_records_that_it_was_not_cancelled(analyze_service, monkeypatch):
    import core.services.AnalyzeService as analyze_module

    def fake_run_in_workers(tasks, *args):
        for file, _ in tasks:
            yield file, None  # a worker that returned nothing: the image failed

    monkeypatch.setattr(analyze_module, "run_in_workers", fake_run_in_workers)
    _write_images(analyze_service, 3)

    analyze_service.process_files()

    assert analyze_service.was_cancelled is False
    assert analyze_service.failed_images == 3
    assert _results_file(analyze_service).get_run_status() == {
        'cancelled': False, 'images_total': 3, 'images_failed': 3}


def test_cancel_mid_run_is_recorded_in_the_results_file(analyze_service, monkeypatch):
    """A cancelled pass still writes a results file for the images it reached.
    The file must say so: batch mode's resume otherwise takes it for a
    finished folder and never analyzes the rest."""
    import core.services.AnalyzeService as analyze_module

    def fake_run_in_workers(tasks, *args):
        for index, (file, _) in enumerate(tasks):
            if index == 1:
                analyze_service.process_cancel()
            yield file, None

    monkeypatch.setattr(analyze_module, "run_in_workers", fake_run_in_workers)
    _write_images(analyze_service, 3)

    analyze_service.process_files()

    assert analyze_service.was_cancelled is True
    status = _results_file(analyze_service).get_run_status()
    assert status['cancelled'] is True
    assert status['images_total'] == 3


def test_cancel_before_start_is_recorded_as_cancelled(analyze_service):
    _write_images(analyze_service, 2)
    analyze_service.process_cancel()

    analyze_service.process_files()

    assert analyze_service.was_cancelled is True
    assert _results_file(analyze_service).get_run_status()['cancelled'] is True


def test_cancel_after_the_last_image_is_not_a_cancelled_run(analyze_service, monkeypatch):
    """A cancel that lands once every image is done cut nothing short."""
    import core.services.AnalyzeService as analyze_module

    def fake_run_in_workers(tasks, *args):
        for file, _ in tasks:
            yield file, None
        analyze_service.process_cancel()

    monkeypatch.setattr(analyze_module, "run_in_workers", fake_run_in_workers)
    _write_images(analyze_service, 2)

    analyze_service.process_files()

    assert analyze_service.cancelled is True
    assert analyze_service.was_cancelled is False
    assert _results_file(analyze_service).get_run_status()['cancelled'] is False


def test_outcome_counters_reset_between_runs(analyze_service, monkeypatch):
    import core.services.AnalyzeService as analyze_module

    def fake_run_in_workers(tasks, *args):
        for file, _ in tasks:
            yield file, None

    monkeypatch.setattr(analyze_module, "run_in_workers", fake_run_in_workers)
    _write_images(analyze_service, 2)

    analyze_service.process_files()
    analyze_service.process_files()

    assert analyze_service.failed_images == 2


def test_algorithm_error_counts_as_a_failed_image(analyze_service):
    analyze_service.ttl_images = 2
    result = MagicMock()
    result.error_message = "decode failed"
    result.input_path = os.path.join(analyze_service.input, "img0.png")

    analyze_service._process_complete(result)
    analyze_service._handle_failed_image(os.path.join(analyze_service.input, "img1.png"), "timed out")

    assert analyze_service.failed_images == 2


def test_results_file_records_the_settings_needed_to_repeat_the_run(monkeypatch):
    """Processing resolution and the AOI warning limit cannot be recovered
    from the detections, and options equal to 0 or False must be stored as
    themselves, or a later run seeded from this file is a different run."""
    import core.services.AnalyzeService as analyze_module
    monkeypatch.setattr(analyze_module, "run_in_workers", _no_results)

    with tempfile.TemporaryDirectory() as tmpdir:
        input_dir = os.path.join(tmpdir, 'input')
        os.makedirs(input_dir)
        service = AnalyzeService(
            id=1, algorithm={'name': 'ThermalRange', 'type': 'Thermal', 'service': 'ThermalRangeService'},
            input=input_dir, output=os.path.join(tmpdir, 'output'), identifier_color=(0, 255, 0),
            min_area=10, num_processes=2, max_aois=250, aoi_radius=0, histogram_reference_path=None,
            kmeans_clusters=None, options={'minTemp': 0, 'maxTemp': 40, 'colorMap': 'White Hot'}, max_area=0,
            processing_resolution=0.5,
            extra_settings={'batch_input_dir': '/mission/imagery', 'batch_output_dir': '/mission/results'})

        service.process_files()

        settings, _ = _results_file(service).get_settings()
        attributes, options = _results_file(service).get_raw_settings()

    assert settings['processing_resolution'] == 0.5
    assert settings['max_aois'] == 250
    assert settings['batch_input_dir'] == '/mission/imagery'
    assert settings['batch_output_dir'] == '/mission/results'
    assert attributes['max_area'] == "0" and attributes['aoi_radius'] == "0"
    assert options == {'minTemp': "0", 'maxTemp': "40", 'colorMap': "White Hot"}


def test_single_run_results_do_not_claim_to_be_part_of_a_batch(analyze_service, monkeypatch):
    import core.services.AnalyzeService as analyze_module
    monkeypatch.setattr(analyze_module, "run_in_workers", _no_results)

    analyze_service.process_files()

    settings, _ = _results_file(analyze_service).get_settings()
    assert 'batch_input_dir' not in settings
    assert 'batch_output_dir' not in settings


# ---------------------------------------------------------------------------
# Terrain stocked before dispatch for algorithms that read it
# ---------------------------------------------------------------------------

class _FakeAcquisition:
    """Stands in for TerrainAcquisitionService and records what the run asked of it."""

    def __init__(self, events, enabled=True, outcome=None, error=None):
        self.events = events
        self._enabled = enabled
        self._outcome = outcome
        self._error = error
        self.calls = []

    def __call__(self, settings_service=None, logger=None):
        return self

    def enabled(self):
        return self._enabled

    def run(self, images=None, trigger=None, cancel_check=None, **_):
        self.events.append("terrain")
        self.calls.append({'paths': sorted(image['path'] for image in images), 'trigger': trigger,
                           'cancel_check': cancel_check})
        if self._error is not None:
            raise self._error
        return self._outcome


def _run_with_terrain(service, monkeypatch, acquisition, events, image_count=3):
    import importlib
    import core.services.AnalyzeService as analyze_module
    # The terrain package re-exports the class under the module's own name,
    # so attribute-style import would return the class, not the module.
    terrain_module = importlib.import_module("core.services.terrain.TerrainAcquisitionService")

    def fake_run_in_workers(tasks, *args):
        events.append("dispatch")
        for file, _ in tasks:
            yield file, None

    monkeypatch.setattr(analyze_module, "run_in_workers", fake_run_in_workers)
    monkeypatch.setattr(terrain_module, "TerrainAcquisitionService", acquisition)
    _write_images(service, image_count)
    messages = []
    service.sig_msg.connect(messages.append)
    service.process_files()
    return messages


def test_terrain_is_stocked_before_any_image_is_dispatched(analyze_service, monkeypatch):
    """Regression: an algorithm that scales its search by the DEM had early images measured
    without terrain and late ones with it, because the download ran alongside the pass."""
    from core.services.terrain.TerrainAcquisitionService import AcquisitionOutcome, TRIGGER_ANALYSIS
    events = []
    acquisition = _FakeAcquisition(events, outcome=AcquisitionOutcome(tiles_written=4))
    analyze_service.algorithm['reads_terrain'] = True

    messages = _run_with_terrain(analyze_service, monkeypatch, acquisition, events)

    assert events == ["terrain", "dispatch"]
    [call] = acquisition.calls
    assert call['trigger'] == TRIGGER_ANALYSIS
    assert call['paths'] == sorted(os.path.join(analyze_service.input, f"img{i}.png") for i in range(3))
    assert call['cancel_check']() is False
    assert any("4 elevation tile" in message for message in messages)


def test_terrain_is_not_stocked_for_algorithms_that_do_not_read_it(analyze_service, monkeypatch):
    """The main window downloads alongside the pass for these; a second download would race it."""
    events = []
    acquisition = _FakeAcquisition(events)

    _run_with_terrain(analyze_service, monkeypatch, acquisition, events)

    assert events == ["dispatch"]
    assert acquisition.calls == []


def test_terrain_is_not_stocked_when_acquisition_is_disabled(analyze_service, monkeypatch):
    events = []
    acquisition = _FakeAcquisition(events, enabled=False)
    analyze_service.algorithm['reads_terrain'] = True

    messages = _run_with_terrain(analyze_service, monkeypatch, acquisition, events)

    assert events == ["dispatch"]
    assert not any("elevation" in message.lower() for message in messages)


def test_a_failed_terrain_download_does_not_stop_the_run(analyze_service, monkeypatch):
    events = []
    acquisition = _FakeAcquisition(events, error=OSError("tile server unreachable"))
    analyze_service.algorithm['reads_terrain'] = True
    analyze_service.logger = MagicMock()

    _run_with_terrain(analyze_service, monkeypatch, acquisition, events)

    assert events == ["terrain", "dispatch"]
    warning = analyze_service.logger.warning.call_args.args[0]
    assert "tile server unreachable" in warning and analyze_service.input in warning


def test_an_uninformative_terrain_skip_is_not_reported(analyze_service, monkeypatch):
    """Cache already covering the area is the normal case on a rerun; it is not news."""
    from core.services.terrain.TerrainAcquisitionService import AcquisitionOutcome, SKIP_COVERED
    analyze_service.algorithm['reads_terrain'] = True

    events = []
    covered = _FakeAcquisition(events, outcome=AcquisitionOutcome(skipped_reason=SKIP_COVERED))
    messages = _run_with_terrain(analyze_service, monkeypatch, covered, events)
    assert not any("skipped" in message for message in messages)


def test_an_informative_terrain_skip_is_reported(analyze_service, monkeypatch):
    from core.services.terrain.TerrainAcquisitionService import AcquisitionOutcome, SKIP_NO_NETWORK
    analyze_service.algorithm['reads_terrain'] = True

    events = []
    offline = _FakeAcquisition(events, outcome=AcquisitionOutcome(skipped_reason=SKIP_NO_NETWORK))
    messages = _run_with_terrain(analyze_service, monkeypatch, offline, events)
    assert any(SKIP_NO_NETWORK in message for message in messages)


# ---------------------------------------------------------------------------
# _setup_output_dir
# ---------------------------------------------------------------------------

def test_setup_output_dir_creates(analyze_service, tmp_path):
    analyze_service.output = str(tmp_path / "ADIAT_Results")
    analyze_service._setup_output_dir()
    assert os.path.exists(analyze_service.output)


def test_setup_output_dir_clears_existing(analyze_service, tmp_path):
    out = tmp_path / "ADIAT_Results"
    out.mkdir()
    (out / "stale.txt").write_text("stale")
    analyze_service.output = str(out)
    analyze_service._setup_output_dir()
    assert os.path.exists(analyze_service.output)
    assert not (out / "stale.txt").exists()


# ---------------------------------------------------------------------------
# _process_complete
# ---------------------------------------------------------------------------

def test_process_complete_error_path_counts_toward_progress(analyze_service):
    """An errored result emits a message and still advances the completion counter.

    Failed images count toward progress so the reported percentage can reach 100%.
    """
    from algorithms.AlgorithmService import AnalysisResult
    analyze_service.ttl_images = 10
    analyze_service._completed_images = 0

    messages = []
    analyze_service.sig_msg.connect(lambda msg: messages.append(msg))

    result = AnalysisResult(input_path="/input/img.jpg", error_message="bad file")
    analyze_service._process_complete(result)

    assert any("Unable to process" in m for m in messages)
    assert analyze_service._completed_images == 1


def test_process_complete_counts_aois(analyze_service):
    from algorithms.AlgorithmService import AnalysisResult
    analyze_service.ttl_images = 10
    analyze_service._completed_images = 0
    analyze_service._total_aois = 0
    analyze_service.max_aois_limit_exceeded = False

    result = AnalysisResult(
        input_path="/input/img.jpg",
        output_path="/output/img.jpg",
        output_dir="/output",
        areas_of_interest=[{"id": 1}, {"id": 2}],
        base_contour_count=2,
    )
    result.image_width = 100
    result.image_height = 200
    analyze_service._process_complete(result)

    assert analyze_service._completed_images == 1
    assert analyze_service._total_aois == 2
    assert len(analyze_service.images_with_aois) == 1


def test_process_complete_triggers_max_aois_signal(analyze_service):
    from algorithms.AlgorithmService import AnalysisResult
    analyze_service.ttl_images = 10
    analyze_service._completed_images = 0
    analyze_service._total_aois = 0
    analyze_service.max_aois = 5
    analyze_service.max_aois_limit_exceeded = False

    triggered = []
    analyze_service.sig_aois.connect(lambda: triggered.append(True))

    result = AnalysisResult(
        input_path="/input/img.jpg",
        output_path="/output/img.jpg",
        output_dir="/output",
        areas_of_interest=[{"id": i} for i in range(10)],
        base_contour_count=10,
    )
    result.image_width = 100
    result.image_height = 200
    analyze_service._process_complete(result)

    assert triggered == [True]
    assert analyze_service.max_aois_limit_exceeded is True


def test_process_complete_zero_aois(analyze_service):
    from algorithms.AlgorithmService import AnalysisResult
    analyze_service.ttl_images = 10
    analyze_service._completed_images = 0
    analyze_service._total_aois = 0

    messages = []
    analyze_service.sig_msg.connect(lambda msg: messages.append(msg))

    result = AnalysisResult(
        input_path="/input/img.jpg",
        output_path="/output/img.jpg",
        output_dir="/output",
        areas_of_interest=None,
        base_contour_count=None,
    )
    analyze_service._process_complete(result)
    assert any("No areas of interest" in m for m in messages)
    assert analyze_service._completed_images == 1


# ---------------------------------------------------------------------------
# _generate_main_image_thumbnail
# ---------------------------------------------------------------------------

def test_generate_thumbnail_creates_file(tmp_path):
    img = np.random.randint(0, 255, (200, 400, 3), dtype=np.uint8)
    AnalyzeService._generate_main_image_thumbnail(
        img, image_path="/input/test.jpg", output_dir=str(tmp_path), input_root="/input"
    )
    thumbs = list((tmp_path / ".thumbnails").iterdir())
    assert len(thumbs) == 1
    assert thumbs[0].suffix == ".jpg"


def test_generate_thumbnail_handles_grayscale(tmp_path):
    img = np.random.randint(0, 255, (200, 300), dtype=np.uint8)
    AnalyzeService._generate_main_image_thumbnail(
        img, image_path="/input/test.jpg", output_dir=str(tmp_path)
    )


def test_generate_thumbnail_handles_rgba(tmp_path):
    img = np.random.randint(0, 255, (100, 100, 4), dtype=np.uint8)
    AnalyzeService._generate_main_image_thumbnail(
        img, image_path="/input/test.png", output_dir=str(tmp_path)
    )


def test_generate_thumbnail_handles_tall_image(tmp_path):
    img = np.zeros((400, 100, 3), dtype=np.uint8)
    AnalyzeService._generate_main_image_thumbnail(
        img, image_path="/input/test.jpg", output_dir=str(tmp_path)
    )


def test_generate_thumbnail_swallows_exceptions():
    # None image + invalid output dir → should silently return
    AnalyzeService._generate_main_image_thumbnail(
        None, image_path="/input/test.jpg", output_dir="/no/such/path"
    )


# ---------------------------------------------------------------------------
# assign_aoi_numbers
# ---------------------------------------------------------------------------

def test_assign_aoi_numbers_sequential_across_images():
    """AOI numbers run 1..N across images in order, then within each image."""
    images_with_aois = [
        {"path": "a.jpg", "aois": [{"center": (1, 1)}, {"center": (2, 2)}]},
        {"path": "b.jpg", "aois": [{"center": (3, 3)}]},
        {"path": "c.jpg", "aois": [{"center": (4, 4)}, {"center": (5, 5)}]},
    ]
    AnalyzeService.assign_aoi_numbers(images_with_aois)

    numbers = [aoi["number"] for img in images_with_aois for aoi in img["aois"]]
    assert numbers == [1, 2, 3, 4, 5]


def test_assign_aoi_numbers_handles_empty_and_missing_aois():
    """assign_aoi_numbers tolerates empty input and images with no AOIs."""
    AnalyzeService.assign_aoi_numbers([])
    AnalyzeService.assign_aoi_numbers(None)

    images_with_aois = [
        {"path": "a.jpg", "aois": []},
        {"path": "b.jpg", "aois": [{"center": (1, 1)}]},
    ]
    AnalyzeService.assign_aoi_numbers(images_with_aois)
    assert images_with_aois[1]["aois"][0]["number"] == 1


def _analysis_of(tmp_path, recursive):
    """An AnalyzeService over input/ holding a top-level capture, a nested
    sortie folder, and a stale ADIAT_Results folder from an earlier run."""
    input_dir = tmp_path / 'input'
    (input_dir / 'sortie2' / 'DCIM').mkdir(parents=True)
    (input_dir / 'ADIAT_Results' / '.thumbnails').mkdir(parents=True)
    for rel in ('top.jpg', 'sortie2/DCIM/nested.jpg', 'ADIAT_Results/.thumbnails/thumb.jpg'):
        PILImage.new('RGB', (8, 8)).save(str(input_dir / rel))
    service = AnalyzeService(
        id=1, algorithm={'name': 'ColorRange', 'type': 'RGB', 'service': 'ColorRangeService'},
        input=str(input_dir), output=str(tmp_path / 'output'), identifier_color=(0, 0, 0),
        min_area=10, num_processes=1, max_aois=100, aoi_radius=5,
        histogram_reference_path=None, kmeans_clusters=None, options={}, max_area=1000,
        recursive=recursive)
    return service, input_dir


@pytest.mark.parametrize('recursive, expected', [
    (True, ['sortie2/DCIM/nested.jpg', 'top.jpg']),
    (False, ['top.jpg']),
])
def test_process_files_collection_and_recorded_recursion(tmp_path, recursive, expected):
    """The files analyzed, and the 'recursive' setting the viewer reads back
    to list the same captures (it listed only the top level before)."""
    service, input_dir = _analysis_of(tmp_path, recursive)
    queued = []

    def fake_workers(tasks, *args, **kwargs):
        queued.extend(task[0] for task in tasks)
        yield from ()     # a generator, like the real pool: it gets close()d

    with patch('core.services.AnalyzeService.run_in_workers', fake_workers):
        service.process_files()

    rel = sorted(os.path.relpath(p, str(input_dir)).replace(os.sep, '/') for p in queued)
    assert rel == expected, 'ADIAT_Results is never analyzed as flight imagery'

    from core.services.XmlService import XmlService
    settings, _ = XmlService(str(tmp_path / 'output' / 'ADIAT_Results' / 'ADIAT_Data.xml')).get_settings()
    assert settings['recursive'] is recursive


# ---------------------------------------------------------------------------
# Min/Max Area at reduced Processing Resolution
# ---------------------------------------------------------------------------

_HSV_ALGORITHM = {'name': 'HSVColorRange', 'service': 'HSVColorRangeService', 'type': 'RGB',
                  'combine_overlapping_aois': False}
_HSV_OPTIONS = {'hsv_configs': [{'selected_color': (0, 170, 255), 'hsv_ranges': {
    'h': 200 / 360, 's': 1.0, 'v': 1.0, 'h_minus': 0.05, 'h_plus': 0.05,
    's_minus': 0.5, 's_plus': 0.0, 'v_minus': 0.5, 'v_plus': 0.0}}]}
# (x, width, height) of each target-coloured block, all at y=400 on even coordinates
_BLOCKS = {'3x3': (100, 3, 3), '4x4': (200, 4, 4), '6x6': (300, 6, 6), '10x10': (400, 10, 10),
           '40x40': (500, 40, 40), '4x2': (600, 4, 2)}


def _run_hsv(tmp_path, resolution, min_area, max_area):
    """Run process_file on an image of _BLOCKS; returns {block name: reported area}."""
    import cv2
    img = np.full((800, 800, 3), (40, 110, 60), np.uint8)
    for x, w, h in _BLOCKS.values():
        img[400:400 + h, x:x + w] = (255, 170, 0)   # BGR of RGB (0, 170, 255)
    path = str(tmp_path / 'blocks.png')
    cv2.imwrite(path, img)
    out = tmp_path / f'out_{resolution}_{min_area}_{max_area}'
    out.mkdir()
    result = AnalyzeService.process_file(_HSV_ALGORITHM, (0, 255, 0), min_area, max_area, 0, _HSV_OPTIONS,
                                         path, str(tmp_path), str(out), None, None, False, resolution)
    assert result.error_message is None
    found = {}
    for aoi in result.areas_of_interest or []:
        name = min(_BLOCKS, key=lambda n: abs(aoi['center'][0] - _BLOCKS[n][0] - _BLOCKS[n][1] / 2))
        found[name] = aoi['area']
    return found


@pytest.mark.parametrize('resolution', [1.0, 0.5, 0.25, 0.1])
@pytest.mark.parametrize('min_area, max_area', [(10, 0), (10, 200), (20, 50)])
def test_every_aoi_shown_satisfies_min_and_max_area(tmp_path, resolution, min_area, max_area):
    """Reported areas are in image pixels, the units Min/Max Area are entered in."""
    for area in _run_hsv(tmp_path, resolution, min_area, max_area).values():
        assert area >= min_area
        assert not max_area or area <= max_area


def test_object_below_min_area_dropped_at_half_resolution(tmp_path):
    """The 8-pixel bar is 2 analysed pixels at 50%. Min Area 10 used to be
    truncated to 2 there, which kept it (shown as "Area: 2 px")."""
    found = _run_hsv(tmp_path, 0.5, 10, 0)
    assert '4x2' not in found
    assert found['10x10'] == 100


def test_small_max_area_not_turned_off_at_low_resolution(tmp_path):
    """At 10% every detection is at least 100 image pixels. Max Area 50 used
    to be truncated to 0 - no maximum - and let the 1600-pixel block through."""
    assert _run_hsv(tmp_path, 0.1, 10, 50) == {}
    assert _run_hsv(tmp_path, 0.1, 10, 200) == {'10x10': 100}


def test_reported_area_matches_full_resolution(tmp_path):
    full = _run_hsv(tmp_path, 1.0, 10, 0)
    half = _run_hsv(tmp_path, 0.5, 10, 0)
    for name in ('4x4', '6x6', '10x10', '40x40'):
        assert half[name] == full[name]


def _service_at(tmp_path, resolution, min_area, max_area, algorithm_type='RGB'):
    (tmp_path / 'in').mkdir(exist_ok=True)
    return AnalyzeService(1, {'name': 'ColorRange', 'type': algorithm_type, 'service': 'ColorRangeService'},
                          str(tmp_path / 'in'), str(tmp_path / 'out'), (0, 255, 0), min_area, 1, 100, 5,
                          None, None, {}, max_area, processing_resolution=resolution)


@pytest.mark.parametrize('resolution, min_area, max_area, expected', [
    (1.0, 10, 5, []),
    (0.5, 10, 0, []),            # one analysed pixel is 4 image pixels: Min Area 10 works
    (0.25, 17, 0, []),           # above the 16-pixel footprint: works
    (0.25, 1, 0, []),            # removes nothing at any resolution
    (0.25, 10, 0, ['Min Object Area (10 px) removes nothing']),
    (0.25, 16, 0, ['Min Object Area (16 px) removes nothing']),
    (0.1, 10, 50, ['Min Object Area (10 px) removes nothing', 'Max Object Area (50 px) excludes every detection']),
    (0.1, 200, 100, []),
])
def test_area_limit_warnings(tmp_path, resolution, min_area, max_area, expected):
    warnings = _service_at(tmp_path, resolution, min_area, max_area).area_limit_warnings()
    assert len(warnings) == len(expected)
    for warning, phrase in zip(warnings, expected):
        assert phrase in warning
        assert f'{int(round(resolution * 100))}% Processing Resolution' in warning


def test_area_limit_warning_names_the_footprint(tmp_path):
    (warning,) = _service_at(tmp_path, 0.25, 10, 0).area_limit_warnings()
    assert 'covers 16 image pixels' in warning
    assert 'above 16 px' in warning


def test_no_area_limit_warning_for_thermal(tmp_path):
    """Thermal detection runs on native radiometric data at any Processing Resolution."""
    assert _service_at(tmp_path, 0.25, 10, 5, algorithm_type='Thermal').area_limit_warnings() == []


def test_area_limit_warning_reaches_the_run_log(analyze_service):
    analyze_service.processing_resolution, analyze_service.min_area = 0.25, 10
    _write_images(analyze_service, 1)
    messages = []
    analyze_service.sig_msg.connect(messages.append)
    analyze_service.process_cancel()

    analyze_service.process_files()

    assert any('Min Object Area (10 px) removes nothing' in m for m in messages)


# ---------------------------------------------------------------------------
# AOI Radius at reduced Processing Resolution
# ---------------------------------------------------------------------------

def _run_two_blocks(tmp_path, resolution, aoi_radius):
    """Two 20x20 target blocks 40 image pixels apart; returns [(centre, radius)] by x."""
    import cv2
    img = np.full((1000, 1000, 3), (40, 110, 60), np.uint8)
    img[500:520, 300:320] = (255, 170, 0)
    img[500:520, 360:380] = (255, 170, 0)
    path = str(tmp_path / 'two_blocks.png')
    cv2.imwrite(path, img)
    out = tmp_path / f'radius_{resolution}_{aoi_radius}'
    out.mkdir()
    algorithm = dict(_HSV_ALGORITHM, combine_overlapping_aois=True)
    result = AnalyzeService.process_file(algorithm, (0, 255, 0), 10, 0, aoi_radius, _HSV_OPTIONS,
                                         path, str(tmp_path), str(out), None, None, False, resolution)
    assert result.error_message is None
    return sorted(((a['center'], a['radius']) for a in result.areas_of_interest), key=lambda a: a[0][0])


@pytest.mark.parametrize('resolution', [0.5, 0.25, 0.1])
def test_aoi_radius_does_not_merge_more_at_low_resolution(tmp_path, resolution):
    """At 100% the blocks are two AOIs with AOI Radius 5. AOI Radius used to
    be added in analysed pixels, so at 25% and 10% they merged into one."""
    assert len(_run_two_blocks(tmp_path, 1.0, 5)) == 2
    assert len(_run_two_blocks(tmp_path, resolution, 5)) == 2


@pytest.mark.parametrize('aoi_radius', [5, 25])
@pytest.mark.parametrize('resolution', [0.5, 0.25, 0.1])
def test_aoi_circles_match_full_resolution(tmp_path, resolution, aoi_radius):
    """Circles agree with 100% to within one analysed pixel (the outline is
    measured on the coarser grid). They used to grow as 1/resolution: with
    AOI Radius 25 the merged circle was 68 px at 100% and 280 px at 10%."""
    full = _run_two_blocks(tmp_path, 1.0, aoi_radius)
    scaled = _run_two_blocks(tmp_path, resolution, aoi_radius)
    assert len(scaled) == len(full)
    for (_, r_full), (_, r_scaled) in zip(full, scaled):
        assert abs(r_scaled - r_full) <= 1 / resolution


def test_process_files_is_the_worker_threads_slot():
    """MainWindow starts a run with ``thread.started.connect(process_files)``
    after moving the service to that thread; the @Slot() is what registers it
    with the receiver's meta-object. area_limit_warnings returns a list to
    its caller and is not a slot - a merge once moved the decorator onto it.
    """
    meta = AnalyzeService.staticMetaObject
    assert meta.indexOfSlot('process_files()') >= 0
    assert meta.indexOfSlot('area_limit_warnings()') < 0
