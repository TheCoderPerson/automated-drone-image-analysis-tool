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
