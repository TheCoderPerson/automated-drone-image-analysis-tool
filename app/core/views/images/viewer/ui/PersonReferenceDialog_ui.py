# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'PersonReferenceDialog.ui'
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
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
    QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QSpacerItem, QSpinBox,
    QVBoxLayout, QWidget)

class Ui_PersonReferenceDialog(object):
    def setupUi(self, PersonReferenceDialog):
        if not PersonReferenceDialog.objectName():
            PersonReferenceDialog.setObjectName(u"PersonReferenceDialog")
        PersonReferenceDialog.resize(420, 360)
        PersonReferenceDialog.setMinimumSize(QSize(340, 0))
        PersonReferenceDialog.setModal(False)
        self.verticalLayout = QVBoxLayout(PersonReferenceDialog)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.params_group = QGroupBox(PersonReferenceDialog)
        self.params_group.setObjectName(u"params_group")
        self.form = QFormLayout(self.params_group)
        self.form.setObjectName(u"form")
        self.size_form_label = QLabel(self.params_group)
        self.size_form_label.setObjectName(u"size_form_label")

        self.form.setWidget(0, QFormLayout.ItemRole.LabelRole, self.size_form_label)

        self.size_combo = QComboBox(self.params_group)
        self.size_combo.setObjectName(u"size_combo")

        self.form.setWidget(0, QFormLayout.ItemRole.FieldRole, self.size_combo)

        self.show_form_label = QLabel(self.params_group)
        self.show_form_label.setObjectName(u"show_form_label")

        self.form.setWidget(1, QFormLayout.ItemRole.LabelRole, self.show_form_label)

        self.poses_row = QHBoxLayout()
        self.poses_row.setObjectName(u"poses_row")
        self.standing_check = QCheckBox(self.params_group)
        self.standing_check.setObjectName(u"standing_check")

        self.poses_row.addWidget(self.standing_check)

        self.recumbent_check = QCheckBox(self.params_group)
        self.recumbent_check.setObjectName(u"recumbent_check")

        self.poses_row.addWidget(self.recumbent_check)

        self.sitting_check = QCheckBox(self.params_group)
        self.sitting_check.setObjectName(u"sitting_check")

        self.poses_row.addWidget(self.sitting_check)


        self.form.setLayout(1, QFormLayout.ItemRole.FieldRole, self.poses_row)

        self.rotation_form_label = QLabel(self.params_group)
        self.rotation_form_label.setObjectName(u"rotation_form_label")

        self.form.setWidget(2, QFormLayout.ItemRole.LabelRole, self.rotation_form_label)

        self.rotation_spin = QSpinBox(self.params_group)
        self.rotation_spin.setObjectName(u"rotation_spin")
        self.rotation_spin.setWrapping(True)
        self.rotation_spin.setSuffix(u"\u00b0")
        self.rotation_spin.setMaximum(359)

        self.form.setWidget(2, QFormLayout.ItemRole.FieldRole, self.rotation_spin)

        self.shadow_check = QCheckBox(self.params_group)
        self.shadow_check.setObjectName(u"shadow_check")

        self.form.setWidget(3, QFormLayout.ItemRole.FieldRole, self.shadow_check)

        self.terrain_check = QCheckBox(self.params_group)
        self.terrain_check.setObjectName(u"terrain_check")

        self.form.setWidget(4, QFormLayout.ItemRole.FieldRole, self.terrain_check)

        self.color_form_label = QLabel(self.params_group)
        self.color_form_label.setObjectName(u"color_form_label")

        self.form.setWidget(5, QFormLayout.ItemRole.LabelRole, self.color_form_label)

        self.color_row = QHBoxLayout()
        self.color_row.setObjectName(u"color_row")
        self.color_button = QPushButton(self.params_group)
        self.color_button.setObjectName(u"color_button")
        self.color_button.setMinimumSize(QSize(60, 0))
        self.color_button.setMaximumSize(QSize(60, 16777215))

        self.color_row.addWidget(self.color_button)

        self.color_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.color_row.addItem(self.color_spacer)


        self.form.setLayout(5, QFormLayout.ItemRole.FieldRole, self.color_row)


        self.verticalLayout.addWidget(self.params_group)

        self.status_label = QLabel(PersonReferenceDialog)
        self.status_label.setObjectName(u"status_label")
        self.status_label.setStyleSheet(u"QLabel { color: #d9822b; }")
        self.status_label.setWordWrap(True)

        self.verticalLayout.addWidget(self.status_label)

        self.swap_row = QHBoxLayout()
        self.swap_row.setObjectName(u"swap_row")
        self.trace_swap_button = QPushButton(PersonReferenceDialog)
        self.trace_swap_button.setObjectName(u"trace_swap_button")

        self.swap_row.addWidget(self.trace_swap_button)

        self.swap_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.swap_row.addItem(self.swap_spacer)


        self.verticalLayout.addLayout(self.swap_row)

        self.sun_label = QLabel(PersonReferenceDialog)
        self.sun_label.setObjectName(u"sun_label")
        self.sun_label.setStyleSheet(u"QLabel { color: gray; }")
        self.sun_label.setWordWrap(True)

        self.verticalLayout.addWidget(self.sun_label)

        self.instructions_label = QLabel(PersonReferenceDialog)
        self.instructions_label.setObjectName(u"instructions_label")
        self.instructions_label.setStyleSheet(u"QLabel { color: gray; }")
        self.instructions_label.setWordWrap(True)

        self.verticalLayout.addWidget(self.instructions_label)

        self.button_row = QHBoxLayout()
        self.button_row.setObjectName(u"button_row")
        self.recenter_button = QPushButton(PersonReferenceDialog)
        self.recenter_button.setObjectName(u"recenter_button")

        self.button_row.addWidget(self.recenter_button)

        self.trace_shadow_button = QPushButton(PersonReferenceDialog)
        self.trace_shadow_button.setObjectName(u"trace_shadow_button")
        self.trace_shadow_button.setEnabled(False)

        self.button_row.addWidget(self.trace_shadow_button)

        self.adjust_clock_button = QPushButton(PersonReferenceDialog)
        self.adjust_clock_button.setObjectName(u"adjust_clock_button")

        self.button_row.addWidget(self.adjust_clock_button)

        self.flight_log_button = QPushButton(PersonReferenceDialog)
        self.flight_log_button.setObjectName(u"flight_log_button")

        self.button_row.addWidget(self.flight_log_button)

        self.button_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.button_row.addItem(self.button_spacer)

        self.close_button = QPushButton(PersonReferenceDialog)
        self.close_button.setObjectName(u"close_button")

        self.button_row.addWidget(self.close_button)


        self.verticalLayout.addLayout(self.button_row)

        self.bottom_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.verticalLayout.addItem(self.bottom_spacer)

