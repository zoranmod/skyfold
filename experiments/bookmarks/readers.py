"""Import only the data readers with an empty profile, even outside pytest.

skyfold.config chooses its settings folder and reads the UI language at import.
No lab command needs an actual Windows profile. No production application entry
point imports this module.
"""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def _readers():
    if getattr(sys, "frozen", False):
        raise RuntimeError("Run this experiment in a separate development process.")
    if "skyfold.config" in sys.modules:
        # Running the lab tests together with Skyfold's already isolated test suite.
        if not os.environ.get("_SKYFOLD_TEST_DATA_DIR"):
            raise RuntimeError("The lab cannot share an initialized app process.")
        from skyfold import bookmarks, native_host
        return bookmarks, native_host

    with TemporaryDirectory(prefix="skyfold-bookmark-lab-") as temp:
        root = Path(temp)
        paths = {"_SKYFOLD_TEST_DATA_DIR": root / "data", "LOCALAPPDATA": root / "local",
                 "APPDATA": root / "roaming", "HOME": root, "USERPROFILE": root}
        old = {name: os.environ.get(name) for name in paths}
        try:
            os.environ.update({name: str(path) for name, path in paths.items()})
            from skyfold import bookmarks, native_host
            return bookmarks, native_host
        finally:
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value


bm, host = _readers()
