"""Tray application: wires the flyout, dialogs and the background worker together."""

from __future__ import annotations

import logging
import os
import sqlite3
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QCursor, QDesktopServices
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from . import auth, store
from .config import (APP_ID, APP_NAME, VERSION, LOG_FILE, Settings, migrate_private_files, set_start_with_windows,
                     starts_with_windows)
from .i18n import t
from .ui import theme
from .ui.dialogs import ask, inform, warn
from .state import account_key
from .ui.dialogs import FindMyDialog, FolderSetupDialog, LoginDialog, PendingDialog, SettingsDialog, UpdateDialog
from .ui.flyout import STATE_TITLES, Flyout
from .ui.glow import animations_on
from .ui.icons import app_icon, tray_icon
from .ui.notices import Notice, NoticeLog
from .ui.toast import Toasts
from .worker import SyncWorker

log = logging.getLogger("skyfold")


def setup_logging() -> None:
    migrate_private_files()
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    # Open on emit: a temporary sharing violation is handled by logging, and
    # the next message tries again without blocking startup or losing the filter.
    handler = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=2, encoding="utf-8", delay=True)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(_RedactEmails())  # Apple's error texts can contain the Apple ID: keep it out of the log
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    for noisy in ("urllib3", "pyicloud", "watchdog"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _prepare_profile() -> bool:
    """Don't open an empty sync database when the private folder couldn't be prepared."""
    while True:
        try:
            setup_logging()
            return True
        except OSError:
            if ask(None, APP_NAME,
                   t("Skyfold could not prepare its local data folder. Sync has not started. "
                     "Check folder permissions and free disk space, then try again."),
                   detail=str(LOG_FILE.parent), yes=t("Try again"), no=t("Close")) != QMessageBox.Yes:
                return False


_CRASH_FILE = None  # kept open: Python writes to it when the program itself crashes


def setup_crash_log() -> None:
    """If Skyfold ever crashes inside Qt or Windows (not a Python error, which goes to the log), the
    place where it happened is written to crash.log next to the log (function names, no content)."""
    global _CRASH_FILE
    import faulthandler
    from datetime import datetime

    path = LOG_FILE.parent / "crash.log"
    try:
        if path.exists() and path.stat().st_size > 300_000:
            path.unlink()
        _CRASH_FILE = open(path, "a", encoding="utf-8")
        _CRASH_FILE.write(f"--- Skyfold {VERSION} started {datetime.now():%Y-%m-%d %H:%M:%S} ---\n")
        _CRASH_FILE.flush()
        faulthandler.enable(file=_CRASH_FILE, all_threads=True)
    except Exception as exc:  # noqa: BLE001 - never stops Skyfold from starting
        log.warning("Crash log unavailable: %s", exc)


class _RedactEmails(logging.Filter):
    """Users attach the log to bug reports: never let an email address (the Apple ID), a cookie or a
    token into it."""

    import re as _re

    # Start only once per potential address. A long malformed address must not make
    # logging retry the same match at every character on the UI thread.
    _EMAIL = _re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
    _PHONE = _re.compile(r"\+\d[\d ]{7,16}\d")  # an Apple ID can be a phone number
    # whole header lines: every cookie on it, and bearer tokens
    _HEADER = _re.compile(r"(?im)\b((?:set-)?cookie\d?\s*:|authorization\s*:)[^\r\n]*")
    _HEX = _re.compile(r"\b[0-9a-fA-F]{32,}\b")  # cookie and token values written in hex
    # http.cookiejar quotes a bad cookie-file line in its error ("invalid Set-Cookie3 format file
    # '<file>': '<line>'"), whatever the value looks like: keep only what kind of error it was
    _BAD_COOKIE = _re.compile(r"(?i)((?:invalid|bad)\b[^\r\n]{0,40}?cookie[^\r\n]{0,80}?(?:file|format)(?:\s+file)?\b)"
                              r"[^\r\n]*")
    # Keep ordinary prose ("change token: unchanged") readable. A quoted value can
    # include spaces, separators, apostrophes and escaped quotes, or end at truncation.
    _KEYED = _re.compile(
        r"""(?i)(\b(?:x-apple-[\w-]{1,40}|scnt|(?:\w{1,20}[_-]){0,3}token|session[_-]?id|password|dsid"""
        r"""|(?:dsweb)?authToken|(?:access|trust|session|refresh)Token|authorization|(?:set-)?cookie\d?"""
        r"""|(?:full|first|last|display)_?name)["']?[ \t]*(?:=|:(?=[ \t]*["'0-9]))[ \t]*)"""
        r"""(?:"(?:\\[^\r\n]|[^"\\\r\n])*"?|'(?:\\[^\r\n]|[^'\\\r\n])*'?|[^\r\n;,&]+)"""
    )
    _SESSION_FILE = _re.compile(r"(?i)([\\/]session[\\/])[^\\/\s'\"]+")
    _LONG = _re.compile(r"[\w+/=-]{80,}")  # a long token-like run of characters
    known: set[str] = set()  # the Apple ID as typed and as pyicloud spells it in file names

    @classmethod
    def remember(cls, apple_id: str) -> None:
        if apple_id:
            cls.known = {apple_id, "".join(ch for ch in apple_id if ch.isalnum() or ch == "_")}

    @classmethod
    def clean(cls, text: str) -> str:
        if len(text) > 20_000:
            text = text[:20_000] + " …"
        for word in cls.known:
            if len(word) >= 5 and word in text:
                text = text.replace(word, "<apple-id>")
        if "@" in text:
            text = cls._EMAIL.sub("<apple-id>", text)
        text = cls._PHONE.sub("<apple-id>", text)
        text = cls._HEADER.sub(r"\1 <redacted>", text)
        text = cls._KEYED.sub(r"\1<redacted>", text)
        text = cls._SESSION_FILE.sub(r"\1<redacted>", text)
        text = cls._HEX.sub("<redacted>", text)
        text = cls._BAD_COOKIE.sub(r"\1<redacted>", text)

        def long(m):
            s = m.group(0)
            mixed = any(c.isdigit() for c in s) and any(c.islower() for c in s) and any(c.isupper() for c in s)
            return "<redacted>" if mixed else s

        return cls._LONG.sub(long, text)

    @staticmethod
    def _foreign(record: logging.LogRecord) -> str:
        """A record written by another library (pyicloud, requests…). Its wording can't be trusted:
        Apple's answers end up in messages, in format arguments and in exceptions used as the
        message. Kept: the library's own format string (code, not data) with numbers; every other
        argument is blanked; anything else is withheld. Always with the place it came from."""
        from .safelog import describe

        def safe(value: object) -> object:
            if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
                return value
            if isinstance(value, BaseException):
                return describe(value, frames=0)
            return "…"

        msg, args, text = record.msg, record.args, None
        if isinstance(msg, BaseException):
            text = describe(msg, frames=0)
        elif isinstance(msg, str) and args:
            try:
                if isinstance(args, dict):
                    text = msg % {k: safe(v) for k, v in args.items()}
                else:
                    text = msg % tuple(safe(a) for a in (args if isinstance(args, tuple) else (args,)))
            except (TypeError, ValueError, KeyError):
                text = None
        if text is None:  # one finished string (or something odd): no telling what is in it
            text = "(message withheld: it may contain Apple's answer)"
        if record.exc_info and record.exc_info[1] is not None:
            text += f" | {describe(record.exc_info[1], frames=8)}"
        return f"{text} [{record.name}, {record.filename}:{record.lineno}]"

    def filter(self, record: logging.LogRecord) -> bool:
        from .safelog import brief, describe

        if record.name != "skyfold" and not record.name.startswith("skyfold."):
            record.msg = self._foreign(record)
            record.args, record.exc_info, record.exc_text = (), None, None
        elif isinstance(record.msg, BaseException):  # an error used as the message itself
            record.msg, record.args = brief(record.msg), ()

        # An error handed to the log is written as safelog describes it, never with Apple's text
        if isinstance(record.args, tuple) and any(isinstance(a, BaseException) for a in record.args):
            record.args = tuple(brief(a) if isinstance(a, BaseException) else a for a in record.args)
        if record.exc_info and record.exc_info[1] is not None:  # no traceback text (messages are in it)
            record.msg = f"{record.getMessage()} | {describe(record.exc_info[1], frames=8)}"
            record.args, record.exc_info, record.exc_text = (), None, None
        text = record.getMessage()
        clean = self.clean(text)
        if clean != text:
            record.msg, record.args = clean, ()
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = self.clean(record.exc_text)
        return True


_MUTEX = None

# How long Quit waits for work the sync worker had already started (a file on its way) once it has
# been told to stop. The windows keep answering meanwhile. An update waits this long for the worker to
# come to rest before it is handed to the installer; if it doesn't, the update is put off instead.
QUIT_WAIT = 30.0
UPDATE_WAIT = 30.0


def _when(ready, seconds: float, then, late) -> None:
    """Call then() as soon as ready() is true, or late() if it still isn't after `seconds`. Never
    blocks: it looks again from the event loop every 50 ms, so the windows stay responsive."""
    import time

    deadline = time.monotonic() + seconds

    def look() -> None:
        if ready():
            then()
        elif time.monotonic() >= deadline:
            late()
        else:
            QTimer.singleShot(50, look)

    look()


POOL_WAIT = 5  # seconds a background request (Find My, sign-in, the update) may still take at Quit


def _exit_now() -> None:
    """Leave although the sync worker is still inside a request that doesn't end. Going through Qt's
    normal exit would tear its thread down while it runs (a crash); this ends the process like a
    power cut instead, which every file Skyfold writes is made for: the databases are SQLite (a
    change that wasn't finished is rolled back when they are next opened), settings and pages are
    written under another name and renamed, and a file half downloaded is a .skyfold-tmp- file that a
    later sync removes."""
    logging.shutdown()  # (the log's last lines reach the file)
    os._exit(0)


def _single_instance_mutex(name: str):
    """A named mutex per Windows user: the one sure "already running" signal (two quick launches can
    both open the pipe). Returns the handle, None where unavailable, or False if another one holds it."""
    if sys.platform != "win32":
        return None
    import ctypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    handle = k32.CreateMutexW(None, False, "Local\\" + name.replace("\\", "-"))
    if handle and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return False
    return handle


def _instance_name() -> str:
    """One Skyfold per Windows user; the name includes the user so nobody else can take it."""
    import getpass

    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = "user"
    return f"{APP_ID}-{''.join(c for c in user if c.isalnum()) or 'user'}"


class Requests(QObject):
    """Signals into the worker; Qt queues them onto the worker thread automatically."""

    syncNow = Signal(bool)
    applySettings = Signal(object, bool, bool)  # settings, reset photos state, reset drive state
    setApi = Signal(object)
    signOut = Signal()
    resolvePending = Signal(str, list)
    restoreExcluded = Signal()
    fullCheck = Signal()
    clearActivity = Signal()
    clearHistory = Signal(int)  # Activity → Clear history, through this entry id
    trashDrivePaths = Signal(list)
    setFavorites = Signal(list, bool, int, int)  # asset ids, favourite, account generation, window


def _release_dialog(controller, key, dlg) -> None:
    """Release a finished tray dialog, including children with running timers.
    A later window may have taken its place in the meantime."""
    if controller._dialogs.get(key) is dlg:
        controller._dialogs.pop(key, None)
    dlg.deleteLater()


def _close_stale_settings(controller) -> None:
    """The account changed: windows still open show the previous one's settings, devices and waiting
    deletions. They are closed; nothing in them may be applied to the new account."""
    for key in ("settings", "findmy", "pending", "activity", "notes", "bookmarks", "photos"):
        dlg = getattr(controller, "_dialogs", {}).pop(key, None)  # also cancels a delayed show()
        if dlg is not None:
            try:
                if key in ("notes", "bookmarks", "photos"):
                    dlg.clear()  # a normal close retains the last view or a thumbnail cache
                else:
                    if key == "settings":
                        dlg.discard_changes()
                    dlg.close()
                    if key in ("settings", "pending"):
                        dlg.deleteLater()  # even before the delayed show, when close emits no finished
            except RuntimeError:
                pass  # already destroyed


def _may_read_library(controller) -> bool:
    """A remembered email is also present after Sign out. It alone never unlocks local data."""
    apple_id = getattr(controller.settings, "apple_id", "")
    state = controller.worker.state
    if getattr(controller.worker, "_settings_waiting", None):
        return False
    try:
        return bool(apple_id and not auth.signed_out() and state is not None and state.belongs_to(apple_id))
    except sqlite3.Error:
        return False  # the owner cannot be verified while the database is unavailable


def _photos_context(controller):
    """Capture the current selection on the UI thread. The reader must verify it before use."""
    s, w = controller.settings, controller.worker
    if (not s.apple_id or auth.signed_out() or not s.photos_dir_confirmed or w.state is None
            or getattr(w, "_settings_waiting", None) or not w.settings.photos_dir_confirmed
            or Path(s.photos_dir) != Path(w.settings.photos_dir)):
        return None
    return w.state, Path(s.photos_dir), account_key(s.apple_id)


def _notice_log(apple_id: str) -> NoticeLog:
    """An old bell file may outlive a failed Clear, a sign-out or portable settings."""
    from contextlib import closing

    from . import config

    owner = account_key(apple_id) if apple_id and not auth.signed_out() else ""

    def accepted() -> bool:
        # Only the first read of an earlier release's unmarked file needs this check.
        if not owner:
            return False
        try:
            uri = config.STATE_DB.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=0)) as db:
                return db.execute("SELECT value FROM meta WHERE key='account'").fetchone() == (owner,)
        except (OSError, sqlite3.Error):
            return False

    return NoticeLog(config.PRIVATE_DIR / "notifications.json", owner=owner, accept_legacy=accepted)


