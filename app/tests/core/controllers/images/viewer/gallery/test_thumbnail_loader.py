"""Tests for ThumbnailLoader queueing.

No worker threads run here: ThumbnailWorker and the thread pool are replaced,
the batch timer is stopped, and each test drives the queue by hand and plays
the worker's callback itself.
"""

import pytest
from unittest.mock import MagicMock, patch

from PySide6.QtGui import QIcon, QPixmap

LOADER_MODULE = "core.controllers.images.viewer.gallery.ThumbnailLoader"


class _Harness:
    def __init__(self, loader, worker_cls):
        self.loader = loader
        self.worker_cls = worker_cls
        self.ready = []
        loader.thumbnail_ready.connect(lambda image_idx, aoi_idx, icon: self.ready.append((image_idx, aoi_idx)))

    def queue(self, aoi_idx, high_priority=False, image_idx=0):
        self.loader.queue_thumbnail(image_idx, aoi_idx, "/data/img.jpg", {"center": (aoi_idx, 0)},
                                    high_priority=high_priority)
        self.loader.batch_timer.stop()  # batches are run by the test

    def run_batch(self):
        self.loader._process_batch()

    def started(self):
        """Keys handed to a worker, in order."""
        return [self._key_of(call) for call in self.worker_cls.call_args_list]

    def finish(self, aoi_idx, icon, image_idx=0, which=-1):
        """Play the callback of the worker started for this key."""
        calls = [call for call in self.worker_cls.call_args_list if self._key_of(call) == (image_idx, aoi_idx)]
        calls[which].kwargs["callback"]("cache-key", icon)

    @staticmethod
    def _key_of(call):
        # ThumbnailWorker(cache_service, image_path, aoi_data, callback=...)
        return (0, call.args[2]["center"][0])


@pytest.fixture
def harness(app):
    with patch(f"{LOADER_MODULE}.ThumbnailWorker") as worker_cls, \
            patch(f"{LOADER_MODULE}.ThumbnailCacheService"):
        from core.controllers.images.viewer.gallery.ThumbnailLoader import ThumbnailLoader
        loader = ThumbnailLoader()
        loader.thread_pool = MagicMock()
        loader.cache_service.is_cached.return_value = False
        yield _Harness(loader, worker_cls)
        loader.batch_timer.stop()


def _icon():
    pixmap = QPixmap(4, 4)
    pixmap.fill()
    return QIcon(pixmap)


def test_background_items_are_started_in_queue_order(harness):
    for aoi_idx in range(3):
        harness.queue(aoi_idx)

    harness.run_batch()

    assert harness.started() == [(0, 0), (0, 1), (0, 2)]


def test_visible_request_moves_a_queued_item_to_the_front(harness):
    # Everything is queued in the background first (as the model does when
    # the gallery fills); then the view asks for what is actually on screen.
    for aoi_idx in range(30):
        harness.queue(aoi_idx)

    harness.queue(25, high_priority=True)
    harness.run_batch()

    assert harness.started()[0] == (0, 25)
    assert harness.started().count((0, 25)) == 1


def test_repeated_background_request_does_not_queue_twice(harness):
    harness.queue(1)
    harness.queue(1)

    harness.run_batch()

    assert harness.started() == [(0, 1)]


def test_item_already_being_generated_is_not_started_again(harness):
    harness.queue(1)
    harness.run_batch()

    harness.queue(1, high_priority=True)
    harness.run_batch()

    assert harness.started() == [(0, 1)]


def test_finished_thumbnail_is_announced_and_can_be_requested_again(harness):
    harness.queue(1)
    harness.run_batch()

    harness.finish(1, _icon())

    assert harness.ready == [(0, 1)]
    assert (0, 1) not in harness.loader.loading_set
    assert (0, 1) not in harness.loader._started


def test_failed_generation_frees_the_item(harness):
    # The worker reports failure with icon None. The item used to stay marked
    # as loading forever, so its tile never got another chance.
    harness.queue(1)
    harness.run_batch()

    harness.finish(1, None)

    assert harness.ready == []
    assert harness.loader.loading_set == set()
    harness.queue(1, high_priority=True)
    harness.run_batch()
    assert harness.started() == [(0, 1), (0, 1)]


def test_result_from_before_a_clear_is_dropped(harness):
    # Position (0, 1) named one AOI when the worker started; after the AOI
    # list changed it names another. The late result must not be filed there.
    harness.queue(1)
    harness.run_batch()

    harness.loader.clear_queue()
    harness.finish(1, _icon())

    assert harness.ready == []


def test_clear_lets_the_same_position_load_again(harness):
    harness.queue(1)
    harness.run_batch()
    harness.loader.clear_queue()

    harness.queue(1)
    harness.run_batch()
    harness.finish(1, _icon(), which=0)   # stale worker: ignored
    assert harness.ready == []
    assert (0, 1) in harness.loader.loading_set

    harness.finish(1, _icon(), which=1)   # current worker: delivered
    assert harness.ready == [(0, 1)]
    assert harness.loader.loading_set == set()


def test_clear_empties_both_queues(harness):
    harness.queue(1)
    harness.queue(2, high_priority=True)

    harness.loader.clear_queue()
    harness.run_batch()

    assert harness.started() == []


def test_cached_thumbnail_is_delivered_without_queueing(harness):
    harness.loader.cache_service.is_cached.return_value = True
    harness.loader.cache_service.get_thumbnail.return_value = _icon()

    harness.queue(4)

    assert harness.ready == [(0, 4)]
    assert harness.loader.loading_set == set()
