<p align="center">
  <img src="docs/screenshots/logo.png" width="96" alt="Skyfold logo">
</p>

<h1 align="center">Skyfold</h1>

<p align="center">
  <b>iCloud Photos, iCloud Drive, Apple Notes and Safari bookmarks on Windows, without iCloud for Windows.</b><br>
  A free, open-source tray app. Real files in real folders, synced in both directions.
</p>

<p align="center">
  <a href="https://zoranmod.github.io/skyfold/"><img alt="Website" src="https://img.shields.io/badge/website-zoranmod.github.io%2Fskyfold-8fb8ff"></a>
  <a href="../../releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/zoranmod/skyfold?label=download"></a>
  <a href="https://apps.microsoft.com/detail/9MZDRTPVZDMZ"><img alt="Get it from the Microsoft Store" src="https://img.shields.io/badge/Microsoft%20Store-get%20it-0078D4"></a>
  <a href="../../releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/zoranmod/skyfold/total?label=downloads"></a>
  <a href="LICENSE"><img alt="License: GPL v3" src="https://img.shields.io/badge/license-GPLv3-blue"></a>
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4">
</p>

<p align="center">
  <img src="docs/screenshots/flyout-dark.png" width="300" alt="Skyfold tray panel, dark theme">
  &nbsp;
  <img src="docs/screenshots/flyout-light.png" width="300" alt="Skyfold tray panel, light theme">
</p>

---

## Features

