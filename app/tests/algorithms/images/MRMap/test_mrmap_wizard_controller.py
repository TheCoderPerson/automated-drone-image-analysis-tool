"""Tests for the MRMap wizard's aggressiveness -> threshold mapping.

MRMapService flags a pixel when its (size-normalized) bin count falls *below*
the threshold, so a higher threshold must mean more detections. These tests pin
that direction down in both the forward map (get_options) and the legacy reverse
map (load_options).
"""

import os
import tempfile

import numpy as np
import pytest
from PySide6.QtWidgets import QLabel

from algorithms.images.MRMap.controllers.MRMapWizardController import MRMapWizardController
from algorithms.images.MRMap.services.MRMapService import MRMapService

VERY_CONSERVATIVE = 0
VERY_AGGRESSIVE = 4


def _config():
    return {
        'name': 'MRMap',
        'label': 'MRMap',
        'controller': 'MRMapController',
        'wizard_controller': 'MRMapWizardController',
        'service': 'MRMapService',
        'combine_overlapping_aois': True,
        'platforms': ['Windows', 'Linux', 'Darwin'],
        'type': 'RGB'
    }


def _wizard(qtbot):
    wizard = MRMapWizardController(_config(), 'Dark')
    qtbot.addWidget(wizard)
    return wizard


def _threshold_for_index(qtbot, index):
    wizard = _wizard(qtbot)
    wizard.aggressivenessSlider.setValue(index)
    return wizard.get_options()['threshold']


def test_threshold_increases_with_aggressiveness(app, qtbot):
    """Each step toward 'Very Aggressive' must raise the threshold."""
    thresholds = [_threshold_for_index(qtbot, index) for index in range(5)]

    assert thresholds == sorted(thresholds), thresholds
    assert len(set(thresholds)) == len(thresholds), thresholds
    assert thresholds[VERY_AGGRESSIVE] > thresholds[VERY_CONSERVATIVE]


def test_aggressiveness_round_trips_through_index(app, qtbot):
    """Saving and reloading a wizard config must restore the same preset."""
    for index in range(5):
        source = _wizard(qtbot)
        source.aggressivenessSlider.setValue(index)
        options = source.get_options()

        target = _wizard(qtbot)
        target.load_options(options)

        assert target.aggressivenessSlider.value() == index


def test_aggressiveness_round_trips_through_threshold_only(app, qtbot):
    """Configs predating 'aggressiveness_index' reload via the threshold map."""
    for index in range(5):
        source = _wizard(qtbot)
        source.aggressivenessSlider.setValue(index)
        options = source.get_options()
        legacy = {'threshold': options['threshold']}

        target = _wizard(qtbot)
        target.load_options(legacy)

        assert target.aggressivenessSlider.value() == index, legacy


@pytest.fixture
def rare_color_image():
    """A frame of one common color plus small patches of rare colors.

    Sized so that MRMapService's normalization to an 8000x6000 reference leaves
    the rare patches inside the 'Very Aggressive' cutoff but outside the 'Very
    Conservative' one.
    """
    height, width = 1500, 2000
    img = np.full((height, width, 3), 128, dtype=np.uint8)
    patch_colors = [(0, 0, 255), (0, 255, 0), (255, 0, 0), (0, 255, 255)]
    for offset, color in enumerate(patch_colors):
        y = 100 + offset * 100
        x = 100 + offset * 100
        img[y:y + 3, x:x + 3] = color
    return img


def _detected_pixels(threshold, img):
    service = MRMapService(
        identifier=(255, 0, 0),
        min_area=3,
        max_area=0,
        aoi_radius=0,
        combine_aois=False,
        options={'threshold': threshold, 'segments': 1, 'window': 5, 'colorspace': 'RGB'},
    )
    with tempfile.TemporaryDirectory() as tmpdir:
        full_path = os.path.join(tmpdir, "test.jpg")
        result = service.process_image(img, full_path, tmpdir, tmpdir)

    assert result.error_message is None
    return len(result.areas_of_interest or [])


def test_very_aggressive_finds_more_than_very_conservative(app, qtbot, rare_color_image):
    """The wizard's labels must match what the service actually does."""
    conservative = _threshold_for_index(qtbot, VERY_CONSERVATIVE)
    aggressive = _threshold_for_index(qtbot, VERY_AGGRESSIVE)

    conservative_hits = _detected_pixels(conservative, rare_color_image)
    aggressive_hits = _detected_pixels(aggressive, rare_color_image)

    assert aggressive_hits > conservative_hits


def test_complex_scene_answer_selects_the_segment_count(app, qtbot):
    wizard = _wizard(qtbot)

    wizard.radioComplexNo.setChecked(True)
    assert wizard.get_options()['segments'] == 1

    wizard.radioComplexYes.setChecked(True)
    assert wizard.get_options()['segments'] == 4


def test_complex_scene_answer_changes_what_is_detected(app, qtbot):
    """The wizard has always sent four segments for a complex scene; the
    service read the number and did nothing with it, so the answer to the
    question made no difference to the result."""
    # Red fills a block in the bottom-right quadrant and appears as one
    # small patch in the top-left: common in the frame, rare in its quadrant
    img = np.full((1500, 2000, 3), 128, dtype=np.uint8)
    img[1000:1100, 1400:1500] = (0, 0, 255)
    img[200:202, 300:302] = (0, 0, 255)

    def detections(complex_scene):
        wizard = _wizard(qtbot)
        wizard.aggressivenessSlider.setValue(2)  # Moderate
        (wizard.radioComplexYes if complex_scene else wizard.radioComplexNo).setChecked(True)
        service = MRMapService((255, 0, 0), 3, 0, 5, False, wizard.get_options())
        with tempfile.TemporaryDirectory() as tmpdir:
            result = service.process_image(img, os.path.join(tmpdir, "test.jpg"), tmpdir, tmpdir)
        assert result.error_message is None
        return result.areas_of_interest or []

    assert detections(complex_scene=False) == []

    found = detections(complex_scene=True)
    assert len(found) == 1
    assert {tuple(p) for p in found[0]['detected_pixels']} == {(300, 200), (301, 200), (300, 201), (301, 201)}


def _label_texts(widget):
    return [label.text() for label in widget.findChildren(QLabel)]


def test_expansion_section_is_labelled_as_a_highlight(app, qtbot):
    """Threshold/hue expansion only grows the viewer highlight, so the section must not promise to change detection."""
    controller = MRMapWizardController(_config(), 'Dark')
    qtbot.addWidget(controller)

    labels = _label_texts(controller)
    assert 'Highlight Expansion (optional)' in labels
    assert not any('Detection Expansion' in text for text in labels)
    for checkbox in (controller.thresholdExpansionCheck, controller.hueExpansionCheck):
        assert 'Display only' in checkbox.toolTip()
