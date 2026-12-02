**Skyfold 1.2.6 (public beta): a bug fix, thanks to @RobIrizarry.**

- **Bug fix, thanks to @RobIrizarry: missing older photos.** Apple refused a plain download of some photos (seen for photos added to iCloud before mid-2019) with "410 Gone", every time, so they never reached your PC. Skyfold now asks for them the way Apple accepts, and only a whole file is kept. Photos that failed before are tried again at the next full library check: once a day, or right away with *Full library check* in the tray icon's right-click menu.

Thank you, @RobIrizarry, for reporting, diagnosing and testing this ([#1](https://github.com/zoranmod/skyfold/issues/1)).

Full list: [CHANGELOG](https://github.com/zoranmod/skyfold/blob/main/CHANGELOG.md).

Download `Skyfold-windows.zip` below, unzip and run `Skyfold.exe`. Already using Skyfold? It updates itself: *What's new* → *Update now*. Your settings and files stay as they are.

To check the download, compare it with `Skyfold-windows.zip.sha256`, or run `gh attestation verify Skyfold-windows.zip --repo zoranmod/skyfold`.

Windows Defender may flag a new, unsigned version by mistake (for example "Bearfoos.A!ml", a guess by resemblance). Check the download as above, and please report such a false alarm in an issue.
