"""Tests for which position the coordinate popup's share buttons send.

Opening an AOI's location popup wrote the AOI's position into the coordinate
controller's viewer-level coordinates (the position of the image itself) and
left it there. The status-bar popup opened afterwards showed the image's
coordinates in its title while Google Maps / Earth / WhatsApp / Telegram
received the earlier AOI's - in the gallery, possibly an AOI of another image.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QLabel, QMainWindow, QPushButton, QWidget

from core.controllers.images.viewer.CoordinateController import CoordinateController

_COORDS = "core.controllers.images.viewer.CoordinateController"

IMAGE_POSITION = (47.1, 8.1)
AOI_POSITION = (47.9, 8.9)


@pytest.fixture
def viewer(qtbot):
    """A window with the pieces the two controllers reach for."""
    window = QMainWindow()
    qtbot.addWidget(window)
    window.statusBarWidget = QWidget(window)
    window.status_controller = MagicMock()
    window.messages = {'GPS Coordinates': '47.10000, 8.10000'}
    window.position_format = 'Lat/Long - Decimal Degrees'
    window.use_terrain_elevation = True
    window.distance_unit = 'ft'
    window.gallery_mode = True
    window.current_image = 0
    window.images = [
        {'path': 'a.jpg', 'areas_of_interest': [{'center': (5, 5), 'radius': 3, 'area': 9}]},
        {'path': 'b.jpg', 'areas_of_interest': [{'center': (7, 7), 'radius': 3, 'area': 9}]},
    ]
    window.coordinate_controller = CoordinateController(window)
    # What ImageLoadController records for the image on screen.
    window.coordinate_controller.update_current_coordinates(IMAGE_POSITION)

    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        window.aoi_controller = AOIController(window)
    window.show()
    return window


def _aoi_service():
    service = MagicMock()
    service.calculate_gps_with_metadata.return_value = SimpleNamespace(
        latitude=AOI_POSITION[0], longitude=AOI_POSITION[1], elevation_source='flat',
        terrain_elevation_m=None, terrain_resolution_m=None)
    return service


def _click_google_maps(viewer):
    """Press the popup's "Open in Google Maps" button; return (title, url)."""
    popup = viewer.coordinate_controller.current_coords_popup
    title = popup.findChildren(QLabel)[0].text()
    # The second button, whatever its (translated) label: copy, maps, earth, ...
    maps_button = popup.findChildren(QPushButton)[1]
    with patch(f"{_COORDS}.QDesktopServices") as desktop:
        maps_button.click()
    return title, desktop.openUrl.call_args.args[0].toString()


def _show_aoi_location(viewer, image_idx):
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIService",
               return_value=_aoi_service()):
        viewer.aoi_controller.show_aoi_location(0, image_idx=image_idx)


def test_aoi_popup_shares_the_aois_position(viewer):
    _show_aoi_location(viewer, image_idx=1)

    _title, url = _click_google_maps(viewer)

    assert f"{AOI_POSITION[0]},{AOI_POSITION[1]}" in url


def test_aoi_popup_leaves_the_image_coordinates_alone(viewer):
    _show_aoi_location(viewer, image_idx=1)

    assert viewer.coordinate_controller.current_decimal_coords == IMAGE_POSITION


def test_status_bar_popup_after_an_aoi_popup_shares_the_image_position(viewer):
    """The regression: title said 47.1, 8.1 and the link carried 47.9, 8.9."""
    _show_aoi_location(viewer, image_idx=1)       # location pin on an AOI of another image
    viewer.coordinate_controller.current_coords_popup.close()

    viewer.coordinate_controller.on_coordinates_clicked('47.10000, 8.10000')
    title, url = _click_google_maps(viewer)

    assert '47.10000, 8.10000' in title
    assert f"{IMAGE_POSITION[0]},{IMAGE_POSITION[1]}" in url
    assert str(AOI_POSITION[0]) not in url


_SHARE_ACTIONS = ["open_in_maps", "open_in_earth", "share_whatsapp", "share_telegram"]


@pytest.mark.parametrize("button_index, action", list(enumerate(_SHARE_ACTIONS, start=1)))
def test_every_share_button_of_the_aoi_popup_gets_the_aois_position(viewer, button_index, action):
    """All four fall back to the image's coordinates when handed nothing.
    Buttons, in order: copy, Google Maps, Google Earth, WhatsApp, Telegram."""
    controller = viewer.coordinate_controller
    with patch.object(controller, action) as share:
        _show_aoi_location(viewer, image_idx=0)
        controller.current_coords_popup.findChildren(QPushButton)[button_index].click()

    share.assert_called_once_with(AOI_POSITION)
