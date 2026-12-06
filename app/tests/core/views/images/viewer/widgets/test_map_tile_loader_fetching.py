"""MapTileLoader: which tiles it serves as imagery, what it asks servers for,
and how it treats the disk cache and failed requests."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QNetworkReply
from PySide6.QtWidgets import QApplication

from core.services.MapTileCacheService import MapTileCacheService
from core.views.images.viewer.widgets.MapTileLoader import MapTileLoader


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


def _loader(tmp_path, source, offline=False):
    loader = MapTileLoader(offline_only=offline)
    loader.cache_dir = tmp_path            # isolate from the shared disk cache
    loader.set_tile_source(source)
    return loader


def _capture(loader):
    """Record everything the loader emits and every download it starts."""
    seen = SimpleNamespace(tiles=[], stand_ins=[], downloads=[])
    loader.tile_loaded.connect(lambda x, y, z, pm: seen.tiles.append((x, y, z, pm)))
    loader.tile_placeholder.connect(lambda x, y, z, pm: seen.stand_ins.append((x, y, z, pm)))
    loader.download_tile = lambda x, y, z: seen.downloads.append((x, y, z))
    return seen


def _sparse_tile():
    """A wilderness street-map tile: one flat fill and a single thin trail."""
    image = QImage(256, 256, QImage.Format.Format_RGB32)
    image.fill(QColor(173, 209, 158))
    painter = QPainter(image)
    painter.setPen(QPen(QColor(250, 128, 114), 2, Qt.PenStyle.DashLine))
    painter.drawLine(10, 240, 250, 20)     # the trail a ground team would follow
    painter.end()
    return image


def _busy_tile():
    image = QImage(256, 256, QImage.Format.Format_RGB32)
    image.fill(QColor(242, 239, 233))
    painter = QPainter(image)
    painter.fillRect(0, 0, 128, 128, QColor(60, 60, 60))
    painter.fillRect(128, 0, 64, 64, QColor(120, 120, 200))
    painter.end()
    return image


def _png_bytes(pixmap):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert pixmap.save(buffer, 'PNG')
    buffer.close()
    return data


def _reply(error=None, body=None):
    """A reply the loader can consume like a finished QNetworkReply."""
    class Reply(QObject):
        finished = Signal()

        def error(self):
            return error if error is not None else QNetworkReply.NetworkError.NoError

        def errorString(self):
            return "failed"

        def attribute(self, _attr):
            return None

        def readAll(self):
            return body

    return Reply()


# ---------------------------------------------------------------------------
# Sparse tiles are imagery, not "no imagery here"
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("source", ['map', 'topo'])
def test_sparse_cached_tile_is_served_as_itself(app, tmp_path, source):
    """A flat tile with one trail used to be replaced by a blurred crop of its
    parent - the trail gone - because it looked like a 'no imagery' image."""
    x, y, z = 5442, 12420, 15
    tile = _sparse_tile()
    tile.save(str(tmp_path / f"{source}_{z}_{x}_{y}.png"))
    _busy_tile().save(str(tmp_path / f"{source}_{z - 1}_{x >> 1}_{y >> 1}.png"))
    loader = _loader(tmp_path, source)
    seen = _capture(loader)

    loader.load_tile(x, y, z)

    assert len(seen.tiles) == 1
    assert seen.tiles[0][3].toImage().convertToFormat(QImage.Format.Format_RGB32) == tile
    assert seen.downloads == []            # and its parent was not fetched either


def test_sparse_downloaded_tile_is_served_as_itself(app, tmp_path):
    loader = _loader(tmp_path, 'map')
    tiles = []
    loader.tile_loaded.connect(lambda x, y, z, pm: tiles.append((x, y, z)))
    reply = _reply(body=_png_bytes(QPixmap.fromImage(_sparse_tile())))
    loader.network_manager = SimpleNamespace(get=lambda request: reply)

    loader.download_tile(5442, 12420, 15)
    reply.finished.emit()

    assert tiles == [(5442, 12420, 15)]
    assert not loader.fallback_waiters


def test_satellite_placeholder_is_still_replaced_by_its_parent(app, tmp_path):
    """The check is kept for the one source that does send 'not yet available' tiles."""
    x, y, z = 11, 10, 20                   # the parent's top-right quarter: not uniform
    uniform = QPixmap(256, 256)
    uniform.fill(QColor(230, 230, 230))
    uniform.save(str(tmp_path / f"satellite_{z}_{x}_{y}.png"))
    QPixmap.fromImage(_busy_tile()).save(str(tmp_path / f"satellite_{z - 1}_{x >> 1}_{y >> 1}.png"))
    loader = _loader(tmp_path, 'satellite')
    seen = _capture(loader)

    loader.load_tile(x, y, z)

    assert len(seen.tiles) == 1
    assert not loader._looks_unavailable(seen.tiles[0][3])


# ---------------------------------------------------------------------------
# An overlay under a base layer that zooms deeper than it does
# ---------------------------------------------------------------------------

def test_overlay_past_its_deepest_level_is_cut_from_that_level(app, tmp_path):
    loader = _loader(tmp_path, 'trails')               # deepest level: 18
    assert loader.max_zoom() == 18
    QPixmap.fromImage(_busy_tile()).save(str(tmp_path / "trails_18_100_200.png"))
    seen = _capture(loader)

    loader.load_tile(401, 802, 20)                     # two levels deeper, inside tile (100, 200)

    assert [t[:3] for t in seen.tiles] == [(401, 802, 20)]
    assert seen.tiles[0][3].width() == loader.tile_size
    assert seen.downloads == []


def test_overlay_past_its_deepest_level_downloads_only_that_level(app, tmp_path):
    """z19/z20 trail tiles do not exist; asking for them was a stream of failed requests."""
    loader = _loader(tmp_path, 'trails')
    seen = _capture(loader)

    loader.load_tile(401, 802, 20)

    assert seen.downloads == [(100, 200, 18)]
    assert loader.fallback_waiters == {(100, 200, 18, 'trails'): [(401, 802, 20)]}
    assert seen.tiles == [] and seen.stand_ins == []


def test_overlay_past_its_deepest_level_stays_transparent_when_that_level_fails(app, tmp_path):
    loader = _loader(tmp_path, 'trails')
    seen = _capture(loader)
    loader.fallback_waiters[(100, 200, 18, 'trails')] = [(401, 802, 20)]
    loader._fallback_failed.add((100, 200, 18, 'trails'))

    loader._serve_fallback_waiters(100, 200, 18, 'trails')

    assert seen.downloads == []                        # no climb to z17, z16, ...
    assert [s[:3] for s in seen.stand_ins] == [(401, 802, 20)]
    assert seen.stand_ins[0][3].toImage().pixelColor(10, 10).alpha() == 0


def test_overlay_past_its_deepest_level_offline_uses_cache_or_nothing(app, tmp_path):
    loader = _loader(tmp_path, 'trails', offline=True)
    seen = _capture(loader)
    loader.load_tile(401, 802, 20)
    assert seen.downloads == [] and seen.tiles == []
    assert [s[:3] for s in seen.stand_ins] == [(401, 802, 20)]


def test_overlay_within_its_range_is_requested_directly(app, tmp_path):
    loader = _loader(tmp_path, 'trails')
    seen = _capture(loader)
    loader.load_tile(100, 200, 18)
    assert seen.downloads == [(100, 200, 18)]


# ---------------------------------------------------------------------------
# Requests and responses
# ---------------------------------------------------------------------------

def test_requests_carry_a_timeout(app, tmp_path):
    """A stalled request used to keep its tile from ever being requested again."""
    loader = _loader(tmp_path, 'map')
    requests = []
    reply = _reply()
    loader.network_manager = SimpleNamespace(get=lambda request: requests.append(request) or reply)

    loader.download_tile(1, 2, 3)

    assert requests[0].transferTimeout() == MapTileLoader.REQUEST_TIMEOUT_MS
    assert MapTileLoader.REQUEST_TIMEOUT_MS > 0


def test_timed_out_request_frees_its_slot_and_can_be_retried(app, tmp_path):
    loader = _loader(tmp_path, 'map')
    stand_ins = []
    loader.tile_placeholder.connect(lambda x, y, z, pm: stand_ins.append((x, y, z)))
    reply = _reply(error=QNetworkReply.NetworkError.OperationCanceledError)   # what a timeout reports
    gets = []
    loader.network_manager = SimpleNamespace(get=lambda request: gets.append(request) or reply)

    loader.download_tile(1, 2, 3)
    loader.offline_only = True             # keep the fallback walk from starting downloads
    reply.finished.emit()

    assert (1, 2, 3, 'map') not in loader.active_downloads
    assert stand_ins == [(1, 2, 3)]
    loader.download_tile(1, 2, 3)          # the tile can be asked for again
    assert len(gets) == 2


def test_response_that_is_not_an_image_is_a_failure_and_is_not_cached(app, tmp_path):
    """A captive-portal page answered 200 used to be written to the cache as a tile."""
    loader = _loader(tmp_path, 'map')
    seen = SimpleNamespace(tiles=[], stand_ins=[])
    loader.tile_loaded.connect(lambda x, y, z, pm: seen.tiles.append((x, y, z)))
    loader.tile_placeholder.connect(lambda x, y, z, pm: seen.stand_ins.append((x, y, z)))
    loader.offline_only = True             # keep the fallback walk from starting downloads
    reply = _reply(body=QByteArray(b"<html>Sign in to this network</html>"))

    loader.on_tile_downloaded(reply, 7, 8, 9, 'map')

    assert seen.tiles == []
    assert seen.stand_ins == [(7, 8, 9)]
    assert not list(tmp_path.glob('*.png'))
    assert (7, 8, 9, 'map') in loader._fallback_failed


def test_unwritable_cache_does_not_break_the_map(app, tmp_path):
    """A full or read-only disk raised out of the download handler."""
    loader = _loader(tmp_path / 'folder' / 'that' / 'is' / 'missing', 'map')
    tiles = []
    loader.tile_loaded.connect(lambda x, y, z, pm: tiles.append((x, y, z)))
    reply = _reply(body=_png_bytes(QPixmap.fromImage(_busy_tile())))

    loader.on_tile_downloaded(reply, 1, 2, 3, 'map')
    loader.on_tile_downloaded(reply, 1, 2, 4, 'map')

    assert tiles == [(1, 2, 3), (1, 2, 4)]   # the tiles still show
    assert loader._cache_write_failed        # and the failure was noted once


# ---------------------------------------------------------------------------
# Cache folder
# ---------------------------------------------------------------------------

def test_tiles_are_cached_in_the_user_folder_not_the_temp_folder(app, tmp_path, monkeypatch):
    home_cache = tmp_path / 'home' / '.adiat' / 'map_tile_cache'
    monkeypatch.setattr(MapTileCacheService, 'DEFAULT_CACHE_DIR', home_cache)
    monkeypatch.setattr(MapTileCacheService, 'LEGACY_CACHE_DIR', tmp_path / 'tmp' / 'adiat_map_cache')
    monkeypatch.setattr(MapTileCacheService, 'prune_in_background', classmethod(lambda cls, folder: False))

    loader = MapTileLoader()
    reply = _reply(body=_png_bytes(QPixmap.fromImage(_busy_tile())))
    loader.on_tile_downloaded(reply, 1, 2, 3, 'map')

    assert loader.cache_dir == home_cache
    assert (home_cache / 'map_3_1_2.png').exists()


def test_tiles_cached_by_older_versions_are_still_read(app, tmp_path, monkeypatch):
    """Offline users keep the tiles they cached before the folder moved."""
    legacy = tmp_path / 'tmp' / 'adiat_map_cache'
    legacy.mkdir(parents=True)
    QPixmap.fromImage(_busy_tile()).save(str(legacy / 'map_15_5442_12420.png'))
    monkeypatch.setattr(MapTileCacheService, 'DEFAULT_CACHE_DIR', tmp_path / 'home' / 'map_tile_cache')
    monkeypatch.setattr(MapTileCacheService, 'LEGACY_CACHE_DIR', legacy)
    monkeypatch.setattr(MapTileCacheService, 'prune_in_background', classmethod(lambda cls, folder: False))

    loader = MapTileLoader(offline_only=True)
    seen = _capture(loader)
    loader.load_tile(5442, 12420, 15)

    assert [t[:3] for t in seen.tiles] == [(5442, 12420, 15)]
    assert seen.stand_ins == []


def test_an_explicit_cache_folder_has_no_legacy_fallback(app, tmp_path, monkeypatch):
    legacy = tmp_path / 'tmp' / 'adiat_map_cache'
    legacy.mkdir(parents=True)
    QPixmap.fromImage(_busy_tile()).save(str(legacy / 'map_15_5442_12420.png'))
    monkeypatch.setattr(MapTileCacheService, 'DEFAULT_CACHE_DIR', tmp_path / 'home' / 'map_tile_cache')
    monkeypatch.setattr(MapTileCacheService, 'LEGACY_CACHE_DIR', legacy)
    monkeypatch.setattr(MapTileCacheService, 'prune_in_background', classmethod(lambda cls, folder: False))

    loader = MapTileLoader(offline_only=True)
    loader.cache_dir = tmp_path / 'chosen'
    seen = _capture(loader)
    loader.load_tile(5442, 12420, 15)

    assert seen.tiles == []
    assert [s[:3] for s in seen.stand_ins] == [(5442, 12420, 15)]


def test_cache_folder_is_trimmed_when_a_loader_is_created(app, tmp_path, monkeypatch):
    pruned = []
    monkeypatch.setattr(MapTileCacheService, 'DEFAULT_CACHE_DIR', tmp_path / 'map_tile_cache')
    monkeypatch.setattr(MapTileCacheService, 'LEGACY_CACHE_DIR', tmp_path / 'legacy')
    monkeypatch.setattr(MapTileCacheService, 'prune_in_background',
                        classmethod(lambda cls, folder: pruned.append(folder) or True))
    MapTileLoader()
    assert pruned == [tmp_path / 'map_tile_cache']


# ---------------------------------------------------------------------------
# Zoom for bounds
# ---------------------------------------------------------------------------

def test_zoom_for_bounds_uses_the_mercator_height_of_the_bounds(app, tmp_path):
    """Bounds exactly one z10 tile in size fit a 256 px view at z10 - at any latitude.

    The latitude span used to be divided into 180 degrees, which is only right
    at 60 N/S; at 39.5 N it understated the zoom, before a further level was
    taken off as 'margin'.
    """
    loader = _loader(tmp_path, 'map')
    x_tile, y_tile = loader.lat_lon_to_tile(39.5, -120.2, 10)
    north, west = loader.tile_to_lat_lon(x_tile, y_tile, 10)
    south, east = loader.tile_to_lat_lon(x_tile + 1, y_tile + 1, 10)
    # Just inside the tile, so rounding cannot tip the answer to z9
    pad_lat, pad_lon = (north - south) * 0.01, (east - west) * 0.01
    bounds = (south + pad_lat, north - pad_lat, west + pad_lon, east - pad_lon)

    assert loader.calculate_zoom_for_bounds(*bounds, 256, 256) == 10
    assert loader.calculate_zoom_for_bounds(*bounds, 512, 512) == 11
    # The limiting dimension decides
    assert loader.calculate_zoom_for_bounds(*bounds, 2048, 256) == 10
    assert loader.calculate_zoom_for_bounds(*bounds, 256, 2048) == 10


def test_zoom_for_bounds_survives_a_view_with_no_size(app, tmp_path):
    loader = _loader(tmp_path, 'map')
    assert loader.calculate_zoom_for_bounds(39.5, 39.6, -120.2, -120.1, 0, 0) >= 1
    assert loader.calculate_zoom_for_bounds(39.5, 39.5, -120.2, -120.2, 800, 600) == loader.max_zoom()