def _ui_api(controller):
    """A completed sign-in can precede the worker's handover by a whole slow request."""
    if auth.signed_out():
        return None
    api = getattr(controller, "_login_api", None) or getattr(controller.worker, "api", None)
    if api is None or not auth.is_current(api):
        return None
    name = getattr(api, "account_name", None)
    settings = getattr(controller, "settings", None)
    if name and settings is not None and account_key(str(name)) != account_key(settings.apple_id or ""):
        return None
    return api


def _load_icloud_library() -> None:
    """Import the iCloud library (pyicloud and pydantic, which loads a compiled module) on the UI
    thread before the worker starts. Otherwise the worker thread imports it while the UI thread is
    building the panel; a crash at start-up was once seen right there."""
    try:
        import pyicloud  # noqa: F401
        import pyicloud.session  # noqa: F401
        import pyicloud.exceptions  # noqa: F401
    except Exception as exc:  # noqa: BLE001 - the worker reports a real problem when it signs in
        log.info("iCloud library not loaded ahead: %s", type(exc).__name__)


def _fit_to_screen(win) -> None:
    """A window opened for the first time is never larger than the screen it opens on (a 1366 × 720
    screen at 125 % has 1093 × 576 to give; Photos asks for 1280 × 820)."""
    if getattr(win, "_fitted", False) or win.isVisible():
        return
    win._fitted = True
    screen = win.screen() or QApplication.primaryScreen()
    if screen is None:
        return
    room = screen.availableGeometry()
    w, h = min(win.width(), room.width() - 24), min(win.height(), room.height() - 24)
    if (w, h) != (win.width(), win.height()):
        win.resize(max(w, win.minimumWidth()), max(h, win.minimumHeight()))


def _startup_settings() -> Settings | None:
    """Never start the worker or the update timer with defaults after a failed read."""
    from . import config

    while True:
        try:
            try:
                return Settings.load(strict=True)
            except config.DamagedSettings as damaged:
                if ask(None, APP_NAME,
                       t("The settings file is damaged. Keep a copy in the same folder and start with new "
                         "settings? You will need to choose your folders again. Close to leave the file as it is."),
                       detail=str(config.SETTINGS_FILE), yes=t("Back up and reset"), no=t("Close"),
                       danger=True) != QMessageBox.Yes:
                    return None
                backup = damaged.back_up()
                if backup is None:
                    continue  # repaired while the question was open
                fresh = Settings()
                fresh.save()
                inform(None, APP_NAME, t("Your previous settings file is saved at {path}.", path=backup))
                return fresh
        except OSError:
            if ask(None, APP_NAME,
                   t("Skyfold could not open or save its settings. Sync has not started. Check access to the "
                     "file and free disk space, then try again."),
                   detail=str(config.SETTINGS_FILE), yes=t("Try again"), no=t("Close")) != QMessageBox.Yes:
                return None


