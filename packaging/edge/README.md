# Edge Add-ons: submitting "Skyfold – Safari Bookmarks"

Build with `python extension/build.py`. The Edge package is
`dist/extension/skyfold-safari-bookmarks-store-<version>.zip`. It has no development `key`.
The store assigns its own ID. The portable app and the browser extension update separately.
Before submitting a package update, check the published version and
[increase the extension's manifest version](https://learn.microsoft.com/en-us/microsoft-edge/extensions-chromium/publish/update-extension).
Only submit the store package from the reviewed extension source.

Images (this folder): `logo-300x300.png`, `screenshot-1280x800.png`.
Privacy policy URL: https://github.com/zoranmod/skyfold/blob/main/extension/PRIVACY.md

After building, run `node packaging/edge/store-shot.cjs` from the repository root to refresh the two
preview images. This optional step uses a development copy of `playwright-core` with bundled Chromium.
It renders the packaged popup as a local page with sample counts, offline and without loading an extension.

## Store listing (English)

**Name:** Skyfold – Safari Bookmarks

**Short description** (shown in search):
See your Safari bookmarks in Edge. One-way updates from the free, portable Skyfold app for Windows.

**Description:**
Use Safari on your iPhone, iPad or Mac and Edge on Windows? This extension shows your Safari bookmarks in Edge, in a "Safari Bookmarks" folder under Other favorites, with the same folders and the same order as in Safari.

The extension checks the copy on this PC every 30 minutes, when Edge starts and when you click "Update now". For the latest changes, choose "Sync now" in Skyfold first. You can see both times in the extension.

How it works
• The free, open-source Skyfold app for Windows reads your Safari bookmarks from your own iCloud account (read-only).
• This extension gets them from Skyfold on your PC through the browser's native messaging. It never connects to the internet.
• By default it manages only the "Safari Bookmarks" folder it creates.
• Optional: choose "Manage a folder in Skyfold" and connect one of your own folders. In Skyfold's Bookmarks window you can then compare it with Safari, review additions, edits and deletions, and undo them. Smart Sync can add new Safari bookmarks to it by itself. The automatic Safari copy is paused while a folder is connected.

Requirements
• The portable version of Skyfold for Windows from https://github.com/zoranmod/skyfold. Connecting a folder needs Skyfold 1.6.0 or newer. The Microsoft Store edition supports HTML import instead.
• In Skyfold, turn on Settings → Bookmarks → Safari bookmarks and choose "Sync now".

Good to know
• Changes in Edge do not go back to Safari. When Safari changes, the extension replaces everything inside its folder. Keep your own favorites outside it.
• The Reading List and tab groups are left out.
• Not affiliated with Apple. Safari, iCloud, iPhone, iPad and Mac are trademarks of Apple Inc.

**Category:** Productivity
**Website:** https://github.com/zoranmod/skyfold
**Support:** https://github.com/zoranmod/skyfold/issues

## Store listing (German)

**Name:** Skyfold – Safari Bookmarks

**Description:**
Du nutzt Safari auf iPhone, iPad oder Mac und Edge unter Windows? Diese Erweiterung zeigt deine Safari-Lesezeichen in Edge: im Ordner „Safari Bookmarks“ unter „Weitere Favoriten“, mit denselben Ordnern und in derselben Reihenfolge wie in Safari.

Die Erweiterung prüft die Kopie auf diesem PC alle 30 Minuten, beim Start von Edge und wenn du auf „Jetzt aktualisieren“ klickst. Für die neuesten Änderungen wähle vorher in Skyfold „Synchronisieren“. Beide Zeiten siehst du in der Erweiterung.

So funktioniert es
• Die kostenlose Open-Source-App Skyfold für Windows liest deine Safari-Lesezeichen aus deinem eigenen iCloud-Account (nur lesend).
• Diese Erweiterung bekommt sie von Skyfold auf deinem PC, über das Native Messaging des Browsers. Sie verbindet sich nie mit dem Internet.
• Normalerweise verwaltet sie nur den Ordner „Safari Bookmarks“, den sie selbst anlegt.
• Optional: Verbinde einen eigenen Ordner mit Skyfold. Im Lesezeichen-Fenster von Skyfold vergleichst du ihn mit Safari, prüfst neue, geänderte und gelöschte Lesezeichen und machst Änderungen rückgängig. Smart Sync kann neue Safari-Lesezeichen selbst hinzufügen. Solange ein Ordner verbunden ist, pausiert die automatische Safari-Kopie.

Voraussetzungen
• Die portable Version von Skyfold für Windows von https://github.com/zoranmod/skyfold. Zum Verbinden eines Ordners brauchst du Skyfold 1.6.0 oder neuer. Die Version aus dem Microsoft Store unterstützt stattdessen den HTML-Import.
• Schalte in Skyfold unter Einstellungen → Lesezeichen die Safari-Lesezeichen ein und wähle „Synchronisieren“.

Gut zu wissen
• Änderungen in Edge gehen nicht zurück zu Safari. Ändert sich Safari, ersetzt die Erweiterung alles in ihrem Ordner. Bewahre eigene Favoriten außerhalb auf.
• Die Leseliste und Tabgruppen sind nicht enthalten.
• Nicht mit Apple verbunden. Safari, iCloud, iPhone, iPad und Mac sind Marken von Apple Inc.

## Notes for certification (paste into "Notes for certification")

This extension needs the companion desktop app Skyfold (open source, https://github.com/zoranmod/skyfold), which registers the native messaging host "com.skyfold.bookmarks" for this extension. Without it, the popup explains that Skyfold isn't set up and nothing else happens; the extension makes no network requests at all.

Permissions:
- bookmarks: to create and update its own "Safari Bookmarks" folder. If the user connects a folder in the popup, also to read that folder and make the changes the user reviewed or enabled in Skyfold. Nothing outside the chosen folders is changed.
- nativeMessaging: to receive the bookmarks from the Skyfold app on the same PC.
- storage: to remember its folder ID, a fingerprint of the last copy, the count, timestamps and status, and for a connected folder its ID, the profile's name and a random profile ID.
- alarms: to refresh every 30 minutes, and to check a connected folder about once a minute.

To check the setup message without an Apple account, use a fresh Edge profile on a test PC without the native host. Choose "Update now". The extension should explain that Skyfold needs setting up. It should create no folder.

For a live one-way check, use a separate test account and disposable browser profile. Use portable Skyfold, enable Settings → Bookmarks → Safari bookmarks, run "Sync now" and choose "Update now" in Edge. Look under Other favorites. Do not edit or replace any Skyfold cache file. The desktop app checks the account that owns the saved copy.

Source code of the extension: https://github.com/zoranmod/skyfold/tree/main/extension
