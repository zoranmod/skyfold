"""Pictures for the Photos window, made off the window's thread.

The grid's pictures come from Windows itself: the same previews File Explorer shows, which Windows
keeps on disk in its own thumbnail cache. So a photo seen once comes back in a few milliseconds the
next time (after the window was closed, or Skyfold restarted), and Skyfold stores nothing extra.
A JPEG Windows has no preview for (thumbnails switched off, say) is read by Qt instead, as are PNG
and the like. Without Windows' HEIF extension a HEIC photo simply has no picture; the window then
says where to get it."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from pathlib import Path

from PySide6.QtCore import SIGNAL, QCoreApplication, QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QImage, QImageReader

log = logging.getLogger(__name__)

QT_FORMATS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
SHELL_FIRST = {".jpg", ".jpeg"}  # Windows' stored preview first (no transparency to lose)
FULL_SIZE = 2560  # a HEIC photo in the viewer: sharp on a 1440p screen, quick to make

if sys.platform == "win32":
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16),
                    ("d", ctypes.c_ubyte * 8)]

    class _SIZE(ctypes.Structure):
        _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]

    class _BITMAP(ctypes.Structure):
        _fields_ = [("bmType", ctypes.c_long), ("bmWidth", ctypes.c_long), ("bmHeight", ctypes.c_long),
                    ("bmWidthBytes", ctypes.c_long), ("bmPlanes", ctypes.c_uint16),
                    ("bmBitsPixel", ctypes.c_uint16), ("bmBits", ctypes.c_void_p)]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                    ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16),
                    ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
                    ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                    ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]

    _IID_FACTORY = _GUID()
    ctypes.OleDLL("ole32").CLSIDFromString("{bcc18b79-ba16-442f-80c4-8a59c30c463b}", ctypes.byref(_IID_FACTORY))
    _GetImage = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, _SIZE, ctypes.c_int,
                                   ctypes.POINTER(wintypes.HBITMAP))
    _Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    _ole = ctypes.WinDLL("ole32")
    _ole.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    _ole.CoInitializeEx.restype = ctypes.c_long
    _ole.CoUninitialize.argtypes = []
    _ole.CoUninitialize.restype = None
    _create_item = ctypes.OleDLL("shell32").SHCreateItemFromParsingName
    _create_item.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(_GUID),
                              ctypes.POINTER(ctypes.c_void_p)]
    _gdi, _user = ctypes.WinDLL("gdi32"), ctypes.WinDLL("user32")
    _user.GetDC.argtypes = [wintypes.HWND]
    _user.GetDC.restype = wintypes.HDC  # pointers, not ctypes' default 32-bit int
    _user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _gdi.GetObjectW.argtypes = [wintypes.HBITMAP, ctypes.c_int, ctypes.c_void_p]
    _gdi.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    _gdi.DeleteObject.argtypes = [wintypes.HBITMAP]


def _copy_bitmap(hbmp) -> QImage:
    bm = _BITMAP()
    if _gdi.GetObjectW(hbmp, ctypes.sizeof(bm), ctypes.byref(bm)) != ctypes.sizeof(bm):
        return QImage()
    w, h = bm.bmWidth, bm.bmHeight
    if w <= 0 or h <= 0 or w * h > FULL_SIZE * FULL_SIZE:
        return QImage()
    bi = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    # Let GDI write straight into Qt's owned image. Avoid two more copies of
    # a full-size uncompressed bitmap in every active decoder thread.
    image = QImage(w, h, QImage.Format_RGB32)
    if image.isNull():
        return QImage()
    bits = (ctypes.c_ubyte * image.sizeInBytes()).from_buffer(image.bits())
    hdc = _user.GetDC(None)
    if not hdc:
        return QImage()
    try:
        if _gdi.GetDIBits(hdc, hbmp, 0, h, bits, ctypes.byref(bi), 0) != h:
            return QImage()
        return image
    finally:
        _user.ReleaseDC(None, hdc)


def shell_image(path: Path, size: int, thumbnail: bool = True) -> QImage:
    """Windows' own picture of a file, at most size×size (aspect kept). thumbnail=False makes Windows
    decode the file itself instead of using a cached preview (for a sharp photo in the viewer)."""
    if sys.platform != "win32":
        return QImage()
    # Scope COM to this call. A QRunnable need not keep Python thread-local
    # state across jobs, and pool shutdown must never wait on a Python callback.
    hr = _ole.CoInitializeEx(None, 2)
    if hr < 0 and hr != -2147417850:  # RPC_E_CHANGED_MODE: already initialised differently
        return QImage()
    factory = ctypes.c_void_p()
    hbmp = wintypes.HBITMAP()
    try:
        _create_item(str(path), None, ctypes.byref(_IID_FACTORY), ctypes.byref(factory))
        if not factory:
            return QImage()
        vtbl = ctypes.cast(factory, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        try:
            flags = 0x9 if thumbnail else 0  # BIGGERSIZEOK | THUMBNAILONLY, or fit the viewer
            _GetImage(vtbl[3])(factory, _SIZE(size, size), flags, ctypes.byref(hbmp))
        finally:
            _Release(vtbl[2])(factory)
        return _copy_bitmap(hbmp) if hbmp else QImage()
    except OSError:
        return QImage()
    finally:
        if hbmp:
            _gdi.DeleteObject(hbmp)
        if hr >= 0:
            _ole.CoUninitialize()


def load_image(path: Path, size: int, full: bool = False) -> QImage:
    """A picture of the file whose shorter side is at least `size` (a thumbnail), or the photo itself
    up to FULL_SIZE (full=True). An empty QImage if there is none."""
    suffix = path.suffix.lower()
    if not full and suffix in SHELL_FIRST:
        img = shell_image(path, round(size * 1.6))  # Windows keeps it on disk: quick the next time
        if not img.isNull():
            return img
    if suffix in QT_FORMATS:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)  # the camera's rotation
        src = reader.size()
        if src.isValid() and src.width() > 0 and src.height() > 0:
            limit = FULL_SIZE if full else size
            if full:
                scale = min(1.0, limit / max(src.width(), src.height()))
            else:
                scale = min(1.0, limit / min(src.width(), src.height()))
            if scale < 1.0:
                reader.setScaledSize(QSize(max(1, round(src.width() * scale)), max(1, round(src.height() * scale))))
        img = reader.read()
        if not img.isNull():
            return img
    # HEIC, videos, and anything Qt can't read: Windows' own picture of it
    if full:
        return shell_image(path, FULL_SIZE, thumbnail=False)
    return shell_image(path, round(size * 1.6))  # (a fit, not a fill: a bit larger for square tiles)


def fit_short_side(img: QImage, size: int) -> QImage:
    """A thumbnail no bigger than needed: its shorter side about `size` (memory is the limit)."""
    short = min(img.width(), img.height())
    if img.isNull() or short <= size * 1.25:
        return img
    return img.scaled(max(1, img.width() * size // short), max(1, img.height() * size // short),
                      Qt.IgnoreAspectRatio, Qt.SmoothTransformation)  # (the sizes keep it already)


class _Job(QRunnable):
    def __init__(self, loader: "ImageLoader", key: str, path: Path, size: int, full: bool) -> None:
        super().__init__()
        self.loader, self.key, self.path, self.size, self.full = loader, key, path, size, full

    def run(self) -> None:
        lo = self.loader
        if not lo._still_wanted(self.key, self.size, self.full) or not lo._claim(self.key, self.size, self.full):
            return
        try:
            img = load_image(self.path, self.size, self.full)
            if not self.full:
                img = fit_short_side(img, self.size)  # here, not on the window's thread
        except Exception:  # noqa: BLE001
            log.debug("No picture for a photo", exc_info=True)
            img = QImage()
        lo._done(self.key, self.size, self.full, img)


class ImageLoader(QObject):
    """Makes pictures on a few background threads; the newest requests (what is on screen) first.
    Requests for things no longer on screen are skipped once they come up."""

    loaded = Signal(str, int, bool, QImage)  # key, size, full, picture (null: none)
    _delivered = Signal(str, int, bool, QImage)

    def __init__(self, parent: QObject | None = None, threads: int = 3) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(threads)
        self._pool.setExpiryTimeout(-1)  # threads live as long as the window
        self._lock = threading.Lock()
        self._queued: dict[tuple[str, int, bool], bool] = {}  # job -> asked only ahead of the screen
        self._claimed: set[tuple[str, int, bool]] = set()  # being made right now
        self._wanted: set[str] | None = None  # None: everything
        self._full_key: str | None = None
        self._stopped = False
        self._order = 0
        self._delivered.connect(self._deliver)  # (queued onto this object's thread)

    def request(self, key: str, path: Path, size: int, full: bool = False, ahead: bool = False) -> None:
        """ahead: a picture not on screen yet (the next screen): made after everything on screen."""
        job = (key, size, full)
        with self._lock:
            if self._stopped:
                return
            if full:
                self._full_key = key  # (first: back to a photo whose job is still queued counts too)
            before = self._queued.get(job)
            if before is not None and (ahead or not before):
                return  # already asked for (as urgently)
            self._queued[job] = ahead  # (an ahead one now on screen: asked again, urgently)
            self._order += 1
            order = self._order
            if not full and self._wanted is not None:
                self._wanted.add(key)  # asked for while scrolling: wanted, until the next keep_only
        # higher priority runs first: the latest request is what the user looks at now
        prio = (2_100_000_000 + min(order, 40_000_000) if full else  # the newest full one first
                min(order, 1_000_000_000) - (1_000_000_001 if ahead else 0))
        self._pool.start(_Job(self, key, path, size, full), prio)

    def keep_only(self, keys: set[str] | None) -> None:
        with self._lock:
            self._wanted = set(keys) if keys is not None else None

    def _still_wanted(self, key: str, size: int, full: bool) -> bool:
        with self._lock:
            ok = key == self._full_key if full else self._wanted is None or key in self._wanted
            if not ok and (key, size, full) not in self._claimed:
                self._queued.pop((key, size, full), None)
            return ok

    def _claim(self, key: str, size: int, full: bool) -> bool:
        """One job makes each picture, even if it was asked for twice."""
        job = (key, size, full)
        with self._lock:
            if job in self._claimed or job not in self._queued:
                return False
            self._claimed.add(job)
            return True

    def _done(self, key: str, size: int, full: bool, img: QImage) -> None:
        if self._stopped:
            return
        try:
            self._delivered.emit(key, size, full, img)
        except RuntimeError:
            pass  # gone meanwhile

    def _deliver(self, key: str, size: int, full: bool, img: QImage) -> None:
        with self._lock:
            self._queued.pop((key, size, full), None)
            self._claimed.discard((key, size, full))
        self.loaded.emit(key, size, full, img)

    def stop(self) -> None:
        """The window closes: nothing more is made or delivered, and nobody waits for a picture
        still being made (a big one can take seconds): this loader stays until its threads are
        done, then goes by itself."""
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            self._wanted = set()
            self._full_key = None
        self._pool.clear()
        if self.receivers(SIGNAL("loaded(QString,int,bool,QImage)")) > 0:
            import warnings

            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                try:
                    self.loaded.disconnect()
                except (RuntimeError, TypeError):
                    pass
        app = QCoreApplication.instance()
        if self._pool.activeThreadCount() == 0 or app is None:
            return
        self.setParent(app)  # outlives the window
        timer = QTimer(self)
        timer.timeout.connect(lambda: (timer.stop(), self.deleteLater()) if self._pool.activeThreadCount() == 0 else None)
        timer.start(200)
