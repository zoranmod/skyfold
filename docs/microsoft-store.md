# Skyfold in the Microsoft Store

Skyfold goes into the Microsoft Store for free as an MSIX package, the same way as Skyshot. The
Store signs the package and updates it, so no paid code-signing certificate is needed. The GitHub
zip, its build (.github/workflows/build.yml) and its in-app updater stay exactly as they are.

The product is reserved: **Skyfold**, Store ID `9MZDRTPVZDMZ`
(https://apps.microsoft.com/detail/9MZDRTPVZDMZ), package family `Adaptiva.Skyfold_qzgrxz4ym7ar0`.
The manifest's identity is Partner Center's (Name `Adaptiva.Skyfold`, Publisher
`CN=FD41CF97-E60C-4E48-B904-9A6A3FA83602`, PublisherDisplayName `Adaptiva`). The first Store version
is 1.4.1, packed from that release's zip. It passed certification and went live on 11 Dec 2026.

What is here:

- `packaging/msix/AppxManifest.xml`: the package. Full trust (`runFullTrust`), a startup task, x64,
  Windows 10 1809 or later.
- `packaging/msix/make-icons.py`: the Store icons, all drawn from Skyfold's logo (colours from
  `skyfold/ui/sky-tokens.json`). It writes `packaging/msix/Assets`.
