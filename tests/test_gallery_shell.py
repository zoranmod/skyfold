"""Windows Shell checks use a single generated colour image, never the user's library."""

import ctypes
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from PySide6.QtGui import QImage

from skyfold.ui import photo_images as pi

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows Shell thumbnails")


def test_shell_leaves_a_worker_threads_com_apartment_as_it_found_it(tmp_path):
    path = tmp_path / "synthetic.jpg"
    img = QImage(480, 320, QImage.Format_RGB32)
    img.fill(0xFF4680AB)
    assert img.save(str(path))

    def read():
        ole = ctypes.WinDLL("ole32")

        def apartment():
            kind, flags = ctypes.c_int(), ctypes.c_int()
            result = ole.CoGetApartmentType(ctypes.byref(kind), ctypes.byref(flags))
            if result == -2147221008 or (kind.value, flags.value) == (1, 1):
                # Not initialised, or only the process's implicit MTA.
                return None
            return result, kind.value, flags.value

        before = apartment()
        pictures = [pi.shell_image(path, 128, thumbnail=False) for _ in range(3)]
        pi.shell_image(tmp_path / "missing.jpg", 128)
        assert apartment() == before
        if not pictures[0].isNull():  # Windows CI may have the thumbnail handlers disabled
            assert all(not p.isNull() and p.width() <= 128 and p.height() <= 128 for p in pictures)
            # GitHub's Windows runner answers with a generic picture (no JPEG preview handler there);
            # on a desktop Windows the Shell renders the image itself, in its colour
            if not os.environ.get("CI"):
                assert abs(pictures[0].pixelColor(5, 5).green() - 128) < 5

    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(read).result()


def test_a_failed_or_incomplete_gdi_copy_never_becomes_a_picture(monkeypatch):
    class FakeGDI:
        def GetObjectW(self, handle, size, ptr):
            ptr._obj.bmWidth = ptr._obj.bmHeight = 64
            return size

        def GetDIBits(self, *args):
            return 1  # only one row of the 64 requested

    released = []
    monkeypatch.setattr(pi, "_gdi", FakeGDI())
    monkeypatch.setattr(pi, "_user", type("FakeUser", (), {
        "GetDC": lambda self, _: 123,
        "ReleaseDC": lambda self, _, hdc: released.append(hdc),
    })())
    assert pi._copy_bitmap(42).isNull()
    assert released == [123]


def test_shell_balances_an_existing_com_reference_on_errors(monkeypatch, tmp_path):
    import threading

    counts = []

    class Ole:
        def CoInitializeEx(self, unused, mode):
            counts.append(("init", threading.get_ident()))
            return 1  # S_FALSE also needs balancing

        def CoUninitialize(self):
            counts.append(("release", threading.get_ident()))

    monkeypatch.setattr(pi, "_ole", Ole())
    def unavailable(*args):
        raise OSError("cannot get the Shell item")

    monkeypatch.setattr(pi, "_create_item", unavailable)
    assert pi.shell_image(tmp_path / "synthetic.jpg", 128).isNull()
    assert [action for action, _ in counts] == ["init", "release"]
    assert counts[0][1] == counts[1][1] == threading.get_ident()
