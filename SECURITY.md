# Security policy

Skyfold holds a signed-in iCloud session on your PC, so security reports are taken seriously.

## Supported versions

Only the [latest release](https://github.com/zoranmod/skyfold/releases/latest) gets fixes.

## Reporting a vulnerability

**Please don't open a public issue.** Use GitHub's private reporting instead:
**Security tab → Report a vulnerability** ([direct link](https://github.com/zoranmod/skyfold/security/advisories/new)).

Include what you found, how to reproduce it, and which version you used. Never include your Apple ID password, two-factor codes or files from your `session` folder.

You can expect a first reply within 7 days. Once a fix is released, you'll be credited in the release notes unless you prefer not to be.

## What Skyfold stores, and where

These paths are for the portable app. The Microsoft Store version uses its package's `LocalState` folder instead. See *Settings → About* for the actual locations.

| What | Where | Notes |
|---|---|---|
| Apple ID password | nowhere | used only during sign-in |
| Apple session cookies and tokens | `%LOCALAPPDATA%\Skyfold\session` | Local files protected by your Windows account. Treat them like an active sign-in. Apple controls session expiry. |
| Sync database | `%LOCALAPPDATA%\Skyfold\state.sqlite3` (plus `-wal` and `-shm`) | File paths, note titles, iCloud identifiers, recent activity and an account fingerprint |
| iCloud Drive listing | `%LOCALAPPDATA%\Skyfold\drive_cache.json` | Names and metadata of files and folders in the last saved listing |
| Log | `%LOCALAPPDATA%\Skyfold\skyfold.log` (plus `.1` and `.2`) | May include paths, names, note titles and errors. Skyfold filters recognised secrets. Review excerpts before sharing. |
| Notification history | `%LOCALAPPDATA%\Skyfold\notifications.json` | Up to 30 notifications, including their text, timestamps and action names |
| Optional connection diagnostics | `%LOCALAPPDATA%\Skyfold\connections.log` (plus `.1`) | Request categories, status, timestamps and duration. Manage these in *Settings → About*. |
| Crash log | `%LOCALAPPDATA%\Skyfold\crash.log` | only if Skyfold ever crashes: the parts of the program that were running (function names); no note text, file contents or password |
| Account picture | `%LOCALAPPDATA%\Skyfold\account-….png` | the photo on your own card in Contacts, small; deleted by **Sign out** |
| Safari bookmarks | `%LOCALAPPDATA%\Skyfold\safari-bookmarks.json` | Local copy for the browser extension, separate from the HTML export and browser bookmarks |
| Optional iPhone and iPad import | Skyfold-*.html in the root of the chosen iCloud Drive folder, protected local receipt in the organizer database | The HTML contains the selected title and full web address in plain text. Anyone who can read the file can read the link. Avoid private URLs or links containing tokens. Delete the file in Files after import. Signing out or stopping tracking does not remove it from Drive or backups. |
| Optional Safari Favorites preview | `%LOCALAPPDATA%\Skyfold\favorites-pairing.bin`, encrypted `.sff` file in iCloud Drive, local Mac state in `~/Library/Application Support/Skyfold Favorites` | Reads the selected Edge or Chrome Bookmarks file locally. Sends only the ordered bar. Windows DPAPI protects the local pairing. Anyone with the pairing key can read and authenticate snapshots. Stop sending leaves the packet and the Mac state in place. The [Mac helper](docs/favorites.md) needs Accessibility permission. |
| Optional bookmark organizer | `%LOCALAPPDATA%\Skyfold\bookmark-organizer.sqlite3` and `bookmark-connection` | Windows DPAPI protects the bookmark payloads, saved versions, pending edits and previous values. Local IDs, binding, times and operation states are metadata. A process running as the same Windows user can access this content. |
| Settings | `data\settings.json` next to `Skyfold.exe`, or `%LOCALAPPDATA%\Skyfold\data` | Includes your Apple ID email and local folder paths. If you choose to reset a damaged file, its recovery copy is kept in this folder. |

**Sign out** blocks the current session, records the sign-out for the next launch and tries to remove saved session files, cached account pictures, connection diagnostics and the browser extension's local data file. If Windows prevents sign-out from finishing, use *Try again* before leaving the PC. The database, Drive listing, log and email in settings can remain. A later sign-in to the same account can continue where it stopped.

Signing out does not erase downloaded files, Notes pages, exported HTML or bookmarks already in the browser. Protect those copies separately. A browser may sync imported bookmarks to other devices. See the [extension privacy policy](extension/PRIVACY.md).

Skyfold contacts Apple through [pyicloud](https://github.com/timlaing/pyicloud). The portable app contacts GitHub for updates, which you can disable under *Settings → About*. There is no Skyfold server, telemetry or analytics. When you choose *Update now*, Skyfold checks the release ZIP against its SHA-256 and checks the repository, workflow and tag in GitHub's build attestation before replacing the program files.

## In scope

- Leaks of the session, password or personal data (to disk, logs, other hosts)
- Ways for another local user or a malicious file in a synced folder to make Skyfold delete, overwrite or upload data it shouldn't
- Problems in the release build or GitHub Actions workflow

Out of scope: anyone who already runs code as your Windows user can read the session, as with a signed-in browser.
