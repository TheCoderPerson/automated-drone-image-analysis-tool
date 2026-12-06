"""Fetch the open image's elevation data off the UI thread.

The viewer's altitude and GSD readouts read the DEM cache-only: they run on
the UI thread at every image load, and a tile download there stalls
navigation for as long as the network takes. On a first visit to an area
they therefore show the reported (takeoff-relative) altitude. This
controller is the other half: it downloads what the readouts sampled and
missed on a worker thread, then says so, and the viewer recomputes them.

It adds only what a service must not - a thread, and the bookkeeping to
keep one request in flight. What to sample is
:meth:`ImageService.fetch_working_altitude_terrain`.

**Latest image wins.** Navigation can outrun the network. One download runs
at a time; a request made meanwhile replaces any request still waiting, so
holding the arrow key queues one image, not every image it passed.
"""

from PySide6.QtCore import QObject, QThread, Signal

from core.services.LoggerService import LoggerService


class _TerrainPrefetchWorker(QThread):
    """Downloads one image's elevation data on its own thread."""

    fetched = Signal(str)

    def __init__(self, path, exif_data, xmp_data, logger, parent=None):
        super().__init__(parent)
        self._path = path
        self._exif_data = exif_data
        self._xmp_data = xmp_data
        self._logger = logger

    def run(self):
        terrain = None
        try:
            from core.services.image.ImageService import ImageService
            from core.services.terrain import TerrainService
            # Built here so it lives on this thread, and without the geoid:
            # PROJ state is thread-affine and only the DEM is needed.
            terrain = TerrainService(enable_geoid=False)
            # A fresh instance: the viewer's own one caches results on the
            # UI thread. The metadata it already read is reused, not re-read.
            service = ImageService(self._path, exif_data=self._exif_data,
                                   xmp_data=self._xmp_data, defer_load=True)
            if service.fetch_working_altitude_terrain(terrain):
                self.fetched.emit(self._path)
        except Exception as e:  # noqa: BLE001 - an enhancement must never fail the viewer
            self._logger.warning(f"Terrain prefetch failed for {self._path}: {e}")
        finally:
            if terrain is not None:
                terrain.close()


class TerrainPrefetchController(QObject):
    """Keeps at most one prefetch running and one waiting."""

    #: The image path whose elevation data has just been downloaded.
    terrain_fetched = Signal(str)

    def __init__(self, parent=None, logger=None):
        super().__init__(parent)
        self.logger = logger or LoggerService()
        self._worker = None
        self._pending = None

    def request(self, image_service):
        """Download the elevation data ``image_service``'s readouts need.

        Args:
            image_service: The ImageService of the image now on screen.
        """
        self._pending = (image_service.path, image_service.exif_data,
                         image_service.xmp_data)
        if self._worker is None:
            self._start_pending()

    def is_busy(self):
        """Whether a download is running or waiting."""
        return self._worker is not None or self._pending is not None

    def stop(self):
        """Drop the waiting request and wait for the running one to end.

        For the owner's close: Qt aborts the process if it deletes a running
        thread with its parent. The wait is bounded by one image's tiles.
        """
        self._pending = None
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.wait()

    def _start_pending(self):
        path, exif_data, xmp_data = self._pending
        self._pending = None
        worker = _TerrainPrefetchWorker(path, exif_data, xmp_data, self.logger, parent=self)
        worker.fetched.connect(self.terrain_fetched)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start()

    def _on_finished(self):
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.deleteLater()
        if self._pending is not None:
            self._start_pending()
