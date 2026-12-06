"""End-to-end tests for RectilinearShapeService.process_image on synthetic frames.

Frames are built with numpy/cv2 from a fixed seed: a filled rectangle of
known physical size on Gaussian or fractal-noise ground. GSD is supplied by
stubbing the service's lookup, so 1 cm/px makes a 60 x 40 cm suitcase a
60 x 40 px rectangle.
"""

import math
import os
from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest

from algorithms.AlgorithmService import AnalysisResult
from algorithms.images.RectilinearShape.services.RectilinearPresets import DEFAULT_OPTIONS, normalize_options
from algorithms.images.RectilinearShape.services.RectilinearShapeService import RectilinearShapeService
from core.services.XmlService import XmlService

FRAME = 300
CENTRE = FRAME / 2


def _gaussian_ground(rng, size=FRAME, sigma=8.0):
    return rng.normal(110, sigma, (size, size)).astype(np.float32)


def _fractal_ground(rng, size=FRAME, amplitude=12.0):
    """Octave-summed noise: large soft blotches like mixed vegetation."""
    ground = np.zeros((size, size), np.float32)
    for octave in range(1, 7):
        cells = 2 ** octave
        layer = rng.normal(0, 1, (cells, cells)).astype(np.float32)
        ground += cv2.resize(layer, (size, size), interpolation=cv2.INTER_CUBIC) * amplitude / octave
    return ground + 110 + rng.normal(0, 3, (size, size)).astype(np.float32)


def _with_rectangle(ground, cx, cy, length, width, angle, value):
    """Blend a slightly blurred filled rectangle into ``ground``."""
    corners = cv2.boxPoints(((cx, cy), (length, width), angle))
    mask = np.zeros(ground.shape, np.uint8)
    cv2.fillPoly(mask, [np.rint(corners * 8).astype(np.int32)], 255, shift=3)
    alpha = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (0, 0), 0.8)
    return ground * (1.0 - alpha) + value * alpha


