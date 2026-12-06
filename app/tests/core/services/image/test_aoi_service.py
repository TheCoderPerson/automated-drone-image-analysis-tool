"""
Comprehensive tests for AOIService.

Tests AOI geospatial calculations and color extraction.
"""

import math
import pytest
import numpy as np
import cv2
import tempfile
import os
from unittest.mock import patch, MagicMock
from core.services.image.AOIService import AOIService
from helpers.PhotogrammetryHelper import (
    local_enu_to_gps, build_camera_matrix, project_pixel_to_plane,
)


@pytest.fixture
def sample_image_data():
    """Sample image metadata."""
    return {
        'path': 'test_image.jpg',
        'mask_path': 'test_mask.tif',
        'lat': 37.7749,
        'lon': -122.4194
    }


@pytest.fixture
def sample_aoi():
    """Sample AOI data."""
    return {
        'center': (100, 100),
        'radius': 20,
        'area': 400,
        'detected_pixels': [(95, 95), (96, 96), (97, 97)]
    }


def test_aoi_service_initialization(sample_image_data):
    """Test AOIService initialization."""
    with patch('core.services.image.AOIService.ImageService'):
        service = AOIService(sample_image_data)
        assert service.image_service is not None


def test_aoi_service_with_preloaded_image(sample_image_data):
    """Test AOIService with preloaded image array."""
    test_img = np.zeros((200, 200, 3), dtype=np.uint8)

    with patch('core.services.image.AOIService.ImageService'):
        service = AOIService(sample_image_data, img_array=test_img)
        assert service.image_service is not None


def test_aoi_service_reuses_provided_image_service(sample_image_data):
    """When an ImageService is supplied it is reused as-is, with no new
    ImageService constructed (avoids a redundant per-transition decode +
    metadata read)."""
    existing = MagicMock()
    with patch('core.services.image.AOIService.ImageService') as MockImageService:
        service = AOIService(sample_image_data, image_service=existing)

    assert service.image_service is existing
    MockImageService.assert_not_called()


def test_estimate_aoi_gps(sample_image_data, sample_aoi):
    """Test estimating AOI GPS coordinates."""
    with patch('core.services.image.AOIService.ImageService') as MockImageService, \
            patch('helpers.MetaDataHelper.MetaDataHelper.get_exif_data_piexif') as mock_exif, \
            patch('helpers.LocationInfo.LocationInfo.get_gps') as mock_gps:

        # Mock EXIF and GPS data
        mock_exif.return_value = {}
        mock_gps.return_value = {'latitude': 37.7749, 'longitude': -122.4194}

        # Mock ImageService
        mock_service = MagicMock()
        mock_service.get_camera_yaw.return_value = 0.0
        mock_service.get_camera_pitch.return_value = -90.0
        mock_service.get_relative_altitude.return_value = 100.0
        mock_service.get_camera_intrinsics.return_value = {
            'focal_length_mm': 24.0,
            'sensor_width_mm': 23.5,
            'sensor_height_mm': 15.6
        }
        mock_service.img_array = np.zeros((200, 200, 3), dtype=np.uint8)
        MockImageService.return_value = mock_service

        service = AOIService(sample_image_data)
        result = service.estimate_aoi_gps(sample_image_data, sample_aoi)

        # Result should be AOIGPSResult or None (new return type)
        if result is not None:
            assert hasattr(result, 'latitude')
            assert hasattr(result, 'longitude')
            assert hasattr(result, 'elevation_source')


def test_estimate_aoi_gps_prefers_user_corrected_position(sample_image_data, sample_aoi):
    """A user-corrected position (dragged marker) overrides every estimate
    without touching metadata, terrain, or the image itself."""
    with patch('core.services.image.AOIService.ImageService'):
        service = AOIService(sample_image_data)
        aoi = dict(sample_aoi, user_latitude=36.123456, user_longitude=-118.654321)
        result = service.estimate_aoi_gps(sample_image_data, aoi)
        assert result is not None
        assert result.latitude == pytest.approx(36.123456)
        assert result.longitude == pytest.approx(-118.654321)
        assert result.elevation_source == 'user'


def test_estimate_aoi_gps_ignores_malformed_user_position(sample_image_data, sample_aoi):
    """A malformed override falls through to the normal estimate path."""
    with patch('core.services.image.AOIService.ImageService'), \
            patch('helpers.MetaDataHelper.MetaDataHelper.get_exif_data_piexif') as mock_exif, \
            patch('helpers.LocationInfo.LocationInfo.get_gps') as mock_gps:
        mock_exif.return_value = {}
        mock_gps.return_value = None  # normal path bails out with None
        service = AOIService(sample_image_data)
        aoi = dict(sample_aoi, user_latitude='not-a-number', user_longitude='nope')
        assert service.estimate_aoi_gps(sample_image_data, aoi) is None


def test_get_aoi_representative_color(sample_image_data, sample_aoi):
    """Test getting representative color for an AOI."""
    test_img = np.zeros((200, 200, 3), dtype=np.uint8)
    test_img[95:105, 95:105] = [100, 150, 200]  # Colored region

    with patch('core.services.image.AOIService.ImageService') as MockImageService:
        mock_service = MagicMock()
        mock_service.img_array = test_img
        MockImageService.return_value = mock_service

        service = AOIService(sample_image_data, img_array=test_img)
        color_result = service.get_aoi_representative_color(sample_aoi)

        if color_result:
            assert 'rgb' in color_result
            assert 'hex' in color_result
            assert 'hue_degrees' in color_result


def test_get_cached_or_representative_color_prefers_cache(sample_image_data):
    """When the AOI carries color_info, it is used verbatim and no recompute occurs."""
    with patch('core.services.image.AOIService.ImageService'):
        service = AOIService(sample_image_data)

    aoi = {
        'center': (100, 100),
        'radius': 20,
        'color_info': {'rgb': [0, 85, 255], 'hex': '#0055ff', 'hue_degrees': 220.0},
    }

    with patch.object(service, 'get_aoi_representative_color') as mock_compute:
        result = service.get_cached_or_representative_color(aoi)

    assert result == {'rgb': (0, 85, 255), 'hex': '#0055ff', 'hue_degrees': 220}
    mock_compute.assert_not_called()


def test_get_cached_or_representative_color_falls_back_to_compute(sample_image_data, sample_aoi):
    """Without cached color_info, fall back to the live representative-color calc."""
    with patch('core.services.image.AOIService.ImageService'):
        service = AOIService(sample_image_data)

    computed = {'rgb': (255, 0, 101), 'hex': '#ff0065', 'hue_degrees': 336}
    with patch.object(service, 'get_aoi_representative_color', return_value=computed) as mock_compute:
        result = service.get_cached_or_representative_color(sample_aoi)

    assert result == computed
    mock_compute.assert_called_once_with(sample_aoi)


