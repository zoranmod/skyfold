"""Background worker: owns the sync engines, timers and folder watchers; lives in its own QThread.

Two services run in the same cycle: Photos (cheap change feed, checked often) and iCloud Drive
(full tree walk, which Apple serves slowly, so it is checked less often and right away when
something changes in the Drive folder on this PC).
"""

from __future__ import annotations

import copy
import logging
import os
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot

from . import auth
from .config import STATE_DB, Settings
from .drive_engine import MARKER as DRIVE_MARKER
from .drive_engine import TMP_PREFIX as DRIVE_TMP
from .drive_engine import DriveSelection, DriveState, DriveSyncer, affected_file_count, ignored
from .drive_remote import ICloudDrive
from .notes_engine import ICloudNotes, NotesState, NotesSyncer
from . import extras
from .engine import MARKER, TMP_PREFIX, Callbacks, Cancelled, Pending, SyncError, Syncer, known_missing, now_iso
from .i18n import t
from .ui_text import count_text
from .safelog import brief, describe
from .remote import AuthRequired, ICloudRemote, RemoteUnavailable
from .state import State, account_key

BOOKMARKS_INTERVAL = 6 * 3600  # Safari bookmarks file: refreshed at most every 6 h (and on Sync now)
log = logging.getLogger(__name__)

DRIVE_FULL_INTERVAL = 60 * 60  # seconds between full Drive reads (a large Drive takes ~10 min to read)


def _new_pass() -> str:
    """An id for one sync pass: the activity it causes is shown together."""
    import uuid

    return uuid.uuid4().hex


class _Bridge(Callbacks):
    def __init__(self, worker: "SyncWorker", service: str = "app", area: str = "") -> None:
        self.w = worker
        self.owner = worker.settings.apple_id.strip().lower()
        self.source: Callable[[], DriveSyncer | None] | None = None
        self.service = service
        self.area = area or ("drive" if service == "drive" else "")  # which part of iCloud (the activity's label)
        self._last_progress = 0.0
        self._last_status = 0.0

    def _current(self) -> bool:
        return (self.owner == self.w.settings.apple_id.strip().lower()
                and (self.source is None or (self.w.drive is not None and self.source() is self.w.drive)))

    def status(self, text: str) -> None:
        if not self._current():
            return
        now = time.monotonic()
        if now - self._last_status >= 0.25:  # don't flood the UI thread
            self._last_status = now
            self.w._set_state("syncing", text, self.service)

    def progress(self, done: int, total: int, text: str) -> None:
        now = time.monotonic()
        # download progress arrives per 1 MB chunk; ~10 updates/s are plenty for a progress bar
        if now - self._last_progress >= 0.1 or done >= total:
            self._last_progress = now
            if self._current():
                self.w.progress.emit(done, total, text)

    def activity(self, kind: str, text: str, target: str = "", count: int = 1) -> None:
        if self._current():
            self.w.log(kind, text, target, self.area, count)


class _Watcher:
    """Watches one folder tree with watchdog and calls `hit(path, kind)` from watchdog's thread."""

    def __init__(self, root: str, hit: Callable[[str, str], None]) -> None:
        self.root = root
        self.observer: Any = None
        from watchdog.events import FileSystemEventHandler
        from watchdog.observers import Observer

        class Handler(FileSystemEventHandler):
            def on_any_event(self, event):  # noqa: N802
                if event.event_type in ("deleted", "moved", "created", "modified"):
                    hit(event.src_path, event.event_type)
                    if event.event_type == "moved" and getattr(event, "dest_path", None):
                        hit(event.dest_path, "created")

        self.observer = Observer()
        self.observer.schedule(Handler(), root, recursive=True)
        self.observer.daemon = True
        self.observer.start()

    def alive(self) -> bool:
        return self.observer is not None and self.observer.is_alive()

    def stop(self) -> None:
        if self.observer is not None:
            self.observer.stop()
            self.observer = None



QUIET_SECONDS = 15  # changes on the PC are sent once the folder has been quiet this long...
MAX_WAIT_SECONDS = 120  # ...or at the latest this long after the first of them


class _QuietTimer(QObject):
    """Waits until changes stop for QUIET_SECONDS, then fires once for all of them: deleting photos
    one by one makes one sync and one notification, not one each. Never waits past MAX_WAIT_SECONDS
    from the first change, so a folder that keeps changing is still synced. Lives on the worker
    thread: a QObject child of the worker, so a signal raised from watchdog's thread is queued to it."""

    def __init__(self, parent: QObject, fire: Callable[[], None]) -> None:
        super().__init__(parent)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._fire)
        self._fire_cb = fire
        self._first: float | None = None

    @Slot()
    def start(self) -> None:
        now = time.monotonic()
        if self._first is None or not self.timer.isActive():
            self._first = now
        left = MAX_WAIT_SECONDS - (now - self._first)
        self.timer.start(int(max(0.0, min(QUIET_SECONDS, left)) * 1000))

    def isActive(self) -> bool:  # noqa: N802 (as QTimer)
        return self.timer.isActive()

    def stop(self) -> None:
        self.timer.stop()
        self._first = None

    def _fire(self) -> None:
        self._first = None
        self._fire_cb()


def _apply_upload_buffer(settings) -> None:
    """Send buffer for upload connections: a size in MB, or 0 for Windows' own (automatic) tuning."""
    from . import drive_remote

    try:
        mb = int(getattr(settings, "upload_buffer_mb", 0))
    except (TypeError, ValueError):
        mb = 0
    drive_remote.SEND_BUFFER = max(0, min(mb, 64)) << 20