#if QT_CONFIG(shortcut)
        self.size_form_label.setBuddy(self.size_combo)
        self.rotation_form_label.setBuddy(self.rotation_spin)
        self.color_form_label.setBuddy(self.color_button)
#endif // QT_CONFIG(shortcut)

        self.retranslateUi(PersonReferenceDialog)

        QMetaObject.connectSlotsByName(PersonReferenceDialog)
    # setupUi

    def retranslateUi(self, PersonReferenceDialog):
        PersonReferenceDialog.setWindowTitle(QCoreApplication.translate("PersonReferenceDialog", u"Person Size Reference", None))
        self.params_group.setTitle(QCoreApplication.translate("PersonReferenceDialog", u"Reference Person", None))
        self.size_form_label.setText(QCoreApplication.translate("PersonReferenceDialog", u"Size:", None))
        self.show_form_label.setText(QCoreApplication.translate("PersonReferenceDialog", u"Show:", None))
        self.standing_check.setText(QCoreApplication.translate("PersonReferenceDialog", u"Standing", None))
        self.recumbent_check.setText(QCoreApplication.translate("PersonReferenceDialog", u"Lying down", None))
        self.sitting_check.setText(QCoreApplication.translate("PersonReferenceDialog", u"Sitting", None))
        self.rotation_form_label.setText(QCoreApplication.translate("PersonReferenceDialog", u"Rotation:", None))
#if QT_CONFIG(tooltip)
        self.rotation_spin.setToolTip(QCoreApplication.translate("PersonReferenceDialog", u"Rotate the person on the ground to line it up with an object", None))
#endif // QT_CONFIG(tooltip)
        self.shadow_check.setText(QCoreApplication.translate("PersonReferenceDialog", u"Show shadows (from capture time)", None))
        self.terrain_check.setText(QCoreApplication.translate("PersonReferenceDialog", u"Use terrain elevation (DEM)", None))
        self.color_form_label.setText(QCoreApplication.translate("PersonReferenceDialog", u"Color:", None))
#if QT_CONFIG(tooltip)
        self.color_button.setToolTip(QCoreApplication.translate("PersonReferenceDialog", u"Click to choose overlay color", None))
#endif // QT_CONFIG(tooltip)
#if QT_CONFIG(tooltip)
        self.trace_swap_button.setToolTip(QCoreApplication.translate("PersonReferenceDialog", u"The traced line fits the sun in both directions. Switch to the time of day it gives when read the other way round.", None))
#endif // QT_CONFIG(tooltip)
        self.trace_swap_button.setText(QCoreApplication.translate("PersonReferenceDialog", u"Swap direction", None))
        self.instructions_label.setText(QCoreApplication.translate("PersonReferenceDialog", u"Drag the white handle to position the reference person. Silhouettes are drawn at true ground scale for this image's altitude and camera angle.", None))
#if QT_CONFIG(tooltip)
        self.recenter_button.setToolTip(QCoreApplication.translate("PersonReferenceDialog", u"Bring the reference person to the center of the current view", None))
#endif // QT_CONFIG(tooltip)
        self.recenter_button.setText(QCoreApplication.translate("PersonReferenceDialog", u"Recenter", None))
#if QT_CONFIG(tooltip)
        self.trace_shadow_button.setToolTip(QCoreApplication.translate("PersonReferenceDialog", u"Derive the time of day from a real shadow: click the base of an object casting a shadow (rock, tree, post), then the tip of its shadow. The solved time drives the rendered shadows.", None))
#endif // QT_CONFIG(tooltip)
        self.trace_shadow_button.setText(QCoreApplication.translate("PersonReferenceDialog", u"Trace shadow...", None))
        self.adjust_clock_button.setText(QCoreApplication.translate("PersonReferenceDialog", u"Adjust camera clock...", None))
#if QT_CONFIG(tooltip)
        self.flight_log_button.setToolTip(QCoreApplication.translate("PersonReferenceDialog", u"Attach a ForeFlight track log CSV to stamp true aircraft attitude (bank/pitch) and GPS-accurate capture times onto these images.", None))
#endif // QT_CONFIG(tooltip)
        self.flight_log_button.setText(QCoreApplication.translate("PersonReferenceDialog", u"Flight track log...", None))
        self.close_button.setText(QCoreApplication.translate("PersonReferenceDialog", u"Close", None))
    # retranslateUi