def _bgr(gray):
    return cv2.cvtColor(np.clip(gray, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)


def _service(gsd_cm=1.0, min_area=10, max_area=0, **options):
    service = RectilinearShapeService((255, 0, 0), min_area, max_area, 0, False, options)
    service._resolve_gsd_cm = lambda img, path: (gsd_cm, None)
    return service


def _run(service, img, tmp_path):
    return service.process_image(img, str(tmp_path / 'frame.jpg'), str(tmp_path), str(tmp_path / 'out'))


def _hit(aois, cx, cy, radius):
    return any(math.hypot(a['center'][0] - cx, a['center'][1] - cy) <= radius for a in aois or [])


# --- positives ----------------------------------------------------------------

@pytest.mark.parametrize('ground, contrast, min_hits', [
    ('gaussian', 40, 36),
    ('gaussian', 20, 35),
    ('fractal', 40, 34),
    ('fractal', 25, 28),
])
def test_rectangles_are_found_at_every_rotation(tmp_path, ground, contrast, min_hits):
    """A 60 x 40 cm target at 0-175 degrees in 5 degree steps.

    A hit is an AOI centred within a quarter of the short side of the truth.
    Low contrast on blotchy ground is genuinely ambiguous - the target's
    edge vanishes wherever a blotch matches it - so that case asserts a rate.
    """
    rng = np.random.default_rng(1)
    service = _service()
    hits = 0
    for angle in range(0, 180, 5):
        base = _gaussian_ground(rng) if ground == 'gaussian' else _fractal_ground(rng)
        img = _bgr(_with_rectangle(base, CENTRE, CENTRE, 60, 40, angle, 110 + contrast))
        result = _run(service, img, tmp_path)
        assert result.error_message is None
        hits += _hit(result.areas_of_interest, CENTRE, CENTRE, 0.25 * 40)
    assert hits >= min_hits


def test_aois_carry_a_shape_confidence(tmp_path):
    img = _bgr(_with_rectangle(_gaussian_ground(np.random.default_rng(2)), CENTRE, CENTRE, 60, 40, 25, 160))
    result = _run(_service(), img, tmp_path)
    assert isinstance(result, AnalysisResult)
    assert result.areas_of_interest
    for aoi in result.areas_of_interest:
        assert aoi['score_type'] == 'shape'
        assert isinstance(aoi['confidence'], float)
        assert 0.0 <= aoi['confidence'] <= 100.0
        assert isinstance(aoi['center'][0], int)
    assert result.output_path is not None


@pytest.mark.parametrize('length_cm, width_cm, gsd, options', [
    (40, 25, 1.0, {}),                       # carry-on standing upright
    (75, 48, 1.5, {}),                       # checked bag lying flat
    (215, 145, 2.5, {'target_preset': 'tent_small', 'long_side_cm_min': 200, 'long_side_cm_max': 230,
                     'short_side_cm_min': 130, 'short_side_cm_max': 160}),
])
def test_targets_are_found_across_presets_and_scales(tmp_path, length_cm, width_cm, gsd, options):
    rng = np.random.default_rng(3)
    img = _bgr(_with_rectangle(_gaussian_ground(rng, 400), 200, 200, length_cm / gsd, width_cm / gsd, 35, 150))
    result = _run(_service(gsd, **options), img, tmp_path)
    assert _hit(result.areas_of_interest, 200, 200, 0.25 * width_cm / gsd)


@pytest.mark.parametrize('length_cm, width_cm', [(160, 110), (20, 12)])
def test_rectangles_of_the_wrong_physical_size_are_ignored(tmp_path, length_cm, width_cm):
    rng = np.random.default_rng(4)
    img = _bgr(_with_rectangle(_gaussian_ground(rng, 400), 200, 200, length_cm, width_cm, 20, 150))
    assert not _run(_service(), img, tmp_path).areas_of_interest


def test_a_shape_larger_than_the_batch_max_area_is_still_emitted(tmp_path):
    """The preset governs size; the guide's batch area limits are diagnostic only."""
    img = _bgr(_with_rectangle(_gaussian_ground(np.random.default_rng(5)), CENTRE, CENTRE, 60, 40, 10, 160))
    service = _service(min_area=10, max_area=100)
    service.logger = MagicMock()
    result = _run(service, img, tmp_path)
    assert _hit(result.areas_of_interest, CENTRE, CENTRE, 10)
    assert any('batch area limits' in str(c) for c in service.logger.info.call_args_list)


# --- negatives ----------------------------------------------------------------

def _regular_polygons(rng):
    """Triangles, pentagons and hexagons - straight edges, but no right angles."""
    ground = _gaussian_ground(rng)
    for cx, cy in ((80, 80), (220, 80), (80, 220), (220, 220)):
        sides = int(rng.choice([3, 5, 6]))
        radius = rng.uniform(25, 40)
        angles = rng.uniform(0, 2 * np.pi) + np.arange(sides) * 2 * np.pi / sides
        points = np.stack([cx + radius * np.cos(angles), cy + radius * np.sin(angles)], 1).astype(np.int32)
        cv2.fillPoly(ground, [points], float(rng.uniform(140, 180)))
    return _bgr(cv2.GaussianBlur(ground, (0, 0), 0.8))


def _trail(rng):
    ground = _gaussian_ground(rng)
    angle = math.radians(rng.uniform(0, 180))
    dx, dy = 400 * math.cos(angle), 400 * math.sin(angle)
    cv2.line(ground, (int(CENTRE - dx), int(CENTRE - dy)), (int(CENTRE + dx), int(CENTRE + dy)), 150, 8)
    return _bgr(cv2.GaussianBlur(ground, (0, 0), 0.8))


def _jpeg_blocking(rng):
    yy, xx = np.mgrid[0:FRAME, 0:FRAME]
    smooth = 110 + 30 * np.sin(xx / 40.0 + rng.uniform(0, 3)) * np.cos(yy / 55.0)
    ok, encoded = cv2.imencode('.jpg', _bgr(smooth), [cv2.IMWRITE_JPEG_QUALITY, 30])
    assert ok
    return cv2.imdecode(encoded, cv2.IMREAD_COLOR)


def _block_pattern(rng):
    """Constant 8 x 8 blocks: the axis-aligned, balanced edges JPEG leaves in flat areas."""
    blocks = rng.normal(0, 4, (FRAME // 8 + 1, FRAME // 8 + 1)).astype(np.float32)
    return _bgr(110 + np.kron(blocks, np.ones((8, 8), np.float32))[:FRAME, :FRAME])


@pytest.mark.parametrize('make', [
    lambda rng: _bgr(_gaussian_ground(rng)),
    lambda rng: _bgr(_fractal_ground(rng, amplitude=25)),
    _trail,
    _regular_polygons,
    _jpeg_blocking,
    _block_pattern,
], ids=['gaussian_noise', 'fractal_noise', 'trail', 'regular_polygons', 'jpeg_blocking', 'block_pattern'])
def test_negatives_produce_no_aois(tmp_path, make):
    service = _service()
    for seed in range(3):
        result = _run(service, make(np.random.default_rng(seed)), tmp_path)
        assert result.error_message is None
        assert not result.areas_of_interest, f"seed {seed}: {result.areas_of_interest}"


# --- options ------------------------------------------------------------------

def _several_targets(rng):
    ground = _gaussian_ground(rng, 500)
    for k, (cx, cy) in enumerate(((100, 100), (250, 100), (400, 100), (100, 300), (300, 330))):
        ground = _with_rectangle(ground, cx, cy, 60, 40, 15 * k, 120 + 15 * k)
    return _bgr(ground)


def test_the_top_n_cap_keeps_the_strongest(tmp_path):
    img = _several_targets(np.random.default_rng(6))
    everything = _run(_service(), img, tmp_path).areas_of_interest
    capped = _run(_service(max_detections_per_image=2), img, tmp_path).areas_of_interest
    assert len(everything) > 2
    assert len(capped) == 2
    best_two = sorted((a['confidence'] for a in everything), reverse=True)[:2]
    assert sorted((a['confidence'] for a in capped), reverse=True) == best_two


def test_min_confidence_is_honoured(tmp_path):
    img = _several_targets(np.random.default_rng(6))
    result = _run(_service(min_confidence=40.0), img, tmp_path)
    assert all(a['confidence'] >= 40.0 for a in result.areas_of_interest)
    assert not _run(_service(min_confidence=100.0), img, tmp_path).areas_of_interest


def test_boxiness_can_be_switched_off(tmp_path):
    img = _bgr(_with_rectangle(_gaussian_ground(np.random.default_rng(7)), CENTRE, CENTRE, 60, 40, 40, 160))
    assert _hit(_run(_service(use_boxiness=False), img, tmp_path).areas_of_interest, CENTRE, CENTRE, 10)


def test_missing_option_keys_take_defaults():
    service = RectilinearShapeService((255, 0, 0), 10, 0, 0, False, {'min_confidence': '35.0'})
    assert service.settings == dict(normalize_options({}), min_confidence=35.0)


@pytest.mark.parametrize('frame', [
    np.zeros((120, 120), np.uint8),
    np.zeros((120, 120, 4), np.uint8),
    np.zeros((120, 120, 3), np.uint16),
], ids=['gray', 'bgra', 'sixteen_bit'])
def test_unusual_decodes_are_accepted(tmp_path, frame):
    result = _run(_service(), frame, tmp_path)
    assert result.error_message is None


# --- GSD and the resolution floor ---------------------------------------------

def test_below_the_resolution_floor_the_image_is_an_error_not_an_empty_image(tmp_path):
    """20 cm at 2 cm/px is 10 px, under the default 12 px floor.

    Regression: the image used to come back as a clean result, which the
    run reports as "No areas of interest identified" - an image nobody
    searched shown as an image with nothing in it.
    """
    img = _bgr(_with_rectangle(_gaussian_ground(np.random.default_rng(8)), CENTRE, CENTRE, 30, 20, 0, 160))
    service = _service(gsd_cm=2.0)
    result = _run(service, img, tmp_path)
    assert result.error_message
    assert not result.areas_of_interest
    assert 'not searched' in result.error_message
    assert '10.0 px' in result.error_message
    assert 'under the 12 px' in result.error_message
    # At full resolution there is no processing resolution left to raise.
    assert 'fly lower' in result.error_message


def test_the_floor_message_names_the_processing_resolution_that_would_work(tmp_path):
    """At 50% a 20 cm side at 1 cm/px processed is 10 px; 60% would give 12 px."""
    service = _service(gsd_cm=2.0)
    service.set_scale_factor(0.5)
    result = _run(service, np.zeros((200, 200, 3), np.uint8), tmp_path)
    assert 'Raise the processing resolution to at least 60%' in result.error_message


def test_no_gsd_and_no_fallback_is_an_error_result_not_an_exception(tmp_path):
    """The file does not exist, so the real metadata lookup finds nothing."""
    service = RectilinearShapeService((255, 0, 0), 10, 0, 0, False, {})
    result = service.process_image(np.zeros((100, 100, 3), np.uint8), str(tmp_path / 'missing.jpg'),
                                   str(tmp_path), str(tmp_path))
    assert result.error_message
    assert 'missing.jpg' in result.error_message
    assert 'RectilinearShape' in result.error_message


def test_the_fallback_gsd_is_used_and_scaled_to_processing_resolution(tmp_path):
    """Fallback is a full-resolution figure: 0.5 cm/px native at 50% is 1 cm/px processed."""
    img = _bgr(_with_rectangle(_gaussian_ground(np.random.default_rng(9)), CENTRE, CENTRE, 60, 40, 30, 160))
    service = RectilinearShapeService((255, 0, 0), 10, 0, 0, False, {'fallback_gsd_cm': 0.5})
    service.set_scale_factor(0.5)
    gsd, gsd_service = service._resolve_gsd_cm(img, str(tmp_path / 'missing.jpg'))
    assert gsd == pytest.approx(1.0)
    assert gsd_service is None
    result = service.process_image(img, str(tmp_path / 'missing.jpg'), str(tmp_path), str(tmp_path))
    assert _hit(result.areas_of_interest, CENTRE, CENTRE, 10)


class _FakeImageService:
    """Stands in for ImageService; records how the GSD was asked for."""

    calls = []
    altitude = 60.0

    def __init__(self, path, defer_load=False):
        self.path = path
        self.defer_load = defer_load

    def get_gsd_service(self, **kwargs):
        _FakeImageService.calls.append((self.defer_load, kwargs))
        gsd_service = MagicMock()
        gsd_service.compute_average_gsd.return_value = 0.5
        gsd_service.image = (800, 600)
        gsd_service.title_angle = 0.0
        gsd_service.altitude = _FakeImageService.altitude
        return gsd_service


@pytest.fixture
def fake_image_service(monkeypatch):
    monkeypatch.setattr('core.services.image.ImageService.ImageService', _FakeImageService)
    _FakeImageService.calls = []
    _FakeImageService.altitude = 60.0
    return _FakeImageService


def _with_terrain_setting(monkeypatch, enabled):
    monkeypatch.setattr(
        'core.services.SettingsService.SettingsService.get_bool_setting',
        lambda self, name, default=False: enabled if name == 'UseTerrainElevation' else default,
    )


def test_metadata_gsd_is_cache_only_and_rescaled_to_the_processed_frame(fake_image_service, monkeypatch):
    """0.5 cm per EXIF pixel on an 800 px frame processed at 400 px is 1 cm/px."""
    _with_terrain_setting(monkeypatch, True)
    service = RectilinearShapeService((255, 0, 0), 10, 0, 0, False, {})
    service.set_scale_factor(0.5)
    gsd, _ = service._resolve_gsd_cm(np.zeros((300, 400, 3), np.uint8), 'frame.jpg')
    assert gsd == pytest.approx(1.0)
    defer_load, kwargs = fake_image_service.calls[0]
    assert defer_load is True
    assert kwargs['offline_only'] is True
    assert kwargs['use_terrain'] is True
    assert kwargs['frame_size'] == (800, 600)


def test_terrain_is_not_used_when_the_operator_turned_it_off(fake_image_service, monkeypatch):
    """Regression: the UseTerrainElevation preference was ignored."""
    _with_terrain_setting(monkeypatch, False)
    service = RectilinearShapeService((255, 0, 0), 10, 0, 0, False, {})
    service._resolve_gsd_cm(np.zeros((300, 400, 3), np.uint8), 'frame.jpg')
    assert fake_image_service.calls[0][1]['use_terrain'] is False


@pytest.mark.parametrize('altitude', [-60.0, 0.0])
def test_a_camera_at_or_below_its_takeoff_point_has_no_metadata_gsd(fake_image_service, tmp_path, altitude):
    """Regression: -60 m relative altitude gave the same GSD as +60 m."""
    fake_image_service.altitude = altitude
    service = RectilinearShapeService((255, 0, 0), 10, 0, 0, False, {})
    result = service.process_image(np.zeros((300, 400, 3), np.uint8), str(tmp_path / 'frame.jpg'),
                                   str(tmp_path), str(tmp_path))
    assert result.error_message
    assert 'relative to takeoff' in result.error_message


def test_a_camera_below_its_takeoff_point_uses_the_fallback_when_one_is_set(fake_image_service):
    fake_image_service.altitude = -60.0
    service = RectilinearShapeService((255, 0, 0), 10, 0, 0, False, {'fallback_gsd_cm': 1.5})
    gsd, gsd_service = service._resolve_gsd_cm(np.zeros((300, 400, 3), np.uint8), 'frame.jpg')
    assert gsd == pytest.approx(1.5)
    assert gsd_service is None


# --- tilted cameras --------------------------------------------------------------

# A wide camera pitched 30 degrees from nadir, low enough that a 1200 x 900
# frame spans about 1.4 cm/px at the top to 0.8 at the bottom.
_TILT_FRAME = (1200, 900)


def _tilted_gsd_service(tilt=30.0, altitude=7.4):
    from core.services.GSDService import GSDService
    return GSDService(focal_length=12.29, image_size=_TILT_FRAME, altitude=altitude, tilt_angle=tilt,
                      sensor=(17.3, 13.0))


def _tilted_service(gsd_service, **options):
    service = RectilinearShapeService((255, 0, 0), 10, 0, 0, False, dict(options, max_detections_per_image=50))
    service._resolve_gsd_cm = lambda img, path: (gsd_service.compute_average_gsd(), gsd_service)
    return service


def test_the_size_tolerance_is_no_longer_widened_on_a_tilted_frame():
    """Regression: at 30 degrees the 20% tolerance became over 100%, which gated nothing."""
    service = _tilted_service(_tilted_gsd_service())
    assert service.settings['size_tolerance'] == 0.2
    assert not hasattr(service, '_effective_tolerance')


def test_a_tilted_frame_is_measured_with_the_scale_where_each_target_lies(tmp_path):
    """The same 60 x 40 cm footprint near the top and near the bottom of a 30-degree frame."""
    from algorithms.images.RectilinearShape.services.GroundScale import GroundScale
    gsd_service = _tilted_gsd_service()
    scale = GroundScale.from_camera(gsd_service.focal_length, gsd_service.pel_size, gsd_service.altitude, 30.0,
                                    gsd_service.principalPoint)
    rng = np.random.default_rng(21)
    ground = _gaussian_ground(rng, size=_TILT_FRAME[0])[:_TILT_FRAME[1]]
    rows = (180.0, 720.0)
    for row in rows:
        across, along = scale.row_gsd_cm([row])
        ground = _with_rectangle(ground, 600, row, 60.0 / across[0], 40.0 / along[0], 0, 165)
    result = _run(_tilted_service(gsd_service), _bgr(ground), tmp_path)
    assert result.error_message is None
    for row in rows:
        assert _hit(result.areas_of_interest, 600, row, 10), (row, result.areas_of_interest)


def test_only_the_rows_where_the_target_resolves_are_searched():
    """Far rows of a tilted frame fall under the pixel floor first; the rest is still searched."""
    service = _tilted_service(_tilted_gsd_service(), min_short_side_px=24)
    gsd_service = _tilted_gsd_service()
    scale = service._ground_scale(gsd_service.compute_average_gsd(), gsd_service, (900, 1200, 3), 'frame.jpg')
    plan, problem = service._search_plan(scale, 900, 'frame.jpg')
    assert problem is None
    assert plan.row_ok is not None
    assert not plan.row_ok[0] and plan.row_ok[-1]
    assert plan.short_min_px >= 24


def test_a_tilted_frame_where_no_row_resolves_is_an_error():
    service = _tilted_service(_tilted_gsd_service(), min_short_side_px=80)
    gsd_service = _tilted_gsd_service()
    scale = service._ground_scale(gsd_service.compute_average_gsd(), gsd_service, (900, 1200, 3), 'frame.jpg')
    plan, problem = service._search_plan(scale, 900, 'frame.jpg')
    assert plan is None
    assert 'even at the nearest edge of the frame' in problem


def test_a_nadir_frame_keeps_one_gsd():
    gsd_service = _tilted_gsd_service(tilt=0.0)
    service = _tilted_service(gsd_service)
    scale = service._ground_scale(1.0, gsd_service, (900, 1200, 3), 'frame.jpg')
    assert scale.is_uniform
    assert scale.vector_cm(0, 0, 1, 0) == pytest.approx(1.0)


# --- outputs ------------------------------------------------------------------

def test_the_debug_overlay_is_written_only_when_enabled(tmp_path):
    img = _bgr(_with_rectangle(_gaussian_ground(np.random.default_rng(10)), CENTRE, CENTRE, 60, 40, 30, 160))
    debug_file = tmp_path / 'out' / 'rectilinear_debug' / 'frame_debug.jpg'
    _run(_service(), img, tmp_path)
    assert not debug_file.exists()
    _run(_service(debug_output=True), img, tmp_path)
    assert debug_file.exists()
    assert cv2.imread(str(debug_file)).shape == img.shape


def test_aois_and_options_survive_an_adiat_data_round_trip(tmp_path):
    """Only keys the XML writer already persists are emitted, and options read back typed."""
    img = _bgr(_with_rectangle(_gaussian_ground(np.random.default_rng(11)), CENTRE, CENTRE, 60, 40, 30, 160))
    options = dict(DEFAULT_OPTIONS, use_boxiness=False, fallback_gsd_cm=None, min_confidence=40.0)
    result = _run(_service(**options), img, tmp_path)
    assert result.areas_of_interest

    writer = XmlService()
    writer.add_settings_to_xml(algorithm='RectilinearShape', options=options)
    writer.add_image_to_xml({'path': str(tmp_path / 'frame.jpg'), 'aois': result.areas_of_interest})
    xml_path = str(tmp_path / 'ADIAT_Data.xml')
    writer.save_xml_file(xml_path)

    reader = XmlService(xml_path)
    settings, _ = reader.get_settings()
    assert normalize_options(settings['options']) == normalize_options(options)
    images = reader.get_images()
    loaded = images[0]['areas_of_interest']
    assert [a['confidence'] for a in loaded] == [a['confidence'] for a in result.areas_of_interest]
    assert {a['score_type'] for a in loaded} == {'shape'}


def test_a_target_cut_by_the_frame_edge_stays_inside_the_frame(tmp_path):
    """Two sides visible at the image edge: a corner hypothesis, but no out-of-frame pixels."""
    img = _bgr(_with_rectangle(_gaussian_ground(np.random.default_rng(13)), 12, CENTRE, 60, 40, 0, 170))
    result = _run(_service(), img, tmp_path)
    assert result.areas_of_interest
    for aoi in result.areas_of_interest:
        for x, y in aoi['contour'] + aoi['detected_pixels']:
            assert 0 <= x < FRAME and 0 <= y < FRAME


def test_contours_are_clipped_to_the_frame():
    from algorithms.Shared.services.RectilinearGeometry import RotRect
    contour = RectilinearShapeService._contour_in_frame(RotRect(5, 50, 60, 40, 0), (100, 120, 3))
    xs, ys = contour[:, 0, 0], contour[:, 0, 1]
    assert xs.min() == 0 and xs.max() == 35
    assert ys.min() == 30 and ys.max() == 70


def test_no_detections_store_no_mask(tmp_path):
    result = _run(_service(), _bgr(_gaussian_ground(np.random.default_rng(12))), tmp_path)
    assert result.output_path is None
    assert not os.path.exists(tmp_path / 'out' / 'frame.tif')


# --- false rectangles ---------------------------------------------------------------

def _curving_strip(rng, width_px, wobble, size=FRAME):
    """A trail, log or hose of plausible width: two parallel edges, no ends in view."""
    ground = _gaussian_ground(rng, size)
    t = np.linspace(-size, size, 400)
    angle = math.radians(rng.uniform(0, 180))
    offset = wobble * np.sin(t / 90.0)
    xs = size / 2 + t * math.cos(angle) - offset * math.sin(angle)
    ys = size / 2 + t * math.sin(angle) + offset * math.cos(angle)
    mask = np.zeros(ground.shape, np.uint8)
    cv2.polylines(mask, [np.stack([xs, ys], 1).astype(np.int32).reshape(-1, 1, 2)], False, 255, width_px, cv2.LINE_AA)
    alpha = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (0, 0), 0.8)
    return _bgr(ground * (1 - alpha) + 160 * alpha)


@pytest.mark.parametrize('width_px, wobble', [(25, 15.0), (30, 15.0), (40, 6.0), (50, 15.0)])
def test_a_strip_of_target_width_is_not_a_rectangle(tmp_path, width_px, wobble):
    """Regression: edge support pooled over the outline let two parallel edges pass."""
    service = _service()
    for seed in range(3):
        result = _run(service, _curving_strip(np.random.default_rng(100 + seed), width_px, wobble), tmp_path)
        assert not result.areas_of_interest, f"seed {seed}: {result.areas_of_interest}"


@pytest.mark.parametrize('length_cm, width_cm', [(130, 85), (200, 130)])
def test_the_corners_of_an_oversized_rectangle_are_not_targets(tmp_path, length_cm, width_cm):
    """Regression: two sides meeting at a corner of something too large scored like a target."""
    service = _service()
    for seed in range(3):
        rng = np.random.default_rng(seed)
        img = _bgr(_with_rectangle(_gaussian_ground(rng, 500), 250, 250, length_cm, width_cm, rng.uniform(0, 180), 165))
        assert not _run(service, img, tmp_path).areas_of_interest


def test_a_target_with_one_side_hidden_is_still_found(tmp_path):
    """Three sides is what an occluded target offers, and must remain enough."""
    rng = np.random.default_rng(31)
    img = _with_rectangle(_gaussian_ground(rng), CENTRE, CENTRE, 60, 40, 0, 165)
    # Ground-coloured cover over the bottom long side.
    img[int(CENTRE + 12):int(CENTRE + 30), 100:200] = _gaussian_ground(rng)[int(CENTRE + 12):int(CENTRE + 30), 100:200]
    assert _hit(_run(_service(), _bgr(img), tmp_path).areas_of_interest, CENTRE, CENTRE, 16)


@pytest.mark.parametrize('seed', range(4))
def test_a_two_tone_object_is_one_detection(tmp_path, seed):
    """Regression: a 78 x 54 case with a 36 x 21 panel produced six AOIs."""
    rng = np.random.default_rng(seed)
    angle = rng.uniform(0, 180)
    img = _with_rectangle(_gaussian_ground(rng), CENTRE, CENTRE, 78, 54, angle, 165)
    img = _with_rectangle(img, CENTRE, CENTRE, 36, 21, angle, 90)
    aois = _run(_service(), _bgr(img), tmp_path).areas_of_interest
    assert len(aois) == 1
    assert aois[0]['area'] > 0.8 * 78 * 54


def test_neighbouring_targets_are_both_kept(tmp_path):
    img = _with_rectangle(_gaussian_ground(np.random.default_rng(3), 400), 150, 200, 60, 40, 20, 165)
    img = _with_rectangle(img, 250, 200, 60, 40, 100, 60)
    aois = _run(_service(), _bgr(img), tmp_path).areas_of_interest
    assert _hit(aois, 150, 200, 10) and _hit(aois, 250, 200, 10)


# --- color edges ---------------------------------------------------------------------

def _lab_to_bgr(lightness, a, b):
    return cv2.cvtColor(np.uint8([[[lightness, a, b]]]), cv2.COLOR_LAB2BGR)[0, 0].astype(np.float32)


def _isoluminant_frame(rng, angle):
    """A red pack on green grass of the same lightness: no brightness edge at all."""
    ground = np.ones((FRAME, FRAME, 3), np.float32) * _lab_to_bgr(140, 105, 150)
    ground += rng.normal(0, 5, (FRAME, FRAME, 1)).astype(np.float32)
    corners = cv2.boxPoints(((CENTRE, CENTRE), (60, 40), angle))
    mask = np.zeros((FRAME, FRAME), np.uint8)
    cv2.fillPoly(mask, [np.rint(corners * 8).astype(np.int32)], 255, shift=3)
    alpha = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (0, 0), 0.8)[..., None]
    target = _lab_to_bgr(140, 190, 160)
    return np.clip(ground * (1 - alpha) + target * alpha, 0, 255).astype(np.uint8)


def test_a_target_that_differs_only_in_color_is_found(tmp_path):
    """Regression: edges came from lightness alone, so this target was invisible."""
    for seed in range(4):
        rng = np.random.default_rng(seed)
        img = _isoluminant_frame(rng, rng.uniform(0, 180))
        assert _hit(_run(_service(), img, tmp_path).areas_of_interest, CENTRE, CENTRE, 10), seed


def test_color_edges_can_be_switched_off(tmp_path):
    img = _isoluminant_frame(np.random.default_rng(0), 30)
    assert _hit(_run(_service(), img, tmp_path).areas_of_interest, CENTRE, CENTRE, 10)
    assert not _run(_service(use_color_edges=False), img, tmp_path).areas_of_interest


# --- the boxiness fallback -----------------------------------------------------------

def _soft_target(rng, angle, blur=2.0, contrast=20):
    ground = _gaussian_ground(rng)
    corners = cv2.boxPoints(((CENTRE, CENTRE), (60, 40), angle))
    mask = np.zeros(ground.shape, np.uint8)
    cv2.fillPoly(mask, [np.rint(corners * 8).astype(np.int32)], 255, shift=3)
    alpha = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (0, 0), blur)
    return _bgr(ground * (1 - alpha) + (110 + contrast) * alpha)


