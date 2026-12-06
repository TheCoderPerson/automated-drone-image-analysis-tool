"""The PDF report must name each altitude's reference plane in full.

A printed report is the one export read entirely outside ADIAT: no tooltip,
no status bar, no way to ask what plane a number is measured from. CLAUDE.md
2.11 therefore groups it with KML and CalTopo as a surface that spells the
plane out - and it was the odd one out, emitting the tight-UI abbreviation
("ATO: 171.0 ft") and a bare hardcoded "AGL:" for the DEM-derived value.

The metadata line is exercised through ``_altitude_metadata`` rather than by
generating a PDF: everything else on that line needs a real image on disk,
and the label contract is what this file is about.
"""

from unittest.mock import MagicMock

import pytest

from core.services.export.PdfGeneratorService import PdfGeneratorService
from core.services.image.ImageService import AltitudeReadings, ImageService
from helpers.FormatHelper import FormatHelper


@pytest.fixture
def service():
    viewer = MagicMock()
    viewer.distance_unit = 'ft'
    viewer.use_terrain_elevation = True
    return PdfGeneratorService(viewer)


def test_a_dji_altitude_names_the_takeoff_point(service):
    text = service._altitude_metadata(AltitudeReadings(
        value=171.0, unit='ft',
        reference=FormatHelper.ALTITUDE_REFERENCE_TAKEOFF))

    # The value/unit spacing is _report_value's existing shape and not
    # what this file is about; the plane name is.
    assert 'ATO (above the takeoff point): 171.0ft' in text
    # The bare abbreviation is what a reader outside ADIAT cannot decode.
    assert 'ATO: ' not in text


def test_a_terrain_referenced_altitude_names_the_terrain(service):
    """WALDO-prepassed imagery really is height above the terrain."""
    text = service._altitude_metadata(AltitudeReadings(
        value=95.0, unit='ft',
        reference=FormatHelper.ALTITUDE_REFERENCE_TERRAIN))

    assert 'AGL (above the terrain): 95.0ft' in text


def test_an_operator_override_says_who_entered_it(service):
    text = service._altitude_metadata(AltitudeReadings(
        value=250.0, unit='ft',
        reference=FormatHelper.ALTITUDE_REFERENCE_MANUAL))

    assert 'AGL (operator-entered): 250.0ft' in text


def test_the_dem_agl_is_spelled_out_and_leads(service):
    """Worded as KML and CalTopo word it, and first - the reader of a report
    cannot see the launch point, so ground clearance is the useful number."""
    text = service._altitude_metadata(AltitudeReadings(
        value=171.0, unit='ft', terrain_agl=71.4,
        reference=FormatHelper.ALTITUDE_REFERENCE_TAKEOFF))

    assert 'AGL (above the terrain, from DEM): 71.4ft' in text
    assert 'ATO (above the takeoff point): 171.0ft' in text
    assert (text.index('AGL (above the terrain')
            < text.index('ATO (above the takeoff'))


def test_no_dem_agl_means_no_agl_claim(service):
    """The DEM could not answer for this position. Saying nothing is right;
    reporting the ATO figure under an AGL label is the error the three-plane
    split exists to prevent."""
    text = service._altitude_metadata(AltitudeReadings(
        value=171.0, unit='ft',
        reference=FormatHelper.ALTITUDE_REFERENCE_TAKEOFF))

    assert 'AGL' not in text


def test_a_missing_altitude_reads_as_not_available(service):
    """Formatting None with its unit printed "AGL: Noneft" in the report."""
    text = service._altitude_metadata(AltitudeReadings(
        value=None, unit='ft',
        reference=FormatHelper.ALTITUDE_REFERENCE_TAKEOFF))

    assert 'None' not in text
    assert 'N/A' in text


# ---------------------------------------------------------------------------
# Duplicate sightings (not altitude, but the same metadata block)
# ---------------------------------------------------------------------------

def test_primary_lists_its_other_sightings(service):
    from core.services.AOIDuplicateService import sightings_by_primary
    images = [
        {'name': 'A&B.JPG', 'areas_of_interest': [{'number': 1, 'flagged': True}]},
        {'name': 'C.JPG', 'areas_of_interest': [{'number': 2, 'duplicate_of': 1},
                                                {'number': 3, 'duplicate_of': 1}]},
    ]
    service.duplicate_sightings = sightings_by_primary(images)

    assert service._duplicate_metadata_lines(images[0]['areas_of_interest'][0]) == [
        "<b>Also seen in:</b> C.JPG (AOI #2), C.JPG (AOI #3)"]
    assert service._duplicate_metadata_lines(images[1]['areas_of_interest'][0]) == [
        "<b>Duplicate of:</b> AOI #1"]


