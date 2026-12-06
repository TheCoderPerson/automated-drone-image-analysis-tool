# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'PixelHighlightDialog.ui'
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
from PySide6.QtWidgets import (QAbstractButton, QApplication, QDialog, QDialogButtonBox,
    QFormLayout, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QSlider, QSpacerItem, QSpinBox,
    QVBoxLayout, QWidget)

class Ui_PixelHighlightDialog(object):
    def setupUi(self, PixelHighlightDialog):
        if not PixelHighlightDialog.objectName():
            PixelHighlightDialog.setObjectName(u"PixelHighlightDialog")
        PixelHighlightDialog.resize(380, 190)
        PixelHighlightDialog.setMinimumSize(QSize(380, 0))
        self.verticalLayout = QVBoxLayout(PixelHighlightDialog)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.formLayout = QFormLayout()
        self.formLayout.setObjectName(u"formLayout")
        self.colorLabel = QLabel(PixelHighlightDialog)
        self.colorLabel.setObjectName(u"colorLabel")

        self.formLayout.setWidget(0, QFormLayout.ItemRole.LabelRole, self.colorLabel)

        self.colorLayout = QHBoxLayout()
        self.colorLayout.setObjectName(u"colorLayout")
        self.colorButton = QPushButton(PixelHighlightDialog)
        self.colorButton.setObjectName(u"colorButton")
        self.colorButton.setMinimumSize(QSize(72, 24))

        self.colorLayout.addWidget(self.colorButton)

        self.useAnalysisColorButton = QPushButton(PixelHighlightDialog)
        self.useAnalysisColorButton.setObjectName(u"useAnalysisColorButton")

        self.colorLayout.addWidget(self.useAnalysisColorButton)

        self.colorSpacer = QSpacerItem(10, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.colorLayout.addItem(self.colorSpacer)


        self.formLayout.setLayout(0, QFormLayout.ItemRole.FieldRole, self.colorLayout)

        self.opacityLabel = QLabel(PixelHighlightDialog)
        self.opacityLabel.setObjectName(u"opacityLabel")

        self.formLayout.setWidget(1, QFormLayout.ItemRole.LabelRole, self.opacityLabel)

        self.opacityLayout = QHBoxLayout()
        self.opacityLayout.setObjectName(u"opacityLayout")
        self.opacitySlider = QSlider(PixelHighlightDialog)
        self.opacitySlider.setObjectName(u"opacitySlider")
        self.opacitySlider.setMinimum(10)
        self.opacitySlider.setMaximum(100)
        self.opacitySlider.setPageStep(10)
        self.opacitySlider.setValue(70)
        self.opacitySlider.setOrientation(Qt.Horizontal)

        self.opacityLayout.addWidget(self.opacitySlider)

        self.opacitySpinBox = QSpinBox(PixelHighlightDialog)
        self.opacitySpinBox.setObjectName(u"opacitySpinBox")
        self.opacitySpinBox.setKeyboardTracking(False)
        self.opacitySpinBox.setMinimum(10)
        self.opacitySpinBox.setMaximum(100)
        self.opacitySpinBox.setValue(70)

        self.opacityLayout.addWidget(self.opacitySpinBox)


        self.formLayout.setLayout(1, QFormLayout.ItemRole.FieldRole, self.opacityLayout)


        self.verticalLayout.addLayout(self.formLayout)

        self.noteLabel = QLabel(PixelHighlightDialog)
        self.noteLabel.setObjectName(u"noteLabel")
        self.noteLabel.setWordWrap(True)

        self.verticalLayout.addWidget(self.noteLabel)

        self.verticalSpacer = QSpacerItem(20, 6, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.verticalLayout.addItem(self.verticalSpacer)

        self.buttonBox = QDialogButtonBox(PixelHighlightDialog)
        self.buttonBox.setObjectName(u"buttonBox")
        self.buttonBox.setOrientation(Qt.Horizontal)
        self.buttonBox.setStandardButtons(QDialogButtonBox.Close)

        self.verticalLayout.addWidget(self.buttonBox)


        self.retranslateUi(PixelHighlightDialog)
        self.buttonBox.rejected.connect(PixelHighlightDialog.reject)

        QMetaObject.connectSlotsByName(PixelHighlightDialog)
    # setupUi

    def retranslateUi(self, PixelHighlightDialog):
        PixelHighlightDialog.setWindowTitle(QCoreApplication.translate("PixelHighlightDialog", u"Pixel Highlight", None))
        self.colorLabel.setText(QCoreApplication.translate("PixelHighlightDialog", u"Color:", None))
#if QT_CONFIG(tooltip)
        self.colorButton.setToolTip(QCoreApplication.translate("PixelHighlightDialog", u"Choose the color that pixels of interest are highlighted in.", None))
#endif // QT_CONFIG(tooltip)
        self.colorButton.setText("")
#if QT_CONFIG(tooltip)
        self.useAnalysisColorButton.setToolTip(QCoreApplication.translate("PixelHighlightDialog", u"Go back to the color this analysis was run with.", None))
#endif // QT_CONFIG(tooltip)
        self.useAnalysisColorButton.setText(QCoreApplication.translate("PixelHighlightDialog", u"Use Analysis Color", None))
        self.opacityLabel.setText(QCoreApplication.translate("PixelHighlightDialog", u"Opacity:", None))
#if QT_CONFIG(tooltip)
        self.opacitySlider.setToolTip(QCoreApplication.translate("PixelHighlightDialog", u"How strongly the highlight covers the photo. 100% is solid; lower values let the photo show through.", None))
#endif // QT_CONFIG(tooltip)
#if QT_CONFIG(tooltip)
        self.opacitySpinBox.setToolTip(QCoreApplication.translate("PixelHighlightDialog", u"How strongly the highlight covers the photo. 100% is solid; lower values let the photo show through.", None))
#endif // QT_CONFIG(tooltip)
        self.opacitySpinBox.setSuffix(QCoreApplication.translate("PixelHighlightDialog", u"%", None))
        self.noteLabel.setText(QCoreApplication.translate("PixelHighlightDialog", u"These are your viewing preferences. They apply to every result you open and are not saved in the result file.", None))
    # retranslateUi

