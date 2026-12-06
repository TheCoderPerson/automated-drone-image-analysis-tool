# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'WingtraDataDialog.ui'
##
## Created by: Qt User Interface Compiler version 6.12.1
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
    QFormLayout, QGroupBox, QLabel, QPlainTextEdit,
    QSizePolicy, QSpacerItem, QVBoxLayout, QWidget)

class Ui_WingtraDataDialog(object):
    def setupUi(self, WingtraDataDialog):
        if not WingtraDataDialog.objectName():
            WingtraDataDialog.setObjectName(u"WingtraDataDialog")
        WingtraDataDialog.resize(520, 520)
        WingtraDataDialog.setMinimumSize(QSize(480, 0))
        WingtraDataDialog.setModal(True)
        self.verticalLayout = QVBoxLayout(WingtraDataDialog)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.descriptionLabel = QLabel(WingtraDataDialog)
        self.descriptionLabel.setObjectName(u"descriptionLabel")
        self.descriptionLabel.setWordWrap(True)

        self.verticalLayout.addWidget(self.descriptionLabel)

        self.summaryGroupBox = QGroupBox(WingtraDataDialog)
        self.summaryGroupBox.setObjectName(u"summaryGroupBox")
        self.summaryFormLayout = QFormLayout(self.summaryGroupBox)
        self.summaryFormLayout.setObjectName(u"summaryFormLayout")
        self.filesLabel = QLabel(self.summaryGroupBox)
        self.filesLabel.setObjectName(u"filesLabel")

        self.summaryFormLayout.setWidget(0, QFormLayout.ItemRole.LabelRole, self.filesLabel)

        self.filesValueLabel = QLabel(self.summaryGroupBox)
        self.filesValueLabel.setObjectName(u"filesValueLabel")
        self.filesValueLabel.setWordWrap(True)
        self.filesValueLabel.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.summaryFormLayout.setWidget(0, QFormLayout.ItemRole.FieldRole, self.filesValueLabel)

        self.matchedLabel = QLabel(self.summaryGroupBox)
        self.matchedLabel.setObjectName(u"matchedLabel")

        self.summaryFormLayout.setWidget(1, QFormLayout.ItemRole.LabelRole, self.matchedLabel)

        self.matchedValueLabel = QLabel(self.summaryGroupBox)
        self.matchedValueLabel.setObjectName(u"matchedValueLabel")

        self.summaryFormLayout.setWidget(1, QFormLayout.ItemRole.FieldRole, self.matchedValueLabel)

        self.sourceOnlyLabel = QLabel(self.summaryGroupBox)
        self.sourceOnlyLabel.setObjectName(u"sourceOnlyLabel")

        self.summaryFormLayout.setWidget(2, QFormLayout.ItemRole.LabelRole, self.sourceOnlyLabel)

        self.sourceOnlyValueLabel = QLabel(self.summaryGroupBox)
        self.sourceOnlyValueLabel.setObjectName(u"sourceOnlyValueLabel")

        self.summaryFormLayout.setWidget(2, QFormLayout.ItemRole.FieldRole, self.sourceOnlyValueLabel)

        self.unmatchedImagesLabel = QLabel(self.summaryGroupBox)
        self.unmatchedImagesLabel.setObjectName(u"unmatchedImagesLabel")

        self.summaryFormLayout.setWidget(3, QFormLayout.ItemRole.LabelRole, self.unmatchedImagesLabel)

        self.unmatchedImagesValueLabel = QLabel(self.summaryGroupBox)
        self.unmatchedImagesValueLabel.setObjectName(u"unmatchedImagesValueLabel")

        self.summaryFormLayout.setWidget(3, QFormLayout.ItemRole.FieldRole, self.unmatchedImagesValueLabel)

        self.unmatchedCsvLabel = QLabel(self.summaryGroupBox)
        self.unmatchedCsvLabel.setObjectName(u"unmatchedCsvLabel")

        self.summaryFormLayout.setWidget(4, QFormLayout.ItemRole.LabelRole, self.unmatchedCsvLabel)

        self.unmatchedCsvValueLabel = QLabel(self.summaryGroupBox)
        self.unmatchedCsvValueLabel.setObjectName(u"unmatchedCsvValueLabel")

        self.summaryFormLayout.setWidget(4, QFormLayout.ItemRole.FieldRole, self.unmatchedCsvValueLabel)

        self.ambiguousLabel = QLabel(self.summaryGroupBox)
        self.ambiguousLabel.setObjectName(u"ambiguousLabel")

        self.summaryFormLayout.setWidget(5, QFormLayout.ItemRole.LabelRole, self.ambiguousLabel)

        self.ambiguousValueLabel = QLabel(self.summaryGroupBox)
        self.ambiguousValueLabel.setObjectName(u"ambiguousValueLabel")

        self.summaryFormLayout.setWidget(5, QFormLayout.ItemRole.FieldRole, self.ambiguousValueLabel)

        self.skippedLabel = QLabel(self.summaryGroupBox)
        self.skippedLabel.setObjectName(u"skippedLabel")

        self.summaryFormLayout.setWidget(6, QFormLayout.ItemRole.LabelRole, self.skippedLabel)

        self.skippedValueLabel = QLabel(self.summaryGroupBox)
        self.skippedValueLabel.setObjectName(u"skippedValueLabel")

        self.summaryFormLayout.setWidget(6, QFormLayout.ItemRole.FieldRole, self.skippedValueLabel)

        self.replacedLabel = QLabel(self.summaryGroupBox)
        self.replacedLabel.setObjectName(u"replacedLabel")

        self.summaryFormLayout.setWidget(7, QFormLayout.ItemRole.LabelRole, self.replacedLabel)

        self.replacedValueLabel = QLabel(self.summaryGroupBox)
        self.replacedValueLabel.setObjectName(u"replacedValueLabel")
        self.replacedValueLabel.setWordWrap(True)

        self.summaryFormLayout.setWidget(7, QFormLayout.ItemRole.FieldRole, self.replacedValueLabel)


        self.verticalLayout.addWidget(self.summaryGroupBox)

        self.skippedDetailsEdit = QPlainTextEdit(WingtraDataDialog)
        self.skippedDetailsEdit.setObjectName(u"skippedDetailsEdit")
        self.skippedDetailsEdit.setMaximumSize(QSize(16777215, 110))
        self.skippedDetailsEdit.setReadOnly(True)

        self.verticalLayout.addWidget(self.skippedDetailsEdit)

        self.altitudeGroupBox = QGroupBox(WingtraDataDialog)
        self.altitudeGroupBox.setObjectName(u"altitudeGroupBox")
        self.altitudeFormLayout = QFormLayout(self.altitudeGroupBox)
        self.altitudeFormLayout.setObjectName(u"altitudeFormLayout")
        self.aglLabel = QLabel(self.altitudeGroupBox)
        self.aglLabel.setObjectName(u"aglLabel")

        self.altitudeFormLayout.setWidget(0, QFormLayout.ItemRole.LabelRole, self.aglLabel)

        self.aglValueLabel = QLabel(self.altitudeGroupBox)
        self.aglValueLabel.setObjectName(u"aglValueLabel")

        self.altitudeFormLayout.setWidget(0, QFormLayout.ItemRole.FieldRole, self.aglValueLabel)

        self.aglRangeLabel = QLabel(self.altitudeGroupBox)
        self.aglRangeLabel.setObjectName(u"aglRangeLabel")

        self.altitudeFormLayout.setWidget(1, QFormLayout.ItemRole.LabelRole, self.aglRangeLabel)

        self.aglRangeValueLabel = QLabel(self.altitudeGroupBox)
        self.aglRangeValueLabel.setObjectName(u"aglRangeValueLabel")

        self.altitudeFormLayout.setWidget(1, QFormLayout.ItemRole.FieldRole, self.aglRangeValueLabel)

        self.altitudeExplanationLabel = QLabel(self.altitudeGroupBox)
        self.altitudeExplanationLabel.setObjectName(u"altitudeExplanationLabel")
        self.altitudeExplanationLabel.setWordWrap(True)

        self.altitudeFormLayout.setWidget(2, QFormLayout.ItemRole.SpanningRole, self.altitudeExplanationLabel)

        self.altitudeIssuesLabel = QLabel(self.altitudeGroupBox)
        self.altitudeIssuesLabel.setObjectName(u"altitudeIssuesLabel")
        self.altitudeIssuesLabel.setWordWrap(True)

        self.altitudeFormLayout.setWidget(3, QFormLayout.ItemRole.SpanningRole, self.altitudeIssuesLabel)


        self.verticalLayout.addWidget(self.altitudeGroupBox)

        self.orientationGroupBox = QGroupBox(WingtraDataDialog)
        self.orientationGroupBox.setObjectName(u"orientationGroupBox")
        self.orientationLayout = QVBoxLayout(self.orientationGroupBox)
        self.orientationLayout.setObjectName(u"orientationLayout")
        self.orientationNoteLabel = QLabel(self.orientationGroupBox)
        self.orientationNoteLabel.setObjectName(u"orientationNoteLabel")
        self.orientationNoteLabel.setWordWrap(True)

        self.orientationLayout.addWidget(self.orientationNoteLabel)


        self.verticalLayout.addWidget(self.orientationGroupBox)

        self.verticalSpacer = QSpacerItem(20, 4, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.verticalLayout.addItem(self.verticalSpacer)

        self.buttonBox = QDialogButtonBox(WingtraDataDialog)
        self.buttonBox.setObjectName(u"buttonBox")
        self.buttonBox.setOrientation(Qt.Orientation.Horizontal)
        self.buttonBox.setStandardButtons(QDialogButtonBox.StandardButton.Cancel|QDialogButtonBox.StandardButton.Ok)

        self.verticalLayout.addWidget(self.buttonBox)


        self.retranslateUi(WingtraDataDialog)
        self.buttonBox.accepted.connect(WingtraDataDialog.accept)
        self.buttonBox.rejected.connect(WingtraDataDialog.reject)

        QMetaObject.connectSlotsByName(WingtraDataDialog)
    # setupUi

    def retranslateUi(self, WingtraDataDialog):
        WingtraDataDialog.setWindowTitle(QCoreApplication.translate("WingtraDataDialog", u"Wingtra Geotags", None))
        self.descriptionLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"Review what the geotags matched before applying them to these results.", None))
        self.summaryGroupBox.setTitle(QCoreApplication.translate("WingtraDataDialog", u"Import Summary", None))
        self.filesLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"Geotags files:", None))
        self.matchedLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"Result images matched:", None))
