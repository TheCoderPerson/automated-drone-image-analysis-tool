"""Shared fixtures for viewer controller tests."""

import pytest

from core.controllers.images.viewer.Viewer import Viewer


@pytest.fixture
def wire_pending_zoom():
    """Bind the Viewer's real pending-zoom semantics onto a test parent.

    One shared home so every suite pins the same contract: if the Viewer's
    slot semantics change, exactly one helper has to follow.

    Returns a wiring function:
        wire(parent, loaded_idx=None)

    where ``parent`` is the stand-in viewer parent (MagicMock or QObject)
    and ``loaded_idx`` selects the simulated load behavior:
      - an int: parent._load_image consumes the pending request for that
        image index the way the real ImageLoadController pipeline does
        (its final step), invoking the zoom callable on a match;
      - None: parent._load_image returns early without consuming, the
        failed/early-returning-load case.
    """
    def wire(parent, loaded_idx=None):
        parent._pending_view_zoom = None
        # The bound Viewer methods log; bare stand-ins (QObject) need one.
        if not hasattr(parent, 'logger'):
            from unittest.mock import MagicMock
            parent.logger = MagicMock()
        parent.load_image_with_zoom = (
            lambda idx, cb: Viewer.load_image_with_zoom(parent, idx, cb))
        parent.take_pending_view_zoom = (
            lambda idx: Viewer.take_pending_view_zoom(parent, idx))

        def _load_image():
            if loaded_idx is not None:
                apply_zoom = parent.take_pending_view_zoom(loaded_idx)
                if apply_zoom is not None:
                    apply_zoom()

        parent._load_image = _load_image
        return parent

    return wire


# --------------------------------------------------------------------------- #
#  Stand-in viewer for the AOI sort paths                                     #
# --------------------------------------------------------------------------- #

@pytest.fixture
def sort_viewer(qtbot):
    """Factory for a stand-in Viewer wired to the REAL sort machinery.

    Real: AOIController, AOIUIComponent, GalleryController, AOIGalleryModel,
    GalleryUIComponent, the sort QComboBox, the AOI QListWidget and the
    Viewer's own gallery loading-overlay methods. Only the surrounding window
    is a stub, and the gallery's background thumbnail loader is patched out
    so no thread or image file is involved.

    Usage:
        viewer = sort_viewer(images, is_thermal=False, options=None, gallery=False)
    """
    import numpy as np
    from unittest.mock import MagicMock, patch
    from PySide6.QtWidgets import QComboBox, QFrame, QLabel, QListWidget, QVBoxLayout, QWidget

    from core.controllers.images.viewer.aoi.AOIController import AOIController
    from core.controllers.images.viewer.gallery.GalleryController import GalleryController

    class SortStubViewer(QWidget):
        # Borrow the real overlay implementation so overlay behaviour is genuine.
        _create_gallery_loading_overlay = Viewer._create_gallery_loading_overlay
        show_gallery_loading_overlay = Viewer.show_gallery_loading_overlay
        hide_gallery_loading_overlay = Viewer.hide_gallery_loading_overlay
        _update_gallery_overlay_position = Viewer._update_gallery_overlay_position
        crop_image = Viewer.crop_image

        def __init__(self, images, is_thermal, options, gallery):
            super().__init__()
            self.resize(1200, 800)
            self.logger = MagicMock()
            layout = QVBoxLayout(self)
            self.aoiFrame = QFrame(self)
            layout.addWidget(self.aoiFrame)
            frame_layout = QVBoxLayout(self.aoiFrame)
            self.areaCountLabel = QLabel(self.aoiFrame)
            self.aoiSortComboBox = QComboBox(self.aoiFrame)
            self.aoiListWidget = QListWidget(self.aoiFrame)
            for widget in (self.areaCountLabel, self.aoiSortComboBox, self.aoiListWidget):
                frame_layout.addWidget(widget)

            self.images = images
            self.current_image = 0
            self.is_thermal = is_thermal
            self.temperature_unit = "C"
            self.gallery_mode = False
            self.gallery_widget = None
            self.gallery_loading_overlay = None
            self.settings = {"identifier_color": (255, 0, 255), "thermal": str(is_thermal),
                             "options": options or {}}
            self.current_image_array = np.zeros((400, 400, 3), dtype=np.uint8)
            # The real viewer always has the current image decoded; mirror that
            # so nothing tries to open the (nonexistent) image paths.
            self.current_image_service = MagicMock()
            self.current_image_service.img_array = self.current_image_array
            self.main_image = MagicMock()
            self.gps_map_controller = MagicMock()
            self.gps_map_controller.map_dialog = None
            self.status_controller = MagicMock()
            self.xml_path = None
            self.alternative_cache_dir = None

            self.aoi_controller = AOIController(self)
            self.gallery_controller = GalleryController(self)
            self.aoi_controller.initialize_from_xml(self.images)
            self.aoi_controller.refresh_sort_combo()
            # The wiring in Viewer._setupViewer.
            self.aoiSortComboBox.activated.connect(self.aoi_controller.on_sort_combo_changed)

            if gallery:
                self.gallery_widget = self.gallery_controller.create_gallery_widget(self.aoiFrame)
                self.gallery_widget.setGeometry(0, 60, 900, 600)
                self.gallery_mode = True

        # -- what the real window does around the controllers ---------------
        def _load_image(self):
            """The AOI-list part of ImageLoadController.load_image()."""
            self.aoi_controller.reset_selection_if_image_changed()
            image = self.images[self.current_image]
            self.aoi_controller.load_areas_of_interest(self.current_image_array, image["areas_of_interest"])

        def go_to_image(self, index):
            self.current_image = index
            self._load_image()

        # -- test helpers -----------------------------------------------------
        def combo_index(self, method):
            combo = self.aoiSortComboBox
            for i in range(combo.count()):
                if combo.itemData(i) == method:
                    return i
            raise KeyError(method)

        def choose_sort(self, method):
            """Pick a dropdown entry the way a click in the popup does."""
            index = self.combo_index(method)
            self.aoiSortComboBox.setCurrentIndex(index)
            self.aoiSortComboBox.activated.emit(index)

        def list_order(self):
            """Original AOI indices in the order the single-image list shows them."""
            return [container.property("aoi_index")
                    for container in self.aoi_controller.ui_component.aoi_containers]

        def gallery_order(self):
            return [(image_idx, aoi_idx) for image_idx, aoi_idx, _ in self.gallery_controller.model.aoi_items]

    created = []

    def make(images, is_thermal=False, options=None, gallery=False):
        with patch("core.controllers.images.viewer.gallery.AOIGalleryModel.ThumbnailLoader"):
            viewer = SortStubViewer(images, is_thermal, options, gallery)
        qtbot.addWidget(viewer)
        viewer.show()
        if gallery:
            viewer.gallery_widget.show()
        created.append(viewer)
        return viewer

    yield make

    for viewer in created:
        # The patched ThumbnailLoader mock holds the model's bound-method
        # slots; break the cycle so the model is freed while Qt is alive.
        viewer.aoi_controller.ui_component.batch_timer.stop()
        viewer.gallery_controller.model._batch_queue_timer.stop()
        viewer.gallery_controller.model.thumbnail_loader = None
        viewer.gallery_controller.model.viewer = None
