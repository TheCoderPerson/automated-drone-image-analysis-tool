"""
Comprehensive tests for AnalyzeService.

Tests the core image analysis orchestration service.
"""

import pytest
import tempfile
import os
import numpy as np
from unittest.mock import patch, MagicMock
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


# ---------------------------------------------------------------------------
# process_file at reduced processing resolution
# ---------------------------------------------------------------------------

class _RecordingService:
    """Stands in for an algorithm service; records what it was built with
    and reports one AOI measured at processing resolution."""

    created = []

    def __init__(self, identifier, min_area, max_area, aoi_radius, combine_aois, options):
        self.min_area, self.max_area, self.aoi_radius = min_area, max_area, aoi_radius
        self.scale_factor = 1.0
        _RecordingService.created.append(self)

    def set_scale_factor(self, scale_factor):
        self.scale_factor = scale_factor

    def process_image(self, img, full_path, input_dir, output_dir):
        from algorithms.AlgorithmService import AnalysisResult
        self.image_shape = img.shape
        aoi = {'center': (50, 40), 'radius': 4 + self.aoi_radius, 'area': 6,
               'contour': [[48, 39], [51, 39], [51, 41], [48, 41]],
               'detected_pixels': [[48, 39], [49, 39], [50, 40], [51, 41], [49, 41], [50, 41]]}
        return AnalysisResult(full_path, None, output_dir, [aoi], 1)

    def transform_aois_to_original_resolution(self, areas_of_interest):
        from algorithms.AlgorithmService import AlgorithmService
        return AlgorithmService.transform_aois_to_original_resolution(self, areas_of_interest)

    def transform_to_original_coords(self, x, y):
        from algorithms.AlgorithmService import AlgorithmService
        return AlgorithmService.transform_to_original_coords(self, x, y)

    def transform_contour_to_original(self, contour):
        from algorithms.AlgorithmService import AlgorithmService
        return AlgorithmService.transform_contour_to_original(self, contour)

    def generate_aoi_cache(self, **kwargs):
        pass


def _process_with_recording_service(processing_resolution, min_area=10, max_area=1000, aoi_radius=15,
                                    image_shape=(300, 400, 3)):
    _RecordingService.created = []
    algorithm = {'name': 'Recording', 'type': 'RGB', 'service': 'RecordingService',
                 'combine_overlapping_aois': True}
    with patch('core.services.AnalyzeService.np.fromfile', return_value=np.array([1], dtype=np.uint8)), \
            patch('core.services.AnalyzeService.cv2.imdecode', return_value=np.zeros(image_shape, dtype=np.uint8)), \
            patch.object(AnalyzeService, '_resolve_algorithm_service_class', return_value=_RecordingService), \
            patch.object(AnalyzeService, '_generate_main_image_thumbnail'):
        result = AnalyzeService.process_file(
            algorithm=algorithm, identifier_color=(100, 150, 200), min_area=min_area, max_area=max_area,
            aoi_radius=aoi_radius, options={}, full_path='/tmp/fake.jpg', input_dir='/tmp/input',
            output_dir='/tmp/output', hist_ref_path=None, kmeans_clusters=None, thermal=False,
            processing_resolution=processing_resolution)
    return result, _RecordingService.created[0]


def test_process_file_full_resolution_passes_settings_through():
    result, service = _process_with_recording_service(1.0)
    assert (service.min_area, service.max_area, service.aoi_radius) == (10, 1000, 15)
    assert service.image_shape == (300, 400, 3)
    aoi = result.areas_of_interest[0]
    assert aoi['area'] == 6 and aoi['radius'] == 19 and aoi['center'] == (50, 40)


def test_process_file_scales_aoi_radius_to_processing_resolution():
    """The radius is in original pixels and is scaled back up with the AOI,
    so the service must be given it at processing scale."""
    result, service = _process_with_recording_service(0.5)
    assert service.image_shape == (150, 200, 3)
    assert service.aoi_radius == 8                      # round(15 * 0.5)
    # (4 + 8) processing px -> 24 original px: the 15 px padding survives
    # the round trip instead of doubling to 30
    assert result.areas_of_interest[0]['radius'] == 24


