"""GPS map view: tile level, tile loading, and what survives a refresh.

Each test drives a shown, offline GPSMapView the way a user would (fit,
wheel, drag, arrow keys, navigation) and checks what ends up on screen.
"""

import math

import cv2
import numpy as np
import piexif
import pytest
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import core.views.images.viewer.widgets.GPSMapView as gmv
from core.services.image.ImageService import ImageService
from core.views.images.viewer.widgets.GPSMapView import (
    MAX_MEMORY_TILES, TILE_SCALE_STEP_DOWN, TILE_SCALE_STEP_UP)
from helpers.MetaDataHelper import MetaDataHelper

from ._map_view_helpers import (
    LAT0, coverage, drag, flight, make_view, settle, view_center_latlon,
    visible_lon_span, wheel)


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


def _in_band(view):
    """The tiles on screen are drawn near their native size."""
    return TILE_SCALE_STEP_DOWN <= view.zoom_scale <= TILE_SCALE_STEP_UP


# ---------------------------------------------------------------------------
# Tile level follows the view scale
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("span_m,size", [
    (600, (800, 600)), (3000, (800, 600)), (600, (1600, 600)), (1500, (1280, 900))])
def test_fit_all_uses_the_tile_level_the_scale_needs(app, qtbot, tmp_path, span_m, size):
    """The map used to open on tiles 3-5x upscaled (several levels too coarse)."""
    view = make_view(qtbot, tmp_path, size=size, data=flight(span_m=float(span_m)))
    assert _in_band(view), f"tiles drawn at {view.zoom_scale:.2f}x"


def test_fast_wheel_zoom_in_ends_on_the_matching_level(app, qtbot, tmp_path):
    """One level per check left a 12-notch zoom 16x upscaled, three levels behind."""
    view = make_view(qtbot, tmp_path, data=flight(span_m=6000.0))
    level_before = view.current_zoom
    for _ in range(12):
        wheel(view, dy=120)
    settle(view)
    assert view.current_zoom >= level_before + 2
    assert _in_band(view), f"tiles drawn at {view.zoom_scale:.2f}x"


def test_fast_wheel_zoom_out_ends_on_the_matching_level_and_covers(app, qtbot, tmp_path):
    view = make_view(qtbot, tmp_path)
    for _ in range(6):
        view.zoom_in()
    settle(view)
    for _ in range(12):
        wheel(view, dy=-120)
    settle(view)
    assert _in_band(view), f"tiles drawn at {view.zoom_scale:.2f}x"
    assert coverage(view) > 0.98


def test_tile_level_never_exceeds_the_source(app, qtbot, tmp_path):
    view = make_view(qtbot, tmp_path)
    for _ in range(40):
        wheel(view, dy=120)
    settle(view)
    assert view.current_zoom == view.tile_loader.max_zoom()


# ---------------------------------------------------------------------------
# Moving the view loads tiles for what it exposes
# ---------------------------------------------------------------------------

def test_hand_drag_loads_tiles_for_the_exposed_map(app, qtbot, tmp_path):
    """Dragging requested no tiles at all: coverage went 100% -> 0%."""
    view = make_view(qtbot, tmp_path)
    for _ in range(8):
        view.zoom_in()
    settle(view)
    assert coverage(view) > 0.98
    center_before = view_center_latlon(view)

    start = QPoint(700, 500)
    assert not view._hit_test_points(start), "the press must not land on a marker"
    for _ in range(6):
        drag(view, start, QPoint(-600, -400))

    assert view_center_latlon(view) != center_before
    assert view.tile_timer.isActive(), "dragging did not schedule a tile load"
    settle(view)
    assert coverage(view) > 0.98


def test_long_drag_fills_in_before_it_ends(app, qtbot, tmp_path):
    """The load is started once and left running, not restarted by every
    scroll step, so a continuous drag gets tiles while it is still moving."""
    view = make_view(qtbot, tmp_path)
    for _ in range(8):
        view.zoom_in()
    settle(view)
    view.pan(-40, 0)
    remaining = view.tile_timer.remainingTime()
    assert view.tile_timer.isActive()
    view.horizontalScrollBar().setValue(view.horizontalScrollBar().value() + 40)
    assert view.tile_timer.remainingTime() <= remaining


def test_navigating_to_a_distant_image_loads_its_tiles(app, qtbot, tmp_path):
    view = make_view(qtbot, tmp_path, data=flight(span_m=6000.0))
    for _ in range(14):
        view.zoom_in()
    view.set_current_image(0)
    settle(view)
    assert coverage(view) > 0.98

    view.set_current_image(29)          # the viewer moved to an image 6 km away
    assert view.tile_timer.isActive()
    settle(view)
    assert coverage(view) > 0.98


