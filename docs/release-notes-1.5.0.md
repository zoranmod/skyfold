**Skyfold 1.5.0 (public beta): German, an Activity window and one design everywhere.**

### New
- **Skyfold speaks German.** Settings → General → Language: *Same as Windows*, *English* or *Deutsch*. Skyfold offers to restart and comes back in the new language. Dates, numbers and sizes follow it too, and so do your Notes pages. The translation was made with AI and hasn't been checked by a native speaker yet, so corrections are very welcome in an issue.
- **Activity window.** *All activity* in the tray panel shows what Skyfold did in the last 90 days: how many files were downloaded, uploaded and deleted, and any problems, for today, the last 7 or 90 days and each service, with every change listed by day. Double-click a change to show its file. *Clear history…* deletes the history after asking.
- **When each service was last checked** is on its card in the tray panel (Photos, iCloud Drive, Notes).

### Changed
- **Recent activity is grouped by sync pass.** The changes of one pass stand together on a card of their own, with the time once. *Clear* in the panel now empties only the panel; the history stays in the Activity window.
- **One design everywhere.** Every window has Skyfold's own title row on its glass, and the minimize, maximize and close buttons light up as in Skyshot (red for close). Icons stand without a tile behind them, in the tray panel, the tray menu, notifications and messages. The Photos and Notes menus look like the tray menu.
- **Messages are as wide as their buttons need**, so no button loses the end of its label.
- **The activity history is kept for 90 days** and belongs to your Apple ID: signing in with another one clears it, and nothing is shown while signed out.
- **The bell's notifications** read in the language Skyfold is set to.
- **A Notes window's own theme** now offers Stealth and OLED Stealth too.

### Fixed
- Lists of choices open above their field when there is no room below, and stay on the screen.
- A window Skyfold opens is never larger than your screen.
- Text links show where the keyboard is when you use Tab.
- A Notes window with its own theme no longer changes the colour of Skyfold's logo.

Full list: [CHANGELOG](https://github.com/zoranmod/skyfold/blob/main/CHANGELOG.md).

Download `Skyfold-windows.zip` below, unzip and run `Skyfold.exe`. Already using Skyfold? It updates itself: *What's new* → *Update now*. Your settings and files stay as they are.

To check the download, compare it with `Skyfold-windows.zip.sha256`, or run `gh attestation verify Skyfold-windows.zip --repo zoranmod/skyfold`.

Windows Defender may flag a new, unsigned version by mistake (for example "Bearfoos.A!ml", a guess by resemblance). Check the download as above, and please report such a false alarm in an issue.
