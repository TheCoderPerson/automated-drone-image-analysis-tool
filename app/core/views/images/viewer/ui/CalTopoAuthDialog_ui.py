# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'CalTopoAuthDialog.ui'
##
## Created by: Qt User Interface Compiler version 6.10.2
##
## WARNING! All changes made in this file will be lost when recompiling UI file!
################################################################################

from PySide6.QtCore import (QCoreApplication, QDate, QDateTime, QLocale,
    QMetaObject, QObject, QPoint, QRect,
    QSize, QTime, QUrl, Qt)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QCursor,
    QFont, QFontDatabase, QGradient, QIcon,
    QImage, QKeySequence, QLinearGradient, QPainter,
    QPalette, QPixmap, QRadialGradient, QTransform)
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QSpacerItem, QVBoxLayout,
    QWidget)

class Ui_CalTopoAuthDialog(object):
    def setupUi(self, CalTopoAuthDialog):
        if not CalTopoAuthDialog.objectName():
            CalTopoAuthDialog.setObjectName(u"CalTopoAuthDialog")
        CalTopoAuthDialog.setWindowModality(Qt.WindowModality.WindowModal)
        CalTopoAuthDialog.resize(800, 600)
        CalTopoAuthDialog.setMinimumSize(QSize(800, 600))
        self.mainLayout = QVBoxLayout(CalTopoAuthDialog)
        self.mainLayout.setSpacing(5)
        self.mainLayout.setObjectName(u"mainLayout")
        self.mainLayout.setContentsMargins(5, 5, 5, 5)
        self.mapInfoLayout = QHBoxLayout()
        self.mapInfoLayout.setObjectName(u"mapInfoLayout")
        self.mapInfoLayout.setContentsMargins(0, 0, 0, 0)
        self.current_map_label = QLabel(CalTopoAuthDialog)
        self.current_map_label.setObjectName(u"current_map_label")
        self.current_map_label.setStyleSheet(u"padding: 5px; font-size: 11px; color: palette(placeholder-text);")

        self.mapInfoLayout.addWidget(self.current_map_label)

        self.instructions_label = QLabel(CalTopoAuthDialog)
        self.instructions_label.setObjectName(u"instructions_label")
        self.instructions_label.setStyleSheet(u"padding: 5px; font-size: 10px; color: #888;")

        self.mapInfoLayout.addWidget(self.instructions_label)

        self.mapInfoSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.mapInfoLayout.addItem(self.mapInfoSpacer)


        self.mainLayout.addLayout(self.mapInfoLayout)

        self.web_view_container = QVBoxLayout()
        self.web_view_container.setObjectName(u"web_view_container")

        self.mainLayout.addLayout(self.web_view_container)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.setObjectName(u"buttonLayout")
        self.buttonSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.buttonLayout.addItem(self.buttonSpacer)

        self.manual_done_button = QPushButton(CalTopoAuthDialog)
        self.manual_done_button.setObjectName(u"manual_done_button")
        self.manual_done_button.setEnabled(False)
        self.manual_done_button.setAutoDefault(False)

        self.buttonLayout.addWidget(self.manual_done_button)

        self.cancel_button = QPushButton(CalTopoAuthDialog)
        self.cancel_button.setObjectName(u"cancel_button")
        self.cancel_button.setAutoDefault(False)

        self.buttonLayout.addWidget(self.cancel_button)


        self.mainLayout.addLayout(self.buttonLayout)

        self.mainLayout.setStretch(1, 1)

        self.retranslateUi(CalTopoAuthDialog)
        self.cancel_button.clicked.connect(CalTopoAuthDialog.reject)

        self.manual_done_button.setDefault(False)
        self.cancel_button.setDefault(False)


        QMetaObject.connectSlotsByName(CalTopoAuthDialog)
    # setupUi

    def retranslateUi(self, CalTopoAuthDialog):
        CalTopoAuthDialog.setWindowTitle(QCoreApplication.translate("CalTopoAuthDialog", u"CalTopo Login & Map Selection", None))
        self.current_map_label.setText(QCoreApplication.translate("CalTopoAuthDialog", u"Current map: Not selected", None))
        self.instructions_label.setText(QCoreApplication.translate("CalTopoAuthDialog", u"(Login \u2192 Navigate to your map \u2192 Click 'I'm Logged In')", None))
#if QT_CONFIG(tooltip)
        self.manual_done_button.setToolTip(QCoreApplication.translate("CalTopoAuthDialog", u"Click this after logging in and navigating to your map", None))
#endif // QT_CONFIG(tooltip)
        self.manual_done_button.setText(QCoreApplication.translate("CalTopoAuthDialog", u"I'm Logged In - Export Data", None))
        self.cancel_button.setText(QCoreApplication.translate("CalTopoAuthDialog", u"Cancel", None))
    # retranslateUi

