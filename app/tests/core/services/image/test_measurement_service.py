"""MeasurementService: the Measure tool's GSD parsing and ground lengths."""

import math

import pytest

from core.services.GSDService import GSDService
from core.services.image.MeasurementService import (
    GroundLength, GsdInput, MeasureContext, MeasurementService,
)

# 20 MP 4/3" sensor, 12.29 mm lens, 60 m above the ground.
WIDTH, HEIGHT = 5280, 3956


def _service(tilt_deg=0.0, altitude_m=60.0):
    return GSDService(12.29, (WIDTH, HEIGHT), altitude_m, tilt_deg, (17.3, 13.0))


# ---------------------------------------------------------------------------
# parse_gsd
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('text, value', [
    ('2.5', 2.5),
    ('2,5', 2.5),            # comma decimal separator (es/it/nl keyboards)
    (' 3 ', 3.0),
    ('.75', 0.75),
    ('1.', 1.0),
    ('3.2cm/px', 3.2),       # pasted from the status bar
    ('3.2 CM / PX', 3.2),
])
def test_parse_gsd_accepts_positive_decimals(text, value):
    parsed = MeasurementService.parse_gsd(text)
    assert parsed.state == GsdInput.VALID
    assert parsed.value == pytest.approx(value)


@pytest.mark.parametrize('text', ['', '   ', None])
def test_parse_gsd_blank_means_use_the_image(text):
    assert MeasurementService.parse_gsd(text).state == GsdInput.EMPTY


@pytest.mark.parametrize('text', [
    '0', '0.0', '-2', '+2', 'abc', '2.5.1', '1,234.5', 'inf', 'nan', '1e3', '1_0',
    'cm/px', '2,5,0',
])
def test_parse_gsd_rejects_everything_else(text):
    parsed = MeasurementService.parse_gsd(text)
    assert parsed.state == GsdInput.INVALID
    assert parsed.value is None


def test_format_gsd_is_two_decimals():
    assert MeasurementService.format_gsd(2.3149) == '2.31'


# ---------------------------------------------------------------------------
# ground_length
# ---------------------------------------------------------------------------

def test_manual_gsd_wins_and_is_uniform():
    context = MeasureContext(average_gsd_cm=9.0, gsd_service=_service(tilt_deg=40))

    result = MeasurementService.ground_length((0, 0), (300, 400), context, manual_gsd_cm=2.0)

    assert result.outcome == GroundLength.OK
    assert result.method == GroundLength.METHOD_MANUAL
    assert result.pixels == pytest.approx(500.0)
    assert result.length_cm == pytest.approx(1000.0)


def test_camera_model_is_used_when_the_image_has_one():
    service = _service()
    context = MeasureContext(average_gsd_cm=1.0, gsd_service=service)

    result = MeasurementService.ground_length((1000, 1000), (2000, 1000), context)

    expected_m = service.compute_ground_length(1000, 1000, 1000, 2000)
    assert result.method == GroundLength.METHOD_CAMERA_MODEL
    assert result.length_cm == pytest.approx(expected_m * 100)


def test_points_are_x_column_y_row():
    """(x, y) image points map to GSDService's (row, col): a vertical line
    on a tilted frame must not be measured as if it were horizontal."""
    service = _service(tilt_deg=35)
    context = MeasureContext(gsd_service=service)
    x = WIDTH // 2

    vertical = MeasurementService.ground_length((x, 500), (x, 900), context)

    assert vertical.length_cm == pytest.approx(
        service.compute_ground_length(500, x, 900, x) * 100)
    assert vertical.length_cm != pytest.approx(
        service.compute_ground_length(x, 500, x, 900) * 100)


def test_nadir_camera_model_matches_the_average_gsd():
    service = _service()
    average = service.compute_average_gsd()
    context = MeasureContext(average_gsd_cm=average, gsd_service=service)

    result = MeasurementService.ground_length((1000, 1500), (1400, 1800), context)

    assert result.length_cm == pytest.approx(500 * average, rel=1e-3)


@pytest.mark.parametrize('tilt', [20, 35, 50])
def test_tilted_frame_is_not_measured_with_the_average(tilt):
    """The same 400 px drawn near the top and near the bottom of a tilted
    frame covers different ground; one average GSD cannot tell them apart."""
    service = _service(tilt_deg=tilt)
    average = service.compute_average_gsd()
    context = MeasureContext(average_gsd_cm=average, gsd_service=service)
    x0, x1 = WIDTH // 2 - 200, WIDTH // 2 + 200

    top = MeasurementService.ground_length((x0, 300), (x1, 300), context)
    bottom = MeasurementService.ground_length((x0, HEIGHT - 300), (x1, HEIGHT - 300), context)

    assert top.length_cm > bottom.length_cm * 1.1
    assert top.length_cm == pytest.approx(
        service.compute_ground_length(300, x0, 300, x1) * 100)


def test_average_gsd_without_a_camera_model():
    context = MeasureContext(average_gsd_cm=4.2)

    result = MeasurementService.ground_length((500, 500), (1500, 500), context)

    assert result.method == GroundLength.METHOD_AVERAGE
    assert result.length_cm == pytest.approx(4200.0)


@pytest.mark.parametrize('context', [None, MeasureContext(), MeasureContext(average_gsd_cm=0)])
def test_no_scale_reports_no_gsd(context):
    result = MeasurementService.ground_length((0, 0), (10, 0), context)

    assert result.outcome == GroundLength.NO_GSD
    assert result.length_cm is None


def test_a_point_above_the_horizon_is_reported_not_measured():
    # 60 degrees tilt with a wide lens: the top rows look above the horizon.
    service = GSDService(4.5, (WIDTH, HEIGHT), 60.0, 60, (17.3, 13.0))
    context = MeasureContext(average_gsd_cm=3.0, gsd_service=service)
    assert service.pixel_to_ground(0, WIDTH / 2) is None  # precondition

    result = MeasurementService.ground_length((WIDTH / 2, 0), (WIDTH / 2, HEIGHT / 2), context)

    assert result.outcome == GroundLength.ABOVE_HORIZON
    assert result.length_cm is None


def test_a_point_at_the_origin_is_a_real_point():
    """(0, 0) is the image's top-left pixel, not "no point"."""
    context = MeasureContext(average_gsd_cm=1.0)

    result = MeasurementService.ground_length((0, 0), (0, 100), context)

    assert result.outcome == GroundLength.OK
    assert result.length_cm == pytest.approx(100.0)


# ---------------------------------------------------------------------------
# MeasureContext
# ---------------------------------------------------------------------------

def test_context_reports_the_camera_tilt():
    assert MeasureContext(gsd_service=_service(tilt_deg=32)).tilt_deg == pytest.approx(32)
    assert MeasureContext().tilt_deg is None


def test_context_has_scale():
    assert MeasureContext(gsd_service=_service()).has_scale
    assert MeasureContext(average_gsd_cm=2.0).has_scale
    assert not MeasureContext().has_scale


def test_ground_length_is_finite_for_ordinary_clicks():
    context = MeasureContext(gsd_service=_service(tilt_deg=45))
    result = MeasurementService.ground_length((10.5, 20.25), (5000.75, 3900.5), context)
    assert math.isfinite(result.length_cm)
