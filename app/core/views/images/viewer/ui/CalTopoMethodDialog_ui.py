# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'CalTopoMethodDialog.ui'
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
from PySide6.QtWidgets import (QApplication, QButtonGroup, QDialog, QGroupBox,
    QHBoxLayout, QLabel, QPushButton, QRadioButton,
    QSizePolicy, QSpacerItem, QVBoxLayout, QWidget)

class Ui_CalTopoMethodDialog(object):
    def setupUi(self, CalTopoMethodDialog):
        if not CalTopoMethodDialog.objectName():
            CalTopoMethodDialog.setObjectName(u"CalTopoMethodDialog")
        CalTopoMethodDialog.resize(470, 340)
        CalTopoMethodDialog.setMinimumSize(QSize(450, 0))
        CalTopoMethodDialog.setModal(True)
        self.mainLayout = QVBoxLayout(CalTopoMethodDialog)
        self.mainLayout.setSpacing(15)
        self.mainLayout.setObjectName(u"mainLayout")
        self.title_label = QLabel(CalTopoMethodDialog)
        self.title_label.setObjectName(u"title_label")
        font = QFont()
        font.setPointSize(12)
        font.setBold(True)
        self.title_label.setFont(font)

        self.mainLayout.addWidget(self.title_label)

        self.description_label = QLabel(CalTopoMethodDialog)
        self.description_label.setObjectName(u"description_label")
        self.description_label.setStyleSheet(u"color: palette(placeholder-text); padding: 5px;")
        self.description_label.setWordWrap(True)

        self.mainLayout.addWidget(self.description_label)

        self.method_groupbox = QGroupBox(CalTopoMethodDialog)
        self.method_groupbox.setObjectName(u"method_groupbox")
        self.methodLayout = QVBoxLayout(self.method_groupbox)
        self.methodLayout.setSpacing(10)
        self.methodLayout.setObjectName(u"methodLayout")
        self.api_radio = QRadioButton(self.method_groupbox)
        self.method_group = QButtonGroup(CalTopoMethodDialog)
        self.method_group.setObjectName(u"method_group")
        self.method_group.addButton(self.api_radio)
        self.api_radio.setObjectName(u"api_radio")
        self.api_radio.setChecked(True)

        self.methodLayout.addWidget(self.api_radio)

        self.browser_radio = QRadioButton(self.method_groupbox)
        self.method_group.addButton(self.browser_radio)
        self.browser_radio.setObjectName(u"browser_radio")

        self.methodLayout.addWidget(self.browser_radio)


        self.mainLayout.addWidget(self.method_groupbox)

        self.info_label = QLabel(CalTopoMethodDialog)
        self.info_label.setObjectName(u"info_label")
        self.info_label.setStyleSheet(u"color: #888; font-size: 10px; padding: 5px;")
        self.info_label.setWordWrap(True)

        self.mainLayout.addWidget(self.info_label)

        self.verticalSpacer = QSpacerItem(20, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.mainLayout.addItem(self.verticalSpacer)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.setObjectName(u"buttonLayout")
        self.sign_out_button = QPushButton(CalTopoMethodDialog)
        self.sign_out_button.setObjectName(u"sign_out_button")
        self.sign_out_button.setAutoDefault(False)

        self.buttonLayout.addWidget(self.sign_out_button)

        self.buttonSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.buttonLayout.addItem(self.buttonSpacer)

        self.continue_button = QPushButton(CalTopoMethodDialog)
        self.continue_button.setObjectName(u"continue_button")

        self.buttonLayout.addWidget(self.continue_button)

        self.cancel_button = QPushButton(CalTopoMethodDialog)
        self.cancel_button.setObjectName(u"cancel_button")

        self.buttonLayout.addWidget(self.cancel_button)


        self.mainLayout.addLayout(self.buttonLayout)


        self.retranslateUi(CalTopoMethodDialog)
        self.continue_button.clicked.connect(CalTopoMethodDialog.accept)
        self.cancel_button.clicked.connect(CalTopoMethodDialog.reject)

        self.continue_button.setDefault(True)


        QMetaObject.connectSlotsByName(CalTopoMethodDialog)
    # setupUi

    def retranslateUi(self, CalTopoMethodDialog):
        CalTopoMethodDialog.setWindowTitle(QCoreApplication.translate("CalTopoMethodDialog", u"CalTopo Export Method", None))
        self.title_label.setText(QCoreApplication.translate("CalTopoMethodDialog", u"Select CalTopo Export Method", None))
        self.description_label.setText(QCoreApplication.translate("CalTopoMethodDialog", u"Choose how you want to authenticate with CalTopo:", None))
        self.method_groupbox.setTitle(QCoreApplication.translate("CalTopoMethodDialog", u"Export Method", None))
#if QT_CONFIG(tooltip)
        self.api_radio.setToolTip(QCoreApplication.translate("CalTopoMethodDialog", u"Use CalTopo Team API with service account credentials.\n"
"Best for Teams accounts with service accounts configured.", None))
#endif // QT_CONFIG(tooltip)
        self.api_radio.setText(QCoreApplication.translate("CalTopoMethodDialog", u"API (Recommended for CalTopo Team Account)", None))
#if QT_CONFIG(tooltip)
        self.browser_radio.setToolTip(QCoreApplication.translate("CalTopoMethodDialog", u"Use browser-based authentication.\n"
"Log in through an embedded browser window.", None))
#endif // QT_CONFIG(tooltip)
        self.browser_radio.setText(QCoreApplication.translate("CalTopoMethodDialog", u"Browser Login", None))
        self.info_label.setText(QCoreApplication.translate("CalTopoMethodDialog", u"API method requires Team ID and Credential Secret from your\n"
"CalTopo Team Admin page. Browser method uses your regular login.", None))
#if QT_CONFIG(tooltip)
        self.sign_out_button.setToolTip(QCoreApplication.translate("CalTopoMethodDialog", u"Remove the CalTopo API credentials and browser login saved on this computer.", None))
#endif // QT_CONFIG(tooltip)
        self.sign_out_button.setText(QCoreApplication.translate("CalTopoMethodDialog", u"Sign Out of CalTopo...", None))
        self.continue_button.setText(QCoreApplication.translate("CalTopoMethodDialog", u"Continue", None))
        self.cancel_button.setText(QCoreApplication.translate("CalTopoMethodDialog", u"Cancel", None))
    # retranslateUi

