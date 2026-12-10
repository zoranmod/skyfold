# Microsoft Store listing (English)

Text to paste into Partner Center > Skyfold > Store listings > English (United States). Limits are
Partner Center's own. Every claim here comes from README.md; the Store version differs from the
GitHub version only where docs/microsoft-store.md says so (no browser extension, updates from the
Store, starting with Windows through Windows' Startup apps).

Never put "iCloud" (or "Apple") in the product name or the keywords: those are Apple's trademarks.
They appear below only to say what Skyfold works with, next to the line that says Skyfold is not
Apple's.

## Product name (reserved in Partner Center)

Skyfold

## Description (max 10,000 characters)

Skyfold keeps your iCloud Photos, iCloud Drive and Apple Notes in ordinary folders on your Windows PC, without iCloud for Windows. It sits in the system tray and syncs in the background.

Skyfold is an independent, open-source project. It is not made by, affiliated with, endorsed by or sponsored by Apple Inc. Apple, iCloud, iPhone, iPad, Mac, Find My and Apple Notes are trademarks of Apple Inc., registered in the U.S. and other countries.

PHOTOS
• Downloads your whole photo library (photos, videos, Live Photo videos) to a folder you choose: all in one folder, by year, or by year and month.
• Deletions travel both ways: delete on the iPhone and the PC copy goes to the Recycle Bin; delete on the PC and the photo goes to "Recently Deleted".
• Optional: photos and videos you add to the folder go up to your photo library.
• Albums appear as folders that take no extra disk space.
• A Photos window with Years, Months and All Photos, Favourites, Videos, Live Photos, Screenshots and your albums. A heart here is a heart on your iPhone.

DRIVE
• A full local copy of your Drive, or only the folders you pick.
• New, changed, deleted, renamed and moved files and folders sync in both directions. If a file changed on both sides, both versions are kept.

NOTES
• Read and search your notes in a Notes window, with checklists, tables, pictures and scans.
• Every unlocked note is also saved as a web page you can open in any browser. One-way and read-only.

MORE
• Safari bookmarks as a bookmarks file that Firefox, Chrome and Edge import, kept up to date.
• Find My: your devices with battery and last-seen time, and Play sound.
• Your storage at a glance in the tray panel.
• Light, Dark, OLED, Stealth and OLED Stealth themes, in the style of Windows 11.

BUILT TO BE SAFE
• Nothing is deleted permanently: deleted files go to the Recycle Bin or "Recently Deleted".
• Big deletions wait for your OK, and a missing or unplugged folder is never read as "delete everything".

PRIVATE
• Your password is never stored. Sign-in uses Apple's own sign-in with two-factor authentication.
• No Skyfold server, no telemetry, no analytics, no ads. Skyfold talks only to Apple's servers.
• The whole source is open on GitHub under GPLv3.

GOOD TO KNOW
• Skyfold needs "Access iCloud Data on the Web" to be on in your Apple account settings (also with Advanced Data Protection).
• The first sync of a large photo library is slow: Apple limits how fast one account can download.
• Messages, contacts, calendars and passwords aren't included. Shared albums aren't synced.
• Skyfold uses the same web services as iCloud.com. If Apple changes them, something may stop working until Skyfold is updated.

## Short description (max 1,000; shown at the top on some pages)

Your iCloud Photos, iCloud Drive and Apple Notes in real folders on your PC, synced from the tray. An independent, open-source app, not affiliated with Apple.

## Product features (up to 20, max 200 characters each)

1. Your whole photo library downloaded to a folder you choose, by year or by month
2. Photo deletions travel both ways, always through the Recycle Bin or "Recently Deleted"
3. Optional upload of photos and videos you add on the PC
4. Albums as folders that take no extra disk space
5. A Photos window with years, months, favourites, videos and albums
6. Two-way Drive sync with renames and moves; both versions kept on a conflict
7. Read and search your notes, with checklists, tables and pictures
8. Safari bookmarks as a file Firefox, Chrome and Edge import
9. Find My: battery, last seen and Play sound
10. Big deletions wait for your OK
11. Password never stored; no telemetry, no ads, open source (GPLv3)
12. Light, Dark, OLED and Stealth themes in the style of Windows 11

## Keywords (up to 7)

photo sync, cloud drive, file sync, notes, tray, photos backup, two-way sync

## Other fields

- Pricing: Free (Pricing and availability).
- Privacy policy URL: https://zoranmod.github.io/skyfold/#privacy
- Website: https://zoranmod.github.io/skyfold/
- Support contact: https://github.com/zoranmod/skyfold/issues
- Category: Productivity (subcategory: none) or Utilities & tools > File managers.
- Copyright: © 2026 Adaptiva
- System requirements: Windows 10 version 1809 or later, x64.
- Age rating questionnaire: no violence, no user-generated content shared with others, no purchases.

## Screenshots (PNG, desktop: at least 1366 x 768, up to 10)

Made by `SKYFOLD_SHOT_SCALE=2 python tools_screenshots.py <folder>` (all made-up content, nothing
of the person running it). In this order:

1. photos-window.png: the Photos window (with `SKYFOLD_SHOT_ART` pointing at the made-up paintings
   the website's picture used).
2. notes-window.png: the Notes window.
3. flyout-dark.png: the tray panel, dark.
4. drive-folders.png: choosing Drive folders.
5. first-run.png: the first run, choosing the photos folder.
6. settings-general.png: Settings.
7. delete-confirm.png: a big deletion waiting for your OK.

The tray panel, first run, Drive folders, Settings and deletion pictures are window-sized, smaller
than 1366 x 768: place each on a 1920 x 1080 picture first (as Skyshot's
packaging/msix/store-pictures.py does). Leave out find-my.png (it shows device names and a map
link) and update.png (the Store version has no update window).
