"""The AOI sort dropdown's tooltip describes the options the dropdown actually offers.

The tooltip lives in Viewer.ui (the source of truth for the generated
Viewer_ui.py); the options are built by AOIController._populate_sort_combo.
"""

import os
import xml.etree.ElementTree as ET
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), *[os.pardir] * 6))
VIEWER_UI = os.path.join(REPO_ROOT, 'resources', 'views', 'images', 'viewer', 'Viewer.ui')


def _sort_tooltip():
    tree = ET.parse(VIEWER_UI)
    combo = tree.find(".//widget[@name='aoiSortComboBox']")
    assert combo is not None
    tooltip = combo.find("./property[@name='toolTip']/string")
    assert tooltip is not None
    return tooltip.text


def _offered_labels():
    from PySide6.QtWidgets import QComboBox
    with patch("core.controllers.images.viewer.aoi.AOIController.AOIUIComponent"):
        from core.controllers.images.viewer.aoi.AOIController import AOIController
        parent = MagicMock()
        parent.is_thermal = False
        parent.images = []
        parent.aoiSortComboBox = QComboBox()
        AOIController(parent)._initialize_sort_combo()
    combo = parent.aoiSortComboBox
    return [combo.itemText(i) for i in range(combo.count())]


@pytest.mark.parametrize("stale", ["Detection Order", "Distance:", "Distance from"])
def test_tooltip_does_not_describe_options_that_do_not_exist(stale):
    assert stale not in _sort_tooltip()


def test_tooltip_names_every_offered_option(qapp):
    tooltip = _sort_tooltip()
    for label in _offered_labels():
        # "Pixel Area (Smallest First)" -> "Pixel Area"; "Left to Right" stays whole
        name = label.split(" (")[0]
        assert name in tooltip, f"sort option {label!r} is not described in the tooltip"


def test_generated_ui_module_carries_the_same_tooltip():
    from core.views.images.viewer.ui import Viewer_ui
    with open(Viewer_ui.__file__, encoding='utf-8') as handle:
        generated = handle.read()
    assert "Similar & Nearby: AOIs that look alike" in generated
    assert "Detection Order" not in generated
