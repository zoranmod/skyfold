**Skyfold 1.5.1 (hotfix)**

Fixed
- Folders someone else shares with you sync again. Folders inside such a share failed with "PyiCloudAPIResponseException (400)", which stopped the whole of iCloud Drive (issue #3). Skyfold now reads and downloads them through the share.
- One folder iCloud won't read no longer stops iCloud Drive: it is left as it is, the panel names it, and everything else syncs.

New
- Settings, iCloud Drive, Shared with you: send changes in folders others share with you. Off by default, so those folders are only downloaded. When it is on, new, edited and deleted files go to the owner's folder. A deletion there is for everyone in the share (iCloud has no Recently Deleted for you there), so try it on a test folder first.

Full list: [CHANGELOG](https://github.com/zoranmod/skyfold/blob/main/CHANGELOG.md).

Download `Skyfold-windows.zip` below, unzip and run `Skyfold.exe`. Already using Skyfold? It updates itself: *What's new* → *Update now*. Your settings and files stay as they are.

To check the download, compare it with `Skyfold-windows.zip.sha256`, or run `gh attestation verify Skyfold-windows.zip --repo zoranmod/skyfold`.

Windows Defender may flag a new, unsigned version by mistake (for example "Bearfoos.A!ml", a guess by resemblance). Check the download as above, and please report such a false alarm in an issue.
