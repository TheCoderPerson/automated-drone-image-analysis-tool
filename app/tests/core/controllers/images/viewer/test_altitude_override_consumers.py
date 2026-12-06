"""Every consumer of the operator's AGL override (Shift+O) actually receives it.

The override lives on AltitudeController; the Viewer exposes it as
``custom_agl_altitude_ft`` (see test_viewer_altitude_override.py). Before that
property existed each reader below guarded the read with ``hasattr`` and
silently fell back to the image's own altitude, so these tests pin each
reader to the value the operator set - and to "no override" when there is
none, including the -1 a declined prompt leaves behind.

Each consumer runs its real, unbound method against a stand-in ``self``;
the service it hands the altitude to is replaced by a recorder.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core.controllers.images.viewer.AlignImageController import AlignImageController
from core.controllers.images.viewer.AltitudeController import AltitudeController
from core.controllers.images.viewer.CoordinateController import CoordinateController
from core.controllers.images.viewer.Viewer import Viewer
from core.controllers.images.viewer.aoi.AOIController import AOIController
from core.controllers.images.viewer.exports.CalTopoExportController import CalTopoExportController
from core.controllers.images.viewer.similarity.AOISimilarityController import AOISimilarityController
from core.services.export.PdfGeneratorService import PdfGeneratorService

OVERRIDE_FT = 200.0


class _Viewer:
    """Carries the Viewer's real override property over a real AltitudeController."""

    custom_agl_altitude_ft = Viewer.custom_agl_altitude_ft

    def __init__(self, override=None):
        self.altitude_controller = AltitudeController(self)
        if override is not None:
            self.altitude_controller.custom_agl_altitude_ft = override
        self.images = [{
            'name': 'img1.jpg', 'path': '/x/img1.jpg', 'mask_path': '',
            'areas_of_interest': [{'center': (10, 20), 'radius': 5, 'area': 50}],
        }]
        self.current_image = 0
        self.use_terrain_elevation = True
        self.position_format = 'Decimal Degrees'
        self.messages = {}


# The override, and the two ways of having none: never set, and declined.
CASES = [(OVERRIDE_FT, OVERRIDE_FT), (None, None), (-1, None)]


class _Recorder:
    """Stands in for a service class; records the altitude each call receives."""

    def __init__(self):
        self.altitudes = []


# ---------------------------------------------------------------------------
# AOI geolocation (the AOI panel, the location popup, gallery)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('override, expected', CASES)
def test_aoi_gps_uses_the_override(override, expected):
    recorder = _Recorder()
    result = SimpleNamespace(latitude=38.0, longitude=-121.0, elevation_source='dem',
                             terrain_elevation_m=None, effective_agl_m=None, terrain_resolution_m=None)

    class _AOIService:
        def __init__(self, *_a, **_k):
            pass

        def calculate_gps_with_metadata(self, image, aoi, custom_alt_ft, use_terrain):
            recorder.altitudes.append(custom_alt_ft)
            return result

    controller = SimpleNamespace(parent=_Viewer(override), logger=MagicMock(),
                                 _get_aoi_service=lambda: _AOIService())
    with patch('core.controllers.images.viewer.aoi.AOIController.AOIService', _AOIService):
        info = AOIController.calculate_aoi_gps(controller, 0, return_metadata=True)

    assert info['lat'] == 38.0
    assert recorder.altitudes == [expected]


# ---------------------------------------------------------------------------
# Cursor coordinates (status bar, right-click copy)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('override, expected', CASES)
def test_cursor_coordinates_use_the_override(override, expected):
    recorder = _Recorder()

    class _AOIService:
        def estimate_pixel_gps(self, image, x, y, custom_altitude_ft=None, use_terrain=True):
            recorder.altitudes.append(custom_altitude_ft)
            return SimpleNamespace(latitude=38.0, longitude=-121.0, elevation_source=None)

    viewer = _Viewer(override)
    viewer.aoi_controller = SimpleNamespace(get_aoi_service=lambda: _AOIService())
    controller = SimpleNamespace(parent=viewer, logger=MagicMock(), tr=lambda text: text)

    coords = CoordinateController.resolve_cursor_coords(controller, 100, 200)

    assert coords[0] == 38.0
    assert recorder.altitudes == [expected]


# ---------------------------------------------------------------------------
# PDF report
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('override, expected', CASES)
def test_pdf_report_positions_aois_with_the_override(override, expected):
    recorder = _Recorder()

    class _AOIService:
        def __init__(self, *_a, **_k):
            pass

        def calculate_gps_with_custom_altitude(self, image, aoi, custom_alt_ft, use_terrain):
            recorder.altitudes.append(custom_alt_ft)
            return (38.0, -121.0)

    viewer = _Viewer(override)
    # No export snapshot: the report's own helper reads the viewer.
    service = SimpleNamespace(viewer=viewer, _image_service_cache={}, provenance=None)
    service._altitude_override = lambda: PdfGeneratorService._altitude_override(service)
    with patch('core.services.export.PdfGeneratorService.AOIService', _AOIService):
        gps = PdfGeneratorService._calculate_aoi_gps(service, viewer.images[0], viewer.images[0]['areas_of_interest'][0])

    assert gps == {'latitude': 38.0, 'longitude': -121.0}
    assert recorder.altitudes == [expected]


