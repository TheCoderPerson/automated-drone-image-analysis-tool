"""The export dialogs are built from .ui files (CLAUDE.md 2.6).

These dialogs used to build their layouts in Python. They now take their
widgets from the generated ``Ui_*`` classes, so the .ui under
resources/views/images/viewer/ is the single source of the layout and every
visible string reaches the translation catalog through it.
"""

import importlib
import os
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication

APP_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), *[os.pardir] * 6))
UI_DIR = os.path.join(os.path.dirname(APP_ROOT), 'resources', 'views', 'images', 'viewer')

CONVERTED = [
    'CalTopoAPIMapDialog',
    'CalTopoAuthDialog',
    'CalTopoMethodDialog',
    'ExportProgressDialog',
    'MapExportDialog',
    'ZipExportDialog',
]


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize('name', CONVERTED)
def test_dialog_is_built_from_its_ui_file(name):
    dialog_cls = getattr(importlib.import_module(f'core.views.images.viewer.dialogs.{name}'), name)
    ui_cls = getattr(importlib.import_module(f'core.views.images.viewer.ui.{name}_ui'), f'Ui_{name}')

    assert issubclass(dialog_cls, ui_cls)
    assert os.path.isfile(os.path.join(UI_DIR, f'{name}.ui'))


def test_map_export_choices_keep_their_stable_values(app, qtbot):
    from core.views.images.viewer.dialogs.MapExportDialog import MapExportDialog

    dialog = MapExportDialog(None)
    qtbot.addWidget(dialog)

    modes = [dialog.aoi_photo_mode.itemData(i) for i in range(dialog.aoi_photo_mode.count())]
    assert modes == ['full', 'thumbnail', 'both']
    assert dialog.get_aoi_photo_mode() == 'full'

    assert dialog.export_type_group.checkedId() == 0
    dialog.caltopo_radio.setChecked(True)
    assert dialog.export_type_group.checkedId() == 1
    assert dialog.get_export_type() == 'caltopo'

    # The .ui wires the POD sub-option to its parent checkbox.
    assert not dialog.show_pod_on_map.isEnabled()
    dialog.include_pod.setChecked(True)
    assert dialog.show_pod_on_map.isEnabled()


@pytest.mark.parametrize('has_helper', [False, True])
def test_map_picker_offers_update_credentials_only_with_a_helper(app, qtbot, has_helper):
    from core.views.images.viewer.dialogs.CalTopoAPIMapDialog import CalTopoAPIMapDialog

    dialog = CalTopoAPIMapDialog(None, account_data={}, credential_helper=MagicMock() if has_helper else None)
    qtbot.addWidget(dialog)

    assert dialog.update_credentials_button.isHidden() is not has_helper


def test_map_picker_column_headers_are_translation_ready(app, qtbot):
    """The headers were hard-coded English; the .ui routes them through translate()."""
    from core.views.images.viewer.dialogs.CalTopoAPIMapDialog import CalTopoAPIMapDialog

    with patch('core.views.images.viewer.ui.CalTopoAPIMapDialog_ui.QCoreApplication.translate',
               side_effect=lambda context, text, *args: f'<{context}:{text}>'):
        dialog = CalTopoAPIMapDialog(None, account_data={})
    qtbot.addWidget(dialog)

    header = dialog.tree_widget.headerItem()
    assert [header.text(i) for i in range(3)] == [
        '<CalTopoAPIMapDialog:Name>',
        '<CalTopoAPIMapDialog:Type>',
        '<CalTopoAPIMapDialog:Last Updated>',
    ]
