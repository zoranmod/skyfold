"""Mac-only, assisted receiver for an ordered, authenticated browser bar.

Open Safari > Edit Bookmarks with Favorites and its subfolders expanded.
Reading never expands folders, launches a browser or asks for permission.
Only a local --apply may offer a native link drag. The operator places it,
then the caller must accept only a complete read-back. Never retry a drag.

Run this from the main thread of a standalone Mac process with PyObjC
(ApplicationServices and Cocoa). No Skyfold account or browser storage access.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cache
import sys
from urllib.parse import urlsplit

from skyfold.favorites_wire import validate


class Unavailable(RuntimeError):
    """Safari's complete, unfiltered Favorites tree could not be established."""


class _PanelUnavailable(Unavailable):
    """The control could not be created. A drag never started."""


def _require(condition):
    if not condition:
        raise Unavailable


def _url_key(address):
    """Conservative duplicate check. Always compare full trees without rewriting URLs."""
    _require(isinstance(address, str) and 0 < len(address) <= 8192 and "\\" not in address
             and not any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in address))
    url = urlsplit(address)
    _require(url.scheme in ("https", "http") and url.hostname and url.username is None
             and url.port != 0)
    port = url.port or (443 if url.scheme == "https" else 80)
    return (url.scheme, url.hostname.encode("idna"), port, url.path or "/", url.query, url.fragment)


def _links(rows):
    for row in rows:
        if "url" in row:
            yield _url_key(row["url"])
        else:
            yield from _links(row["children"])


@dataclass(frozen=True)
class _Insert:
    folders: tuple[str, ...]
    position: int  # One-based, counting folders as well as links.
    title: str
    address: str


def _insertion(old, new, path=()):
    """Prove there is exactly one extra link and no edits, moves or removed rows."""
    if len(new) == len(old) + 1:
        i = next((i for i, row in enumerate(old) if row != new[i]), len(old))
        if "url" in new[i] and old[i:] == new[i + 1:]:
            return _Insert(path, i + 1, new[i]["title"], new[i]["url"])
    if len(new) != len(old):
        return None
    changes = [(a, b) for a, b in zip(old, new) if a != b]
    if len(changes) != 1:
        return None
    a, b = changes[0]
    if "children" not in a or "children" not in b or a["title"] != b["title"]:
        return None
    if sum(r["title"].casefold() == a["title"].casefold() for r in old) != 1:
        return None
    return _insertion(a["children"], b["children"], path + (a["title"],))


def apply_favorites(source: list, baseline: list | None, *, apply=False) -> str:
    """Run under the paired receiver's lock and durable attempt journal.

    Only 'matched' or 'applied' acknowledges a snapshot. An uncertain drag
    requires inspection, even after a restart or a pasteboard timeout.
    """
    try:
        validate(source)
        if baseline is not None:
            validate(baseline)
        previous = set(_links(baseline)) if baseline is not None else set()
    except (ValueError, Unavailable):
        return "review"
    try:
        actual = read_favorites()
        if actual == source:
            return "matched"
        if baseline is None:
            return "review"
        if actual != baseline:
            return "changed"
        change = _insertion(baseline, source)
        if (change is None or not all(s.isprintable() for s in (*change.folders, change.title))
                or _url_key(change.address) in previous):
            return "review"
        if apply is not True:
            return "ready"
        if read_favorites() != baseline:
            return "changed"
    except ValueError:
        return "review"
    except Unavailable:
        return "unavailable"

    try:
        if not _offer_drag(change, baseline):
            return "cancelled"
    except _PanelUnavailable:
        return "unavailable"
    except Exception:
        # The callback may have failed after Safari accepted the drop.
        pass
    try:
        if read_favorites() == source:
            return "applied"
    except Unavailable:
        pass
    return "uncertain"


def _one(values):
    _require(len(values) == 1)
    return values[0]


def _walk(get, element, *, skip=()):
    stack = [element]
    for _ in range(2000):
        if not stack:
            return
        child = stack.pop()
        role = get(child, "AXRole")
        if role not in skip:
            yield child, role
            if role != "AXOutline":
                stack.extend(reversed(get(child, "AXChildren", [])))
    raise Unavailable


def _cell(get, cell):
    _require(get(cell, "AXRole") == "AXCell")
    values = [get(el, "AXValue", "") for el, role in _walk(get, cell)
              if role in ("AXStaticText", "AXTextField")]
    return str(_one(values)) if values else ""


