"""Regression tests for the results viewer's PDF report.

Each test pins one defect found in the report:

- operator text and file names went into ReportLab markup unescaped, so a
  comment with "&" or "<" failed the whole report;
- the operator's manual altitude override never reached the report (it read
  an attribute the viewer does not have);
- the report did not say which ADIAT build, override or terrain setting made
  its positions, nor that the analysis behind it was cancelled part-way;
- the "Open in GPS" link was not a valid geo: URI;
- the overview map was drawn from the report's filtered images instead of
  the run;
- with Offline Only on, the overview map still downloaded tiles;
- a cancel could not stop the ReportLab build and left a truncated file;
- "Include images without flagged AOIs" produced a page per unflagged AOI.

No PDF text extractor is installed, so content is checked on the story (the
flowables ReportLab lays out) and builds are checked by running them.
"""

import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest
from reportlab.platypus import PageBreak, Paragraph

import core.services.export.PdfGeneratorService as pdf_module
from core.services.export.ExportProvenanceService import ExportProvenance
from core.services.export.PdfGeneratorService import (
    PdfGeneratorService, REPORT_POSITION, REPORT_WITHOUT_AOIS, markup)
from core.services.image.ImageService import AltitudeReadings, ImageService
from helpers.FormatHelper import FormatHelper


def _viewer(override_ft=None, offline=False):
    """A viewer stand-in carrying exactly what the report reads."""
    altitude_controller = SimpleNamespace(get_effective_altitude=lambda: override_ft)
    settings_service = SimpleNamespace(get_bool_setting=lambda name, default=False: offline)
    xml_service = SimpleNamespace(get_settings=lambda: ({'sensitivity': '5 & up', 'path': 'C:/a<b>'}, 'HSV'))
    return SimpleNamespace(
        altitude_controller=altitude_controller,
        settings_service=settings_service,
        settings={'identifier_color': (255, 255, 0)},
        xml_service=xml_service,
        distance_unit='ft',
        position_format='Lat/Long - Decimal Degrees',
        use_terrain_elevation=False,
        app_version='9.9.9',
        images=[],
    )


def _texts(story):
    """Plain text of every Paragraph in a story."""
    return [flowable.getPlainText() for flowable in story if isinstance(flowable, Paragraph)]


def _markup(story):
    """Source markup of every Paragraph in a story."""
    return [flowable.text for flowable in story if isinstance(flowable, Paragraph)]


class FakeImageService:
    """ImageService without an image file: records what the report asked."""

    instances = []
    pose_kwargs = staticmethod(ImageService.pose_kwargs)

    def __init__(self, path, mask_path='', *args, **kwargs):
        self.path = path
        self.img_array = np.zeros((60, 80, 3), dtype=np.uint8)
        self.readings_kwargs = None
        self.gsd_kwargs = None
        FakeImageService.instances.append(self)

    def get_camera_yaw(self):
        return 90.0

    def get_position(self, position_format):
        return "40.000000, -75.000000"

    def get_altitude_readings(self, distance_unit, **kwargs):
        self.readings_kwargs = kwargs
        return AltitudeReadings(value=100.0, unit='ft', reference=FormatHelper.ALTITUDE_REFERENCE_TAKEOFF)

    def get_average_gsd(self, **kwargs):
        self.gsd_kwargs = kwargs
        return 1.2


@pytest.fixture
def fake_image_service(monkeypatch):
    FakeImageService.instances = []
    monkeypatch.setattr(pdf_module, 'ImageService', FakeImageService)
    return FakeImageService


def _write_jpeg(tmp_path, name='DJI_0001.JPG'):
    path = str(tmp_path / name)
    cv2.imwrite(path, np.full((60, 80, 3), 128, dtype=np.uint8))
    return path


# ---------------------------------------------------------------------------
# Markup escaping
# ---------------------------------------------------------------------------

def test_markup_escapes_reportlab_markup_characters():
    assert markup("car & trailer <2 m> from road") == "car &amp; trailer &lt;2 m&gt; from road"
    assert markup(None) == ""
    assert markup(12) == "12"


