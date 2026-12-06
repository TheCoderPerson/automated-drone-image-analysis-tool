"""
CalTopoMethodDialog - Dialog for selecting CalTopo export method.

Allows users to choose between browser-based authentication or API-based
authentication for CalTopo exports.
"""

from PySide6.QtWidgets import QDialog
from PySide6.QtCore import Signal

from core.views.images.viewer.ui.CalTopoMethodDialog_ui import Ui_CalTopoMethodDialog
from helpers.TranslationMixin import TranslationMixin


class CalTopoMethodDialog(TranslationMixin, QDialog, Ui_CalTopoMethodDialog):
    """
    Dialog for selecting CalTopo export method.

    Provides options to choose between:
    - Browser-based authentication (traditional login)
    - API-based authentication (recommended for Teams accounts)

    Also the one place to sign out: the controller showing the dialog
    connects ``sign_out_requested``.

    Layout lives in resources/views/images/viewer/CalTopoMethodDialog.ui.
    """

    sign_out_requested = Signal()

    def __init__(self, parent=None):
        """
        Initialize the CalTopo method selection dialog.

        Args:
            parent: Parent widget
        """
        super().__init__(parent)
        self.setupUi(self)
        self._apply_translations()

        self.method_group.setId(self.api_radio, 0)
        self.method_group.setId(self.browser_radio, 1)
        self.sign_out_button.clicked.connect(self.sign_out_requested)

    def get_selected_method(self):
        """
        Get the selected export method.

        Returns:
            str: 'api' or 'browser'
        """
        return 'api' if self.api_radio.isChecked() else 'browser'