def test_rotating_the_map_loads_tiles(app, qtbot, tmp_path):
    data = flight()
    for entry in data:
        entry['bearing'] = 45.0
    view = make_view(qtbot, tmp_path, data=data, size=(1200, 500))
    for _ in range(9):
        view.zoom_in()
    view.set_current_image(0)
    settle(view)

    view.toggle_rotation()
    assert view.tile_timer.isActive()
    settle(view)
    assert coverage(view) > 0.98


@pytest.mark.parametrize("size", [(800, 600), (1280, 800), (1920, 1080), (2560, 1400), (3840, 2100)])
@pytest.mark.parametrize("scale", [0.7, 1.0, 1.4])
def test_window_is_tiled_edge_to_edge(app, qtbot, tmp_path, size, scale):
    """A fixed 7x7 tile grid left 44-74% of a large window blank."""
    view = make_view(qtbot, tmp_path, size=size)
    view.resetTransform()
    view.zoom_scale = scale
    view.scale(scale, scale)
    view.centerOn(view.point_items[0].pos())
    settle(view)
    assert coverage(view) > 0.98


# ---------------------------------------------------------------------------
# Wheel and keys
# ---------------------------------------------------------------------------

def test_sideways_and_zero_delta_wheel_events_do_not_zoom(app, qtbot, tmp_path):
    view = make_view(qtbot, tmp_path)
    scale = view.zoom_scale
    wheel(view, dx=120, dy=0)                                  # tilt wheel / sideways swipe
    assert view.zoom_scale == pytest.approx(scale)
    wheel(view, dx=0, dy=0, phase=Qt.ScrollPhase.ScrollBegin)  # trackpad gesture marker
    assert view.zoom_scale == pytest.approx(scale)


def test_a_notch_in_and_a_notch_out_return_to_the_same_scale(app, qtbot, tmp_path):
    view = make_view(qtbot, tmp_path)
    scale = view.zoom_scale
    wheel(view, dy=120)
    assert view.zoom_scale == pytest.approx(scale * 1.15)
    wheel(view, dy=-120)
    assert view.zoom_scale == pytest.approx(scale)


def test_small_trackpad_deltas_zoom_in_proportion(app, qtbot, tmp_path):
    view = make_view(qtbot, tmp_path)
    scale = view.zoom_scale
    wheel(view, dy=12)
    assert scale < view.zoom_scale < scale * 1.03


@pytest.mark.parametrize("key,axis,sign", [
    (Qt.Key.Key_Left, 1, -1), (Qt.Key.Key_Right, 1, +1),
    (Qt.Key.Key_Up, 0, +1), (Qt.Key.Key_Down, 0, -1)])
def test_arrow_keys_move_the_view_in_the_arrow_direction(app, qtbot, tmp_path, key, axis, sign):
    """Left used to move the view east and Right west."""
    view = make_view(qtbot, tmp_path)
    for _ in range(6):
        view.zoom_in()
    before = view_center_latlon(view)
    QTest.keyClick(view, key)
    after = view_center_latlon(view)
    assert (after[axis] - before[axis]) * sign > 0
    assert after[1 - axis] == pytest.approx(before[1 - axis], abs=1e-9)


# ---------------------------------------------------------------------------
# A data refresh (flag, hide, alignment) leaves the view where it is
# ---------------------------------------------------------------------------

def test_marker_refresh_keeps_zoom_centre_and_tiles(app, qtbot, tmp_path):
    """Flagging an AOI used to reset the map from ~100 m across to the whole flight."""
    data = flight()
    view = make_view(qtbot, tmp_path, data=data)
    for _ in range(10):
        view.zoom_in()
    view.pan(-120, 80)
    settle(view)
    level, span, center = view.current_zoom, visible_lon_span(view), view_center_latlon(view)
    tiles_before = dict(view.tile_items)

    refreshed = [dict(entry) for entry in data]
    refreshed[7]['has_flagged'] = True          # the only change: one flag
    view.set_gps_data(refreshed, 0)

    assert view.current_zoom == level
    assert visible_lon_span(view) == pytest.approx(span, rel=1e-6)
    assert view_center_latlon(view) == pytest.approx(center, abs=1e-9)
    # The tiles on screen were not thrown away and rebuilt
    assert all(view.tile_items.get(key) is item for key, item in tiles_before.items())
    # ...and the marker shows the flag
    assert view.point_items[7].brush().color().red() == 255
    assert view.point_items[7].brush().color().blue() == 0
    assert len(view.point_items) == len(refreshed)


