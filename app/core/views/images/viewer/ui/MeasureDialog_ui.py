# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'MeasureDialog.ui'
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
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSizePolicy, QSpacerItem, QVBoxLayout, QWidget)

class Ui_MeasureDialog(object):
    def setupUi(self, MeasureDialog):
        if not MeasureDialog.objectName():
            MeasureDialog.setObjectName(u"MeasureDialog")
        MeasureDialog.resize(320, 260)
        MeasureDialog.setMinimumSize(QSize(320, 0))
        MeasureDialog.setModal(False)
        self.verticalLayout = QVBoxLayout(MeasureDialog)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.shadow_mode_checkbox = QCheckBox(MeasureDialog)
        self.shadow_mode_checkbox.setObjectName(u"shadow_mode_checkbox")

        self.verticalLayout.addWidget(self.shadow_mode_checkbox)

        self.gsd_group = QGroupBox(MeasureDialog)
        self.gsd_group.setObjectName(u"gsd_group")
        self.gsd_layout = QHBoxLayout(self.gsd_group)
        self.gsd_layout.setObjectName(u"gsd_layout")
        self.gsd_label = QLabel(self.gsd_group)
        self.gsd_label.setObjectName(u"gsd_label")

        self.gsd_layout.addWidget(self.gsd_label)

        self.gsd_input = QLineEdit(self.gsd_group)
        self.gsd_input.setObjectName(u"gsd_input")

        self.gsd_layout.addWidget(self.gsd_input)

        self.gsd_unit_label = QLabel(self.gsd_group)
        self.gsd_unit_label.setObjectName(u"gsd_unit_label")

        self.gsd_layout.addWidget(self.gsd_unit_label)


        self.verticalLayout.addWidget(self.gsd_group)

        self.distance_group = QGroupBox(MeasureDialog)
        self.distance_group.setObjectName(u"distance_group")
        self.distance_layout = QHBoxLayout(self.distance_group)
        self.distance_layout.setObjectName(u"distance_layout")
        self.distance_label = QLabel(self.distance_group)
        self.distance_label.setObjectName(u"distance_label")

        self.distance_layout.addWidget(self.distance_label)

        self.distance_display = QLabel(self.distance_group)
        self.distance_display.setObjectName(u"distance_display")
        self.distance_display.setStyleSheet(u"QLabel { font-weight: bold; font-size: 14pt; }")

        self.distance_layout.addWidget(self.distance_display)

        self.distance_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.distance_layout.addItem(self.distance_spacer)


        self.verticalLayout.addWidget(self.distance_group)

        self.shadow_group = QGroupBox(MeasureDialog)
        self.shadow_group.setObjectName(u"shadow_group")
        self.shadow_layout = QVBoxLayout(self.shadow_group)
        self.shadow_layout.setObjectName(u"shadow_layout")
        self.shadow_height_display = QLabel(self.shadow_group)
        self.shadow_height_display.setObjectName(u"shadow_height_display")
        self.shadow_height_display.setStyleSheet(u"QLabel { font-weight: bold; font-size: 14pt; }")

        self.shadow_layout.addWidget(self.shadow_height_display)

        self.shadow_details = QLabel(self.shadow_group)
        self.shadow_details.setObjectName(u"shadow_details")
        self.shadow_details.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.shadow_details.setWordWrap(True)

        self.shadow_layout.addWidget(self.shadow_details)

        self.shadow_warnings = QLabel(self.shadow_group)
        self.shadow_warnings.setObjectName(u"shadow_warnings")
        self.shadow_warnings.setStyleSheet(u"QLabel { color: #b8860b; font-size: 9pt; }")
        self.shadow_warnings.setWordWrap(True)

        self.shadow_layout.addWidget(self.shadow_warnings)

        self.shadow_override_button = QPushButton(self.shadow_group)
        self.shadow_override_button.setObjectName(u"shadow_override_button")

        self.shadow_layout.addWidget(self.shadow_override_button)


        self.verticalLayout.addWidget(self.shadow_group)

        self.instructions = QLabel(MeasureDialog)
        self.instructions.setObjectName(u"instructions")
        self.instructions.setStyleSheet(u"QLabel { color: gray; }")
        self.instructions.setWordWrap(True)

        self.verticalLayout.addWidget(self.instructions)

        self.button_layout = QHBoxLayout()
        self.button_layout.setObjectName(u"button_layout")
        self.clear_button = QPushButton(MeasureDialog)
        self.clear_button.setObjectName(u"clear_button")

        self.button_layout.addWidget(self.clear_button)

        self.button_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.button_layout.addItem(self.button_spacer)

        self.close_button = QPushButton(MeasureDialog)
        self.close_button.setObjectName(u"close_button")

        self.button_layout.addWidget(self.close_button)


        self.verticalLayout.addLayout(self.button_layout)

        self.bottom_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.verticalLayout.addItem(self.bottom_spacer)


        self.retranslateUi(MeasureDialog)

        QMetaObject.connectSlotsByName(MeasureDialog)
    # setupUi

    def retranslateUi(self, MeasureDialog):
        MeasureDialog.setWindowTitle(QCoreApplication.translate("MeasureDialog", u"Measure Distance", None))
#if QT_CONFIG(tooltip)
        self.shadow_mode_checkbox.setToolTip(QCoreApplication.translate("MeasureDialog", u"When checked, the two clicks estimate the height of a vertical object from its shadow. Click the base of the object first, then the tip of its shadow.", None))
#endif // QT_CONFIG(tooltip)
        self.shadow_mode_checkbox.setText(QCoreApplication.translate("MeasureDialog", u"Measure Shadow", None))
        self.gsd_group.setTitle(QCoreApplication.translate("MeasureDialog", u"Ground Sample Distance", None))
        self.gsd_label.setText(QCoreApplication.translate("MeasureDialog", u"GSD:", None))
        self.gsd_input.setPlaceholderText(QCoreApplication.translate("MeasureDialog", u"Enter GSD value", None))
        self.gsd_unit_label.setText(QCoreApplication.translate("MeasureDialog", u"cm/px", None))
        self.distance_group.setTitle(QCoreApplication.translate("MeasureDialog", u"Measurement", None))
        self.distance_label.setText(QCoreApplication.translate("MeasureDialog", u"Distance:", None))
        self.distance_display.setText(QCoreApplication.translate("MeasureDialog", u"--", None))
        self.shadow_group.setTitle(QCoreApplication.translate("MeasureDialog", u"Shadow Height Estimate", None))
        self.shadow_height_display.setText(QCoreApplication.translate("MeasureDialog", u"--", None))
#if QT_CONFIG(tooltip)
        self.shadow_override_button.setToolTip(QCoreApplication.translate("MeasureDialog", u"Force the estimate with the current base/tip clicks even though the drawn line doesn't match the expected shadow direction. Use only when you're confident the geometry is correct.", None))
#endif // QT_CONFIG(tooltip)
        self.shadow_override_button.setText(QCoreApplication.translate("MeasureDialog", u"Use Anyway", None))
        self.clear_button.setText(QCoreApplication.translate("MeasureDialog", u"Clear", None))
        self.close_button.setText(QCoreApplication.translate("MeasureDialog", u"Close", None))
    # retranslateUi