- **Made for Windows 11.** The tray panel, the tray menu and the notifications are see-through glass, Settings applies every change at once (no Save button), and there are Light, Dark and a nearly black OLED theme, plus Stealth and OLED Stealth (no colour at all: everything in greys, only errors in red). Skyfold's own small notifications appear in the corner of the screen, and the bell keeps them, also after a restart.
- **iCloud Photos.** Skyfold downloads photos, videos and Live Photo videos to a folder you choose. Keep them together, by year or by year and month. **For downloaded photos, deletions sync both ways by default.** Delete on your iPhone and the PC copy goes to the Recycle Bin. Delete on your PC and the photo goes to Recently Deleted in iCloud. You can turn off either direction in **Settings → Photos**.
- **Upload from the PC (optional).** Turn on *Upload photos and videos to iCloud Photos* (**Settings → Photos → Uploading**; Skyfold shows the folder and asks first) and photos and videos in the photos folder that Skyfold didn't download go up to iCloud Photos and appear on your iPhone, **including ones already there when you turn it on**. A file is sent once it has stayed unchanged for two minutes. Sending is **one-way**: the file stays an ordinary file on the PC, deleting it on the PC or on the iPhone doesn't delete it on the other side, and Skyfold doesn't download it back as a second copy. Album folders, hidden files and cloud placeholders are never sent.
- **One photos folder per Apple ID.** If you sign in with another Apple ID, Skyfold asks you to choose a photos folder for it; a folder that belongs to another Apple ID isn't synced. Downloaded photos sync deletions both ways; photos you send are one-way. Skyfold follows renamed and moved photos by their Windows file id; an editor that replaces the file plus a rename before the next check can still look like a deletion.
- **A Photos window, as on an iPad.** Click *Photos* in the tray panel: your synced photos and videos edge to edge, with *Years*, *Months* and *All Photos*, and Recently added, Favourites, Videos, Live Photos, Screenshots and your albums in the sidebar. A viewer with a film strip and the photo's details, smooth scrolling, `Ctrl` + wheel to make the photos larger or smaller, and the mouse's Back and Forward buttons. **A heart here is a heart on your iPhone**. *Delete* asks first and tells you whether the deletion will also go to iCloud. It reads the files already on your PC, so it works offline. Prefer File Explorer? Switch it off in **Settings → Photos**, and a click on *Photos* opens the photos folder instead.
- **Albums as folders.** Every album you made in Photos also appears under `Albums\`, as hard links that take **no extra disk space** (on a drive without hard links, such as a FAT or exFAT USB drive, they are full copies).
- **iCloud Drive, two-way.** Sync your whole Drive or just the folders you choose. Changes include new files, edits, moves, renames and deletions. If a file changed on both sides, Skyfold keeps both copies. Folders others share with you are download-only by default.
- **Apple Notes, read and searched on the PC.** Click *Notes* in the tray panel for a Notes window with your folders, your notes and the note itself, with its checklists, tables, pictures and scans. Search finds words in the text of your notes too, with or without accents, and you can zoom the text, sort the list and fill the screen. Every unlocked note is also saved as a web page in the same folders as in Notes, plus a `Notes.html` library you can open in any browser. One-way (iCloud → PC) and read-only.
- **Bookmarks.** Read your Safari bookmarks on the PC, compare browser profiles and review changes. Skyfold's iCloud access to Safari is read-only. The optional browser organizer uses portable Skyfold and the matching extension.
- **Find My.** See your devices, their battery levels and last-seen times, open a map or **Play sound**. Apple may ask you to sign in again to use Find My.
- **iCloud storage** at a glance in the tray panel. Point at it to see what Photos, Drive and the rest take.
- **Activity at a glance.** The tray panel's recent activity shows each sync pass together, and each service's line says when it was last checked. *All activity* opens the last 90 days: what was downloaded, uploaded and deleted, by service and by day, with the totals.
- **Problems explained.** Click a problem in the tray panel to see what Skyfold was doing, why it most likely happened (Apple's server busy, the connection dropped, the disk full…) and whether you need to do anything. When Apple is only busy, Skyfold tries again by itself before it shows anything.
- **Deletion safeguards.** Large deletions in Photos and iCloud Drive wait for your approval. If your sync folder or its drive is unavailable, Skyfold waits for it to come back.
- **Updates itself.** Skyfold tells you when a new version is out, shows what's new, and updates with one click (your settings and files stay as they are). The Microsoft Store copy is kept up to date by the Store.
- **Portable and light.** Unzip and run. Follows the Windows light/dark theme, or pick Light, Dark, a nearly black OLED theme, or Stealth and OLED Stealth without any colour. In English or German (*Settings → General → Language*).

> **Skyfold is a public beta.** Skyfold asks before deleting more photos or Drive files than your limit. Keep a backup of important files, especially if you enable changes in folders shared with you. Deleting a file there affects everyone and it does not go to your Recently Deleted. Please [report problems](https://github.com/zoranmod/skyfold/issues).

## Screenshots

<p>
  <a href="https://zoranmod.github.io/skyfold/#video">▶ <b>Watch Skyfold in 48 seconds</b></a> (on the website; the photos, files and notes in it are made up)
</p>
<p>
  <img src="docs/screenshots/photos-window.png" width="880" alt="The Photos window: a sidebar with Library, Recently added, Favourites, Videos, Live Photos and Screenshots, and a grid of (made-up) photos with Years, Months and All Photos">
</p>
<p>
  <img src="docs/screenshots/notes-window.png" width="880" alt="The Notes window: folders, your notes and the open note with a checklist and a table">
</p>
<p>
  <img src="docs/screenshots/first-run.png" width="360" alt="First run: choose the photos folder and layout">
  <img src="docs/screenshots/settings-drive.png" width="430" alt="Settings: iCloud Drive with chosen folders">
</p>
<p>
  <img src="docs/screenshots/drive-folders.png" width="430" alt="Choose which iCloud Drive folders to sync">
  <img src="docs/screenshots/settings-general.png" width="430" alt="Settings: General">
</p>
<p>
  <img src="docs/screenshots/delete-confirm.png" width="430" alt="Skyfold asks before a large deletion, with the photos as small pictures">
  <img src="docs/screenshots/find-my.png" width="430" alt="Find My: devices, battery and play sound">
</p>
<p>
  <img src="docs/screenshots/settings-bookmarks.png" width="430" alt="Settings: Safari bookmarks for Firefox, Chrome and Edge">
  <img src="docs/screenshots/update.png" width="430" alt="A new version: what's new, and Update now">
</p>
<p>
  <img src="docs/screenshots/bookmarks-window.png" width="880" alt="The Bookmarks window (preview): Safari compared with a folder in Edge, with (made-up) bookmarks that only one of them has">
</p>
<p>
  <img src="docs/screenshots/activity.png" width="600" alt="The Activity window: downloaded, uploaded and deleted files and problems for the last 7 days, and the changes by day, each sync pass on a card of its own">
</p>

<a id="safari-bookmarks-in-firefox-or-chrome"></a>

## Safari bookmarks in Chrome, Edge and Firefox

1. In Skyfold: **Settings → Bookmarks**, turn it on (the file goes to your Documents folder unless you choose another), then **Sync now**. (Before 1.0.24 this was under *Settings → Notes*.)
2. Skyfold writes **`Safari Bookmarks.html`** and refreshes it every 6 hours and when you click **Sync now**.
3. Import it once:
   - **Chrome** → *Bookmarks and lists* → *Import bookmarks and settings* → *Import Bookmarks from HTML file*.
   - **Microsoft Edge** → *Settings* → *Profiles* → *Import browser data* → *Import browser data now* → *Favorites or bookmarks HTML file*.
   - **Firefox** → Ctrl+Shift+O → *Import and Backup* → *Import Bookmarks from HTML…*
4. Your bookmarks appear in a **Safari Bookmarks** folder, with the same folders and order as in Safari. Deleted bookmarks, tab groups and the Reading List are left out.

**Automatic refresh in Edge and Chrome.** The extension comes with the portable Skyfold, so no store is needed:

1. In Skyfold, open **Settings → Bookmarks → Browser extension** and click **Open folder**. This also copies the folder's path.
2. In the browser, open `edge://extensions` or `chrome://extensions` and turn on **Developer mode**.
3. Click **Load unpacked**, paste the path and choose the folder.

