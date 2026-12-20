// Node test of the extension's sync logic against a fake browser bookmarks API (run by
// tests/test_extension.py). Plain asserts, no test framework needed.
"use strict";
const assert = require("assert");
const ext = require("../extension/background.js");

function fakeBrowser(answers, otherId = "unfiled_____") {
  let next = 100;
  const nodes = new Map();
  const add = (n) => { nodes.set(n.id, n); return n; };
  const root = add({ id: "root________", children: [] });
  for (const id of ["menu________", "toolbar_____", otherId]) {
    const n = add({ id, parentId: root.id, title: id, children: [] });
    root.children.push(n);
  }
  const mine = add({ id: "own1", parentId: otherId, title: "My own", url: "https://mine.example/" });
  nodes.get(otherId).children.push(mine);
  const store = {};
  const removeFrom = (n) => { const p = nodes.get(n.parentId); p.children = p.children.filter((c) => c.id !== n.id); };
  const drop = (n) => { (n.children || []).forEach(drop); nodes.delete(n.id); };
  return {
    nodes,
    runtime: { sendNativeMessage: async (host, msg) => {
      assert.strictEqual(host, "com.skyfold.bookmarks");
      assert.deepStrictEqual(msg, { cmd: "bookmarks" });
      return answers.shift();
    } },
    storage: { local: { get: async (keys) => Object.fromEntries(keys.map((k) => [k, store[k]])),
                        set: async (o) => Object.assign(store, o) } },
    bookmarks: {
      getTree: async () => { throw new Error("Creating the mirror must not read the user's bookmarks"); },
      get: async (id) => { if (!nodes.has(id)) throw new Error("not found"); return [nodes.get(id)]; },
      getChildren: async (id) => [...(nodes.get(id).children || [])],
      create: async ({ parentId = otherId, title, url }) => {
        const n = add({ id: "n" + next++, parentId, title, ...(url ? { url } : { children: [] }) });
        nodes.get(parentId).children.push(n);
        return n;
      },
      remove: async (id) => {
        const n = nodes.get(id);
        assert.ok(n.url || !n.children.length);
        removeFrom(n);
        nodes.delete(id);
      },
      removeTree: async (id) => { const n = nodes.get(id); removeFrom(n); drop(n); },
    },
  };
}

const tree = [
  { t: "Favorites", c: [{ t: "One", u: "https://one.example/" }, { t: "Work", c: [{ t: "Two", u: "https://two.example/" }] }] },
  { t: "Bad", u: "javascript:alert(1)" },
];

