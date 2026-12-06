from algorithms.images.MRMap.controllers.MRMapController import MRMapController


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


def _controller(qtbot):
    controller = MRMapController(_config(), 'Dark')
    qtbot.addWidget(controller)
    return controller


def _as_saved(options):
    """Options as XmlService hands them back: text, with falsy values empty."""
    return {key: (str(value) if value else '') for key, value in options.items()}


def test_threshold_slider_runs_low_to_high_left_to_right(app, qtbot):
    """MRMapService flags pixels whose bin count is below the threshold, so
    right (higher) must be the end that finds more - as in the wizard."""
    controller = _controller(qtbot)
    slider = controller.thresholdSlider

    assert slider.invertedAppearance() is False
    assert slider.invertedControls() is False
    assert (slider.minimum(), slider.maximum(), slider.value()) == (1, 200, 100)


def test_threshold_slider_value_reaches_the_options(app, qtbot):
    controller = _controller(qtbot)

    controller.thresholdSlider.setValue(150)

    assert controller.thresholdValueLabel.text() == '150'
    assert controller.get_options()['threshold'] == 150


def test_threshold_tooltips_say_higher_finds_more(app, qtbot):
    controller = _controller(qtbot)
    lines = controller.thresholdSlider.toolTip().splitlines()

    lower = next(line for line in lines if 'Lower values' in line)
    higher = next(line for line in lines if 'Higher values' in line)
    assert 'Less sensitive' in lower
    assert 'Very sensitive' in higher
    assert 'inverted' not in controller.thresholdSlider.toolTip().lower()
    assert 'Higher values = more sensitive' in controller.thresholdValueLabel.toolTip()


def test_options_survive_being_saved_and_reloaded_as_text(app, qtbot):
    source = _controller(qtbot)
    source.thresholdSlider.setValue(37)
    source.segmentsComboBox.setCurrentIndex(source.segmentsComboBox.findData(9))
    source.windowSpinBox.setValue(7)
    source.colorspaceComboBox.setCurrentIndex(source.colorspaceComboBox.findData('HSV'))
    source.thresholdExpansionCheckBox.setChecked(True)
    options = source.get_options()
    assert (options['threshold'], options['segments'], options['window'], options['colorspace']) == (37, 9, 7, 'HSV')

    target = _controller(qtbot)
    target.load_options(_as_saved(options))

    assert target.get_options() == options
    assert target.thresholdSlider.value() == 37


def test_every_segment_choice_is_offered_as_a_number(app, qtbot):
    controller = _controller(qtbot)
    combo = controller.segmentsComboBox
    assert [combo.itemData(i) for i in range(combo.count())] == [1, 2, 4, 6, 9, 16, 25, 36]