def _soft_hits(tmp_path, **options):
    service = _service(**options)
    rng = np.random.default_rng(1)
    return sum(_hit(_run(service, _soft_target(rng, angle), tmp_path).areas_of_interest, CENTRE, CENTRE, 10)
               for angle in range(0, 180, 15))


def test_the_fallback_finds_soft_edged_targets_the_line_stage_misses(tmp_path):
    """Regression: the fallback produced hundreds of hypotheses and changed no outcome."""
    with_fallback = _soft_hits(tmp_path)
    without = _soft_hits(tmp_path, use_boxiness=False)
    assert with_fallback >= 10
    assert without <= 3


def test_min_boxiness_has_an_observable_effect(tmp_path):
    """Regression: Min Boxiness changed nothing at any value."""
    assert _soft_hits(tmp_path) - _soft_hits(tmp_path, min_boxiness=0.9) >= 7


# --- scores ------------------------------------------------------------------------

def test_each_aoi_reports_the_score_of_its_own_hypothesis():
    """Regression: matched by nearest centre, a nested pair both reported the stronger score."""
    from algorithms.Shared.services.RectilinearGeometry import RotRect
    service = RectilinearShapeService((255, 0, 0), 10, 0, 0, False, {})
    rects = [RotRect(100, 100, 78, 54, 0), RotRect(100, 100, 36, 21, 0)]
    contours = [service._contour_in_frame(r, (200, 200, 3)) for r in rects]
    aois, _ = service.identify_areas_of_interest((200, 200, 3), contours)
    service._attach_scores(aois, rects, [55.0, 90.0], contours)
    by_area = sorted(aois, key=lambda a: a['area'])
    assert [a['confidence'] for a in by_area] == [90.0, 55.0]


