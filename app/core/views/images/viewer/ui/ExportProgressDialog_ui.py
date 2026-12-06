# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'ExportProgressDialog.ui'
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
from PySide6.QtWidgets import (QApplication, QDialog, QLabel, QProgressBar,
    QPushButton, QSizePolicy, QSpacerItem, QVBoxLayout,
    QWidget)

class Ui_ExportProgressDialog(object):
    def setupUi(self, ExportProgressDialog):
        if not ExportProgressDialog.objectName():
            ExportProgressDialog.setObjectName(u"ExportProgressDialog")
        ExportProgressDialog.resize(400, 150)
        ExportProgressDialog.setMinimumSize(QSize(400, 150))
        ExportProgressDialog.setMaximumSize(QSize(400, 150))
        ExportProgressDialog.setModal(True)
        self.mainLayout = QVBoxLayout(ExportProgressDialog)
        self.mainLayout.setObjectName(u"mainLayout")
        self.title_label = QLabel(ExportProgressDialog)
        self.title_label.setObjectName(u"title_label")
        font = QFont()
        font.setBold(True)
        self.title_label.setFont(font)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.mainLayout.addWidget(self.title_label)

        self.progress_bar = QProgressBar(ExportProgressDialog)
        self.progress_bar.setObjectName(u"progress_bar")
        self.progress_bar.setMaximum(100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)

        self.mainLayout.addWidget(self.progress_bar)

        self.status_label = QLabel(ExportProgressDialog)
        self.status_label.setObjectName(u"status_label")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.mainLayout.addWidget(self.status_label)

        self.verticalSpacer = QSpacerItem(20, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.mainLayout.addItem(self.verticalSpacer)

        self.cancel_button = QPushButton(ExportProgressDialog)
        self.cancel_button.setObjectName(u"cancel_button")

        self.mainLayout.addWidget(self.cancel_button, 0, Qt.AlignmentFlag.AlignCenter)


        self.retranslateUi(ExportProgressDialog)

        QMetaObject.connectSlotsByName(ExportProgressDialog)
    # setupUi

    def retranslateUi(self, ExportProgressDialog):
        self.title_label.setText(QCoreApplication.translate("ExportProgressDialog", u"Processing...", None))
        self.status_label.setText(QCoreApplication.translate("ExportProgressDialog", u"Starting...", None))
        self.cancel_button.setText(QCoreApplication.translate("ExportProgressDialog", u"Cancel", None))
        pass
    # retranslateUi