def test_operator_text_is_escaped_on_the_aoi_page(fake_image_service):
    service = PdfGeneratorService(_viewer(), images=[])
    service.images = [{
        'path': 'C:/m/A&B <1>.JPG', 'name': 'A&B <1>.JPG',
        'areas_of_interest': [{
            'number': 46, 'center': (10, 10), 'radius': 5, 'area': 20,
            'user_comment': 'red jacket & <hat>', 'review_note': 'Bob & Al',
        }],
    }]
    with patch.object(service._composite_service, 'create_composite', return_value=None), \
            patch.object(service, '_calculate_aoi_gps', return_value=None), \
            patch.object(service, '_get_aoi_average_info', return_value=None):
        service._add_image_details()

    source = "\n".join(_markup(service.story))
    assert "A&amp;B &lt;1&gt;.JPG" in source
    assert "red jacket &amp; &lt;hat&gt;" in source
    assert "Bob &amp; Al" in source
    # ...and the paragraphs parse back to the operator's exact words
    assert "red jacket & <hat>" in "\n".join(_texts(service.story))


def test_algorithm_settings_are_escaped():
    service = PdfGeneratorService(_viewer(), images=[])
    service._add_algorithm_settings()

    texts = _texts(service.story)
    assert "sensitivity: 5 & up" in texts
    assert "path: C:/a<b>" in texts


def test_a_report_with_markup_in_every_field_builds(tmp_path):
    """Organization, search name, image name, comment: all hostile at once,
    including the TOC, which re-parses heading text as markup."""
    image_path = _write_jpeg(tmp_path, 'A&B.JPG')  # '<' is not a legal file name everywhere
    images = [{
        'path': image_path, 'name': 'A&B<1>.JPG', 'mask_path': '',
        'areas_of_interest': [{
            'number': 3, 'center': (40, 30), 'radius': 5, 'area': 20.0,
            'flagged': True, 'user_comment': 'tarp & <blue>',
        }],
    }]
    service = PdfGeneratorService(
        _viewer(), organization="Search & Rescue <North>", search_name="Op <1> & 2", images=images)
    output = str(tmp_path / "report.pdf")

    with patch.object(service, '_generate_overview_map', return_value=None):
        service.generate_report(output)

    assert os.path.getsize(output) > 0
    assert not os.path.exists(PdfGeneratorService.partial_path(output))
    title = _texts(service.story)[0]
    assert title.startswith("Search & Rescue <North> - Op <1> & 2")


# ---------------------------------------------------------------------------
# Altitude override and provenance
# ---------------------------------------------------------------------------

def test_the_viewers_override_positions_the_aois(monkeypatch):
    captured = {}

    class RecordingService:
        def __init__(self, image, img_array=None, image_service=None):
            pass

        def calculate_gps_with_custom_altitude(self, image, aoi, custom_alt_ft, use_terrain):
            captured['altitude_ft'] = custom_alt_ft
            return (1.0, 2.0)

    monkeypatch.setattr(pdf_module, 'AOIService', RecordingService)
    service = PdfGeneratorService(_viewer(override_ft=250.0), images=[])

    service._calculate_aoi_gps({'path': 'C:/m/A.JPG', 'mask_path': ''}, {'center': (1, 1), 'radius': 1})

    assert captured['altitude_ft'] == 250.0


def test_the_report_states_a_cancelled_run_under_its_title():
    """Partial results must not read as a complete search."""
    viewer = _viewer()
    viewer.xml_service.get_run_status = lambda: {
        'cancelled': True, 'images_total': 120, 'images_failed': 0}
    service = PdfGeneratorService(viewer, images=[])
    service.story = []

    service._add_provenance()

    text = _texts(service.story)[0]
    assert "Generated by ADIAT 9.9.9" in text
    assert "Analysis run: CANCELLED - PARTIAL RESULTS. Not all 120 images were analyzed" in text