def test_a_combined_aoi_takes_the_best_score_inside_it():
    from algorithms.Shared.services.RectilinearGeometry import RotRect
    service = RectilinearShapeService((255, 0, 0), 10, 0, 0, True, {})
    rects = [RotRect(100, 100, 60, 40, 0), RotRect(130, 100, 60, 40, 0), RotRect(400, 400, 60, 40, 0)]
    contours = [service._contour_in_frame(r, (500, 500, 3)) for r in rects]
    aois, _ = service.identify_areas_of_interest((500, 500, 3), contours)
    service._attach_scores(aois, rects, [70.0, 85.0, 60.0], contours)
    scores = sorted(a['confidence'] for a in aois)
    assert scores == [60.0, 85.0]


# --- sensitivity ---------------------------------------------------------------------

def _multiscale_ground(rng, size):
    """Mottled ground with texture at four scales, the kind that produced the flood."""
    base = np.zeros((size, size), np.float32)
    for octave, amplitude in ((3, 18), (5, 14), (7, 10), (9, 8)):
        cells = max(2, size >> (11 - octave))
        layer = rng.normal(0, 1, (cells, cells)).astype(np.float32)
        base += cv2.resize(layer, (size, size), interpolation=cv2.INTER_CUBIC) * amplitude
    return base + 110 + rng.normal(0, 4, (size, size)).astype(np.float32)