def test_calculate_gps_with_custom_altitude(sample_image_data, sample_aoi):
    """Test calculating GPS with custom altitude override."""
    with patch('core.services.image.AOIService.ImageService') as MockImageService, \
            patch('helpers.MetaDataHelper.MetaDataHelper.get_exif_data_piexif') as mock_exif, \
            patch('helpers.LocationInfo.LocationInfo.get_gps') as mock_gps:

        mock_exif.return_value = {}
        mock_gps.return_value = {'latitude': 37.7749, 'longitude': -122.4194}

        mock_service = MagicMock()
        mock_service.get_camera_yaw.return_value = 0.0
        mock_service.get_camera_pitch.return_value = -90.0
        mock_service.get_relative_altitude.return_value = 100.0
        mock_service.get_camera_intrinsics.return_value = {
            'focal_length_mm': 24.0,
            'sensor_width_mm': 23.5,
            'sensor_height_mm': 15.6
        }
        mock_service.img_array = np.zeros((200, 200, 3), dtype=np.uint8)
        MockImageService.return_value = mock_service

        service = AOIService(sample_image_data)
        result = service.calculate_gps_with_custom_altitude(
            sample_image_data,
            sample_aoi,
            custom_altitude_ft=328.084  # 100 meters in feet
        )

        # Returns tuple (lat, lon) for backward compatibility
        assert result is None or (isinstance(result, tuple) and len(result) == 2)


def test_estimate_pixel_gps_routes_through_the_aoi_path(sample_image_data):
    """Cursor GPS resolves through the same code path as AOI geolocation."""
    with patch('core.services.image.AOIService.ImageService'):
        service = AOIService(sample_image_data)

    with patch.object(service, 'calculate_gps_with_metadata',
                      return_value='sentinel') as mock_calc:
        result = service.estimate_pixel_gps(
            sample_image_data, 123.6, 45.2, custom_altitude_ft=250, use_terrain=False)

    assert result == 'sentinel'
    mock_calc.assert_called_once_with(
        sample_image_data, {'center': (124, 45)}, 250, False)


def test_estimate_aoi_gps_with_terrain_disabled(sample_image_data, sample_aoi):
    """Test AOI GPS estimation with terrain explicitly disabled."""
    with patch('core.services.image.AOIService.ImageService') as MockImageService, \
            patch('helpers.MetaDataHelper.MetaDataHelper.get_exif_data_piexif') as mock_exif, \
            patch('helpers.LocationInfo.LocationInfo.get_gps') as mock_gps:

        mock_exif.return_value = {}
        mock_gps.return_value = {'latitude': 37.7749, 'longitude': -122.4194}

        mock_service = MagicMock()
        mock_service.get_camera_yaw.return_value = 0.0
        mock_service.get_camera_pitch.return_value = -90.0
        mock_service.get_relative_altitude.return_value = 100.0
        mock_service.get_camera_intrinsics.return_value = {
            'focal_length_mm': 24.0,
            'sensor_width_mm': 23.5,
            'sensor_height_mm': 15.6
        }
        mock_service.img_array = np.zeros((200, 200, 3), dtype=np.uint8)
        MockImageService.return_value = mock_service

        service = AOIService(sample_image_data)
        result = service.estimate_aoi_gps(sample_image_data, sample_aoi, use_terrain=False)

        # Result should be AOIGPSResult or None
        if result:
            assert hasattr(result, 'elevation_source')
            assert result.elevation_source == 'flat'


def test_calculate_gps_with_metadata(sample_image_data, sample_aoi):
    """Test calculating GPS with full metadata result."""
    with patch('core.services.image.AOIService.ImageService') as MockImageService, \
            patch('helpers.MetaDataHelper.MetaDataHelper.get_exif_data_piexif') as mock_exif, \
            patch('helpers.LocationInfo.LocationInfo.get_gps') as mock_gps:

        mock_exif.return_value = {}
        mock_gps.return_value = {'latitude': 37.7749, 'longitude': -122.4194}

        mock_service = MagicMock()
        mock_service.get_camera_yaw.return_value = 0.0
        mock_service.get_camera_pitch.return_value = -90.0
        mock_service.get_relative_altitude.return_value = 100.0
        mock_service.get_camera_intrinsics.return_value = {
            'focal_length_mm': 24.0,
            'sensor_width_mm': 23.5,
            'sensor_height_mm': 15.6
        }
        mock_service.img_array = np.zeros((200, 200, 3), dtype=np.uint8)
        MockImageService.return_value = mock_service

        service = AOIService(sample_image_data)
        result = service.calculate_gps_with_metadata(
            sample_image_data,
            sample_aoi,
            use_terrain=False
        )

        if result:
            assert hasattr(result, 'latitude')
            assert hasattr(result, 'longitude')
            assert hasattr(result, 'elevation_source')
            assert hasattr(result, 'effective_agl_m')


def test_get_aoi_gps_with_metadata(sample_image_data, sample_aoi):
    """Test getting AOI GPS with full metadata dict."""
    with patch('core.services.image.AOIService.ImageService') as MockImageService, \
            patch('helpers.MetaDataHelper.MetaDataHelper.get_exif_data_piexif') as mock_exif, \
            patch('helpers.LocationInfo.LocationInfo.get_gps') as mock_gps:

        mock_exif.return_value = {}
        mock_gps.return_value = {'latitude': 37.7749, 'longitude': -122.4194}

        mock_service = MagicMock()
        mock_service.get_camera_yaw.return_value = 0.0
        mock_service.get_camera_pitch.return_value = -90.0
        mock_service.get_relative_altitude.return_value = 100.0
        mock_service.get_camera_intrinsics.return_value = {
            'focal_length_mm': 24.0,
            'sensor_width_mm': 23.5,
            'sensor_height_mm': 15.6
        }
        mock_service.img_array = np.zeros((200, 200, 3), dtype=np.uint8)
        MockImageService.return_value = mock_service

        service = AOIService(sample_image_data)
        result = service.get_aoi_gps_with_metadata(
            sample_image_data,
            sample_aoi,
            aoi_index=0,
            use_terrain=False
        )

        if result:
            assert 'latitude' in result
            assert 'longitude' in result
            assert 'aoi_index' in result
            assert 'elevation_source' in result
            assert result['aoi_index'] == 0


def test_is_terrain_available():
    """Test terrain availability check."""
    with patch('core.services.image.AOIService._get_terrain_service') as mock_get_terrain:
        # Test when terrain service is not available
        mock_get_terrain.return_value = None
        assert not AOIService.is_terrain_available()

        # Test when terrain service is available and enabled
        mock_service = MagicMock()
        mock_service.enabled = True
        mock_get_terrain.return_value = mock_service
        assert AOIService.is_terrain_available()

        # Test when terrain service is available but disabled
        mock_service.enabled = False
        assert not AOIService.is_terrain_available()


