# The Sky family — design rules

Draft 0.5.3, 2026-12-15 (0.4 after three rounds of decisions; 0.5 takes Skyshot 2.4.0's hover, blue fill and error rules for the whole family). Applies to every app by zoranmod: **Skyfold**, **Skyleaf**, **Skyshot**,
**Skyhome**, **DisplaySwitch** and any app that comes after them.

These rules are the contract. The numbers live in [`tokens.json`](tokens.json); this file says what
they are for and how to use them. Where an app breaks a rule, it says why in its own `DESIGN-NOTES.md`
(one line per exception). The reference implementation is **Skyfold** (`skyfold/ui/theme.py`,
`window_chrome.py`, `menus.py`, `updater.py`, `provenance.py`), except for the glass, the notes and
Settings, where it is **Skyshot** (`src/glass.rs`, `src/ui/note.rs`, `src/ui/thumb.rs`, its Settings
window), and for hover, the blue fill and errors, where it is Skyshot's `src/draw.rs` (`hover_tile`,
`in_use_tile`, `lit_colors`, `lit_ink`, `ACCENT_FILL`, `RED_FILL`, `warn`). When a rule here is unclear, do what the reference app does.

> For an AI session (Claude Code, Codex): read this file and `tokens.json` before any UI change. Never
> invent a colour, size, radius or font: take it from the tokens. If a token is missing, add it to
> `sky-design` first (with a line in the changelog at the end of this file), then use it.

---

## 1. The idea in one paragraph

A Sky app looks like **part of Windows 11**, made by one careful person. One calm surface per window
(Skyshot's glass: what is behind shows through, blurred, under the theme's tint), content on quiet cards with hairline strokes instead of boxes,
**one accent** for actions, focus and "where you are", and colour otherwise only where it carries
meaning (a status, a category). Small, exact, quiet. No branding splashes, no gradients except the
slight lift on primary buttons and the logo glyph.

## 2. Themes

Every app offers the same themes, in this order and with these English names:

| Key | Name | What it is |
|---|---|---|
| `system` | System | Light or Dark, following the OS (and changing live when the OS changes) |
| `light` | Light | Soft grey window `#f3f4f7`, white cards |
| `dark` | Dark | Graphite `#1e2127`, a little blue (D1) |
| `oled` | OLED | True black, iOS-like system colours, no card strokes |
| `stealth` | Stealth | Near-black neutral graphite, **no colour at all**; only errors stay red |
| `oled_stealth` | OLED Stealth | Stealth on true black |

Rules:

- **All six keys in `tokens.json → themes` have the same set of colour keys.** Code reads colours by
  key (`bg`, `surface`, `text`, `accent`…), never by hex in the source.
- The default is `system`. The choice is saved per app as the key (`theme=oled`), never the label.
- Stealth means monochrome everywhere: icons, category hues (all `#9c9ea3`), the logo (mono values),
  status. **Errors are the only colour** (they must never be missed).
- **Stealth must stay readable** (D2): cards clearly apart from the window, hints and disabled text
  brighter than in Skyfold 1.3.1, and "warning" a warm off-white `#e6d3a8` so it is not the same grey
  as a plain hint. Draft 0.2 values; Skyfold's current ones are on the clarifications page.
- **Every app offers all six themes** (D2).
- OLED gets the same glass as Dark, with a nearly black tint (section 7), not a flat black fill
  (Skyfold decision, 2026-11-26).
- An app may ship fewer themes for a reason it states (e.g. a web page with no OS material), but never
  a theme of its own outside this list.

## 3. Colour

- **Two blues, by what they carry (0.5, Skyshot 2.4.0):**
  - **`lit`** `#4a90ff` for what carries **no words**: the hover tile and its glow, the in-use tile,
    outlines, focus, switches, sliders, progress, the chosen-colour ring. The same in Light, Dark and OLED.
  - **`fill`** `#2466c9` for what carries **white words**: the primary button, a solid selected tab, a chosen
    chip or segment, the lit row of a menu. White on it reads 5.5 : 1 (on `lit` only 3.1 : 1). The same
    in every coloured theme, so a button looks the same in Light and Dark.
  - **`accent_fg`** for blue **text and thin icons** (links, small glyphs): `#0f5cc8` on Light (D3),
    `#97c0ff` on Dark, `#80c3ff` on OLED.
  - Nothing else is blue. Stealth stays colourless: its `lit` and `fill` are its greys.
- **Red works the same way:** **`danger`** `#ff453a` for the glow and tile of what ends, closes, quits,
  removes or records; **`danger_fill`** `#c4302b` under white words (Remove, Leave, Stop), 5.5 : 1.