(async () => {
  const b = fakeBrowser([
    { ok: true, updated: "2026-11-18T16:00:00+00:00", tree },
    { ok: true, updated: "2026-11-18T17:00:00+00:00", tree },
    { ok: true, updated: "2026-11-18T18:00:00+00:00", tree: [{ t: "Only", u: "https://only.example/" }] },
    { ok: false, error: "no-bookmarks" },
  ]);
  const first = await ext.syncOnce(b);
  assert.ok(first.changed);
  assert.strictEqual(first.count, 2);  // only the links actually accepted by the browser
  const other = b.nodes.get("unfiled_____");
  const folder = other.children.find((c) => c.title === ext.FOLDER);
  assert.ok(folder, "the Safari Bookmarks folder is under Other Bookmarks");
  assert.deepStrictEqual(folder.children.map((c) => c.title), ["Favorites"]);  // no javascript: link
  assert.deepStrictEqual(folder.children[0].children.map((c) => c.title), ["One", "Work"]);

  const second = await ext.syncOnce(b);  // nothing changed in Safari: nothing touched
  assert.strictEqual(second.changed, false);
  assert.strictEqual(other.children.find((c) => c.title === ext.FOLDER).id, folder.id);

  const third = await ext.syncOnce(b);  // changed: the folder's content is replaced, nothing else
  assert.ok(third.changed);
  assert.deepStrictEqual(folder.children.map((c) => c.title), ["Only"]);
  assert.ok(b.nodes.has("own1"), "the user's own bookmark next to the folder is untouched");

  await assert.rejects(ext.syncOnce(b));
  const st = await b.storage.local.get(["error"]);
  assert.match(st.error, /turn on Safari bookmarks/);
  assert.ok(b.nodes.has(folder.id), "a failed update leaves the folder as it was");
  // Browsers choose their default Other Bookmarks parent. A synced/profile-specific id can differ.
  const chromium = fakeBrowser([{ ok: true, tree }], "profile-specific-other");
  const fresh = await ext.syncOnce(chromium);
  assert.strictEqual(chromium.nodes.get(fresh.folderId).parentId, "profile-specific-other");
  assert.ok(chromium.nodes.has("own1"));

  const old = { ok: true, tree: [{ t: "Saved", u: "https://saved.example/" }] };
  const replacement = { ok: true, tree: [{ t: "Folder", c: [
    { t: "First", u: "https://first.example/" }, { t: "Last", u: "https://last.example/" },
  ] }] };
  const retry = fakeBrowser([old, replacement, replacement]);
  const saved = await ext.syncOnce(retry);
  const copy = retry.nodes.get(saved.folderId);
  const create = retry.bookmarks.create;
  retry.bookmarks.create = async (n) => {
    if (n.title === "Last") throw new Error("unexpected failure with https://private.example/");
    return create(n);
  };
  await assert.rejects(ext.syncOnce(retry));
  assert.deepStrictEqual(copy.children.map((c) => c.title), ["Saved"]);
  assert.doesNotMatch((await retry.storage.local.get(["error"])).error, /private\.example/);
  retry.bookmarks.create = create;
  await ext.syncOnce(retry);
  assert.deepStrictEqual(copy.children.map((c) => c.title), ["Folder"]);
  assert.strictEqual(copy.children[0].children.length, 2);

  const broken = fakeBrowser([old, { ok: true }, { ok: true, tree: [{ t: "missing URL" }] },
                              { ok: true, tree: [] }]);
  const original = broken.nodes.get((await ext.syncOnce(broken)).folderId);
  for (let i = 0; i < 2; i++) {
    await assert.rejects(ext.syncOnce(broken));
    assert.deepStrictEqual(original.children.map((c) => c.title), ["Saved"]);
  }
  await ext.syncOnce(broken);
  assert.deepStrictEqual(original.children, []);

  const temporary = fakeBrowser([old, replacement, replacement]);
  const stable = (await ext.syncOnce(temporary)).folderId;
  const get = temporary.bookmarks.get;
  temporary.bookmarks.get = async () => { throw new Error("Profile temporarily busy"); };
  await assert.rejects(ext.syncOnce(temporary));
  temporary.bookmarks.get = get;
  assert.strictEqual((await ext.syncOnce(temporary)).folderId, stable);
  assert.strictEqual(temporary.nodes.get("unfiled_____").children.length, 2);

  // An interrupted first import leaves one discoverable folder, never a second copy on retry.
  const firstAttempt = fakeBrowser([replacement, replacement]);
  const create2 = firstAttempt.bookmarks.create;
  firstAttempt.bookmarks.create = async (n) => {
    if (n.title === "Last") throw new Error("Interrupted");
    return create2(n);
  };
  await assert.rejects(ext.syncOnce(firstAttempt));
  firstAttempt.bookmarks.create = create2;
  await ext.syncOnce(firstAttempt);
  assert.strictEqual(firstAttempt.nodes.get("unfiled_____").children.length, 2);

  const renamed = fakeBrowser([old, replacement]);
  const personal = renamed.nodes.get((await ext.syncOnce(renamed)).folderId);
  personal.title = "My own copy";
  const otherCopy = await ext.syncOnce(renamed);
  assert.notStrictEqual(otherCopy.folderId, personal.id);
  assert.strictEqual(personal.children[0].title, "Saved");
  assert.ok(renamed.nodes.has("own1"));

  // If the service worker disappears, the popup must not leave its only button disabled.
  const status = { append: (n) => { status.last = n; } };
  const button = { addEventListener: (event, listener) => { button.click = listener; } };
  const popup = require("fs").readFileSync(require.resolve("../extension/popup.js"), "utf8");
  require("vm").runInNewContext(popup, {
    document: { getElementById: (id) => id === "status" ? status : button, createElement: () => ({}) },
    browser: { storage: { local: { get: async () => ({}) } },
               runtime: { sendMessage: async () => { throw new Error("Disconnected"); } } },
  });
  await button.click();
  assert.strictEqual(button.disabled, false);
  assert.match(status.last.textContent, /try again/);
  await require("./extension_organizer.js")();
  console.log("extension sync: ok");
})().catch((e) => { console.error(e); process.exit(1); });