def test_the_snapshot_provenance_governs_the_override(monkeypatch):
    """The controller reads the override on the GUI thread; the worker uses
    that snapshot, not whatever the viewer holds by then."""
    captured = {}

    class RecordingService:
        def __init__(self, *args, **kwargs):
            pass

        def calculate_gps_with_custom_altitude(self, image, aoi, custom_alt_ft, use_terrain):
            captured['altitude_ft'] = custom_alt_ft
            return (1.0, 2.0)

    monkeypatch.setattr(pdf_module, 'AOIService', RecordingService)
    service = PdfGeneratorService(_viewer(override_ft=250.0), images=[])
    service.provenance = ExportProvenance(version='1', altitude_override=None)

    service._calculate_aoi_gps({'path': 'C:/m/A.JPG', 'mask_path': ''}, {'center': (1, 1), 'radius': 1})

    assert captured['altitude_ft'] is None


def test_the_override_reaches_altitude_and_gsd(fake_image_service):
    service = PdfGeneratorService(_viewer(override_ft=250.0), images=[])
    service.images = [{
        'path': 'C:/m/A.JPG', 'name': 'A.JPG',
        'areas_of_interest': [{'number': 1, 'center': (10, 10), 'radius': 5, 'area': 20}],
    }]
    with patch.object(service._composite_service, 'create_composite', return_value=None), \
            patch.object(service, '_calculate_aoi_gps', return_value=None), \
            patch.object(service, '_get_aoi_average_info', return_value=None):
        service._add_image_details()

    image_service = fake_image_service.instances[0]
    assert image_service.readings_kwargs['custom_altitude_ft'] == 250.0
    assert image_service.gsd_kwargs['custom_altitude_ft'] == 250.0


def test_the_title_page_states_version_override_and_terrain(tmp_path):
    images = [{
        'path': _write_jpeg(tmp_path), 'name': 'DJI_0001.JPG', 'mask_path': '',
        'areas_of_interest': [{'number': 1, 'center': (40, 30), 'radius': 5, 'area': 20.0, 'flagged': True}],
    }]
    service = PdfGeneratorService(_viewer(override_ft=250.0), images=images)
    service.provenance = ExportProvenance.from_viewer(service.viewer)
    output = str(tmp_path / "report.pdf")

    with patch.object(service, '_generate_overview_map', return_value=None):
        service.generate_report(output)

    title_page = "\n".join(_texts(service.story[:6]))
    assert "Generated by ADIAT 9.9.9" in title_page
    assert "Manual AGL altitude override: 250.0 ft (76.2 m)" in title_page
    assert "Terrain elevation data: not used" in title_page


# ---------------------------------------------------------------------------
# Links and AOI naming
# ---------------------------------------------------------------------------

def test_geo_link_is_a_valid_geo_uri_with_an_encoded_label():
    url = PdfGeneratorService.geo_url(40.123456789, -75.5, "IMG 1.JPG - AOI #46")

    assert url == "geo:40.123457,-75.500000?q=40.123457,-75.500000(IMG%201.JPG%20-%20AOI%20%2346)"
    assert "&" not in url and " " not in url


def test_geo_link_without_a_label():
    assert PdfGeneratorService.geo_url(1.0, 2.0) == "geo:1.000000,2.000000?q=1.000000,2.000000"


def test_google_maps_link_uses_six_decimals():
    assert PdfGeneratorService.google_maps_url(40.123456789, -75.5) == \
        "https://www.google.com/maps?q=40.123457,-75.500000"


def test_aoi_page_names_the_aoi_as_the_viewer_does(fake_image_service):
    service = PdfGeneratorService(_viewer(), images=[])
    service.images = [{
        'path': 'C:/m/A.JPG', 'name': 'A.JPG',
        'areas_of_interest': [
            {'number': 46, 'center': (10, 10), 'radius': 5, 'area': 20},
            # From results predating AOI numbers: named by its position in
            # the image, stamped before the unflagged ones were filtered out
            {'center': (20, 20), 'radius': 5, 'area': 20, REPORT_POSITION: 4},
        ],
    }]
    with patch.object(service._composite_service, 'create_composite', return_value=None), \
            patch.object(service, '_calculate_aoi_gps', return_value={'latitude': 40.0, 'longitude': -75.0}), \
            patch.object(service, '_get_aoi_average_info', return_value=None):
        service._add_image_details()

    texts = _texts(service.story)
    assert any(text.startswith("AOI #46") for text in texts)
    assert any(text.startswith("AOI 5") for text in texts)
    source = "\n".join(_markup(service.story))
    assert 'href="geo:40.000000,-75.000000?q=40.000000,-75.000000(A.JPG%20-%20AOI%20%2346)"' in source


