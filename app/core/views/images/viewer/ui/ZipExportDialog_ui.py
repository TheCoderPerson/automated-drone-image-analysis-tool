# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'ZipExportDialog.ui'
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
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QHBoxLayout,
    QLabel, QPushButton, QRadioButton, QSizePolicy,
    QSpacerItem, QVBoxLayout, QWidget)

class Ui_ZipExportDialog(object):
    def setupUi(self, ZipExportDialog):
        if not ZipExportDialog.objectName():
            ZipExportDialog.setObjectName(u"ZipExportDialog")
        ZipExportDialog.resize(460, 320)
        ZipExportDialog.setMinimumSize(QSize(420, 0))
        ZipExportDialog.setModal(True)
        self.mainLayout = QVBoxLayout(ZipExportDialog)
        self.mainLayout.setObjectName(u"mainLayout")
        self.instructions_label = QLabel(ZipExportDialog)
        self.instructions_label.setObjectName(u"instructions_label")
        self.instructions_label.setWordWrap(True)

        self.mainLayout.addWidget(self.instructions_label)

        self.native_radio = QRadioButton(ZipExportDialog)
        self.native_radio.setObjectName(u"native_radio")
        self.native_radio.setChecked(True)

        self.mainLayout.addWidget(self.native_radio)

        self.augmented_radio = QRadioButton(ZipExportDialog)
        self.augmented_radio.setObjectName(u"augmented_radio")

        self.mainLayout.addWidget(self.augmented_radio)

        self.results_only_radio = QRadioButton(ZipExportDialog)
        self.results_only_radio.setObjectName(u"results_only_radio")

        self.mainLayout.addWidget(self.results_only_radio)

        self.checkboxSpacer = QSpacerItem(0, 10, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)

        self.mainLayout.addItem(self.checkboxSpacer)

        self.include_no_flagged_checkbox = QCheckBox(ZipExportDialog)
        self.include_no_flagged_checkbox.setObjectName(u"include_no_flagged_checkbox")
        self.include_no_flagged_checkbox.setChecked(False)

        self.mainLayout.addWidget(self.include_no_flagged_checkbox)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.setObjectName(u"buttonLayout")
        self.buttonSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.buttonLayout.addItem(self.buttonSpacer)

        self.ok_button = QPushButton(ZipExportDialog)
        self.ok_button.setObjectName(u"ok_button")

        self.buttonLayout.addWidget(self.ok_button)

        self.cancel_button = QPushButton(ZipExportDialog)
        self.cancel_button.setObjectName(u"cancel_button")

        self.buttonLayout.addWidget(self.cancel_button)


        self.mainLayout.addLayout(self.buttonLayout)


        self.retranslateUi(ZipExportDialog)
        self.ok_button.clicked.connect(ZipExportDialog.accept)
        self.cancel_button.clicked.connect(ZipExportDialog.reject)

        QMetaObject.connectSlotsByName(ZipExportDialog)
    # setupUi

    def retranslateUi(self, ZipExportDialog):
        ZipExportDialog.setWindowTitle(QCoreApplication.translate("ZipExportDialog", u"ZIP Export Options", None))
        self.instructions_label.setText(QCoreApplication.translate("ZipExportDialog", u"Choose what to export:\n"
"\n"
"- Native: Original images, TIFF masks, and XML (paths made portable).\n"
"- Augmented: What you see in the viewer (AOIs/POIs), keeps EXIF/XMP, plus a close-up of every AOI in an aoi_thumbnails folder.\n"
"- Results only: The XML, detection masks, and a close-up of every AOI, without the full images. The recipient relinks to their own copy of the images.", None))
        self.native_radio.setText(QCoreApplication.translate("ZipExportDialog", u"Export Native data (original files + XML)", None))
        self.augmented_radio.setText(QCoreApplication.translate("ZipExportDialog", u"Export Augmented images (viewer overlays + metadata)", None))
        self.results_only_radio.setText(QCoreApplication.translate("ZipExportDialog", u"Export Results only (XML + masks + AOI close-ups, no full images)", None))
#if QT_CONFIG(tooltip)
        self.include_no_flagged_checkbox.setToolTip(QCoreApplication.translate("ZipExportDialog", u"When unchecked, only images with at least one flagged AOI will be exported.\n"
"When checked, all images will be exported regardless of flagged AOI status.", None))
#endif // QT_CONFIG(tooltip)
        self.include_no_flagged_checkbox.setText(QCoreApplication.translate("ZipExportDialog", u"Include images without flagged AOIs", None))
        self.ok_button.setText(QCoreApplication.translate("ZipExportDialog", u"OK", None))
        self.cancel_button.setText(QCoreApplication.translate("ZipExportDialog", u"Cancel", None))
    # retranslateUi

