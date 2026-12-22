# Skyfold – Safari Bookmarks extension privacy

The extension communicates only with the portable Skyfold app on the same Windows PC through browser native messaging. It does not contact Apple or other internet services, load remote code, track usage or include advertising. Skyfold itself uses your iCloud account to read Safari bookmarks. The extension cannot write back to Safari.

## Default Safari copy

The extension reads the latest Safari snapshot from Skyfold and keeps a dedicated “Safari Bookmarks” folder up to date. It replaces the contents of that folder when the Safari snapshot changes. Keep personal bookmarks elsewhere. The extension stores the folder ID, a change fingerprint, the bookmark count, timestamps and status in this browser profile.

## Optional organizer

- The browser grants access to bookmarks across the profile. Opening the folder picker reads the tree locally to list folders. No folder information is sent to Skyfold until you choose a folder and select **Connect folder**.
- This pauses the automatic Safari copy. The organizer shares the chosen browser folder and subfolders with the connected Skyfold account on this PC. Choosing **All personal folders** and confirming the additional checkbox includes web bookmarks directly in supported browser roots such as the toolbar, menu and Other Bookmarks. The organizer checks for changes on startup, after bookmark edits, roughly every minute while the browser runs and on request.
- It sends folder and bookmark titles, web addresses (including query strings and fragments), local identifiers, positions, creation times, your profile label and selected browser name. Private information can appear in addresses. Choose a folder you are comfortable sharing. The organizer excludes the dedicated Safari copy, managed items and unsupported links.
- Skyfold can request additions, edits, moves and individual bookmark deletions within that selection. Review changes in Skyfold. If you enable automatic additions, eligible new bookmarks may be copied without another prompt. If you also choose edits and deletions from Safari, Skyfold may change or delete the links it added itself without another prompt, as long as you have not changed them in the browser. You can undo each change. The extension rechecks the selected scope and current bookmark before applying edits. It does not delete folders in this mode.
- The extension stores the selected folder ID and creation time, a random profile ID, an account binding, browser name, profile label, status and times in local extension storage. It does not save bookmark titles or addresses in that storage.
- Skyfold stores the current snapshot and up to 10 previous versions per connection on this PC, saving a version when content changes. Only eligible bookmarks and folders in the selected scope are included. Windows DPAPI protects the saved content for the current Windows user.
- The Safari cache keeps account-specific fingerprints of bookmark identities on this PC. The mirror and browser commands do not receive these fingerprints. For each Safari Smart Sync direction, the encrypted organizer database remembers up to 100,000 absent address fingerprints and 100,000 absent bookmark fingerprints to avoid copying old entries as new. Disabling the direction clears its comparison history. Items beyond the limit may appear new again.
- Undo history is separate. Skyfold retains up to 500 completed or superseded change entries, plus unresolved operations and their originals. Organizer snapshots and history are cleared on successful disconnection, turning off Bookmarks, signing out or changing the Apple account.
- In Firefox versions with built-in data consent, sharing the chosen folder with the local app also requires permission to share bookmark information. You can revoke that permission in Firefox. To remove stored data, disconnect the folder in the extension or turn off Bookmarks in Skyfold.
- **Disconnect folder** stops future organizer exchanges for the connection and requests removal of its saved profile and change history from Skyfold. If the app is unavailable or the account changed, its local data may remain. The Safari copy stays paused until you explicitly resume it. Disconnecting or signing out does not undo changes in your browser.

Both modes use ordinary bookmarks. Your browser may synchronize them to other devices according to its own settings. The extension does not request your browsing history or passwords.

[Skyfold privacy](https://github.com/zoranmod/skyfold#privacy-and-security) · [Source](https://github.com/zoranmod/skyfold/tree/main/extension) · [Questions](https://github.com/zoranmod/skyfold/issues)
