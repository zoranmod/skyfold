# Bookmark Lab · Skyfold [#4](https://github.com/zoranmod/skyfold/issues/4)

**Offline experiment.** Can we send an edit in either direction, preserve both versions of a conflict and stop on a missing bookmark? The lab exercises those decisions against a simulated Safari library. The optional extension uses real [Chromium bookmark APIs](https://developer.chrome.com/docs/extensions/reference/api/bookmarks) in a disposable browser profile. The public Skyfold extension remains one-way.

There is no Apple login or live transport here. A green test does **not** show that iCloud will accept a write or that a new record will appear in Safari. Do not ship this folder in Skyfold or reuse the production extension's folder, ID or host.

## Try it without installing anything

From the repository root, using Python 3.12 and the project's locked dependencies, choose a new output directory.

```powershell
python -m experiments.bookmarks.build dist/bookmarks-lab
```

Open `dist/bookmarks-lab/Skyfold-Bookmark-Lab.html`. The two columns are in-memory copies. Loading the page again starts a new test. No real bookmarks are read or changed.

1. Select **Sync changes**. The test bookmark appears in the right column.
2. Select **Rename in simulator**, then **Sync changes** again. Check the new title on the left.
3. Edit the same bookmark on both sides before syncing. Compare the two titles. **Keep both as separate bookmarks** splits the pair. Review the proposed additions before syncing.
4. Select **Simulate a deletion**. Sync pauses and the PC bookmark stays in place. Select **Restore simulated entry** to continue.

## Test a browser folder

Only for developers in an **empty, separate, signed-out profile with browser sync off**. The bookmarks permission is profile-wide. The consent box is a user confirmation, not proof that sync is off. If a browser does not report a sync status, the lab cannot detect it.

Load the generated `extension/` directory as an unpacked extension in developer mode at `chrome://extensions` or `edge://extensions`. The ZIP contains the same files. Open the extension, check the confirmation and choose **Create test folder**. This creates actual test bookmarks. The Safari side remains simulated.

- Only the new `Skyfold Lab …` folder and its two children, Inbox and Projects, are in scope. The lab reads those IDs instead of listing the profile. It checks names, parent IDs, creation times when available and reported sync flags. It stops on unexpected contents.
- Use **Refresh** after editing in the browser manager. Titles, addresses and moves between the two folders are supported. The test is limited to 40 synthetic links per side and addresses under a unique `https://example.com/skyfold/…/` prefix. No arbitrary links, reordering, folder edits, background timer or deletion propagation.
- Changes are compared against a confirmed pair of IDs and last shared values. Repeated URLs can have different IDs. Missing entries, ambiguous additions or a divergent pair block the batch. There is no delete call. Explicitly keep both versions of a single conflict or make the values agree.
- A Web Lock serializes lab tabs. A preview is checked again before applying changes. The browser API offers no transaction across multiple operations. Earlier confirmed changes can remain after an interruption. The simulation, pair history and pending write live in extension-local storage. An uncertain create without a confirmed ID is never retried by URL. If the lab cannot verify a partial operation, keep the test folder for inspection and start again in a fresh test profile.
- Discard only the disposable test profile when finished. Removing the extension does not undo bookmark changes.

## Reproduce the checks

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
python -m experiments.bookmarks.probe
python -m pytest -q experiments/bookmarks
node --test experiments/bookmarks/test_sync.cjs
```

For optional browser tests use a development environment with `playwright-core` and its matching Chromium and WebKit installed. No npm packages are needed to build or use the demo. Run the commands from the repository root after building. Set `LAB_BROWSER` only to a Playwright-compatible Chromium executable if needed. Set `LAB_PYTHON` to the Python executable with Skyfold dependencies if `python` is not that interpreter.

```powershell
node experiments/bookmarks/check-browser.cjs dist/bookmarks-lab
node experiments/bookmarks/check-browser.cjs dist/bookmarks-lab --manager
node experiments/bookmarks/check-browser.cjs dist/bookmarks-lab --wire
node experiments/bookmarks/check-browser.cjs dist/bookmarks-lab --return-file
node experiments/bookmarks/check-browser.cjs dist/bookmarks-lab --webkit-demo
```

Each extension test starts its own disposable Chromium profile with offline pages. The manager check edits real browser entries and verifies an unrelated mock folder stays intact. The wire check passes test messages through a Python subprocess using Skyfold's native-message framing. There is no registration, Windows registry change or native messaging permission in the add-on. The return-file check uses HTML rendered by the actual Skyfold exporter.

The WebKit test renders the standalone page from memory. It cannot validate Safari's native bookmarks. An optional `--edge-demo` targets the standalone page on systems that support Playwright launching Edge. [Playwright's extension tests](https://playwright.dev/docs/chrome-extensions) use bundled Chromium. [Edge shares Chromium extension APIs](https://learn.microsoft.com/en-us/microsoft-edge/extensions-chromium/developer-guide/port-chrome-extension), but each branded browser still needs its own manual check.

## What the Python test proves

The test creates a single candidate `BookmarkLeaf` in an empty synthetic test folder. It exercises pyicloud's CloudKit serializer, Skyfold's zone reader, tree builder and HTML exporter. The wire test also exercises `PyiCloudSession` with a new empty session and a local adapter for two fixture routes only. It removes the normal HTTP transports. Skyfold readers are imported with a temporary data directory.

Before sending, the test journals the attempt in a temporary SQLite database and rechecks the account, profile and parent. An uncertain outcome permits reads only. Confirmation requires the expected ID, parent, order, URL and title in a complete snapshot. A second simulated snapshot must show the expected rename and a different record version. The [CloudKit create operation](https://developer.apple.com/library/archive/documentation/DataManagement/Conceptual/CloudKitWebServicesReference/ModifyRecords.html) refuses an existing record name. The five candidate fields are a hypothesis based on reads. The documentation does not establish Safari write privileges or native metadata requirements.

## Two separate questions for a future trial

**Can a Mac return a manually imported test link?** Only with a separate empty test Apple account and explicit permission. The optional **Save HTML** exports one synthetic link. Keep the page open. [Import the file into Safari on a test Mac](https://support.apple.com/en-mide/guide/safari/ibrw9ffa6d10/mac) once. Keep the folder and URL and use exactly the title shown in the instructions. After Safari and Skyfold refresh, select only the test account's single-link Skyfold export. The lab accepts a narrow text format up to 32 KiB, validates the unique marker and stages just the rename for review. It never renders the input file. Never select a personal export. This exercise uses a manual import and cannot prove direct write access.

**Can Skyfold write directly?** This needs a separately reviewed transport, a disposable account with Safari sync enabled and a Mac to independently observe one new test link. Confirm it appears exactly once, edit the title in Safari and verify that the same record comes back. Stop on any uncertainty. Never test on an everyday account or use a real profile as fallback. Leave deletes, scheduled writes and integration with the public extension disabled until separately designed and tested. Apple's [supported Windows route](https://support.apple.com/guide/icloud-windows/bookmarks-icw4a50de3c3/icloud) uses iCloud for Windows and a browser extension.
