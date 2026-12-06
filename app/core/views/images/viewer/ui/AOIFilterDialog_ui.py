# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'AOIFilterDialog.ui'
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
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDoubleSpinBox,
    QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QRadioButton,
    QScrollArea, QSizePolicy, QSlider, QSpacerItem,
    QSpinBox, QVBoxLayout, QWidget)

class Ui_AOIFilterDialog(object):
    def setupUi(self, AOIFilterDialog):
        if not AOIFilterDialog.objectName():
            AOIFilterDialog.setObjectName(u"AOIFilterDialog")
        AOIFilterDialog.resize(480, 640)
        AOIFilterDialog.setMinimumSize(QSize(460, 420))
        AOIFilterDialog.setModal(True)
        self.outer_layout = QVBoxLayout(AOIFilterDialog)
        self.outer_layout.setObjectName(u"outer_layout")
        self.scroll_area = QScrollArea(AOIFilterDialog)
        self.scroll_area.setObjectName(u"scroll_area")
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_contents = QWidget()
        self.scroll_contents.setObjectName(u"scroll_contents")
        self.content_layout = QVBoxLayout(self.scroll_contents)
        self.content_layout.setObjectName(u"content_layout")
        self.instructions_label = QLabel(self.scroll_contents)
        self.instructions_label.setObjectName(u"instructions_label")
        self.instructions_label.setWordWrap(True)

        self.content_layout.addWidget(self.instructions_label)

        self.flagged_group = QGroupBox(self.scroll_contents)
        self.flagged_group.setObjectName(u"flagged_group")
        self.flagged_layout = QVBoxLayout(self.flagged_group)
        self.flagged_layout.setObjectName(u"flagged_layout")
        self.flagged_filter_enabled = QCheckBox(self.flagged_group)
        self.flagged_filter_enabled.setObjectName(u"flagged_filter_enabled")

        self.flagged_layout.addWidget(self.flagged_filter_enabled)

        self.flagged_info_label = QLabel(self.flagged_group)
        self.flagged_info_label.setObjectName(u"flagged_info_label")
        self.flagged_info_label.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.flagged_info_label.setWordWrap(True)

        self.flagged_layout.addWidget(self.flagged_info_label)

        self.hide_duplicates_enabled = QCheckBox(self.flagged_group)
        self.hide_duplicates_enabled.setObjectName(u"hide_duplicates_enabled")

        self.flagged_layout.addWidget(self.hide_duplicates_enabled)

        self.duplicates_info_label = QLabel(self.flagged_group)
        self.duplicates_info_label.setObjectName(u"duplicates_info_label")
        self.duplicates_info_label.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.duplicates_info_label.setWordWrap(True)

        self.flagged_layout.addWidget(self.duplicates_info_label)


        self.content_layout.addWidget(self.flagged_group)

        self.comment_group = QGroupBox(self.scroll_contents)
        self.comment_group.setObjectName(u"comment_group")
        self.comment_layout = QVBoxLayout(self.comment_group)
        self.comment_layout.setObjectName(u"comment_layout")
        self.comment_filter_enabled = QCheckBox(self.comment_group)
        self.comment_filter_enabled.setObjectName(u"comment_filter_enabled")

        self.comment_layout.addWidget(self.comment_filter_enabled)

        self.comment_pattern_layout = QHBoxLayout()
        self.comment_pattern_layout.setObjectName(u"comment_pattern_layout")
        self.comment_pattern_label = QLabel(self.comment_group)
        self.comment_pattern_label.setObjectName(u"comment_pattern_label")

        self.comment_pattern_layout.addWidget(self.comment_pattern_label)

        self.comment_pattern_input = QLineEdit(self.comment_group)
        self.comment_pattern_input.setObjectName(u"comment_pattern_input")

        self.comment_pattern_layout.addWidget(self.comment_pattern_input)


        self.comment_layout.addLayout(self.comment_pattern_layout)

        self.comment_info_label = QLabel(self.comment_group)
        self.comment_info_label.setObjectName(u"comment_info_label")
        self.comment_info_label.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.comment_info_label.setWordWrap(True)

        self.comment_layout.addWidget(self.comment_info_label)


        self.content_layout.addWidget(self.comment_group)

        self.color_group = QGroupBox(self.scroll_contents)
        self.color_group.setObjectName(u"color_group")
        self.color_layout = QVBoxLayout(self.color_group)
        self.color_layout.setObjectName(u"color_layout")
        self.color_filter_enabled = QCheckBox(self.color_group)
        self.color_filter_enabled.setObjectName(u"color_filter_enabled")

        self.color_layout.addWidget(self.color_filter_enabled)

        self.color_mode_layout = QHBoxLayout()
        self.color_mode_layout.setObjectName(u"color_mode_layout")
        self.color_include_radio = QRadioButton(self.color_group)
        self.color_include_radio.setObjectName(u"color_include_radio")
        self.color_include_radio.setChecked(True)

        self.color_mode_layout.addWidget(self.color_include_radio)

        self.color_exclude_radio = QRadioButton(self.color_group)
        self.color_exclude_radio.setObjectName(u"color_exclude_radio")

        self.color_mode_layout.addWidget(self.color_exclude_radio)

        self.color_mode_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.color_mode_layout.addItem(self.color_mode_spacer)


        self.color_layout.addLayout(self.color_mode_layout)

        self.color_select_layout = QHBoxLayout()
        self.color_select_layout.setObjectName(u"color_select_layout")
        self.target_hue_label = QLabel(self.color_group)
        self.target_hue_label.setObjectName(u"target_hue_label")

        self.color_select_layout.addWidget(self.target_hue_label)

        self.color_button = QPushButton(self.color_group)
        self.color_button.setObjectName(u"color_button")
        self.color_button.setMinimumSize(QSize(0, 30))

        self.color_select_layout.addWidget(self.color_button)

        self.color_preview = QLabel(self.color_group)
        self.color_preview.setObjectName(u"color_preview")
        self.color_preview.setMinimumSize(QSize(30, 30))
        self.color_preview.setMaximumSize(QSize(30, 30))
        self.color_preview.setStyleSheet(u"QLabel { border: 1px solid gray; }")
        self.color_preview.setText(u"")

        self.color_select_layout.addWidget(self.color_preview)

        self.hue_label = QLabel(self.color_group)
        self.hue_label.setObjectName(u"hue_label")

        self.color_select_layout.addWidget(self.hue_label)

        self.color_select_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.color_select_layout.addItem(self.color_select_spacer)


        self.color_layout.addLayout(self.color_select_layout)

        self.range_layout = QHBoxLayout()
        self.range_layout.setObjectName(u"range_layout")
        self.hue_range_label = QLabel(self.color_group)
        self.hue_range_label.setObjectName(u"hue_range_label")

        self.range_layout.addWidget(self.hue_range_label)

        self.range_slider = QSlider(self.color_group)
        self.range_slider.setObjectName(u"range_slider")
        self.range_slider.setMinimum(1)
        self.range_slider.setMaximum(180)
        self.range_slider.setValue(30)
        self.range_slider.setOrientation(Qt.Horizontal)
        self.range_slider.setTickPosition(QSlider.TicksBelow)
        self.range_slider.setTickInterval(30)

        self.range_layout.addWidget(self.range_slider)

        self.range_value_label = QLabel(self.color_group)
        self.range_value_label.setObjectName(u"range_value_label")
        self.range_value_label.setText(u"")
        self.range_value_label.setMinimumSize(QSize(40, 0))

        self.range_layout.addWidget(self.range_value_label)


        self.color_layout.addLayout(self.range_layout)

        self.color_info_label = QLabel(self.color_group)
        self.color_info_label.setObjectName(u"color_info_label")
        self.color_info_label.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.color_info_label.setWordWrap(True)

        self.color_layout.addWidget(self.color_info_label)

        self.color_unavailable_label = QLabel(self.color_group)
        self.color_unavailable_label.setObjectName(u"color_unavailable_label")
        self.color_unavailable_label.setStyleSheet(u"QLabel { color: #F44336; font-size: 9pt; font-weight: bold; }")
        self.color_unavailable_label.setWordWrap(True)

        self.color_layout.addWidget(self.color_unavailable_label)


        self.content_layout.addWidget(self.color_group)

        self.area_group = QGroupBox(self.scroll_contents)
        self.area_group.setObjectName(u"area_group")
        self.area_layout = QVBoxLayout(self.area_group)
        self.area_layout.setObjectName(u"area_layout")
        self.area_bounds_layout = QGridLayout()
        self.area_bounds_layout.setObjectName(u"area_bounds_layout")
        self.area_min_enabled = QCheckBox(self.area_group)
        self.area_min_enabled.setObjectName(u"area_min_enabled")

        self.area_bounds_layout.addWidget(self.area_min_enabled, 0, 0, 1, 1)

        self.min_area_spin = QSpinBox(self.area_group)
        self.min_area_spin.setObjectName(u"min_area_spin")

        self.area_bounds_layout.addWidget(self.min_area_spin, 0, 1, 1, 1)

        self.area_max_enabled = QCheckBox(self.area_group)
        self.area_max_enabled.setObjectName(u"area_max_enabled")

        self.area_bounds_layout.addWidget(self.area_max_enabled, 1, 0, 1, 1)

        self.max_area_spin = QSpinBox(self.area_group)
        self.max_area_spin.setObjectName(u"max_area_spin")

        self.area_bounds_layout.addWidget(self.max_area_spin, 1, 1, 1, 1)

        self.area_bounds_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.area_bounds_layout.addItem(self.area_bounds_spacer, 0, 2, 1, 1)


        self.area_layout.addLayout(self.area_bounds_layout)

        self.area_info_label = QLabel(self.area_group)
        self.area_info_label.setObjectName(u"area_info_label")
        self.area_info_label.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.area_info_label.setWordWrap(True)

        self.area_layout.addWidget(self.area_info_label)


        self.content_layout.addWidget(self.area_group)

        self.temperature_group = QGroupBox(self.scroll_contents)
        self.temperature_group.setObjectName(u"temperature_group")
        self.temperature_layout = QVBoxLayout(self.temperature_group)
        self.temperature_layout.setObjectName(u"temperature_layout")
        self.temperature_bounds_layout = QGridLayout()
        self.temperature_bounds_layout.setObjectName(u"temperature_bounds_layout")
        self.temperature_min_enabled = QCheckBox(self.temperature_group)
        self.temperature_min_enabled.setObjectName(u"temperature_min_enabled")

        self.temperature_bounds_layout.addWidget(self.temperature_min_enabled, 0, 0, 1, 1)

        self.min_temp_spin = QDoubleSpinBox(self.temperature_group)
        self.min_temp_spin.setObjectName(u"min_temp_spin")

        self.temperature_bounds_layout.addWidget(self.min_temp_spin, 0, 1, 1, 1)

        self.temperature_max_enabled = QCheckBox(self.temperature_group)
        self.temperature_max_enabled.setObjectName(u"temperature_max_enabled")

        self.temperature_bounds_layout.addWidget(self.temperature_max_enabled, 1, 0, 1, 1)

        self.max_temp_spin = QDoubleSpinBox(self.temperature_group)
        self.max_temp_spin.setObjectName(u"max_temp_spin")

        self.temperature_bounds_layout.addWidget(self.max_temp_spin, 1, 1, 1, 1)

        self.temperature_bounds_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.temperature_bounds_layout.addItem(self.temperature_bounds_spacer, 0, 2, 1, 1)


        self.temperature_layout.addLayout(self.temperature_bounds_layout)

        self.temperature_info_label = QLabel(self.temperature_group)
        self.temperature_info_label.setObjectName(u"temperature_info_label")
        self.temperature_info_label.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.temperature_info_label.setWordWrap(True)

        self.temperature_layout.addWidget(self.temperature_info_label)

        self.temperature_unavailable_label = QLabel(self.temperature_group)
        self.temperature_unavailable_label.setObjectName(u"temperature_unavailable_label")
        self.temperature_unavailable_label.setStyleSheet(u"QLabel { color: #F44336; font-size: 9pt; font-weight: bold; }")
        self.temperature_unavailable_label.setWordWrap(True)

        self.temperature_layout.addWidget(self.temperature_unavailable_label)


        self.content_layout.addWidget(self.temperature_group)

        self.spatial_separator = QFrame(self.scroll_contents)
        self.spatial_separator.setObjectName(u"spatial_separator")
        self.spatial_separator.setFrameShape(QFrame.Shape.HLine)
        self.spatial_separator.setFrameShadow(QFrame.Shadow.Sunken)

        self.content_layout.addWidget(self.spatial_separator)

        self.spatial_header_label = QLabel(self.scroll_contents)
        self.spatial_header_label.setObjectName(u"spatial_header_label")
        self.spatial_header_label.setStyleSheet(u"QLabel { font-weight: bold; font-size: 10pt; }")

        self.content_layout.addWidget(self.spatial_header_label)

        self.heatmap_group = QGroupBox(self.scroll_contents)
        self.heatmap_group.setObjectName(u"heatmap_group")
        self.heatmap_layout = QVBoxLayout(self.heatmap_group)
        self.heatmap_layout.setObjectName(u"heatmap_layout")
        self.heatmap_mode_layout = QHBoxLayout()
        self.heatmap_mode_layout.setObjectName(u"heatmap_mode_layout")
        self.heatmap_off_radio = QRadioButton(self.heatmap_group)
        self.heatmap_off_radio.setObjectName(u"heatmap_off_radio")
        self.heatmap_off_radio.setChecked(True)

        self.heatmap_mode_layout.addWidget(self.heatmap_off_radio)

        self.heatmap_filter_radio = QRadioButton(self.heatmap_group)
        self.heatmap_filter_radio.setObjectName(u"heatmap_filter_radio")

        self.heatmap_mode_layout.addWidget(self.heatmap_filter_radio)

        self.heatmap_display_radio = QRadioButton(self.heatmap_group)
        self.heatmap_display_radio.setObjectName(u"heatmap_display_radio")

        self.heatmap_mode_layout.addWidget(self.heatmap_display_radio)

        self.heatmap_mode_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.heatmap_mode_layout.addItem(self.heatmap_mode_spacer)


        self.heatmap_layout.addLayout(self.heatmap_mode_layout)

        self.heatmap_threshold_layout = QHBoxLayout()
        self.heatmap_threshold_layout.setObjectName(u"heatmap_threshold_layout")
        self.heatmap_threshold_title = QLabel(self.heatmap_group)
        self.heatmap_threshold_title.setObjectName(u"heatmap_threshold_title")

        self.heatmap_threshold_layout.addWidget(self.heatmap_threshold_title)

        self.heatmap_threshold_slider = QSlider(self.heatmap_group)
        self.heatmap_threshold_slider.setObjectName(u"heatmap_threshold_slider")
        self.heatmap_threshold_slider.setMinimum(0)
        self.heatmap_threshold_slider.setMaximum(100)
        self.heatmap_threshold_slider.setValue(75)
        self.heatmap_threshold_slider.setOrientation(Qt.Horizontal)
        self.heatmap_threshold_slider.setTickPosition(QSlider.TicksBelow)
        self.heatmap_threshold_slider.setTickInterval(25)

        self.heatmap_threshold_layout.addWidget(self.heatmap_threshold_slider)

        self.heatmap_threshold_label = QLabel(self.heatmap_group)
        self.heatmap_threshold_label.setObjectName(u"heatmap_threshold_label")
        self.heatmap_threshold_label.setText(u"")
        self.heatmap_threshold_label.setMinimumSize(QSize(40, 0))

        self.heatmap_threshold_layout.addWidget(self.heatmap_threshold_label)


        self.heatmap_layout.addLayout(self.heatmap_threshold_layout)

        self.view_heatmap_button = QPushButton(self.heatmap_group)
        self.view_heatmap_button.setObjectName(u"view_heatmap_button")

        self.heatmap_layout.addWidget(self.view_heatmap_button)

        self.heatmap_info_label = QLabel(self.heatmap_group)
        self.heatmap_info_label.setObjectName(u"heatmap_info_label")
        self.heatmap_info_label.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.heatmap_info_label.setWordWrap(True)
        self.heatmap_info_label.setText(u"")

        self.heatmap_layout.addWidget(self.heatmap_info_label)

        self.heatmap_unavailable_label = QLabel(self.heatmap_group)
        self.heatmap_unavailable_label.setObjectName(u"heatmap_unavailable_label")
        self.heatmap_unavailable_label.setStyleSheet(u"QLabel { color: #F44336; font-size: 9pt; font-weight: bold; }")
        self.heatmap_unavailable_label.setWordWrap(True)

        self.heatmap_layout.addWidget(self.heatmap_unavailable_label)


        self.content_layout.addWidget(self.heatmap_group)

        self.mask_group = QGroupBox(self.scroll_contents)
        self.mask_group.setObjectName(u"mask_group")
        self.mask_layout = QVBoxLayout(self.mask_group)
        self.mask_layout.setObjectName(u"mask_layout")
        self.mask_filter_enabled = QCheckBox(self.mask_group)
        self.mask_filter_enabled.setObjectName(u"mask_filter_enabled")

        self.mask_layout.addWidget(self.mask_filter_enabled)

        self.mask_mode_layout = QHBoxLayout()
        self.mask_mode_layout.setObjectName(u"mask_mode_layout")
        self.mask_include_radio = QRadioButton(self.mask_group)
        self.mask_include_radio.setObjectName(u"mask_include_radio")
        self.mask_include_radio.setChecked(True)

        self.mask_mode_layout.addWidget(self.mask_include_radio)

        self.mask_exclude_radio = QRadioButton(self.mask_group)
        self.mask_exclude_radio.setObjectName(u"mask_exclude_radio")

        self.mask_mode_layout.addWidget(self.mask_exclude_radio)

        self.mask_mode_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.mask_mode_layout.addItem(self.mask_mode_spacer)


        self.mask_layout.addLayout(self.mask_mode_layout)

        self.mask_file_layout = QHBoxLayout()
        self.mask_file_layout.setObjectName(u"mask_file_layout")
        self.mask_path_display = QLineEdit(self.mask_group)
        self.mask_path_display.setObjectName(u"mask_path_display")
        self.mask_path_display.setReadOnly(True)

        self.mask_file_layout.addWidget(self.mask_path_display)

        self.mask_browse_button = QPushButton(self.mask_group)
        self.mask_browse_button.setObjectName(u"mask_browse_button")

        self.mask_file_layout.addWidget(self.mask_browse_button)

        self.mask_clear_button = QPushButton(self.mask_group)
        self.mask_clear_button.setObjectName(u"mask_clear_button")

        self.mask_file_layout.addWidget(self.mask_clear_button)


        self.mask_layout.addLayout(self.mask_file_layout)

        self.mask_info_label = QLabel(self.mask_group)
        self.mask_info_label.setObjectName(u"mask_info_label")
        self.mask_info_label.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.mask_info_label.setWordWrap(True)

        self.mask_layout.addWidget(self.mask_info_label)


        self.content_layout.addWidget(self.mask_group)

        self.dimensions_warning_label = QLabel(self.scroll_contents)
        self.dimensions_warning_label.setObjectName(u"dimensions_warning_label")
        self.dimensions_warning_label.setStyleSheet(u"QLabel { color: #F44336; font-size: 9pt; font-weight: bold; }")
        self.dimensions_warning_label.setWordWrap(True)
        self.dimensions_warning_label.setText(u"")

        self.content_layout.addWidget(self.dimensions_warning_label)

        self.content_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.content_layout.addItem(self.content_spacer)

        self.scroll_area.setWidget(self.scroll_contents)

        self.outer_layout.addWidget(self.scroll_area)

        self.button_layout = QHBoxLayout()
        self.button_layout.setObjectName(u"button_layout")
        self.clear_button = QPushButton(AOIFilterDialog)
        self.clear_button.setObjectName(u"clear_button")

        self.button_layout.addWidget(self.clear_button)

        self.button_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.button_layout.addItem(self.button_spacer)

        self.apply_button = QPushButton(AOIFilterDialog)
        self.apply_button.setObjectName(u"apply_button")

        self.button_layout.addWidget(self.apply_button)

        self.cancel_button = QPushButton(AOIFilterDialog)
        self.cancel_button.setObjectName(u"cancel_button")

        self.button_layout.addWidget(self.cancel_button)


        self.outer_layout.addLayout(self.button_layout)


        self.retranslateUi(AOIFilterDialog)

        self.apply_button.setDefault(True)


        QMetaObject.connectSlotsByName(AOIFilterDialog)
    # setupUi

    def retranslateUi(self, AOIFilterDialog):
        AOIFilterDialog.setWindowTitle(QCoreApplication.translate("AOIFilterDialog", u"Filter AOIs", None))
        self.instructions_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Show only the Areas of Interest that pass every filter turned on below. The filters apply to the AOI list and to the gallery.", None))
        self.flagged_group.setTitle(QCoreApplication.translate("AOIFilterDialog", u"Flagged and Duplicate AOIs", None))
        self.flagged_filter_enabled.setText(QCoreApplication.translate("AOIFilterDialog", u"Show Only Flagged AOIs", None))
        self.flagged_info_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Only flagged AOIs are shown, with any AOI marked as a duplicate of a flagged AOI", None))
        self.hide_duplicates_enabled.setText(QCoreApplication.translate("AOIFilterDialog", u"Hide Duplicate AOIs", None))
        self.duplicates_info_label.setText(QCoreApplication.translate("AOIFilterDialog", u"AOIs marked as a duplicate are hidden; the original AOI each one repeats is still shown", None))
        self.comment_group.setTitle(QCoreApplication.translate("AOIFilterDialog", u"Comment Filter", None))
        self.comment_filter_enabled.setText(QCoreApplication.translate("AOIFilterDialog", u"Enable Comment Filter", None))
        self.comment_pattern_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Pattern:", None))
        self.comment_pattern_input.setPlaceholderText(QCoreApplication.translate("AOIFilterDialog", u"e.g., damage or red*car", None))
        self.comment_info_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Case-insensitive, matched anywhere in the comment; * stands for any characters (\"red*car\" matches \"red sports car\"). AOIs without a comment are hidden.", None))
        self.color_group.setTitle(QCoreApplication.translate("AOIFilterDialog", u"Color Filter", None))
        self.color_filter_enabled.setText(QCoreApplication.translate("AOIFilterDialog", u"Enable Color Filter", None))
        self.color_include_radio.setText(QCoreApplication.translate("AOIFilterDialog", u"Show Only This Color", None))
        self.color_exclude_radio.setText(QCoreApplication.translate("AOIFilterDialog", u"Exclude This Color", None))
        self.target_hue_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Target Hue:", None))
        self.color_button.setText(QCoreApplication.translate("AOIFilterDialog", u"Select Color...", None))
        self.hue_label.setText(QCoreApplication.translate("AOIFilterDialog", u"No color selected", None))
        self.hue_range_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Hue Range (\u00b1):", None))
        self.color_info_label.setText(QCoreApplication.translate("AOIFilterDialog", u"AOIs whose hue is within \u00b1 range of the target match. Grey, white and black AOIs have no hue and never match.", None))
        self.color_unavailable_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Color filtering is unavailable for thermal imagery", None))
        self.area_group.setTitle(QCoreApplication.translate("AOIFilterDialog", u"Pixel Area Filter", None))
        self.area_min_enabled.setText(QCoreApplication.translate("AOIFilterDialog", u"Minimum:", None))
        self.area_max_enabled.setText(QCoreApplication.translate("AOIFilterDialog", u"Maximum:", None))
        self.area_info_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Tick a bound to use it; an unticked bound leaves that end open.", None))
        self.temperature_group.setTitle(QCoreApplication.translate("AOIFilterDialog", u"Temperature Filter", None))
        self.temperature_min_enabled.setText(QCoreApplication.translate("AOIFilterDialog", u"Minimum:", None))
        self.temperature_max_enabled.setText(QCoreApplication.translate("AOIFilterDialog", u"Maximum:", None))
        self.temperature_info_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Compared at the precision the AOI list shows (one decimal). AOIs without a temperature are hidden.", None))
        self.temperature_unavailable_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Temperature filtering unavailable (no thermal data)", None))
        self.spatial_header_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Spatial Filters", None))
        self.heatmap_group.setTitle(QCoreApplication.translate("AOIFilterDialog", u"Detection Density Heatmap", None))
        self.heatmap_off_radio.setText(QCoreApplication.translate("AOIFilterDialog", u"Off", None))
        self.heatmap_filter_radio.setText(QCoreApplication.translate("AOIFilterDialog", u"Filter Hot Zones", None))
        self.heatmap_display_radio.setText(QCoreApplication.translate("AOIFilterDialog", u"Show Hot Zones Only", None))
        self.heatmap_threshold_title.setText(QCoreApplication.translate("AOIFilterDialog", u"Threshold (% of peak density):", None))
        self.view_heatmap_button.setText(QCoreApplication.translate("AOIFilterDialog", u"View Heatmap...", None))
        self.heatmap_unavailable_label.setText(QCoreApplication.translate("AOIFilterDialog", u"Heatmap filtering unavailable (image dimensions could not be determined)", None))
        self.mask_group.setTitle(QCoreApplication.translate("AOIFilterDialog", u"Image Mask Filter", None))
        self.mask_filter_enabled.setText(QCoreApplication.translate("AOIFilterDialog", u"Enable Image Mask Filter", None))
        self.mask_include_radio.setText(QCoreApplication.translate("AOIFilterDialog", u"Show Only Detections in Mask", None))
        self.mask_exclude_radio.setText(QCoreApplication.translate("AOIFilterDialog", u"Exclude Detections in Mask", None))
        self.mask_path_display.setPlaceholderText(QCoreApplication.translate("AOIFilterDialog", u"No mask image selected", None))
        self.mask_browse_button.setText(QCoreApplication.translate("AOIFilterDialog", u"Browse...", None))
        self.mask_clear_button.setText(QCoreApplication.translate("AOIFilterDialog", u"Clear", None))
        self.mask_info_label.setText(QCoreApplication.translate("AOIFilterDialog", u"White regions = areas of interest. Mask is scaled to each image's dimensions.", None))
        self.clear_button.setText(QCoreApplication.translate("AOIFilterDialog", u"Clear All Filters", None))
        self.apply_button.setText(QCoreApplication.translate("AOIFilterDialog", u"Apply", None))
        self.cancel_button.setText(QCoreApplication.translate("AOIFilterDialog", u"Cancel", None))
    # retranslateUi

