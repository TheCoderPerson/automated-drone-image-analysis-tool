# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'CalTopoAPIMapDialog.ui'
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
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QPushButton,
    QSizePolicy, QSpacerItem, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget)

class Ui_CalTopoAPIMapDialog(object):
    def setupUi(self, CalTopoAPIMapDialog):
        if not CalTopoAPIMapDialog.objectName():
            CalTopoAPIMapDialog.setObjectName(u"CalTopoAPIMapDialog")
        CalTopoAPIMapDialog.resize(700, 600)
        CalTopoAPIMapDialog.setModal(True)
        self.mainLayout = QVBoxLayout(CalTopoAPIMapDialog)
        self.mainLayout.setSpacing(10)
        self.mainLayout.setObjectName(u"mainLayout")
        self.mainLayout.setContentsMargins(15, 15, 15, 15)
        self.title_label = QLabel(CalTopoAPIMapDialog)
        self.title_label.setObjectName(u"title_label")
        font = QFont()
        font.setPointSize(12)
        font.setBold(True)
        self.title_label.setFont(font)

        self.mainLayout.addWidget(self.title_label)

        self.searchLayout = QHBoxLayout()
        self.searchLayout.setObjectName(u"searchLayout")
        self.search_label = QLabel(CalTopoAPIMapDialog)
        self.search_label.setObjectName(u"search_label")

        self.searchLayout.addWidget(self.search_label)

        self.search_box = QLineEdit(CalTopoAPIMapDialog)
        self.search_box.setObjectName(u"search_box")

        self.searchLayout.addWidget(self.search_box)


        self.mainLayout.addLayout(self.searchLayout)

        self.tree_widget = QTreeWidget(CalTopoAPIMapDialog)
        self.tree_widget.setObjectName(u"tree_widget")
        self.tree_widget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree_widget.setRootIsDecorated(True)

        self.mainLayout.addWidget(self.tree_widget)

        self.info_label = QLabel(CalTopoAPIMapDialog)
        self.info_label.setObjectName(u"info_label")
        self.info_label.setStyleSheet(u"color: gray; padding: 5px;")
        self.info_label.setText(u"")

        self.mainLayout.addWidget(self.info_label)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.setObjectName(u"buttonLayout")
        self.update_credentials_button = QPushButton(CalTopoAPIMapDialog)
        self.update_credentials_button.setObjectName(u"update_credentials_button")

        self.buttonLayout.addWidget(self.update_credentials_button)

        self.buttonSpacer = QSpacerItem(40, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.buttonLayout.addItem(self.buttonSpacer)

        self.select_button = QPushButton(CalTopoAPIMapDialog)
        self.select_button.setObjectName(u"select_button")
        self.select_button.setEnabled(False)

        self.buttonLayout.addWidget(self.select_button)

        self.cancel_button = QPushButton(CalTopoAPIMapDialog)
        self.cancel_button.setObjectName(u"cancel_button")

        self.buttonLayout.addWidget(self.cancel_button)


        self.mainLayout.addLayout(self.buttonLayout)


        self.retranslateUi(CalTopoAPIMapDialog)
        self.cancel_button.clicked.connect(CalTopoAPIMapDialog.reject)

        QMetaObject.connectSlotsByName(CalTopoAPIMapDialog)
    # setupUi

    def retranslateUi(self, CalTopoAPIMapDialog):
        CalTopoAPIMapDialog.setWindowTitle(QCoreApplication.translate("CalTopoAPIMapDialog", u"Select CalTopo Map", None))
        self.title_label.setText(QCoreApplication.translate("CalTopoAPIMapDialog", u"Select a CalTopo map:", None))
        self.search_label.setText(QCoreApplication.translate("CalTopoAPIMapDialog", u"Search:", None))
        self.search_box.setPlaceholderText(QCoreApplication.translate("CalTopoAPIMapDialog", u"Filter maps by name...", None))
        ___qtreewidgetitem = self.tree_widget.headerItem()
        ___qtreewidgetitem.setText(2, QCoreApplication.translate("CalTopoAPIMapDialog", u"Last Updated", None));
        ___qtreewidgetitem.setText(1, QCoreApplication.translate("CalTopoAPIMapDialog", u"Type", None));
        ___qtreewidgetitem.setText(0, QCoreApplication.translate("CalTopoAPIMapDialog", u"Name", None));
        self.update_credentials_button.setText(QCoreApplication.translate("CalTopoAPIMapDialog", u"Update Credentials", None))
        self.select_button.setText(QCoreApplication.translate("CalTopoAPIMapDialog", u"Select Map", None))
        self.cancel_button.setText(QCoreApplication.translate("CalTopoAPIMapDialog", u"Cancel", None))
    # retranslateUi

