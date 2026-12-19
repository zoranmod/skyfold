/* Skyfold – Safari Bookmarks (Firefox, Chrome, Edge).
 *
 * Keeps one folder, "Safari Bookmarks", the same as your Safari bookmarks in iCloud. The bookmarks come
 * from the Skyfold app on this PC (native messaging host "com.skyfold.bookmarks"), which reads them from
 * iCloud. One-way: the folder is rebuilt from Safari whenever Safari's bookmarks change, so edits made
 * inside it are replaced. Nothing outside that folder is ever touched, and nothing goes back to iCloud.
 */
"use strict";

const HOST = "com.skyfold.bookmarks";
const FOLDER = "Safari Bookmarks";
const EVERY_MINUTES = 30;

function api() {
  return globalThis.browser ?? globalThis.chrome;
}

function hashOf(tree) {
  // FNV-1a over the JSON: enough to tell "changed" from "the same"
  const s = JSON.stringify(tree);
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h.toString(16) + ":" + s.length;
}

function count(tree) {
  let n = 0;
  for (const node of tree) n += node.c ? count(node.c) : 1;
  return n;
}

function safeUrl(u) {
  return typeof u === "string" && /^(?:(?:https?|ftp):\/\/|(?:mailto|file):)/i.test(u);
}

function checkedTree(nodes) {
  if (!Array.isArray(nodes)) throw new Error("unreadable");
  const result = [];
  for (const n of nodes) {
    if (!n || typeof n.t !== "string" || ("c" in n) === ("u" in n)) throw new Error("unreadable");
    if ("c" in n) result.push({ t: n.t, c: checkedTree(n.c) });
    else if (typeof n.u !== "string" || !n.u) throw new Error("unreadable");
    else if (safeUrl(n.u)) result.push({ t: n.t, u: n.u });
  }
  if (nodes.length && !result.length) throw new Error("unreadable");
  return result;
}

async function ourFolder(b, savedId) {
  if (savedId) {
    try {
      const [node] = await b.bookmarks.get(savedId);
      if (node && !node.url && node.title === FOLDER && !node.folderType && !node.unmodifiable) return node;
    } catch (e) {
      // A temporary profile error isn't evidence the user deleted our copy.
      if (!/not found|can't find bookmark|no bookmark|does not exist/i.test(String(e.message))) throw e;
    }
  }
  // With no parentId the browser creates it in Other Bookmarks, including that profile's own root.
  return b.bookmarks.create({ title: FOLDER });
}

async function addAll(b, parentId, nodes, created) {
  for (const n of nodes) {
    if (Array.isArray(n.c)) {
      const f = await b.bookmarks.create({ parentId, title: String(n.t || "Untitled") });
      if (created) created.add(f.id);
      await addAll(b, f.id, n.c);
    } else if (safeUrl(n.u)) {
      const link = await b.bookmarks.create({ parentId, title: String(n.t || n.u), url: n.u });
      if (created) created.add(link.id);
    }
  }
}

async function removeChildren(b, parentId, ids) {
  // Only delete direct children that were in this batch and are still in our folder.
  for (const k of await b.bookmarks.getChildren(parentId)) {
    if (!ids.has(k.id)) continue;
    if (k.url) await b.bookmarks.remove(k.id);
    else await b.bookmarks.removeTree(k.id);
  }
}

// English fallbacks; the browser shows the _locales text for its language (English or German).
const MESSAGES = {
  errorNoBookmarks: "Skyfold hasn't read your Safari bookmarks yet. In Skyfold Settings, turn on Safari bookmarks, then Sync now.",
  // Only portable Skyfold registers the native messaging host; the Microsoft Store edition can't.
  errorNoHost: "This browser can't reach Skyfold. The live connection in Edge, Chrome and Firefox needs the portable " +
    "Skyfold from GitHub. With the Microsoft Store edition, import the bookmarks HTML file from Skyfold Settings, " +
    "Bookmarks, instead.",
  errorTooMany: "Too many Safari bookmarks for the browser connection. Import the HTML file instead.",
  errorUnreadable: "The bookmarks copy is incomplete. Choose Sync now in Skyfold and try again.",
  errorGeneric: "Couldn't update Safari bookmarks. Please try again.",
};

function message(key) {
  try {
    const b = api();
    const text = b && b.i18n && b.i18n.getMessage(key);
    if (text) return text;
  } catch {
    // no i18n here (tests): use English
  }
  return MESSAGES[key];
}

function explain(err) {
  const text = String((err && err.message) || err || "");
  if (/no-bookmarks/.test(text)) return message("errorNoBookmarks");
  if (/native|host|not found|disconnected|No such/i.test(text)) return message("errorNoHost");
  if (text === "too-many") return message("errorTooMany");
  if (text === "unreadable") return message("errorUnreadable");
  // Browser exceptions can include private URLs and titles. Neither display nor store them.
  return message("errorGeneric");
}

let running = null;

async function syncOnce(b = api()) {
  if (running) return running;  // one at a time
  running = (async () => {
    const res = await b.runtime.sendNativeMessage(HOST, { cmd: "bookmarks" });
    if (!res || !res.ok) throw new Error((res && res.error) || "no answer from Skyfold");
    const tree = checkedTree(res.tree);
    const hash = hashOf(tree);
    const st = await b.storage.local.get(["folderId", "hash"]);
    const folder = await ourFolder(b, st.folderId);
    let changed = false;
    if (folder.id !== st.folderId || st.hash !== hash) {
      // Record the folder before creating any links. An interrupted first import must reuse it.
      // A null hash also forces a clean retry if the service worker stops during replacement.
      try {
        await b.storage.local.set({ folderId: folder.id, hash: null });
      } catch (e) {
        if (folder.id !== st.folderId) await b.bookmarks.remove(folder.id);  // only if still empty
        throw e;
      }
      const previous = new Set((await b.bookmarks.getChildren(folder.id)).map((k) => k.id));
      const created = new Set();
      try {
        await addAll(b, folder.id, tree, created);
      } catch (e) {
        await removeChildren(b, folder.id, created);
        throw e;
      }
      await removeChildren(b, folder.id, previous);
      changed = true;
    }
    const status = { folderId: folder.id, hash, updated: res.updated || null, count: count(tree),
                     checked: new Date().toISOString(), error: null };
    await b.storage.local.set(status);
    return { changed, ...status };
  })();
  try {
    return await running;
  } catch (e) {
    await b.storage.local.set({ error: explain(e), checked: new Date().toISOString() });
    throw e;
  } finally {
    running = null;
  }
}

function start() {
  const b = api();
  b.alarms.create("skyfold-sync", { periodInMinutes: EVERY_MINUTES });
  syncOnce(b).catch(() => {});
}

if (typeof module !== "undefined") {
  module.exports = { syncOnce, hashOf, count, explain, FOLDER };  // for the tests (Node)
} else {
  const b = api();
  b.runtime.onInstalled.addListener(start);
  b.runtime.onStartup.addListener(start);
  b.alarms.onAlarm.addListener((a) => { if (a.name === "skyfold-sync") syncOnce(b).catch(() => {}); });
  b.runtime.onMessage.addListener((msg, _sender, reply) => {
    if (msg && msg.cmd === "sync-now") {
      syncOnce(b).then((r) => reply({ ok: true, ...r }), (e) => reply({ ok: false, error: explain(e) }));
      return true;  // the answer comes later
    }
    return false;
  });
}