#if QT_CONFIG(tooltip)
        self.sourceOnlyLabel.setToolTip(QCoreApplication.translate("WingtraDataDialog", u"Frames of the flight that produced no AOI. They get the geotags too, for coverage and POD.", None))
#endif // QT_CONFIG(tooltip)
        self.sourceOnlyLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"Other flight images matched:", None))
        self.unmatchedImagesLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"Result images without a CSV row:", None))
        self.unmatchedCsvLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"CSV rows without a matching image:", None))
#if QT_CONFIG(tooltip)
        self.ambiguousLabel.setToolTip(QCoreApplication.translate("WingtraDataDialog", u"Images in different folders share this file name and nothing says which one the row belongs to. These rows are not applied.", None))
#endif // QT_CONFIG(tooltip)
        self.ambiguousLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"Rows naming more than one image:", None))
        self.skippedLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"Rows skipped:", None))
#if QT_CONFIG(tooltip)
        self.replacedLabel.setToolTip(QCoreApplication.translate("WingtraDataDialog", u"Geotags already loaded for the same images, which these replace.", None))
#endif // QT_CONFIG(tooltip)
        self.replacedLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"Replaces:", None))
#if QT_CONFIG(tooltip)
        self.skippedDetailsEdit.setToolTip(QCoreApplication.translate("WingtraDataDialog", u"Rows that could not be used. The rest of the file is applied.", None))
#endif // QT_CONFIG(tooltip)
        self.altitudeGroupBox.setTitle(QCoreApplication.translate("WingtraDataDialog", u"Altitude & GSD", None))
        self.aglLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"AGL from terrain:", None))
        self.aglRangeLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"AGL range:", None))
        self.altitudeExplanationLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"Per-image AGL is the CSV altitude (a WGS84 ellipsoidal height) less the geoid undulation and the terrain elevation beneath each photo. GSD follows from it and the camera's sensor size and focal length. A custom altitude (Shift+O) overrides it.", None))
        self.orientationGroupBox.setTitle(QCoreApplication.translate("WingtraDataDialog", u"Orientation", None))
        self.orientationNoteLabel.setText(QCoreApplication.translate("WingtraDataDialog", u"Each image's heading, pitch and roll come from the CSV's omega/phi/kappa and are used for image rotation, footprints and AOI positions.", None))
    # retranslateUi