def test_get_terrain_service_applies_offline_only_setting():
    """_get_terrain_service must push the app 'Offline Only' preference onto the
    terrain singleton so DEM/geoid downloads are suppressed while offline."""
    import core.services.image.AOIService as aoi_module
    from core.services.image.AOIService import _get_terrain_service

    fake_service = MagicMock()
    original = aoi_module._terrain_service
    try:
        aoi_module._terrain_service = fake_service
        with patch('core.services.SettingsService.SettingsService') as mock_settings_cls:
            settings = mock_settings_cls.return_value

            settings.get_bool_setting.return_value = True
            svc = _get_terrain_service()
            assert svc is fake_service
            assert fake_service.offline_only is True
            settings.get_bool_setting.assert_called_with('OfflineOnly', False)

            # Toggling the preference is reflected on the next fetch (runtime change).
            settings.get_bool_setting.return_value = False
            _get_terrain_service()
            assert fake_service.offline_only is False
    finally:
        aoi_module._terrain_service = original


class TestSharedTerrainServiceFollowsTheElevationSource:
    """Changing the DEM source in Preferences reaches the shared instance.

    It used to be built once per run, so a provider or local-3DEP change
    reached only Preferences' own copy and the viewer kept answering from
    the old source until restart.
    """

    @pytest.fixture
    def fresh(self, monkeypatch):
        import core.services.image.AOIService as aoi_module
        settings = {'TerrainProviderId': 'terrarium',
                    'Terrain3DEPManifestPath': '', 'Terrain3DEPTilesDir': ''}
        fake_settings = MagicMock()
        fake_settings.get_setting.side_effect = lambda key, default=None: settings.get(key, default)
        fake_settings.get_bool_setting.side_effect = lambda key, default=False: default
        monkeypatch.setattr('core.services.SettingsService.SettingsService',
                            lambda: fake_settings)
        built = []

        def build():
            service = MagicMock(name=f'terrain{len(built)}')
            built.append(service)
            return service

        monkeypatch.setattr('core.services.terrain.TerrainService', build)
        monkeypatch.setattr(aoi_module, '_terrain_service', None)
        monkeypatch.setattr(aoi_module, '_terrain_service_built_for', None)
        return aoi_module, settings, built

    def test_one_instance_while_the_source_is_unchanged(self, fresh):
        aoi_module, _settings, built = fresh
        first = aoi_module._get_terrain_service()
        assert aoi_module._get_terrain_service() is first
        assert len(built) == 1

    @pytest.mark.parametrize('key, value', [
        ('TerrainProviderId', 'usgs_3dep_local'),
        ('Terrain3DEPManifestPath', '/data/3dep/manifest.csv'),
        ('Terrain3DEPTilesDir', '/data/3dep/tiles'),
    ])
    def test_a_changed_source_builds_a_new_instance(self, fresh, key, value):
        aoi_module, settings, built = fresh
        first = aoi_module._get_terrain_service()

        settings[key] = value
        second = aoi_module._get_terrain_service()

        assert second is not first
        assert len(built) == 2
        assert aoi_module._get_terrain_service() is second

    def test_the_replaced_instance_is_closed(self, fresh):
        """Its open DEM datasets and HTTP session are released then, not
        whenever the garbage collector gets to them."""
        aoi_module, settings, _built = fresh
        first = aoi_module._get_terrain_service()

        settings['TerrainProviderId'] = 'usgs_3dep_local'
        second = aoi_module._get_terrain_service()
        aoi_module._get_terrain_service()

        first.close.assert_called_once_with()
        second.close.assert_not_called()

    def test_an_unchanged_source_closes_nothing(self, fresh):
        aoi_module, _settings, _built = fresh
        first = aoi_module._get_terrain_service()
        aoi_module._get_terrain_service()

        first.close.assert_not_called()

    def test_a_failed_close_still_returns_the_new_instance(self, fresh):
        aoi_module, settings, _built = fresh
        first = aoi_module._get_terrain_service()
        first.close.side_effect = OSError('dataset already gone')

        settings['TerrainProviderId'] = 'usgs_3dep_local'
        second = aoi_module._get_terrain_service()

        assert second is not None and second is not first
        assert aoi_module._get_terrain_service() is second

    def test_an_injected_instance_is_kept(self, fresh):
        """No record of what it was built from: trusted as it is."""
        aoi_module, settings, built = fresh
        injected = MagicMock()
        aoi_module._terrain_service = injected

        settings['TerrainProviderId'] = 'usgs_3dep_local'

        assert aoi_module._get_terrain_service() is injected
        assert built == []


def test_get_terrain_service_info():
    """Test getting terrain service info."""
    with patch('core.services.image.AOIService._get_terrain_service') as mock_get_terrain:
        # Test when terrain service is not available
        mock_get_terrain.return_value = None
        assert AOIService.get_terrain_service_info() is None

        # Test when terrain service is available
        mock_service = MagicMock()
        mock_service.get_service_info.return_value = {
            'enabled': True,
            'zoom_level': 12,
            'provider': 'Test Provider'
        }
        mock_get_terrain.return_value = mock_service
        info = AOIService.get_terrain_service_info()
        assert info is not None
        assert 'enabled' in info


def test_aoi_gps_result_to_tuple(sample_image_data, sample_aoi):
    """Test AOIGPSResult to_tuple method for backward compatibility."""
    with patch('core.services.image.AOIService.ImageService') as MockImageService, \
            patch('helpers.MetaDataHelper.MetaDataHelper.get_exif_data_piexif') as mock_exif, \
            patch('helpers.LocationInfo.LocationInfo.get_gps') as mock_gps:

        mock_exif.return_value = {}
        mock_gps.return_value = {'latitude': 37.7749, 'longitude': -122.4194}

        mock_service = MagicMock()
        mock_service.get_camera_yaw.return_value = 0.0
        mock_service.get_camera_pitch.return_value = -90.0
        mock_service.get_relative_altitude.return_value = 100.0
        mock_service.get_camera_intrinsics.return_value = {
            'focal_length_mm': 24.0,
            'sensor_width_mm': 23.5,
            'sensor_height_mm': 15.6
        }
        mock_service.img_array = np.zeros((200, 200, 3), dtype=np.uint8)
        MockImageService.return_value = mock_service

        service = AOIService(sample_image_data)
        result = service.estimate_aoi_gps(sample_image_data, sample_aoi, use_terrain=False)

        if result:
            tuple_result = result.to_tuple()
            assert isinstance(tuple_result, tuple)
            assert len(tuple_result) == 2
            assert tuple_result == (result.latitude, result.longitude)


def test_calculate_ground_position_nadir_no_roll_returns_drone_position():
    """At pitch=-90 with center pixel and no roll, ray hits ground directly under drone."""
    drone_lat, drone_lon = 37.0, -120.0
    altitude = 500.0
    img_w, img_h = 8000, 6000
    cx, cy = img_w / 2.0, img_h / 2.0

    result = AOIService._calculate_ground_position(
        drone_lat, drone_lon,
        cx, cy,  # center pixel
        cx, cy,
        img_w, img_h,
        focal_mm=50.0, sensor_w_mm=36.0, sensor_h_mm=24.0,
        altitude_m=altitude,
        pitch_deg=-90.0, yaw_deg=0.0,
    )
    assert result is not None
    lat, lon = result
    assert pytest.approx(lat, abs=1e-5) == drone_lat
    assert pytest.approx(lon, abs=1e-5) == drone_lon


