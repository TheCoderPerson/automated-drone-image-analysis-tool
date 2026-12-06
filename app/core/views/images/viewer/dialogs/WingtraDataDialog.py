"""
WingtraDataDialog - what a Wingtra geotags load matched, before it is applied.

Shown when the operator loads geotags by hand (Shift+W): the files, how many
results and other flight frames they matched, what was skipped and why, and
the AGL range in the operator's distance unit.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox

from core.services.image.WingtraDataService import (
    AGL_CANCELLED, AGL_IMPLAUSIBLE, AGL_NO_GEOID, AGL_NO_TERRAIN, AGL_TERRAIN_DISABLED,
    METERS_TO_FEET, GeotagLoadReport, summarize_errors,
)
from core.views.images.viewer.ui.WingtraDataDialog_ui import Ui_WingtraDataDialog
from helpers.TranslationMixin import TranslationMixin


class WingtraDataDialog(TranslationMixin, QDialog, Ui_WingtraDataDialog):
    """Summary of a geotags load, with Apply / Cancel."""

    def __init__(self, parent, report: GeotagLoadReport, distance_unit: str = 'ft'):
        """
        Args:
            parent: Parent widget.
            report: What the load matched (``WingtraDataService.build_load_report``).
            distance_unit: 'ft' or 'm', for the AGL range.
        """
        super().__init__(parent)
        self.setupUi(self)
        self._apply_translations()
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.distance_unit = 'm' if distance_unit == 'm' else 'ft'
        self.report = report
        self.buttonBox.button(QDialogButtonBox.Ok).setText(self.tr("Apply Geotags"))
        self.buttonBox.button(QDialogButtonBox.Cancel).setText(self.tr("Cancel"))
        self._populate()

    def _populate(self):
        report = self.report
        self.filesValueLabel.setText("\n".join(report.files))
        self.matchedValueLabel.setText(self.tr("{matched} of {total}").format(
            matched=report.matched_results, total=report.result_count))
        self.sourceOnlyValueLabel.setText(str(report.matched_source_only))
        self.unmatchedImagesValueLabel.setText(str(report.unmatched_results))
        self.unmatchedCsvValueLabel.setText(str(report.unmatched_csv))
        self.ambiguousValueLabel.setText(str(report.ambiguous))
        self.skippedValueLabel.setText(str(len(report.errors)))
        self.replacedValueLabel.setText("\n".join(report.replaced_files))

        self._show_row(self.summaryFormLayout, self.sourceOnlyLabel, report.matched_source_only > 0)
        self._show_row(self.summaryFormLayout, self.ambiguousLabel, report.ambiguous > 0)
        self._show_row(self.summaryFormLayout, self.skippedLabel, bool(report.errors))
        self._show_row(self.summaryFormLayout, self.replacedLabel, bool(report.replaced_files))
        self.skippedDetailsEdit.setPlainText(summarize_errors(report.errors))
        self.skippedDetailsEdit.setVisible(bool(report.errors))

        agl = report.agl
        total = agl.computed + agl.missing
        self.aglValueLabel.setText(self.tr("{computed} of {total} images").format(
            computed=agl.computed, total=total))
        has_range = agl.min_m is not None and agl.max_m is not None
        if has_range:
            self.aglRangeValueLabel.setText(self.tr("{low} to {high} {unit}").format(
                low=self._distance(agl.min_m), high=self._distance(agl.max_m),
                unit=self.distance_unit))
        self._show_row(self.altitudeFormLayout, self.aglRangeLabel, has_range)
        issues = self.issue_lines(agl.issues)
        self.altitudeIssuesLabel.setText("\n".join(issues))
        self.altitudeIssuesLabel.setVisible(bool(issues))

    def issue_lines(self, issues):
        """One sentence per reason some images got no AGL."""
        lines = []
        count = issues.get(AGL_TERRAIN_DISABLED, 0)
        if count:
            lines.append(self.tr(
                "Terrain elevation is turned off in Preferences, so no AGL was computed."))
        count = issues.get(AGL_NO_TERRAIN, 0)
        if count:
            lines.append(self.tr("{count} image(s): no terrain data at their position.").format(count=count))
        count = issues.get(AGL_NO_GEOID, 0)
        if count:
            lines.append(self.tr(
                "{count} image(s): the geoid model is unavailable (offline?). Without it the "
                "ellipsoidal CSV altitude cannot be compared with the terrain - the result "
                "would be wrong by tens of metres - so no AGL was computed.").format(count=count))
        count = issues.get(AGL_IMPLAUSIBLE, 0)
        if count:
            lines.append(self.tr(
                "{count} image(s): the computed AGL was implausible and was discarded. Check "
                "that the CSV altitudes are WGS84 ellipsoidal heights in metres.").format(count=count))
        count = issues.get(AGL_CANCELLED, 0)
        if count:
            lines.append(self.tr("{count} image(s): the terrain lookups were cancelled.").format(count=count))
        if lines:
            lines.append(self.tr(
                "Images without an AGL have no GSD or AOI positions until a custom altitude "
                "(Shift+O) is set."))
        return lines

    def _distance(self, meters):
        value = meters * METERS_TO_FEET if self.distance_unit == 'ft' else meters
        return f"{value:.0f}"

    @staticmethod
    def _show_row(form_layout, label, visible):
        form_layout.setRowVisible(label, visible)

    def showEvent(self, event):
        """Override showEvent to ensure dialog receives focus on macOS."""
        super().showEvent(event)
        self.activateWindow()
        self.raise_()