class Controller(QObject):
    """Lives on the UI thread. Being a QObject matters: worker signals connected to its
    methods are queued onto the UI thread instead of running inside the worker thread."""

    def __init__(self, app: QApplication, settings: Settings | None = None) -> None:
        super().__init__()
        self.app = app
        self.settings = settings if settings is not None else Settings.load()
        self.c = theme.palette(self.settings.theme)
        app.setStyleSheet(theme.use_app_theme(self.c))
        app.setPalette(theme.qpalette(self.c))
        app.setWindowIcon(app_icon())
        self.state = "idle"
        self._spin = 0
        self._dialogs: dict[str, object] = {}
        self._notes_account = self.settings.apple_id  # whose notes a Notes window may show
        self._pending = None
        self.server = None  # single-instance server, set by main()

        # worker thread
        self.thread = QThread()
        self.worker = SyncWorker(self.settings)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.start)
        self.req = Requests()
        self.req.syncNow.connect(self.worker.sync_now)
        self.req.applySettings.connect(self.worker.apply_settings)
        self.req.setApi.connect(self.worker.set_api)
        self.req.signOut.connect(self.worker.sign_out)
        self.req.resolvePending.connect(self.worker.resolve_pending)
        self.req.restoreExcluded.connect(self.worker.restore_excluded)
        self.req.fullCheck.connect(self.worker.full_check)
        self.req.clearActivity.connect(self.worker.clear_activity)
        self.req.clearHistory.connect(self.worker.clear_history)
        self.req.trashDrivePaths.connect(self.worker.trash_drive_paths)
        self.req.setFavorites.connect(self.worker.set_favorites)

        # UI
        self.flyout = Flyout(self.c)
        _RedactEmails.remember(self.settings.apple_id)  # kept out of the log in every spelling
        self.flyout.set_account("" if auth.signed_out() else self.settings.apple_id)
        self.flyout.set_paused(self.settings.paused)
        from .ui import icons

        icons.TRAY_STYLE = self.settings.tray_icon  # (the blue logo, or white / black by the taskbar)
        self.tray = QSystemTrayIcon(tray_icon("idle"))
        self.tray.setToolTip(APP_NAME)
        self.tray.activated.connect(self._on_tray)
        self.tray.messageClicked.connect(self._on_message_clicked)
        self._build_menu()
        self.tray.show()
        self.toasts = Toasts(self.c, anchor=self.tray.geometry)  # Skyfold's own notification cards
        # the notifications, for the panel's bell: kept beside the sync database, so a restart or an
        # update doesn't empty the list (Clear, or signing out, does)
        self.notices = _notice_log(self.settings.apple_id)
        self.flyout.attach_notices(self.notices, self._notice_action)

        self.anim = QTimer()
        self.anim.setInterval(120)
        self.anim.timeout.connect(self._animate)
        self.clock = QTimer()
        self.clock.setInterval(30_000)
        self.clock.timeout.connect(self.flyout.refresh_times)
        self.clock.start()
        try:
            app.styleHints().colorSchemeChanged.connect(self._on_theme_changed)
        except AttributeError:  # Qt < 6.5
            pass
        # Windows keeps the taskbar's light or dark apart from the apps' (Personalisation -> Colours ->
        # Custom), and Qt only reports the apps': the tray mark follows the taskbar by looking now and then.
        from .ui.icons import taskbar_is_light

        self._taskbar_light = taskbar_is_light()
        self.taskbar_watch = QTimer()
        self.taskbar_watch.setInterval(3000)
        self.taskbar_watch.timeout.connect(self._check_taskbar)
        self.taskbar_watch.start()

        w, f = self.worker, self.flyout
        # Everything the worker emits touches widgets, so it must run on the UI thread:
        # every connection is explicitly queued, and only to UI-thread QObjects.
        q = Qt.QueuedConnection
        w.errorAreas.connect(self.flyout.set_error_areas, q)  # (before the state it belongs to)
        w.stateChanged.connect(self._on_state, q)
        w.progress.connect(self._on_progress, q)
        w.activity.connect(self._on_activity, q)
        w.statsChanged.connect(self._on_stats, q)
        w.pendingChanged.connect(self._on_pending, q)
        w.notify.connect(self._notify, q)
        w.favoritesSet.connect(self._favorites_set, q)
        w.accountChanged.connect(f.set_account, q)
        w.folderChoiceRequired.connect(self._on_folder_choice_required, q)
        w.activityForgotten.connect(f.forget_activity, q)
        w.accountChanged.connect(self._forget_login_api, q)
        w.accountChanged.connect(self._on_account_changed, q)  # a method, never a lambda: see _on_account_changed
        f.syncNow.connect(lambda: self.req.syncNow.emit(True))
        f.clearActivity.connect(lambda: self.req.clearActivity.emit())
        # Cancel must not wait in the busy worker's queue: set the flag right here.
        f.cancelSync.connect(lambda: self.worker.cancel())
        f.openFolder.connect(lambda: self.open_folder("photos"))
        f.togglePause.connect(self.toggle_pause)
        f.openSettings.connect(lambda: self.open_settings(0))
        f.login.connect(self.open_login)
        f.reviewPending.connect(self.open_pending)
        f.setup.connect(self.open_setup)
        f.serviceClicked.connect(self._on_service)
        f.folderClicked.connect(self.open_folder)
        f.findMy.connect(self.open_find_my)
        f.allActivity.connect(self.open_activity)
        f.openUpdate.connect(self.open_update)

        # New versions: asked a minute after start, then once a day (Settings can turn it off). Only
        # the installed app asks by itself (not when run from source, e.g. by the tests). The timers
        # belong to the panel: they end with it. The Microsoft Store's copy never asks: the Store
        # updates it.
        self._release = None
        self._last_msg: str | None = None  # what the last tray message was about (its click opens that)
        self.update_clock = QTimer(f)
        self.update_clock.setInterval(24 * 3600 * 1000)
        self.update_clock.timeout.connect(lambda: self.check_updates(False))
        if getattr(sys, "frozen", False) and "--selftest" not in sys.argv and not store.packaged():
            QTimer.singleShot(60_000, f, lambda: self.check_updates(False))
            self.update_clock.start()

        _load_icloud_library()  # here, before the worker thread imports it at the same time as the UI
        self.thread.start()

    # plumbing ---------------------------------------------------------------
    def _build_menu(self) -> None:
        from .ui.menus import OPTIONAL, Menu

        # in the tray panel's language (see ui/menus.py): a header with the app's tile and the sync
        # status, then the items in groups, on the panel's see-through material. It opens where the
        # panel opens (ui/placement.py) and takes a new theme by itself (refresh_palette reaches it:
        # it is a window of its own)
        m = Menu(self.c, tray=True)
        self.m_status = m.header(APP_NAME, t("Everything is in sync"))
        # pending deletions: the menu asks for the decision too, not only the panel (design review, finding 6)
        self.m_review = m.add("trash", t("Review deletions…"), self.open_pending)
        self.m_review.setVisible(False)
        m.addSeparator()
        m.add("window", t("Show"), lambda: self.flyout.show_at(self.tray.geometry()))
        m.add("sync", t("Sync now"), lambda: self.req.syncNow.emit(True))
        m.add("search", t("Full library check"), lambda: self.req.fullCheck.emit()).setProperty(OPTIONAL, True)
        self.m_pause = m.add("pause", t("Pause"), self.toggle_pause)
        m.addSeparator()
        m.add("photo", t("Photos"), self.open_photos_or_folder)
        self.m_services = {
            "drive": m.add("folder", t("iCloud Drive"), lambda: self._on_service("drive")),
            "notes": m.add("note", t("Notes"), self.open_notes),
            "bookmarks": m.add("bookmark", t("Bookmarks"), self.open_bookmarks),
        }
        m.add("pin", t("Find My devices…"), self.open_find_my)
        m.addSeparator()
        m.add("gear", t("Settings…"), self.open_settings)
        m.add("file", t("Open log"), self.open_log).setProperty(OPTIONAL, True)
        m.addSeparator()
        m.add("power", t("Quit"), self.quit, tone="danger")
        self.menu = m
        self._sync_services()
        self.tray.setContextMenu(m)
        self._sync_pause_label()

    def _sync_services(self) -> None:
        """Use the accepted Settings immediately, even while a worker pass uses the old choices."""
        if not hasattr(self, "m_services"):
            return  # tray not built yet
        self.menu.panel_shortcuts = []
        for key, action in self.m_services.items():
            enabled = getattr(self.settings, key + "_enabled")
            action.setVisible(enabled)
            if enabled:
                self.menu.panel_shortcuts.append(action)
        self._on_stats(getattr(self.flyout, "_stats", {}))

    def _sync_pause_label(self) -> None:
        self.m_pause.setText(t("Resume syncing") if self.settings.paused else t("Pause"))
        if hasattr(self.menu, "set_glyph"):
            self.menu.set_glyph(self.m_pause, "play" if self.settings.paused else "pause")

    # events -------------------------------------------------------------------
    def _on_tray(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            # the click itself: the panel opens centred on it, exactly where the right-click menu
            # does (the tray icon's rectangle only stands in when nothing was clicked)
            # (opened from the keyboard, Win+B then Enter, the pointer may be anywhere: the icon then)
            click, icon = QCursor.pos(), self.tray.geometry()
            near = icon.isValid() and not icon.isEmpty() and icon.adjusted(-32, -32, 32, 32).contains(click)
            self.flyout.toggle(click if near or not icon.isValid() or icon.isEmpty() else icon)

    def _on_message_clicked(self) -> None:
        if self._last_msg == "update" and self._release is not None:
            self.open_update()
        elif self.state == "setup":
            self.open_setup()
        elif self.state == "auth":
            self.open_login()
        elif self._pending:
            self.open_pending()
        else:
            self.flyout.show_at(self.tray.geometry())

    def _on_state(self, state: str, text: str) -> None:
        self.state = state
        self.flyout.set_state(state, text)
        title = STATE_TITLES.get(state, state)
        if state == "idle" and text and text.rstrip(".") != t("Everything is in sync.").rstrip("."):
            # a pass that ended for a reason ("Sync stopped.", uploads waiting): the menu says so too
            first = text.split(". ")[0].rstrip(".")
            title = first if len(first) <= 48 else first[:47].rstrip() + "…"
        waiting = state == "idle" and getattr(self, "_pending", None)
        if waiting:  # one answer in the panel, the menu and the tooltip (design review, finding 6)
            title = t("Waiting for your OK")
            text = ""
        self.m_status.setText(title)
        review = getattr(self, "m_review", None)
        if review is not None:
            review.setVisible(bool(getattr(self, "_pending", None)) and state not in ("auth", "setup"))
        menu = getattr(self, "menu", None)
        if hasattr(menu, "set_state"):  # the header's line in the state's colour, as on the panel
            plain = state != "idle" or title == STATE_TITLES.get("idle")
            menu.set_state("attention" if waiting else state if plain else "note")
        self.tray.setToolTip(f"{APP_NAME}\n{text or title}"[:120])
        if state == "syncing":
            if not animations_on():  # Windows' animation effects are off: the syncing mark stands still
                self.anim.stop()
                self.tray.setIcon(tray_icon("syncing"))
            elif not self.anim.isActive():
                self.anim.start()
        else:
            self.anim.stop()
            self.tray.setIcon(tray_icon("paused" if self._pending and state == "idle" else state))

    def _check_taskbar(self) -> None:
        from .ui.icons import taskbar_is_light

        light = taskbar_is_light()
        if light != self._taskbar_light:
            self._taskbar_light = light
            self._on_state(self.state, self.flyout.state_text)

    def _on_theme_changed(self, *_args) -> None:
        self.c = theme.palette(self.settings.theme)
        self.app.setStyleSheet(theme.use_app_theme(self.c))
        self.app.setPalette(theme.qpalette(self.c))
        self.flyout.apply_palette(self.c)
        self.toasts.apply_palette(self.c)
        from .ui.dialogs import refresh_palette

        refresh_palette(self.c, skip=(self.flyout,))  # open Settings, Find My, … too
        # the tray mark is black or white depending on the taskbar colour
        # (the worker's own words, not what the card shows now: that may be the progress numbers, and
        # the description above them was replaced by a plain "Syncing…")
        QTimer.singleShot(500, lambda: self._on_state(self.state, self.flyout.state_text))

    def _on_progress(self, done, total, text: str) -> None:
        self.flyout.set_progress(int(done), int(total), text)

    def _on_activity(self, ts: str, kind: str, text: str, target: str, area: str, pass_id: str) -> None:
        if _may_read_library(self):
            self.flyout.add_activity(ts, kind, text, target, area, pass_id)

    def _on_stats(self, stats: dict) -> None:
        # Late stats from a slow sync must never re-enable a shortcut switched off in Settings.
        visible = dict(stats) if _may_read_library(self) else {}
        for key in self.m_services:
            if getattr(self.settings, key + "_enabled"):
                visible[key + "_enabled"] = True
            else:
                # Drop the old counts and timestamps too. The next account
                # starts with an empty panel until its own data is ready.
                for name in tuple(visible):
                    if name.startswith(key + "_"):
                        visible.pop(name)
        self.flyout.set_stats(visible)

    def _animate(self) -> None:
        self._spin = (self._spin + 1) % 8
        self.tray.setIcon(tray_icon("syncing", self._spin))

    def _on_pending(self, pending) -> None:
        if pending and not _may_read_library(self):
            return
        self._pending = pending
        self.flyout.set_pending(pending)
        if self.state != "syncing":
            self._on_state(self.state, self.flyout.state_text)

    def _notify(self, title: str, text: str) -> None:
        if auth.signed_out():
            return  # queued just before signing out
        important = title in (t("Sign-in required"), t("Confirmation needed"), t("iCloud Drive is off"))
        if self.settings.notifications or important:
            self._show_notice(title, text, **self._notice_look(title, text))

    @staticmethod
    def _notice_counts(text: str, *counted: str) -> bool:
        """Whether a "… synced" notification's text counts any of these ("Downloaded: {n}", …). The
        worker writes its parts with the same translations, so their beginnings are looked for."""
        starts = [t(part, n=0).split("0")[0].strip() for part in counted]  # ("Downloaded:" / "Preuzeto:")
        return any(start and start in text for start in starts)

    def _notice_look(self, title: str, text: str = "") -> dict:
        """The tile, colour and buttons (keys of _notice_action) of one of the worker's notifications.
        "Show in folder" is offered only when a file came: after a sync that only deleted, there is
        nothing left to show (the card and the bell's list both take their buttons from here)."""
        if title == t("Photos synced"):
            came = self._notice_counts(text, "Downloaded: {n}")
            return {"icon": "photo", "actions": ("open_photos", "folder_photos") if came else ("open_photos",)}
        if title == t("Your photos are on this PC"):
            return {"icon": "photo", "actions": ("open_photos", "folder_photos")}
        if title == t("iCloud Drive synced"):  # (an uploaded file is still in the folder too)
            came = self._notice_counts(text, "Downloaded: {n}", "Uploaded: {n}")
            return {"icon": "folder", "actions": ("folder_drive",) if came else ()}
        if title == t("iCloud Drive is ready"):
            return {"icon": "folder", "actions": ("folder_drive",)}
        if title == t("Sign-in required"):
            return {"icon": "error", "tone": "err", "actions": ("sign_in",)}
        if title == t("Confirmation needed"):
            return {"icon": "trash", "tone": "warn", "actions": ("review",)}
        return {}

    def _notice_action(self, key: str):
        """A notification button: (label, what it does, whether it still applies now), or None."""
        return {
            "open_photos": (t("Open"), lambda: self._on_service("photos"), True),
            "folder_photos": (t("Show in folder"), lambda: self.open_folder("photos"), True),
            "folder_drive": (t("Show in folder"), lambda: self.open_folder("drive"), self.settings.drive_enabled),
            "sign_in": (t("Sign in"), self.open_login, self.state == "auth"),
            "review": (t("Review"), self.open_pending, bool(self._pending)),
            "update": (t("What's new"), self.open_update, self._release is not None),
        }.get(key)

    def _show_notice(self, title: str, text: str, *, icon: str = "cloud", tone: str | None = None,
                     actions: tuple[str, ...] = (), on_click=None, timeout: int = 6000,
                     about: str | None = None) -> None:
        """A notification in the style chosen in Settings: Skyfold's own card, or Windows' own. Either
        way it is kept for the panel's bell (also when Windows asked for quiet and no card appeared).
        actions: keys of _notice_action. about: what a click on Windows' notification opens
        ("update"; None: what needs attention)."""
        self._last_msg = about
        self.notices.add(Notice(title, text, icon, tone, tuple(actions)))
        if self.settings.notification_style == "windows":
            self.tray.showMessage(title, text, app_icon(), timeout)
            return
        images: list[str] = []
        if icon == "photo" and self._notice_counts(text, "Downloaded: {n}"):
            # the photos this sync brought, newest first, small on the card (only for downloads: a card
            # about deletions never shows some other photo)
            from .ui.panel_parts import Thumbs

            images = [r.target for r in self.flyout._activity_rows()
                      if r.kind == "download" and r.target and Thumbs.wanted(r.target)
                      and Path(r.target).is_file()][:3]
        buttons = []
        for key in actions:
            found = self._notice_action(key)
            if not found:
                continue
            if key == "folder_photos" and images:  # its folder, with the newest new photo selected
                from .ui.flyout import reveal

                buttons.append((found[0], lambda target=images[0]: reveal(target)))
            else:
                buttons.append((found[0], found[1]))
        self.toasts.show(title, text, icon=icon, tone=tone, actions=buttons,
                         on_click=on_click or self._on_message_clicked, timeout=timeout, images=images)

    # updates ------------------------------------------------------------------
    def check_updates(self, manual: bool = False) -> None:
        """Ask GitHub for the latest release (only "Skyfold/<version>" is sent). manual: the user asked.
        The Microsoft Store's copy is updated by the Store: its page there opens instead."""
        if store.packaged():
            if manual:
                store.open_link(store.store_page())
            return
        if not manual and not self.settings.check_updates:
            return
        from . import updater
        from .ui.dialogs import run_async

        def done(rel) -> None:
            if rel is None:
                fail(t("GitHub didn't return a usable Skyfold release. Try again later."))
                return
            if not updater.is_newer(rel.version):
                self._release = None
                self.flyout.set_update(None)
                if manual:
                    inform(None, APP_NAME, t("You have the latest version of Skyfold ({version}).", version=VERSION))
                return
            self._release = rel
            self.flyout.set_update(rel.version)
            log.info("Update: Skyfold %s is available", rel.version)
            if manual:
                self.open_update()
            elif self.settings.update_told != rel.version:  # told once per version
                self.settings.update_told = rel.version
                Controller._save_or_retry(self)
                self._show_notice(t("Update available"),
                                  t("Skyfold {version} is available. Click to see what's new.", version=rel.version),
                                  icon="download", actions=("update",),
                                  on_click=self.open_update, timeout=8000, about="update")

        def fail(msg: str) -> None:
            log.info("Update check failed: %s", msg)
            if manual:
                warn(None, APP_NAME, t("Couldn't check for updates: {error}", error=msg))

        self._update_task = run_async(updater.latest_release, done, fail)

    def open_update(self) -> None:
        if self._release is None:
            return
        from . import updater

        dlg = UpdateDialog(self._release, updater.can_install())
        dlg.ready.connect(lambda new: Controller._install_update(self, dlg, new))
        self._show_dialog("update", dlg)

    def _install_update(self, dlg, new) -> None:
        """The new version is downloaded and checked. It is handed to the installer (which swaps the
        files once Skyfold has closed) only when the sync worker has come to rest: the running round is
        stopped like Stop does, and what it had started gets UPDATE_WAIT seconds to end. If it is still
        busy then, nothing is handed over: this version keeps running and syncing, and the window says
        so. Never blocks the windows while it waits."""
        from . import updater

        worker = getattr(self, "worker", None)  # (none for a test double of the controller)

        def at_rest() -> bool:
            return getattr(dlg, "_cancel", False) or worker is None or not worker.working()

        def hand_over() -> None:
            if getattr(dlg, "_cancel", False):
                updater.discard(new)
                log.info("Update: the window was closed while waiting; not installed")
                return
            if worker is not None:
                worker._closing = True  # from here on nothing new starts (a round beginning now ends at once)
                if worker.working():  # one began in that very moment: put off like any busy worker
                    worker._closing = False
                    return put_off()
            try:
                updater.start_install(new)
            except Exception as exc:  # noqa: BLE001
                from .safelog import brief, describe

                if worker is not None:
                    worker._closing = False  # this version keeps running: it syncs on
                updater.discard(new)
                log.error("Update couldn't be started: %s", describe(exc))
                dlg.install_failed(t("The update couldn't be done: {error}", error=brief(exc)))
                warn(dlg, APP_NAME, t("The update couldn't be done: {error}", error=brief(exc)))
                return
            self.quit()

        def put_off() -> None:
            updater.discard(new)
            if getattr(dlg, "_cancel", False):
                return
            log.warning("Update put off: the sync worker was still busy after %d s", UPDATE_WAIT)
            dlg.install_failed(t("Skyfold is still finishing a transfer, so the update isn't installed yet. "
                                 "Try again in a moment."))
            req = getattr(self, "req", None)
            if req is not None:
                req.syncNow.emit(False)  # the round stopped for the update is taken up again

        if worker is not None and not getattr(dlg, "_cancel", False):
            worker.cancel()
        _when(at_rest, UPDATE_WAIT, hand_over, put_off)

    # actions --------------------------------------------------------------------
    def open_folder(self, which: str = "photos") -> None:
        p = Path({"drive": self.settings.drive_dir, "notes": self.settings.notes_dir}.get(which, self.settings.photos_dir))
        try:
            p.mkdir(parents=True, exist_ok=True)
            if QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))):
                return
        except (OSError, ValueError):
            pass
        warn(None, APP_NAME, t("Couldn't open the folder. Check that it is available: {path}", path=p))

    def _on_service(self, which: str) -> None:
        """Click on a service row: open its folder, or Settings when the service is off."""
        if which == "drive" and not self.settings.drive_enabled:
            self.open_settings(page="drive")
        elif which == "notes":
            self.open_notes()
        elif which == "bookmarks":
            self.open_bookmarks()
        elif which == "photos" and self.settings.photos_window:
            self.open_photos()
        else:
            self.open_folder(which)

    def open_bookmarks(self) -> None:
        from shiboken6 import isValid

        if not self.settings.bookmarks_enabled:
            self.open_settings(page="bookmarks")
            return
        if not self.settings.apple_id or auth.signed_out():
            self.open_login()
            return
        old = self._dialogs.get("bookmarks")
        from .organizer import Organizer
        from .ui.bookmarks_window import BookmarksWindow

        try:
            if not _may_read_library(self):
                raise PermissionError
            if old is not None and isValid(old):
                self._show_dialog("bookmarks", old)
                return
            win = BookmarksWindow(palette=self.c, organizer=Organizer(expected_account=self.settings.apple_id))
        except (OSError, ValueError, sqlite3.Error):
            self._close_bookmarks()
            warn(None, t("Bookmarks"), t("Skyfold could not open your bookmarks. Check your account and try again."))
            return

        def gone(*_args) -> None:
            if self._dialogs.get("bookmarks") is win:
                self._dialogs.pop("bookmarks", None)

        win.finished.connect(gone)
        win.destroyed.connect(gone)
        self._show_dialog("bookmarks", win)

    def _close_bookmarks(self) -> None:
        from shiboken6 import isValid

        win = getattr(self, "_dialogs", {}).pop("bookmarks", None)
        if win is not None and isValid(win):
            win.clear()

    def _notes_source(self):
        """(Notes database, Notes folder) for the Notes window, or None when Notes isn't set up here."""
        state = self.worker.notes_state
        if not self.settings.notes_enabled or state is None or not _may_read_library(self):
            return None  # after Sign out the notes stay in their folder, but Skyfold doesn't show them
        root = Path(self.settings.notes_dir)
        try:
            last = state.get("root")
        except sqlite3.Error:
            return None
        if last is not None and Path(last) != root:
            return None  # the list is still of another Notes folder (until the next sync)
        return state, root

    def open_notes(self) -> None:
        """Read the notes inside Skyfold (Settings when Notes is off)."""
        from shiboken6 import isValid

        if not self.settings.notes_enabled:
            self.open_settings(page="notes")
            return
        if auth.signed_out():
            self.open_login()  # the notes of whoever signed out aren't shown until someone signs in
            return
        old = self._dialogs.get("notes")
        if old is not None and isValid(old) and old.isVisible():
            self._show_dialog("notes", old)  # brought to the front
            return
        from .ui.notes_window import NotesWindow

        win = NotesWindow(self.c, self._notes_source)

        def gone(*_args, w=win) -> None:  # closed: Skyfold keeps no reference to it (only to a newer one)
            if self._dialogs.get("notes") is w:
                self._dialogs.pop("notes", None)

        win.finished.connect(gone)
        win.destroyed.connect(gone)
        self._show_dialog("notes", win)

    def _photos_source(self):
        """A new deletion needs a positive check, including after its confirmation dialog."""
        from .photo_library import matches_owner

        context = _photos_context(self)
        try:
            return context[:2] if context and matches_owner(*context) else None
        except (OSError, sqlite3.Error):
            return None

    def open_photos_or_folder(self) -> None:
        """The tray menu's Photos: the Photos window, or the photos folder if it was switched off."""
        if self.settings.photos_window:
            self.open_photos()
        else:
            self.open_folder("photos")

    def open_photos(self) -> None:
        """The Photos window: the synced photos as on an iPad."""
        from shiboken6 import isValid

        if auth.signed_out() or not self.settings.apple_id:
            self.open_login()
            return
        old = self._dialogs.get("photos")
        if old is not None and isValid(old) and old.isVisible():
            self._show_dialog("photos", old)
            return
        from .ui.photos_window import PhotosWindow

        win = PhotosWindow(self.c, self._photos_source, lambda: self.settings,
                           context=lambda: _photos_context(self))
        self._photos_view = getattr(self, "_photos_view", 0) + 1
        win.favoriteRequested.connect(self._ask_favorites)

        def gone(*_args, w=win) -> None:
            if self._dialogs.get("photos") is w:
                self._dialogs.pop("photos", None)

        win.finished.connect(gone)
        win.destroyed.connect(gone)
        self._show_dialog("photos", win)

    def _ask_favorites(self, ids: list, value: bool) -> None:
        self.req.setFavorites.emit(list(ids), value, self.worker.account_gen, self._photos_view)

    def _favorites_set(self, ids: list, value: bool, failed: list, error: str, view: int) -> None:
        from shiboken6 import isValid

        if view != self._photos_view:
            return  # an answer to a click in a window that has since closed
        win = self._dialogs.get("photos")
        if win is not None and isValid(win):
            win.favorite_result(ids, value, failed, error)

    def _close_photos(self) -> None:
        """Signed out or another Apple ID: the Photos window closes with nothing of the old library, and
        hearts still waiting for the worker are never sent to that account."""
        from shiboken6 import isValid

        self.worker.account_gen += 1
        if "skyfold.ui.photos_window" in sys.modules:  # pictures kept warm after the window closed
            sys.modules["skyfold.ui.photos_window"].drop_warm()

        win = self._dialogs.pop("photos", None)
        if win is not None and isValid(win):
            win.clear()

    def _close_notes(self) -> None:
        """Signed out or another Apple ID: the Notes window closes, nothing of the old notes stays."""
        from shiboken6 import isValid

        from .ui.notes_window import NotesWindow

        NotesWindow.resume = None  # where the last window was isn't kept either
        win = self._dialogs.pop("notes", None)
        if win is not None and isValid(win):
            win.clear()

    def toggle_pause(self) -> None:
        self.settings.paused = not self.settings.paused
        self.worker.set_paused(self.settings.paused)  # at once: the settings reach the worker later
        if self.settings.paused:
            self.worker.cancel()  # thread-safe; the worker thread may be busy for a long time
        Controller._save_or_retry(self)
        self.flyout.set_paused(self.settings.paused)
        self._sync_pause_label()
        self.req.applySettings.emit(self.settings.copy(), False, False)

    def _show_dialog(self, key: str, dlg) -> None:
        from shiboken6 import isValid

        panel_was_open = bool(getattr(self.flyout, "isVisible", lambda: False)())
        self.flyout.hide()  # the topmost tray panel must also yield to an existing window
        old = self._dialogs.get(key)
        transient = key in ("login", "settings", "update", "pending")
        if old is not None and isValid(old) and old.isVisible():
            if dlg is not old:
                dlg.deleteLater()  # e.g. a second click on the same update
            log.info("Window %s is already open: brought to the front", key)
            if old.isMinimized():  # back as it was: a maximized window comes back maximized
                old.setWindowState((old.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
                old.show()
            old.raise_()
            old.activateWindow()
            return
        if old is not dlg:
            if (transient or key == "setup") and old is not None and isValid(old):
                old.deleteLater()  # a second request before the delayed show
            if transient:
                # Login hides on Esc/X so an attempt can be resumed. Only a real
                # finish (Cancel or success) releases it. Setup may retry a save.
                dlg.finished.connect(lambda _result: _release_dialog(self, key, dlg))
        self._dialogs[key] = dlg

        def show() -> None:
            if isValid(dlg) and self._dialogs.get(key) is dlg:
                _fit_to_screen(dlg)
                dlg.show()
                dlg.raise_()
                dlg.activateWindow()

        if getattr(dlg, "glass", False) and panel_was_open:
            from .ui.toast import GONE_MS

            QTimer.singleShot(GONE_MS, show)  # (Windows draws the screen without the panel before the glass is taken)
        else:
            show()

    def open_login(self) -> None:
        try:
            Controller._open_login(self)  # (works for test doubles of the controller too)
        except Exception as exc:
            from .safelog import brief, describe

            log.error("Sign-in window couldn't be opened: %s", describe(exc))
            self.flyout.hide()
            warn(None, APP_NAME, t("Could not open sign-in: {error}", error=brief(exc)))

    def _open_login(self) -> None:
        from shiboken6 import isValid

        old = self._dialogs.get("login")
        if old is not None and isValid(old) and not old._cancelled and not old._completed:
            self.flyout.hide()
            old._bring_forward()
            log.info("Sign-in window reopened (existing attempt)")
            return
        self._dialogs.pop("login", None)
        # right after first run's two steps: step 3 of 3, as large as that window and where it stood
        first = getattr(self, "_first_run_login", None)
        self._first_run_login = None
        dlg = LoginDialog(self.settings.apple_id, getattr(self, "c", None), first is not None, first[0] if first else None)
        if first:
            dlg.move(first[1])

        def commit(api, apple_id: str) -> None:
            _RedactEmails.remember(apple_id)
            previous = self.settings
            changed = apple_id.lower() != (previous.apple_id or "").lower()
            switching = bool(previous.apple_id) and changed
            candidate = previous.copy()
            candidate.apple_id = apple_id
            if switching:
                candidate.disconnect_folders()
            # A full disk or a busy settings file must not reset the old account's database,
            # clear its session or publish the new account in just one part of the app.
            candidate.save()
            try:
                auth.commit_login(api)
            except Exception:
                if candidate != previous:
                    try:
                        previous.save()
                    except OSError as exc:
                        log.error("Could not restore the previous settings: %s", type(exc).__name__)
                raise
            self.worker.cancel()
            self.settings = candidate
            if changed:
                _close_stale_settings(self)
                self._pending = None
            notices = getattr(self, "notices", None)
            if notices is not None:
                notices.change_owner(account_key(apple_id))
            if switching:
                from . import avatar, netdiag

                netdiag.stop()  # consent to record requests belongs to the previous sign-in
                avatar.forget(previous.apple_id)
                Controller._drop_bookmarks_copy(self)  # the other account's bookmarks: never this one's
                toasts = getattr(self, "toasts", None)
                if toasts is not None:
                    toasts.close_all()
                Controller._browser_link(self)
                turned_off = [t("Photos")] + [name for on, name in (
                    (previous.drive_enabled, t("iCloud Drive")), (previous.notes_enabled, t("Notes")),
                    (previous.bookmarks_enabled, t("Safari bookmarks"))) if on]
                if turned_off:
                    show, text = inform, t("You signed in with another Apple ID. Turned off: {services}. Their folders "
                                           "hold the other account's files; choose a new, empty folder in Settings to "
                                           "turn them on again.", services=", ".join(turned_off))
                    QTimer.singleShot(300, lambda: show(None, APP_NAME, text))
            self._login_api = api  # publish only after the session/settings have been saved
            self.req.applySettings.emit(self.settings.copy(), switching, switching)
            self.req.setApi.emit(api)
            self.flyout.set_account(apple_id)
            Controller._sync_services(self)
            if getattr(self, "_find_my_after_login", False):
                self._find_my_after_login = False
                QTimer.singleShot(800, self.open_find_my)  # once the new session is in place
            else:
                self.flyout.show_at(self.tray.geometry())

        def logged_in(api, apple_id: str) -> None:
            if dlg._cancelled or self._dialogs.get("login") is not dlg:
                return
            try:
                commit(api, apple_id)
            except Exception as exc:
                from .safelog import brief, describe

                log.error("Sign-in completion failed: %s", describe(exc))
                dlg._login_failed(brief(exc))

        def finished(_result) -> None:
            if self._dialogs.get("login") is dlg:
                self._dialogs.pop("login", None)
                self._find_my_after_login = False

        dlg.loggedIn.connect(logged_in)
        dlg.finished.connect(finished)
        self._show_dialog("login", dlg)
        dlg._bring_forward()
        log.info("Sign-in window opened")

    def open_settings(self, page: int | str = 0) -> None:
        from shiboken6 import isValid

        old = self._dialogs.get("settings")
        if old is not None and isValid(old) and old.isVisible():
            old.show_page(page)
            self._show_dialog("settings", old)
            return
        api = _ui_api(self)
        storage = getattr(self.worker, "_storage", None) if api is not None and api is self.worker.api else None
        dlg = SettingsDialog(self.settings, self.c, storage=storage, get_api=lambda: _ui_api(self))
        dlg.show_page(page)
        dlg.checkUpdates.connect(lambda: self.check_updates(True))
        opened_for = (self.settings.apple_id or "").lower()

        def saved() -> None:
            if self._dialogs.get("settings") is not dlg or (self.settings.apple_id or "").lower() != opened_for:
                # Another Apple ID signed in (or out) while this window was open: what it shows belongs
                # to the other account - its folders, its choices. Nothing of it is applied.
                return
            after, before = dlg.result_settings(), getattr(dlg, "before", None)
            if before is None:
                new = after
            else:
                # Only what this change made different, onto the settings as they are now: something
                # changed elsewhere while the window was open (the first-run folder window, a confirmed
                # folder) is never written back with the window's older copy.
                import copy as _copy
                import dataclasses

                new = self.settings.copy()
                for f in dataclasses.fields(after):
                    if getattr(after, f.name) != getattr(before, f.name):
                        setattr(new, f.name, _copy.deepcopy(getattr(after, f.name)))
            new.apple_id = self.settings.apple_id  # who is signed in is decided by signing in, never here
            if new.start_with_windows != starts_with_windows(self.settings.start_with_windows):
                try:
                    set_start_with_windows(new.start_with_windows)
                except OSError as exc:
                    warn(None, APP_NAME, t("Could not set up start with Windows: {error}", error=exc))
                    new.start_with_windows = self.settings.start_with_windows
                    dlg.keep_autostart(starts_with_windows(new.start_with_windows))  # (asked once, not again)
            new.paused = self.settings.paused
            # not shown in the window, and may have changed while it was open (an update announced,
            # the photos folder confirmed): kept as they are now, never rolled back
            new.update_told = self.settings.update_told
            new.photos_dir_confirmed = self.settings.photos_dir_confirmed
            theme_changed = new.theme != self.settings.theme
            tray_changed = new.tray_icon != self.settings.tray_icon
            language_changed = new.language != self.settings.language
            choice_changed = new.drive_folders != self.settings.drive_folders
            if self.settings.notes_enabled and not new.notes_enabled:
                self._close_notes()
            if self.settings.bookmarks_enabled and not new.bookmarks_enabled:
                Controller._close_bookmarks(self)
            self.settings = new
            Controller._sync_services(self)
            saved_to_disk = Controller._save_or_retry(self)
            self.req.applySettings.emit(self.settings.copy(), dlg.reset_state, dlg.reset_drive)
            # The download limit at once, also during a long pass (the worker applies the rest after it):
            # a plain number the transfers read, as worker.cancel() is called from here too.
            from .engine import THROTTLE

            THROTTLE.rate = max(0, int(self.settings.speed_limit_mb or 0)) * 1_000_000
            self._browser_link()
            if dlg.drive_trash or choice_changed:  # Keep also releases the old index snapshot
                self.req.trashDrivePaths.emit(list(dlg.drive_trash))
            if theme_changed:
                self._on_theme_changed()  # applies at once, no restart needed
            from .ui import icons

            icons.TRAY_STYLE = self.settings.tray_icon
            if tray_changed and not theme_changed:  # (a theme change draws the tray icon again by itself)
                self._on_state(self.state, self.flyout.state_text)
            if saved_to_disk and self.settings.notifications and self.settings.notification_style != "windows":
                self.toasts.saved(self.c)  # a quiet "Saved" (D18): Settings applies every change at once
            if language_changed:
                # labels are built once at start-up, so another language needs a fresh start: offered now
                QTimer.singleShot(0, self, self._offer_restart)

        dlg.changed.connect(saved)
        dlg.finished.connect(lambda _result: dlg.flush_changes())
        dlg.signIn.connect(lambda: self.open_login())
        dlg.signOut.connect(self.sign_out)
        dlg.restoreExcluded.connect(lambda: self.req.restoreExcluded.emit())
        self._show_dialog("settings", dlg)

    def _save_or_retry(self) -> bool:
        """Apply immediately in this run. Coalesce failed writes into one retry of the latest values."""
        try:
            self.settings.save()
        except OSError as exc:
            log.warning("Settings could not be saved: %s", exc)
            if not getattr(self, "_settings_retry_pending", False):
                self._settings_retry_pending = True
                QTimer.singleShot(1500, self._save_settings_again)
            return False
        self._settings_retry_pending = False
        return True

    def _save_settings_again(self) -> None:
        """settings.json could not be written a moment ago: once more, and the user is told if it still fails
        (the change is in use now, but would be gone at the next start)."""
        if not self._settings_retry_pending:
            return
        self._settings_retry_pending = False
        try:
            self.settings.save()
        except OSError as exc:
            log.error("Settings could not be saved: %s", exc)
            warn(None, APP_NAME, t("Your settings could not be saved: {error}\n\nThey are in use now, but "
                                   "Skyfold will start with the old ones next time.", error=exc))

    def _on_folder_choice_required(self, apple_id: str) -> None:
        """Keep the tray and later edits from restoring the previous account's switches."""
        if not self.worker.needs_folder_choice or apple_id != self.settings.apple_id or auth.signed_out():
            return
        _close_stale_settings(self)
        self.settings.disconnect_folders()
        Controller._sync_services(self)
        Controller._save_or_retry(self)
        Controller._browser_link(self)
        self.notices.clear()
        self.toasts.close_all()
        Controller._drop_bookmarks_copy(self)

    def _on_account_changed(self, apple_id: str) -> None:
        """Another Apple ID (or none): its notes are never left on screen. The same Apple ID signing in
        again, as at every start, keeps an open Notes window.

        Connected as a method of this UI-thread object: a lambda connected to a worker signal runs in
        the worker's thread, and closing a window from there froze or crashed Skyfold (1.0.27)."""
        if apple_id != self._notes_account:
            self._close_notes()
            Controller._close_bookmarks(self)
            self._close_photos()
            Controller._close_activity(self)  # (works for test doubles of the controller too)
            if self._notes_account:  # another account (not the first sign-in): diagnostics stop
                from . import netdiag

                netdiag.stop()
        self._notes_account = apple_id

    def _forget_login_api(self, *_args) -> None:
        """The worker now holds the newest sign-in (or renewed it): Find My follows the worker."""
        self._login_api = None

    def sign_out(self) -> None:
        from shiboken6 import isValid

        self._find_my_after_login = False
        login = getattr(self, "_dialogs", {}).pop("login", None)
        if login is not None and isValid(login):
            login._cancel_sign_in()  # even a hidden code entry belongs to the old session
        _close_stale_settings(self)
        self._close_notes()
        self._close_photos()
        Controller._close_activity(self)
        self.flyout.forget_activity()  # (the history stays saved for this Apple ID; nobody sees it signed out)
        self._pending = None
        self.flyout.set_pending(None)
        self.flyout.set_stats({})
        from . import netdiag

        netdiag.stop()  # connection diagnostics end with the account
        self.notices.change_owner("")  # and the notifications about it
        self.toasts.close_all()  # (on screen too)
        from . import avatar

        avatar.forget_all()  # the account picture leaves with the account
        netdiag.delete()  # and the connection diagnostics file
        # and the copy of the Safari bookmarks the browser extension reads
        # (under the cache's lock, after account_gen moved on in _close_photos: a read finishing
        # now either wrote before this or sees the account is gone and writes nothing)
        Controller._drop_bookmarks_copy(self)
        self._login_api = None
        self.worker.cancel()  # stop the running pass now; the rest happens on the worker thread
        # Right now, not queued: a sign-in made while the worker is still busy must never be undone by it.
        complete = auth.logout()
        self.req.signOut.emit()
        self.flyout.set_account("")
        while not complete and auth.signed_out():
            if ask(None, t("Sign out"),
                   t("Skyfold is signed out for now, but Windows could not save the sign-out or remove all "
                     "session files. Your data may be accessible again after a restart. Check disk space "
                     "and file permissions, then try again."),
                   yes=t("Try again"), no=t("Close")) != QMessageBox.Yes or not auth.signed_out():
                break
            complete = auth.logout()

    def _drop_bookmarks_copy(self) -> None:
        """The browser extension's copy of the Safari bookmarks leaves with the account it was read for.
        (If it can't be removed now, it still names its owner: the extension never gets it as another's.)"""
        try:
            from . import bookmarks

            bookmarks.remove_cache()
        except OSError as exc:
            log.info("Bookmarks copy not removed: %s", exc.__class__.__name__)

    def open_log(self) -> None:
        """Select the log file in Explorer (robust even if no app is set up for .log files)."""
        import subprocess

        if LOG_FILE.exists():
            subprocess.Popen([os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "explorer.exe"), "/select,", str(LOG_FILE)])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(LOG_FILE.parent)))

    def _close_activity(self) -> None:
        from shiboken6 import isValid

        dlg = getattr(self, "_dialogs", {}).pop("activity", None)
        if dlg is not None and isValid(dlg):
            dlg.close()

    def open_activity(self) -> None:
        if not _may_read_library(self):
            return  # signed out: no history to show
        from .config import STATE_DB
        from .ui.activity_window import ActivityDialog

        from shiboken6 import isValid

        old = self._dialogs.get("activity")
        if old is not None and isValid(old) and old.isVisible():
            old.reload()  # (what happened since it was opened)
            self._show_dialog("activity", old)
            return
        dlg = ActivityDialog(self.c, STATE_DB)
        dlg.clearHistory.connect(self.req.clearHistory)
        self.worker.historyCleared.connect(dlg.reload, Qt.QueuedConnection)
        dlg.finished.connect(lambda *_a: self._dialogs.pop("activity", None) if self._dialogs.get("activity") is dlg
                             else None)
        self._show_dialog("activity", dlg)

    def open_find_my(self) -> None:
        from shiboken6 import isValid

        old = self._dialogs.get("findmy")
        if old is not None and isValid(old) and old.isVisible():
            self._show_dialog("findmy", old)
            return
        dlg = FindMyDialog(self.c, lambda: _ui_api(self))

        def again() -> None:
            self._find_my_after_login = True
            QTimer.singleShot(150, self.open_login)

        def gone(*_args) -> None:
            if self._dialogs.get("findmy") is dlg:
                self._dialogs.pop("findmy", None)

        dlg.finished.connect(gone)
        dlg.signInAgain.connect(again)
        self._show_dialog("findmy", dlg)

    def open_pending(self) -> None:
        if not self._pending:
            return
        shown = self._pending
        s = getattr(self, "settings", None)  # (the photos, small, from the photos folder; the limit asked about)
        extra = {} if s is None else {"root": Path(s.photos_dir), "limit": s.delete_threshold}
        dlg = PendingDialog(shown, self.c, **extra)

        def decided(d: str, ids: list) -> None:
            # which part of the question shown was answered: an answer only counts for that side
            side = "to_pc" if set(ids) <= set(shown.to_pc) and ids else "to_cloud"
            gen = getattr(shown, "gen_side", {}).get(side, getattr(shown, "gen", ""))  # that side's version
            self.req.resolvePending.emit(f"{d}:{side}:{gen}", ids)

        dlg.decided.connect(decided)
        self._show_dialog("pending", dlg)

    def _offer_restart(self) -> None:
        """After a language change: start again now (the default), or the next time."""
        if ask(None, APP_NAME, t("Restart Skyfold now to show it in the new language?"),
               heading=t("Restart to change the language"), yes=t("Restart now"), no=t("Later"),
               icon="globe") != QMessageBox.Yes:
            return
        from . import restart

        try:
            restart.relaunch()
        except OSError as exc:
            from .safelog import brief

            log.warning("Restart: couldn't start the helper: %s", exc)
            warn(None, APP_NAME, t("Skyfold couldn't restart by itself: {error}. Quit it and start it again.",
                                   error=brief(exc)))
            return
        self.quit()

    def quit(self) -> None:
        """Stop the worker, let what it had started come to an end, and only then leave. The wait
        never blocks the windows (it used to: 3 s, after which Skyfold left with a transfer still
        running). A worker that is still busy after QUIT_WAIT is written to the log and left behind
        by _exit_now, which see."""
        if getattr(self, "_quitting", False):
            return  # (Quit again while the first one waits for the worker)
        self._quitting = True
        Controller._close_bookmarks(self)
        self.worker._closing = True  # first: a cycle still finishing must not start new work
        from .ui.dialogs import stop_tasks

        stop_tasks()  # background requests still waiting for a free thread (Find My…) never start
        self.worker.cancel()
        self.worker._stop_watchers()
        toasts = getattr(self, "toasts", None)  # (none yet when quitting during start-up)
        if toasts is not None:
            toasts.close_all()
        self.tray.hide()
        Controller._stop_update_download(self)
        Controller._hide_windows(self)  # nothing of Skyfold stays on screen while the worker finishes
        self.thread.quit()  # (its event loop ends once the slot running now returns)
        drive_running = getattr(self.worker, "drive_running", lambda: False)

        def stopped() -> bool:
            # wait(0) only asks. Drive has a thread of its own, which has to have ended as well.
            return bool(self.thread.wait(0)) and not drive_running()

        def stuck() -> None:
            log.warning("Quit: the sync worker was still busy after %d s; closing without it", QUIT_WAIT)
            _exit_now()

        def leave() -> None:
            # Qt waits at the very end for every background request, up to minutes on a dead
            # connection: a hidden Skyfold that keeps a restart or an update from starting.
            from PySide6.QtCore import QThreadPool

            pool = QThreadPool.globalInstance()
            _when(lambda: pool.activeThreadCount() == 0, POOL_WAIT, self.app.quit, abandon)

        def abandon() -> None:
            from . import updater

            log.info("Quit: a background request was still running after %d s; closing without it", POOL_WAIT)
            updater._discard_unclaimed()  # (os._exit skips atexit)
            _exit_now()

        _when(stopped, QUIT_WAIT, leave, stuck)

    def _stop_update_download(self) -> None:
        dlg = getattr(self, "_dialogs", {}).get("update")
        cancel = getattr(dlg, "cancel_download", None)
        if cancel is not None:
            cancel()

    def _hide_windows(self) -> None:
        from shiboken6 import isValid

        flyout = getattr(self, "flyout", None)
        if flyout is not None and isValid(flyout):
            flyout.hide()
        for dlg in list(getattr(self, "_dialogs", {}).values()):
            if dlg is not None and isValid(dlg):
                dlg.hide()

    def open_setup(self) -> None:
        """First run: ask where the gallery should live before anything is downloaded."""
        dlg = FolderSetupDialog(self.settings.photos_dir, self.c)

        def chosen() -> None:
            candidate = self.settings.copy()
            candidate.photos_dir = dlg.chosen_path()
            candidate.folder_structure = dlg.chosen_layout()
            candidate.photos_dir_confirmed = True
            if problem := candidate.folder_error():
                warn(None, APP_NAME, problem)
                QTimer.singleShot(0, dlg, dlg.show)
                return
            try:
                candidate.save()
            except OSError as exc:
                warn(None, APP_NAME, t("The photos folder could not be saved. Sync has not started. "
                                       "Please try again.\n\n{error}", error=exc))
                QTimer.singleShot(0, dlg, dlg.show)
                return
            self.settings = candidate
            self.req.applySettings.emit(self.settings.copy(), False, False)
            if not self.settings.apple_id:
                self._first_run_login = (dlg.size(), dlg.pos())  # signing in takes this window's place
                QTimer.singleShot(200, self.open_login)
            else:
                self.req.syncNow.emit(True)
            _release_dialog(self, "setup", dlg)

        dlg.accepted.connect(chosen)
        dlg.rejected.connect(lambda: _release_dialog(self, "setup", dlg))
        self._show_dialog("setup", dlg)

    def _browser_link(self) -> None:
        """The Safari Bookmarks browser extension finds Skyfold while Safari bookmarks are on (installed app
        only; also before signing in, so the extension can say what is missing)."""
        if not getattr(sys, "frozen", False):
            return
        if store.packaged():
            # What a packaged program writes under HKCU only it sees, never the browsers: the
            # registration would only be clutter in the package's private copy of the registry.
            log.info("Browser extension link: not available in the Microsoft Store version")
            return
        from . import native_host

        try:
            native_host.register(bool(self.settings.bookmarks_enabled))
        except OSError as exc:
            log.info("Browser extension link couldn't be updated: %s", exc)

    def start(self, show: bool) -> None:
        self._browser_link()
        if getattr(sys, "frozen", False):
            from . import browser_extension, updater

            updater.remove_unfinished()
            if not store.packaged():
                browser_extension.refresh()
        # Start with Windows is never rewritten here: a program that re-adds itself to Run at every
        # start looks like malware to antivirus programs. If the entry points elsewhere (an older
        # copy, or it was removed), Settings shows it off and switching it on writes it again.
        if self.settings.start_with_windows and not starts_with_windows(True):
            log.info("Start with Windows is on in the settings, but Windows' entry doesn't start this copy")
        if not self.settings.photos_dir_confirmed:
            QTimer.singleShot(400, self.open_setup)
        elif not self.settings.apple_id:
            QTimer.singleShot(400, self.open_login)
        elif show:
            from shiboken6 import isValid

            def show_panel() -> None:
                if isValid(self.tray):
                    self.flyout.show_at(self.tray.geometry())

            QTimer.singleShot(300, self.flyout, show_panel)
        QTimer.singleShot(8000, self._warm_up)
        if getattr(self.settings, "folder_choice_lost", False):
            self._notify(t("iCloud Drive is off"), t("The saved choice of Drive folders was damaged, so Skyfold "
                                                     "stopped syncing iCloud Drive. Your files stay where they are. "
                                                     "Choose the folders again in Settings, iCloud Drive."))

    def _warm_up(self) -> None:
        """Build the Settings window once, unseen, a few seconds after start: Qt's first build of its
        cards, icons and fonts made the first click on the gear noticeably slow."""
        if self._dialogs.get("settings") is not None:
            return
        try:
            dlg = SettingsDialog(self.settings, self.c, storage=getattr(self.worker, "_storage", None))
            dlg.ensurePolished()
            dlg.deleteLater()
        except Exception:  # noqa: BLE001 - only a head start
            log.info("Settings warm-up skipped", exc_info=True)