def _outline(get, outline):
    """Read only descendants of the unique top-level Favorites folder."""
    columns = get(outline, "AXColumns")
    _require(len(columns) == 2)
    header = get(columns[1], "AXHeader")
    label = get(header, "AXTitle", "") or get(header, "AXDescription", "")
    _require(label in ("Address", "Adresse"))
    rows = get(outline, "AXRows")
    _require(len(rows) == get(outline, "AXRowCount", len(rows)))
    root = []
    parents = []
    folder_counts = []
    found = False
    for index, row in enumerate(rows):
        _require(get(row, "AXRole") == "AXRow")
        level = get(row, "AXDisclosureLevel")
        if level == 0:
            parents = []
        elif not parents:
            continue
        cells = [cell for cell in get(row, "AXChildren") if get(cell, "AXRole") == "AXCell"]
        _require(len(cells) == 2)
        title = _cell(get, cells[0])
        if not level and title not in ("Favorites", "Favoriten"):
            continue
        folder = any(role == "AXDisclosureTriangle" for _, role in _walk(get, row))
        if not level:
            _require(index == 0 and folder and not found and get(row, "AXDisclosing"))
            found = True
            parents = [root]
            continue
        _require(0 < level <= len(parents))
        del parents[level:]
        address = _cell(get, cells[1])
        if folder:
            _require(get(row, "AXDisclosing"))
            node = {"title": title, "children": []}
            # Safari may display "9 items" in a folder's Address cell.
            # Defer verification until every immediate child has been read.
            if address:
                folder_counts.append((node["children"], address))
            parents[-1].append(node)
            parents.append(node["children"])
        else:
            _require(address)
            parents[-1].append({"title": title, "url": address})
    _require(found)
    for children, displayed in folder_counts:
        count = len(children)
        unit = ("item" if count == 1 else "items") if label == "Address" else (
            "Objekt" if count == 1 else "Objekte")
        _require(displayed == f"{count} {unit}")
    validate(root)
    return root


def _read_window(get, window):
    outlines = []
    for element, role in _walk(get, window, skip=("AXWebArea", "AXRow")):
        _require(role not in ("AXSheet", "AXDialog"))
        if role == "AXOutline":
            outlines.append(element)
        if role == "AXSearchField" or get(element, "AXSubrole", "") == "AXSearchField":
            _require(not get(element, "AXValue"))
    return _outline(get, _one(outlines))