# ---------------------------------------------------------------------------
# Overview map
# ---------------------------------------------------------------------------

def test_overview_map_covers_the_whole_run(monkeypatch):
    """The report's pages are filtered; its map is not."""
    seen = []
    monkeypatch.setattr(pdf_module.MetaDataHelper, 'get_exif_data_piexif',
                        lambda path: seen.append(path) or {})
    monkeypatch.setattr(pdf_module.LocationInfo, 'get_gps',
                        lambda exif_data=None: {'latitude': 40.0, 'longitude': -75.0})
    flagged = {'path': 'C:/m/flagged.JPG', 'name': 'flagged.JPG', 'areas_of_interest': []}
    service = PdfGeneratorService(_viewer(), images=[flagged])
    service.all_images_for_map = [
        flagged,
        {'path': 'C:/m/plain.JPG', 'name': 'plain.JPG', 'areas_of_interest': []},
        {'path': 'C:/m/hidden.JPG', 'name': 'hidden.JPG', 'hidden': True, 'areas_of_interest': []},
    ]

    with patch.object(service, '_download_map_tiles', return_value=np.zeros((1500, 2000, 3), np.uint8)), \
            patch.object(service, '_save_image_to_temp_file', return_value='map.jpg'):
        assert service._generate_overview_map() == 'map.jpg'

    assert seen == ['C:/m/flagged.JPG', 'C:/m/plain.JPG', 'C:/m/hidden.JPG']


def test_overview_map_falls_back_to_the_report_images(monkeypatch):
    seen = []
    monkeypatch.setattr(pdf_module.MetaDataHelper, 'get_exif_data_piexif',
                        lambda path: seen.append(path) or {})
    monkeypatch.setattr(pdf_module.LocationInfo, 'get_gps', lambda exif_data=None: None)
    service = PdfGeneratorService(_viewer(), images=[{'path': 'C:/m/a.JPG', 'name': 'a.JPG'}])

    assert service._generate_overview_map() is None
    assert seen == ['C:/m/a.JPG']


# ---------------------------------------------------------------------------
# Offline Only
# ---------------------------------------------------------------------------

def test_offline_only_never_downloads_a_tile(tmp_path):
    service = PdfGeneratorService(_viewer(offline=True), images=[])
    assert service.offline_only is True

    with patch.object(pdf_module.requests, 'get') as mock_get:
        tile = service._get_tile(1, 2, 3, tmp_path)

    mock_get.assert_not_called()
    assert tile.shape == (256, 256, 3)


def test_offline_only_still_uses_cached_tiles(tmp_path):
    service = PdfGeneratorService(_viewer(offline=True), images=[])
    cached = np.full((256, 256, 3), 77, dtype=np.uint8)
    cv2.imwrite(str(tmp_path / "map_3_1_2.png"), cached)

    with patch.object(pdf_module.requests, 'get') as mock_get:
        tile = service._get_tile(1, 2, 3, tmp_path)

    mock_get.assert_not_called()
    assert int(tile[0, 0, 0]) == 77


def test_online_fetches_uncached_tiles(tmp_path):
    service = PdfGeneratorService(_viewer(offline=False), images=[])
    assert service.offline_only is False

    with patch.object(pdf_module.requests, 'get') as mock_get:
        mock_get.return_value.status_code = 404
        service._get_tile(1, 2, 3, tmp_path)

    mock_get.assert_called_once()


def test_offline_preference_falls_back_to_app_settings():
    """A viewer stand-in without a real boolean (a mock, the combined
    report's None) defers to the stored preference."""
    with patch.object(pdf_module, 'SettingsService') as MockSettings:
        MockSettings.return_value.get_bool_setting.return_value = True
        assert PdfGeneratorService(None, images=[]).offline_only is True
        assert PdfGeneratorService(MagicMock(), images=[]).offline_only is True


# ---------------------------------------------------------------------------
# Cancel and failure: nothing half-written is left behind
# ---------------------------------------------------------------------------

