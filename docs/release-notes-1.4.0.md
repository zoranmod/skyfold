**Skyfold 1.4.0 (public beta): a new look, the Sky family's.**

- **A new logo and tray icon**, a blue sync cloud. *Settings → General → Tray icon* can make it white or black, following the taskbar like Windows' own icons.
- **Glass you can see through.** The tray panel, the tray menu and the notifications show what is behind them, blurred and tinted with your theme.
- **A new Settings window.** It has the tabs on the left and keeps one size on every tab. **Changes apply at once**, with a quiet "Saved", so there is no Save or Cancel any more.
- **New notifications**: one small note in the bottom-right corner, with at most one button. The bell's list now stays after a restart or an update.
- **Clearer status and safer questions.**
  - The tray icon's badge has a shape for each state, not only a colour.
  - Questions that delete something or sign you out show that answer in red text.
  - The update window shows only what's new.
- **Fixes:**
  - A service whose folder was refused can be turned on.
  - The download speed limit applies at once.
  - Signing in with another Apple ID empties the bell's list.

Full list: [CHANGELOG](https://github.com/zoranmod/skyfold/blob/main/CHANGELOG.md).

Download `Skyfold-windows.zip` below, unzip and run `Skyfold.exe`. Already using Skyfold? It updates itself: *What's new* → *Update now*. Your settings and files stay as they are.

To check the download, compare it with `Skyfold-windows.zip.sha256`, or run `gh attestation verify Skyfold-windows.zip --repo zoranmod/skyfold`.

Windows Defender may flag a new, unsigned version by mistake (for example "Bearfoos.A!ml", a guess by resemblance). Check the download as above, and please report such a false alarm in an issue.
