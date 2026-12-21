"""Synthetic, no user data, no AppKit or operating-system events."""
from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace
import sys

import pytest

from experiments.bookmarks import mac_receiver as receiver


def link(n, title="Same title"):
    return {"title": title, "url": f"https://example.org/{n}"}


def folder(*rows, title="Projects"):
    return {"title": title, "children": list(rows)}


@pytest.fixture
def editor(monkeypatch):
    local = SimpleNamespace(tree=[link(1), folder(link(2), link(3))], offers=[])
    monkeypatch.setattr(receiver, "read_favorites", lambda: deepcopy(local.tree))
    monkeypatch.setattr(receiver, "_offer_drag", lambda *a: pytest.fail("Unexpected write offer"))
    return local


def test_exact_match_needs_no_change_with_or_without_baseline(editor):
    tree = deepcopy(editor.tree)
    assert receiver.apply_favorites(tree, None, apply=True) == "matched"
    assert receiver.apply_favorites(tree, [link(5)], apply=True) == "matched"
    assert receiver.apply_favorites([link(5)], None, apply=True) == "review"


def test_assisted_nested_insertion_and_subsequent_recheck(editor, monkeypatch):
    source = [link(1), folder(link(2), link(7), link(3))]
    baseline = deepcopy(editor.tree)
    assert receiver.apply_favorites(source, baseline) == "ready"

    def drag(change, approved):
        assert approved == baseline
        assert change == receiver._Insert(("Projects",), 2, "Same title", link(7)["url"])
        editor.offers.append(change)
        editor.tree = deepcopy(source)
        return True

    monkeypatch.setattr(receiver, "_offer_drag", drag)
    assert receiver.apply_favorites(source, baseline, apply=True) == "applied"
    assert receiver.apply_favorites(source, baseline, apply=True) == "matched"
    assert len(editor.offers) == 1


@pytest.mark.parametrize("position", [0, 1, 2])
def test_direct_placement_counts_folders_and_allows_same_title(editor, position):
    after = [*editor.tree]
    after.insert(position, link(4))
    assert receiver.apply_favorites(after, editor.tree) == "ready"
    assert receiver._insertion(editor.tree, after).position == position + 1


@pytest.mark.parametrize("source", [
    [link(1)],  # removal
    [link(1), folder(link(2), link(3)), folder(link(4))],
    [link(1, "New title"), folder(link(2), link(3))],
    [link(1), folder(link(2), link(3)), link(4), link(5)],
    [link(1), folder(link(2), link(3)), link(1)],
    [link(1), folder(link(3), link(2))],
    [link(1), folder(link(2), link(3)), {"title": "New", "url": "https://EXAMPLE.org:443/2"}],
    [link(1), folder(link(2), link(3)), {"title": "New", "url": "file:///test"}],
    [link(1), folder(link(2), link(3)), {"title": "New", "url": "https://person@example.org/"}],
    [link(1), folder(link(2), link(3)), {"title": "\n", "url": "https://example.org/"}],
    [link(1), folder(link(2), link(3)), {"title": "Bad", "children": [], "url": ""}],
])
def test_reject_ambiguous_or_unsupported_changes_before_offer(editor, source):
    assert receiver.apply_favorites(source, editor.tree, apply=True) == "review"


def test_same_named_folders_need_review(editor):
    editor.tree = [folder(link(1)), folder(link(2))]
    source = [folder(link(1)), folder(link(2), link(3))]
    assert receiver.apply_favorites(source, editor.tree, apply=True) == "review"


def test_changed_immediately_before_drag(editor, monkeypatch):
    reads = iter([editor.tree, [link(8)]])
    monkeypatch.setattr(receiver, "read_favorites", lambda: next(reads))
    assert receiver.apply_favorites([*editor.tree, link(4)], editor.tree, apply=True) == "changed"


@pytest.mark.parametrize("outcome,expected", [
    ("cancel", "cancelled"), ("lost", "applied"), ("wrong-position", "uncertain"),
    ("exception", "uncertain"), ("wrong-folder", "uncertain"), ("wrong-title", "uncertain"),
])
def test_unconfirmed_placement_is_never_replayed(editor, monkeypatch, outcome, expected):
    source = [*editor.tree, link(4)]

    def drag(change, approved):
        editor.offers.append(change)
        if outcome == "cancel":
            return False
        if outcome == "lost":
            editor.tree = deepcopy(source)
        if outcome in ("exception", "lost"):
            raise RuntimeError("No reply")
        if outcome == "wrong-position":
            editor.tree = [link(4), *editor.tree]
        if outcome == "wrong-folder":
            editor.tree = [link(1), folder(link(2), link(3), link(4))]
        if outcome == "wrong-title":
            editor.tree = [*editor.tree, link(4, "Unexpected")]
        return True

    monkeypatch.setattr(receiver, "_offer_drag", drag)
    assert receiver.apply_favorites(source, editor.tree, apply=True) == expected
    assert len(editor.offers) == 1