def test_first_data_set_is_still_rendered_from_scratch(app, qtbot, tmp_path):
    view = gmv.GPSMapView(offline_only=True)
    view.tile_loader.cache_dir = tmp_path
    qtbot.addWidget(view)
    view.resize(800, 600)
    view.show()
    qtbot.waitExposed(view)
    view.set_gps_data([], None)                 # a dialog built before data exists
    view.set_gps_data(flight(), 0)
    assert len(view.point_items) == 30
    assert view.current_zoom == view.base_zoom


def test_refresh_that_changes_the_current_image_recentres(app, qtbot, tmp_path):
    data = flight(span_m=6000.0)
    for i, entry in enumerate(data):
        entry['image_path'] = f'/x/IMG_{i}.JPG'
    view = make_view(qtbot, tmp_path, data=data, current=0)
    for _ in range(12):
        view.zoom_in()
    view.set_current_image(0)
    view.set_gps_data([dict(entry) for entry in data], 29)
    lat, lon = view_center_latlon(view)
    assert lat == pytest.approx(data[29]['latitude'], abs=1e-4)
    assert lon == pytest.approx(data[29]['longitude'], abs=1e-4)


# ---------------------------------------------------------------------------
# FOV box
# ---------------------------------------------------------------------------

class _FakeImageService:
    """Metadata stand-in: every image has geometry except those ending B.JPG."""

    created = []
    pose_kwargs = staticmethod(ImageService.pose_kwargs)

    def __init__(self, path, mask_path=None, calculated_bearing=None,
                 calculated_pitch=None, calculated_roll=None, **kwargs):
        type(self).created.append((path, kwargs.get('defer_load', False)))
        self.path = path
        self.calculated_bearing = calculated_bearing
        self.calculated_pitch = calculated_pitch
        self.calculated_roll = calculated_roll

    def get_average_gsd(self, custom_altitude_ft=None, use_terrain=True, offline_only=False):
        return None if self.path.endswith('B.JPG') else 2.0

    def get_image_size(self):
        return 4000, 3000

    def get_camera_intrinsics(self):
        return None

    def get_camera_pitch(self):
        return -90

    def get_camera_yaw(self):
        return 0.0

    def get_gimbal_roll(self):
        return 0.0

    def get_roll_axis_azimuth(self):
        return None

    def get_relative_altitude(self, unit='m'):
        return 100.0

    def get_asl_altitude(self, unit='m'):
        return None

    def get_gps_altitude(self, unit='m'):
        return None


@pytest.fixture
def fake_metadata(monkeypatch):
    _FakeImageService.created = []
    monkeypatch.setattr(gmv, 'ImageService', _FakeImageService)
    monkeypatch.setattr(gmv, '_get_terrain_service', lambda: None)
    return _FakeImageService


def _fov_view(qtbot, tmp_path, **kwargs):
    data = flight()
    data[0]['image_path'] = '/x/A.JPG'
    data[29]['image_path'] = '/x/B.JPG'         # other end of the flight, no GSD
    return make_view(qtbot, tmp_path, data=data, current=0, **kwargs), data


def test_zoom_fov_is_not_drawn_from_the_previous_image(app, qtbot, tmp_path, fake_metadata):
    """An image with no FOV geometry used to get the previous image's zoom box."""
    view, _ = _fov_view(qtbot, tmp_path)
    view.set_current_image(0)
    assert view.fov_box is not None

    view.set_current_image(29)
    assert view.fov_box is None
    view.update_zoom_fov_box(QRectF(1000, 800, 1200, 900))   # the viewer reports B's viewport
    assert view.zoom_fov_box is None


def test_no_current_image_clears_highlight_and_fov(app, qtbot, tmp_path, fake_metadata):
    """What the controller sends when the viewer's image has no GPS position."""
    view, _ = _fov_view(qtbot, tmp_path)
    view.set_current_image(0)
    assert view.fov_box is not None

    view.set_current_image(None)
    assert view.current_image_index == -1
    assert view.fov_box is None
    view.update_zoom_fov_box(QRectF(1000, 800, 1200, 900))
    assert view.zoom_fov_box is None
    # no marker is drawn as the current image
    assert all(item.rect().width() < 12 for item in view.point_items)


