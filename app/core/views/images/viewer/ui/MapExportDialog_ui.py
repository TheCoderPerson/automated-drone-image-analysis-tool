# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'MapExportDialog.ui'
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
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox,
    QDialog, QGroupBox, QHBoxLayout, QLabel,
    QPushButton, QRadioButton, QSizePolicy, QSpacerItem,
    QVBoxLayout, QWidget)

class Ui_MapExportDialog(object):
    def setupUi(self, MapExportDialog):
        if not MapExportDialog.objectName():
            MapExportDialog.setObjectName(u"MapExportDialog")
        MapExportDialog.resize(420, 560)
        MapExportDialog.setMinimumSize(QSize(400, 0))
        self.mainLayout = QVBoxLayout(MapExportDialog)
        self.mainLayout.setObjectName(u"mainLayout")
        self.title_label = QLabel(MapExportDialog)
        self.title_label.setObjectName(u"title_label")
        font = QFont()
        font.setPointSize(12)
        font.setBold(True)
        self.title_label.setFont(font)

        self.mainLayout.addWidget(self.title_label)

        self.export_type_groupbox = QGroupBox(MapExportDialog)
        self.export_type_groupbox.setObjectName(u"export_type_groupbox")
        self.exportTypeLayout = QVBoxLayout(self.export_type_groupbox)
        self.exportTypeLayout.setObjectName(u"exportTypeLayout")
        self.kml_radio = QRadioButton(self.export_type_groupbox)
        self.export_type_group = QButtonGroup(MapExportDialog)
        self.export_type_group.setObjectName(u"export_type_group")
        self.export_type_group.addButton(self.kml_radio)
        self.kml_radio.setObjectName(u"kml_radio")
        self.kml_radio.setChecked(True)

        self.exportTypeLayout.addWidget(self.kml_radio)

        self.caltopo_radio = QRadioButton(self.export_type_groupbox)
        self.export_type_group.addButton(self.caltopo_radio)
        self.caltopo_radio.setObjectName(u"caltopo_radio")

        self.exportTypeLayout.addWidget(self.caltopo_radio)


        self.mainLayout.addWidget(self.export_type_groupbox)

        self.data_groupbox = QGroupBox(MapExportDialog)
        self.data_groupbox.setObjectName(u"data_groupbox")
        self.dataLayout = QVBoxLayout(self.data_groupbox)
        self.dataLayout.setObjectName(u"dataLayout")
        self.include_locations = QCheckBox(self.data_groupbox)
        self.include_locations.setObjectName(u"include_locations")
        self.include_locations.setChecked(True)

        self.dataLayout.addWidget(self.include_locations)

        self.include_flagged_aois = QCheckBox(self.data_groupbox)
        self.include_flagged_aois.setObjectName(u"include_flagged_aois")
        self.include_flagged_aois.setChecked(True)

        self.dataLayout.addWidget(self.include_flagged_aois)

        self.include_coverage = QCheckBox(self.data_groupbox)
        self.include_coverage.setObjectName(u"include_coverage")
        self.include_coverage.setChecked(True)

        self.dataLayout.addWidget(self.include_coverage)

        self.include_images_without_flagged_aois = QCheckBox(self.data_groupbox)
        self.include_images_without_flagged_aois.setObjectName(u"include_images_without_flagged_aois")
        self.include_images_without_flagged_aois.setChecked(False)

        self.dataLayout.addWidget(self.include_images_without_flagged_aois)


        self.mainLayout.addWidget(self.data_groupbox)

        self.pod_group = QGroupBox(MapExportDialog)
        self.pod_group.setObjectName(u"pod_group")
        self.podLayout = QVBoxLayout(self.pod_group)
        self.podLayout.setObjectName(u"podLayout")
        self.include_pod = QCheckBox(self.pod_group)
        self.include_pod.setObjectName(u"include_pod")
        self.include_pod.setChecked(False)

        self.podLayout.addWidget(self.include_pod)

        self.show_pod_on_map = QCheckBox(self.pod_group)
        self.show_pod_on_map.setObjectName(u"show_pod_on_map")
        self.show_pod_on_map.setEnabled(False)
        self.show_pod_on_map.setChecked(True)

        self.podLayout.addWidget(self.show_pod_on_map)


        self.mainLayout.addWidget(self.pod_group)

        self.caltopo_options_group = QGroupBox(MapExportDialog)
        self.caltopo_options_group.setObjectName(u"caltopo_options_group")
        self.caltopoOptionsLayout = QVBoxLayout(self.caltopo_options_group)
        self.caltopoOptionsLayout.setObjectName(u"caltopoOptionsLayout")
        self.include_images = QCheckBox(self.caltopo_options_group)
        self.include_images.setObjectName(u"include_images")
        self.include_images.setEnabled(False)
        self.include_images.setChecked(True)

        self.caltopoOptionsLayout.addWidget(self.include_images)

        self.aoiPhotoLayout = QHBoxLayout()
        self.aoiPhotoLayout.setObjectName(u"aoiPhotoLayout")
        self.aoi_photo_label = QLabel(self.caltopo_options_group)
        self.aoi_photo_label.setObjectName(u"aoi_photo_label")

        self.aoiPhotoLayout.addWidget(self.aoi_photo_label)

        self.aoi_photo_mode = QComboBox(self.caltopo_options_group)
        self.aoi_photo_mode.setObjectName(u"aoi_photo_mode")

        self.aoiPhotoLayout.addWidget(self.aoi_photo_mode)

        self.aoiPhotoSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.aoiPhotoLayout.addItem(self.aoiPhotoSpacer)


        self.caltopoOptionsLayout.addLayout(self.aoiPhotoLayout)


        self.mainLayout.addWidget(self.caltopo_options_group)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.setObjectName(u"buttonLayout")
        self.buttonSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.buttonLayout.addItem(self.buttonSpacer)

        self.export_button = QPushButton(MapExportDialog)
        self.export_button.setObjectName(u"export_button")

        self.buttonLayout.addWidget(self.export_button)

        self.cancel_button = QPushButton(MapExportDialog)
        self.cancel_button.setObjectName(u"cancel_button")

        self.buttonLayout.addWidget(self.cancel_button)


        self.mainLayout.addLayout(self.buttonLayout)


        self.retranslateUi(MapExportDialog)
        self.export_button.clicked.connect(MapExportDialog.accept)
        self.cancel_button.clicked.connect(MapExportDialog.reject)
        self.include_pod.toggled.connect(self.show_pod_on_map.setEnabled)

        self.export_button.setDefault(True)


        QMetaObject.connectSlotsByName(MapExportDialog)
    # setupUi

    def retranslateUi(self, MapExportDialog):
        MapExportDialog.setWindowTitle(QCoreApplication.translate("MapExportDialog", u"Map Export Options", None))
        self.title_label.setText(QCoreApplication.translate("MapExportDialog", u"Configure Map Export", None))
        self.export_type_groupbox.setTitle(QCoreApplication.translate("MapExportDialog", u"Export Type", None))