def test_calculate_ground_position_left_outward_roll_pushes_west_at_north_heading():
    """Cam 0 (+22.5° roll, plane heading north) hits ground ~h*tan(22.5°) WEST of drone."""
    drone_lat, drone_lon = 37.0, -120.0
    altitude = 500.0
    img_w, img_h = 8000, 6000
    cx, cy = img_w / 2.0, img_h / 2.0

    result = AOIService._calculate_ground_position(
        drone_lat, drone_lon,
        cx, cy,
        cx, cy,
        img_w, img_h,
        focal_mm=50.0, sensor_w_mm=36.0, sensor_h_mm=24.0,
        altitude_m=altitude,
        pitch_deg=-90.0, yaw_deg=0.0,
        roll_deg=22.5,
    )
    assert result is not None
    lat, lon = result
    expected_offset_m = altitude * math.tan(math.radians(22.5))  # ~207.1 m
    actual_offset_m = (drone_lon - lon) * 111320 * math.cos(math.radians(drone_lat))
    assert pytest.approx(lat, abs=1e-5) == drone_lat  # heading north → no N/S drift
    assert pytest.approx(actual_offset_m, rel=0.01) == expected_offset_m


def test_calculate_ground_position_right_outward_roll_pushes_east_at_north_heading():
    """Cam 1 (-22.5° roll, plane heading north) hits ground ~h*tan(22.5°) EAST of drone."""
    drone_lat, drone_lon = 37.0, -120.0
    altitude = 500.0
    img_w, img_h = 8000, 6000
    cx, cy = img_w / 2.0, img_h / 2.0

    result = AOIService._calculate_ground_position(
        drone_lat, drone_lon,
        cx, cy,
        cx, cy,
        img_w, img_h,
        focal_mm=50.0, sensor_w_mm=36.0, sensor_h_mm=24.0,
        altitude_m=altitude,
        pitch_deg=-90.0, yaw_deg=0.0,
        roll_deg=-22.5,
    )
    assert result is not None
    lat, lon = result
    expected_offset_m = altitude * math.tan(math.radians(22.5))
    actual_offset_m = (lon - drone_lon) * 111320 * math.cos(math.radians(drone_lat))
    assert pytest.approx(lat, abs=1e-5) == drone_lat
    assert pytest.approx(actual_offset_m, rel=0.01) == expected_offset_m


# --- Manual FOV alignment (refined) path ---

_ALIGN_ORIGIN_LAT = 39.5
_ALIGN_ORIGIN_LON = -105.5


def _align_corner(east, north):
    return local_enu_to_gps(east, north, _ALIGN_ORIGIN_LAT, _ALIGN_ORIGIN_LON)


def _align_rectangular_corners():
    """TL, TR, BR, BL of a north-up rectangular footprint."""
    return [
        _align_corner(-100.0, 75.0),
        _align_corner(100.0, 75.0),
        _align_corner(100.0, -75.0),
        _align_corner(-100.0, -75.0),
    ]


@pytest.fixture
def aligned_image_data():
    return {
        'path': 'aligned_image.jpg',
        'width': 4000,
        'height': 3000,
        'fov_alignment': {
            'corners': _align_rectangular_corners(),
            'tie_points': [],
            'rotation': 0.0,
        },
    }


def test_refined_path_used_for_aligned_image(aligned_image_data):
    """An image with fov_alignment uses the homography path, not ray-cast."""
    with patch('core.services.image.AOIService.ImageService'):
        service = AOIService(aligned_image_data)
        result = service.estimate_aoi_gps(aligned_image_data, {'center': (2000, 1500)})

    assert result is not None
    assert result.elevation_source == 'refined'
    # Centre pixel of a rectangular footprint maps to the centroid.
    assert pytest.approx(result.latitude, abs=1e-6) == _ALIGN_ORIGIN_LAT
    assert pytest.approx(result.longitude, abs=1e-6) == _ALIGN_ORIGIN_LON


def test_refined_path_maps_corner_pixel(aligned_image_data):
    """Pixel corner (0,0) maps to the top-left aligned GPS corner."""
    with patch('core.services.image.AOIService.ImageService'):
        service = AOIService(aligned_image_data)
        result = service.estimate_aoi_gps(aligned_image_data, {'center': (0, 0)})

    assert result is not None
    assert result.elevation_source == 'refined'
    expected_lat, expected_lon = aligned_image_data['fov_alignment']['corners'][0]
    assert pytest.approx(result.latitude, abs=1e-6) == expected_lat
    assert pytest.approx(result.longitude, abs=1e-6) == expected_lon


def test_degenerate_alignment_returns_none(aligned_image_data):
    """A degenerate alignment quad returns None so the caller can fall back."""
    with patch('core.services.image.AOIService.ImageService'):
        service = AOIService(aligned_image_data)
        bad = {'corners': [(_ALIGN_ORIGIN_LAT, _ALIGN_ORIGIN_LON)] * 4,
               'tie_points': [], 'rotation': 0.0}
        result = service._estimate_aoi_gps_from_alignment(
            aligned_image_data, {'center': (10, 10)}, bad
        )
    assert result is None


def test_refined_path_uses_dem_resection():
    """End-to-end: DEM resection recovers a known AOI position.

    Corners are forward-generated by ray-casting a known camera's image
    corners onto a non-planar (saddle) terrain, so the correspondences are
    consistent with a real camera and the pose solve is well-conditioned.
    """
    width, height = 4000, 3000
    camera_matrix = build_camera_matrix(24.0, 23.5, 15.6, width, height)

    # Known nadir camera 300 m above the origin.
    rotation = np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]])
    center = np.array([[0.0], [0.0], [300.0]])
    rvec, _ = cv2.Rodrigues(rotation)
    tvec = -rotation @ center

    def elev_fn(lat, lon):
        # Saddle surface - non-planar so the recovered pose is well-conditioned.
        return 100.0 + (lat - _ALIGN_ORIGIN_LAT) * (lon - _ALIGN_ORIGIN_LON) * 8.0e6

    def ray_to_terrain(u, v):
        plane_z = 100.0
        lat = lon = None
        for _ in range(8):
            hit = project_pixel_to_plane(rvec, tvec, camera_matrix, u, v, plane_z)
            lat, lon = local_enu_to_gps(hit[0], hit[1], _ALIGN_ORIGIN_LAT, _ALIGN_ORIGIN_LON)
            plane_z = elev_fn(lat, lon)
        return lat, lon

    corners = [ray_to_terrain(u, v) for u, v in
               [(0, 0), (width, 0), (width, height), (0, height)]]
    true_lat, true_lon = ray_to_terrain(2000, 1500)

    image_data = {
        'path': 'aligned.jpg', 'width': width, 'height': height,
        'fov_alignment': {'corners': corners, 'tie_points': [], 'rotation': 0.0},
    }

    def fake_elevation(lat, lon):
        result = MagicMock()
        result.source = 'terrain'
        result.elevation_m = elev_fn(lat, lon)
        return result

    terrain = MagicMock()
    terrain.enabled = True
    terrain.get_elevation.side_effect = fake_elevation

    with patch('core.services.image.AOIService.ImageService') as MockImageService, \
            patch('core.services.image.AOIService._get_terrain_service', return_value=terrain):
        mock_service = MagicMock()
        mock_service.get_camera_intrinsics.return_value = {
            'focal_length_mm': 24.0,
            'sensor_width_mm': 23.5,
            'sensor_height_mm': 15.6,
        }
        MockImageService.return_value = mock_service
        service = AOIService(image_data)
        result = service.estimate_aoi_gps(image_data, {'center': (2000, 1500)})

    assert result is not None
    assert result.elevation_source == 'refined_terrain'
    assert result.latitude == pytest.approx(true_lat, abs=1e-4)
    assert result.longitude == pytest.approx(true_lon, abs=1e-4)


