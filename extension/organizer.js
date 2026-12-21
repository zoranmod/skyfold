/* Optional, user-selected browser folder. The host journals the plan and backs up
 * changes. This extension re-checks each operation against the live browser. */
"use strict";

const Organizer = (() => {
  const browsers = ["Edge", "Chrome", "Firefox", "Brave", "Vivaldi", "Opera", "Opera GX", "Chromium"];
  const token = v => typeof v === "string" && /^[0-9a-f]{32}$/.test(v);
  const ownerId = v => typeof v === "string" && /^[0-9a-f]{64}$/.test(v);
  const random = () => crypto.randomUUID().replaceAll("-", "");
  const text = (v, n) => typeof v === "string" && v.length <= n && !v.includes("\0");
  const id = v => text(v, 128) && v.length > 0;
  const stamp = n => String(n.dateAdded ?? "");
  const errorKeys = { account: "accountMismatch", stale: "changedFolder", invalid: "folderUnsupported",
    "too-many": "folderTooLarge", unavailable: "checkSkyfold", unknown: "checkResult",
    permission: "allowSharing" };
  class Stop extends Error {
    constructor(code) {
      super("Organizer paused");
      this.key = Object.hasOwn(errorKeys, code) ? errorKeys[code] : "checkSkyfold";
    }
  }
  function requireSafe(value, code = "stale") {
    if (!value) throw new Stop(code);
  }

  function web(url) {
    if (!text(url, 8192) || !/^https?:\/\//i.test(url) || /[\x00-\x20\x7f]/.test(url)) return false;
    try {
      const u = new URL(url);
      return !u.username && !u.password && !!u.hostname && !url.includes("\\") && u.port !== "0";
    } catch { return false; }
  }

  function mirror(n, savedId) {
    return n.id === savedId || n.title === "Safari Bookmarks";
  }

  // Enumerate only known personal roots. Do not guess from localized titles,
  // or pick a default when a browser exposes multiple "Other" destinations.
  function personal(roots) {
    if (roots.length !== 1 || !Array.isArray(roots[0]?.children)) return null;
    const top = roots[0], ff = top.id === "root________";
    if (!ff && top.id !== "0") return null;
    const roles = new Map(ff
      ? [["toolbar_____", "bookmarks-bar"], ["menu________", "menu"], ["unfiled_____", "other"],
         ["mobile______", "mobile"]]
      : [["1", "bookmarks-bar"], ["2", "other"], ["3", "mobile"]]);
    const selected = new Map();
    for (const folder of top.children) {
      const role = (!ff && folder.folderType) || roles.get(folder.id);
      if (!role || ![...roles.values()].includes(role) || folder.unmodifiable) continue;
      if (folder.parentId !== top.id || !id(folder.id) || !Array.isArray(folder.children) ||
          selected.has(role)) return null;
      selected.set(role, folder);
    }
    if (!selected.has("other") || !selected.has("bookmarks-bar") || (ff && !selected.has("menu"))) return null;
    // Pin the set of browser roots. A profile change is never an empty folder.
    const signature = JSON.stringify([...selected].map(([role, n]) => [role, n.id]).sort());
    const children = [...selected.values()].map(n => ({ ...n, parentId: "@all", folderType: undefined }));
    return { signature, children, defaultFolder: selected.get("other").id };
  }

  // Called only from the user's folder picker. This list never leaves the popup.
  function choices(roots, savedId) {
    const options = [];
    const whole = personal(roots);
    if (whole) options.push({ id: "@all", stamp: whole.signature });
    function visit(n, path, depth) {
      if (!n || n.url != null || n.type === "separator" || n.unmodifiable || mirror(n, savedId)) return;
      const parts = depth ? [...path, n.title || "…"] : path;
      if (depth > 1 && !n.folderType && text(n.title, 256) && id(n.id)) {
        options.push({ id: n.id, stamp: stamp(n), name: parts.join(" / "),
                       label: parts.at(-1) + " — " + path.join(" / ") });
      }
      for (const child of n.children || []) visit(child, parts, depth + 1);
    }
    for (const root of roots) visit(root, [], 0);
    return options;
  }

  function link(n) {
    return n && !n.unmodifiable && !n.folderType && (!n.type || n.type === "bookmark") && web(n.url);
  }

  async function read(b, p, savedId) {
    // Even for "all", only user roots are included. The synthetic root is
    // never passed to the browser's write API.
    let root, defaultFolder;
    if (p.root === "@all") {
      const whole = personal(await b.bookmarks.getTree());
      requireSafe(whole && whole.signature === p.stamp);
      defaultFolder = whole.defaultFolder;
      root = { id: p.root, children: whole.children, title: b.i18n?.getMessage("allFolders") || "All folders" };
    } else {
      [root] = await b.bookmarks.getSubTree(p.root);
      requireSafe(root && root.id === p.root && stamp(root) === p.stamp && !root.folderType &&
        Array.isArray(root.children) && text(root.title, 256) && root.url == null);
      await checkParent(b, root, savedId);
    }
    const items = [], folders = new Set(), links = new Map(), seen = new Set([root.id]);
    if (!defaultFolder) folders.add(root.id);
    collect(root.children, root.id, 1);
    requireSafe(!defaultFolder || folders.has(defaultFolder));
    return { items, links, folders, scope: root.title, defaultFolder };

    function collect(nodes, parentId, level) {
      requireSafe(level <= 128, "invalid");
      for (const n of nodes) {
        requireSafe(id(n.id) && !seen.has(n.id) && n.parentId === parentId);
        seen.add(n.id);
        if (n.unmodifiable || n.folderType || n.type === "separator") continue;
        const folder = n.url == null && (!n.type || n.type === "folder");
        if (folder) {
          requireSafe(Array.isArray(n.children));
          if (mirror(n, savedId)) continue;
          folders.add(n.id);
        } else if (!link(n)) continue;
        requireSafe(text(n.title, 1024) && text(stamp(n), 128) &&
          Number.isSafeInteger(n.index) && n.index >= 0, "invalid");
        const row = { id: n.id, folder: parentId, title: n.title, url: folder ? "" : n.url,
                      index: n.index, stamp: stamp(n) };
        items.push(row);
        if (folder) collect(n.children, n.id, level + 1);
        else links.set(n.id, row);
      }
    }
  }

  async function checkParent(b, root, savedId) {
    // Recheck ancestors too. Moving a chosen folder into the mirror must not
    // turn a future import into a source of organizer actions.
    let parent = root, depth = 0;
    while (parent) {
      requireSafe(!parent.unmodifiable && !mirror(parent, savedId) && depth <= 128);
      if (!parent.parentId) break;
      const key = parent.parentId;
      [parent] = await b.bookmarks.get(key);
      requireSafe(parent && parent.id === key);
      depth++;
    }
    requireSafe(depth >= 2);

  }

  // Leave room for metadata and UTF-8 escaping by the browser.
  function chunks(items) {
    const encoder = new TextEncoder();
    let size = 0, part = [];
    const parts = [part];
    for (const item of items) {
      const bytes = encoder.encode(JSON.stringify(item)).length + 1;
      requireSafe(bytes < 240 * 1024, "too-many");
      if (size + bytes > 240 * 1024) {
        part = [];
        parts.push(part);
        size = 0;
      }
      part.push(item);
      size += bytes;
    }
    return parts;
  }

  async function canShare(b) {
    if (!b.runtime.getBrowserInfo) return true; // Chromium has no Mozilla data consent API.
    const permissions = await b.permissions.getAll();
    // Older Firefox still requires the explicit Connect folder action.
    return !("data_collection" in permissions) || permissions.data_collection.includes("bookmarksInfo");
  }

  // One short-lived host process per exchange, not one process per chunk.
  // No automatic fallback after a port failure: the last command may have run.
  async function exchange(b, task) {
    if (!b.runtime.connectNative) return task(b);
    let port, pending, ended = false;
    function end() {
      ended = true;
      pending?.reject(new Stop("unavailable"));
    }
    function sendNativeMessage(host, msg) {
      if (!port) {
        port = b.runtime.connectNative(host);
        port.onDisconnect.addListener(() => {
          void b.runtime.lastError;
          end();
        });
        port.onMessage.addListener(response => {
          if (pending && response?.requestId === pending.id) pending.resolve(response);
          else end();
        });
      }
      requireSafe(!ended && !pending, "unavailable");
      const id = random(), timer = setTimeout(end, 30000);
      return new Promise((resolve, reject) => {
        pending = { id, resolve, reject };
        port.postMessage({ ...msg, requestId: id });
      }).finally(() => { clearTimeout(timer); pending = null; });
    }
    try {
      return await task({ bookmarks: b.bookmarks, storage: b.storage, i18n: b.i18n, runtime: { sendNativeMessage },
                          consent: () => canShare(b) });
    } finally {
      try { port?.disconnect(); } catch { /* Already closed by the host. */ }
    }
  }

  async function request(b, p, op, extra = {}) {
    if (op !== "disconnect") requireSafe(await (b.consent ? b.consent() : canShare(b)), "permission");
    let response;
    try {
      response = await b.runtime.sendNativeMessage("com.skyfold.bookmarks", {
        cmd: "organizer", op, profile: p.profile, root: p.root, owner: p.owner, ...extra
      });
    } catch { throw new Stop("unavailable"); }
    requireSafe(response?.ok === true, response?.error || "unavailable");
    requireSafe(ownerId(response.owner) && (!p.owner || response.owner === p.owner), "account");
    return response;
  }

  async function upload(b, p, data, pull) {
    const { browser, label } = p, { scope, items } = data;
    requireSafe(items.length <= 100000, "too-many");
    const parts = chunks(items), total = parts.length, batch = random();
    requireSafe(total <= 256, "too-many");
    let actions = [];
    for (const [part, chunk] of parts.entries()) {
      const res = await request(b, p, "snapshot", {
        batch, browser, label, scope, total, part, items: chunk, ...(pull ? {} : { pull: false }),
        ...(data.defaultFolder ? { defaultFolder: data.defaultFolder } : {})
      });
      if (res.actions !== undefined) {
        requireSafe(Array.isArray(res.actions) && res.actions.length <= 5 &&
          (!res.actions.length || pull && part === total - 1), "invalid");
        actions = res.actions;
      }
    }
    return actions;
  }

  // The browser stores an address in its canonical form (e.g. "Über" as "%C3%9Cber").
  function href(url) {
    try { return new URL(url).href; } catch { return url; }
  }

  function matches(row, expected) {
    return row && expected && row.id === expected.id && row.stamp === expected.stamp &&
      (row.url === expected.url || href(row.url) === href(expected.url)) &&
      row.title === expected.title && row.folder === expected.folder;
  }

  async function apply(b, p, savedId, action) {
    const { kind, before, after } = action;
    let sent = false;
    try {
      const now = await read(b, p, savedId);
      const add = kind === "add", remove = kind === "delete";
      requireSafe(add || remove || kind === "update", "invalid");
      if (add) requireSafe(before === null && after?.id === "" && after.stamp === "", "invalid");
      else requireSafe(before && matches(now.links.get(before.id), before));
      if (remove) requireSafe(after === null, "invalid");
      else {
        requireSafe(after && web(after.url) && text(after.title, 1024) && now.folders.has(after.folder) &&
          (add || after.id === before.id && after.stamp === before.stamp), "invalid");
        // A reviewed Undo of an explicit deletion can restore an intentional
        // duplicate, at its previous index. Never infer this from the URL.
        const restore = add && action.restore === true && Number.isSafeInteger(after.index) && after.index >= 0;
        if (!restore && (add || before.url !== after.url)) {
          const target = new URL(after.url).href;
          for (const other of now.links.values()) {
            requireSafe(other.id === before?.id || new URL(other.url).href !== target);
          }
        }
      }

      let item = null;
      sent = true;
      if (remove) {
        await b.bookmarks.remove(before.id);
        // A missing entry in a subtree alone could have been moved elsewhere.
        const result = await b.bookmarks.get(before.id).catch(e => {
          if (!/not found|can't find bookmark|no bookmark|does not exist/i.test(String(e.message))) throw e;
          return [];
        });
        requireSafe(Array.isArray(result) && !result.length);
      } else {
        const fields = { title: after.title, url: after.url };
        let key, added;
        if (add) {
          let index = Number.isSafeInteger(after.index) && after.index >= 0 ? after.index : null;
          if (index !== null && b.bookmarks.getChildren) {
            // An Undo restores at the old place. Other removals since then may have shortened the folder.
            index = Math.min(index, (await b.bookmarks.getChildren(after.folder)).length);
          }
          added = await b.bookmarks.create({ ...fields, parentId: after.folder,
            ...(index !== null ? { index } : {}) });
          key = added.id;
        } else {
          key = before.id;
          if (before.title !== after.title || before.url !== after.url) {
            await b.bookmarks.update(key, fields);
          }
          if (before.folder !== after.folder) {
            const interim = await read(b, p, savedId);
            requireSafe(matches(interim.links.get(key), { ...before, ...fields }) &&
              interim.folders.has(after.folder));
            await b.bookmarks.move(key, { parentId: after.folder });
          }
        }
        const final = await read(b, p, savedId);
        item = final.links.get(key);
        requireSafe(matches(item, { ...after, id: key, stamp: add ? stamp(added) : before.stamp }));
      }
      return { result: "ok", item };
    } catch {
      return { result: sent ? "unknown" : "stale", item: null };
    }
  }

  async function connect(b, form, folderId) {
    const { browser, label, root, stamp } = form;
    requireSafe(browsers.includes(browser) && id(root) && text(label, 80) && label.trim() &&
      text(stamp, root === "@all" ? 1024 : 128), "invalid");
    const p = { profile: random(), owner: "", root, browser, label: label.trim(), stamp };
    await read(b, p, folderId);
    p.owner = (await request(b, p, "check")).owner;
    // Pin profile and owner before any data leaves this browser.
    await b.storage.local.set({ organizer: p, organizerStatus: null });
  }

  async function sync(b, p, folderId) {
    requireSafe(p && id(p.root) && token(p.profile) && ownerId(p.owner) &&
      browsers.includes(p.browser) && text(p.label, 80), "account");
    await request(b, p, "check");
    let data = await read(b, p, folderId);
    const actions = await upload(b, p, data, true);
    if (actions.length) {
      let failure;
      const seen = new Set();
      try {
        for (const [index, action] of actions.entries()) {
          requireSafe(token(action?.token) && !seen.has(action.token), "invalid");
          seen.add(action.token);
          const result = await apply(b, p, folderId, action);
          await request(b, p, "ack", { token: action.token, ...result });
          if (result.result !== "ok") {
            // The host accepted the failure. It can also mark the untouched
            // tail as unsent. A lost ACK stops here without retransmission.
            for (const untouched of actions.slice(index + 1)) {
              requireSafe(token(untouched?.token) && !seen.has(untouched.token), "invalid");
              seen.add(untouched.token);
              await request(b, p, "ack", { token: untouched.token, result: "stale", item: null });
            }
            throw new Stop(result.result);
          }
        }
      } catch (e) { failure = e; }
      // Never request another batch when confirming a partially completed one.
      data = await read(b, p, folderId);
      await upload(b, p, data, false);
      if (failure) throw failure;
    }
    const status = { count: data.links.size, checked: new Date().toISOString(), error: null };
    await b.storage.local.set({ organizerStatus: status });
    return { organizer: true, ...status };
  }

  async function disconnect(b, p) {
    let detached = false;
    try {
      await request(b, p, "disconnect");
      detached = true;
    } catch {
      // A missing host or changed account must not trap the user in sharing mode.
    }
    // Leave the old mirror paused. Never erase its folder or any browser data.
    await b.storage.local.set({ organizer: null, organizerStatus: null, mirrorPaused: true });
    return { detached };
  }

  return {
    connect: (b, ...args) => exchange(b, channel => connect(channel, ...args)),
    sync: (b, ...args) => exchange(b, channel => sync(channel, ...args)),
    disconnect: (b, ...args) => exchange(b, channel => disconnect(channel, ...args)),
    choices, browsers, canShare, Stop
  };
})();

if (typeof module !== "undefined") module.exports = Organizer;
