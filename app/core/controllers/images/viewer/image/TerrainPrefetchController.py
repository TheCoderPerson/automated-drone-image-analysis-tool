"""Fetch the open image's elevation data off the UI thread.

The viewer's altitude and GSD readouts read the DEM cache-only: they run on
the UI thread at every image load, and a tile download there stalls
navigation for as long as the network takes. On a first visit to an area
they therefore show the reported (takeoff-relative) altitude. This
controller is the other half: it downloads what the readouts sampled and
missed on a worker thread, then says so, and the viewer recomputes them.

It adds only what a service must not - a thread, and the bookkeeping to
keep one request in flight. What to sample is the services': the readouts'
points (:meth:`ImageService.fetch_working_altitude_terrain`), the evidence
their flight anchor is resolved from
(:func:`AltitudeAnchorService.fetch_anchor_terrain`) and, when the
GPS map is open, its footprint's (:func:`FootprintService.fetch_footprint_terrain`,
from the plan the map projected with, so the worker downloads exactly what
the map reads when it redraws).

**Latest image wins.** Navigation can outrun the network. One download runs
at a time; a request made meanwhile replaces any request still waiting, so
holding the arrow key queues one image, not every image it passed. Requests
for the image already waiting are merged into its download rather than
replacing it: the readouts and the map ask for the same image separately.
"""

from PySide6.QtCore import QObject, QThread, Signal

from core.services.LoggerService import LoggerService


def _pose_of(image_service):
    """The pose an ImageService was built with, to build the worker's with."""
    return {key: getattr(image_service, key, None)
            for key in ('calculated_bearing', 'calculated_pitch', 'calculated_roll')}


class _PrefetchJob:
    """What one download fetches for one image.

    Attributes:
        path: The image.
        metadata: (exif_data, xmp_data) when the readouts' points are wanted.
        footprint: The GPS map's FootprintPlan when its footprint is wanted.
        pose: The pose the readouts project with (``ImageService.pose_kwargs``
            - a recovered bearing, or a Wingtra geotag's heading, pitch and
            roll), so the points downloaded are the points they read.
    """

    __slots__ = ('path', 'metadata', 'footprint', 'pose')

    def __init__(self, path, metadata=None, footprint=None, pose=None):
        self.path = path
        self.metadata = metadata
        self.footprint = footprint
        self.pose = pose or {}


class _TerrainPrefetchWorker(QThread):
    """Downloads one image's elevation data on its own thread."""

    fetched = Signal(str)

    def __init__(self, job, logger, parent=None):
        super().__init__(parent)
        self._job = job
        self._logger = logger

    def run(self):
        job = self._job
        terrain = None
        fetched = False
        try:
            from core.services.terrain import TerrainService
            # Built here so it lives on this thread, and without the geoid:
            # PROJ state is thread-affine and only the DEM is needed.
            terrain = TerrainService(enable_geoid=False)
            # Each half on its own, so a failure in one leaves the other.
            if job.metadata is not None:
                fetched |= self._fetch_readouts(job, terrain)
                fetched |= self._fetch_anchor(job, terrain)
            if job.footprint is not None:
                fetched |= self._fetch_footprint(job, terrain)
            if fetched:
                self.fetched.emit(job.path)
        except Exception as e:  # noqa: BLE001 - an enhancement must never fail the viewer
            self._logger.warning(f"Terrain prefetch failed for {job.path}: {e}")
        finally:
            if terrain is not None:
                terrain.close()

    def _fetch_readouts(self, job, terrain):
        try:
            from core.services.image.ImageService import ImageService
            exif_data, xmp_data = job.metadata
            # A fresh instance: the viewer's own one caches results on the
            # UI thread. The metadata it already read is reused, not re-read.
            service = ImageService(job.path, exif_data=exif_data,
                                   xmp_data=xmp_data, defer_load=True, **job.pose)
            return bool(service.fetch_working_altitude_terrain(terrain))
        except Exception as e:  # noqa: BLE001 - see run()
            self._logger.warning(f"Terrain prefetch failed for {job.path}: {e}")
            return False

    def _fetch_anchor(self, job, terrain):
        try:
            from core.services.image.AltitudeAnchorService import fetch_anchor_terrain
            return bool(fetch_anchor_terrain(job.path, terrain))
        except Exception as e:  # noqa: BLE001 - see run()
            self._logger.warning(f"Terrain prefetch failed for the flight anchor of {job.path}: {e}")
            return False

    def _fetch_footprint(self, job, terrain):
        try:
            from core.services.image.FootprintService import fetch_footprint_terrain
            return bool(fetch_footprint_terrain(job.footprint, terrain))
        except Exception as e:  # noqa: BLE001 - see run()
            self._logger.warning(f"Terrain prefetch failed for the GPS map footprint of {job.path}: {e}")
            return False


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
        self._enqueue(image_service.path,
                      metadata=(image_service.exif_data, image_service.xmp_data),
                      pose=_pose_of(image_service))

    def request_footprint(self, plan):
        """Download the elevation data the GPS map's footprint read and missed.

        Args:
            plan: The FootprintService.FootprintPlan the map projected with.
        """
        self._enqueue(plan.image_path, footprint=plan)

    def _enqueue(self, path, metadata=None, footprint=None, pose=None):
        pending = self._pending
        if pending is not None and pending.path == path:
            # The same image asked twice (the readouts and the map): one
            # download serves both.
            if metadata is not None:
                pending.metadata = metadata
                pending.pose = pose or {}
            if footprint is not None:
                pending.footprint = footprint
        else:
            self._pending = _PrefetchJob(path, metadata=metadata, footprint=footprint, pose=pose)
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
        job, self._pending = self._pending, None
        worker = _TerrainPrefetchWorker(job, self.logger, parent=self)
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