def test_refined_path_falls_back_to_homography_without_terrain(aligned_image_data):
    """With terrain unavailable the refined path uses the planar homography."""
    with patch('core.services.image.AOIService.ImageService'), \
            patch('core.services.image.AOIService._get_terrain_service', return_value=None):
        service = AOIService(aligned_image_data)
        result = service.estimate_aoi_gps(aligned_image_data, {'center': (2000, 1500)})

    assert result is not None
    assert result.elevation_source == 'refined'


# ---------------------------------------------------------------------------
# Effective-AGL cross-check (guards against the geoid/ASL datum short-throw bug)
# ---------------------------------------------------------------------------

def _make_aoi_service():
    with patch('core.services.image.AOIService.ImageService'):
        return AOIService({'path': 'x.jpg', 'mask_path': ''})


def test_select_effective_agl_uses_absolute_when_agrees():
    """When the absolute and relief AGL estimates agree, the precise absolute
    (e.g. RTK) value is used."""
    svc = _make_aoi_service()
    dt = MagicMock(elevation_m=306.0)
    # |65 - 61| = 4 <= max(0.15*61, 8) = 9.15 -> use absolute
    assert svc._select_effective_agl(65.0, 61.0, 61.0, -26.5, dt, 306.0) == 65.0


def test_select_effective_agl_falls_back_to_relief_on_bad_geoid():
    """A bad geoid makes the absolute estimate diverge; relief must win so the
    AOI is not thrown systematically short."""
    svc = _make_aoi_service()
    dt = MagicMock(elevation_m=306.2)
    # |41 - 61| = 20 > tol -> use relief
    assert svc._select_effective_agl(41.0, 61.0, 61.0, -1.55, dt, 306.2) == 61.0


def test_select_effective_agl_rejects_orthometric_asl_double_correction():
    """The symmetric failure: an orthometric ASL double-corrected too high must
    also fall back to relief rather than throw the AOI too far."""
    svc = _make_aoi_service()
    dt = MagicMock(elevation_m=306.0)
    assert svc._select_effective_agl(90.0, 61.0, 61.0, -26.5, dt, 306.0) == 61.0


def test_select_effective_agl_missing_estimates():
    svc = _make_aoi_service()
    dt = MagicMock(elevation_m=306.0)
    assert svc._select_effective_agl(None, 61.0, 61.0, -26.5, dt, 306.0) == 61.0
    assert svc._select_effective_agl(41.0, None, 61.0, -26.5, dt, 306.0) == 41.0
    assert svc._select_effective_agl(None, None, 61.0, -26.5, dt, 306.0) == 61.0
    assert svc._select_effective_agl(None, None, 0, -26.5, dt, 306.0) == 1.0


def _terrain_mock(geoid_n, ground_elev=306.2):
    """Flat-terrain mock: drone-ground == aoi-ground, so relief AGL == reported."""
    ts = MagicMock()
    ts.enabled = True

    def get_elev(lat, lon, offline_only=False):
        return MagicMock(source='terrain', elevation_m=ground_elev, resolution_m=1.0)

    ts.get_elevation.side_effect = get_elev
    ts.get_geoid_undulation.return_value = geoid_n
    return ts


def _image_service_mock():
    ms = MagicMock()
    ms.get_camera_yaw.return_value = 285.5
    ms.get_camera_pitch.return_value = -75.0
    ms.get_gimbal_roll.return_value = 0.0
    ms.get_relative_altitude.return_value = 61.0
    ms.get_asl_altitude.return_value = 345.7
    ms.get_gps_altitude.return_value = 345.7
    ms.get_camera_intrinsics.return_value = {
        'focal_length_mm': 12.3, 'sensor_width_mm': 17.30, 'sensor_height_mm': 13.00,
    }
    ms.img_array = np.zeros((3956, 5280, 3), dtype=np.uint8)
    return ms


def _run_estimate_with_terrain(geoid_n):
    img = {'path': 'x.jpg', 'mask_path': ''}
    aoi = {'center': (2640, 2400), 'radius': 20}
    with patch('core.services.image.AOIService.ImageService') as MockIS, \
            patch('helpers.MetaDataHelper.MetaDataHelper.get_exif_data_piexif', return_value={}), \
            patch('helpers.LocationInfo.LocationInfo.get_gps',
                  return_value={'latitude': 30.6537, 'longitude': -97.9521}), \
            patch('core.services.image.AOIService._get_terrain_service',
                  return_value=_terrain_mock(geoid_n)):
        MockIS.return_value = _image_service_mock()
        service = AOIService(img)
        return service.estimate_aoi_gps(img, aoi, use_terrain=True)


def test_terrain_agl_bad_geoid_falls_back_to_relief_end_to_end():
    """Regression: even with the old broken geoid (~-1.55 m), the terrain path
    must not shrink effective AGL to ~41 m; the cross-check keeps it near the
    reported 61 m so the AOI cannot smear."""
    res = _run_estimate_with_terrain(geoid_n=-1.55)
    assert res is not None
    assert res.elevation_source == 'terrain'
    assert abs(res.effective_agl_m - 61.0) < 3.0


def test_terrain_agl_good_geoid_uses_absolute_end_to_end():
    """With a correct geoid the absolute (RTK) estimate ~66 m agrees with relief
    and is used."""
    res = _run_estimate_with_terrain(geoid_n=-26.5)
    assert res is not None
    assert res.elevation_source == 'terrain'
    assert abs(res.effective_agl_m - 66.0) < 3.0


