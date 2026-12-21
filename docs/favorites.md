# Safari transfer previews

## iPhone and iPad

This guided trial sends **one new link** from the Edge or Chrome bookmarks bar through iCloud Drive. The Windows app never edits Safari records. Apple documents the import screen on [iPhone](https://support.apple.com/en-euro/guide/iphone/iph63846804e/ios) and [iPad](https://support.apple.com/en-lamr/guide/ipad/ipadb9c87d5c/ipados). The exact Skyfold HTML file, destination folder and delivery to the second device still need real-device verification.

1. Try a disposable profile and a harmless link first. Turn on Bookmarks and full iCloud Drive sync in Skyfold. Use the same Apple account with Safari sync enabled on both devices. Disconnect the Mac preview and avoid other bookmark synchronizers.
2. Click **Sync now** in the tray and wait for completion. In **Bookmarks → iPhone & iPad**, select Edge or Chrome and enter the profile folder, for example Default or Profile 1. Click **Compare**. Only this profile’s bookmarks bar is considered. Profiles with a separate account store or an unreadable bar are unsupported.
3. Review the title and full address. The list excludes repeated addresses and those already seen in the last Safari export. The cache must be less than 15 minutes old, but changes on another device may still be in transit. Check that the bookmark is really missing. Never send a private or time-limited sign-in link.
4. **Save to iCloud Drive** writes one **unencrypted** Skyfold-*.html file to the local Drive root. Anyone with file access can see the complete link. Let Drive finish syncing and verify the exact filename in Files. A local save does not confirm cloud delivery.
5. On **one device only**, open **Settings → Apps → Safari → Import → Choose File** and choose that file. If Safari does not recognize it, stop. Never import a second time to fix a delay. After importing, delete that HTML file from Files and let Drive sync. Skyfold does not delete the file for you.
6. Click **Sync now**, wait, then **Check iCloud copy**. A single title and address match in the latest Safari export is one check. Verify the link and folder in Safari separately on iPhone and iPad. Mark each confirmation yourself. Finish requires both checks, a matching fresh export and the local file gone. Skyfold cannot inspect either device remotely.
7. If anything looks wrong, stop and compare manually. **Stop tracking** dismisses a pending transfer once the file is gone or cannot be verified. It leaves bookmarks and files untouched. Signing out, disabling Bookmarks or clearing the organizer can lose the local receipt. Inspect Drive and Safari before another attempt.

The transfer does not preserve the folder tree or guarantee placement in Favorites. No moves, overwrites, renames, deletions or automatic repeat imports are attempted.

## Safari Favorites on a Mac — development preview

This is a one-way experiment for the **actual Favorites folder** in Safari. The source is one Edge or Chrome bookmarks bar on Windows. Skyfold sends changes on its normal sync passes. A separate Python helper on the Mac checks the order, folder tree, titles and addresses. You place a new link in Safari yourself. No unattended Safari writes, deletes or bulk replacements are enabled.

## What the device trial established

A one-time transfer through Safari on a Mac preserved the previous Favorites in a separate archive. Selecting a new folder as the start-page source only changed the presentation. Moving the ordered children directly into Favorites and selecting Favorites gave the requested layout. The owner verified the result on the iPhone and iPad. The Homepage field could stay empty with new windows and tabs set to Start Page.

The native HTML import omitted one of two links with the same title and different addresses. Comparing every address exposed the omission. Its cause is unknown. The missing link was added separately and the ordered result verified. This trial used manual Mac UI control. It did not exercise this new companion. A successful CloudKit write alone has not established reliable Safari convergence. See [the earlier protocol observations](bookmarks-protocol.md).

## Try with disposable profiles first

Use a dedicated test environment. This preview requires an existing exact match between the PC bar and the Mac Favorites to start. A mismatch needs manual review. Avoid running a second bookmark synchronizer on the same folders.

1. Use a matching source checkout on both machines. The Mac helper runs separately from Skyfold for Windows. On the Mac use a private local Python 3.12 virtual environment. From the repository root run

   ```sh
   python3.12 -m venv ~/.skyfold-favorites-venv
   source ~/.skyfold-favorites-venv/bin/activate
   python -m pip install cryptography pyobjc-framework-Cocoa pyobjc-framework-ApplicationServices
   python experiments/bookmarks/favorites_companion.py --pair
   ```

2. Keep the private code on your devices. Anyone with this code and access to the packet could read the bar or prepare a new snapshot. Do not share it, log it or put it in Drive. The helper prints the code once in an interactive terminal. Keep the terminal scrollback private.
3. On the Windows test build enable Bookmarks and full iCloud Drive sync. Open **Bookmarks → Safari Favorites**. Select Edge or Chrome and the folder name shown at the end of the profile path in `edge://version` or `chrome://version`. It is often `Default` or `Profile 1`. Enter the pairing code and choose **Pair Mac**. This enables a separate read-only source independent of the browser extension. The complete local Chromium Bookmarks file is parsed in memory. Only the bookmarks bar is sent. Other favorites, mobile bookmarks and new-tab shortcuts are excluded. Split account stores and ambiguous mirrors stop the transfer.
4. Use **Sync now** or wait for the next pass. The Windows count confirms the last PC snapshot only. Make sure iCloud Drive on the Mac can download the encrypted `.sff` file at its root. A missing file is never interpreted as an empty bar.
5. On the Mac enable Accessibility for the trusted process running the helper only if you accept that permission. It can give that process broad access to your Mac. Use Safari in English or German. Open **Bookmarks → Edit Bookmarks**, clear search, and expand Favorites and its subfolders. Safari must be in front when checked. The helper allows five seconds to return to Safari after starting it in Terminal.

   ```sh
   python experiments/bookmarks/favorites_companion.py --watch
   ```

   This checks every 30 seconds. Stop with Control+C. Without an option the helper checks once. The first matching pair establishes a baseline. A different Mac tree, collapsed folder or unrecognized editor prevents automatic adoption.
6. To test assisted additions, start the following command **instead of** the watcher and add one new, distinct web address in the PC test bar.

   ```sh
   python experiments/bookmarks/favorites_companion.py --assist
   ```

   If the Mac still matches the last verified baseline, a small panel offers one link. Verify the site, destination and position. Drag to the indicated row in Safari. The helper checks the complete resulting tree. Closing the panel declines that revision. Use `--apply` for a single explicit offer. The helper cannot constrain where a human drops a link. If the result is unclear, inspect Safari and reconcile manually. There is no automatic second drag or automatic rollback.

## Limits and recovery

- The count in Skyfold describes the last PC copy. After approving a link on the Mac, check its title, address and position in Safari Favorites on your iPhone or iPad. If you use both, check both devices. If the link is missing or appears twice, pause and compare the devices before trying another transfer. Open tabs are separate from Favorites.
- The Mac must be awake, the companion running, and the Safari editor visible for comparisons. The current UI reader and drag are tested with synthetic fixtures. Validate them on the target macOS and Safari versions before relying on them. No browser passwords, Apple credentials or private Safari database edits are involved.
- New folders, multiple new links, renames, moves, deletions, duplicate addresses and independent Safari changes require manual review. A fresh full match resumes normal comparisons. Identical titles with distinct addresses are preserved. No code changes the Homepage field or selects a different Favorites folder.
- The PC saves the pairing under the local Skyfold private directory using Windows DPAPI. The file in Drive is encrypted and authenticated using AES-GCM. Its size and modification times are visible. A single revision can replace only a recognized packet. A foreign file, missing previous packet, changed Drive root or replaced browser profile stops publishing.
- The Mac keeps the private key, confirmed snapshot, last pre-change backup and attempt state under `~/Library/Application Support/Skyfold Favorites`. Keep the directory private. This protects against accidental replay while that state survives. Local access to the key can expose the encrypted history. The backup is for manual recovery. It does not support one-click undo.
- **Stop sending** disconnects the PC. It leaves the encrypted packet in Drive and the existing bookmarks alone. Stop any running Mac helper too. To start a fresh pairing, move the entire private Mac state directory aside on the Mac while the helper is stopped and run `--pair` again. Do not reuse a previous code. Remove any Accessibility grant you no longer need.
