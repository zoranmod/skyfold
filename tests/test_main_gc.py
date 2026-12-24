"""Garbage is collected in the main thread only: a window freed by a sync thread was deleted twice."""
from __future__ import annotations

import gc
import threading

import pytest

from skyfold import main_gc
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


@pytest.fixture
def limits():
    was, on = gc.get_threshold(), gc.isenabled()
    yield
    gc.set_threshold(*was)
    (gc.enable if on else gc.disable)()


class _Loop:
    def __init__(self, freed: list) -> None:
        self.me, self.freed = self, freed

    def __del__(self) -> None:
        self.freed.append(threading.current_thread())


def test_a_worker_never_collects_and_the_timer_does(qapp, limits):  # noqa: F811
    from PySide6.QtCore import QEventLoop, QObject, QTimer

    owner, freed = QObject(), []
    gc.enable()
    timer = main_gc.keep_in_main_thread(owner)
    timer.setInterval(5)
    timer.stop()
    gc.collect()
    gc.set_threshold(50, 10, 10)
    _Loop(freed)
    worker = threading.Thread(target=lambda: [[] for _ in range(5000)])
    worker.start()
    worker.join()
    assert not gc.isenabled() and not freed
    timer.start()
    loop = QEventLoop()
    QTimer.singleShot(200, loop.quit)
    keep = [[] for _ in range(100)]
    loop.exec()
    timer.stop()
    assert keep and freed == [threading.main_thread()]


def test_nothing_is_collected_before_it_is_due(limits):
    gc.disable()
    gc.collect()
    gc.set_threshold(100_000, 10, 10)
    assert main_gc.collect_if_due() is None
    gc.set_threshold(1, 10, 10)
    keep = [[] for _ in range(50)]
    assert keep and main_gc.collect_if_due() == 0


def test_the_app_starts_with_it():
    import inspect

    from skyfold import app

    assert "keep_in_main_thread(app)" in inspect.getsource(app.main)
