"""1.5.2: deleting a photo in iCloud tries again when Apple is busy (HTTP 503, 429, a dropped
connection), as iCloud Drive does. A 503 can still have deleted the photo: when the next try is
refused the way a photo already deleted is, no error is shown and the next pass sees."""

from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
from pyicloud.exceptions import PyiCloudAPIResponseException

from skyfold.remote import DeleteUnconfirmed, ICloudRemote
from tests.test_engine import env  # noqa: F401  (fixture)


def busy():
    return PyiCloudAPIResponseException("Service Unavailable", 503)


def refused():
    return PyiCloudAPIResponseException("CONFLICT: oplock error", 409)


def remote_with(answers):
    """An ICloudRemote whose one photo answers delete() with the given outcomes in turn."""
    calls = []

    def delete():
        calls.append(1)
        outcome = answers[len(calls) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    r = ICloudRemote(NS())
    r.retry_pause = 0
    r._assets = {"A1": NS(delete=delete)}
    return r, calls


def test_a_busy_icloud_is_asked_again():
    r, calls = remote_with([busy(), True])
    r.delete("A1")
    assert len(calls) == 2 and "A1" not in r._assets


def test_busy_then_refused_is_most_likely_deleted():
    r, calls = remote_with([busy(), refused()])
    with pytest.raises(DeleteUnconfirmed):
        r.delete("A1")
    assert len(calls) == 2


def test_a_refusal_without_a_busy_try_is_still_an_error():
    r, calls = remote_with([refused()])
    with pytest.raises(PyiCloudAPIResponseException):
        r.delete("A1")
    assert len(calls) == 1


def test_icloud_busy_every_time_is_reported():
    r, calls = remote_with([busy(), busy(), busy()])
    with pytest.raises(PyiCloudAPIResponseException):
        r.delete("A1")
    assert len(calls) == 3


def test_an_unconfirmed_deletion_shows_no_error_and_is_checked_next_pass(env):
    s, r, root, _ = env
    r.add("A1", "IMG_0001.HEIC", b"x")
    s.run()
    (root / "2025/11/IMG_0001.HEIC").unlink()
    told = []
    s.cb.activity = lambda kind, text, *a, **k: told.append(kind)
    real_delete = r.delete

    def unconfirmed(aid):
        real_delete(aid)  # iCloud did delete it, but answered busy
        raise DeleteUnconfirmed("409")

    r.delete = unconfirmed
    res = s.run()
    assert res.errors == 0 and "error" not in told
    r.delete = real_delete
    res = s.run()  # the photo is gone in iCloud now: nothing more to do, nothing comes back
    assert res.errors == 0 and not (root / "2025/11/IMG_0001.HEIC").exists()


def test_a_busy_icloud_shows_no_problem_until_the_next_pass_meets_it_too(env):
    s, r, root, _ = env
    r.add("A1", "IMG_0001.HEIC", b"x")
    s.run()
    (root / "2025/11/IMG_0001.HEIC").unlink()
    told = []
    s.cb.activity = lambda kind, text, *a, **k: told.append(kind)
    real_delete = r.delete
    r.delete = lambda aid: (_ for _ in ()).throw(busy())
    assert s.run().errors == 0 and "error" not in told  # first time: tried again next pass, quietly
    res = s.run()
    assert res.errors == 1 and told.count("error") == 1  # still busy next pass: now it is shown
    r.delete = real_delete
    res = s.run()
    assert res.errors == 0 and r.deleted == ["A1"]  # Apple answers again: deleted


# --- what a problem means, in plain words --------------------------------------------------------
from skyfold.error_help import explain, short  # noqa: E402


def test_a_busy_server_is_explained_as_apples_side():
    text = explain("Couldn't delete in iCloud (IMG_1.HEIC): PyiCloudAPIResponseException (503)")
    assert "deleting a file in iCloud" in text and "error 503" in text and "Apple's side" in text
    assert "Nothing was lost" in text and "IMG_1" not in text  # (never repeats file names)


@pytest.mark.parametrize("line,word", [
    ("Upload failed (a.txt): PyiCloudAPIResponseException (429)", "slow down"),
    ("Download failed (a.txt): PyiCloudAPIResponseException (404)", "no longer has"),
    ("Upload failed (a.txt): PyiCloudAPIResponseException (409)", "same moment"),
    ("Upload failed (a.txt): PyiCloudAPIResponseException (403)", "view only"),
    ("Download failed (a.txt): ConnectionError: timed out", "connection to Apple"),
])
def test_common_problems_get_a_reason(line, word):
    assert word in short(line)


def test_an_unknown_problem_still_says_what_happens_next():
    assert explain("Something odd: ValueError") == "Skyfold tries again by itself."
    assert short("Something odd: ValueError") is None
