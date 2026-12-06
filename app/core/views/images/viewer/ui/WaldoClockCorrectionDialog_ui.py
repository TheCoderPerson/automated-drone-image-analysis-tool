# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'WaldoClockCorrectionDialog.ui'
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
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QProgressBar, QPushButton, QSizePolicy, QSpacerItem,
    QSpinBox, QVBoxLayout, QWidget)

class Ui_WaldoClockCorrectionDialog(object):
    def setupUi(self, WaldoClockCorrectionDialog):
        if not WaldoClockCorrectionDialog.objectName():
            WaldoClockCorrectionDialog.setObjectName(u"WaldoClockCorrectionDialog")
        WaldoClockCorrectionDialog.resize(560, 360)
        WaldoClockCorrectionDialog.setModal(True)
        self.verticalLayout = QVBoxLayout(WaldoClockCorrectionDialog)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.introLabel = QLabel(WaldoClockCorrectionDialog)
        self.introLabel.setObjectName(u"introLabel")
        self.introLabel.setWordWrap(True)

        self.verticalLayout.addWidget(self.introLabel)

        self.evidenceLabel = QLabel(WaldoClockCorrectionDialog)
        self.evidenceLabel.setObjectName(u"evidenceLabel")
        self.evidenceLabel.setWordWrap(True)

        self.verticalLayout.addWidget(self.evidenceLabel)

        self.explainLabel = QLabel(WaldoClockCorrectionDialog)
        self.explainLabel.setObjectName(u"explainLabel")
        self.explainLabel.setWordWrap(True)

        self.verticalLayout.addWidget(self.explainLabel)

        self.formWidget = QWidget(WaldoClockCorrectionDialog)
        self.formWidget.setObjectName(u"formWidget")
        self.formLayout = QFormLayout(self.formWidget)
        self.formLayout.setObjectName(u"formLayout")
        self.formLayout.setContentsMargins(0, 0, 0, 0)
        self.shiftLabel = QLabel(self.formWidget)
        self.shiftLabel.setObjectName(u"shiftLabel")

        self.formLayout.setWidget(0, QFormLayout.ItemRole.LabelRole, self.shiftLabel)

        self.shiftSpin = QSpinBox(self.formWidget)
        self.shiftSpin.setObjectName(u"shiftSpin")
        self.shiftSpin.setMinimum(-24)
        self.shiftSpin.setMaximum(24)

        self.formLayout.setWidget(0, QFormLayout.ItemRole.FieldRole, self.shiftSpin)

        self.tzLabel = QLabel(self.formWidget)
        self.tzLabel.setObjectName(u"tzLabel")

        self.formLayout.setWidget(1, QFormLayout.ItemRole.LabelRole, self.tzLabel)

        self.tzEdit = QLineEdit(self.formWidget)
        self.tzEdit.setObjectName(u"tzEdit")

        self.formLayout.setWidget(1, QFormLayout.ItemRole.FieldRole, self.tzEdit)


        self.verticalLayout.addWidget(self.formWidget)

        self.previewLabel = QLabel(WaldoClockCorrectionDialog)
        self.previewLabel.setObjectName(u"previewLabel")
        self.previewLabel.setWordWrap(True)

        self.verticalLayout.addWidget(self.previewLabel)

        self.rememberCheck = QCheckBox(WaldoClockCorrectionDialog)
        self.rememberCheck.setObjectName(u"rememberCheck")
        self.rememberCheck.setChecked(True)

        self.verticalLayout.addWidget(self.rememberCheck)

        self.progressBar = QProgressBar(WaldoClockCorrectionDialog)
        self.progressBar.setObjectName(u"progressBar")
        self.progressBar.setValue(0)

        self.verticalLayout.addWidget(self.progressBar)

        self.statusLabel = QLabel(WaldoClockCorrectionDialog)
        self.statusLabel.setObjectName(u"statusLabel")
        self.statusLabel.setWordWrap(True)

        self.verticalLayout.addWidget(self.statusLabel)

        self.summaryText = QPlainTextEdit(WaldoClockCorrectionDialog)
        self.summaryText.setObjectName(u"summaryText")
        self.summaryText.setReadOnly(True)

        self.verticalLayout.addWidget(self.summaryText)

        self.contentSpacer = QSpacerItem(20, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.verticalLayout.addItem(self.contentSpacer)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.setObjectName(u"buttonLayout")
        self.buttonSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.buttonLayout.addItem(self.buttonSpacer)

        self.applyButton = QPushButton(WaldoClockCorrectionDialog)
        self.applyButton.setObjectName(u"applyButton")

        self.buttonLayout.addWidget(self.applyButton)

        self.declineButton = QPushButton(WaldoClockCorrectionDialog)
        self.declineButton.setObjectName(u"declineButton")

        self.buttonLayout.addWidget(self.declineButton)

        self.neverButton = QPushButton(WaldoClockCorrectionDialog)
        self.neverButton.setObjectName(u"neverButton")

        self.buttonLayout.addWidget(self.neverButton)

        self.cancelButton = QPushButton(WaldoClockCorrectionDialog)
        self.cancelButton.setObjectName(u"cancelButton")

        self.buttonLayout.addWidget(self.cancelButton)

        self.okButton = QPushButton(WaldoClockCorrectionDialog)
        self.okButton.setObjectName(u"okButton")

        self.buttonLayout.addWidget(self.okButton)


        self.verticalLayout.addLayout(self.buttonLayout)

        self.verticalLayout.setStretch(8, 1)

        self.retranslateUi(WaldoClockCorrectionDialog)

        self.applyButton.setDefault(True)


        QMetaObject.connectSlotsByName(WaldoClockCorrectionDialog)
    # setupUi

    def retranslateUi(self, WaldoClockCorrectionDialog):
        WaldoClockCorrectionDialog.setWindowTitle(QCoreApplication.translate("WaldoClockCorrectionDialog", u"WALDO Camera Clock Correction", None))
        self.introLabel.setText(QCoreApplication.translate("WaldoClockCorrectionDialog", u"The camera clock on these images appears to be misconfigured:", None))
        self.explainLabel.setText(QCoreApplication.translate("WaldoClockCorrectionDialog", u"ADIAT can stamp a corrected capture time into the image metadata. This is non-destructive: the original EXIF fields are not changed, and sun/shadow calculations will use the corrected time. Check the preview against when the flight actually flew - if it is off by 12 hours, adjust the clock face error.", None))
        self.shiftLabel.setText(QCoreApplication.translate("WaldoClockCorrectionDialog", u"Clock face error to remove:", None))
        self.shiftSpin.setSuffix(QCoreApplication.translate("WaldoClockCorrectionDialog", u" hours", None))
        self.tzLabel.setText(QCoreApplication.translate("WaldoClockCorrectionDialog", u"True camera time zone:", None))
#if QT_CONFIG(tooltip)
        self.tzEdit.setToolTip(QCoreApplication.translate("WaldoClockCorrectionDialog", u"IANA time zone name (e.g. America/Los_Angeles) or a fixed UTC offset in hours (e.g. -7)", None))
#endif // QT_CONFIG(tooltip)
#if QT_CONFIG(tooltip)
        self.rememberCheck.setToolTip(QCoreApplication.translate("WaldoClockCorrectionDialog", u"Remembers the applied values and stamps them on new images when the folder is opened again. Preferences > Forget WALDO Choices clears it.", None))
#endif // QT_CONFIG(tooltip)
        self.rememberCheck.setText(QCoreApplication.translate("WaldoClockCorrectionDialog", u"Also correct images from this camera added later", None))
        self.applyButton.setText(QCoreApplication.translate("WaldoClockCorrectionDialog", u"Apply Correction", None))
        self.declineButton.setText(QCoreApplication.translate("WaldoClockCorrectionDialog", u"Not Now", None))
#if QT_CONFIG(tooltip)
        self.declineButton.setToolTip(QCoreApplication.translate("WaldoClockCorrectionDialog", u"Not offered again for these images until ADIAT is restarted.", None))
#endif // QT_CONFIG(tooltip)
        self.neverButton.setText(QCoreApplication.translate("WaldoClockCorrectionDialog", u"Don't Ask Again", None))
#if QT_CONFIG(tooltip)
        self.neverButton.setToolTip(QCoreApplication.translate("WaldoClockCorrectionDialog", u"Never offer a correction for this camera's images again. Preferences > Forget WALDO Choices undoes this.", None))
#endif // QT_CONFIG(tooltip)
        self.cancelButton.setText(QCoreApplication.translate("WaldoClockCorrectionDialog", u"Cancel", None))
        self.okButton.setText(QCoreApplication.translate("WaldoClockCorrectionDialog", u"OK", None))
    # retranslateUi

