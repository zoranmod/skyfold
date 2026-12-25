# How bookmark sync works

Skyfold reads your Safari bookmarks from iCloud and brings them to your browser on Windows. **Safari is only read. Skyfold never adds, changes or deletes a bookmark in Safari by itself.**

<p>
  <img src="screenshots/bookmarks-window.png" width="880" alt="The Bookmarks window: Safari compared with a folder in Edge, with made-up bookmarks">
</p>

## The short version

| Direction | What happens |
|---|---|
| **Safari → a file on your PC** | Skyfold writes `Safari Bookmarks.html`, which Chrome, Edge and Firefox can import. |
| **Safari → your browser, automatically** | The browser extension either keeps a **mirror** folder identical to Safari, or **Smart Sync** adds new Safari bookmarks to a folder you chose. |
| **Browser → browser** | Smart Sync, for example from Edge to Chrome. For both directions, turn it on once for each. |
| **Browser → Safari** | Not automatic. One link at a time can travel in a file that you import on your iPhone or iPad (experimental). |

## What you need

- **For the file:** any version of Skyfold. Turn on **Settings → Bookmarks**, then click **Sync now**.
- **For the automatic ways:** the portable Skyfold from GitHub and its browser extension, version 1.1.0 or newer. The Microsoft Store version of Skyfold can't talk to browser extensions, so use the file there.
- *Access iCloud Data on the Web* must be on in your Apple account settings.

| Browser | Status |
|---|---|
| Microsoft Edge | Tested with made-up bookmarks |
| Google Chrome | Uses the same extension; not yet checked on its own |
| Firefox | Tested with made-up bookmarks. Skyfold brings the copy signed by Mozilla. |
| Brave, Vivaldi, Opera, Opera GX | Can be chosen, not checked yet |

## Install the extension

**Firefox**

1. In Skyfold open **Settings → Bookmarks → Browser extension**, click **Install…** and choose **Firefox**.
2. Firefox opens and asks whether to add *Skyfold – Safari Bookmarks*. Choose **Add**.

Firefox keeps the extension up to date by itself.

**Edge and Chrome**

1. In Skyfold open **Settings → Bookmarks → Browser extension**, click **Install…** and choose **Edge or Chrome**. The folder with the extension opens and its path is copied.
2. In the browser open `edge://extensions` or `chrome://extensions` and turn on **Developer mode**.
3. Click **Load unpacked**, paste the path and choose the folder.