def test_tile_level_change_reprojects_the_fov_without_reading_the_image(
        app, qtbot, tmp_path, fake_metadata):
    """Every tile-level change used to rebuild the FOV from the image file."""
    view, _ = _fov_view(qtbot, tmp_path)
    view.set_current_image(0)
    width_before = view.fov_box.polygon().boundingRect().width()
    reads = len(fake_metadata.created)

    view._change_tile_zoom_level(view.current_zoom + 1)

    assert len(fake_metadata.created) == reads
    assert view.fov_box is not None
    assert view.fov_box.polygon().boundingRect().width() == pytest.approx(width_before * 2, rel=1e-3)


def test_saved_alignment_redraws_the_fov_without_moving_the_view(
        app, qtbot, tmp_path, fake_metadata):
    view, data = _fov_view(qtbot, tmp_path)
    for _ in range(8):
        view.zoom_in()
    view.set_current_image(0)
    view.pan(-90, 60)
    center = view_center_latlon(view)
    lat, lon = data[0]['latitude'], data[0]['longitude']
    corners = [(lat + 0.001, lon - 0.001), (lat + 0.001, lon + 0.001),
               (lat - 0.001, lon + 0.001), (lat - 0.001, lon - 0.001)]

    refreshed = [dict(entry) for entry in data]
    refreshed[0]['fov_alignment'] = {'corners': corners, 'tie_points': [], 'rotation': 0}
    refreshed[0]['width'], refreshed[0]['height'] = 4000, 3000
    view.set_gps_data(refreshed, 0)

    assert view._fov_cache['mode'] == 'refined'
    assert view._fov_geo['corners'] == corners
    assert view_center_latlon(view) == pytest.approx(center, abs=1e-9)


def test_unchanged_refresh_does_not_reread_the_current_image(app, qtbot, tmp_path, fake_metadata):
    view, data = _fov_view(qtbot, tmp_path)
    view.set_current_image(0)
    reads = len(fake_metadata.created)
    box = view.fov_box

    refreshed = [dict(entry) for entry in data]
    refreshed[5]['has_flagged'] = True
    view.set_gps_data(refreshed, 0)

    assert len(fake_metadata.created) == reads
    assert view.fov_box is box


@pytest.mark.parametrize("unit,expected,unexpected", [
    ('Feet', '262 ft x 197 ft', ' m x'), ('ft', '262 ft x 197 ft', ' m x'),
    ('Meters', '80.0 m x 60.0 m', ' ft'), ('m', '80.0 m x 60.0 m', ' ft')])
def test_fov_tooltips_use_the_distance_unit(
        app, qtbot, tmp_path, fake_metadata, unit, expected, unexpected):
    """Both boxes showed metres whatever the DistanceUnit preference was."""
    view, _ = _fov_view(qtbot, tmp_path)
    view._distance_unit = lambda: unit
    view.set_current_image(0)                     # 4000x3000 px at 2 cm/px = 80 m x 60 m
    tooltip = view.fov_box.toolTip()
    assert expected in tooltip and unexpected not in tooltip

    view.update_zoom_fov_box(QRectF(0, 0, 4000, 3000).adjusted(0, 0, 0, -1500))  # 80 m x 30 m
    zoom_tooltip = view.zoom_fov_box.toolTip()
    assert ('262 ft x 98 ft' if expected.endswith('ft') else '80.0 m x 30.0 m') in zoom_tooltip


def test_invalidate_image_metadata_rereads_the_file(app, qtbot, tmp_path, fake_metadata):
    view, _ = _fov_view(qtbot, tmp_path)
    view.set_current_image(0)
    reads = len(fake_metadata.created)
    view.invalidate_image_metadata()
    assert len(fake_metadata.created) == reads + 1
    assert view.fov_box is not None


def _jpeg_with_gps(path, width=640, height=480):
    image = np.random.default_rng(0).integers(0, 255, (height, width, 3), dtype=np.uint8)
    cv2.imwrite(str(path), image, [cv2.IMWRITE_JPEG_QUALITY, 80])
    gps = {piexif.GPSIFD.GPSLatitudeRef: b'N', piexif.GPSIFD.GPSLatitude: ((39, 1), (30, 1), (0, 1)),
           piexif.GPSIFD.GPSLongitudeRef: b'W', piexif.GPSIFD.GPSLongitude: ((120, 1), (12, 1), (0, 1))}
    piexif.insert(piexif.dump({"GPS": gps}), str(path))