def test_high_sensitivity_does_not_flood_textured_ground(tmp_path):
    """Regression: High produced 2-5 false AOIs on each of these frames (and hit the cap on rougher ground)."""
    from algorithms.images.RectilinearShape.services.RectilinearPresets import SENSITIVITY_TO_CONFIDENCE
    service = _service(min_confidence=SENSITIVITY_TO_CONFIDENCE['high'], max_detections_per_image=500)
    for seed in range(3):
        frame = _bgr(_multiscale_ground(np.random.default_rng(40 + seed), 700))
        assert not _run(service, frame, tmp_path).areas_of_interest, seed


def test_zero_size_tolerance_still_finds_targets_inside_the_range(tmp_path):
    """Regression: at 0% a target at the top of the range was found in 2 frames of 8."""
    service = _service(size_tolerance=0.0)
    for seed in range(8):
        rng = np.random.default_rng(seed)
        img = _bgr(_with_rectangle(_gaussian_ground(rng, 400), 200, 200, 80, 55, rng.uniform(0, 180), 160))
        assert _hit(_run(service, img, tmp_path).areas_of_interest, 200, 200, 14), seed


def test_zero_size_tolerance_rejects_targets_outside_the_range(tmp_path):
    service = _service(size_tolerance=0.0)
    for seed in range(4):
        rng = np.random.default_rng(seed)
        img = _bgr(_with_rectangle(_gaussian_ground(rng, 400), 200, 200, 88, 60, rng.uniform(0, 180), 160))
        assert not _run(service, img, tmp_path).areas_of_interest, seed
