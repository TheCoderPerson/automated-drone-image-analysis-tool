# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'WaldoPrePassDialog.ui'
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
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel,
    QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy,
    QSpacerItem, QVBoxLayout, QWidget)

class Ui_WaldoPrePassDialog(object):
    def setupUi(self, WaldoPrePassDialog):
        if not WaldoPrePassDialog.objectName():
            WaldoPrePassDialog.setObjectName(u"WaldoPrePassDialog")
        WaldoPrePassDialog.resize(520, 220)
        WaldoPrePassDialog.setModal(True)
        self.verticalLayout = QVBoxLayout(WaldoPrePassDialog)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.titleLabel = QLabel(WaldoPrePassDialog)
        self.titleLabel.setObjectName(u"titleLabel")
        font = QFont()
        font.setBold(True)
        self.titleLabel.setFont(font)

        self.verticalLayout.addWidget(self.titleLabel)

        self.progressBar = QProgressBar(WaldoPrePassDialog)
        self.progressBar.setObjectName(u"progressBar")
        self.progressBar.setValue(0)

        self.verticalLayout.addWidget(self.progressBar)

        self.currentLabel = QLabel(WaldoPrePassDialog)
        self.currentLabel.setObjectName(u"currentLabel")
        self.currentLabel.setWordWrap(True)

        self.verticalLayout.addWidget(self.currentLabel)

        self.summaryText = QPlainTextEdit(WaldoPrePassDialog)
        self.summaryText.setObjectName(u"summaryText")
        self.summaryText.setReadOnly(True)

        self.verticalLayout.addWidget(self.summaryText)

        self.contentSpacer = QSpacerItem(20, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.verticalLayout.addItem(self.contentSpacer)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.setObjectName(u"buttonLayout")
        self.buttonSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.buttonLayout.addItem(self.buttonSpacer)

        self.cancelButton = QPushButton(WaldoPrePassDialog)
        self.cancelButton.setObjectName(u"cancelButton")

        self.buttonLayout.addWidget(self.cancelButton)

        self.okButton = QPushButton(WaldoPrePassDialog)
        self.okButton.setObjectName(u"okButton")

        self.buttonLayout.addWidget(self.okButton)


        self.verticalLayout.addLayout(self.buttonLayout)

        self.verticalLayout.setStretch(3, 1)

        self.retranslateUi(WaldoPrePassDialog)

        QMetaObject.connectSlotsByName(WaldoPrePassDialog)
    # setupUi

    def retranslateUi(self, WaldoPrePassDialog):
        WaldoPrePassDialog.setWindowTitle(QCoreApplication.translate("WaldoPrePassDialog", u"Preparing WALDO Images", None))
        self.titleLabel.setText(QCoreApplication.translate("WaldoPrePassDialog", u"Synthesising WALDO metadata...", None))
        self.currentLabel.setText(QCoreApplication.translate("WaldoPrePassDialog", u"Initialising...", None))
        self.cancelButton.setText(QCoreApplication.translate("WaldoPrePassDialog", u"Cancel", None))
        self.okButton.setText(QCoreApplication.translate("WaldoPrePassDialog", u"OK", None))
    # retranslateUi

