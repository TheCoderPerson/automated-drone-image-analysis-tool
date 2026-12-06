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
        MeasureDialog.resize(360, 300)
        MeasureDialog.setMinimumSize(QSize(320, 0))
        MeasureDialog.setModal(False)
        self.mainLayout = QVBoxLayout(MeasureDialog)
        self.mainLayout.setObjectName(u"mainLayout")
        self.shadow_mode_checkbox = QCheckBox(MeasureDialog)
        self.shadow_mode_checkbox.setObjectName(u"shadow_mode_checkbox")

        self.mainLayout.addWidget(self.shadow_mode_checkbox)

        self.gsd_group = QGroupBox(MeasureDialog)
        self.gsd_group.setObjectName(u"gsd_group")
        self.gsdGroupLayout = QVBoxLayout(self.gsd_group)
        self.gsdGroupLayout.setObjectName(u"gsdGroupLayout")
        self.gsdRowLayout = QHBoxLayout()
        self.gsdRowLayout.setObjectName(u"gsdRowLayout")
        self.gsd_label = QLabel(self.gsd_group)
        self.gsd_label.setObjectName(u"gsd_label")

        self.gsdRowLayout.addWidget(self.gsd_label)

        self.gsd_input = QLineEdit(self.gsd_group)
        self.gsd_input.setObjectName(u"gsd_input")

        self.gsdRowLayout.addWidget(self.gsd_input)

        self.gsd_unit_label = QLabel(self.gsd_group)
        self.gsd_unit_label.setObjectName(u"gsd_unit_label")

        self.gsdRowLayout.addWidget(self.gsd_unit_label)

        self.gsd_reset_button = QPushButton(self.gsd_group)
        self.gsd_reset_button.setObjectName(u"gsd_reset_button")
        self.gsd_reset_button.setAutoDefault(False)

        self.gsdRowLayout.addWidget(self.gsd_reset_button)


        self.gsdGroupLayout.addLayout(self.gsdRowLayout)

        self.gsd_hint = QLabel(self.gsd_group)
        self.gsd_hint.setObjectName(u"gsd_hint")
        self.gsd_hint.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.gsd_hint.setText(u"")
        self.gsd_hint.setWordWrap(True)

        self.gsdGroupLayout.addWidget(self.gsd_hint)


        self.mainLayout.addWidget(self.gsd_group)

        self.distance_group = QGroupBox(MeasureDialog)
        self.distance_group.setObjectName(u"distance_group")
        self.distanceLayout = QHBoxLayout(self.distance_group)
        self.distanceLayout.setObjectName(u"distanceLayout")
        self.distance_label = QLabel(self.distance_group)
        self.distance_label.setObjectName(u"distance_label")

        self.distanceLayout.addWidget(self.distance_label)

        self.distance_display = QLabel(self.distance_group)
        self.distance_display.setObjectName(u"distance_display")
        self.distance_display.setStyleSheet(u"QLabel { font-weight: bold; font-size: 14pt; }")
        self.distance_display.setText(u"--")

        self.distanceLayout.addWidget(self.distance_display)

        self.distanceSpacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.distanceLayout.addItem(self.distanceSpacer)


        self.mainLayout.addWidget(self.distance_group)

        self.shadow_group = QGroupBox(MeasureDialog)
        self.shadow_group.setObjectName(u"shadow_group")
        self.shadowLayout = QVBoxLayout(self.shadow_group)
        self.shadowLayout.setObjectName(u"shadowLayout")
        self.shadow_height_display = QLabel(self.shadow_group)
        self.shadow_height_display.setObjectName(u"shadow_height_display")
        self.shadow_height_display.setStyleSheet(u"QLabel { font-weight: bold; font-size: 14pt; }")
        self.shadow_height_display.setText(u"--")

        self.shadowLayout.addWidget(self.shadow_height_display)

        self.shadow_details = QLabel(self.shadow_group)
        self.shadow_details.setObjectName(u"shadow_details")
        self.shadow_details.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.shadow_details.setText(u"")
        self.shadow_details.setWordWrap(True)

        self.shadowLayout.addWidget(self.shadow_details)

        self.shadow_warnings = QLabel(self.shadow_group)
        self.shadow_warnings.setObjectName(u"shadow_warnings")
        self.shadow_warnings.setStyleSheet(u"QLabel { color: #b8860b; font-size: 9pt; }")
        self.shadow_warnings.setText(u"")
        self.shadow_warnings.setWordWrap(True)

        self.shadowLayout.addWidget(self.shadow_warnings)

        self.shadow_override_button = QPushButton(self.shadow_group)
        self.shadow_override_button.setObjectName(u"shadow_override_button")
        self.shadow_override_button.setAutoDefault(False)

        self.shadowLayout.addWidget(self.shadow_override_button)


        self.mainLayout.addWidget(self.shadow_group)

        self.instructions = QLabel(MeasureDialog)
        self.instructions.setObjectName(u"instructions")
        self.instructions.setStyleSheet(u"QLabel { color: gray; }")
        self.instructions.setText(u"")
        self.instructions.setWordWrap(True)

        self.mainLayout.addWidget(self.instructions)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.setObjectName(u"buttonLayout")
        self.clear_button = QPushButton(MeasureDialog)
        self.clear_button.setObjectName(u"clear_button")
        self.clear_button.setAutoDefault(False)

        self.buttonLayout.addWidget(self.clear_button)

        self.buttonSpacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.buttonLayout.addItem(self.buttonSpacer)

        self.close_button = QPushButton(MeasureDialog)
        self.close_button.setObjectName(u"close_button")
        self.close_button.setAutoDefault(False)

        self.buttonLayout.addWidget(self.close_button)


        self.mainLayout.addLayout(self.buttonLayout)

        self.bottomSpacer = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.mainLayout.addItem(self.bottomSpacer)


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
#if QT_CONFIG(tooltip)
        self.gsd_input.setToolTip(QCoreApplication.translate("MeasureDialog", u"Leave as shown to use this image's own scale, or type a GSD to apply it to every image until you reset it.", None))
#endif // QT_CONFIG(tooltip)
        self.gsd_input.setPlaceholderText(QCoreApplication.translate("MeasureDialog", u"Enter GSD value", None))
        self.gsd_unit_label.setText(QCoreApplication.translate("MeasureDialog", u"cm/px", None))
#if QT_CONFIG(tooltip)
        self.gsd_reset_button.setToolTip(QCoreApplication.translate("MeasureDialog", u"Discard the GSD you entered and use each image's own scale.", None))
#endif // QT_CONFIG(tooltip)
        self.gsd_reset_button.setText(QCoreApplication.translate("MeasureDialog", u"Reset", None))
        self.distance_group.setTitle(QCoreApplication.translate("MeasureDialog", u"Measurement", None))
        self.distance_label.setText(QCoreApplication.translate("MeasureDialog", u"Distance:", None))
        self.shadow_group.setTitle(QCoreApplication.translate("MeasureDialog", u"Shadow Height Estimate", None))
#if QT_CONFIG(tooltip)
        self.shadow_override_button.setToolTip(QCoreApplication.translate("MeasureDialog", u"Force the estimate with the current base/tip clicks even though the drawn line doesn't match the expected shadow direction. Use only when you're confident the geometry is correct.", None))
#endif // QT_CONFIG(tooltip)
        self.shadow_override_button.setText(QCoreApplication.translate("MeasureDialog", u"Use Anyway", None))
        self.clear_button.setText(QCoreApplication.translate("MeasureDialog", u"Clear", None))
        self.close_button.setText(QCoreApplication.translate("MeasureDialog", u"Close", None))
    # retranslateUi

