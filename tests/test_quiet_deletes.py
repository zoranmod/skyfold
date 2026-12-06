"""Changes on the PC are sent once the folder has been quiet for 15 seconds, all together: deleting
photos one by one gives one sync and one notification, not one each. A folder that never stops
changing is still synced, at the latest 2 minutes after the first change. No account, no network."""
from __future__ import annotations

import threading

import pytest
from PySide6.QtCore import QObject, QThread, Signal

from skyfold import worker
from tests.test_review27_codex_ui_probes import qapp  # noqa: F401


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def quiet(qapp, monkeypatch):  # noqa: F811
    clock = Clock()
    monkeypatch.setattr(worker.time, "monotonic", clock)
    fired = []
    parent = QObject()
    q = worker._QuietTimer(parent, lambda: fired.append(clock.now))
    yield q, clock, fired
    q.stop()
    parent.deleteLater()


def test_it_waits_fifteen_quiet_seconds(quiet):
    q, _, fired = quiet
    q.start()
    assert q.isActive() and q.timer.interval() == 15_000
    assert not fired


def test_every_new_change_starts_the_wait_again(quiet):
    q, clock, fired = quiet
    for _ in range(5):  # five photos deleted, 10 s apart
        q.start()
        clock.now += 10
    assert q.timer.interval() == 15_000 and not fired


def test_a_folder_that_keeps_changing_waits_two_minutes_at_most(quiet):
    q, clock, fired = quiet
    q.start()
    clock.now += 110
    q.start()
    assert q.timer.interval() == 10_000  # 120 s after the first change, not 125
    clock.now += 20
    q.start()
    assert q.timer.interval() == 0


def test_after_firing_the_next_change_waits_the_full_time_again(quiet):
    q, clock, fired = quiet
    q.start()
    clock.now += 115
    q.timer.stop()
    q._fire()
    assert fired == [1115.0]
    clock.now += 5
    q.start()
    assert q.timer.interval() == 15_000


def test_many_changes_fire_once(qapp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(worker, "QUIET_SECONDS", 0.05)
    fired = []
    parent = QObject()
    q = worker._QuietTimer(parent, lambda: fired.append(1))
    for _ in range(10):
        q.start()
    deadline = worker.time.monotonic() + 3
    while not fired and worker.time.monotonic() < deadline:
        qapp.processEvents()
    for _ in range(20):
        qapp.processEvents()
    assert fired == [1]
    parent.deleteLater()


def test_a_change_seen_on_watchdogs_thread_reaches_the_timer_on_the_workers_thread(qapp, monkeypatch):  # noqa: F811
    """The folder watcher raises the signal from its own thread; the timer must start on the worker's."""
    monkeypatch.setattr(worker, "QUIET_SECONDS", 0.05)

    class Owner(QObject):
        changed = Signal()

    thread = QThread()
    owner = Owner()
    fired_on = []
    q = worker._QuietTimer(owner, lambda: fired_on.append(threading.current_thread()))
    owner.moveToThread(thread)  # (its children, the quiet timer too, move with it, as the worker's do)
    owner.changed.connect(q.start)
    thread.start()
    try:
        t = threading.Thread(target=lambda: [owner.changed.emit() for _ in range(5)])
        t.start()
        t.join()
        deadline = worker.time.monotonic() + 3
        while not fired_on and worker.time.monotonic() < deadline:
            qapp.processEvents()
            QThread.msleep(10)
        QThread.msleep(150)
        assert len(fired_on) == 1
        assert fired_on[0] is not threading.main_thread() and fired_on[0] is not t
    finally:
        thread.quit()
        thread.wait(3000)


def test_the_worker_uses_it_for_photos_and_drive():
    import inspect

    src = inspect.getsource(worker.SyncWorker.start)
    assert "_QuietTimer(self, lambda: self.sync_now(False))" in src
    assert "_QuietTimer(self, self._drive_changed)" in src