def _one_aoi_report(tmp_path):
    images = [{
        'path': _write_jpeg(tmp_path), 'name': 'DJI_0001.JPG', 'mask_path': '',
        'areas_of_interest': [{'number': 1, 'center': (40, 30), 'radius': 5, 'area': 20.0, 'flagged': True}],
    }]
    return PdfGeneratorService(_viewer(), images=images)


def test_cancel_during_the_build_leaves_no_file(tmp_path):
    service = _one_aoi_report(tmp_path)
    output = str(tmp_path / "report.pdf")
    temp_files = []
    real_save = service._save_image_to_temp_file

    def tracking_save(*args, **kwargs):
        path = real_save(*args, **kwargs)
        temp_files.append(path)
        return path

    def cancel_check():
        # False through page preparation; True a few flowables into the build
        return service.doc.current_flowable > 2

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(service, '_save_image_to_temp_file', side_effect=tracking_save):
        result = service.generate_report(
            output, progress_callback=lambda *args: None, cancel_check=cancel_check)

    assert result is None
    assert service.doc.current_flowable == 3, "the build was stopped as soon as the cancel was seen"
    assert not os.path.exists(output)
    assert not os.path.exists(PdfGeneratorService.partial_path(output))
    assert temp_files and not any(os.path.exists(path) for path in temp_files)


def test_a_failed_build_leaves_no_file(tmp_path):
    service = _one_aoi_report(tmp_path)
    output = str(tmp_path / "report.pdf")

    def failing_build(story):
        with open(service.doc.filename, 'wb') as f:
            f.write(b'%PDF-1.4 truncated')
        raise RuntimeError("disk full")

    with patch.object(service, '_generate_overview_map', return_value=None), \
            patch.object(pdf_module.PDFDocTemplate, 'multiBuild', side_effect=failing_build):
        with pytest.raises(RuntimeError, match="disk full"):
            service.generate_report(output)

    assert not os.path.exists(output)
    assert not os.path.exists(PdfGeneratorService.partial_path(output))


def test_a_cancel_before_the_build_writes_nothing(tmp_path):
    service = _one_aoi_report(tmp_path)
    output = str(tmp_path / "report.pdf")

    with patch.object(service, '_generate_overview_map', return_value=None):
        service.generate_report(output, cancel_check=lambda: True)

    assert not os.path.exists(output)
    assert not os.path.exists(PdfGeneratorService.partial_path(output))


# ---------------------------------------------------------------------------
# Images without flagged AOIs
# ---------------------------------------------------------------------------

def test_an_image_without_flagged_aois_gets_one_page(fake_image_service):
    service = PdfGeneratorService(_viewer(), images=[])
    service.images = [{
        'path': 'C:/m/plain.JPG', 'name': 'plain.JPG',
        'areas_of_interest': [], REPORT_WITHOUT_AOIS: True,
    }]
    progress = []
    with patch.object(service._composite_service, 'create_composite') as composite:
        service._add_image_details(progress_callback=lambda c, t, m: progress.append((c, t)))

    composite.assert_not_called()
    assert "No flagged AOIs in this image." in _texts(service.story)
    assert sum(isinstance(flowable, PageBreak) for flowable in service.story) == 1
    assert progress == [(1, 1)]


def test_report_steps_count_one_per_aoi_or_image_page():
    images = [
        {'areas_of_interest': [{}, {}]},
        {'areas_of_interest': [], REPORT_WITHOUT_AOIS: True},
        {'areas_of_interest': [{}], 'hidden': True},
    ]
    assert PdfGeneratorService.report_steps(images) == 3


def test_a_report_with_an_image_only_page_builds(tmp_path):
    images = [{
        'path': _write_jpeg(tmp_path), 'name': 'DJI_0002.JPG', 'mask_path': '',
        'areas_of_interest': [], REPORT_WITHOUT_AOIS: True,
    }]
    service = PdfGeneratorService(_viewer(), images=images, include_images_without_flagged_aois=True)
    output = str(tmp_path / "report.pdf")

    with patch.object(service, '_generate_overview_map', return_value=None):
        service.generate_report(output)

    assert os.path.getsize(output) > 0
