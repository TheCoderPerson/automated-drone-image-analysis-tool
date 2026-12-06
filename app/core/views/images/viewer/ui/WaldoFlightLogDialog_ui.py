# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'WaldoFlightLogDialog.ui'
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
    QLabel, QPlainTextEdit, QProgressBar, QPushButton,
    QSizePolicy, QSpacerItem, QVBoxLayout, QWidget)

class Ui_WaldoFlightLogDialog(object):
    def setupUi(self, WaldoFlightLogDialog):
        if not WaldoFlightLogDialog.objectName():
            WaldoFlightLogDialog.setObjectName(u"WaldoFlightLogDialog")
        WaldoFlightLogDialog.resize(600, 400)
        WaldoFlightLogDialog.setModal(True)
        self.verticalLayout = QVBoxLayout(WaldoFlightLogDialog)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.introLabel = QLabel(WaldoFlightLogDialog)
        self.introLabel.setObjectName(u"introLabel")
        self.introLabel.setWordWrap(True)

        self.verticalLayout.addWidget(self.introLabel)

        self.statsLabel = QLabel(WaldoFlightLogDialog)
        self.statsLabel.setObjectName(u"statsLabel")
        self.statsLabel.setWordWrap(True)

        self.verticalLayout.addWidget(self.statsLabel)

        self.rememberCheck = QCheckBox(WaldoFlightLogDialog)
        self.rememberCheck.setObjectName(u"rememberCheck")
        self.rememberCheck.setChecked(True)

        self.verticalLayout.addWidget(self.rememberCheck)

        self.progressBar = QProgressBar(WaldoFlightLogDialog)
        self.progressBar.setObjectName(u"progressBar")
        self.progressBar.setMaximum(0)
        self.progressBar.setValue(-1)

        self.verticalLayout.addWidget(self.progressBar)

        self.statusLabel = QLabel(WaldoFlightLogDialog)
        self.statusLabel.setObjectName(u"statusLabel")
        self.statusLabel.setWordWrap(True)

        self.verticalLayout.addWidget(self.statusLabel)

        self.summaryText = QPlainTextEdit(WaldoFlightLogDialog)
        self.summaryText.setObjectName(u"summaryText")
        self.summaryText.setReadOnly(True)

        self.verticalLayout.addWidget(self.summaryText)

        self.contentSpacer = QSpacerItem(20, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.verticalLayout.addItem(self.contentSpacer)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.setObjectName(u"buttonLayout")
        self.buttonSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.buttonLayout.addItem(self.buttonSpacer)

        self.applyButton = QPushButton(WaldoFlightLogDialog)
        self.applyButton.setObjectName(u"applyButton")

        self.buttonLayout.addWidget(self.applyButton)

        self.declineButton = QPushButton(WaldoFlightLogDialog)
        self.declineButton.setObjectName(u"declineButton")

        self.buttonLayout.addWidget(self.declineButton)

        self.neverButton = QPushButton(WaldoFlightLogDialog)
        self.neverButton.setObjectName(u"neverButton")

        self.buttonLayout.addWidget(self.neverButton)

        self.cancelButton = QPushButton(WaldoFlightLogDialog)
        self.cancelButton.setObjectName(u"cancelButton")

        self.buttonLayout.addWidget(self.cancelButton)

        self.okButton = QPushButton(WaldoFlightLogDialog)
        self.okButton.setObjectName(u"okButton")

        self.buttonLayout.addWidget(self.okButton)


        self.verticalLayout.addLayout(self.buttonLayout)

        self.verticalLayout.setStretch(5, 1)

        self.retranslateUi(WaldoFlightLogDialog)

        QMetaObject.connectSlotsByName(WaldoFlightLogDialog)
    # setupUi

    def retranslateUi(self, WaldoFlightLogDialog):
        WaldoFlightLogDialog.setWindowTitle(QCoreApplication.translate("WaldoFlightLogDialog", u"WALDO Flight Track Log", None))
        self.introLabel.setText(QCoreApplication.translate("WaldoFlightLogDialog", u"An aircraft track log can supply the true per-image camera attitude (bank and pitch) and a GPS-accurate capture time, making image footprints and AOI positions substantially more accurate.", None))
#if QT_CONFIG(tooltip)
        self.rememberCheck.setToolTip(QCoreApplication.translate("WaldoFlightLogDialog", u"Images added to the folder later receive the same attitude. Preferences > Forget WALDO Choices clears it.", None))
#endif // QT_CONFIG(tooltip)
        self.rememberCheck.setText(QCoreApplication.translate("WaldoFlightLogDialog", u"Re-apply this track log automatically when these images are opened", None))
        self.statusLabel.setText(QCoreApplication.translate("WaldoFlightLogDialog", u"Reading image metadata...", None))
        self.applyButton.setText(QCoreApplication.translate("WaldoFlightLogDialog", u"Apply Flight Log", None))
        self.declineButton.setText(QCoreApplication.translate("WaldoFlightLogDialog", u"Not Now", None))
#if QT_CONFIG(tooltip)
        self.declineButton.setToolTip(QCoreApplication.translate("WaldoFlightLogDialog", u"Not offered again for these images until ADIAT is restarted.", None))
#endif // QT_CONFIG(tooltip)
        self.neverButton.setText(QCoreApplication.translate("WaldoFlightLogDialog", u"Don't Ask Again", None))
#if QT_CONFIG(tooltip)
        self.neverButton.setToolTip(QCoreApplication.translate("WaldoFlightLogDialog", u"Never offer a track log for these images again. Preferences > Forget WALDO Choices undoes this.", None))
#endif // QT_CONFIG(tooltip)
        self.cancelButton.setText(QCoreApplication.translate("WaldoFlightLogDialog", u"Cancel", None))
        self.okButton.setText(QCoreApplication.translate("WaldoFlightLogDialog", u"OK", None))
    # retranslateUi