Skyfold renews the folder when it updates itself; restart the browser afterwards. The browser may remind you at times that a developer-mode extension is on. In Edge you can also use [Edge Add-ons](https://microsoftedge.microsoft.com/addons/detail/ggcdepiimncfgfelhikkbjpdfikmfhdj). New versions arrive there later, and version 1.0.0 can only keep the mirror folder. Use one of the two, not both.

## Choose one way for each browser profile

### 1. The mirror: a folder identical to Safari

This is what the extension does on its own. It makes a folder called **Safari Bookmarks** (in Edge under *Other favorites*) with the same folders and the same order as Safari.

- Renames, moves and deletions in Safari show up too.
- When Safari changes, **everything inside that folder is replaced**. Keep your own bookmarks somewhere else.
- The extension looks for a new copy every 30 minutes, when the browser starts, and when you click **Update now**.

### 2. A connected folder with Smart Sync (preview)

Choose this if you want Safari's new bookmarks next to your own.

1. Click the extension's icon and choose **Manage a folder in Skyfold**. Name the profile, pick a folder and click **Connect folder**. Start with a small test folder and [export a backup](#before-you-start) first.
2. In the tray panel open **Bookmarks → Compare**. Put **Safari** on the left and your browser on the right.
3. Bookmarks that exist on one side only are listed. Tick the ones you want and choose **Review changes**. Smart Sync doesn't copy what was already there before you turned it on.
4. Click **Smart Sync** and choose what it may do:

<p>
  <img src="screenshots/bookmarks-smart.png" width="880" alt="Turning on Smart Sync from Safari to a folder in Edge">
</p>

| Choice | What travels from Safari to the browser |
|---|---|
| **New bookmarks only** | New links, up to 25 at a time. |
| **New bookmarks, edits and deletions** | New links, and later changes to the links that Smart Sync itself added. |

While a folder is connected, the mirror is paused in that profile.

## When does a change arrive?

Skyfold reads Safari **every 6 hours and when you click Sync now**. The browser checks in with Skyfold about **once a minute** while it is running.

| In Safari you… | In the browser (Smart Sync) |
|---|---|
| add a bookmark | It is added after the next read of Safari. With **Sync now** that is usually a minute or two. |
| change a title or an address | It is changed after **two reads in a row** show the same edit. That can take up to 12 hours, or two *Sync now*. |
| delete a bookmark | It is removed after it has been gone for **at least 24 hours and three reads**. |
| move a bookmark to another folder | Nothing. Smart Sync puts everything into the one folder you connected. |

iCloud itself can take a while to pass on a change from your iPhone, iPad or Mac.

## When Smart Sync waits for you

It would rather leave a bookmark for you to decide than guess. It doesn't act by itself when

- more than 25 new bookmarks appear at once,
- the same address exists more than once,
- an address that was edited or deleted earlier comes back (an Apple device can report an old copy again),
- a new link has the same name as another one in the same Safari folder,
- **more than 5 links, or more than a quarter** of those it looks after, disappear within a day. They stay in the browser, and the window says how many,
- you edited, moved or deleted the browser's copy yourself. Your version stays, and Smart Sync no longer touches it.

Open **Compare** to see these and choose.

## Edit, undo and restore

- In a browser profile, right-click a bookmark, or double-click it, to edit it. **Save** sends the change to the browser at its next check. Deleting asks first.
- **Duplicates** lists addresses that appear more than once.
- **History & undo** shows every change and takes it back.
- Choose your browser on the left, then **Backups**: up to ten earlier versions of the connected folder, to bring back missing bookmarks.

<p>
  <img src="screenshots/bookmarks-history.png" width="880" alt="History and undo: the last changes with their state">
</p>

## Why not both ways?

We tried. In tests on a real account, bookmarks written to iCloud arrived in Safari, but later some appeared twice. One duplicate also appeared after an edit made on an iPhone, without Skyfold writing anything. Most likely an Apple device reports its old copy again. We haven't proven which one. Until we can prevent that, Skyfold doesn't write to Safari. The details are in the [protocol notes](bookmarks-protocol.md).

What you can do today is send **one new link** to your iPhone or iPad with **Bookmarks → iPhone & iPad**. Skyfold saves a small file to iCloud Drive and you import it once in Safari. Read the [steps and limits](favorites.md) first.

## Before you start

- Export your browser's bookmarks to an HTML file, so you have a copy of your own.
- If your browser syncs bookmarks through its own account, changes made here travel to your other PCs too.
- Deleted bookmarks, tab groups and the Reading List are left out.
- **Disconnect folder**, turning Bookmarks off, changing the Apple account and signing out clear Skyfold's bookmark history and backups on this PC. The bookmarks in your browser stay.
- Everything stays on your PC. The extension makes no internet connections. Firefox itself looks for new versions of it on Skyfold's website. See its [privacy policy](../extension/PRIVACY.md).

## Something isn't right?

| You see | Try this |
|---|---|
| The browser isn't offered in Compare | Click the extension's icon and connect a folder. This needs version 1.1.0 or newer. |
| Nothing new arrives | Click **Sync now** in Skyfold, wait until it finishes, then **Refresh** in the Bookmarks window. The browser must be running. |
| *Check in browser* in the history | Look in the browser whether the change is there before you try it again. |
| The extension says it can't reach Skyfold | Start the portable Skyfold once, then restart the browser. |

Still stuck? [Open an issue](https://github.com/zoranmod/skyfold/issues). Please don't post your real bookmarks.