def test_terrain_agl_equals_reported_on_flat_terrain():
    """On flat terrain the effective AGL must equal the reported AGL regardless
    of which branch is chosen."""
    res = _run_estimate_with_terrain(geoid_n=-26.5)
    assert res is not None
    # reported 61, RTK-implied 66; both within a few metres of reported on flat ground
    assert abs(res.effective_agl_m - 61.0) < 6.0


def test_bare_aoi_service_opens_its_image_without_pixels(tmp_path):
    """Built without an ImageService, AOIService must not decode the frame up front.

    Most callers want an AOI's position - metadata and the frame size - and a
    48 MP decode for that cost ~175 ms per call. The colour path still gets
    pixels: they load on first use.
    """
    path = str(tmp_path / "frame.jpg")
    cv2.imwrite(path, np.full((60, 80, 3), (0, 0, 255), dtype=np.uint8))
    service = AOIService({'path': path, 'mask_path': ''})

    assert service.image_service.pixels_loaded is False
    assert service.get_aoi_representative_color({'center': (40, 30), 'radius': 5}) is not None
    assert service.image_service.pixels_loaded is True


def test_estimate_aoi_gps_with_deferred_service_never_decodes(sample_image_data, sample_aoi):
    """A metadata-only ImageService answers the image size from the header."""
    from unittest.mock import PropertyMock
    with patch('helpers.MetaDataHelper.MetaDataHelper.get_exif_data_piexif', return_value={}), \
            patch('helpers.LocationInfo.LocationInfo.get_gps',
                  return_value={'latitude': 37.7749, 'longitude': -122.4194}):
        deferred = MagicMock()
        deferred.pixels_loaded = False
        deferred.get_image_size.return_value = (200, 200)
        type(deferred).img_array = PropertyMock(side_effect=AssertionError("decoded the image"))
        deferred.get_camera_yaw.return_value = 0.0
        deferred.get_camera_pitch.return_value = -90.0
        deferred.get_gimbal_roll.return_value = 0.0
        deferred.get_relative_altitude.return_value = 100.0
        deferred.get_asl_altitude.return_value = None
        deferred.get_gps_altitude.return_value = None
        deferred.get_camera_intrinsics.return_value = {
            'focal_length_mm': 24.0, 'sensor_width_mm': 23.5, 'sensor_height_mm': 15.6}

        service = AOIService(sample_image_data, image_service=deferred)
        result = service.estimate_aoi_gps(sample_image_data, sample_aoi, use_terrain=False)

        assert result is not None
        deferred.get_image_size.assert_called_once()


# ---------------------------------------------------------------------------
# detection_radius_px: the stored radius includes the analysis padding
# ---------------------------------------------------------------------------

_CONTOUR = [[100, 100], [106, 100], [106, 106], [100, 106]]


def test_detection_radius_removes_the_analysis_padding():
    """The detector stores min-enclosing-circle radius + the run's "AOI
    radius". A 6 px object analysed with the default 15 px padding was
    measured as 36 px wide."""
    aoi = {'radius': 18, 'contour': _CONTOUR}

    assert AOIService.detection_radius_px(aoi, 15) == pytest.approx(3.0)


def test_detection_radius_accepts_the_padding_as_stored_in_settings():
    """Settings read back from ADIAT_Data.xml can carry the value as text."""
    aoi = {'radius': 30, 'contour': _CONTOUR}

    assert AOIService.detection_radius_px(aoi, "10") == pytest.approx(20.0)


def test_detection_radius_never_collapses_below_half_a_pixel():
    """A one-pixel detection is stored as int(0.x) + padding == padding."""
    aoi = {'radius': 15, 'contour': _CONTOUR}

    assert AOIService.detection_radius_px(aoi, 15) == 0.5


def test_detection_radius_keeps_a_reviewer_drawn_circle_whole():
    """A manually created AOI is exactly the circle the reviewer drew."""
    aoi = {'radius': 40, 'contour': _CONTOUR, 'user_created': True}

    assert AOIService.detection_radius_px(aoi, 15) == 40.0


def test_detection_radius_keeps_an_aoi_that_was_never_padded():
    """Results built from a streaming recording derive the radius from the
    detection box with no padding, yet declare a nominal aoi_radius. They
    carry no contour; subtracting would understate them."""
    aoi = {'radius': 25}

    assert AOIService.detection_radius_px(aoi, 20) == 25.0


@pytest.mark.parametrize("padding", [0, None, "", "n/a", -5])
def test_detection_radius_without_a_usable_padding_is_the_stored_radius(padding):
    aoi = {'radius': 18, 'contour': _CONTOUR}

    assert AOIService.detection_radius_px(aoi, padding) == 18.0


@pytest.mark.parametrize("aoi", [{}, {'radius': 0}, {'radius': None}, {'radius': 'x'}, None])
def test_detection_radius_of_an_aoi_without_a_radius_is_zero(aoi):
    assert AOIService.detection_radius_px(aoi, 15) == 0.0


# ---------------------------------------------------------------------------
# Wingtra geotag AGL: the altitude after the operator's override
# ---------------------------------------------------------------------------

def _run_wingtra_estimate(image_extra, anchor=None, custom_altitude_ft=None):
    """Flat terrain at 306.2 m; the image metadata says ATO 61 m."""
    img = {'path': 'x.jpg', 'mask_path': '', **image_extra}
    aoi = {'center': (2640, 2400), 'radius': 20}
    anchor_calls = []

    def fake_anchor(**kwargs):
        anchor_calls.append(kwargs)
        return anchor

    with patch('core.services.image.AOIService.ImageService') as MockIS, \
            patch('helpers.MetaDataHelper.MetaDataHelper.get_exif_data_piexif', return_value={}), \
            patch('helpers.LocationInfo.LocationInfo.get_gps',
                  return_value={'latitude': 30.6537, 'longitude': -97.9521}), \
            patch('core.services.image.AOIService._get_terrain_service',
                  return_value=_terrain_mock(-26.5)), \
            patch('core.services.image.AltitudeAnchorService.mission_anchor_elevation',
                  side_effect=fake_anchor):
        MockIS.return_value = _image_service_mock()
        service = AOIService(img)
        agl_override_m = custom_altitude_ft * 0.3048 if custom_altitude_ft else None
        result = service.estimate_aoi_gps(img, aoi, agl_override_m, use_terrain=True)
    return result, anchor_calls


def test_a_wingtra_agl_sizes_the_aoi_position():
    """Wingtra imagery has no RelativeAltitude; the geotag AGL was ignored
    and AOI positions computed from nothing."""
    result, _ = _run_wingtra_estimate({'wingtra_agl_ft': 100.0 * 3.28084})

    assert result is not None
    assert result.effective_agl_m == pytest.approx(100.0, abs=0.5)


def test_a_wingtra_agl_is_not_anchored_to_the_takeoff_point():
    """The geotag AGL is already referenced to the terrain; adding a takeoff
    anchor to it as if it were ATO would double-count the relief."""
    _, anchor_calls = _run_wingtra_estimate({'wingtra_agl_ft': 100.0 * 3.28084}, anchor=250.0)

    assert anchor_calls == []


