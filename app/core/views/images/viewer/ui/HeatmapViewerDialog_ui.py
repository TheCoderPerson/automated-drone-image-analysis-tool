# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'HeatmapViewerDialog.ui'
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
from PySide6.QtWidgets import (QApplication, QDialog, QGroupBox, QHBoxLayout,
    QLabel, QPushButton, QRadioButton, QSizePolicy,
    QSlider, QSpacerItem, QVBoxLayout, QWidget)

class Ui_HeatmapViewerDialog(object):
    def setupUi(self, HeatmapViewerDialog):
        if not HeatmapViewerDialog.objectName():
            HeatmapViewerDialog.setObjectName(u"HeatmapViewerDialog")
        HeatmapViewerDialog.resize(850, 940)
        HeatmapViewerDialog.setMinimumSize(QSize(760, 860))
        HeatmapViewerDialog.setModal(True)
        self.mainLayout = QVBoxLayout(HeatmapViewerDialog)
        self.mainLayout.setObjectName(u"mainLayout")
        self.imageLabel = QLabel(HeatmapViewerDialog)
        self.imageLabel.setObjectName(u"imageLabel")
        sizePolicy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        sizePolicy.setHorizontalStretch(0)
        sizePolicy.setVerticalStretch(0)
        sizePolicy.setHeightForWidth(self.imageLabel.sizePolicy().hasHeightForWidth())
        self.imageLabel.setSizePolicy(sizePolicy)
        self.imageLabel.setMinimumSize(QSize(700, 700))
        self.imageLabel.setAlignment(Qt.AlignCenter)
        self.imageLabel.setText(u"")

        self.mainLayout.addWidget(self.imageLabel)

        self.statsLabel = QLabel(HeatmapViewerDialog)
        self.statsLabel.setObjectName(u"statsLabel")
        self.statsLabel.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.statsLabel.setWordWrap(True)
        self.statsLabel.setText(u"")

        self.mainLayout.addWidget(self.statsLabel)

        self.legendLabel = QLabel(HeatmapViewerDialog)
        self.legendLabel.setObjectName(u"legendLabel")
        self.legendLabel.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.legendLabel.setWordWrap(True)

        self.mainLayout.addWidget(self.legendLabel)

        self.thresholdGroup = QGroupBox(HeatmapViewerDialog)
        self.thresholdGroup.setObjectName(u"thresholdGroup")
        self.thresholdLayout = QHBoxLayout(self.thresholdGroup)
        self.thresholdLayout.setObjectName(u"thresholdLayout")
        self.thresholdTitleLabel = QLabel(self.thresholdGroup)
        self.thresholdTitleLabel.setObjectName(u"thresholdTitleLabel")

        self.thresholdLayout.addWidget(self.thresholdTitleLabel)

        self.thresholdSlider = QSlider(self.thresholdGroup)
        self.thresholdSlider.setObjectName(u"thresholdSlider")
        self.thresholdSlider.setMaximum(100)
        self.thresholdSlider.setOrientation(Qt.Horizontal)
        self.thresholdSlider.setTickPosition(QSlider.TicksBelow)
        self.thresholdSlider.setTickInterval(25)

        self.thresholdLayout.addWidget(self.thresholdSlider)

        self.thresholdLabel = QLabel(self.thresholdGroup)
        self.thresholdLabel.setObjectName(u"thresholdLabel")
        self.thresholdLabel.setText(u"")
        self.thresholdLabel.setMinimumSize(QSize(40, 0))

        self.thresholdLayout.addWidget(self.thresholdLabel)


        self.mainLayout.addWidget(self.thresholdGroup)

        self.resGroup = QGroupBox(HeatmapViewerDialog)
        self.resGroup.setObjectName(u"resGroup")
        self.resLayout = QHBoxLayout(self.resGroup)
        self.resLayout.setObjectName(u"resLayout")
        self.lowRadio = QRadioButton(self.resGroup)
        self.lowRadio.setObjectName(u"lowRadio")

        self.resLayout.addWidget(self.lowRadio)

        self.medRadio = QRadioButton(self.resGroup)
        self.medRadio.setObjectName(u"medRadio")

        self.resLayout.addWidget(self.medRadio)

        self.highRadio = QRadioButton(self.resGroup)
        self.highRadio.setObjectName(u"highRadio")

        self.resLayout.addWidget(self.highRadio)

        self.resSpacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.resLayout.addItem(self.resSpacer)


        self.mainLayout.addWidget(self.resGroup)

        self.infoLabel = QLabel(HeatmapViewerDialog)
        self.infoLabel.setObjectName(u"infoLabel")
        self.infoLabel.setStyleSheet(u"QLabel { color: gray; font-size: 9pt; }")
        self.infoLabel.setWordWrap(True)

        self.mainLayout.addWidget(self.infoLabel)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.setObjectName(u"buttonLayout")
        self.buttonSpacer = QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.buttonLayout.addItem(self.buttonSpacer)

        self.closeButton = QPushButton(HeatmapViewerDialog)
        self.closeButton.setObjectName(u"closeButton")

        self.buttonLayout.addWidget(self.closeButton)


        self.mainLayout.addLayout(self.buttonLayout)


        self.retranslateUi(HeatmapViewerDialog)

        self.closeButton.setDefault(True)


        QMetaObject.connectSlotsByName(HeatmapViewerDialog)
    # setupUi

    def retranslateUi(self, HeatmapViewerDialog):
        HeatmapViewerDialog.setWindowTitle(QCoreApplication.translate("HeatmapViewerDialog", u"AOI Detection Heatmap", None))
        self.legendLabel.setText(QCoreApplication.translate("HeatmapViewerDialog", u"The square is the image frame: its top-left corner is the top-left of every image. The bar on the right is the color scale, from blue (few detections) to red (the most). The white line on it marks the hot-zone cutoff; positions below it are dimmed.", None))
        self.thresholdGroup.setTitle(QCoreApplication.translate("HeatmapViewerDialog", u"Hot-Zone Threshold", None))
        self.thresholdTitleLabel.setText(QCoreApplication.translate("HeatmapViewerDialog", u"Threshold (% of peak density):", None))
        self.resGroup.setTitle(QCoreApplication.translate("HeatmapViewerDialog", u"Grid Resolution", None))
        self.lowRadio.setText(QCoreApplication.translate("HeatmapViewerDialog", u"Low (100)", None))
        self.medRadio.setText(QCoreApplication.translate("HeatmapViewerDialog", u"Medium (200)", None))
        self.highRadio.setText(QCoreApplication.translate("HeatmapViewerDialog", u"High (400)", None))
        self.infoLabel.setText(QCoreApplication.translate("HeatmapViewerDialog", u"Hot zones are frame positions where detections repeat from image to image, such as lens dirt, a skid or prop in view, or a sun glint. A position seen in only one image is never a hot zone, however low the threshold.", None))
        self.closeButton.setText(QCoreApplication.translate("HeatmapViewerDialog", u"Close", None))
    # retranslateUi

