"""Regression tests for the team-planning PDF reports.

Team names and image names are operator text. They went into ReportLab
Paragraph markup unescaped, so a team called "Alpha & Bravo" or an image
named "<night>.jpg" failed the whole report with a markup parse error.
The reports also did not say which ADIAT build made them.
"""

from unittest.mock import patch

from reportlab.platypus import Paragraph

from core.services.export.TeamPdfExportService import TeamPdfExportService
from tests.core.services.export.test_pdf_report_fixes import _viewer

TEAM = "Alpha & <Bravo>"
IMAGE = "DJI_0001 & <night>.jpg"


def _service():
    return TeamPdfExportService(_viewer(), organization="Org", search_name="Search")


def _plain_texts(service):
    return [f.getPlainText() for f in service.story if isinstance(f, Paragraph)]


def test_cover_keeps_operator_text_literal(app):
    service = _service()
    service.story = []

    service._add_cover(title="Team <1> & co", subtitle=TEAM, extra_lines=["AOIs: 3 < 5 & more"])

    texts = _plain_texts(service)
    assert any("Team <1> & co" in t and TEAM in t for t in texts)
    assert "AOIs: 3 < 5 & more" in texts


def test_cover_states_the_adiat_version(app):
    service = _service()
    service.story = []

    service._add_cover(title="Verification Summary")

    assert any("9.9.9" in t for t in _plain_texts(service))


def test_master_report_builds_with_markup_characters_in_names(app, tmp_path):
    service = _service()
    entries = [
        {'team': TEAM, 'aoi_index': 0, 'image_name': IMAGE, 'latitude': 1.0, 'longitude': 2.0},
        {'team': None, 'aoi_index': 1, 'image_name': IMAGE, 'latitude': 1.5, 'longitude': 2.5},
    ]
    output = tmp_path / "master.pdf"

    with patch.object(TeamPdfExportService, '_entries_to_images', return_value=[]), \
            patch.object(TeamPdfExportService, '_generate_team_overview_map', return_value=None), \
            patch.object(TeamPdfExportService, '_add_image_details'):
        service.generate_master_report(str(output), entries, [{'name': TEAM, 'color': '#ff0000'}])

    assert output.is_file() and output.stat().st_size > 0
    texts = _plain_texts(service)
    assert f"{TEAM} (1 AOIs)" in texts
    assert sum(f"AOI #{n} — {IMAGE}" in t for t in texts for n in (1, 2)) == 2