def test_the_operators_override_beats_the_wingtra_agl():
    """The override was the operator's correction; the geotag used to win."""
    result, _ = _run_wingtra_estimate({'wingtra_agl_ft': 100.0 * 3.28084},
                                      custom_altitude_ft=150.0 * 3.28084)

    assert result.effective_agl_m == pytest.approx(150.0, abs=0.5)


def test_metadata_altitude_still_used_without_a_geotag():
    result, anchor_calls = _run_wingtra_estimate({})

    assert anchor_calls, "takeoff-relative metadata altitude consults the anchor"
    assert abs(result.effective_agl_m - 61.0) < 6.0


def test_the_operators_override_is_not_anchored_to_the_takeoff_point():
    """The override is height above the ground flown over (CLAUDE.md 2.11).
    Adding the takeoff anchor to it as if it were ATO moved the AOI by the
    takeoff-to-frame relief, while the inverse (AOINeighborService) and POD
    treated the same number as a true AGL."""
    result, anchor_calls = _run_wingtra_estimate({}, anchor=250.0,
                                                 custom_altitude_ft=150.0 * 3.28084)

    assert anchor_calls == []
    assert result.effective_agl_m == pytest.approx(150.0, abs=0.5)


# ---------------------------------------------------------------------------
# Low RelativeAltitude: the rescue and the flight anchor never stack
# ---------------------------------------------------------------------------

# A launch from a ridge at 506 m, flying 5 m above it over a valley floor at
# 306.2 m: the camera is at 511 m, 204.8 m above the ground it looks at. The
# GPS altitude is ellipsoidal (N = -26.5 m), as EXIF GPSAltitude is here.
_RIDGE_M = 506.0
_VALLEY_M = 306.2
_LOW_ATO_M = 5.0
_GEOID_N = -26.5
_TRUE_AGL_M = _RIDGE_M + _LOW_ATO_M - _VALLEY_M


def _run_low_ato_estimate(ato, anchor, agl_override_m=None):
    img = {'path': 'x.jpg', 'mask_path': ''}
    aoi = {'center': (2640, 2400), 'radius': 20}
    anchor_calls = []

    def fake_anchor(**kwargs):
        anchor_calls.append(kwargs)
        return anchor

    image_service = _image_service_mock()
    image_service.get_relative_altitude.return_value = ato
    image_service.get_gps_altitude.return_value = _RIDGE_M + _LOW_ATO_M + _GEOID_N
    with patch('core.services.image.AOIService.ImageService') as MockIS, \
            patch('helpers.MetaDataHelper.MetaDataHelper.get_exif_data_piexif', return_value={}), \
            patch('helpers.LocationInfo.LocationInfo.get_gps',
                  return_value={'latitude': 30.6537, 'longitude': -97.9521}), \
            patch('core.services.image.AOIService._get_terrain_service',
                  return_value=_terrain_mock(_GEOID_N, ground_elev=_VALLEY_M)), \
            patch('core.services.image.AltitudeAnchorService.mission_anchor_elevation',
                  side_effect=fake_anchor):
        MockIS.return_value = image_service
        service = AOIService(img)
        result = service.estimate_aoi_gps(img, aoi, agl_override_m=agl_override_m,
                                          use_terrain=True)
    return result, anchor_calls


def test_an_anchored_low_ato_frame_is_placed_at_anchor_plus_ato():
    """A low ATO in an anchored flight is real (a ridge launch over a valley).

    The rescue replaced it with the MSL-derived height above the valley and
    the anchor was then added to that, putting the camera at takeoff + 204.8
    m - the relief counted twice, and 200 m off the inverse projection
    (AOINeighborService), which places the same frame at anchor + ATO.
    """
    result, anchor_calls = _run_low_ato_estimate(_LOW_ATO_M, anchor=_RIDGE_M)

    assert anchor_calls, "the frame's own ATO consults the anchor"
    assert result.effective_agl_m == pytest.approx(_TRUE_AGL_M, abs=0.5)


def test_without_an_anchor_the_low_ato_rescue_still_applies():
    """The anchorless case the rescue exists for is unchanged: the camera is
    placed from its MSL altitude less the geoid."""
    result, _ = _run_low_ato_estimate(_LOW_ATO_M, anchor=None)

    assert result.effective_agl_m == pytest.approx(_TRUE_AGL_M, abs=0.5)


@pytest.mark.parametrize("ato", [None, 0.0])
def test_a_rescued_altitude_is_never_anchored(ato):
    """With no ATO to add the anchor to, the rescue supplies a height above
    the terrain; adding the anchor to that is the same double count."""
    result, _ = _run_low_ato_estimate(ato, anchor=_RIDGE_M)

    assert result is not None
    assert result.effective_agl_m == pytest.approx(_TRUE_AGL_M, abs=0.5)


def test_the_inverse_projects_an_anchored_low_ato_frame_from_the_same_height():
    """Neighbour crops invert the forward placement; they only land on the
    AOI when both sides put the camera at the same height above its ground."""
    from core.services.image.AOINeighborService import AOINeighborService

    forward, _ = _run_low_ato_estimate(_LOW_ATO_M, anchor=_RIDGE_M)

    inverse = AOINeighborService.__new__(AOINeighborService)
    inverse.logger = None
    coverage = {'altitude': _LOW_ATO_M, 'path': 'x.jpg',
                'center_lat': 30.6537, 'center_lon': -97.9521}
    with patch('core.services.image.AltitudeAnchorService.mission_anchor_elevation',
               return_value=_RIDGE_M):
        inverse_agl = inverse._terrain_adjusted_altitude(coverage, forward.terrain_elevation_m)

    assert inverse_agl == pytest.approx(forward.effective_agl_m, abs=0.01)


# ---------------------------------------------------------------------------
# The low-ATO rescue is one rule on every surface
# ---------------------------------------------------------------------------
#
# A frame with no flight anchor - an anchorless mission, or a frame the
# anchor refused because its ATO disagrees with the rest of its flight - is
# rescued by estimate_aoi_gps when its ATO is under 10 m. The inverse
# (neighbour crops), the projection context (GSD readout, person tool) and
# the map footprint must lift it to the same height, or their marks and
# measurements sit somewhere the AOI is not.

# A bad 3 m RelativeAltitude on a frame really 204.8 m over the valley.
_BAD_ATO_M = 3.0
_GPS_ALT_M = _RIDGE_M + _LOW_ATO_M + _GEOID_N