@pytest.mark.parametrize("cached_bearing", [None, 90.0])
def test_navigation_reads_metadata_once_and_never_decodes(
        app, qtbot, tmp_path, monkeypatch, cached_bearing):
    """Each navigation with the map open used to decode the full image once or twice."""
    image = tmp_path / "DJI_0001.JPG"
    _jpeg_with_gps(image)
    decodes, services = [], []
    real_decode = ImageService.load_rgb_array

    def counting_decode(path):
        decodes.append(path)
        return real_decode(path)

    class CountingImageService(ImageService):
        def __init__(self, *args, **kwargs):
            services.append(kwargs.get('defer_load', False))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(ImageService, 'load_rgb_array', staticmethod(counting_decode))
    monkeypatch.setattr(MetaDataHelper, 'get_xmp_data_merged', staticmethod(lambda path: {}))
    monkeypatch.setattr(gmv, 'ImageService', CountingImageService)
    monkeypatch.setattr(gmv, '_get_terrain_service', lambda: None)

    data = flight()
    data[5]['image_path'] = str(image)
    data[5]['bearing'] = cached_bearing
    view = make_view(qtbot, tmp_path / "tiles", data=data, current=0)
    decodes.clear()
    services.clear()

    view.set_current_image(5)

    assert decodes == []
    assert services == [True]          # one metadata-only service, shared


# ---------------------------------------------------------------------------
# Failed tiles and the in-memory tile store
# ---------------------------------------------------------------------------

def test_failed_tiles_are_stand_ins_not_imagery(app, qtbot, tmp_path):
    view = make_view(qtbot, tmp_path)           # offline, empty cache: every fetch fails
    assert view.tile_items and coverage(view) > 0.98
    assert view.failed_tile_keys == set(view.tile_items)
    assert not view.all_tile_items


def test_failed_tiles_are_requested_again_when_back_online(app, qtbot, tmp_path):
    """One failed fetch used to leave that tile gray for the rest of the session."""
    view = make_view(qtbot, tmp_path)
    failed = set(view.failed_tile_keys)
    assert failed
    requested = []
    view.tile_loader.download_tile = lambda x, y, z: requested.append((x, y, z))

    view.set_offline_mode(False)
    assert not view.failed_tile_keys and not view.tile_items
    settle(view)

    assert failed <= set(requested)


def test_failed_tiles_are_requested_again_on_returning_to_their_level(app, qtbot, tmp_path):
    view = make_view(qtbot, tmp_path)
    level = view.current_zoom
    failed = set(view.failed_tile_keys)
    view.set_offline_mode(False)
    requested = []
    view.tile_loader.download_tile = lambda x, y, z: requested.append((x, y, z))
    view._change_tile_zoom_level(level + 1)
    requested.clear()

    view._change_tile_zoom_level(level)
    view.tile_timer.stop()
    view.zoom_scale = 1.0                       # hold this level for the sweep
    view._load_visible_tiles_debounced()

    assert failed & set(requested)


def test_imagery_replaces_a_stand_in_on_screen(app, qtbot, tmp_path):
    view = make_view(qtbot, tmp_path)
    key = next(iter(view.failed_tile_keys))
    stand_in = view.tile_items[key]
    tile = QPixmap(256, 256)
    tile.fill(Qt.GlobalColor.darkGreen)

    view.on_tile_loaded(*key, tile)

    assert key not in view.failed_tile_keys
    assert view.tile_items[key] is not stand_in
    assert (key[0], key[1], key[2], 'map') in view.all_tile_items


def test_memory_tile_store_is_capped_and_keeps_recently_used(app, qtbot, tmp_path):
    view = make_view(qtbot, tmp_path)
    tile = QPixmap(4, 4)
    for i in range(MAX_MEMORY_TILES + 50):
        view._remember_tile((i, 0, 15, 'map'), tile)
        if i == 60:
            view._recall_tile((10, 0, 15, 'map'))   # tile 10 was used again
    assert len(view.all_tile_items) == MAX_MEMORY_TILES
    assert (10, 0, 15, 'map') in view.all_tile_items
    assert (11, 0, 15, 'map') not in view.all_tile_items
    assert (MAX_MEMORY_TILES + 49, 0, 15, 'map') in view.all_tile_items


def test_overlay_under_a_deeper_base_layer_is_not_requested_past_its_range(app, qtbot, tmp_path):
    """Hiking trails stop at z18; under satellite at z20 they were requested at z20."""
    view = make_view(qtbot, tmp_path)
    view.set_offline_mode(False)
    view.tile_loader.download_tile = lambda x, y, z: None
    view.set_tile_source('satellite')
    view.set_overlays(['trails'])
    loader = view.overlay_loaders['trails']
    requested = []
    loader.download_tile = lambda x, y, z: requested.append(z)

    view._change_tile_zoom_level(20)
    view.tile_timer.stop()
    view.zoom_scale = 1.0
    view._load_visible_tiles_debounced()

    assert requested and max(requested) <= loader.max_zoom()
