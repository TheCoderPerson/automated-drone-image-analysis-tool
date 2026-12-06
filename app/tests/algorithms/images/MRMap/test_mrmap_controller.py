import pytest

from algorithms.images.MRMap.controllers.MRMapController import MRMapController
from PySide6.QtWidgets import QLabel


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


def test_colorspace_combo_popup_width_fits_items(app, qtbot):
    controller = MRMapController(_config(), 'Dark')
    qtbot.addWidget(controller)

    combo_box = controller.colorspaceComboBox
    view = combo_box.view()
    model = combo_box.model()
    widest_item = max(
        view.sizeHintForIndex(model.index(row, combo_box.modelColumn())).width()
        for row in range(combo_box.count())
    )

    assert combo_box.minimumWidth() >= combo_box.minimumSizeHint().width()
    assert view.minimumWidth() >= widest_item + 24


def test_threshold_slider_is_not_inverted(app, qtbot):
    """A higher threshold detects more, so the slider reads left to right
    like every other: it used to be drawn reversed, with help text that
    described the direction backwards."""
    controller = MRMapController(_config(), 'Dark')
    qtbot.addWidget(controller)

    assert not controller.thresholdSlider.invertedAppearance()
    assert 'RIGHT = higher threshold (more detections)' in controller.thresholdSlider.toolTip()
    assert 'Higher values = more detections' in controller.thresholdValueLabel.toolTip()


def test_get_options_reads_the_threshold_from_the_slider(app, qtbot):
    controller = MRMapController(_config(), 'Dark')
    qtbot.addWidget(controller)

    controller.thresholdSlider.setValue(42)
    assert controller.thresholdValueLabel.text() == '42'
    assert controller.get_options()['threshold'] == 42

    # The label is a display only: text put there by anything else is not
    # the setting
    controller.thresholdValueLabel.setText('500')
    assert controller.get_options()['threshold'] == 42


def test_get_options_defaults(app, qtbot):
    controller = MRMapController(_config(), 'Dark')
    qtbot.addWidget(controller)

    options = controller.get_options()
    assert options['threshold'] == 100
    assert options['segments'] == 1
    assert options['window'] == 5
    assert options['colorspace'] == 'LAB'


def test_load_options_out_of_range_threshold_shows_what_will_run(app, qtbot):
    """A stored 500 used to leave the slider at 200, the label at 500, and
    run 500 - the display and the run disagreed."""
    controller = MRMapController(_config(), 'Dark')
    qtbot.addWidget(controller)

    controller.load_options({'threshold': 500})

    assert controller.thresholdSlider.value() == 200
    assert controller.thresholdValueLabel.text() == '200'
    assert controller.get_options()['threshold'] == 200


@pytest.mark.parametrize('stored, expected', [('150', 150), ('150.0', 150), (150.4, 150), (37, 37)])
def test_load_options_accepts_the_stored_forms_of_a_threshold(app, qtbot, stored, expected):
    """Options come back from XML as strings; '150.0' used to raise here and
    then again on every get_options, because the label kept the bad text."""
    controller = MRMapController(_config(), 'Dark')
    qtbot.addWidget(controller)

    controller.load_options({'threshold': stored})

    assert controller.thresholdSlider.value() == expected
    assert controller.thresholdValueLabel.text() == str(expected)
    assert controller.get_options()['threshold'] == expected


@pytest.mark.parametrize('stored', ['abc', None, '', 'nan', 'inf'])
def test_load_options_ignores_a_threshold_that_is_not_a_number(app, qtbot, stored):
    controller = MRMapController(_config(), 'Dark')
    qtbot.addWidget(controller)
    controller.thresholdSlider.setValue(60)

    controller.load_options({'threshold': stored})

    assert controller.thresholdSlider.value() == 60
    assert controller.thresholdValueLabel.text() == '60'
    assert controller.get_options()['threshold'] == 60


def test_load_options_same_threshold_still_syncs_the_label(app, qtbot):
    controller = MRMapController(_config(), 'Dark')
    qtbot.addWidget(controller)
    controller.thresholdValueLabel.setText('stale')

    controller.load_options({'threshold': 100})  # the slider is already at 100

    assert controller.thresholdValueLabel.text() == '100'


def test_options_round_trip_through_load_options(app, qtbot):
    source = MRMapController(_config(), 'Dark')
    qtbot.addWidget(source)
    source.thresholdSlider.setValue(73)
    source.segmentsComboBox.setCurrentIndex(source.segmentsComboBox.findData(9))
    source.windowSpinBox.setValue(7)
    source.colorspaceComboBox.setCurrentIndex(source.colorspaceComboBox.findData('HSV'))
    options = source.get_options()

    # As XmlService hands them back: every value a string
    target = MRMapController(_config(), 'Dark')
    qtbot.addWidget(target)
    target.load_options({key: str(value) for key, value in options.items()})

    assert target.get_options() == options


def _label_texts(widget):
    return [label.text() for label in widget.findChildren(QLabel)]


def test_expansion_section_is_labelled_as_a_highlight(app, qtbot):
    """Threshold/hue expansion only grows the viewer highlight, so the section must not promise to change detection."""
    controller = MRMapController(_config(), 'Dark')
    qtbot.addWidget(controller)

    labels = _label_texts(controller)
    assert 'Highlight Expansion (optional)' in labels
    assert not any('Detection Expansion' in text for text in labels)
    for checkbox in (controller.thresholdExpansionCheckBox, controller.hueExpansionCheckBox):
        assert 'Display only' in checkbox.toolTip()