#if QT_CONFIG(tooltip)
        self.kml_radio.setToolTip(QCoreApplication.translate("MapExportDialog", u"Export to a KML file for use in Google Earth, etc.", None))
#endif // QT_CONFIG(tooltip)
        self.kml_radio.setText(QCoreApplication.translate("MapExportDialog", u"KML File", None))
#if QT_CONFIG(tooltip)
        self.caltopo_radio.setToolTip(QCoreApplication.translate("MapExportDialog", u"Export directly to a CalTopo map", None))
#endif // QT_CONFIG(tooltip)
        self.caltopo_radio.setText(QCoreApplication.translate("MapExportDialog", u"CalTopo", None))
        self.data_groupbox.setTitle(QCoreApplication.translate("MapExportDialog", u"Data to Include", None))
#if QT_CONFIG(tooltip)
        self.include_locations.setToolTip(QCoreApplication.translate("MapExportDialog", u"Include markers for each drone image location", None))
#endif // QT_CONFIG(tooltip)
        self.include_locations.setText(QCoreApplication.translate("MapExportDialog", u"Drone/Image Locations", None))
#if QT_CONFIG(tooltip)
        self.include_flagged_aois.setToolTip(QCoreApplication.translate("MapExportDialog", u"Include markers for flagged AOIs", None))
#endif // QT_CONFIG(tooltip)
        self.include_flagged_aois.setText(QCoreApplication.translate("MapExportDialog", u"Flagged Areas of Interest", None))
#if QT_CONFIG(tooltip)
        self.include_coverage.setToolTip(QCoreApplication.translate("MapExportDialog", u"Include polygon(s) showing the geographic coverage extent", None))
#endif // QT_CONFIG(tooltip)
        self.include_coverage.setText(QCoreApplication.translate("MapExportDialog", u"Coverage Area", None))
#if QT_CONFIG(tooltip)
        self.include_images_without_flagged_aois.setToolTip(QCoreApplication.translate("MapExportDialog", u"If unchecked, only export locations for images that have flagged AOIs", None))
#endif // QT_CONFIG(tooltip)
        self.include_images_without_flagged_aois.setText(QCoreApplication.translate("MapExportDialog", u"Include images without flagged AOIs", None))
        self.pod_group.setTitle(QCoreApplication.translate("MapExportDialog", u"Probability of Detection (POD)", None))
#if QT_CONFIG(tooltip)
        self.include_pod.setToolTip(QCoreApplication.translate("MapExportDialog", u"Compute a terrain and canopy aware probability-of-detection raster for the whole mission (all non-hidden images, independent of the selections above). KML exports embed the heatmap in the KML/KMZ as an image overlay; the GeoTIFF products (coverage_pod.tif, coverage_looks.tif, coverage_gaps.geojson, stats.json) are also written \u2014 the GeoTIFF can be imported into CalTopo Map Sheets. May take several minutes.", None))
#endif // QT_CONFIG(tooltip)
        self.include_pod.setText(QCoreApplication.translate("MapExportDialog", u"POD coverage heatmap (terrain-aware)", None))
        self.show_pod_on_map.setText(QCoreApplication.translate("MapExportDialog", u"Show on map when complete", None))
        self.caltopo_options_group.setTitle(QCoreApplication.translate("MapExportDialog", u"CalTopo Options", None))
#if QT_CONFIG(tooltip)
        self.include_images.setToolTip(QCoreApplication.translate("MapExportDialog", u"Upload photos to CalTopo markers (CalTopo only)", None))
#endif // QT_CONFIG(tooltip)
        self.include_images.setText(QCoreApplication.translate("MapExportDialog", u"Include Images", None))
        self.aoi_photo_label.setText(QCoreApplication.translate("MapExportDialog", u"Photo for flagged AOIs:", None))
#if QT_CONFIG(tooltip)
        self.aoi_photo_mode.setToolTip(QCoreApplication.translate("MapExportDialog", u"Large Image uploads the same multi-zoom composite used in the PDF report\n"
"(full image with 3x and 6x insets). AOI Thumbnail uploads a zoomed crop\n"
"centered on the detection. Both uploads each.", None))
#endif // QT_CONFIG(tooltip)
        self.export_button.setText(QCoreApplication.translate("MapExportDialog", u"Export", None))
        self.cancel_button.setText(QCoreApplication.translate("MapExportDialog", u"Cancel", None))
    # retranslateUi