def main() -> int:
    from ._stdio import ensure_std_streams

    ensure_std_streams()
    if sys.platform == "win32":
        import ctypes

        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:  # noqa: BLE001
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    from .main_gc import keep_in_main_thread

    keep_in_main_thread(app)  # (a window freed by a sync thread could be deleted twice)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")

    # single instance: a second launch just pops the running one open. The mutex (in this Windows
    # session's own namespace) decides whether Skyfold runs; the pipe only carries "show". (Asking
    # the pipe first let another user on this PC, who can create a pipe of that name, keep Skyfold
    # from starting at all.)
    instance = _instance_name()

    def _tell_running() -> int:
        sock = QLocalSocket()
        sock.connectToServer(instance)
        if sock.waitForConnected(300):
            sock.write(b"quit" if "--quit" in sys.argv else b"show")
            sock.flush()
            sock.waitForBytesWritten(300)
        return 0

    global _MUTEX
    _MUTEX = _single_instance_mutex(instance)
    if _MUTEX is False:
        return _tell_running()  # Skyfold already runs for this user: show it (or quit it)
    if _MUTEX is None:  # (no mutex on this system: the pipe alone tells)
        probe = QLocalSocket()
        probe.connectToServer(instance)
        if probe.waitForConnected(300):
            probe.abort()
            return _tell_running()
    if "--quit" in sys.argv:
        return 0  # nothing running
    from .ui import typography

    typography.install(app)
    QLocalServer.removeServer(instance)
    server = QLocalServer()
    if hasattr(server, "setSocketOptions"):
        server.setSocketOptions(QLocalServer.UserAccessOption)  # only this Windows user may talk to it
    listen_error = "" if server.listen(instance) else server.errorString()

    if not _prepare_profile():
        return 0
    setup_crash_log()
    from . import netpolicy

    netpolicy.install()  # Skyfold's own requests: Apple's iCloud and GitHub's updates only

    def _log_uncaught(kind, value, tb) -> None:
        log.error("Unexpected error", exc_info=(kind, value, tb))

    sys.excepthook = _log_uncaught

    def _log_uncaught_thread(args) -> None:  # a background thread's error: in the log, not lost
        if args.exc_type is not SystemExit:
            log.error("Unexpected error in thread %s", getattr(args.thread, "name", "?"),
                      exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    import threading

    threading.excepthook = _log_uncaught_thread
    if listen_error:
        log.warning("Single-instance server: %s", listen_error)
    log.info("Starting %s %s (%s)", APP_NAME, VERSION, "packaged" if getattr(sys, "frozen", False) else "from source")
    from . import config as _config

    for problem in _config.MIGRATION_PROBLEMS:
        log.warning("Earlier sync database not taken over: %s", problem)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        warn(None, APP_NAME, t("The system tray is not available."), kind="error")
        return 1

    if _config.JOURNAL_PROBLEMS:  # opening the database now would overwrite a journal: never
        log.warning("Not started: a database journal couldn't be kept safe: %s", _config.JOURNAL_PROBLEMS)
        warn(None, APP_NAME, t(
            "Skyfold found a database journal without its database and couldn't keep a copy of it:\n{details}"
            "\n\nSkyfold doesn't start, so it isn't overwritten. Restart Windows and try again, or move "
            "that file somewhere else yourself.", details="\n".join(_config.JOURNAL_PROBLEMS)))
        return 0
    if _config.MIGRATION_PROBLEMS:  # before anything opens a new database: the user decides
        answer = ask(None, APP_NAME, t(
            "The sync database of the earlier installation couldn't be taken over. The earlier file is kept "
            "unchanged:\n{details}\n\nStart with a new database? (No: Skyfold closes now and tries again "
            "at the next start.)", details="\n".join(_config.MIGRATION_PROBLEMS)))
        if answer != QMessageBox.Yes:
            log.info("Start cancelled: the earlier database is tried again next time")
            return 0

    from .ui.tooltips import ToolTips

    settings = _startup_settings()
    if settings is None:
        return 0
    tooltips = ToolTips(app)
    app.aboutToQuit.connect(tooltips.dismiss)
    ctl = Controller(app, settings)
    ctl.server = server

    def on_conn() -> None:
        conn = server.nextPendingConnection()
        if conn:
            def on_message() -> None:
                if bytes(conn.readAll()).strip() == b"quit":  # `Skyfold.exe --quit`: close cleanly
                    log.info("Quit requested by another Skyfold process")
                    ctl.quit()
                elif getattr(ctl, "_quitting", False):
                    pass  # closing, only waiting for the worker: the panel doesn't come back
                else:
                    ctl.flyout.show_at(ctl.tray.geometry())

            conn.readyRead.connect(on_message)

    server.newConnection.connect(on_conn)
    # (started with Windows: --tray from the Run entry, or the Store package's startup task)
    ctl.start(show="--tray" not in sys.argv and not store.started_at_logon())
    return app.exec()