Skyfold renews that folder when it updates itself; restart the browser afterwards. Some browsers remind you at times that a developer-mode extension is on. Firefox only keeps extensions signed by Mozilla, and Skyfold's isn't signed yet, so use the HTML file there.

In Edge you can instead install [Skyfold – Safari Bookmarks](https://microsoftedge.microsoft.com/addons/detail/ggcdepiimncfgfelhikkbjpdfikmfhdj) from Edge Add-ons. The [extension](extension/) reads the last copy that Skyfold saved on your PC. It checks every 30 minutes and when you click *Update now*. For the latest bookmarks, click **Sync now** in Skyfold first. Look for **Safari Bookmarks** under *Other favorites*. If you use the Microsoft Store version of Skyfold, use the HTML file instead. The extension requires the portable version.

**Changes in the browser do not go back to Safari.** Skyfold needs *Access iCloud Data on the Web* (see Requirements).

- **HTML import** creates a separate copy. Importing again can add a second folder. Before removing an old copy, move any bookmarks you added to a safe place.
- **The Edge extension** replaces the contents of its folder when the Safari copy changes. Keep personal bookmarks outside that folder. Signing out of Skyfold leaves the browser copy in place. Your browser may sync it to other devices.

### Organize browser bookmarks (preview)

This needs the portable Skyfold 1.6.0 or newer and version 1.1.0 or newer of the extension. That version comes with Skyfold (see above). Edge Add-ons gets it separately and may still have 1.0.0 for a while. The older extension keeps refreshing the Safari copy and can't connect a folder. Try the organizer on a separate folder first and keep a backup of your bookmarks. It has been tested with synthetic data in Edge, Chromium and Firefox. Chrome, Brave, Vivaldi, Opera and Opera GX are selectable but still need individual release checks. The Microsoft Store app cannot connect to the extension.

1. Turn on **Bookmarks** in **Settings → General**. You can also toggle Notes and iCloud Drive here. Disabled services disappear from the panel and tray menu.
2. In the extension choose **Manage a folder in Skyfold**. Name this profile and choose one folder, or explicitly confirm **All personal folders** if offered. Repeat for each profile. The organizer pauses the Safari mirror in that profile. The mirror folder, managed items and non-HTTP(S) links are excluded.
3. Open **Bookmarks** from the tray. Compare two sources, inspect differences and review additions. In a browser profile, right-click a bookmark for actions or use double-click or Enter to edit it. **Save** queues an addition, edit or move. Deleting a bookmark requires confirmation. The row shows the pending change until the browser checks in. Safari stays read-only. The browser's own sync may propagate these edits to other devices. A missing bookmark never causes an automatic deletion.
4. Use **History & undo** to check results or cancel a queued change. The extension checks after edits and about once a minute while the browser is running. A closed browser must reconnect. This interval does not change the six-hour Safari refresh. If a result is uncertain, inspect the browser before trying again.

**Smart Sync** is optional and directional. It copies new unique addresses into the chosen destination folder (Other Bookmarks for the whole profile). Existing differences, duplicates, batches over 25 new links, edits and deletions need review. Skyfold checks Safari edits and returning addresses against its saved snapshot and rechecks queued copies against the latest local export when the browser reconnects. After upgrading from an older cache, the first complete export establishes a new baseline for automatic copies. Review differences manually. If Safari itself brings back an old address, Smart Sync leaves a new link with the same name in the same folder for you to review. A copy with a different name that Skyfold never saw before can't be told from a new bookmark. Safari remains read-only.

**Edits and deletions from Safari** are a separate choice when you turn on Smart Sync from Safari. They only reach links that Smart Sync added and you have not changed in the browser. An edit is carried when two Safari reads in a row show it. A deletion waits at least 24 hours and three reads. If more than 5 links, or a quarter of them, disappear within a day, they stay in the browser and the window says how many. Moves between Safari folders are not carried. Undo any change in **History & undo**.

**iPhone & iPad (experimental).** For one new Edge or Chrome bookmark, open **Bookmarks → iPhone & iPad**. No extension or Mac is required for this route. Review one link, save the unencrypted import file to your synced iCloud Drive folder, then import it on **one device only**. Check both devices afterwards. [Read the steps and limits first](docs/favorites.md#iphone-and-ipad). This does not enable automatic writes to Safari.

**Safari Favorites (development preview).** A separate opt-in [Mac companion](docs/favorites.md) compares the Edge or Chrome bookmarks bar with the actual Safari Favorites folder. Skyfold sends encrypted snapshots through full iCloud Drive sync. This requires a matching initial tree, a Mac with Safari’s bookmark editor open and a manual drag for a single new link. It does not provide unattended or two-way Safari sync.

**Backups** offers up to ten previous versions of each connected browser selection. Review missing addresses before restoring them. Existing links stay in place. If a folder is gone, check the proposed destination. **Disconnect folder**, switching off Bookmarks, changing Apple accounts or signing out clears local organizer history when cleanup succeeds. Export important links to a new HTML file first. See the [extension privacy policy](extension/PRIVACY.md).

## Why not iCloud for Windows?

Apple's app works for many people. Skyfold is for when it doesn't suit you:

| | Skyfold | iCloud for Windows |
|---|---|---|
| Files | Real files on disk, always available offline | Mostly online-only placeholders in Explorer |
| Photos layout | One folder, by year, or by year/month; albums as hard-linked folders | Apple's layout |
| New photos from the PC | Optional: photos and videos you add to the folder go to iCloud Photos | Yes |
| Apple Notes | Read and searched in Skyfold, and saved as web pages | Not available |
| Safari bookmarks | One-way: HTML export, automatic refresh in Edge, or copied to a browser folder with Smart Sync (preview) | Two-way with [iCloud Bookmarks](https://support.apple.com/guide/icloud-windows/bookmarks-icw4a50de3c3/icloud) |
| Install | Microsoft Store app, or a portable zip with no installer | Microsoft Store app |
| Source | Open source (GPLv3) | Closed source |

Apple's app does things Skyfold doesn't: passwords/keychain, two-way bookmark sync, mail/contacts/calendar, and online-only files. If you need those, keep using it.

## Install

**From the Microsoft Store:** get Skyfold from the [Microsoft Store](https://apps.microsoft.com/detail/9MZDRTPVZDMZ), start it, and go on at step 4 below. Windows shows no SmartScreen warning, and the Store keeps Skyfold up to date. It is the same program, with these differences: *Start with Windows* is switched in Windows' **Settings → Apps → Startup**; it keeps its files in `%LOCALAPPDATA%\Packages\Adaptiva.Skyfold_qzgrxz4ym7ar0\LocalState` instead of `%LOCALAPPDATA%\Skyfold`; the Edge extension can't reach it; and you uninstall it in **Settings → Apps → Installed apps**.

**Or the zip from GitHub:**

1. Download **`Skyfold-windows.zip`** and `Skyfold-windows.zip.sha256` from the same [release](../../releases/latest). In PowerShell, compare `Get-FileHash .\Skyfold-windows.zip -Algorithm SHA256` with the hash in the second file. If they differ, stop.
   - With the [GitHub CLI](https://cli.github.com/manual/gh_attestation_verify), you can also check which workflow built the ZIP. Replace `vX.Y.Z` with the tag on the release page.

     ```powershell
     gh attestation verify .\Skyfold-windows.zip --repo zoranmod/skyfold --signer-workflow zoranmod/skyfold/.github/workflows/build.yml --source-ref refs/tags/vX.Y.Z
     ```
2. Unzip it to a normal folder, for example `C:\Apps\Skyfold`.
3. Run **`Skyfold.exe`**.
   - The portable executable is unsigned, so SmartScreen may warn you. If you are unsure about the download, use the Microsoft Store version.
   - Unzip first: don't run it from inside the zip. On a new Windows 11 PC, *Smart App Control* may block unsigned apps altogether.
   - If your antivirus flags the file, leave it blocked and report the detection name and version in an issue. A matching hash or build attestation alone cannot tell you whether a detection is a false alarm.
   - The Skyfold icon appears in the system tray. On Windows 11 it may be hidden behind the **^** arrow; drag it onto the taskbar to keep it visible.
4. Choose where your photos should go and accept the no-warranty notice.
5. Sign in with your Apple ID and enter the 6-digit code from your iPhone, iPad or Mac (or the SMS code).
6. Optional. Turn on **iCloud Drive**, **Notes** or **Bookmarks** in Settings.

In **Settings → Sync** you can set how often Skyfold checks iCloud, limit download speed, choose the upload buffer and set when deletions need confirmation or are sent to iCloud.

To start Skyfold with Windows, turn on **Settings → General → Start with Windows**. If you move the program folder, turn the switch on again for the new location.

**Updates.** The portable app checks GitHub shortly after startup and then daily. You can also use **Settings → About → Check for updates**. Before installing, Skyfold checks the ZIP's SHA-256 and verifies that GitHub's build attestation identifies this repository, release workflow and tag. The installer swaps `Skyfold.exe` and `_internal` and leaves `data` and your synced files in place. If the swap or startup fails, it tries to restore the previous version. For a manual update, quit Skyfold and replace only `Skyfold.exe` and `_internal` from the new ZIP. Keep `data`. The Microsoft Store updates its own copy.

To uninstall the portable version, turn off *Start with Windows* and *Safari bookmarks* in Settings, sign out, then quit Skyfold. Check where you keep your files before removing the program folder or `%LOCALAPPDATA%\Skyfold`. Removing these folders also removes Skyfold's settings and local sync history. Keep any photos, documents, exported notes and bookmarks you want to retain.

**Requirements**

- Windows 10 or 11 (64-bit).
- An Apple ID with two-factor authentication. Hardware security keys and the old two-step verification aren't supported.
- On your iPhone: **Settings → [your name] → iCloud → Access iCloud Data on the Web** must be on. It is on by default, unless you use Advanced Data Protection.

## What to expect from the first sync

- **Photos** start downloading right away, newest first. A large library can take hours; Skyfold keeps going in the background and picks up where it left off after a restart.
- **Disk space.** When you turn on your whole iCloud Drive, Skyfold shows an estimate if space and storage figures are available. Photos and Drive check free space before downloading and aim to leave 2 GB free. Other apps can still use that space.
- **A Drive with 20,000 small files can take hours to download.** Each file needs a request, and the speed depends on both the connection and iCloud. Later passes normally transfer only changes.
- **Uploads** stream from disk. The panel shows progress, speed and an estimated time left when available. Skyfold can send up to three new Drive files or two photos at once. A single upload varied from 2 to 13 MB/s in tests on a 200 Mbit/s line.
- Limit the download speed in Settings or pause from the tray. *Stop* can interrupt an upload. A file that still needs uploading starts again from the beginning. If the final confirmation for a photo was lost, check iCloud before trying again to avoid a duplicate.

## How syncing works

- **Skyfold checks iCloud at intervals.** By default it checks Photos every 2 minutes, usually reading only changes. It checks all of iCloud Drive hourly or when you click **Sync now**. With local change detection on, Skyfold groups changes after the folder has been quiet for 15 seconds. A new photo has to stay unchanged for two minutes before upload.
- **Recovery is limited.** Check the Windows Recycle Bin for files removed by Skyfold. For your own [photos](https://support.apple.com/guide/icloud/delete-and-recover-photos-and-videos-mm08b49040b5/icloud) and [Drive files](https://support.apple.com/guide/icloud/recover-deleted-files-mmae56ea1ca5/icloud), check Recently Deleted in iCloud within 30 days. Files in [someone else's shared folder](https://support.apple.com/en-gb/guide/icloud/mm532b789536/icloud) do not go to your Recently Deleted. Keep an independent backup.
- **Big deletions in Photos and Drive wait for you.** If more items than your limit (default 5) disappear at once on one side, Skyfold asks before deleting them on the other. For Drive it also asks if at least 5 items and more than half of the tracked items would go. Notes and Safari bookmark exports follow iCloud without this prompt.
- **Deletions in one direction can be turned off** (Settings → Photos / iCloud Drive). For Drive this means the remaining copy syncs back: a file deleted on the PC downloads again, one deleted in iCloud uploads again.
- **Conflicts keep both copies.** If a Drive file changed on both sides, iCloud's version keeps the name and the PC version is saved as `name (PC conflict …)`.

## Privacy and security

- **Your password is never stored.** It is only used to sign in, with Apple's own sign-in protocol and two-factor authentication.
- **No Skyfold server, telemetry, analytics or automatic crash reports.** The portable app contacts GitHub to check for updates, download releases and verify build attestations. As with other web requests, GitHub sees the connecting IP address and Skyfold's client version. You can turn off automatic checks in **Settings → About**. The Microsoft Store updates its own copy.
- **Network requests.** Skyfold restricts its own service and update requests to approved Apple and GitHub addresses over HTTPS, including redirects. Your configured proxy may still handle the connection.
- **Links you choose to open** (iCloud.com, GitHub, links in your notes) open in your browser or default app. Clicking **Map** in Find My sends the device's shown location to Google Maps in your browser.
- **What is stored on your PC:**
  - Apple's session cookies and the sync databases live in `%LOCALAPPDATA%\Skyfold` for the portable version, separate from the program folder. Apple decides when a session expires.
  - Settings include your Apple ID email. Skyfold uses `data\settings.json` beside `Skyfold.exe` when that folder is writable. For a read-only installation it uses `%LOCALAPPDATA%\Skyfold\data`. If that folder has no settings yet, Skyfold copies the portable settings there and leaves the original in place. If you reset damaged settings, Skyfold keeps a backup in the active settings folder.
  - The bell keeps up to 30 notifications in `%LOCALAPPDATA%\Skyfold\notifications.json`.
  - A log file: `%LOCALAPPDATA%\Skyfold\skyfold.log` (max. about 3 MB, rotated). It contains file and folder names, album names and note titles, but no password.
  - The Microsoft Store copy keeps all of these in `%LOCALAPPDATA%\Packages\Adaptiva.Skyfold_qzgrxz4ym7ar0\LocalState` instead of `%LOCALAPPDATA%\Skyfold`.
  - Optional connection diagnostics use `%LOCALAPPDATA%\Skyfold\connections.log` and one rotated file, up to 512 KB each. They include times, request types, server and service categories, recognised path labels, status codes and durations. Request bodies, full URLs, credentials and file names are excluded. The recording stops automatically and the files remain until removed. Use **Settings → About → Connection diagnostics → Delete**.
  - If Skyfold ever crashes: `%LOCALAPPDATA%\Skyfold\crash.log`, with the parts of the program that were running (no note text, file contents or password).
  - With Safari bookmarks on: your bookmarks' titles and addresses in `%LOCALAPPDATA%\Skyfold\safari-bookmarks.json` (for the browser extension), besides the exported HTML file.
  - With the organizer connected, selected browser snapshots and changes in `bookmark-organizer.sqlite3` in the same private folder. Windows protects bookmark content for the current Windows user. Exported HTML remains readable.
- **Protect your saved session.** Someone who can read the files in `%LOCALAPPDATA%\Skyfold\session` may be able to access your iCloud while the session is valid. Use a PC you trust and choose **Settings → General → Sign out** to end the local session. This leaves downloaded files, exports and bookmarks already copied into your browser on the PC.
- To report a security problem privately, see [SECURITY.md](SECURITY.md).

## Limitations

- **Uploading new photos from the PC is optional and off by default** (Settings → Photos). A Live Photo copied from an iPhone (`IMG_1234.HEIC` + `IMG_1234.MOV`) goes up as a still photo; its video part stays on the PC. Edits to a photo that is already synced aren't uploaded. Sent photos aren't synced back and forth: delete them on each side yourself if you want them gone.
- **Edited photos** are downloaded as originals, without your edits.
- **Shared albums, the iCloud Shared Photo Library and smart albums** (Favorites, etc.) aren't synced. Photos in the **Hidden** album aren't downloaded. Hiding a photo Skyfold already downloaded leaves its PC copy where it is, as an ordinary file that is no longer synced: delete it yourself if it should be private on this PC too.
- **No online-only placeholders, by design.** iCloud Drive files are real downloads, so you need enough disk space for the folders you choose.
- **Mac packages** (folders that a Mac shows as one file, such as `.app` or `.xcodeproj`) are left in iCloud and skipped.
- **Notes are read-only on the PC.** Edit them on your iPhone, iPad or Mac. Skyfold lists locked notes by title. When it sees that a note has become locked, it tries to remove its own unchanged page and attachments directly, bypassing the Recycle Bin. If a file is busy, removal can take another pass. Check the Recycle Bin for modified pages and review any manual copies and backups separately.
- **Folders others share with you** are download-only by default. In *Settings → iCloud Drive → Shared with you* you can opt into sending changes. Deleting a file there deletes it for everyone. You cannot restore it from your Recently Deleted. Removing the top-level shared folder on this PC downloads it again.
- **A file you shared individually** becomes a new document when you edit it on the PC. Other people may lose access and need a new invitation. Edit these files on an Apple device or share the folder instead.
- **Safari bookmarks go one way** from Safari to an HTML file or your browser. There is no write-back from your browser. See [how to refresh bookmarks](#safari-bookmarks-in-chrome-edge-and-firefox).
- **Advanced Data Protection:** Skyfold needs *Access iCloud Data on the Web* to be on. Without it, Apple doesn't let Skyfold read your data.
- **Messages, calls, contacts, calendars, passwords and Lost Mode** aren't included. For lost devices, use iCloud.com.
- Skyfold uses the same web services as iCloud.com. If Apple changes them, something may stop working until Skyfold is updated.

## FAQ

**Is this an official Apple app?**
No. Skyfold is an independent project and isn't affiliated with Apple.

**Why does Windows warn me when I start it?**
The portable executable is unsigned. Check the ZIP and its build provenance using the [installation instructions](#install), or choose the Microsoft Store version.

**Do I have to sign in again?**
Skyfold tells you when Apple's session expires. How long a session lasts can vary.
**Find My** can ask for a fresh sign-in even while syncing still works. Use **Sign in again** in the Find My window when prompted. Skyfold does not save the password.

**Can I put the app or my synced folders in OneDrive / Dropbox?**
The session and database stay local. If you put the portable app in a cloud folder, that provider may also sync its settings, including your Apple ID email. Keep your photos, Drive, notes and exports outside other sync folders unless you want another cloud to receive copies.

**I deleted something by mistake.**
Check the Windows Recycle Bin or, for your own photos and Drive files, Recently Deleted in iCloud within 30 days. For a file in someone else's shared folder, contact the owner.

**Can I move my photos folder later?**
Yes. Choose a new folder in Settings. Skyfold fills it from iCloud and leaves the old files in place, outside the new sync. It also follows files moved *within* a synced folder when Windows preserves their file IDs.

**Can I edit my notes in Skyfold?**
No. Edit notes on your iPhone, iPad or Mac. After a successful sync, Skyfold shows the updated copy. Locked notes are listed by title only. [What happens to existing copies](#limitations).

**Can I use it on two PCs?**
Yes, each PC has its own session and sync database.

**How do I run more than one Apple ID?**
Not supported; one account per Windows user.

## Reporting bugs

Open an [issue](../../issues/new/choose) with a redacted excerpt from the log. GitHub issues are public. For the portable version, look here.

```
%LOCALAPPDATA%\Skyfold\skyfold.log
```

The Microsoft Store copy uses `%LOCALAPPDATA%\Packages\Adaptiva.Skyfold_qzgrxz4ym7ar0\LocalState`. If Skyfold crashed, check `crash.log` in the same folder and share only the relevant lines after review.

**Syncing fails or hangs?** In **Settings → About → Connection diagnostics**, click *Record for 30 minutes*, then *Sync now* and wait for the problem. *Show the file* selects `connections.log` in Explorer. Review it before sharing. Recording stops after 30 minutes, when you sign out or when you quit Skyfold.

Paste the folder path into the Explorer address bar to open it. **Before posting**, remove account details, Windows user names, file paths, album names and note titles. Never attach the `session` folder, your settings, a database or the browser cache.

## Contributing

Bug reports, translations and pull requests are welcome. For larger changes, please open an issue first.

```powershell
git clone https://github.com/zoranmod/skyfold.git
cd skyfold
powershell -ExecutionPolicy Bypass -File build.ps1   # creates the environment in %LOCALAPPDATA%\Skyfold-build and writes dist\Skyfold
& "$env:LOCALAPPDATA\Skyfold-build\venv\Scripts\python.exe" -m pytest tests
```

- **Stack:** Python 3.12, Qt 6 (PySide6), PyInstaller, [pyicloud](https://github.com/timlaing/pyicloud) for Apple sign-in and the iCloud services.
- **Made with AI help:** Skyfold is written with the help of Claude (Anthropic's AI assistant). Ideas, design decisions and testing on a real iCloud account are done by a person, and the code is covered by automated tests against a fake iCloud.
- **Layout:** sync logic in `skyfold/engine.py` (Photos), `drive_engine.py` and `notes_engine.py`, each tested against a fake iCloud in `tests/`. UI in `skyfold/ui/`. Translations in `skyfold/i18n.py`.
- **Self-test:** `Skyfold.exe --selftest report.txt` checks a packaged build (CI runs it on every push).
- By contributing you agree that your contribution is licensed under the GPLv3.

## Support the project

Skyfold is free and will stay free. If it's useful to you, a ⭐ on GitHub, a bug report or a translation helps the most.

## Disclaimer

**Use Skyfold at your own risk.** Skyfold syncs in both directions, deletions included. It is provided "as is", without warranty of any kind, and its authors are not liable for any lost, changed or deleted files or any other damage arising from its use (see sections 15 and 16 of the [LICENSE](LICENSE)). The safety nets (Recycle Bin, Recently Deleted, confirmation for large deletions) are not a backup: **keep your own backup of anything important.** Skyfold asks you to accept this before it syncs anything.

Skyfold is not affiliated with, endorsed by or sponsored by Apple Inc. Apple, iCloud, iPhone, iPad, Mac, Find My and Apple Notes are trademarks of Apple Inc., registered in the U.S. and other countries.

## License

Skyfold and its browser extension include [Inter](https://rsms.me/inter/) Regular and SemiBold under the [SIL Open Font License 1.1](skyfold/ui/fonts/Inter-OFL.txt). The app loads these files privately. It does not install fonts in Windows.

[GNU GPL v3](LICENSE). You may use, study, change and share Skyfold. If you share a changed version, it must stay open source under the same license.

---

<details>
<summary><b>Na bosanskom (kratko)</b></summary>

**Skyfold** sinhronizuje iCloud Photos i iCloud Drive s folderima na Windowsu. Apple bilješke možeš čitati i pretraživati na računaru. Appleova Windows aplikacija ti nije potrebna.

- **Kod preuzetih fotografija brisanje je prema početnim postavkama dvosmjerno.** U iCloud Driveu sinhronizuju se i preimenovanja i premještanja. Za oporavak provjeri Windowsovu korpu za otpatke ili, za vlastite fotografije i fajlove u Driveu, odjeljak *Recently Deleted* u iCloudu u roku od 30 dana.
- **Skyfold je javna beta.** Za veća brisanja fotografija i fajlova u Driveu traži potvrdu. Tuđi dijeljeni folderi u početku se samo preuzimaju. Ako uključiš slanje izmjena, brisanje u takvom folderu važi za sve i fajl ne ide u tvoj *Recently Deleted*. Čuvaj rezervnu kopiju važnih podataka.
- **Safari oznake** uključi u **Settings → Bookmarks**. Skyfold osvježava `Safari Bookmarks.html`, a uvezenu kopiju u pregledniku treba ponovo uvesti. U Edgeu [dodatak](https://microsoftedge.microsoft.com/addons/detail/ggcdepiimncfgfelhikkbjpdfikmfhdj) automatski osvježava svoj folder uz prenosivu verziju Skyfolda. Lične oznake drži izvan tog foldera jer se njegov sadržaj zamjenjuje. Izmjene iz preglednika ne šalju se u Safari.
- **Slanje fotografija s računara** uključi po želji u **Settings → Photos**. Obuhvata i fotografije i videozapise koji se već nalaze u folderu, a Skyfold ih nije preuzeo. Slanje je isključeno dok ga ne uključiš i jednosmjerno je. Brisanje tako poslane fotografije na jednoj strani ne briše je na drugoj.
- **Jedan folder za fotografije po Apple ID-u.** Kad se prijaviš drugim Apple ID-om, Skyfold traži da mu izabereš folder. Skyfold prati preimenovane i premještene fotografije dok Windows zadrži ID fajla. Ako uređivač zamijeni fajl i preimenuješ ga prije sljedeće provjere, Skyfold to može protumačiti kao brisanje.
- **Bilješke** otvori klikom na *Notes*. Dostupne su i kao web stranice preko `Notes.html`. Zaključane bilješke prikazuju se samo po naslovu. Kad prepozna da je bilješka zaključana, Skyfold pokušava ukloniti svoje neizmijenjene kopije i priloge bez slanja u korpu. Provjeri i ranije ručno sačuvane kopije.
- **Privatnost.** Skyfold ne čuva lozinku. Pristup sačuvanoj sesiji može omogućiti pristup iCloudu dok sesija vrijedi. Odjava u **Settings → General → Sign out** ostavlja preuzete fajlove na računaru.
- **Dijagnostika veze** je u **Settings → About → Connection diagnostics**. Uključi *Record for 30 minutes* i pokreni *Sync now*. Pregledaj `connections.log` prije dijeljenja. Ukloni lične podatke iz svega što šalješ uz prijavu greške.
- **Ažuriranja.** Prenosiva verzija provjerava nova izdanja na GitHubu. Verziju iz Microsoft Storea ažurira Store.
- **Program je besplatan.** Za prenosivu verziju provjeri i raspakuj ZIP, pokreni `Skyfold.exe` i prijavi se Apple ID-om.
- **Jezik** biraš u **Settings → General → Language**. Dostupni su engleski i njemački.
- **Koristiš ga na vlastitu odgovornost.** Program dolazi bez garancije i autori ne odgovaraju za izgubljene fajlove. Čuvaj vlastitu rezervnu kopiju.

</details>