def read_favorites() -> list:
    """Require two equal ordered reads. No menu, key, disclosure or selection actions."""
    if sys.platform != "darwin":
        raise Unavailable
    try:
        import AppKit
        import ApplicationServices as ax
        import objc

        def get(element, attribute, default=None):
            error, value = ax.AXUIElementCopyAttributeValue(element, attribute, None)
            if error in (ax.kAXErrorAttributeUnsupported, ax.kAXErrorNoValue) and default is not None:
                return default
            _require(error == ax.kAXErrorSuccess and value is not None)
            return value

        # --watch runs without a persistent AppKit event loop to drain the pool.
        with objc.autorelease_pool():
            _require(ax.AXIsProcessTrusted())
            app = _one(AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.Safari"))
            safari = ax.AXUIElementCreateApplication(app.processIdentifier())
            _require(app.isActive())
            first = _read_window(get, get(safari, "AXFocusedWindow"))
            _require(first == _read_window(get, get(safari, "AXFocusedWindow")))
            _require(app.isActive())
            return first
    except Exception:
        # Avoid logging the accessibility tree, titles or URLs.
        raise Unavailable from None


@cache
def _web_urls_type():
    """NSPasteboardItem expects a UTI, not Safari's legacy pasteboard name."""
    import objc
    from Foundation import NSBundle

    services = NSBundle.bundleWithPath_("/System/Library/Frameworks/CoreServices.framework")
    _require(services is not None and services.load())
    api = {}
    objc.loadBundleVariables(services, api, [("kUTTagClassNSPboardType", b"@")])
    objc.loadBundleFunctions(services, api, [
        ("UTTypeCreatePreferredIdentifierForTag", b"@@@@", "",
         {"retval": {"already_cfretained": True}})
    ])
    uti = api["UTTypeCreatePreferredIdentifierForTag"](
        api["kUTTagClassNSPboardType"], "WebURLsWithTitlesPboardType", None)
    _require(bool(uti))
    return uti


@cache
def _drag_class():
    import AppKit as kit
    import objc

    urls_type = _web_urls_type()

    class SkyfoldLinkSource(kit.NSButton, protocols=[objc.protocolNamed("NSDraggingSource")]):
        def acceptsFirstMouse_(self, event):
            return True

        def mouseDown_(self, event):
            # A drag can be initiated only by the operator, never by pasted
            # keystrokes or a simulated Option-drag of an existing bookmark.
            if self.started or self.finished:
                return
            try:
                if read_favorites() != self.baseline:
                    self.finished = True
                    return
                data = kit.NSPasteboardItem.alloc().init()
                _require(data.setString_forType_(self.change.address, "public.url"))
                _require(data.setString_forType_(self.change.title, "public.url-name"))
                _require(data.setPropertyList_forType_(
                    [[self.change.address], [self.change.title]], urls_type))
                item = kit.NSDraggingItem.alloc().initWithPasteboardWriter_(data)
                icon = kit.NSImage.imageWithSystemSymbolName_accessibilityDescription_("link", "Link")
                _require(icon is not None)
                point = self.convertPoint_fromView_(event.locationInWindow(), None)
                item.setDraggingFrame_contents_((point, icon.size()), icon)
                self.started = True
                self.beginDraggingSessionWithItems_event_source_([item], event, self)
            except Exception:
                self.finished = True

        def draggingSession_sourceOperationMaskForDraggingContext_(self, session, context):
            return kit.NSDragOperationCopy | kit.NSDragOperationLink

        def draggingSession_endedAtPoint_operation_(self, session, point, operation):
            self.finished = True

    return SkyfoldLinkSource


@cache
def _panel_app():
    """Finish AppKit startup once, including in the long-running assistant."""
    import AppKit as kit

    app = kit.NSApplication.sharedApplication()
    app.setActivationPolicy_(kit.NSApplicationActivationPolicyAccessory)
    app.finishLaunching()
    return app


def _offer_drag(change, baseline):
    """A temporary, nonactivating panel. No writes to the general pasteboard."""
    try:
        import AppKit as kit
        from Foundation import NSDate, NSDefaultRunLoopMode, NSLocale

        app = _panel_app()
        button = _drag_class().alloc().init()
        button.started = button.finished = False
        button.change, button.baseline = change, baseline
        panel = _panel(kit, button, change, NSLocale.preferredLanguages())
    except Exception:
        raise _PanelUnavailable from None
    panel.orderFrontRegardless()
    try:
        end = NSDate.dateWithTimeIntervalSinceNow_(90)
        while panel.isVisible() and not button.finished and end.timeIntervalSinceNow() > 0:
            # Return to AppKit regularly even when there is no mouse activity.
            tick = NSDate.dateWithTimeIntervalSinceNow_(0.04)
            event = app.nextEventMatchingMask_untilDate_inMode_dequeue_(
                kit.NSEventMaskAny, tick, NSDefaultRunLoopMode, True)
            if event is not None:
                app.sendEvent_(event)
            app.updateWindows()
    finally:
        panel.close()
    return button.started


def _panel(kit, button, change, languages):
    german = languages and languages[0].lower().replace("_", "-").split("-")[0] == "de"
    root = "Favoriten" if german else "Favorites"
    button.setTitle_("Diesen Link in Safari ziehen" if german else "Drag this link to Safari")
    button.setAccessibilityLabel_(button.title())
    button.setBezelStyle_(kit.NSBezelStyleRounded)
    trail = "  ›  ".join((root, *change.folders))
    labels = [f"{trail}  ·  Position {change.position}", change.title, urlsplit(change.address).netloc]
    views = [kit.NSTextField.labelWithString_(s) for s in labels]
    stack = kit.NSStackView.stackViewWithViews_([*views, button])
    stack.setOrientation_(kit.NSUserInterfaceLayoutOrientationVertical)
    inset = button.fittingSize().height / 2
    stack.setEdgeInsets_((inset, inset, inset, inset))
    size = stack.fittingSize()
    screen = kit.NSScreen.mainScreen().visibleFrame().size
    _require(0 < size.width < screen.width and 0 < size.height < screen.height)
    style = (kit.NSWindowStyleMaskTitled | kit.NSWindowStyleMaskClosable
             | kit.NSWindowStyleMaskNonactivatingPanel)
    panel = kit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        ((0, 0), size), style, kit.NSBackingStoreBuffered, False)
    panel.setReleasedWhenClosed_(False)
    panel.setTitle_("Skyfold · Safari-Favoriten" if german else "Skyfold · Safari Favorites")
    panel.setFloatingPanel_(True)
    panel.setHidesOnDeactivate_(False)
    panel.setContentView_(stack)
    panel.center()
    return panel