def test_sighting_names_are_escaped_for_the_pdf_markup(service):
    from core.services.AOIDuplicateService import sightings_by_primary
    images = [
        {'name': 'a.jpg', 'areas_of_interest': [{'number': 1, 'flagged': True}]},
        {'name': 'R&D <1>.jpg', 'areas_of_interest': [{'number': 2, 'duplicate_of': 1}]},
    ]
    service.duplicate_sightings = sightings_by_primary(images)

    line = service._duplicate_metadata_lines(images[0]['areas_of_interest'][0])[0]
    assert "R&amp;D &lt;1&gt;.jpg (AOI #2)" in line


def test_no_duplicate_lines_without_links(service):
    assert service.duplicate_sightings == {}
    assert service._duplicate_metadata_lines({'number': 1, 'flagged': True}) == []
    # A link whose primary is gone is not reported
    assert service._duplicate_metadata_lines({'number': 2, 'duplicate_of': 9}) == []


# ---------------------------------------------------------------------------
# Image header: one altitude rule, and the geotag pose
# ---------------------------------------------------------------------------

def _header_inputs(custom_altitude_ft):
    """Run the image header for one Wingtra frame; return the ImageService
    constructor call and the altitude arguments it was given."""
    import numpy as np
    from unittest.mock import patch

    viewer = MagicMock()
    viewer.distance_unit = 'ft'
    viewer.use_terrain_elevation = True
    viewer.position_format = 'Lat/Long - Decimal Degrees'
    viewer.settings = {'identifier_color': (255, 255, 0)}
    viewer.custom_agl_altitude_ft = custom_altitude_ft
    image = {'name': 'W.JPG', 'path': '/f/W.JPG', 'mask_path': '',
             'bearing': 30.0, 'geotag_pitch': -85.0, 'geotag_roll': 2.0,
             'wingtra_agl_ft': 328.084, 'areas_of_interest': [{'center': (1, 1), 'radius': 1}]}
    service = PdfGeneratorService(viewer, images=[image])
    checks = iter([False, True])   # stop before the first AOI's composite

    with patch('core.services.export.PdfGeneratorService.ImageService') as MockIS:
        MockIS.pose_kwargs.side_effect = ImageService.pose_kwargs
        instance = MockIS.return_value
        instance.img_array = np.zeros((4, 4, 3), dtype=np.uint8)
        instance.get_camera_yaw.return_value = 30.0
        instance.get_position.return_value = "30, -97"
        instance.get_altitude_readings.return_value = AltitudeReadings(
            value=100.0, unit='ft', reference=FormatHelper.ALTITUDE_REFERENCE_TERRAIN)
        instance.get_average_gsd.return_value = 1.2
        service._add_image_details(cancel_check=lambda: next(checks))
        return MockIS.call_args, instance


def test_the_header_gets_the_geotag_pose():
    """The report's ImageService was built without the geotag heading, so a
    Wingtra frame's orientation printed N/A and its composite was unrotated."""
    call, _ = _header_inputs(None)

    assert call.kwargs['calculated_bearing'] == 30.0
    assert call.kwargs['calculated_pitch'] == -85.0
    assert call.kwargs['calculated_roll'] == 2.0


def test_the_header_gsd_uses_the_wingtra_agl_without_an_override():
    _, instance = _header_inputs(None)

    instance.get_average_gsd.assert_called_once_with(custom_altitude_ft=328.084, use_terrain=True)
    assert instance.get_altitude_readings.call_args.kwargs['custom_altitude_ft'] is None
    assert instance.get_altitude_readings.call_args.kwargs['terrain_agl_ft'] == 328.084


def test_the_header_honours_the_operators_override():
    """The report printed the geotag AGL and its GSD even where the operator
    had corrected the altitude."""
    _, instance = _header_inputs(500.0)

    instance.get_average_gsd.assert_called_once_with(custom_altitude_ft=500.0, use_terrain=True)
    assert instance.get_altitude_readings.call_args.kwargs['custom_altitude_ft'] == 500.0