def test_process_file_reports_area_in_original_pixels():
    result, _ = _process_with_recording_service(0.5)
    aoi = result.areas_of_interest[0]
    assert aoi['area'] == 24                            # 6 processing px * (1 / 0.5)^2
    assert aoi['center'] == (100, 80)
    assert result.image_width == 400 and result.image_height == 300


@pytest.mark.parametrize('resolution, expected', [(0.75, 5), (0.5, 2), (0.33, 1), (0.25, 1), (0.10, 1)])
def test_process_file_scaled_min_area_never_drops_to_zero(resolution, expected):
    _, service = _process_with_recording_service(resolution, min_area=10)
    assert service.min_area == expected


def test_process_file_zero_min_area_stays_zero():
    _, service = _process_with_recording_service(0.25, min_area=0)
    assert service.min_area == 0


def test_process_file_zero_max_area_stays_unlimited():
    _, service = _process_with_recording_service(0.25, max_area=0)
    assert service.max_area == 0


def test_process_file_zero_aoi_radius_stays_zero():
    _, service = _process_with_recording_service(0.5, aoi_radius=0)
    assert service.aoi_radius == 0


def test_process_file_image_too_small_to_scale_keeps_settings():
    """Below 10 px a side the image is processed unscaled, settings and all."""
    result, service = _process_with_recording_service(0.10, image_shape=(60, 80, 3))
    assert service.image_shape == (60, 80, 3)
    assert (service.min_area, service.max_area, service.aoi_radius) == (10, 1000, 15)
    assert result.areas_of_interest[0]['area'] == 6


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

def test_process_cancel_sets_flag_and_terminates_pool(analyze_service):
    analyze_service.pool = MagicMock()
    analyze_service.process_cancel()
    assert analyze_service.cancelled is True
    analyze_service.pool.terminate.assert_called_once()


# ---------------------------------------------------------------------------
# _await_result (cancel responsiveness)
# ---------------------------------------------------------------------------

def test_await_result_returns_worker_value(analyze_service):
    """A ready result is returned straight through."""
    async_result = MagicMock()
    async_result.get.return_value = "payload"
    assert analyze_service._await_result(async_result) == "payload"


def test_await_result_bails_out_immediately_when_already_cancelled(analyze_service):
    """If cancel is already requested, the wait aborts without blocking on get().

    Reproduces the regression where a terminated pool leaves the in-flight
    AsyncResult permanently unset: the cancel flag must be honoured before
    ever waiting on get(), so the run cannot stall for PROCESS_TIMEOUT_SECONDS.
    """
    from core.services.AnalyzeService import _AnalysisCancelled

    async_result = MagicMock()
    analyze_service.cancelled = True
    with pytest.raises(_AnalysisCancelled):
        analyze_service._await_result(async_result)
    async_result.get.assert_not_called()


def test_await_result_detects_cancel_mid_wait(analyze_service):
    """A cancel that arrives while polling stops the wait promptly.

    Simulates a terminated-pool in-flight result whose get() only ever times
    out; once cancellation is flagged mid-wait, _await_result must raise
    instead of looping until the real per-image deadline.
    """
    from multiprocessing import TimeoutError as MPTimeoutError
    from core.services.AnalyzeService import _AnalysisCancelled

    async_result = MagicMock()

    def timeout_then_flag(*args, **kwargs):
        # Model the worker being killed by pool.terminate(): the result never
        # arrives, and the cancel flag flips between poll slices.
        analyze_service.cancelled = True
        raise MPTimeoutError()

    async_result.get.side_effect = timeout_then_flag
    with pytest.raises(_AnalysisCancelled):
        analyze_service._await_result(async_result)


def test_await_result_enforces_per_image_timeout(analyze_service, monkeypatch):
    """A wedged worker (no cancel) still hits the real per-image timeout."""
    import core.services.AnalyzeService as analyze_module
    from multiprocessing import TimeoutError as MPTimeoutError

    # Force the deadline into the past so the wedged-worker path is reached
    # without waiting the real PROCESS_TIMEOUT_SECONDS.
    monkeypatch.setattr(analyze_module, "PROCESS_TIMEOUT_SECONDS", -1)

    async_result = MagicMock()
    async_result.get.side_effect = MPTimeoutError()
    with pytest.raises(MPTimeoutError):
        analyze_service._await_result(async_result)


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