class TestRescuedAgl:

    def test_the_msl_derived_height_above_the_ground_beneath(self):
        assert AOIService.rescued_agl(_BAD_ATO_M, _GPS_ALT_M, _GPS_ALT_M - _GEOID_N,
                                      _VALLEY_M) == pytest.approx(_TRUE_AGL_M)

    @pytest.mark.parametrize("ato, msl, orthometric, ground", [
        (10.0, 484.5, 511.0, 306.2),      # an ATO of 10 m or more is trusted
        (3.0, None, 511.0, 306.2),        # no MSL figure
        (3.0, 50.0, 511.0, 306.2),        # an MSL figure too low to mean anything
        (3.0, 484.5, None, 306.2),        # no geoid: the raw MSL never meets the DEM
        (3.0, 484.5, 511.0, None),        # the DEM cannot answer
        (3.0, 484.5, 311.0, 306.2),       # 4.8 m: no better than the ATO
        (None, 484.5, 511.0, 306.2),      # no altitude to judge
    ])
    def test_it_declines(self, ato, msl, orthometric, ground):
        assert AOIService.rescued_agl(ato, msl, orthometric, ground) is None


def _inverse_agl(altitude, anchor, aoi_terrain_m, agl_is_override=False):
    """AOINeighborService's height for the frame, over the same flat valley."""
    from core.services.image.AOINeighborService import AOINeighborService

    inverse = AOINeighborService.__new__(AOINeighborService)
    inverse.logger = None
    coverage = {'altitude': altitude, 'asl_altitude': _GPS_ALT_M, 'path': 'x.jpg',
                'agl_is_override': agl_is_override,
                'center_lat': 30.6537, 'center_lon': -97.9521}
    with patch('core.services.image.AltitudeAnchorService.mission_anchor_elevation',
               return_value=anchor), \
            patch('core.services.image.AOINeighborService._get_terrain_service',
                  return_value=_terrain_mock(_GEOID_N, ground_elev=_VALLEY_M)):
        return inverse._terrain_adjusted_altitude(coverage, aoi_terrain_m)


def _projection_agl(tmp_path, ato, anchor, custom_altitude_ft=None):
    """ImageService's projection context and per-pixel AGL for the frame."""
    from types import SimpleNamespace
    from core.services.image.ImageService import ImageService

    path = tmp_path / 'x.jpg'
    cv2.imwrite(str(path), np.zeros((100, 100, 3), dtype=np.uint8))
    service = ImageService(str(path))
    service.get_camera_intrinsics = lambda: {
        'focal_length_mm': 8.8, 'sensor_width_mm': 13.2, 'sensor_height_mm': 8.8}
    service.get_camera_yaw_with_source = lambda: (0.0, 'gimbal')
    service.get_camera_pitch = lambda: -90.0
    service.get_gimbal_roll = lambda: 0.0
    service.get_relative_altitude = lambda unit='m': ato
    service.get_gps_altitude = lambda unit='m': _GPS_ALT_M
    service.get_asl_altitude = lambda unit='m': _GPS_ALT_M
    terrain = _terrain_mock(_GEOID_N, ground_elev=_VALLEY_M)
    with patch('core.services.image.FrameGeometry.LocationInfo.get_gps',
               return_value={'latitude': 30.6537, 'longitude': -97.9521}), \
            patch('core.services.terrain.TerrainService', return_value=terrain), \
            patch('core.services.image.AltitudeAnchorService.mission_anchor_elevation',
                  return_value=anchor):
        ctx = service._get_projection_context(custom_altitude_ft=custom_altitude_ft)
        agl = service._effective_agl_at_pixel(50, 50, None, custom_altitude_ft=custom_altitude_ft)
    return SimpleNamespace(ctx=ctx, agl=agl)


class TestEverySurfaceRescuesAlike:

    def test_the_forward_projection_rescues_an_unanchored_bad_ato(self):
        result, _ = _run_low_ato_estimate(_BAD_ATO_M, anchor=None)

        assert result.effective_agl_m == pytest.approx(_TRUE_AGL_M, abs=0.5)

    def test_the_inverse_inverts_the_rescued_height(self):
        """It inverted from the 3 m ATO: the relief estimate (3 m) and the
        MSL estimate (204.8 m) disagreed, so the selection kept 3 m, and
        the neighbour crops of this frame's AOIs landed far from them."""
        forward, _ = _run_low_ato_estimate(_BAD_ATO_M, anchor=None)

        inverse = _inverse_agl(_BAD_ATO_M, None, forward.terrain_elevation_m)

        assert inverse == pytest.approx(forward.effective_agl_m, abs=0.01)

    def test_the_projection_context_measures_from_the_rescued_height(self, tmp_path):
        """The GSD readout and the person tool measured the frame from 3 m,
        so a person read ~70x too large where the AOI was placed from
        204.8 m."""
        forward, _ = _run_low_ato_estimate(_BAD_ATO_M, anchor=None)

        projection = _projection_agl(tmp_path, _BAD_ATO_M, anchor=None)

        assert projection.ctx['reported_agl'] == pytest.approx(_TRUE_AGL_M, abs=0.01)
        assert projection.ctx['altitude_anchored'] is False
        assert projection.agl == pytest.approx(forward.effective_agl_m, abs=0.5)

    def test_an_anchored_frame_is_not_rescued_anywhere(self, tmp_path):
        """The other side of the rule: an anchored low ATO is real."""
        forward, _ = _run_low_ato_estimate(_LOW_ATO_M, anchor=_RIDGE_M)
        inverse = _inverse_agl(_LOW_ATO_M, _RIDGE_M, forward.terrain_elevation_m)
        projection = _projection_agl(tmp_path, _LOW_ATO_M, anchor=_RIDGE_M)

        assert projection.ctx['altitude_anchored'] is True
        assert projection.ctx['reported_agl'] == _LOW_ATO_M
        for agl in (inverse, projection.agl):
            assert agl == pytest.approx(forward.effective_agl_m, abs=0.5)


class TestAnOverrideIsNeverRescued:
    """An operator override is the height above the ground flown over
    (CLAUDE.md 2.11); the rescue exists for a takeoff-relative figure that
    lost its reference, and replacing a low override with the MSL figure
    overruled the operator - on the forward side only."""

    _OVERRIDE_M = 3.0

    def test_the_forward_projection_keeps_it(self):
        result, anchor_calls = _run_low_ato_estimate(
            _LOW_ATO_M, anchor=None, agl_override_m=self._OVERRIDE_M)

        assert anchor_calls == []
        assert result.effective_agl_m == pytest.approx(self._OVERRIDE_M, abs=0.1)

    def test_the_inverse_keeps_it(self):
        assert _inverse_agl(self._OVERRIDE_M, None, _VALLEY_M,
                            agl_is_override=True) == pytest.approx(self._OVERRIDE_M, abs=0.01)

    def test_the_projection_context_keeps_it(self, tmp_path):
        projection = _projection_agl(tmp_path, _LOW_ATO_M, anchor=None,
                                     custom_altitude_ft=self._OVERRIDE_M * 3.28084)

        assert projection.ctx['reported_agl'] == pytest.approx(self._OVERRIDE_M, abs=0.01)
        assert projection.agl == pytest.approx(self._OVERRIDE_M, abs=0.1)
