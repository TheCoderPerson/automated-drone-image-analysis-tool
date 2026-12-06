"""The viewer's coordinate readouts follow the PositionFormat preference.

The viewer holds the preference as its stored key ('Lat/Long - Decimal
Degrees', 'Lat/Long - Degrees, Minutes, Seconds', 'UTM'), but the formatter
the AOI and cursor readouts used only recognised its own names ('Decimal
Degrees', ...). Every AOI location, AOI copy and cursor coordinate therefore
came out in decimal degrees, while the status bar beside them followed the
preference. These tests drive the real readout code under each preference.

Expected strings are written out, not computed with the formatter under test.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import piexif
import pytest
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QApplication, QLabel

from core.controllers.images.viewer.CoordinateController import CoordinateController
from core.controllers.images.viewer.status.StatusController import StatusController
from core.services.image.ImageService import ImageService

DD = 'Lat/Long - Decimal Degrees'
DMS = 'Lat/Long - Degrees, Minutes, Seconds'
UTM = 'UTM'

# Where the AOI (or the cursor) is on the ground.
AOI_LAT, AOI_LON = 36.512345, -118.254321
AOI_TEXT = {
    DD: '36.512345, -118.254321',
    DMS: '36°30\'44.44"N 118°15\'15.56"W',
    UTM: '11S 387684.14 4041509.00',
}

# Where the image itself was taken (its EXIF position).
IMAGE_TEXT = {
    DD: '36.500000, -118.250000',
    DMS: '36°30\'0.00"N 118°15\'0.00"W',
    UTM: '11S 388053.30 4040134.52',
}

FORMATS = [DD, DMS, UTM]


def _gps_exif():
    """EXIF placing the image at 36.5 N, 118.25 W."""
    return {'0th': {piexif.ImageIFD.Make: b'DJI'}, 'GPS': {
        piexif.GPSIFD.GPSLatitude: ((36, 1), (30, 1), (0, 1)),
        piexif.GPSIFD.GPSLatitudeRef: b'N',
        piexif.GPSIFD.GPSLongitude: ((118, 1), (15, 1), (0, 1)),
        piexif.GPSIFD.GPSLongitudeRef: b'W',
    }}


def _location_result(source='flat'):
    return SimpleNamespace(latitude=AOI_LAT, longitude=AOI_LON, elevation_source=source,
                           terrain_elevation_m=None, terrain_resolution_m=None, effective_agl_m=None)


def _aoi_controller(position_format, images):
    with patch('core.controllers.images.viewer.aoi.AOIController.AOIUIComponent'):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        parent = MagicMock()
        parent.images = images
        parent.current_image = 0
        parent.position_format = position_format
        parent.custom_agl_altitude_ft = None
        parent.is_thermal = False
        parent.gallery_mode = False
        return AOIController(parent)


def _aoi_image(name='a.jpg'):
    return {'path': name, 'name': name, 'areas_of_interest': [{'center': (50, 50), 'radius': 10, 'area': 100}]}


# ---------------------------------------------------------------------------
# AOI readouts
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('position_format', FORMATS)
def test_aoi_location_popup_follows_the_preference(position_format):
    controller = _aoi_controller(position_format, [_aoi_image()])
    service = MagicMock()
    service.calculate_gps_with_metadata.return_value = _location_result()

    with patch.object(controller, '_get_aoi_service', return_value=service):
        controller.show_aoi_location(0, image_idx=0)

    popup = controller.parent.coordinate_controller.show_coordinates_popup
    popup.assert_called_once()
    display_text = popup.call_args.args[0]
    assert display_text.startswith(AOI_TEXT[position_format] + ' ')
    # The share buttons get the numbers, whatever the text looks like.
    assert popup.call_args.kwargs['decimal_coords'] == (AOI_LAT, AOI_LON)


@pytest.mark.parametrize('position_format', FORMATS)
def test_aoi_coordinate_text_follows_the_preference(position_format):
    controller = _aoi_controller(position_format, [_aoi_image()])
    service = MagicMock()
    service.calculate_gps_with_metadata.return_value = _location_result()

    with patch.object(controller, '_get_aoi_service', return_value=service):
        result = controller.calculate_aoi_gps(0, return_metadata=True, image_idx=0)

    assert result['coords_text'] == AOI_TEXT[position_format]
    assert (result['lat'], result['lon']) == (AOI_LAT, AOI_LON)


@pytest.mark.parametrize('position_format', FORMATS)
def test_gallery_copy_matches_what_the_status_bar_shows(qapp, position_format):
    """Copying an AOI from an image that is not on screen formats that image's
    position itself; it must read exactly as the status bar does when the
    image is on screen (which is what a copy of the current image uses)."""
    images = [_aoi_image('on_screen.jpg'), _aoi_image('in_gallery.jpg')]
    controller = _aoi_controller(position_format, images)
    fresh = MagicMock()
    fresh.image_service.exif_data = _gps_exif()
    fresh.calculate_gps_with_metadata.return_value = _location_result()

    with patch('core.controllers.images.viewer.aoi.AOIController.AOIService', return_value=fresh):
        controller.copy_aoi_data((50, 50), 100, aoi_index=0, image_idx=1)

    copied = QApplication.clipboard().text()
    assert f'Image GPS Coordinates: {IMAGE_TEXT[position_format]}\n' in copied
    assert f'AOI GPS Coordinates: {AOI_TEXT[position_format]}\n' in copied

    status_bar_text = ImageService('in_gallery.jpg', img_array=np.zeros((4, 4, 3), dtype=np.uint8),
                                   exif_data=_gps_exif(), xmp_data={}).get_position(position_format)
    assert status_bar_text == IMAGE_TEXT[position_format]


# ---------------------------------------------------------------------------
# Cursor readout
# ---------------------------------------------------------------------------

class _CursorViewer:
    """Plain stub: a MagicMock would fake custom_agl_altitude_ft comparisons."""

    def __init__(self, position_format):
        self.current_image = 0
        self.images = [{'path': 'img.jpg'}]
        self.position_format = position_format
        self.use_terrain_elevation = True
        self.aoi_controller = MagicMock()
        self.status_controller = MagicMock()
        self.messages = {}


@pytest.mark.parametrize('position_format', FORMATS)
def test_cursor_coordinates_follow_the_preference(qapp, position_format):
    viewer = _CursorViewer(position_format)
    service = MagicMock()
    service.estimate_pixel_gps.return_value = _location_result(source=None)
    viewer.aoi_controller.get_aoi_service.return_value = service
    controller = CoordinateController(viewer)

    lat, lon, coord_text, _ = controller.resolve_cursor_coords(100, 100)

    assert coord_text == AOI_TEXT[position_format]
    assert (lat, lon) == (AOI_LAT, AOI_LON)


@pytest.mark.parametrize('position_format', FORMATS)
def test_copying_the_cursor_position_copies_the_preferred_format(qapp, position_format):
    viewer = _CursorViewer(position_format)
    service = MagicMock()
    service.estimate_pixel_gps.return_value = _location_result(source=None)
    viewer.aoi_controller.get_aoi_service.return_value = service

    CoordinateController(viewer).copy_cursor_coordinates(100, 100)

    assert QApplication.clipboard().text() == AOI_TEXT[position_format]


def test_a_label_an_older_build_stored_still_reads_as_its_format(qapp):
    """A Spanish UI stored the label before PositionFormat was stored by key."""
    viewer = _CursorViewer('Lat/Lon - Grados, minutos, segundos')
    service = MagicMock()
    service.estimate_pixel_gps.return_value = _location_result(source=None)
    viewer.aoi_controller.get_aoi_service.return_value = service

    _, _, coord_text, _ = CoordinateController(viewer).resolve_cursor_coords(100, 100)

    assert coord_text == AOI_TEXT[DMS]


# ---------------------------------------------------------------------------
# Status bar link
# ---------------------------------------------------------------------------

def _anchor_hrefs(html_text):
    doc = QTextDocument()
    doc.setHtml(html_text)
    hrefs = []
    block = doc.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            fmt = it.fragment().charFormat()
            if fmt.isAnchor():
                hrefs.append(fmt.anchorHref())
            it += 1
        block = block.next()
    return hrefs, doc.toPlainText()


@pytest.mark.parametrize('position_format', FORMATS)
def test_status_bar_link_carries_the_whole_position(qapp, position_format):
    """The link target is what "Copy Link Location" copies. A seconds mark (")
    in degrees-minutes-seconds text used to end the href there."""
    viewer = SimpleNamespace(statusBar=QLabel(), messages={'GPS Coordinates': IMAGE_TEXT[position_format]})

    StatusController(viewer).message_listener('GPS Coordinates', IMAGE_TEXT[position_format])

    hrefs, plain = _anchor_hrefs(viewer.statusBar.text())
    assert set(hrefs) == {IMAGE_TEXT[position_format]}
    assert IMAGE_TEXT[position_format] in plain
