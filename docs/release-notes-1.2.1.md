**Skyfold 1.2.1 (public beta): safer, smaller, smoother.**

This release fixes everything a third independent review found, and polishes what you see every day.

- **Your files are safer.**
  - A locked note's page is deleted for good only when it is exactly the page Skyfold wrote; a page you changed goes to the Recycle Bin, and you're told.
  - Safari bookmarks for the browser extension belong to one Apple ID: signing in with another account never hands out the previous one's.
  - Quitting waits for a started transfer to finish (up to 30 seconds), and an update is never installed while Skyfold is still syncing.
  - iCloud Drive never moves files it couldn't fully check to the Recycle Bin when you stop syncing a folder.
- **New message windows.** Every question and message, such as "Delete this photo?", is now a see-through window in Skyfold's style, with a red button for anything destructive and Cancel as the safe default.
- **Smoother Photos.** Pictures on screen no longer blink and reload on large screens, the window's corners are clean and smooth, and in a narrow window the search becomes a magnifier so the title stays visible.
- **Smaller download:** about 44 MB instead of 53 MB (95 MB installed instead of 120 MB), and a little faster to start.
- **English only.** The app's Bosnian translation was removed; if you used Bosnian, Skyfold now opens in English and keeps all your settings.
- **Smaller things:** the tray panel keeps one height on any screen and scale; clean clear buttons in the search fields; thin arrows in the iCloud Drive folder chooser; smooth focus rings; a maximized window comes back maximized.

After updating, the Safari bookmarks extension shows your bookmarks again after Skyfold's first sync.

Full list: [CHANGELOG](https://github.com/zoranmod/skyfold/blob/main/CHANGELOG.md).

Download `Skyfold-windows.zip` below, unzip and run `Skyfold.exe`. Already using Skyfold? It updates itself: *What's new* → *Update now*. Your settings and files stay as they are.

To check the download, compare it with `Skyfold-windows.zip.sha256`, or run `gh attestation verify Skyfold-windows.zip --repo zoranmod/skyfold`.

Windows Defender may flag a new, unsigned version by mistake (for example "Bearfoos.A!ml", a guess by resemblance). Check the download as above, and please report such a false alarm in an issue.