# ---------------------------------------------------------------------------
# CalTopo export: AOI markers, image-location markers, coverage polygons
# ---------------------------------------------------------------------------

def _caltopo(viewer):
    controller = MagicMock()
    controller.parent = viewer
    controller._use_terrain.return_value = True
    controller._duplicate_sightings.return_value = {}
    # The exporter reads the override through its own helper - from the
    # export's provenance snapshot when there is one. With none, the real
    # helper reads the viewer, which is what these tests pin.
    controller._provenance = None
    controller._altitude_override = lambda: CalTopoExportController._altitude_override(controller)
    controller._is_preparation_cancelled.return_value = False
    controller._provenance_lines.return_value = ['Exported by ADIAT (test)']
    return controller


@pytest.mark.parametrize('override, expected', CASES)
def test_caltopo_aoi_markers_use_the_override(override, expected):
    recorder = _Recorder()

    class _AOIService:
        def __init__(self, *_a, **_k):
            pass

        def calculate_gps_with_custom_altitude(self, image, aoi, custom_alt_ft, use_terrain):
            recorder.altitudes.append(custom_alt_ft)
            return (38.0, -121.0)

        def get_cached_or_representative_color(self, aoi):
            return None

    image_service = MagicMock()
    image_service.get_camera_yaw.return_value = 0.0
    viewer = _Viewer(override)
    module = 'core.controllers.images.viewer.exports.CalTopoExportController'
    with patch(f'{module}.AOIService', _AOIService), \
            patch(f'{module}.ImageService', return_value=image_service), \
            patch(f'{module}.MetaDataHelper'), \
            patch(f'{module}.LocationInfo.get_gps', return_value={'latitude': 37.9, 'longitude': -121.1}):
        markers = CalTopoExportController._prepare_markers(
            _caltopo(viewer), viewer.images, {0: {0}}, include_images=False)

    assert markers and markers[0]['lat'] == 38.0
    assert recorder.altitudes == [expected]
    # Markers no longer compute a GSD: the old fallback's value was never
    # read, so there is no second altitude consumer here to pin.
    image_service.get_average_gsd.assert_not_called()


@pytest.mark.parametrize('override, expected', CASES)
def test_caltopo_location_markers_use_the_override(override, expected):
    image_service = MagicMock()
    image_service.get_altitude_readings.side_effect = RuntimeError('recorded; stop here')
    viewer = _Viewer(override)
    module = 'core.controllers.images.viewer.exports.CalTopoExportController'
    with patch(f'{module}.ImageService', return_value=image_service), \
            patch(f'{module}.LocationInfo.get_gps', return_value={'latitude': 37.9, 'longitude': -121.1}):
        CalTopoExportController._prepare_location_markers(_caltopo(viewer), viewer.images, include_images=False)

    assert image_service.get_altitude_readings.call_args.kwargs['custom_altitude_ft'] == expected


@pytest.mark.parametrize('override, expected', CASES)
def test_caltopo_coverage_polygons_use_the_override(override, expected):
    viewer = _Viewer(override)
    module = 'core.controllers.images.viewer.exports.CalTopoExportController'
    with patch(f'{module}.CoverageExtentService') as coverage:
        coverage.return_value.calculate_coverage_extents.return_value = None
        CalTopoExportController._prepare_coverage_polygons(_caltopo(viewer), viewer.images)

    assert coverage.call_args.kwargs['custom_altitude_ft'] == expected


# ---------------------------------------------------------------------------
# Similarity: "Similar & Nearby" sort and Mark as Duplicate
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('override, expected', CASES)
def test_similarity_grouping_locates_aois_with_the_override(override, expected):
    controller = MagicMock()
    controller.parent = _Viewer(override)
    controller._thread = None
    module = 'core.controllers.images.viewer.similarity.AOISimilarityController'
    with patch(f'{module}.make_aoi_locator') as locator, \
            patch(f'{module}.SimilarityGroupingWorker'), \
            patch(f'{module}.AOISimilarityGroupingService'):
        assert AOISimilarityController.sort_by_similarity_groups(controller, 30.0, 50) is True

    assert locator.call_args.kwargs['custom_altitude_ft'] == expected


# ---------------------------------------------------------------------------
# Align Image: the starting footprint estimate
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('override, expected', CASES)
def test_align_image_estimates_the_footprint_with_the_override(override, expected):
    controller = SimpleNamespace(parent=_Viewer(override), logger=MagicMock())
    module = 'core.controllers.images.viewer.AlignImageController'
    with patch(f'{module}.CoverageExtentService') as coverage:
        coverage.return_value.get_image_fov_corners.return_value = [(0, 0)] * 4
        AlignImageController._get_estimated_corners(
            controller, {'path': '/x/img1.jpg'}, {'latitude': 38.0, 'longitude': -121.0})

    assert coverage.call_args.kwargs['custom_altitude_ft'] == expected
