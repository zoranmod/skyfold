**Skyfold 1.4.1 (public beta): ready for the Microsoft Store.**

- **Nothing changes in this version from GitHub.** It works exactly as 1.4.0 did.
- **Skyfold can now also come from the Microsoft Store**, once it is listed there. The Store copy:
  - is updated by the Store;
  - starts with Windows through Windows' *Startup apps*;
  - keeps its settings, sign-in and database in its own folder, which Windows removes with it.
  The Safari Bookmarks browser extension needs the version from GitHub.

Full list: [CHANGELOG](https://github.com/zoranmod/skyfold/blob/main/CHANGELOG.md).

Download `Skyfold-windows.zip` below, unzip and run `Skyfold.exe`. Already using Skyfold? It updates itself: *What's new* → *Update now*. Your settings and files stay as they are.

To check the download, compare it with `Skyfold-windows.zip.sha256`, or run `gh attestation verify Skyfold-windows.zip --repo zoranmod/skyfold`.

Windows Defender may flag a new, unsigned version by mistake (for example "Bearfoos.A!ml", a guess by resemblance). Check the download as above, and please report such a false alarm in an issue.
