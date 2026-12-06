# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'MRMap.ui'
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
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel,
    QSizePolicy, QSlider, QSpacerItem, QSpinBox,
    QVBoxLayout, QWidget)

class Ui_MRMap(object):
    def setupUi(self, MRMap):
        if not MRMap.objectName():
            MRMap.setObjectName(u"MRMap")
        MRMap.resize(674, 94)
        self.verticalLayout = QVBoxLayout(MRMap)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.horizontalLayout_4 = QHBoxLayout()
        self.horizontalLayout_4.setObjectName(u"horizontalLayout_4")
        self.horizontalLayout_3 = QHBoxLayout()
        self.horizontalLayout_3.setObjectName(u"horizontalLayout_3")
        self.segmentsLabel = QLabel(MRMap)
        self.segmentsLabel.setObjectName(u"segmentsLabel")
        font = QFont()
        font.setPointSize(10)
        self.segmentsLabel.setFont(font)

        self.horizontalLayout_3.addWidget(self.segmentsLabel)

        self.segmentsComboBox = QComboBox(MRMap)
        self.segmentsComboBox.addItem("")
        self.segmentsComboBox.addItem("")
        self.segmentsComboBox.addItem("")
        self.segmentsComboBox.addItem("")
        self.segmentsComboBox.addItem("")
        self.segmentsComboBox.addItem("")
        self.segmentsComboBox.addItem("")
        self.segmentsComboBox.addItem("")
        self.segmentsComboBox.setObjectName(u"segmentsComboBox")
        self.segmentsComboBox.setMinimumSize(QSize(30, 0))
        self.segmentsComboBox.setFont(font)

        self.horizontalLayout_3.addWidget(self.segmentsComboBox)

        self.horizontalSpacer_2 = QSpacerItem(20, 20, QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_3.addItem(self.horizontalSpacer_2)

        self.colorspaceLabel = QLabel(MRMap)
        self.colorspaceLabel.setObjectName(u"colorspaceLabel")
        self.colorspaceLabel.setFont(font)

        self.horizontalLayout_3.addWidget(self.colorspaceLabel)

        self.colorspaceComboBox = QComboBox(MRMap)
        self.colorspaceComboBox.addItem("")
        self.colorspaceComboBox.addItem("")
        self.colorspaceComboBox.addItem("")
        self.colorspaceComboBox.setObjectName(u"colorspaceComboBox")
        self.colorspaceComboBox.setMinimumSize(QSize(60, 0))
        self.colorspaceComboBox.setFont(font)

        self.horizontalLayout_3.addWidget(self.colorspaceComboBox)

        self.horizontalSpacer_3 = QSpacerItem(20, 20, QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_3.addItem(self.horizontalSpacer_3)

        self.windowLabel = QLabel(MRMap)
        self.windowLabel.setObjectName(u"windowLabel")
        self.windowLabel.setFont(font)

        self.horizontalLayout_3.addWidget(self.windowLabel)

        self.windowSpinBox = QSpinBox(MRMap)
        self.windowSpinBox.setObjectName(u"windowSpinBox")
        self.windowSpinBox.setMinimum(1)
        self.windowSpinBox.setMaximum(10)
        self.windowSpinBox.setValue(5)

        self.horizontalLayout_3.addWidget(self.windowSpinBox)

        self.horizontalSpacer = QSpacerItem(20, 20, QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Minimum)

        self.horizontalLayout_3.addItem(self.horizontalSpacer)

        self.thresholdLabel = QLabel(MRMap)
        self.thresholdLabel.setObjectName(u"thresholdLabel")
        self.thresholdLabel.setFont(font)

        self.horizontalLayout_3.addWidget(self.thresholdLabel)

        self.thresholdSlider = QSlider(MRMap)
        self.thresholdSlider.setObjectName(u"thresholdSlider")
        sizePolicy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        sizePolicy.setHorizontalStretch(0)
        sizePolicy.setVerticalStretch(0)
        sizePolicy.setHeightForWidth(self.thresholdSlider.sizePolicy().hasHeightForWidth())
        self.thresholdSlider.setSizePolicy(sizePolicy)
        self.thresholdSlider.setMinimum(1)
        self.thresholdSlider.setMaximum(200)
        self.thresholdSlider.setPageStep(1)
        self.thresholdSlider.setValue(100)
        self.thresholdSlider.setSliderPosition(100)
        self.thresholdSlider.setOrientation(Qt.Horizontal)
        self.thresholdSlider.setTickPosition(QSlider.TicksBelow)
        self.thresholdSlider.setTickInterval(1)

        self.horizontalLayout_3.addWidget(self.thresholdSlider)

        self.thresholdValueLabel = QLabel(MRMap)
        self.thresholdValueLabel.setObjectName(u"thresholdValueLabel")
        self.thresholdValueLabel.setMinimumSize(QSize(50, 0))
        font1 = QFont()
        font1.setPointSize(10)
        font1.setBold(True)
        self.thresholdValueLabel.setFont(font1)

        self.horizontalLayout_3.addWidget(self.thresholdValueLabel)


        self.horizontalLayout_4.addLayout(self.horizontalLayout_3)


        self.verticalLayout.addLayout(self.horizontalLayout_4)


        self.retranslateUi(MRMap)

        QMetaObject.connectSlotsByName(MRMap)
    # setupUi

    def retranslateUi(self, MRMap):
        MRMap.setWindowTitle(QCoreApplication.translate("MRMap", u"Form", None))
#if QT_CONFIG(tooltip)
        self.segmentsLabel.setToolTip(QCoreApplication.translate("MRMap", u"Number of segments to divide each image into for MR Map analysis.\n"
"Colors are counted separately in each segment, so a color only has to be\n"
"rare within its own segment to be flagged.\n"
"\u2022 1 segment: Colors are compared across the whole image\n"
"\u2022 More segments: Finds objects whose color is common elsewhere in the image,\n"
"but also flags more of the background", None))
#endif // QT_CONFIG(tooltip)
        self.segmentsLabel.setText(QCoreApplication.translate("MRMap", u"Image Segments:", None))
        self.segmentsComboBox.setItemText(0, QCoreApplication.translate("MRMap", u"1", None))
        self.segmentsComboBox.setItemText(1, QCoreApplication.translate("MRMap", u"2", None))
        self.segmentsComboBox.setItemText(2, QCoreApplication.translate("MRMap", u"4", None))
        self.segmentsComboBox.setItemText(3, QCoreApplication.translate("MRMap", u"6", None))
        self.segmentsComboBox.setItemText(4, QCoreApplication.translate("MRMap", u"9", None))
        self.segmentsComboBox.setItemText(5, QCoreApplication.translate("MRMap", u"16", None))
        self.segmentsComboBox.setItemText(6, QCoreApplication.translate("MRMap", u"25", None))
        self.segmentsComboBox.setItemText(7, QCoreApplication.translate("MRMap", u"36", None))

#if QT_CONFIG(tooltip)
        self.segmentsComboBox.setToolTip(QCoreApplication.translate("MRMap", u"Select the number of segments to divide each image into.\n"
"\u2022 Options: 1, 2, 4, 6, 9, 16, 25, 36 segments\n"
"\u2022 Default: 1 (compare colors across the whole image)\n"
"MR Map flags pixels whose color is rare. With more than one segment, colors are counted separately in each segment:\n"
"\u2022 1 segment: A color must be rare in the whole image (best for uniform scenes)\n"
"\u2022 More segments: A color only has to be rare within its own segment (better for mixed scenes)\n"
"Higher segment counts find more, including more false positives.\n"
"Recommended: 1 for uniform terrain, 4 for scenes with buildings, vehicles, or mixed ground cover.", None))
#endif // QT_CONFIG(tooltip)
        self.colorspaceLabel.setText(QCoreApplication.translate("MRMap", u"Color Space:", None))
        self.colorspaceComboBox.setItemText(0, QCoreApplication.translate("MRMap", u"LAB", None))
        self.colorspaceComboBox.setItemText(1, QCoreApplication.translate("MRMap", u"RGB", None))
        self.colorspaceComboBox.setItemText(2, QCoreApplication.translate("MRMap", u"HSV", None))

#if QT_CONFIG(tooltip)
        self.colorspaceComboBox.setToolTip(QCoreApplication.translate("MRMap", u"Select the color space for MR Map analysis.\n"
"The MR Map algorithm analyzes features in different color representations:\n"
"\u2022 LAB: Perceptually uniform color space (default, better for color difference analysis)\n"
"\u2022 RGB: Standard red-green-blue color space (good for general use)\n"
"\u2022 HSV: Hue-Saturation-Value color space (better for color-based feature detection)\n"
"Different color spaces can improve detection depending on the image content.\n"
"Recommended: LAB for most cases, HSV for color-rich imagery.", None))
#endif // QT_CONFIG(tooltip)
#if QT_CONFIG(tooltip)
        self.windowLabel.setToolTip(QCoreApplication.translate("MRMap", u"Window size for grouping flagged pixels into detections.\n"
"Flagged pixels within this distance of each other are joined into one detection.", None))
#endif // QT_CONFIG(tooltip)
        self.windowLabel.setText(QCoreApplication.translate("MRMap", u"Window Size:", None))
#if QT_CONFIG(tooltip)
        self.windowSpinBox.setToolTip(QCoreApplication.translate("MRMap", u"Set how far apart flagged pixels can be and still be grouped into one detection.\n"
"\u2022 Range: 1 to 10 pixels\n"
"\u2022 Default: 5\n"
"\u2022 Smaller values (1-3): Only pixels that touch or nearly touch are grouped\n"
"\u2022 Medium values (4-6): Balanced grouping (recommended for most cases)\n"
"\u2022 Larger values (7-10): Loosely scattered pixels are grouped into one larger detection\n"
"A group must still reach the minimum area to be reported, so a smaller window\n"
"drops scattered pixels that a larger window would join into a detection.", None))
#endif // QT_CONFIG(tooltip)
#if QT_CONFIG(tooltip)
        self.thresholdLabel.setToolTip(QCoreApplication.translate("MRMap", u"Detection threshold for MR Map.\n"
"A pixel is flagged when its color occurs fewer times than the threshold, so higher values find more.", None))
#endif // QT_CONFIG(tooltip)
        self.thresholdLabel.setText(QCoreApplication.translate("MRMap", u"Threshold:", None))
#if QT_CONFIG(tooltip)
        self.thresholdSlider.setToolTip(QCoreApplication.translate("MRMap", u"Adjust the detection threshold for the MR Map algorithm.\n"
"\u2022 Range: 1 to 200\n"
"\u2022 Default: 100\n"
"A pixel is flagged when its color occurs fewer times than the threshold.\n"
"Counts are scaled to a 48 megapixel image, so a setting means the same at any image size.\n"
"\u2022 Lower values (1-50): Less sensitive, only the rarest colors are flagged\n"
"\u2022 Medium values (51-150): Balanced detection (recommended for most cases)\n"
"\u2022 Higher values (151-200): Very sensitive, flags more colors (may include noise)\n"
"Move the slider right to find more, left to find less.\n"
"Note: On small images or at low processing resolution, a threshold too low\n"
"to flag anything is raised to the lowest value that can.", None))
#endif // QT_CONFIG(tooltip)
#if QT_CONFIG(tooltip)
        self.thresholdValueLabel.setToolTip(QCoreApplication.translate("MRMap", u"Current threshold value for MR Map detection.\n"
"Displays the value selected on the threshold slider (1-200).\n"
"Higher values = more sensitive detection.", None))
#endif // QT_CONFIG(tooltip)
        self.thresholdValueLabel.setText(QCoreApplication.translate("MRMap", u"100", None))
    # retranslateUi

