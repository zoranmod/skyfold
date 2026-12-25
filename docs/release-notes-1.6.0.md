**Skyfold 1.6.0 (public beta): an all-new look, safer syncing and a preview of the Bookmarks window.**

**Please update if you use iCloud Drive.** In 1.5.1 and earlier, renaming a folder in upper or lower case only (for example `docs` to `Docs`) could make Skyfold treat it as deleted when something else in it changed at the same time. The folder could go to the Recycle Bin and its files could then be deleted in iCloud. This is fixed. If a folder is missing, look in the Recycle Bin and in Recently Deleted on iCloud.com (30 days).

### An all-new look
We went through every window in detail and gave Skyfold one clean design: more room, thin lines instead of boxes, redrawn icons and the same buttons, menus and spacing everywhere. It should feel calm, uniform and premium, in every theme. We hope you like it as much as we do. [Before and now](https://github.com/zoranmod/skyfold#a-new-look).

### New
- **Problems are explained.** Click a problem in the tray panel to see what Skyfold was doing, why it most likely happened and whether you need to do anything.
- **Bookmarks window (preview, portable version).** Compare Safari with your browser, search, find duplicates, edit and undo. **Smart Sync** can copy new Safari bookmarks to the browser by itself and, if you choose it, edits and deletions too. The extension for Edge, Chrome and Firefox now comes with Skyfold: *Settings → Bookmarks → Browser extension*. Skyfold only reads Safari and never writes to it. [How bookmark sync works](https://github.com/zoranmod/skyfold/blob/main/docs/bookmarks.md).
- **One new link to your iPhone or iPad (experimental)**, with a file you import in Safari.
- **Switch services on and off.** iCloud Drive, Notes and Bookmarks have switches in Settings → General. What is off leaves the panel and the tray menu.

### Changed
- **A roomier tray panel.** Services take one line each, the state is in the header, and recent activity gets most of the space. Point at iCloud storage to see what takes the room.
- **Uploading photos asks first** and says that files already in the folder are sent too.
- **Clearer words.** The tray says *Waiting for your OK* when a deletion needs your decision. Notifications can be *Important only*. Every *Clear* says what it clears.
- **The update window shows everything new since your version**, not only the newest release.
- **Calmer Settings and truer themes.** Pages change in one smooth movement, and each theme keeps its look over any wallpaper. Skyfold now uses the Inter font.
- **Photos.** The title and the date lie on a small plate of their own, so you can read them over any photo.
- **Keyboard and screen readers** work better in Photos and in the tray panel.

### Fixed
- **Photos:** when Apple's server is busy, a deletion is tried again quietly instead of showing an error. One photo iCloud can't answer for no longer holds up the others.
- **iCloud Drive:** more checks before a move, replacement or deletion. A restored old copy of your folder no longer deletes or replaces anything newer.
- **Notes:** Word, Excel, ZIP and other attachments are saved. A note that keeps failing no longer downloads its attachments again and again.
- **Small screens and German text:** the tray panel, deletion questions, Photos and Activity fit, also at 150 % and 200 %.
- **Settings, sign-in and updates** recover better from a full disk, a locked or damaged file and an interrupted update.

Full list: [CHANGELOG](https://github.com/zoranmod/skyfold/blob/main/CHANGELOG.md).

### Download

Download `Skyfold-windows.zip` below, unzip and run `Skyfold.exe`. Already using Skyfold? It updates itself: *What's new* → *Update now*. Your settings and files stay as they are.

To check the download, compare it with `Skyfold-windows.zip.sha256`, or run `gh attestation verify Skyfold-windows.zip --repo zoranmod/skyfold`.

Windows Defender may flag a new, unsigned version by mistake (for example "Bearfoos.A!ml", a guess by resemblance). Check the download as above, and please report such a false alarm in an issue.

**Before and now**

![The tray panel before and now](https://raw.githubusercontent.com/zoranmod/skyfold/v1.6.0/docs/screenshots/new-look-panel.png)

![Settings before and now](https://raw.githubusercontent.com/zoranmod/skyfold/v1.6.0/docs/screenshots/new-look-settings.png)
