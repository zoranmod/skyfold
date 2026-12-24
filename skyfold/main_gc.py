"""Python's garbage collection, in the main thread only.

Python collects in whichever thread happens to allocate, so also in a sync thread. A closed window
freed there can't be deleted by that thread: PySide puts it on a list for the main thread. If Qt
deletes the same widget with its parent in the meantime, the list deletes it a second time and the
whole process ends ("pure virtual call"). Collected in the main thread, a widget is deleted at once
and only once."""
from __future__ import annotations

import gc

from PySide6.QtCore import QObject, QTimer

CHECK_MS = 1000


def collect_if_due() -> int | None:
    """One collection when Python would have made one; the generation collected, or None."""
    counts, limits = gc.get_count(), gc.get_threshold()
    due = None
    for generation in range(3):
        if not limits[generation] or counts[generation] <= limits[generation]:
            break
        due = generation
    if due is not None:
        gc.collect(due)
    return due


def keep_in_main_thread(owner: QObject) -> QTimer:
    """From now on garbage is collected by a timer of owner, which lives in the main thread."""
    gc.disable()
    timer = QTimer(owner)
    timer.setInterval(CHECK_MS)
    timer.timeout.connect(collect_if_due)
    timer.start()
    return timer