def element(role, *children, **attributes):
    return {"AXRole": role, "AXChildren": list(children), **attributes}


def row(depth, name, address=None):
    label = element("AXStaticText", AXValue=name)
    parts = [label] if address else [element("AXDisclosureTriangle"), label]
    value = element("AXTextField", AXValue=address or "")
    return element("AXRow", element("AXCell", *parts), element("AXCell", value),
                   AXDisclosureLevel=depth, AXDisclosing=not address)


@pytest.fixture
def safari(monkeypatch):
    rows = [row(0, "Favorites"), row(1, "Same title", link(1)["url"]),
            row(1, "Projects"), row(2, "Same title", link(2)["url"]),
            row(0, "Not in scope"), row(1, "Ignored", "https://example.org/elsewhere")]
    outline = element("AXOutline", AXRows=rows, AXRowCount=len(rows),
                      AXColumns=[{}, {"AXHeader": {"AXTitle": "Address"}}])
    search = element("AXTextField", AXSubrole="AXSearchField", AXValue="")
    window = element("AXWindow", search, element("AXScrollArea", outline))
    data = SimpleNamespace(rows=rows, outline=outline, window=window, search=search, active=True)
    app = SimpleNamespace(isActive=lambda: data.active, processIdentifier=lambda: 100)
    kit = SimpleNamespace(NSRunningApplication=SimpleNamespace(
        runningApplicationsWithBundleIdentifier_=lambda bundle: [app] if bundle == "com.apple.Safari" else []))
    services = SimpleNamespace(
        AXIsProcessTrusted=lambda: True, AXUIElementCreateApplication=lambda pid: {"AXFocusedWindow": window},
        kAXErrorSuccess=0, kAXErrorAttributeUnsupported=-1, kAXErrorNoValue=-2,
        AXUIElementCopyAttributeValue=lambda obj, key, unused: (0, obj[key]) if key in obj else (-1, None))
    monkeypatch.setattr(receiver, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setitem(sys.modules, "AppKit", kit)
    monkeypatch.setitem(sys.modules, "ApplicationServices", services)
    monkeypatch.setitem(sys.modules, "objc", SimpleNamespace(autorelease_pool=nullcontext))
    return data


def test_reader_scopes_to_real_root_and_reads_cells_in_order(safari):
    assert receiver.read_favorites() == [link(1), folder(link(2))]
    safari.rows[0]["AXChildren"][0]["AXChildren"][1]["AXValue"] = "Favoriten"
    safari.outline["AXColumns"][1]["AXHeader"]["AXTitle"] = "Adresse"
    assert receiver.read_favorites() == [link(1), folder(link(2))]


@pytest.mark.parametrize("count", [1, 2, 4, 9])
def test_safari_folder_address_is_an_exact_child_count(safari, count):
    rows = safari.rows
    rows[2]["AXChildren"][1]["AXChildren"][0]["AXValue"] = f"{count} item" + ("s" if count != 1 else "")
    rows[3:4] = [row(2, "Same title", link(i)["url"]) for i in range(2, count + 2)]
    safari.outline["AXRowCount"] = len(rows)
    assert receiver.read_favorites() == [link(1), folder(*(link(i) for i in range(2, count + 2)))]


@pytest.mark.parametrize("displayed", ["0 items", "2 items", "1 items", "1 item extra", "https://example.invalid/"])
def test_do_not_treat_inconsistent_folder_metadata_as_complete(safari, displayed):
    safari.rows[2]["AXChildren"][1]["AXChildren"][0]["AXValue"] = displayed
    with pytest.raises(receiver.Unavailable):
        receiver.read_favorites()


@pytest.mark.parametrize("problem", ["collapsed", "filtered", "incomplete", "two-roots",
                                     "non-root", "wrong-header", "inactive", "depth", "wrong-window"])
def test_no_offer_on_ambiguous_or_partial_safari_reads(safari, monkeypatch, problem):
    if problem == "collapsed":
        safari.rows[2]["AXDisclosing"] = False
    elif problem == "filtered":
        safari.search["AXValue"] = "target"
    elif problem == "incomplete":
        safari.outline["AXRowCount"] += 1
    elif problem == "two-roots":
        safari.rows[4] = row(0, "Favorites")
    elif problem == "non-root":
        safari.rows[0], safari.rows[4] = safari.rows[4], safari.rows[0]
    elif problem == "wrong-header":
        safari.outline["AXColumns"][1]["AXHeader"]["AXTitle"] = "Date"
    elif problem == "inactive":
        safari.active = False
    elif problem == "depth":
        safari.rows[3]["AXDisclosureLevel"] = 3
    elif problem == "wrong-window":
        safari.window["AXChildren"].append(element("AXSheet"))
    monkeypatch.setattr(receiver, "_offer_drag", lambda *a: pytest.fail("Unexpected write offer"))
    before = [link(1), folder(link(2))]
    assert receiver.apply_favorites([*before, link(3)], before, apply=True) == "unavailable"


def test_web_urls_type_uses_native_pasteboard_conversion(monkeypatch):
    bundle = SimpleNamespace(load=lambda: True)
    frameworks = SimpleNamespace(bundleWithPath_=lambda path: bundle)
    monkeypatch.setitem(sys.modules, "Foundation", SimpleNamespace(NSBundle=frameworks))

    def variables(cs, api, declarations):
        assert cs is bundle
        api["kUTTagClassNSPboardType"] = "native-pasteboard-type"

    def functions(cs, api, declarations):
        def convert(tag_class, identifier, conforms):
            assert tag_class == "native-pasteboard-type"
            assert identifier == "WebURLsWithTitlesPboardType"
            assert conforms is None
            return "dyn.synthetic.urls"
        assert cs is bundle
        api["UTTypeCreatePreferredIdentifierForTag"] = convert

    monkeypatch.setitem(sys.modules, "objc", SimpleNamespace(
        loadBundleVariables=variables, loadBundleFunctions=functions))
    assert receiver._web_urls_type.__wrapped__() == "dyn.synthetic.urls"


@pytest.mark.parametrize("different", [False, True])
def test_drag_source_checks_baseline_at_mouse_down_and_can_only_start_once(editor, monkeypatch, different):
    class Button:
        def __init_subclass__(cls, *, protocols):
            assert protocols == ["NSDraggingSource"]

        def convertPoint_fromView_(self, point, view):
            return point

        def beginDraggingSessionWithItems_event_source_(self, items, event, source):
            editor.offers.append(items)

    class Board(dict):
        def setString_forType_(self, value, key):
            self[key] = value
            return True

        setPropertyList_forType_ = setString_forType_

    board = Board()
    icon = SimpleNamespace(size=lambda: (1, 1))
    item = SimpleNamespace(setDraggingFrame_contents_=lambda frame, image: None)
    kit = SimpleNamespace(
        NSButton=Button, NSPasteboardItem=SimpleNamespace(alloc=lambda: SimpleNamespace(init=lambda: board)),
        NSDraggingItem=SimpleNamespace(alloc=lambda: SimpleNamespace(initWithPasteboardWriter_=lambda w: item)),
        NSImage=SimpleNamespace(imageWithSystemSymbolName_accessibilityDescription_=lambda *a: icon))
    monkeypatch.setitem(sys.modules, "AppKit", kit)
    monkeypatch.setitem(sys.modules, "objc", SimpleNamespace(protocolNamed=lambda name: name))
    monkeypatch.setattr(receiver, "_web_urls_type", lambda: "dyn.synthetic.urls")
    button = receiver._drag_class.__wrapped__()()
    button.started = button.finished = False
    button.baseline = deepcopy(editor.tree)
    button.change = receiver._insertion(editor.tree, [*editor.tree, link(4)])
    if different:
        editor.tree.reverse()
    for _ in range(2):
        button.mouseDown_(SimpleNamespace(locationInWindow=lambda: (0, 0)))
    if different:
        assert not editor.offers and not board and not button.started
    else:
        assert editor.offers == [[item]] and button.started
        assert board["public.url"] == link(4)["url"]
        assert board["public.url-name"] == link(4)["title"]
        assert "WebURLsWithTitlesPboardType" not in board
        assert board["dyn.synthetic.urls"] == [[link(4)["url"]], [link(4)["title"]]]