class SyncWorker(QObject):
    stateChanged = Signal(str, str)  # state, text  (idle|syncing|paused|error|auth|offline|setup)
    # the services an error shown belongs to (photos, notes, bookmarks, drive); [] = the whole app. Sent
    # right before stateChanged, so the panel marks only those rows (design review, finding 13)
    errorAreas = Signal(list)
    progress = Signal(object, object, str)  # done, total (may exceed 2^31), text
    # iso time, kind, text, file/folder it is about ("" = none), area (photos/drive/notes/bookmarks, "" = app),
    # the sync pass it happened in ("" = outside one)
    activity = Signal(str, str, str, str, str, str)
    statsChanged = Signal(dict)
    pendingChanged = Signal(object)
    notify = Signal(str, str)
    accountChanged = Signal(str)
    folderChoiceRequired = Signal(str)  # a portable copy reopened another account's database
    activityForgotten = Signal()  # the history was another Apple ID's: the panel drops what it shows
    historyCleared = Signal()  # Activity → Clear history is done: the window reads again
    favoritesSet = Signal(list, bool, list, str, int)  # ids, requested value, failed ids, reason, window
    _localChange = Signal()
    _driveChange = Signal()
    _drivePendingSeen = Signal(object, object, object)  # to_cloud, to_pc, originating Drive engine
    _authLost = Signal(object)  # the api that failed; raised from the Drive thread too

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings.copy()
        from .engine import THROTTLE

        THROTTLE.rate = max(0, int(self.settings.speed_limit_mb or 0)) * 1_000_000
        _apply_upload_buffer(self.settings)
        self.state: State | None = None
        self._open_failed = False
        self._history_failed = False
        self._settings_waiting: tuple[Settings, bool, bool] | None = None
        self.needs_folder_choice = False
        self.drive_state: DriveState | None = None
        self.api: Any = None
        self.syncer: Syncer | None = None
        self.drive: DriveSyncer | None = None
        self.notes: NotesSyncer | None = None
        self._bookmarks_last = 0.0  # when the Safari bookmarks file was last made (monotonic)
        self._bookmarks_snapshot: tuple[int, str] | None = None  # count and time of last successful read
        self._bookmarks_problem = ""
        self.notes_state: NotesState | None = None
        self.busy = False
        self._again: tuple[bool, bool] | None = None  # (full photos check, force drive)
        self._watchers: dict[str, _Watcher] = {}
        self._watchers_lock = threading.Lock()  # Quit can drain these from the UI thread
        self._pending: Pending | None = None
        self._drive_pending: Pending | None = None
        self._drive_last = 0.0
        self._storage: dict | None = None
        self._storage_at = 0.0
        self._avatar_at = 0.0  # when the account picture was last read (once a day)
        self._drive_changes: set[str] = set()  # PC paths changed since the last quick Drive pass
        self._drive_retry: set[str] = set()  # paths of a failed quick pass
        self._drive_lock = threading.Lock()
        self._last_state = ("idle", "")  # Photos / app-wide state (sign-in, setup, pause…)
        self._drive_ui = ("idle", "")  # state of the background Drive pass
        self._state_lock = threading.RLock()  # (a slot connected directly may set a state again)
        self._drive_thread: threading.Thread | None = None
        self._drive_deferred: set[str] = set()  # follow-ups waiting for the debounce timer
        self._drive_want_full = False
        self._drive_exiting = False  # the Drive thread has decided to end: a new request starts another
        self._stops = 0  # raised by every Stop (any thread)
        self._cycle_pass = ""  # the running Photos/Notes/bookmarks round's pass id (see log)
        self._drive_pass = ""  # the running Drive pass's id (on the Drive thread)
        self._round = 0  # the value of _stops when the running round began: a change means it was stopped
        self._again_at = 0  # the value of _stops when a follow-up round was asked for
        self._notes_more = False  # Notes stopped at its per-pass limit this round: more follow
        self._closing = False  # set first thing on Quit: nothing is started after that
        self._pause_now = False  # set by the UI thread the moment Pause is pressed
        self._last_silent_refresh = -1e9
        self._silent_refreshes: list[float] = []

    # lifecycle --------------------------------------------------------------
    @Slot()
    def start(self) -> None:
        if self._closing_now():
            return
        # Keep the poll and Sync now available even when the database is temporarily
        # locked. Retrying must not wire any timer or signal a second time.
        self.poll = QTimer(self)
        self.poll.timeout.connect(lambda: self.sync_now(False))
        self.debounce = _QuietTimer(self, lambda: self.sync_now(False))
        self._localChange.connect(self.debounce.start)
        self.drive_debounce = _QuietTimer(self, self._drive_changed)
        self._driveChange.connect(self.drive_debounce.start)
        self._authLost.connect(self._on_auth_lost, Qt.QueuedConnection)  # after the current cycle
        self._drivePendingSeen.connect(self._on_drive_pending, Qt.QueuedConnection)
        self._apply_timers()
        if self._open_storage():
            self.restore_session()

    def _storage_error(self, exc: Exception, service: str = "app", *, drive_problems: list[str] | None = None) -> None:
        # Bypass self.log: writing the error to the same database can fail again.
        log.error("Sync database unavailable (%s): %s", service, brief(exc))
        message = t("Can't access the sync database. Check free disk space and try Sync now.")
        if drive_problems is not None:
            drive_problems.append(message)  # _drive_passes publishes it after checking the session
        else:
            self._set_state("error", message, service)

    def _open_storage(self) -> bool:
        try:
            photos, drive, notes = State(STATE_DB), DriveState(STATE_DB), NotesState(STATE_DB)
            st = photos.stats()
            log.info("Sync database %s: %d photos, %d videos tracked; %d notes; %d Drive items",
                     STATE_DB, st["photos"], st["videos"], notes.count(), drive.stats()["files"])
            if self._closing_now():
                return False
            self.state, self.drive_state, self.notes_state = photos, drive, notes
            self._emit_stats()
            if self._history_is_this_accounts():
                for ts, kind, text, target, area, pass_id in reversed(self.state.recent_activity(40)):
                    self.activity.emit(ts, kind, text, target, area, pass_id)
        except (sqlite3.Error, OSError) as exc:
            self.state = self.drive_state = self.notes_state = None
            self._open_failed = True
            self._storage_error(exc)
            return False
        self._open_failed = False
        self._ensure_watchers()
        return True

    def _storage_ready(self) -> bool:
        if self._open_failed and not self._open_storage():
            return False
        if self._settings_waiting is not None:
            self._try_settings(*self._settings_waiting, retry=True)
        return self._settings_waiting is None

    def _storage_interrupted(self, exc: Exception) -> None:
        """An incomplete account or folder transition cannot use the old engines."""
        self._forget_account_views()
        self.api = self.syncer = self.notes = None
        self._storage_error(exc)

    @Slot()
    def shutdown(self) -> None:
        self._closing = True  # nothing is started any more
        self.cancel()
        self._stop_watchers()

    def _closing_now(self) -> bool:
        return bool(getattr(self, "_closing", False))

    def set_paused(self, paused: bool) -> None:
        """Thread-safe, called by the UI the moment Pause/Resume is pressed: the worker may be busy
        and only hears about the changed setting later."""
        self._pause_now = bool(paused)

    def _paused(self) -> bool:
        return bool(self.settings.paused or getattr(self, "_pause_now", False))

    def _halt(self) -> bool:
        """Between the services of a cycle: has Quit, Pause or Stop been asked for meanwhile?"""
        if self._closing_now():
            return True
        if self._paused() and not getattr(self, "_sync_now_while_paused", False):
            self._set_state("paused", t("Syncing is paused."))
            return True
        if self._round_stopped():
            # Stop ends the whole round: Photos had finished, but Notes, bookmarks and Drive were
            # still started (and Notes wrote a note) after the user had asked to stop.
            self._set_state("idle", t("Sync stopped."))
            return True
        return False

    def _round_stopped(self) -> bool:
        return getattr(self, "_round", 0) != getattr(self, "_stops", 0)

    def _start_round(self) -> None:
        """A new round begins: a Stop pressed before now belonged to an earlier one."""
        notes = getattr(self, "notes", None)
        if notes is not None:
            # Notes keeps a Stop for the whole round (it no longer clears its flag when its pass starts)
            notes.cancel_flag.clear()
        self._round = getattr(self, "_stops", 0)

    def _stop_requested(self, service: str) -> bool:
        """Was the pass of this service asked to stop (quit, pause)? Photos and Drive clear their flag when a
        pass starts, Notes when a round starts (see _start_round)."""
        s = {t("iCloud Drive"): self.drive, t("Notes"): self.notes}.get(service, self.syncer)
        return self._closing_now() or (s is not None and s.cancel_flag.is_set())

    def cancel(self) -> None:
        """Thread-safe: may be called directly from the UI thread."""
        self._stops = getattr(self, "_stops", 0) + 1  # the round running now ends at its next check
        with self._drive_lock:  # (the lock under which the Drive thread decides to start a pass)
            if not self._paused():  # (paused: Resume is what starts work again)
                self._drive_stopped = True  # queued Drive work waits for the next request to sync
            if self.drive is not None:
                self.drive.cancel_flag.set()
        for s in (self.syncer, self.drive, self.notes):
            if s:
                if self._closing_now() and hasattr(s, "closing"):
                    s.closing.set()  # quitting: a pass that is just starting can't clear this one
                s.cancel_flag.set()

    def _set_state(self, state: str, text: str, service: str = "app", areas: list[str] | None = None) -> None:
        """Photos/app and Drive run side by side; the panel shows the one that matters most.
        areas: for an app-side error, the services it came from (None: the whole app)."""
        with self._state_lock:
            if service == "drive":
                self._drive_ui = (state, text)
            else:
                self._last_state = (state, text)
                self._app_error_areas = list(areas or []) if state == "error" else []
            app, drive = self._last_state, self._drive_ui
            if app[0] in ("auth", "setup", "paused", "offline"):
                shown = app
            elif app[0] == "syncing":
                shown = app
            elif drive[0] == "syncing":
                shown = drive
            elif app[0] == "error":
                shown = app
            elif drive[0] in ("error", "offline"):
                shown = drive
            else:
                shown = app
            if shown[0] != "error":
                where: list[str] = []
            elif shown is drive:
                where = ["drive"]
            else:
                where = list(getattr(self, "_app_error_areas", []))
                if where and drive[0] == "error":
                    where.append("drive")
            # Sent while still holding the lock: Drive's thread and this one set states at the same
            # time, and a state worked out earlier must never arrive after a newer one (the panel
            # stayed at "Checking for changes…" after everything had finished).
            self.errorAreas.emit(where)
            self.stateChanged.emit(*shown)

    def log(self, kind: str, text: str, target: str = "", area: str = "", count: int = 1) -> None:
        ts = now_iso()
        on_drive = self._drive_thread is not None and threading.current_thread() is self._drive_thread
        pass_id = self._drive_pass if on_drive else self._cycle_pass  # ('' outside a pass: shown on its own)
        if on_drive and not area:
            area = "drive"
        if self.state:
            try:
                self.state.log_activity(ts, kind, text, target, area, pass_id, count)
                self._history_failed = False
            except sqlite3.Error as exc:
                if not self._history_failed:
                    log.warning("Could not save activity history: %s", brief(exc))
                    self._history_failed = True
        self.activity.emit(ts, kind, text, target, area, pass_id)
        log.info("[%s] %s", kind, text)

    def _emit_stats(self) -> None:
        if not self.state:
            return
        stats: dict[str, Any] = dict(self.state.stats())
        stats["last_sync"] = self.state.get("last_sync")
        stats["drive_enabled"] = self.settings.drive_enabled
        if self.drive_state is not None:
            d = self.drive_state.stats()
            stats["drive_files"], stats["drive_bytes"] = d["files"], d["bytes"]
        stats["drive_last_sync"] = self.state.get("drive_last_sync")
        stats["notes_enabled"] = self.settings.notes_enabled
        stats["bookmarks_enabled"] = self.settings.bookmarks_enabled
        if self.settings.bookmarks_enabled and self._bookmarks_snapshot is not None:
            stats["bookmarks_count"], stats["bookmarks_last_sync"] = self._bookmarks_snapshot
        stats["storage"] = self._storage
        if self.notes_state is not None:
            stats["notes_count"] = self.notes_state.count()
            stats["notes_last_sync"] = self.notes_state.get("last_sync")
        self.statsChanged.emit(stats)

    # session ----------------------------------------------------------------
    @Slot()
    def restore_session(self) -> None:
        if self._closing_now():
            return
        if not self.settings.photos_dir_confirmed:
            self._set_state("setup", t("Choose where your photos should be kept before the first sync."))
            return
        if not self.settings.apple_id:
            self._set_state("auth", t("Sign in with your Apple ID to start syncing."))
            return
        self._set_state("syncing", t("Connecting to iCloud…"))
        try:
            api = auth.restore(self.settings.apple_id)
        except auth.Offline:
            # keep the session; the poll timer retries via sync_now → restore_session
            self._set_state("offline", t("Can't reach iCloud. Will retry shortly."))
            return
        if api is None:
            if auth.signed_out():  # signed out on purpose: nothing has expired
                self._set_state("auth", t("You are signed out. Sign in to continue."))
                return
            self._set_state("auth", t("Your session has expired. Please sign in again."))
            self.notify.emit(t("Sign-in required"), t("Your iCloud session has expired. Click to sign in again."))
            return
        self.set_api(api)

    @staticmethod
    def _serialize_requests(api: Any) -> None:
        """Photos and Drive run in parallel threads but share one Apple session. pyicloud saves
        the session token to disk after every request, so requests go one at a time (each
        request is short; downloads stream outside the lock)."""
        session = getattr(api, "session", None)
        if session is None or getattr(session, "_skyfold_locked", False):
            return
        lock = threading.RLock()
        original = session.request
        before = threading.local()  # per thread: a check to run once the request has its turn

        def request(method, url, *args, **kwargs):
            with lock:
                check = getattr(before, "check", None)
                if check is not None:
                    before.check = None
                    check()  # (e.g. Stop pressed while this waited: raises, nothing is sent)
                return original(method, url, *args, **kwargs)

        session.request = request
        session._skyfold_locked = True
        session._skyfold_before_send = before  # file uploads pass the lock: drive_remote._unlocked_post

    @Slot(object)
    def set_api(self, api: Any) -> None:
        if self._closing_now() or not auth.is_current(api) or not self._storage_ready():
            return
        self._serialize_requests(api)
        try:
            self._check_account()
            self._prepare_services(api)
        except sqlite3.Error as exc:
            self._storage_interrupted(exc)
            return
        self.accountChanged.emit(self.settings.apple_id)
        if self.settings.paused:
            self._set_state("paused", t("Syncing is paused."))
        else:
            self.sync_now(False)

    def _prepare_services(self, api: Any) -> None:
        self.api = api
        for old in (self.drive, self.notes):  # they hold the previous session
            if old is not None:
                old.cancel_flag.set()
        self.drive = None
        self.notes = None
        # _make_drive may also emit the current app status. Neither signal means that
        # the first sync is finished: the GUI can process both before sync_now starts.
        self._set_state("syncing", t("Checking for changes…"))
        self.syncer = Syncer(self.state, ICloudRemote(api), self.settings, _Bridge(self, area="photos"))
        self._make_drive()
        self._make_notes()

    def _history_is_this_accounts(self) -> bool:
        """Whether the saved activity was written for the Apple ID in the settings (shown at start-up
        before the session is restored, so never someone else's, nor anyone's while signed out)."""
        return (self.state is not None and not auth.signed_out()
                and self.state.belongs_to(self.settings.apple_id))

    def _check_account(self) -> None:
        """The sync databases belong to one Apple ID. If they were written for another one (e.g. the
        settings were lost and someone else signed in), Photos and Notes start afresh: nothing of the
        other account is ever taken for a deletion."""
        if not self.settings.apple_id or self.state is None:
            return
        fp = account_key(self.settings.apple_id)
        known = self.state.get("account")
        self.needs_folder_choice = self.state.get("account_setup") == fp
        if known and known != fp:
            log.warning("The sync database belongs to another Apple ID; starting afresh")
            self._forget_account_views()
            # Normal account switches have already saved these switches as off. A
            # portable settings file can still have them on. Remember this BEFORE
            # the new owner is recorded, even if Windows exits before the UI saves.
            s = self.settings
            self.needs_folder_choice = (s.photos_dir_confirmed or s.photos_upload or s.drive_enabled
                                        or s.notes_enabled or s.bookmarks_enabled)
            s.disconnect_folders()
            if self.drive_state is not None:
                self.drive_state.reset()
            self.state.reset()
            if self.notes_state is not None:
                self.notes_state.reset()
            self.state.clear_activity()  # the history (90 days of file names) was the other account's
            self.activityForgotten.emit()
            self.state.set("account_setup", fp if self.needs_folder_choice else None)
        if self.needs_folder_choice:
            self.settings.disconnect_folders()
            self.folderChoiceRequired.emit(self.settings.apple_id)
        self.state.set("account", fp)

    def _retire_drive(self) -> None:
        """Detach the old choice without waiting on network I/O in the Drive thread."""
        self._drive_last = 0.0
        self._forgotten_drive_rows = {}
        with self._drive_lock:
            old, self.drive = self.drive, None
            if getattr(old, "cancel_flag", None) is not None:
                old.cancel_flag.set()
            self._drive_retry.clear()
            self._drive_changes.clear()
            self._drive_deferred.clear()
            self._drive_want_full = self._drive_once = False
        if self.drive_state is not None:
            self.drive_state.retire_views()
        with self._state_lock:
            self._drive_ui = ("idle", "")
        if self._drive_pending:
            self._drive_pending = None
            self.pendingChanged.emit(self._pending)

    def _make_drive(self) -> None:
        s = self.settings
        if not (s.drive_enabled and self.api is not None and self.drive_state is not None):
            if self.drive is not None:
                self.drive.cancel_flag.set()
            self.drive = None
            self._set_state("idle", "", "drive")
            return
        if self.drive is None or self.drive.root != Path(s.drive_dir):
            if self.drive is not None:
                self.drive.cancel_flag.set()
            bridge = _Bridge(self, "drive")
            # Check ownership before reading the saved tree, using the session actually in use.
            owner = str(getattr(self.api, "account_name", "") or s.apple_id or "")
            self.drive = DriveSyncer(self.drive_state.for_sync(), ICloudDrive(self.api), Path(s.drive_dir),
                                     s.delete_threshold, bridge, account=account_key(owner) if owner else "",
                                     cache_file=STATE_DB.parent / "drive_cache.json")
            import weakref

            bridge.source = source = weakref.ref(self.drive)
            self.drive.on_pending = lambda cloud, pc: self._drivePendingSeen.emit(cloud, pc, source())
            self.drive.cancel_cleared_by_caller = True  # (cleared in _drive_passes, under _drive_lock)
            self._drive_last = 0.0
        self.drive.delete_threshold = s.delete_threshold
        self.drive.folders = list(s.drive_folders) if s.drive_folders is not None else None
        self.drive.delete_pc_to_cloud = s.drive_delete_pc_to_cloud
        self.drive.delete_cloud_to_pc = s.drive_delete_cloud_to_pc
        self.drive.shared_changes = s.drive_shared_changes

    def _make_notes(self) -> None:
        s = self.settings
        if not (s.notes_enabled and self.api is not None and self.notes_state is not None):
            self.notes = None
            return
        last = self.notes_state.get("root")
        if last is None and self.notes is not None:
            last = str(self.notes.root)
        if last is None and self.notes_state.count():
            last = "?"  # exported before this was remembered: can't tell, assume the same folder
        if last not in (None, "?") and Path(last) != Path(s.notes_dir):
            self.notes_state.reset()  # another notes folder (even one set while Notes was off): export all there
        self.notes_state.set("root", str(s.notes_dir))
        if self.notes is None or self.notes.root != Path(s.notes_dir):
            self.notes = NotesSyncer(self.notes_state, ICloudNotes(self.api), Path(s.notes_dir), _Bridge(self, area="notes"))
        self.notes.theme = s.theme

    def _forget_account_views(self) -> None:
        """Clear in-memory snapshots and unprocessed work belonging to the old account."""
        self._pending = self._drive_pending = None
        self.pendingChanged.emit(None)
        self._storage = None
        self._storage_at = self._bookmarks_last = 0.0
        self._bookmarks_snapshot = None
        self._bookmarks_problem = ""
        self._avatar_at = 0.0
        self._notes_more = False
        self._retire_drive()

    @Slot()
    def sign_out(self) -> None:
        self.cancel()
        self._forget_account_views()
        from . import avatar

        avatar.forget_all()  # (again here: a picture read just before signing out never stays)
        self.api = None
        self.syncer = None
        self.drive = None
        self.notes = None
        # (the session files were removed by the window side at once; doing it here, later, could
        # remove a sign-in made meanwhile)
        self._set_state("auth", t("You are signed out. Sign in to continue."))

    # settings ---------------------------------------------------------------
    @Slot(object, bool, bool)
    def apply_settings(self, settings: Settings, reset_state: bool, reset_drive: bool = False) -> None:
        if self._settings_waiting is not None:
            # The newest choices win, but an unfinished reset is still required.
            _, photos, drive = self._settings_waiting
            reset_state |= photos
            reset_drive |= drive
        self._try_settings(settings, reset_state, reset_drive, retry=False)

    def _try_settings(self, settings: Settings, reset_state: bool, reset_drive: bool, *, retry: bool) -> None:
        if self._open_failed and not self._open_storage():
            self._settings_waiting = settings.copy(), reset_state, reset_drive
            return
        before = self.settings.copy()
        self._settings_waiting = None
        try:
            more_videos = self._configure(settings, reset_state, reset_drive)
        except sqlite3.Error as exc:
            self.settings.__dict__.update(before.__dict__)
            self._settings_waiting = settings.copy(), reset_state, reset_drive
            self._storage_interrupted(exc)
            return
        if self.settings.paused:
            self.cancel()
            self._set_state("paused", t("Syncing is paused."))
        elif not retry and (self._last_state[0] == "paused" or (self.drive and not self._drive_last) or more_videos):
            self.sync_now(False)

    def _configure(self, settings: Settings, reset_state: bool, reset_drive: bool) -> bool:
        old_folders = self.settings.drive_folders
        if (settings.bookmarks_enabled != self.settings.bookmarks_enabled
                or settings.bookmarks_dir != self.settings.bookmarks_dir):
            self._bookmarks_last = 0.0  # the last export was for a different destination
            self._bookmarks_snapshot = None
            self._bookmarks_problem = ""
        if self.settings.bookmarks_enabled and not settings.bookmarks_enabled:
            try:  # Safari bookmarks switched off: the copy for the browser extension goes too
                from . import bookmarks

                bookmarks.remove_cache()
            except Exception as exc:  # noqa: BLE001
                log.info("Bookmarks copy not removed: %s", type(exc).__name__)
        albums_changed = settings.albums_as_folders != self.settings.albums_as_folders
        # videos switched on: the ones skipped so far come now, not at the next daily full check
        more_videos = ((settings.include_videos and not self.settings.include_videos)
                       or (settings.include_live_video and not self.settings.include_live_video))
        new_account = bool(self.settings.apple_id) and settings.apple_id.lower() != self.settings.apple_id.lower()
        if not new_account and not self.settings.photos_dir_confirmed and settings.photos_dir_confirmed:
            # FolderSetupDialog saves its choice before sending these settings.
            # This also handles setup immediately after a restart, before set_api.
            if self.state is not None and self.state.get("account_setup") == account_key(settings.apple_id):
                if (settings.drive_enabled or settings.notes_enabled or settings.bookmarks_enabled
                        or (settings.photos_upload and not known_missing(Path(settings.photos_dir)))):
                    settings = settings.copy()
                    settings.disconnect_folders()  # an older Settings window sent its stale switches
                else:
                    self.state.set("account_setup", None)
                    self.needs_folder_choice = False
        changed_drive = (settings.drive_enabled != self.settings.drive_enabled
                         or Path(settings.drive_dir) != Path(self.settings.drive_dir)
                         or settings.drive_folders != old_folders)
        if new_account:
            self._forget_account_views()
        elif reset_drive or changed_drive:
            self._retire_drive()
        self.settings.__dict__.update(settings.copy().__dict__)
        if new_account:
            reset_state = reset_drive = True
            self.settings.disconnect_folders()
            if self.notes_state:
                self.notes_state.reset()
        from .engine import THROTTLE

        THROTTLE.rate = max(0, int(self.settings.speed_limit_mb or 0)) * 1_000_000
        _apply_upload_buffer(self.settings)
        if settings.drive_folders != old_folders and self.drive_state and not reset_drive:
            # Folders no longer synced are forgotten (never deleted anywhere): if one is chosen again,
            # its files are matched up afresh instead of being taken for deletions.
            choice = DriveSelection(settings.drive_folders)
            leaving = {path: row for path, row in self.drive_state.all().items()
                       if not choice.includes(path, row.is_dir)}
            # (kept for a moment: if you chose to recycle those PC copies, only the ones that are
            # really what iCloud has may go; see trash_drive_paths)
            self.drive_state.drop_many(list(leaving))  # all of them or retry the whole choice
            self._forgotten_drive_rows = leaving
            self._drive_last = 0.0  # read Drive again with the new choice
        if albums_changed and self.state and not reset_state:
            self.state.set("last_full_scan", None)  # next check reads the library and the albums
            self.state.set("albums_refreshed", None)
        if more_videos and self.state and not reset_state:
            self.state.set("last_full_scan", None)
        if reset_state and self.state:
            self.state.reset()
            if self.syncer is not None:
                self.syncer.cancel_flag.set()
                self.syncer = (Syncer(self.state, self.syncer.remote, self.settings, _Bridge(self, area="photos"))
                               if not new_account else None)
            self._pending = None
            self.pendingChanged.emit(self._drive_pending)
        if reset_drive and self.drive_state:
            self.drive_state.reset()
            try:
                (STATE_DB.parent / "drive_cache.json").unlink(missing_ok=True)
            except OSError as exc:
                log.warning("Couldn't remove the Drive cache: %s", exc)
            self.state.set("drive_last_sync", None)
            self.state.set("drive_first_count", None)  # a new Drive folder counts its own first sync
        self._make_drive()
        self._make_notes()
        self._ensure_watchers()
        self._apply_timers()
        self._emit_stats()
        return more_videos

    def _apply_timers(self) -> None:
        self.poll.stop()
        if not self.settings.paused:
            self.poll.start(max(1, int(self.settings.poll_minutes)) * 60_000)

    # watchers ---------------------------------------------------------------
    def _photos_hit(self, path: str, kind: str) -> None:
        if kind not in ("deleted", "moved"):
            return
        name = Path(path).name
        if name.startswith(TMP_PREFIX) or name == MARKER:
            return
        if self.syncer and self.syncer.is_own_path(path):
            return
        if self.settings.instant_local_deletes and not self.settings.paused:
            self._localChange.emit()

    def _drive_hit(self, path: str, kind: str) -> None:
        name = Path(path).name
        if name.startswith(DRIVE_TMP) or name == DRIVE_MARKER or ignored(name):
            return
        if self.drive and self.drive.is_own_path(path):
            return
        if not self.settings.paused:
            try:
                rel = Path(path).relative_to(self.settings.drive_dir).as_posix()
            except ValueError:
                return
            with self._drive_lock:
                self._drive_changes.add(rel)
            self._driveChange.emit()

    def _ensure_watchers(self) -> None:
        """(Re)start folder watchers once the folders exist (the first sync creates them; a
        drive can also disappear and come back), so this is checked again after every sync."""
        if self._closing_now():
            return
        wanted = {"photos": (self.settings.photos_dir, self._photos_hit)}
        if self.settings.drive_enabled:
            wanted["drive"] = (self.settings.drive_dir, self._drive_hit)
        with self._watchers_lock:
            stale = [key for key, w in self._watchers.items()
                     if key not in wanted or w.root != wanted[key][0] or not w.alive()]
            retiring = [self._watchers.pop(key) for key in stale]
            missing = {key: entry for key, entry in wanted.items() if key not in self._watchers}
        for watcher in retiring:
            watcher.stop()
        for key, (root, hit) in missing.items():
            if self._closing_now():
                return
            try:
                if not Path(root).exists():
                    continue
                watcher = _Watcher(root, hit)
            except (OSError, ImportError) as exc:
                log.warning("Watcher for %s failed: %s", root, exc)
                continue
            with self._watchers_lock:
                if not self._closing_now():
                    self._watchers[key] = watcher
                    continue
            # Quit may have drained the registry while watchdog was starting.
            watcher.stop()
            return

    def _stop_watchers(self) -> None:
        with self._watchers_lock:
            watchers = list(self._watchers.values())
            self._watchers.clear()
        for w in watchers:
            w.stop()

    # sync -------------------------------------------------------------------
    @Slot(bool)
    def sync_now(self, manual: bool = True) -> None:
        """Quick sync: Photos reads only what changed; Drive runs if it's due (or on manual sync)."""
        self._request(full=False, manual=manual, force_drive=manual, everything=manual)

    @Slot()
    def full_check(self) -> None:
        """Read the whole Photos library and compare everything (the daily safety net, on demand)."""
        self._request(full=True, manual=True, force_drive=True)

    def _drive_changed(self) -> None:
        """Debounced reaction to changes in the Drive folder: a quick pass over those folders only."""
        with self._drive_lock:
            deferred, self._drive_deferred = self._drive_deferred, set()
            self._drive_changes |= deferred
        if self.drive is None or self.settings.paused:
            return
        self._kick_drive(full=False)

    # Drive runs in its own thread so a long read (a big Drive takes ~10 min) never holds up Photos.
    def _kick_drive(self, full: bool, once: bool = False) -> None:
        """once: Sync now while paused - one Drive pass runs anyway."""
        if self.settings.drive_enabled and (problem := self.settings.folder_error(syncing=True)):
            self._set_state("error", problem, "drive")
            return
        with self._drive_lock:
            if getattr(self, "_closing", False) or (self._paused() and not once):
                return  # quitting or paused: nothing new starts (Resume asks again)
            if once:
                self._drive_once = True
            self._drive_stopped = False  # a new request to sync
            if full:
                self._drive_want_full = True
            if self._drive_thread is not None and self._drive_thread.is_alive() \
                    and not getattr(self, "_drive_exiting", False):
                return  # the running pass picks the request up when it finishes
            # (a thread that has already decided to end would leave this request with no one to run it)
            with self._state_lock:  # (shown at once: the Photos pass ending meanwhile must not flash "done")
                if self._drive_ui[0] not in ("error", "offline"):
                    self._drive_ui = ("syncing", t("Checking iCloud Drive…"))
            self._drive_exiting = False
            self._drive_thread = threading.Thread(target=self._drive_loop, name="SkyfoldDrive", daemon=True)
            self._drive_thread.start()

    def working(self) -> bool:
        """Thread-safe: is a round, or a Drive pass in its own thread, running right now?"""
        return bool(self.busy) or self.drive_running()

    def drive_running(self) -> bool:
        t_ = self._drive_thread
        return t_ is not None and t_.is_alive()

    def _drive_mine(self) -> bool:
        """Is the calling thread the current Drive thread (or one run directly, with none started)?"""
        mine = getattr(self, "_drive_thread", None)
        return mine is None or mine is threading.current_thread()

    def _drive_loop(self) -> None:
        try:
            self._drive_passes()
        except sqlite3.Error as exc:
            if self._drive_mine():
                self._drive_last = 0.0
                self._storage_error(exc, "drive")
        finally:
            with self._drive_lock:
                if self._drive_mine():
                    self._drive_exiting = True  # (also when a pass ended in an error)
                    # Left without a pass: never stay at "syncing". Only while no newer thread has taken
                    # over: that one already shows "syncing" for its own pass.
                    if self._drive_ui[0] == "syncing":
                        self._set_state("idle", "", "drive")

    def _drive_passes(self) -> None:
        while True:
            with self._drive_lock:
                changed: set[str] | None = None
                leave = self.drive is None
                if not leave and ((self._paused() and not getattr(self, "_drive_once", False))
                                  or getattr(self, "_closing", False) or getattr(self, "_drive_stopped", False)):
                    leave = True  # paused, stopped or quitting meanwhile: the waiting changes stay queued
                elif not leave:
                    self._drive_once = False  # (Sync now while paused: this one pass)
                    if not self._closing_now():
                        self.drive.cancel_flag.clear()  # a new pass; a Stop from now on reaches it
                    if self._drive_want_full:
                        self._drive_want_full, changed = False, None
                    elif self._drive_changes:
                        changed, self._drive_changes = self._drive_changes | self._drive_retry, set()
                        self._drive_retry = set()
                    else:
                        leave = True
                if leave:
                    # Said under the same lock requests are queued under: a request that comes a moment
                    # after the queue was found empty starts a new thread instead of waiting for this
                    # one (a manual full read stayed queued with no thread left to run it).
                    if self._drive_mine():
                        self._drive_exiting = True
                    return
            problems: list[str] = []
            source = self.drive
            ok = self._run_drive(problems, changed)
            if source is not self.drive:
                continue  # another configuration may already have queued its first pass
            self._emit_stats()
            if not ok:
                if problems:
                    self._set_state("error", problems[0], "drive")
                break
            self._set_state("error" if problems else "idle", problems[0] if problems else "", "drive")

    SILENT_REFRESH_COOLDOWN = 10 * 60  # seconds; never loop on a session that really expired

    @Slot()
    @Slot(object)
    def _on_auth_lost(self, failed_api: Any = None) -> None:
        if self._closing_now():
            return
        """Apple rejected a request. Often that's a short-lived web token that just needs renewing
        (HTTP 421/450), not an expired sign-in: renew it quietly from the saved session first and
        only ask the user to sign in when that fails."""
        if failed_api is None or failed_api is not self.api:
            return  # about a session that was already replaced or signed out (e.g. Photos and Drive failed together)
        for s in (self.syncer, self.drive, self.notes):
            if s:
                s.cancel_flag.set()
        self.api = None
        self.syncer = None
        self.drive = None
        self.notes = None
        self._set_state("idle", "", "drive")
        now = time.monotonic()
        recent = [x for x in self._silent_refreshes if now - x < self.SILENT_REFRESH_COOLDOWN]
        if len(recent) < 3 and self.settings.apple_id:
            self._silent_refreshes = recent + [now]
            self._last_silent_refresh = now
            try:
                api = auth.restore(self.settings.apple_id)
            except auth.Offline:
                self._set_state("offline", t("Can't reach iCloud. Will retry shortly."))
                return  # the next poll goes through restore_session again
            if api is not None:
                log.info("iCloud session renewed silently")
                self.set_api(api)
                return
        self._set_state("auth", t("Your session has expired. Please sign in again."))
        self.notify.emit(t("Sign-in required"), t("Your iCloud session has expired. Click to sign in again."))

    def _request(self, full: bool, manual: bool, force_drive: bool = False, everything: bool = False) -> None:
        if self._closing_now() or (self.api is not None and not auth.is_current(self.api)):
            return
        if not self._storage_ready():
            return
        if not self.settings.photos_dir_confirmed:
            self._set_state("setup", t("Choose where your photos should be kept before the first sync."))
            return
        if self._paused() and not manual:  # (also Pause pressed while this request waited in the queue)
            return
        if self.syncer is None:
            if self.api is None and self.settings.apple_id and self._last_state[0] not in ("auth",):
                self.restore_session()
            return
        if problem := self.settings.folder_error(syncing=True):
            self._set_state("error", problem)
            return
        if self.busy:
            prev = self._again or (False, False)
            self._again = (prev[0] or full, prev[1] or force_drive)
            self._again_at = getattr(self, "_stops", 0)
            return
        self.busy = True
        self._start_round()
        # Sync now from the tray while paused: this one cycle runs through (Photos, Notes, bookmarks)
        # (only Sync now itself; a full check asked for by answering a Photos question stays Photos only)
        self._sync_now_while_paused = everything and self._paused()
        try:
            self._cycle_pass = _new_pass()
            self._cycle(full, force_drive)
            while self._again is not None:
                (again_full, again_drive), self._again = self._again, None
                if getattr(self, "_again_at", 0) != getattr(self, "_stops", 0):
                    continue  # asked for before Stop was pressed: that Stop ended it as well
                self._start_round()
                self._cycle_pass = _new_pass()
                self._cycle(again_full, again_drive)
        except sqlite3.Error as exc:
            self._storage_error(exc)
        finally:
            self._cycle_pass = ""
            self.busy = False
            self._sync_now_while_paused = False

    def _cycle(self, full: bool, force_drive: bool) -> None:
        problems: list[str] = []
        areas: list[str] = []  # which service each problem came from (one entry per service)

        def came_from(area: str, before: int) -> None:
            if len(problems) > before and area not in areas:
                areas.append(area)

        self._notes_more = False
        if self._closing_now():
            return
        before = len(problems)
        if not self._run_photos(full, problems):
            return  # session/auth state already shown
        came_from("photos", before)
        if self._halt():
            return
        self._refresh_storage(force=full)
        self._refresh_avatar()
        if self._halt():
            return  # quitting or paused: no further service starts (a new pass would clear the stop)
        before = len(problems)
        if self.notes is not None and not self._run_notes(full, problems):
            return
        came_from("notes", before)
        if self._halt():
            return
        before = len(problems)
        if self.settings.bookmarks_enabled and self.api is not None and (
                full or force_drive or not self._bookmarks_last
                or time.monotonic() - self._bookmarks_last >= BOOKMARKS_INTERVAL):  # force_drive: Sync now
            if not self._run_bookmarks(problems):
                return
        elif self.settings.bookmarks_enabled and self._bookmarks_problem:
            problems.append(self._bookmarks_problem)  # waiting for the next attempt isn't a success
        # A paired PC publishes at the normal sync interval, independently of the
        # six-hour Safari read. No Apple session or browser mutations in the sender.
        if (self.settings.bookmarks_enabled and self.settings.drive_enabled
                and self.api is not None and self.drive is not None and not self._halt()):
            try:
                from . import favorites_sender

                account = str(getattr(self.api, "account_name", "") or self.settings.apple_id)
                favorites_sender.publish(account, self._halt)
            except Exception:
                # A filesystem or parser error may include private paths.
                problems.append(t("Could not send favorites. Check Safari Favorites in Bookmarks."))
        came_from("bookmarks", before)
        if self._halt():
            return  # (checked again right before Drive starts: Stop during the bookmarks)
        drive_due = self.drive is not None and (
            # 0 = never read yet (monotonic() counts from boot, so it may still be < the interval)
            force_drive or not self._drive_last or time.monotonic() - self._drive_last >= DRIVE_FULL_INTERVAL)
        if drive_due:
            self._kick_drive(full=True, once=getattr(self, "_sync_now_while_paused", False))  # in the background
        self._ensure_watchers()
        self._emit_stats()
        if problems:
            self._set_state("error", problems[0], areas=areas)
        elif self.settings.paused:
            self._set_state("paused", t("Syncing is paused."))
        elif getattr(self, "_photos_deletions_waiting", False):
            self._set_state("idle", t("Some photo deletions still need confirmation from iCloud. "
                                      "Skyfold will check again at the next sync."))
        elif getattr(self, "_photos_failed", 0):
            n = self._photos_failed
            self._set_state("idle", (t("1 photo couldn't be downloaded") if n == 1
                                     else t("{n} photos couldn't be downloaded", n=count_text(n)))
                            + ". " + t("Retried daily, or now with Full library check."))
        elif getattr(self, "_photos_uploads_waiting", False):
            self._set_state("idle", t("Downloads are up to date. Uploads to iCloud Photos are waiting."))
        elif getattr(self, "_notes_more", False):
            # (said as it is: the panel showed "Up to date" while notes were still to be downloaded)
            self._set_state("idle", t("Some notes are still to come. They follow with the next sync."))
        else:
            self._set_state("idle", t("Everything is in sync."))

    @staticmethod
    def _area_of(service: str, svc: str) -> str:
        """The activity area of an error, from the service's (translated) name."""
        if svc == "drive":
            return "drive"
        return {t("Photos"): "photos", t("Notes"): "notes", t("Safari bookmarks"): "bookmarks"}.get(service, "")

    def _handle(self, exc: Exception, problems: list[str], service: str, svc: str = "app",
                api: Any = None) -> bool:
        """Shared error handling. Returns False if the whole cycle must stop. `api` is the session the
        failing pass used (a pass may still finish after a new sign-in replaced it)."""
        failed_api = api if api is not None else self.api
        if isinstance(exc, sqlite3.Error):
            if svc == "drive":
                self._drive_last = 0.0
                self._storage_error(exc, svc, drive_problems=problems)
            else:
                self._storage_error(exc, svc)
            return False
        if not isinstance(exc, Cancelled) and self._stop_requested(service):
            # Quitting or pausing cut the pass short (e.g. Python refuses new work while shutting
            # down): that is a stop, not a sync error to show in the panel.
            log.info("%s stopped while quitting/pausing (%s)", service, type(exc).__name__)
            exc = Cancelled()
        if isinstance(exc, Cancelled):
            if svc == "drive" and getattr(self, "_drive_stopped", False):
                # Stop pressed while only Drive was running: the panel shows the Photos state then,
                # which still said "Everything is in sync." from the round before
                with self._state_lock:
                    if self._last_state[0] == "idle":
                        self._last_state = ("idle", t("Sync stopped."))
            self._set_state("idle", t("Sync stopped."), svc)
            return False
        if isinstance(exc, AuthRequired):
            cause = exc.__cause__
            # Only the kinds of error: Apple's texts can carry cookie values (the log is shared in bug reports).
            log.warning("Sign-in lost during %s (%s, cause %s)", service, type(exc).__name__,
                        type(cause).__name__ if cause else "-")
        if isinstance(exc, AuthRequired) and svc == "drive":
            self._authLost.emit(failed_api)  # session objects are owned by the worker thread
            return False
        if isinstance(exc, AuthRequired):
            # Defer: we may be inside a sync cycle; renewing replaces the session objects.
            self._authLost.emit(failed_api)
            return False
        text = brief(exc)  # Skyfold's own messages as they are; Apple's answers only by kind and code
        from .netpolicy import NetworkPolicyBlocked

        if isinstance(exc, NetworkPolicyBlocked):
            text = str(exc)  # Skyfold's own text (the address is never shown or logged)
        if isinstance(exc, (RemoteUnavailable, SyncError, NetworkPolicyBlocked)):
            problems.append(f"{service}: {text}")
            self.log("error", f"{service}: {text}", "", self._area_of(service, svc))
            return True
        log.error("Sync failed (%s): %s", service, describe(exc, frames=8))
        from pyicloud.exceptions import PyiCloudConnectionException

        raw = str(exc)
        if isinstance(exc, PyiCloudConnectionException) or "ConnectionError" in type(exc).__name__ \
                or "Timeout" in type(exc).__name__ or "Connection" in raw or "timed out" in raw:
            self._set_state("offline", t("Can't reach iCloud. Will retry shortly."), svc)
            return False
        problems.append(t("Error: {error}", error=f"{service}: {text[:200]}"))
        self.log("error", t("Sync error: {error}", error=f"{service}: {text[:200]}"), "", self._area_of(service, svc))
        return True

    def _run_photos(self, full: bool, problems: list[str]) -> bool:
        assert self.syncer is not None
        self._set_state("syncing", t("Checking for changes…"))
        first = self.state is not None and not self.state.get("last_sync")
        try:
            res = self.syncer.run(force_full=full)
        except Exception as exc:  # noqa: BLE001
            self._emit_stats()
            return self._handle(exc, problems, t("Photos"))
        if res.pending != self._pending or getattr(res.pending, "gen", None) != getattr(self._pending, "gen", None):
            self._pending = res.pending
            if res.pending:
                res.pending.service = "photos"
                n = len(res.pending.to_cloud) + len(res.pending.to_pc)
                self.notify.emit(t("Confirmation needed"), t("{n} items are waiting for your OK to be deleted.", n=n))
            self.pendingChanged.emit(self._pending or self._drive_pending)
        if self.settings.notifications:
            parts = []
            if res.downloaded:
                parts.append(t("Downloaded: {n}", n=res.downloaded))
            if res.deleted_local:
                parts.append(t("Deleted on PC: {n}", n=res.deleted_local))
            if res.deleted_cloud:
                parts.append(t("Deleted in iCloud: {n}", n=res.deleted_cloud))
            if parts:
                self.notify.emit(t("Photos synced"), ", ".join(parts))
        if first and res.downloaded and not res.errors:
            self.notify.emit(t("Your photos are on this PC"),
                             t("The first download is done: {n} files. From now on only changes are synced.",
                               n=res.downloaded))
        if res.errors:
            problems.append(t("Finished with {n} errors. Will retry.", n=res.errors))
        self._photos_deletions_waiting = bool(getattr(res, "deletions_waiting", False))
        self._photos_uploads_waiting = bool(getattr(self.syncer, "uploads_waiting", False))
        self._photos_failed = SyncWorker._failed_photos(self)  # (also for a test double of the worker)
        return True

    def _failed_photos(self) -> int:
        """Photos whose download failed and waits for the next full library check ("failed:<asset>#<file>"
        marks in the Photos database): the panel says so instead of "Everything is in sync". (Issue #1:
        1,400 photos failed every pass while the panel said all was in sync.)"""
        try:
            return len({key.split(":", 1)[1].split("#", 1)[0]
                        for key, _ in self.state.items("failed:") if "#" in key})
        except Exception:  # noqa: BLE001 - only a message: never a reason for the sync to fail
            log.debug("Couldn't count failed downloads", exc_info=True)
            return 0

    def _refresh_storage(self, force: bool = False) -> None:
        """iCloud storage use for the panel; one small request, at most every 30 minutes."""
        if self.api is None or (not force and time.monotonic() - self._storage_at < 30 * 60 and self._storage):
            return
        try:
            self._storage = extras.storage(self.api)
            self._storage_at = time.monotonic()
        except Exception as exc:  # noqa: BLE001 - purely informational
            log.info("Storage info unavailable: %s", describe(exc))

    def _refresh_avatar(self) -> None:
        """The account picture for Settings (the photo on the user's own card in Contacts): once
        after signing in, then once a day. Purely cosmetic: any failure only leaves the letter."""
        if self.api is None or not self.settings.apple_id:
            return
        if self._avatar_at and time.monotonic() - self._avatar_at < 24 * 3600:
            return
        self._avatar_at = time.monotonic()
        from . import avatar

        api, who = self.api, self.settings.apple_id
        generation = getattr(self, "account_gen", 0)

        def current() -> bool:
            return (self.api is api and self.settings.apple_id == who and auth.is_current(api)
                    and getattr(self, "account_gen", 0) == generation and not auth.signed_out())

        try:
            data = extras.account_photo(api)
            if not current():
                return
            if data is None:
                avatar.forget(who)
            elif not avatar.save(who, data, current=current):
                log.info("Account picture unreadable")
        except Exception as exc:  # noqa: BLE001 - purely cosmetic
            log.info("Account picture unavailable: %s", describe(exc))

    def _run_bookmarks(self, problems: list[str]) -> bool:
        """Safari bookmarks → "Safari Bookmarks.html" (read-only in iCloud)."""
        from . import bookmarks

        api, gen = self.api, self.account_gen

        def current() -> bool:
            # Sign out removes the extension's copy at once (window side): a read that ends after that,
            # or after Quit, must not put it back
            return (not self._closing_now() and not self._round_stopped()
                    and (not self._paused() or getattr(self, "_sync_now_while_paused", False))
                    and gen == self.account_gen and self.api is api
                    and not auth.signed_out())

        try:
            path, n, changed = bookmarks.export(api, Path(self.settings.bookmarks_dir), current)
        except bookmarks.NotCurrent:
            log.info("Safari bookmarks: stopped, signed out or quitting")
            return True  # (the rest of the round ends at its next check)
        except bookmarks.BookmarksUnavailable as exc:
            self._bookmarks_last = time.monotonic()  # tried; not again before the next interval
            self._bookmarks_problem = str(exc)
            problems.append(self._bookmarks_problem)
            return True
        except Exception as exc:  # noqa: BLE001
            self._bookmarks_last = 0.0
            return self._handle(exc, problems, t("Safari bookmarks"))
        self._bookmarks_last = time.monotonic()
        self._bookmarks_problem = ""
        self._bookmarks_snapshot = n, datetime.now().astimezone().isoformat()
        if changed:
            self.log("info", t("Safari bookmarks: {n} saved for Firefox, Chrome and Edge", n=count_text(n)),
                     str(path), "bookmarks")
        return True

    def _run_notes(self, full: bool, problems: list[str]) -> bool:
        assert self.notes is not None
        try:
            res = self.notes.run(full=full)
        except Exception as exc:  # noqa: BLE001
            return self._handle(exc, problems, t("Notes"))
        # A note that couldn't be downloaded (now, or again) is missing from the folder: never "in sync"
        if res is not None and (getattr(res, "errors", 0) or getattr(res, "held", False)):
            problems.append(t("Notes: finished with {n} errors. Will retry.", n=max(1, res.errors)))
        self._notes_more = bool(getattr(res, "more", False))  # the per-pass limit: the rest comes next time
        return True

    def _run_drive(self, problems: list[str], changed: set[str] | None = None) -> bool:
        drive = self.drive
        if drive is None:
            return False  # detached by Sign out or Settings before this thread got here
        assert self.state is not None
        if not self.state.get("drive_last_sync"):
            # the very first pass, quick or full: "iCloud Drive is ready" waits for the first full one
            self.state.set("drive_first", "1")
        first = bool(self.state.get("drive_first"))
        used_api = getattr(getattr(drive, "remote", None), "_api", None)  # the session this pass runs with
        covered: set[str] = set()
        if changed is None:  # a full pass covers what is waiting now; changes made while it runs still count
            with self._drive_lock:
                covered, self._drive_changes = self._drive_changes, set()
        self._drive_pass = _new_pass()
        try:
            res = drive.run(changed=changed)
        except Exception as exc:  # noqa: BLE001
            if drive is not self.drive:
                return False
            if changed or covered:
                with self._drive_lock:
                    self._drive_retry |= (changed or set()) | covered  # tried again with the next change or full read
            self._handle(exc, problems, t("iCloud Drive"), "drive", used_api)
            return False  # never straight into another attempt
        if drive is not self.drive:
            return False  # a late result must not set the next account's dates, counts or questions
        if res.full:
            self._drive_last = time.monotonic()
            with self._drive_lock:
                self._drive_retry.clear()  # (changes saved during the pass stay queued for a quick one)
        if res.followup and changed:  # a folder was just created, or a file is still being saved
            with self._drive_lock:
                # Waits out the debounce first (moved to the active queue when the timer fires): a
                # file still being written isn't listed again and again without a pause.
                self._drive_deferred |= changed
            self._driveChange.emit()  # timers live on the worker thread
        self.state.set("drive_last_sync", now_iso())
        if res.full or res.pending_to_cloud or res.pending_to_pc:  # a quick pass sees only a few folders
            self._drivePendingSeen.emit(list(res.pending_to_cloud), list(res.pending_to_pc), drive)
        if self.settings.notifications:
            parts = []
            if res.downloaded:
                parts.append(t("Downloaded: {n}", n=res.downloaded))
            if res.uploaded:
                parts.append(t("Uploaded: {n}", n=res.uploaded))
            if res.deleted_local:
                parts.append(t("Deleted on PC: {n}", n=res.deleted_local))
            if res.deleted_cloud:
                parts.append(t("Deleted in iCloud: {n}", n=res.deleted_cloud))
            if parts:
                self.notify.emit(t("iCloud Drive synced"), ", ".join(parts))
        partly = getattr(getattr(self.drive, "remote", None), "incomplete", None)
        if first:  # every file of the first sync counts, also from passes before the complete one
            try:
                total = int(self.state.get("drive_first_count") or 0)
            except ValueError:
                total = 0
            total += res.downloaded or 0
            self.state.set("drive_first_count", str(total))
        if first and res.full and not res.errors and not partly:  # (anything not read or downloaded: not "ready")
            self.state.set("drive_first", None)
            self.state.set("drive_first_count", None)
            self.notify.emit(t("iCloud Drive is ready"),
                             t("The first sync is done: {n} files downloaded. From now on only changes are synced.",
                               n=total))
        if res.errors:
            problems.append(t("iCloud Drive: finished with {n} errors. Will retry.", n=res.errors))
        return True

    @Slot(object, object, object)
    def _on_drive_pending(self, to_cloud: list[str], to_pc: list[str], source=None) -> None:
        if (source is not None and source is not self.drive) or auth.signed_out():
            return  # a queued answer from the Drive thread that was just stopped
        pend = None
        if to_cloud or to_pc:
            pend = Pending(to_cloud=list(to_cloud), to_pc=list(to_pc), names={p: p for p in [*to_cloud, *to_pc]})
            pend.service = "drive"
            pend.gen = getattr(self.drive, "question_gen", 0)  # which question this is (answers name it)
            sides = getattr(self.drive, "side_gen", {})
            pend.gen_side = {"to_cloud": sides.get("cloud", 0), "to_pc": sides.get("pc", 0)}  # per side
            if self.drive_state is not None:  # a folder counts with all the files inside it
                try:
                    rows = self.drive_state.all()
                except sqlite3.Error as exc:
                    self._drive_last = 0.0
                    self._storage_error(exc, "drive")
                    return

                pend.files_to_pc = affected_file_count(pend.to_pc, rows)
                pend.files_to_cloud = affected_file_count(pend.to_cloud, rows)
        if pend != self._drive_pending or getattr(pend, "gen", None) != getattr(self._drive_pending, "gen", None):
            self._drive_pending = pend
            if pend:
                n = len(pend.to_cloud) + len(pend.to_pc)
                self.notify.emit(t("Confirmation needed"), t("{n} items are waiting for your OK to be deleted.", n=n))
            self.pendingChanged.emit(self._pending or self._drive_pending)

    @Slot(str, list)
    def resolve_pending(self, decision: str, ids: list) -> None:
        try:
            SyncWorker._resolve_pending(self, decision, ids)
        except sqlite3.Error as exc:
            self._storage_error(exc)
            self.pendingChanged.emit(self._pending or self._drive_pending)

    def _resolve_pending(self, decision: str, ids: list) -> None:
        # "approve:to_pc:7" = the answer, the side of the question it was given in, and which question
        # (its version). An answer to a question that changed since it was shown is never used.
        decision, _, rest = decision.partition(":")
        side, _, gen = rest.partition(":")

        def version(q) -> str:  # the version of the side answered (each side has its own)
            return str(getattr(q, "gen_side", {}).get(side, getattr(q, "gen", "")))

        def rest(q, answered: set):
            """What the shown question still asks after one of its sides was answered (or None)."""
            if not side or q is None:
                return None
            left = copy.copy(q)
            setattr(left, side, [i for i in getattr(q, side) if i not in answered])
            return left if (left.to_cloud or left.to_pc) else None

        def current(q) -> bool:
            if gen and version(q) != gen:
                return False
            return not side or set(ids) <= set(getattr(q, side, ()))

        p = self._pending
        if p is not None and set(ids) <= set(p.to_cloud) | set(p.to_pc) and self.syncer:
            if not current(p):
                log.info("Photos: an answer to an earlier question was ignored; asked again")
                self.pendingChanged.emit(self._pending or self._drive_pending)
                return
            if decision == "approve":
                photo_side = {"to_pc": "pc", "to_cloud": "cloud"}.get(side)
                if photo_side is None:  # (said without a side: the side that holds them all)
                    photo_side = "pc" if set(ids) <= set(p.to_pc) and not set(ids) <= set(p.to_cloud) else \
                        "cloud" if set(ids) <= set(p.to_cloud) and not set(ids) <= set(p.to_pc) else None
                self.syncer.approve(ids, photo_side)
            else:
                if set(ids) & set(p.to_cloud):
                    self.syncer.reject_to_cloud([i for i in ids if i in p.to_cloud])
                if set(ids) & set(p.to_pc):
                    self.syncer.reject_to_pc([i for i in ids if i in p.to_pc])
                self.syncer.held -= set(ids)
            self._pending = rest(p, set(ids))  # the other side of the question stays answerable
            self.pendingChanged.emit(self._pending or self._drive_pending)
            self.full_check()  # restored items didn't change in iCloud, so only a full read finds them
            return
        d = self._drive_pending
        if d is not None and self.drive and self.drive_state:
            to_pc, to_cloud = set(getattr(d, "to_pc", ())), set(getattr(d, "to_cloud", ()))
            if not side:  # (said without a side: the side of the current question that holds them all)
                in_pc, in_cloud = set(ids) <= to_pc, set(ids) <= to_cloud
                side = "to_pc" if in_pc and not in_cloud else "to_cloud" if in_cloud and not in_pc else ""
            stale = bool(gen) and version(d) != gen
            where = {"to_pc": "pc", "to_cloud": "cloud"}.get(side)
            number = int(gen) if gen.isdigit() else None
            if (stale or (side and not current(d)) or (where is None and (side or decision == "approve"))
                    or self.drive.answerable(ids, where, number) != ids):
                # an answer to a question that isn't the current one (it changed meanwhile): not used
                log.info("Drive: an answer to an earlier question was ignored; asked again")
                self.pendingChanged.emit(self._pending or self._drive_pending)
                return
            if decision == "approve":
                self.drive.approve(ids, where, number)
            else:
                # Forget the base entries: the surviving copy is then copied back to the other side.
                self.drive_state.drop_many(ids)
                self.drive.discard_pending(ids)
            self._drive_pending = rest(d, set(ids))  # the other side of the question stays answerable
            self.pendingChanged.emit(self._pending or self._drive_pending)
            self._kick_drive(full=True)

    account_gen = 0  # raised by the window side, at once, when the account changes or signs out

    @Slot(list, bool, int, int)
    def set_favorites(self, asset_ids: list, value: bool, gen: int, view: int = 0) -> None:
        """The heart in the Photos window: mark or unmark the photos in iCloud too (between syncs, on
        this thread like every other iCloud request), then keep it in the database. Stops as soon as
        the account changed or signed out after the click: nothing goes to an account no longer here."""
        failed: list[str] = []
        error = ""
        def check_account() -> None:
            if gen != self.account_gen or not self.syncer or getattr(self, "_closing", False):
                raise AuthRequired(t("Not signed in to iCloud"))

        for index, aid in enumerate(asset_ids):
            try:
                check_account()
                remote = self.syncer.remote
                if index % 100 == 0 and (prepare := getattr(remote, "prepare_updates", None)):
                    prepare(asset_ids[index:index + 100])
                    check_account()  # a batch lookup may have taken a while
                if getattr(remote, "guarded_favorites", False):
                    remote.set_favorite(aid, value, before_send=check_account)
                else:
                    remote.set_favorite(aid, value)
                check_account()
            except AuthRequired:
                failed.extend(asset_ids[index:])
                error = error or t("Not signed in to iCloud")
                break
            except KeyError:
                failed.append(aid)
                error = error or t("This photo is no longer in iCloud")
                continue
            except Exception as exc:  # noqa: BLE001
                log.warning("Couldn't change the favourite in iCloud: %s", brief(exc))
                failed.append(aid)
                error = error or brief(exc)
                from .engine import transient

                if transient(exc) or isinstance(exc, RemoteUnavailable):
                    failed.extend(asset_ids[index + 1:])
                    break
                continue
            try:
                self.state.set_favorite(aid, value)
            except Exception:  # noqa: BLE001
                log.warning("Couldn't keep the favourite in the database", exc_info=True)
        self.favoritesSet.emit(list(asset_ids), value, failed, error, view)

    @Slot(list)
    def trash_drive_paths(self, paths: list) -> None:
        """Move PC copies of Drive folders the user stopped syncing to the Recycle Bin. Only files that
        are exactly the synced version go; anything new or changed on this PC (not in iCloud yet, so
        its only copy) stays where it is, and you are told."""
        from .drive_engine import _is_link, through_link, windows_name_problem

        known = getattr(self, "_forgotten_drive_rows", None)
        self._forgotten_drive_rows = {}  # also when the answer was Keep or the check below fails
        drive = self.drive
        if not paths or not drive:
            return
        root = drive.root
        try:
            if drive.state.get_meta("root") != os.path.normcase(os.path.abspath(root)):
                raise SyncError(t("Drive folder is not available: {path}", path=root))
            drive._check_root(has_base=True)  # require the existing marker and its owner
            if known is None:
                known = drive.state.all()
        except Exception as exc:  # noqa: BLE001 - no reliable baseline: keep all local copies
            self.log("error", brief(exc))
            return

        def fail_walk(exc: OSError) -> None:
            # An unlisted subtree may hold the only copy. Abort before recycling anything.
            raise exc

        choice = DriveSelection(self.settings.drive_folders)
        for rel in paths:
            if (not rel or "" in rel.split("/") or windows_name_problem(rel, root)
                    or choice.wants_directory(choice.pc_path(rel, True))):
                continue  # synced again by the choice that was finally saved: never recycled
            target = root / rel
            if through_link(root, rel) or not target.is_dir():
                continue
            try:
                confirmed = []
                kept = 0
                keep_folders = False
                for dirpath, dirs, files in os.walk(target, onerror=fail_walk):
                    folder = Path(dirpath)
                    row = known.get(folder.relative_to(root).as_posix())
                    if row is None or not row.is_dir:
                        keep_folders = True  # an untracked empty folder can be someone's work too
                    for name in list(dirs):
                        if _is_link(folder / name):
                            dirs.remove(name)  # os.walk follows junctions on Windows
                            keep_folders = True
                    for name in files:
                        p = folder / name
                        row = known.get(p.relative_to(root).as_posix())
                        if (row is not None and not row.is_dir and not row.pending and row.etag
                                and row.hash and not _is_link(p) and drive._pc_has_synced_content(row, p)):
                            confirmed.append(p)
                        else:
                            kept += 1
                if not kept and not keep_folders:
                    drive._trash_local(target)
                    self.log("trash", t("Drive: moved to the Recycle Bin (no longer synced): {name}", name=rel), area="drive")
                    continue
                for p in confirmed:
                    drive._trash_local(p)
                if kept:
                    message = t("Drive: {name} is no longer synced; {n} files that aren't in iCloud were kept "
                                "on this PC", name=rel, n=kept)
                else:
                    message = t("Drive: kept local folders or links in {name}", name=rel)
                self.log("info", message, str(target))
            except (OSError, SyncError) as exc:
                self.log("error", t("Couldn't delete {name}: {error}", name=rel, error=brief(exc)))

    @Slot()
    def clear_activity(self) -> None:
        """The panel's Clear: the panel starts empty from here (also after a restart); the history
        itself stays for the Activity window."""
        if self.state:
            try:
                self.state.hide_activity_until_now()
            except sqlite3.Error as exc:
                self._storage_error(exc)

    def clear_history(self, through_id: int) -> None:
        """Activity → Clear history (confirmed): every entry up to the one the window showed last;
        anything newer that came meanwhile stays."""
        if self.state:
            try:
                self.state.clear_activity(through_id)
            except sqlite3.Error as exc:
                self._storage_error(exc)
                return
        self.historyCleared.emit()

    def restore_excluded(self) -> None:
        if self.state:
            try:
                self.state.clear_exclusions()
            except sqlite3.Error as exc:
                self._storage_error(exc)
                return
            self.log("info", t("Photos you deleted only on this PC will be downloaded again."))
        self.full_check()


def fmt_time(ts: str | None) -> str:
    if not ts:
        return t("never")
    try:
        dt = datetime.fromisoformat(ts).astimezone()
    except ValueError:
        return ts
    delta = datetime.now().astimezone() - dt
    secs = int(delta.total_seconds())
    if secs < 60:
        return t("just now")
    if secs < 3600:
        return t("{n} min ago", n=secs // 60)
    from PySide6.QtCore import QDateTime, QLocale, QTime

    loc = QLocale.system()  # dates and times as set in Windows' region settings
    if dt.date() == datetime.now().date():
        return t("today at {time}", time=loc.toString(QTime(dt.hour, dt.minute), QLocale.ShortFormat))
    qdt = QDateTime.fromSecsSinceEpoch(int(dt.timestamp()))
    return loc.toString(qdt, QLocale.ShortFormat)