- `packaging/msix/make-msix.ps1`: makes `dist\Skyfold.msix` from `dist\Skyfold` (build.ps1's output).
- `packaging/msix/store-listing.md`: the listing text and which screenshots to use.
- `packaging/msix/store-pictures.py` and `store-pictures/`: the seven 1920 x 1080 Store pictures.
- `skyfold/store.py`: how Skyfold knows it is the Store's copy, and what changes then.

## Making the package

```powershell
.\build.ps1
& "$env:LOCALAPPDATA\Skyfold-build\venv\Scripts\python.exe" packaging\msix\make-icons.py   # only when the logo changes
powershell -File packaging\msix\make-msix.ps1
```

It needs the Windows SDK (makeappx.exe and makepri.exe). The version is `VERSION` from
`skyfold/config.py` with `.0` added (the Store wants four numbers, the last one 0). Only
`Skyfold.exe` and `_internal` go in: never a `data` folder or anything a test run left in
`dist\Skyfold`.

The package that goes to the Store comes from the same build as that version's GitHub zip. The
Store version goes out with the next real release; nothing is submitted before that.

## What the owner does in Partner Center

1. **Reserve the name.** Partner Center > Apps and games > New product > MSIX or PWA app, then
   reserve **Skyfold**. (If it is taken, something like "Skyfold Sync". Never with "iCloud" or
   "Apple" in it.)
2. **Send the identity.** Product management > Product identity shows three values. Send them so
   they go into `AppxManifest.xml`:
   - `Package/Identity/Name` (for example `Adaptiva.Skyfold`; the manifest has that guess now),
   - `Package/Identity/Publisher` (`CN=FD41CF97-E60C-4E48-B904-9A6A3FA83602` if it's the same as
     Skyshot's; it is the account's, so it should be),
   - `Package/Properties/PublisherDisplayName` (`Adaptiva`).
   If the reserved name isn't "Skyfold", `DisplayName` (twice) in the manifest changes to it too.
3. **Pricing and availability:** Free, all markets.
4. **Properties:** category (see store-listing.md), privacy policy URL, website, support contact.
   - Skyfold doesn't collect personal data. It signs in to Apple and stores the Apple session on
     the PC only.
5. **Age ratings:** answer the questionnaire.
6. **Packages:** drag in `dist\Skyfold.msix` (from the release build).
   - Partner Center asks why `runFullTrust` is there. Answer: "Skyfold is a desktop (Win32) app that
     runs in the system tray and syncs the user's photos, files and notes into folders they choose."
7. **Store listings > English:** the text from store-listing.md and the screenshots.
8. **Submit**: only the owner does it, and only with the release.

## Trying it on a spare PC before submitting

The package isn't signed until the Store signs it, so Windows won't install `Skyfold.msix` by a
double-click. On a test laptop (not the PC Skyfold syncs on):

1. Settings > System > For developers > **Developer Mode** on.
2. Copy the repository and `dist\Skyfold` there (or build there).
3. `powershell -File packaging\msix\make-msix.ps1 -Register`. This installs the staged folder as
   the package; Skyfold then shows in Start.
4. Check that:
   - Skyfold starts from Start and opens its panel.
   - Settings > General shows "The Microsoft Store keeps Skyfold up to date". "Check for updates"
     opens the Store (until the product is published, the Store says it can't find it).
   - Settings > Start with Windows opens Windows' Startup apps, where Skyfold is listed.
   - After signing out of Windows and back in, Skyfold is in the tray and doesn't open its panel.
   - Settings > Where your data is shows `...\AppData\Local\Packages\<name>\LocalState`.
5. To remove it: Settings > Apps > Installed apps > Skyfold > Uninstall. Turn Developer Mode off
   afterwards if it isn't needed.

## What changes in the Store version, and why

Skyfold asks Windows once whether it runs from a package (`GetCurrentPackageFamilyName`). Outside a
package (the GitHub zip, the tests) the answer is no, and nothing below happens.

| | GitHub zip | Store package |
|---|---|---|
| Updates | Checks GitHub daily, updates in place | The Store updates it. Its own check is off; "Check for updates" opens the Store page |
| Start with Windows | HKCU `Run` entry with `--tray` | The package's startup task. The switch opens Settings > Apps > Startup (Windows lets only the user turn it on). At logon Skyfold asks Windows how it was started and stays in the tray |
| Settings | `data` next to the exe, or `%LOCALAPPDATA%\Skyfold\data` | `%LOCALAPPDATA%\Packages\<family name>\LocalState\data` |
| Session, database, log | `%LOCALAPPDATA%\Skyfold` | `%LOCALAPPDATA%\Packages\<family name>\LocalState` |
| Browser extension | Works | Doesn't work (see below) |
| Uninstall | Delete the folder | Windows (Installed apps). Windows also removes LocalState |

### Files: why the package's own folder

The install folder (`C:\Program Files\WindowsApps\...`) is read-only, so settings can't sit next to
the exe; Skyfold doesn't even try there.

Windows also redirects what a packaged program writes under `%LOCALAPPDATA%` (Windows 10 1903 and
later):
- New files and folders go to a hidden per-package copy.
- Files that were there before the package was installed are changed in place.

So a Store copy on a PC where the GitHub copy has already run would have its database split:
`state.sqlite3` in place, but a new `state.sqlite3-wal` in the hidden copy, which the GitHub copy
never sees. To avoid that, the Store copy keeps everything in its own `LocalState` folder.

The two copies never share a sign-in or a database. Someone moving from the GitHub copy to the
Store copy signs in once more and sets Skyfold up as on a new PC; how a first sync treats folders
that already hold the files is the same as for the GitHub copy on a new PC (not tested separately
for the Store copy). Photos, Drive and Notes folders the user picks (under Pictures, Documents and
so on) aren't redirected.

### The browser extension can't reach the Store version

The Edge extension finds Skyfold through a "native messaging host" registered in the user's
registry (`HKCU\Software\Microsoft\Edge\NativeMessagingHosts`, and the same for Chrome and
Firefox). A packaged program's writes to HKCU go to a private copy of the registry that only it
sees: the browsers would never find the entry. So the Store version doesn't register at all (one
line in the log). Bitwarden's Store version has the same limit.

The Bookmarks feature itself (the `Safari Bookmarks.html` file the browsers import) works the same
in both versions.

Ways to make the extension work later, if wanted (none is done):
- Declare `rescap:unvirtualizedResources` with `desktop6:RegistryWriteVirtualization` disabled
  (Windows 10 1903+), or with `virtualization:ExcludedKeys` for the three keys (Windows 11 only).
  - Microsoft describes this capability as meant mainly for games and asks for a reason at
    submission, so the Store may refuse it.
  - The host manifest would then also need an exe path the browser can start: an app execution
    alias (`uap3:AppExecutionAlias`).
- Tell Store users who want the extension to use the GitHub zip (README).

## Before the release that brings the Store version

- [x] The reserved name and the three identity values in `AppxManifest.xml`.
- [ ] A test on the laptop (see above), including a logon.
- [x] README and the website: a "Microsoft Store" install option with the Store link, the Store
      version's data folder under Privacy, and the browser extension being GitHub-zip only.
- [x] The screenshots on 1920 x 1080 (store-listing.md).
- [x] `make-msix.ps1` on the release build; the owner uploads and submits.