- The old `accent`, `btn` and `accent_text` keys stay in `tokens.json` while apps move over; new code uses
  `lit`, `fill`, `fill_text`, `danger`, `danger_fill`.
- **Text levels:** `text` (primary), `muted` (secondary), `muted2` (hints, timestamps), `disabled`.
  Never use alpha-dimmed text instead of these, except over glass where the token table says so.
- **Status:** `ok`, `warn`, `err`, `offline` for text/icons; banners use `*_bg` + `*_border` + `*_text`
  (info banners use `accent_soft` + `accent_soft_border` + `accent_fg`).
- **Two levels of trouble (0.5, owner's pick):** **red (`err`) for an error**, something that failed;
  **amber (`warn`) for attention**, something to look at that has not failed (a conflict, a paused sync,
  low space). Amber is the dark `#7a5000` on Light, so it reads (6.4 : 1). An error is always red with
  the **warning sign** icon, in every window, and its words are never cut off: they wrap to a second line.
- **Destructive:** `danger_fill` with white words for a "Stop" / "Remove" / "Leave" filled button; for a
  destructive *text* button (Delete, Sign out) use the normal button with `err_text` text and the red
  hover tile.
- **Category hues** (`hues`: pink, blue, amber, violet): one fixed hue per category of things in an app
  (Skyfold: Photos pink, Drive blue, Notes amber, Bookmarks violet). Used for the glyphs of that
  category only (bare, no tile, D24). They are never a second accent and never fill a button.
- Light-theme hues are darker shades so glyphs stay readable (≥ 4.5:1 for text, ≥ 3:1 for icons).
- **Contrast:** every text/background pair in the tokens meets WCAG AA. A new colour must too.

## 4. Type

Skyfold's Windows app and browser popup use the local override in `qt.skyfold_ui_font`. Both bundle Inter Regular (400) and SemiBold (600) with the font license. Use the shared text and display stacks below as fallbacks. Keep the mono stack for technical values and the symbol stack for special characters. Preserve formatting in document content.

- Windows: **Segoe UI Variable Text** for text, **Segoe UI Variable Display** for titles,
  **Cascadia Mono** for numbers that should line up (versions, sizes, times, paths), no icon font: every
  sign, the caption buttons' too, is drawn in the family's line style (D26). macOS: the system font (SF Pro / SF Mono). Web: the same
  stacks with `system-ui` fallbacks (`tokens.json → font`).
- Scale (px at 100 %): **12** caption/buttons · **12.5** small/mono · **13** labels · **14** body ·
  **15.5** card heading · **20** dialog title · **24** hero · **26.5** Settings page title.
  Semibold (600) for headings, buttons and labels; never bold 700; never italics for emphasis.
- Versions are written in Cascadia Mono: "You have version `1.3.1`."
- Sentence case everywhere ("Check for updates", not "Check For Updates"). App UI text is written in **English** first; an app may add translations (Skyfold adds German, D25).

## 5. Space, size, corners

- **4 px rhythm**: 4, 8, 12, 16, 24, 32. Card padding 16 × 14; dialog padding 24; page side padding 16–28.
- **Corners (D13)**: **12** windows and panels · **8** cards, menus, banners · **6** controls (buttons,
  fields, combos, tooltips) · 4 menu items and check boxes · **14** the small note (Skyshot's, kept) ·
  pills for toggles and meters. They belong to the element, whichever renderer paints it (drawn glass,
  OS material or solid); where Windows draws the frame, it owns the window's outer corner.
- **Controls are 32 px tall** (buttons, fields, combos, icon buttons 32 × 32). List rows 30–34.
- **Hairlines**: 1 px `border`. Fields and secondary buttons have a slightly stronger bottom edge
  (`border_strong`), as in WinUI. Focused fields get a **2 px accent underline**.
- **Shadows only on what floats** (menus, toasts, popovers, dialogs drawn over content). Cards on a
  window have a hairline, not a shadow (a faint `shadow.card_*` at most).

## 6. Controls

- **One hover everywhere (0.5, owner's pick in Skyshot: "make them all the same")**: what the pointer
  is on gets a **glowing tile** (Skyshot's `draw::hover_tile`), in panels, menus, lists, Settings tabs,
  toolbars and small icon buttons alike:
  - `lit` fill (110 / 255 for a single button, 52 for a whole row), a 1 px edge (`lit_edge` `#97c0ff`
    at 150, or 110 for a row) and a soft glow of three strokes round it (10 / 6, 6 / 11, 3 / 20 — width
    / alpha, times the scale; a row two: 7 / 5, 3.5 / 10);
  - **red** (`danger`, edge `#ff8a80`) for what ends, closes, quits or records, and for a × that deletes;
  - **Light theme**: the fill at 70 %, the edge in the same colour, and the icon on the tile turns deep
    blue `#0d5be0` (deep red `#b3261e` on red); on dark themes it stays white;
  - it **glides** to the next item in 140 ms, shows in 100 ms, fades in 120 ms (`ease_out`); a short
    list or a tab column may fade without gliding (90 ms); instant with reduced motion;
  - window caption buttons use it too (section 7, D26).
- **In use** (the chosen tool, variant or option in a row): the same blue, quieter, no glow — `lit` at
  64 / 255 with the edge at 90 (`draw::in_use_tile`). A chosen colour has the same blue ring everywhere
  (`draw::chosen_ring`: 1 unit gap, 2 units wide).
- **Primary button**: `fill` `#2466c9` with a slight top-light gradient and a lighter top / darker bottom
  edge; **white** words (`fill_text`), 12 px semibold. On hover it takes 20 / 255 of white (`FILL_LIT`)
  and the blue glow. **One primary per view.** Focus: 2 px ring in `text`.
- **Secondary button**: `surface` fill, `border` edge with `border_strong` bottom; hover the hover tile.
- **Link button**: `accent_fg` text, no frame, underline on hover.
- **Toggle**: 40 × 20 pill, off = `border_strong` outline + 12 px `muted` knob; on = `lit` fill + 14 px
  white knob. In a settings card, "On"/"Off" is written left of the switch (as Windows does).
- **Combo / field**: 32 px, radius 6, `surface`, chevron drawn as a 2.2 px polyline in `muted`.
- **Progress**: 4 px track (`track`) with a `lit` chunk, radius 2.
- **Size to press**: a control that the user can make smaller (a size slider) still keeps **24 units**
  to press; only its icon shrinks.
- **Scroll bar**: thin (3 px thumb, 6 px on hover, 10 px hit area), `border_strong`, `muted` on hover.
- **Keyboard**: everything reachable with Tab, Shift+Tab, Space and Enter (Return on a Mac), Settings included; a visible focus ring (`focus_ring`, 2 px) only for
  keyboard focus; Enter in a field never presses a button by itself; Esc closes popups and dialogs.

## 7. Windows and chrome

- **Own title row** on every main window, on the same material as the content: app icon at x = 19,
  window name at x = 46 in 12 px `text` (45 % alpha when the window is inactive), and the three caption
  buttons on the right, **Skyshot's, not Windows' (D26, 2026-12-15)**:
  - a quiet sign (minimize, maximize / restore, close) drawn in the family's round-cap line style, in
    `muted` at rest, 45 % when the window is inactive;
  - under the pointer the strong hover tile (section 6): **26 px, radius 7**, glow 10 / 6, 6 / 11, 3 / 20,
    fill 110 × k, edge 150; **blue** `lit` (edge `#97c0ff`) for minimize and maximize, **red** `danger`
    (edge `#ff8a80`) for close; the sign white on dark themes, `#0d5be0` / `#b3261e` on Light (k 0.7);
  - the hit area stays **46 × 32**, so Snap Layouts still open on maximize (`HTMAXBUTTON`);
  - a lone × (Settings, dialogs, 28–32 px) is the same button.
  Reference: Skyfold's `skyfold/ui/window_chrome.py` `CaptionButton` (branch `feat/german`).
- The window stays a real OS window: Aero Snap, Snap Layouts on the maximize button (hit-test
  `HTMAXBUTTON`), Win + arrows, the system menu on the icon, the OS shadow and rounded corners.
- **Title row height 32** (Windows 11's). An app with tabs in the title row (Skyleaf) may use 36 and
  says so in its DESIGN-NOTES.
- **Glass is Skyshot's drawn glass (D13, round 3: the owner found it the more premium of the two).**
  The reference is Skyshot's `src/glass.rs`; the numbers are in `tokens.json → glass.drawn`:
  1. Before the surface shows, take the screen under it, at a quarter size (8 samples per 4 × 4 block).
  2. Blur it: three box passes each way (close to a Gaussian), radius = shorter side / 7, kept 5–22
     (in the quarter-size image), so a large surface blurs more. Round with a little per-pixel noise,
     so smooth backgrounds don't band.
  3. **Calm large surfaces**: from 192 units up, pull the colours towards their average (keep 100 % at
     192, down to 22 % at 480), so a bright window behind shows as a hint, not a cloud. Small panels keep
     what is behind them.
  4. **Tint** with the theme's glass colour: **132 / 255** for windows and panels, **150** for the note,
     160 over a capture; denser over a bright backdrop (towards 215, never above 240), so text keeps its
     contrast. Light does the opposite (denser over a dark
     backdrop). OLED is black glass: 238–248, only a trace shows through.
  5. A **soft shadow** of 14 fading steps (2 units each, 8 units lower), a 1 px contact line at 70 / 255
     black, and a **1 physical-pixel hairline** in the theme's layer colour at 30 / 255 that follows the
     corners.
  6. No backdrop (capture not allowed, transparency effects off, remote session) → the solid theme
     `surface`, same corners and shadow.
- The backdrop is a snapshot. Short-lived surfaces (tray panels, menus, notes, popups) take it each time
  they open. A window that is moved or stays open (Settings, a main window) takes it again when it is
  shown or after it is moved; while it is being dragged it may show the last snapshot. An app that can't
  do this (a web page) uses the OS / CSS blur with the same tint values, and says so in DESIGN-NOTES.
- Windows' own Mica / acrylic is no longer the family's glass. Where an app uses it during the move to
  drawn glass, it paints the `glass.<material>` layers (`tint`, `card`, `stroke`) and keeps to build ≥
  22621 with "Transparency effects" on, re-checked when the window is activated. macOS: the same drawn
  glass (Skyshot already does it on both systems).
- Floating bars that carry text over moving content (a PDF page, a video) may be **opaque** (`surface`)
  for readability.
- **Dark title bar**: where an app keeps the OS title bar (a dialog), set
  `DWMWA_USE_IMMERSIVE_DARK_MODE` and caption/border colours to match `bg`, so a dark window never has
  a white title bar.

## 8. Tray apps

- **Tray icon**: the app's line mark, **monochrome**, white on a dark taskbar and `#1c1c1c` on a light
  one (read the *taskbar's* theme, `SystemUsesLightTheme`, not the app's). All well = just the mark.
  Anything else = a small status badge (40 % of the icon) in the bottom-right corner, cut out with a ring
  of clear pixels (D10, option B):
  - **colours by the taskbar**, not by the app's theme: `tray_state.dark` on a dark taskbar,
    `tray_state.light` on a light one. Mid tones, **in Stealth too**: the badge sits on the taskbar,
    so it is the one place where Stealth keeps colour (Stealth's own surfaces stay colourless);
  - **a shape for each state**, so colour is not the only cue: busy = a spinning 270° arc, paused = two
    bars, offline = a ring, error = a square, attention = a triangle. Drawn on whole pixels at 16, 20,
    24 and 32 px;
  - DisplaySwitch's live refresh-rate number stays whole; only its colour follows these rules.
- **Placement** of everything that opens from the tray (panel, menu): **centred on the click, above
  it, kept 10 px inside the work area of that screen**. One function, used by every popup.
- **Tray panel**: the family glass (section 7), radius 12, 376 px wide (Skyshot's 320 is fine), a header
  with the app's **bare glyph** (no tile), name and status, then content cards, then a footer band.
  Closes on focus loss and Esc.
- **Tray menu**: the app's own painted menu, not the OS's: 34 px rows (28 compact), a bare 16 px line icon
  for each action in its hue (D24, no tile), label at x = 49, hairline separators, a header with the app's
  bare glyph, name and status. A "Quit" item is quiet until hovered, then the red hover tile. Same glass as the panel.
  At least 248 wide.

## 9. Notifications (Skyshot's notes, D9 / D16)

Two kinds, and only these (NOTE, option A):

- **The note** (Skyshot's `ui/note.rs`) for everything that happened and needs no handling.
- **The result card** (Skyshot's `ui/thumb.rs`) only when there is a result to handle: a capture with
  Copy / Save / Close. 236 × 188, 18 px inside the bottom-right of the work area, a 148 px picture and a
  40 px row of actions; stays 3 s for a picture, 5 s for a video, longer while the pointer is on it.
  Today only Skyshot has one. The note's one-button limit does not apply to it.
- Centred windows (clipboard history, welcome, the update window) are not notifications: they have no
  timer and close only when the user closes them.

The note:

- **Small, not a big card.** One line of title, one short line of detail: height 52, a bare 20 px
  status glyph in the status colour (D24, no tile; Skyshot's note still has its 30 px tile): a check
  (done, `ok`), an "i" (information, `lit`) or the warning sign (error, `err`; Skyshot's note has only the
  first two today), title in 13 px semibold,
  detail in 11.5–12.5 px `muted`, at most one button. **Radius 14** (Skyshot's), the family glass.
- **New photos in Skyfold** are a note with **two small pictures** in place of the tile ("12 new
  photos"), not Skyfold's present large cards. A sign-in error is a note with one button ("Sign in");
  it stays in the tray panel after the note has gone.
- One event, one note. Notes of the same kind that arrive while one is showing are counted into it.
- **Bottom-centre of the screen the pointer is on**, 26 px above the taskbar's edge, near where the
  user is looking. **One at a time**: a new note replaces the old one.
- Fades in (140 ms), stays **2.4 s + 35 ms per character** (at most 120 characters), fades out (240 ms);
  stays while the pointer is on it. **Swipe it to the right to dismiss it.** A click does the obvious
  thing (Skyshot: show the file in Explorer).
- **Quiet** while the OS says so (Do Not Disturb / Focus, full-screen game, video, presentation) — kept
  from Skyfold. A note never takes focus from the app the user is in.
- Setting `notification_style = sky | windows | off` (D9). Skyfold's history bell may stay, holding the
  notes that went away.
- The same note says "Saved" after a settings change (D18), quietly, for about a second and a half.
- Details kept from Skyshot (the owner's description is in `reference/skyshot-notes.md`): width follows
  the text; a long path is cut from the front with "…" so the file name shows; the pointer is a hand when
  a click leads somewhere; a note with a button stays 7 s; the window is topmost, never activated and not
  on the taskbar; everything is in design units times the display scale. Hiding the note from screenshots
  is for Skyshot only.
- **An error is never only a note.** The note may shorten its words to fit one line; the full message
  also stays where the user will look for it (the panel, the window it came from), in red, wrapped, never
  cut off.
- When to use one: something finished that the user would not otherwise see ("Copied the text"); something
  failed, said plainly with what to do next; a hint while something runs ("Press Esc to stop here"). Not
  for every small thing, and text stays short: a title of a few words, at most one sentence below.

## 10. Settings (Skyshot's window, D7 / D18)

**The same Settings in every app**, so anyone who knows one knows them all.

- A glass window moved by its header. Close it with × or Esc. It stays open when focus moves elsewhere.
  The family default is 640 wide with a stable height. Skyfold follows Skyshot Dev with a preferred
  width of 700 and a height that follows the active tab up to 720, within the available work area.
- **Left column, 172 wide**: the app's logo, its name and "Settings", then the tabs (148 × 36, an icon and
  a word). Skyfold uses a translucent `fill` at the in-use tile opacity, normal text and a short
  `accent_fg` marker on the selected tab. Other family apps keep the solid fill and matching fill_text.
  Other tabs use the hover tile. The version sits at the bottom.
- **Right**: a large tab title (20 px), then **cards of rows**: each row 42 high, label left, control right,
  hairlines between rows in a card, cards 12 apart. A row may have a second line in `muted`.
- **Changes apply at once** (D18) and a quiet "Saved" note confirms them. No Save / Cancel buttons.
  (This replaces Skyfold's Save/Cancel decision of 2026-11-26.)
- Tabs in this order where they exist: **General** (language if the app has more than one, start with Windows, notifications) · the app's own
  tabs · **Appearance** (theme first, then the app's look: size, density, see-through) · the app's
  remaining tabs (Shortcuts, Devices) · **About** last (version, updates, links, licence). Skyshot's
  order is the model: General, Capture, Appearance, Shortcuts, Devices, About. Skyfold places shared sync controls under Sync before About. An app with only a theme
  to choose keeps it in General.
- **Size** (where an app has menus or toolbars worth scaling): one slider, 50–150 % in steps of 5, a mark
  at 100, scaling the menus together; buttons keep 24 units to press.
- Settings works by keyboard: Tab and Shift+Tab through switches, choices and buttons; Space or Enter
  works the one reached.
- **Check for updates sits in About** (D7b), as in Skyshot: the version, the last check, a Check now button and the automatic-check switch.
- Skyleaf (D7): gets the same Settings window; its ⋯ menu keeps quick toggles and opens Settings.

## 11. About

Every app has an About page (or an About card in its menu) with, in this order:

1. The logo (44 px), app name (15.5 px semibold), `Version x.y.z` (version in Cascadia Mono), and a
   **Check for updates** button on the right.
2. "Where your data is": the settings/data folders, as clickable paths.
3. **Help**: "Source code and bug reports (GitHub)" → `github.com/zoranmod/<repo>`; "License: …";
   "Show the log file".
4. Any honest disclaimer the app needs ("Skyfold is not made by Apple…") as a hint at the bottom.

No "made with ❤", no donation nags, no ratings.

## 12. Updates

Every app that is installed from a zip updates itself the same way:

1. **Check**: GitHub's public API `releases/latest` of `zoranmod/<repo>`; User-Agent `<App>/<version>`
   only (nothing about the user). On 403/429 fall back to the `/releases/latest` redirect. Skip drafts
   and pre-releases. Automatic check once a day (first one a few seconds after start), plus a manual
   **Check for updates**.
2. **Assets (D4): stable names, no version in them**, so `releases/latest/download/<name>` on the
   website and in the README always gets the newest: `<App>-windows-x64.zip` (an installer:
   `<App>-Setup-x64.exe`; macOS: `<App>-mac.zip`), each with `<file>.sha256` (one line, lowercase hex,
   two spaces, file name, LF). The version is in the app, the release title and the tag. An app that
   ships under another name today (Skyfold `Skyfold-windows.zip`, Skyleaf `Skyleaf-x.y.z-win-x64.zip`)
   also uploads the old name for a while, so installed copies can still update. Asset URLs must be exactly
   under `github.com/zoranmod/<repo>/releases/download/`.
3. **What's new** (Skyshot's, D17): the update window shows **everything new since the user's
   version**, newest first, each version as a heading with its points, **even when versions were
   skipped** (fetch `releases?per_page=40`). Points marked **Windows:** / **Mac:** show only on that
   system. Laid out as a **version column on the left and its changes on the right**, with the installed
   version shown above the list. Buttons: **Update** (primary) and **Skip this version**; on failure **Try again** / **Close**.
   The logo, "<App> x.y.z is available" and "You have version `a.b.c`." (Cascadia) stay at the top.
4. **Verify**: SHA-256 must match the published one; and **the build attestation** (GitHub artifact
   attestation, Sigstore Fulcio CA, issued to exactly this repo's release workflow for exactly this tag,
   stating this SHA-256) must verify **before** anything is unpacked. An installed build that can't
   verify refuses to install and opens the release page instead.
5. **Install**: unpack beside the app (same drive), a small helper swaps only the program files after
   the app exits, **never touches user data**, rolls back if the swap fails, and restarts the app.
   Not writable (e.g. Program Files) → open the release page.
6. Release links in the notes open only `https://` in the browser; never files or network paths.

## 13. Logo and icons

- **App icon (D6 / D15, final)**: Skyshot's style for every app — **a bare glyph without a tile,
  filled with a soft gradient** from the bottom left to the top right. **Each app has its own gradient**
  (`tokens.json → logo.gradients`), so they are told apart by colour; the style makes them a family.
  The master SVGs (64 × 64 grid, pure paths) and their mono versions are in `logos/`:
  - **Skyfold**: the sync cloud, two arrows cut in opposite directions (Codex's B);
  - **Skyleaf**: the leaf with a vein that opens towards the stem (Claude's, polished by Codex);
  - **Skyshot**: the feather, unchanged;
  - **Skyhome**: the house with a rounded roof top and a taller door (Claude's, polished by Codex);
  - **DisplaySwitch**: two displays set diagonally, only the front one on a stand (Codex's).
- Skyfold's arrows fill most of the cloud at 16 px: check its tray icon at 16 and 20 px before release
  and, if needed, use a simplified small master (same outline, wider cuts).
- The same glyph, monochrome, is the tray icon; Stealth themes draw it in `#d9dadd`.
- Generated in code (or one SVG) and exported to `.ico` using `logo.tray_sizes` and `logo.large_sizes`. Include 28 px for 175% Windows scaling alongside 16, 20, 24, 32, 40, 48, 64, 128 and 256 px.
- **Line icons**: one set for the whole family, **20 × 20 grid, 1.6 px stroke, round caps and joins,
  no fill**, colour given per use. Shown at 16–20 px. Large marks (≥ 48 px) use a
  thinner relative stroke (1.1). The shared SVG sources live in `sky-design/icons/` (to be extracted
  from Skyfold's `svgicons.py`; an app adds a missing glyph there first).
- **Glyphs stand bare, everywhere (D24)**: no tile or frame behind an icon, in list rows, menus, card
  headers, the tray panel and notes. The glyph takes its category's hue (or the status colour), 16–20 px.
  The owner chose it from a Skyfold mockup (2026-12-14), first for the activity list, then for all.
  Only the hover tile and the in-use tile (section 6) still sit behind an icon, and only while lit.

## 14. Words

- English UI first, sentence case, short and concrete. Say what happens: "Photos on this PC stay."
- Buttons are verbs ("Update now", "Keep on this PC"). The safe choice is the primary button in a
  destructive question; the destructive one is red text.
- Never blame the user; errors say what happened and what to do next.
- **One name per command**, the same in the menu, the toolbar, Settings, notes and the docs (Skyshot keeps
  them in one list, `overlay::names`, with a test).
- No exclamation marks, no emoji in the UI.

## 15. README, releases, website

- **README**: centred logo (96 px), name, one bold line of what it does, one line "free, open-source…",
  badges (website if any, latest release, downloads, licence, platform), two screenshots (dark + light),
  `---`, then **Features** (bold lead-in per bullet), Install, Update, Privacy/Security, Build, Licence.
- **Versions**: Semantic Versioning, tag `vX.Y.Z`; release commit "`<App> X.Y.Z: <summary>`".
- **CHANGELOG.md**: Keep a Changelog (Added / Changed / Fixed / Removed), bold lead sentence per entry.
- **Release notes** (the GitHub release body, one format every updater reads, D17): one bold summary
  line; then the line **`New in X.Y.Z:`** followed by bullets `- **Bold lead.** sentence` (optional
  `**Windows:**` / `**Mac:**` prefix) — the updater reads exactly this part; then how to download, how
  to **check the download** (`.sha256` and `gh attestation verify <file> --repo zoranmod/<repo>`), and
  the SmartScreen / Defender note while builds are unsigned.
- **Language**: code, comments, commit messages, README and release notes in **English** in every
  repo (D19; DisplaySwitch's Bosnian comments and commits move to English from now on).
- **Website** (where an app has one): `site/` on GitHub Pages at `zoranmod.github.io/<app>/`, same
  dark tokens as the app's Dark theme, same fonts, every claim from the README, deployed only with the
  matching release. `zoranmod.github.io` is the family's index page.

## 16. Platforms

- Windows is the reference. macOS (Skyshot) follows the same tokens with native equivalents:
  the same drawn glass, SF fonts, traffic-light buttons in their place (no own caption buttons), menu-bar
  icon as a template image (the OS tints it).
- Web (Skyhome): the same tokens as CSS custom properties generated from `tokens.json`;
  `prefers-color-scheme` for System; glass as `backdrop-filter: blur()` with the same tint values.

---

## Decisions

Taken on the review pages (2026-12-06, two rounds). "Skyshot's" means: the family follows how Skyshot does it today.

| # | Topic | Decision |
|---|---|---|
| D1 | Dark background | `#1e2127` everywhere |
| D2 | Themes | all six in every app; Stealth more readable: draft 0.2 values, warm warning `#e6d3a8` kept (owner's pick over a neutral warning) |
| D3 | Light accent as text | one blue, `#0f5cc8`, on every surface |
| D5 | Attestation | every app verifies its build attestation before installing an update |
| D4 | Release file names | stable, no version: `<App>-windows-x64.zip` + `.sha256` (round 3) |
| D6, D15 | Logo | bare glyph with a gradient, no tile; **each app its own gradient**. Final (round 3): Skyfold the sync cloud (Codex B), Skyleaf the veined leaf (Claude's), Skyshot's feather as is, Skyhome Claude's house, DisplaySwitch Codex's displays; all polished by Codex; files in `logos/` |
| D7 | Settings | Skyshot's window, the same in every app; no special narrow layout |
| D7b | Check for updates | in About, as in Skyshot today |
| D8 | Title row | 32, 36 only with tabs |
| D9, D16 | Notifications | Skyshot's small note, bottom-centre, one at a time, swipe right to dismiss |
| D10 | Tray status badge | mid tones by the taskbar's theme, also in Stealth, plus a shape per state (Codex B) |
| NOTE | Kinds of notification | the 52 px note for everything; the corner result card only for a result to handle; Skyfold's new photos as a note with two small pictures (A) |
| D11 | sky-design | a private repo `zoranmod/sky-design`; apps keep a copy of tokens.json |
| D12 | Body text | 14 in windows, 13 in dense panels and menus |
| D13 | Glass and corners | **Skyshot's drawn glass for the whole family** (round 3: the owner found it more premium than Windows' acrylic); corners **12 / 8 / 6**, the note 14 |
| D14 | Skyshot | per-theme accent, System as the default theme |
| D17 | What's new | Skyshot's: everything since your version, also across skipped versions; **version column on the left, changes on the right**, installed version shown above the list (Codex R-C) |
| D18 | Applying settings | at once, with a quiet "Saved" note |
| D19 | DisplaySwitch | align with the family; English only (code, comments, commits) |
| D20 | Motion | Skyshot's values; the hover tile glides 140 ms, shows 100, fades 120 (0.5 replaces the 70 ms of round 3, which was a colour change, not a tile) |
| D24 | Icons | **bare glyph everywhere**, no tile or frame (list rows, menus, card headers, tray panel, notes); the category's hue or the status colour (2026-12-14) |
| D25 | Languages | English first; translations allowed, with a Language row in Settings > General (Same as Windows / English / …). Skyfold adds German (2026-12-14). No Bosnian in the apps |
| D26 | Caption buttons | Skyshot's look, not Windows': a quiet drawn sign, the 26 px glowing hover tile (blue, red for close); hit area 46 × 32 for Snap Layouts (2026-12-15: "Skyshot is the most beautifully done") |
| D21 | Hover | **Skyshot's glowing blue tile everywhere**, red for what ends or closes; in use the same blue, quieter (2026-12-11) |
| D22 | Blue under words | **white words on `fill` `#2466c9`**, red buttons on `danger_fill` `#c4302b`; `lit` `#4a90ff` only for what carries no words (2026-12-11) |
| D23 | Trouble | **two levels: red for errors, amber for attention**; an error always red with the warning sign, never cut off (2026-12-11) |

Codex's other review ideas (outside focus ring, empty-state action) were declined.

## Still open

- The exact error red: Skyshot's `warn()` is `#ff6b61` / `#a8221b`, the tokens' `err` is `#ff9ba4` /
  `#b0283a`. Both read well; pick one when the next app is aligned.
- Skyshot's note needs the error kind (warning sign, `err`) and amber where it means attention.

Next: Skyfold takes 0.5 (hover tile, `fill`, error rule) in a second round; then the other apps
(ADOPTION.md).

## Windows implementation rules · 0.5.3

These decisions take precedence over the earlier examples. The comparison below is a schematic, with the previous convention on the left.

![Five examples showing the old and new conventions](qt-reference.svg)

| Review | Decision and reason |
|---|---|
| 31 | Resolve measurements, spacing, radii, colour and font stacks in the token adapter. Use the shared scales first, then qt.metrics and qt.type_pt for intermediate Qt steps. Convert once in logical coordinates. This keeps text and hit areas aligned at fractional DPI. |
| 32 | Map Minimize, Maximize and Restore to lit, Close to danger. Pair with the matching edge and ink in the current theme, including neutral Stealth. Draw the signs. Keep the 26 tile separate from the 46 × 32 hit area so Snap remains reachable. |
| 34 | A bare service glyph keeps its hue. On hover use hover_tile.row around the service glyph in the panel, menu and Settings, with the same edge and light reduction. For text-only actions use the row itself. Independent caption controls use single. Skyfold keeps the selection marker visible under the pointer. This separates pointer position from persistent selection. |
| 35 | One primary action per decision. In Skyfold, pre-blend a tint of fill over bg with accent_fg for the icon and label, as in Sync now. Use danger_fill with err for Stop and destructive confirmations. Secondary actions stay plain. Keep the safe alternative as the default for deletion. Use the same colours for glass, painted controls and the browser popup. On switches and check marks pair the quiet track with a solid mark, changing position or shape as well as colour. Keep focus rings, text selection and status distinct. |
| 37 | Measure Settings at the actual content width. Skyfold uses qt.settings_height to fit the active tab and the sidebar. Leave space.s at each screen edge. Keep the header anchored unless the frame would leave the work area. Only the page content scrolls. Use motion.tab_change_ms on tab changes and resize immediately with reduced motion. Recalculate when the screen, width or language changes. |

## Changelog

- Local draft — added Skyfold's active-tab Settings dimensions to match Skyshot Dev. Other apps keep their current dimensions.

- 0.5.3 (local draft) aligns D7, D21, D24 and D26. Adds Qt measurements and contrast pairs.

- 0.5.2 (2026-12-15): D26 caption buttons follow Skyshot (drawn sign, glowing hover tile), no Segoe Fluent
  glyphs, no Windows close red.

- 0.5.1 (2026-12-14): D24 bare glyphs everywhere (no tiles behind icons), D25 English first with translations (Skyfold's German),
  both from the Skyfold session.

- 0.5.0 (2026-12-11): from Skyshot 2.4.0, checked in its code: one glowing hover tile (D21), white words
  on `fill` `#2466c9` and `danger_fill` `#c4302b` (D22), red errors with the warning sign beside amber for
  attention (D23), hover timing (D20), in-use tile and chosen-colour ring, Appearance tab and Size slider,
  Settings by keyboard, one name per command, 24 units to press.

- 0.4.1 (2026-12-06): glass tint corrected to the values Skyshot really uses (132 windows/panels, 150
  note), found while aligning Skyfold.

- 0.4.0 (2026-12-06): third round: D4 stable names, D10 B, D13 Skyshot's drawn glass for all, NOTE A,
  D20 70 ms, final logos (`logos/`); Codex's fixes to 0.3 (bare glyph in tray headers, Stealth vs the
  taskbar badge, note vs result card, corners per element); the owner's description of the note kept in
  `reference/skyshot-notes.md`.
- 0.3.0 (2026-12-06): second round: D3, D7b, D11, D13, D20, logo colours, R-C; Codex's review in codex/.
- 0.2.0 (2026-12-06): decisions D1, D2, D5–D9, D12, D14–D19 applied; Stealth made more readable;
  notifications, Settings, What's new and release notes follow Skyshot.
- 0.1.0 (2026-12-06): first draft from Skyfold 1.3.1, audited against Skyleaf 0.10.1, Skyshot, Skyhome
  0.1 and DisplaySwitch.
