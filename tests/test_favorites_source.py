"""Synthetic profile files only. No real profiles, accounts or Safari UI."""
import json
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from skyfold import favorites_source as source


def link(key, title="Same title", url="https://example.org/"):
    return dict(id=str(key), type="url", name=title, url=url)


def folder(key, title, *nodes):
    return dict(id=str(key), type="folder", name=title, children=list(nodes))


def write(path, *nodes):
    roots = dict(bookmark_bar=folder(1, "Bar", *nodes),
                 other=folder(2, "Other", folder(10, "Safari Bookmarks", link(11))),
                 synced=folder(3, "Mobile", link(12)))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(roots=roots, version=1)), encoding="utf-8")
    return path


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return tmp_path


@pytest.fixture
def bar(local):
    return write(local / "Microsoft/Edge/User Data/Default/Bookmarks", link(4))


@pytest.mark.parametrize("browser", ["Microsoft/Edge/User Data/Default", "Google/Chrome/User Data/Profile 2"])
def test_tree_exact_order_and_titles_survive(local, browser):
    # Same display name, different addresses. Safari must see both.
    one = "http://example.org/a%20b?x=1&y=2#part"
    two = "https://example.com/"
    path = write(local / browser / "Bookmarks", link(50, url=one), link(5, url=two),
                 folder(8, "A / B", link(7, "Grüße 👋"), folder(6, "A", folder(9, "Empty"))),
                 link(4, url=two))
    before = path.read_bytes()
    pin = source.profile_key(path)
    assert source.read_bar(path, expected_profile=pin) == [
        {"title": "Same title", "url": one}, {"title": "Same title", "url": two},
        {"title": "A / B", "children": [
            {"title": "Grüße 👋", "url": "https://example.org/"},
            {"title": "A", "children": [{"title": "Empty", "children": []}]}]},
        {"title": "Same title", "url": two}]
    assert path.read_bytes() == before


@pytest.mark.parametrize("nodes", [
    [], [folder(4, "Empty")], [link(4), folder(6, "Safari Bookmarks", link(7))],
    [link(4), link(4)], [link(1)], [link(4, "  ")], [link(4, "Bad\nname")],
    [link(4), link(5, url="javascript:void(0)")], [link(4, url="https://user@host.invalid/")],
    [link(4), link(5, url="edge://settings")], [link(4), {"id": "7", "name": "x", "type": "folder"}],
    [link(4), dict(folder(5, "Ambiguous"), url="https://example.test")],
    [link(4), dict(link(5), children=[])], [link(4), {"type": "unknown"}], [link(4), None],
])
def test_refuse_uncertain_bar_instead_of_partial_tree(bar, nodes):
    write(bar, *nodes)
    with pytest.raises(ValueError):
        source.read_bar(bar)


@pytest.mark.parametrize("data", [
    b"{}", b'{"version":1', b"\xff", b'{"version":1,"roots":{}}',
    b'"private"', b"[" * 3000 + b"]" * 3000,
])
def test_refuse_unreadable_snapshot(bar, data):
    bar.write_bytes(data)
    with pytest.raises(ValueError, match="^Cannot read a complete bookmark bar$"):
        source.read_bar(bar)


def test_duplicate_fields_and_unknown_versions_rejected(bar):
    raw = bar.read_bytes()
    for replacement in [b'"version": 2', b'"version": true', b'"version": 1, "version": 1']:
        bar.write_bytes(raw.replace(b'"version": 1', replacement))
        with pytest.raises(ValueError):
            source.read_bar(bar)


def test_size_and_nesting_limits(bar, monkeypatch):
    write(bar, folder(4, "Nested", folder(5, "Inside", link(6))))
    with monkeypatch.context() as patch:
        patch.setattr(source, "_MAX_BYTES", bar.stat().st_size - 1)
        with pytest.raises(ValueError):
            source.read_bar(bar)
    with monkeypatch.context() as patch:
        patch.setattr(source.store, "MAX_LINKS", 2)
        with pytest.raises(ValueError):
            source.read_bar(bar)
    monkeypatch.setattr(source, "_MAX_DEPTH", 2)
    with pytest.raises(ValueError):
        source.read_bar(bar)


def test_mixed_account_store_never_silently_treated_as_full_bar(bar):
    bar.with_name("AccountBookmarks").write_bytes(b"{}")
    with pytest.raises(ValueError):
        source.read_bar(bar)


def test_pin_survives_normal_atomic_refresh_but_not_profile_replacement(bar):
    pin = source.profile_key(bar)
    write(bar.with_name("Bookmarks.tmp"), link(6, "New")).replace(bar)
    assert source.read_bar(bar, expected_profile=pin)[0]["title"] == "New"
    bar.parent.rename(bar.parent.with_name("Old"))
    write(bar, link(7, "Unrelated"))
    with pytest.raises(ValueError):
        source.read_bar(bar, expected_profile=pin)


def test_replacement_during_read_fails_even_with_same_length(bar, monkeypatch):
    replacement = write(bar.with_name("Bookmarks.tmp"), link(5))
    assert replacement.stat().st_size == bar.stat().st_size
    original = Path.open

    def replace_then_open(path, *args, **kwargs):
        if path == bar:
            replacement.replace(bar)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", replace_then_open)
    with pytest.raises(ValueError):
        source.read_bar(bar)


def test_pin_never_follows_other_profile_or_unrelated_paths(local, bar):
    pin = source.profile_key(bar)
    other = write(bar.parent.parent / "Profile 2/Bookmarks", link(7))
    with pytest.raises(ValueError):
        source.read_bar(other, expected_profile=pin)
    for path in (local / "Default/Bookmarks", bar.with_name("Bookmarks.bak"),
                 bar.parent.parent / "Guest Profile/Bookmarks", bar.parent / "../Default/Bookmarks"):
        with pytest.raises(ValueError):
            source.profile_key(path)


@pytest.mark.parametrize("redirect", ["junction", "file_reparse", "hardlink"])
def test_do_not_follow_redirected_profile_or_file(bar, monkeypatch, redirect):
    pin = source.profile_key(bar)
    original = Path.lstat
    target = bar.parent if redirect == "junction" else bar

    def redirected(path):
        info = original(path)
        if path != target:
            return info
        attrs = {k: getattr(info, k) for k in dir(info) if k.startswith("st_")}
        if redirect == "hardlink":
            attrs["st_nlink"] = 2
        else:
            attrs["st_file_attributes"] = stat.FILE_ATTRIBUTE_REPARSE_POINT
        return SimpleNamespace(**attrs)

    monkeypatch.setattr(Path, "lstat", redirected)
    monkeypatch.setattr(Path, "open", lambda *_: pytest.fail("Opened a redirected bookmarks file"))
    with pytest.raises(ValueError):
        source.read_bar(bar, expected_profile=pin)
