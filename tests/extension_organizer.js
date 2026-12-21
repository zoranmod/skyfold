// Browser organizer tests also run through tests/test_extension.py, without any profile or network.
"use strict";
const assert = require("node:assert/strict");
const bridge = require("../extension/organizer.js");
const extension = require("../extension/background.js");

function fixture() {
  let next = 500, owner = "a".repeat(64), batch = [];
  const st = { folderId: "copy" }, calls = [], nodes = new Map();
  function put(id, parentId, title, url, additional = {}) {
    const n = { id, parentId, title, dateAdded: next++, ...additional };
    if (url) n.url = url;
    nodes.set(id, n);
    return n;
  }
  put("root", null, "");
  put("bar", "root", "Favourites");
  put("mine", "bar", "Outside", "https://example.invalid/");
  put("copy", "bar", "Renamed mirror");
  put("sub", "copy", "Nested");
  put("managed", "bar", "Employer", null, { unmodifiable: "managed" });
  put("pick", "bar", "Projects");
  put("link", "pick", "My link", "https://example.invalid/");
  put("nested", "pick", "Work");
  put("private", "pick", "Local", "file:///test");
  put("unsafe", "pick", "Danger", "javascript:alert(1)");
  put("sensitive", "pick", "Private", "https://alice:secret@example.invalid/");
  put("sep", "pick", "", null, { type: "separator" });
  function tree(id, index = 0) {
    const n = nodes.get(id);
    assert.ok(n);
    const out = { ...n, index };
    if (!n.url && n.type !== "separator") {
      out.children = [...nodes.values()].filter(x => x.parentId === id).map((child, i) => tree(child.id, i));
    }
    return out;
  }
  const b = {
    calls, nodes, st, put, tree,
    reply: () => [],
    switchAccount() { owner = "b".repeat(64); },
    alarms: { async create(_, opts) { b.interval = opts.periodInMinutes; } },
    storage: { local: {
      get: async keys => Object.fromEntries(keys.map(k => [k, structuredClone(st[k])])),
      set: async updates => { Object.assign(st, structuredClone(updates)); }
    } },
    runtime: { async sendNativeMessage(host, msg) {
      assert.equal(host, "com.skyfold.bookmarks");
      calls.push(msg);
      assert.equal(msg.cmd, "organizer");
      if (msg.owner !== owner && !(msg.op === "check" && msg.owner === "")) return { ok: false, error: "account" };
      if (msg.op === "snapshot") {
        assert.ok(Buffer.byteLength(JSON.stringify(msg)) < 256 * 1024);
        if (!msg.part) batch = [];
        batch.push(...msg.items);
        if (msg.part + 1 === msg.total && msg.pull !== false) {
          const actions = b.reply(batch).map((act, i) => ({ token: String(i + 1).repeat(32), ...act }));
          b.reply = () => [];
          return { ok: true, owner, actions };
        }
      }
      return { ok: true, owner };
    } },
    bookmarks: {
      async getTree() { throw Error("Only the picker may read all browser folders"); },
      async getSubTree(id) { assert.equal(id, "pick"); return [tree(id)]; },
      async get(id) { if (!nodes.has(id)) throw Error("Bookmark not found"); return [{ ...nodes.get(id) }]; },
      async create({parentId, title, url, index}) {
        b.insertIndex = index;
        return put("new" + next, parentId, title, url);
      },
      async update(id, fields) { return Object.assign(nodes.get(id), fields); },
      async move(id, dest) { return Object.assign(nodes.get(id), dest); },
      async remove(id) { assert.ok(nodes.get(id).url); nodes.delete(id); }
    }
  };
  b.connect = () => extension.configure(b, { cmd: "connect", form: {
    browser: "Edge", label: " Personal ", root: "pick", stamp: String(nodes.get("pick").dateAdded)
  } });
  b.refresh = () => extension.syncOnce(b);
  b.acks = () => calls.filter(m => m.op === "ack");
  b.snapshots = () => calls.filter(m => m.op === "snapshot");
  return b;
}

const create = (url = "https://fresh.invalid/") => ({
  kind: "add", before: null, after: { title: "New", folder: "pick", url, id: "", stamp: "", index: -1 }
});
const remove = before => ({ kind: "delete", before, after: null });

async function testConnector() {
  const b = fixture();
  assert.deepEqual(bridge.choices([b.tree("root")], "copy").map(n => n.id), ["pick", "nested"]);
  await b.connect();
  const p = b.st.organizer;
  assert.equal(p.label, "Personal");
  assert.match(p.profile, /^[0-9a-f]{32}$/);
  assert.equal(b.interval, 1);
  const chunk = b.snapshots()[0];
  assert.deepEqual(chunk.items.map(r => r.id), ["link", "nested"]);
  assert.equal(chunk.items[1].url, "");
  assert.equal(chunk.scope, "Projects");
  assert.equal(chunk.owner, p.owner);
  b.reply = ([before]) => [{ kind: "update", before, after: { ...before, title: "New name",
    folder: "nested", url: "https://updated.invalid/" } }, create()];
  await b.refresh();
  assert.deepEqual(b.acks().map(m => m.result), ["ok", "ok"]);
  assert.equal(b.nodes.get("link").parentId, "nested");
  assert.equal(b.nodes.get("link").title, "New name");
  assert.equal(b.snapshots().at(-1).pull, false);
  assert.equal(b.st.organizerStatus.count, 2);
  assert.equal(b.nodes.get("mine").title, "Outside");
  b.reply = rows => [remove(rows.find(n => n.id === "link"))];
  await b.refresh();
  assert.ok(!b.nodes.has("link"));
  assert.equal(b.acks().at(-1).result, "ok");
  assert.equal(b.acks().at(-1).item, null);
  await extension.configure(b, { cmd: "disconnect", profile: p.profile });
  assert.equal(b.calls.at(-1).op, "disconnect");
  assert.equal(b.st.mirrorPaused, true);
  const n = b.calls.length;
  await b.refresh();
  assert.equal(b.calls.length, n);
  await b.connect();
  assert.notEqual(p.profile, b.st.organizer.profile);
  b.switchAccount();
  const count = b.snapshots().length;
  await assert.rejects(b.refresh(), bridge.Stop);
  assert.equal(b.st.organizerStatus.error, "accountMismatch");
  assert.equal(b.snapshots().length, count, "owner change checked before sharing data");
  const detached = await extension.configure(b, {cmd:"disconnect", profile:b.st.organizer.profile});
  assert.equal(detached.detached, false);
  assert.equal(b.st.organizer, null);
  assert.equal(b.st.mirrorPaused, true);
}

async function testBoundaries() {
  for (const patch of [{ parentId: "copy" }, { parentId: "sub" }, { title: "Safari Bookmarks" },
                       { dateAdded: 0 }, { unmodifiable: "managed" }, { folderType: "other" }]) {
    const b = fixture();
    await b.connect();
    Object.assign(b.nodes.get("pick"), patch);
    await assert.rejects(b.refresh(), bridge.Stop);
    assert.equal(b.snapshots().length, 1);
  }

  for (const edit of [
    before => remove({ ...before, id: "mine" }),
    before => remove({ ...before, id: "nested" }),
    before => remove({ ...before, stamp: "555555" }),
    before => remove({ ...before, title: "stale" }),
    before => ({ kind: "update", before, after: { ...before, folder: "bar" } }),
    () => create("file:///private"), () => create("https://example.invalid"),
    () => create("https://alice:secret@example.invalid/"),
    () => create("javascript:alert(1)")
  ]) {
    const b = fixture();
    await b.connect();
    b.reply = rows => [edit(rows[0]), create()];
    await assert.rejects(b.refresh(), bridge.Stop);
    assert.deepEqual(b.acks().map(m => m.result), ["stale", "stale"]);
    assert.ok(b.acks().every(ack => ack.item === null));
    assert.equal(b.snapshots().at(-1).pull, false);
    assert.deepEqual(b.tree("root"), fixture().tree("root"));
  }
}

async function testFailureAndUndo() {
  const b = fixture();
  await b.connect();
  const write = b.bookmarks.create;
  b.bookmarks.create = async payload => {
    await write(payload);
    throw Error("Private https://ignored.invalid/");
  };
  b.reply = () => [create(), create("https://never.invalid/")];
  await assert.rejects(b.refresh(), bridge.Stop);
  assert.deepEqual(b.acks().map(m => m.result), ["unknown", "stale"]);
  assert.equal(b.st.organizerStatus.error, "checkResult");
  assert.doesNotMatch(JSON.stringify(b.st), /ignored|https:/);
  b.bookmarks.create = write;
  await b.refresh();
  assert.equal(b.st.organizerStatus.count, 2);
  const undo = create("https://example.invalid/");
  undo.restore = true;
  undo.after.index = 1;
  b.reply = () => [undo];
  await b.refresh();
  assert.equal(b.insertIndex, 1);
  assert.equal(b.acks().at(-1).result, "ok");

  const c = fixture();
  await c.connect();
  c.reply = ([before]) => {
    c.nodes.get("link").title = "Edited in browser after snapshot";
    return [remove(before)];
  };
  await assert.rejects(c.refresh(), bridge.Stop);
  assert.equal(c.acks()[0].result, "stale");
  assert.ok(c.nodes.has("link"));
}

async function testChunks() {
  const b = fixture();
  for (let i = 0; i < 940; i++) b.put("big" + i, "pick", "ü".repeat(360), "https://large.invalid/" + i);
  await b.connect();
  const parts = b.snapshots();
  assert.ok(parts.length >= 3);
  assert.equal(new Set(parts.map(p => p.batch)).size, 1);
  assert.equal(parts.flatMap(p => p.items).length, 942);
  parts.forEach((p, i) => { assert.equal(p.part, i); assert.equal(p.total, parts.length); });
  const blank = fixture();
  blank.nodes.delete("link");
  blank.nodes.delete("nested");
  await blank.connect();
  assert.equal(blank.snapshots().length, 1);
  assert.deepEqual(blank.snapshots()[0].items, []);
}

async function testAllFolders() {
  for (const engine of ["Firefox", "Edge", "Brave"]) {
    const b = fixture(), ff = engine === "Firefox";
    const [top, bar, other] = ff ? ["root________", "toolbar_____", "unfiled_____"] : ["0", "1", "2"];
    b.put(top, null, "");
    b.put(bar, top, "Bar", null, ff ? {} : {folderType: "bookmarks-bar"});
    b.put(other, top, "Other", null, ff ? {} : {folderType: "other"});
    if (ff) b.put("menu________", top, "Menu");
    b.put("system", top, "System");
    b.put("excluded", "system", "Excluded", "https://off.invalid/");
    b.put("tags________", top, "Tags");
    b.put("private-tag", "tags________", "Tagged", "https://tag.invalid/");
    b.put("managed", top, "Managed", null, { folderType: "managed", unmodifiable: "managed" });
    b.put("employee", "managed", "Employer", "https://employer.invalid/");
    b.put("toolbar", bar, "Toolbar bookmark", "https://toolbar.invalid/");
    b.put("copy", other, "Safari Bookmarks");
    b.put("mirror-link", "sub", "Mirror", "https://mirror.invalid/");
    b.nodes.get("pick").parentId = other;
    b.bookmarks.getTree = async () => [b.tree(top)];
    const choices = bridge.choices(await b.bookmarks.getTree(), "copy");
    const all = choices.find(c => c.id === "@all");
    assert.ok(all);
    assert.ok(choices.some(c => c.id === "pick"));
    assert.ok(!choices.some(c => c.id === "copy" || c.id === "sub"));
    await extension.configure(b, {cmd: "connect", form: {
      browser: engine, label: "All", root: all.id, stamp: all.stamp
    }});
    const snapshot = b.snapshots()[0];
    assert.equal(snapshot.defaultFolder, other);
    assert.equal(snapshot.root, "@all");
    assert.deepEqual(snapshot.items.filter(row => row.url).map(r => r.id).sort(), ["link", "toolbar"]);
    assert.ok(snapshot.items.some(row => row.id === other && row.folder === "@all" && !row.url));
    b.reply = () => {
      const op = create();
      op.after.folder = other;
      return [op];
    };
    await b.refresh();
    assert.equal(b.acks()[0].item.folder, other);
    b.reply = () => {
      const op = create("https://bad-parent.invalid/");
      op.after.folder = "@all";
      return [op];
    };
    await assert.rejects(b.refresh(), bridge.Stop);
    assert.equal(b.acks().at(-1).result, "stale");
    const count = b.snapshots().length;
    b.nodes.delete(other);
    await assert.rejects(b.refresh(), bridge.Stop);
    assert.equal(b.snapshots().length, count, "missing roots do not become an empty library");
  }
}

async function testPortsAndConsent() {
  const b = fixture();
  let connections = 0, closed = 0, allowed = false, interrupt = "";
  b.runtime.getBrowserInfo = async () => ({ name: "Firefox" });
  b.permissions = { getAll: async () => ({data_collection: allowed ? ["bookmarksInfo"] : []}) };
  b.runtime.connectNative = host => {
    connections++;
    let receive, disconnect;
    return {
      onMessage: { addListener(cb) { receive = cb; } },
      onDisconnect: { addListener(cb) { disconnect = cb; } },
      postMessage(msg) {
        assert.match(msg.requestId, /^[0-9a-f]{32}$/);
        b.runtime.sendNativeMessage(host, msg).then(response => {
          if (interrupt === "disconnect") disconnect();
          else receive({ ...response, requestId: interrupt || msg.requestId });
        });
      },
      disconnect() { closed++; }
    };
  };
  await assert.rejects(b.connect(), bridge.Stop);
  assert.equal(b.calls.length, 0);
  allowed = true;
  await b.connect();
  const first = connections;
  b.reply = () => [create()];
  await b.refresh();
  assert.equal(b.acks().length, 1);
  assert.equal(connections, first + 1, "one process for check, snapshot, ack and readback");
  allowed = false;
  const calls = b.calls.length;
  await assert.rejects(b.refresh(), bridge.Stop);
  assert.equal(b.calls.length, calls);
  assert.equal(b.st.organizerStatus.error, "allowSharing");
  allowed = true;
  for (interrupt of ["wrong request ID", "disconnect"]) {
    const before = b.calls.length;
    await assert.rejects(b.refresh(), bridge.Stop);
    assert.equal(b.calls.length, before + 1, "no fallback after ambiguous reply");
    assert.equal(closed, connections);
  }
}

function testLocales() {
  const fs = require("node:fs");
  const en = require("../extension/_locales/en/messages.json");
  const de = require("../extension/_locales/de/messages.json");
  assert.deepEqual(Object.keys(en).sort(), Object.keys(de).sort());
  const ui = ["popup.html", "popup.js"].map(f => fs.readFileSync(require.resolve("../extension/" + f), "utf8")).join("\n");
  for (const m of ui.matchAll(/(?:data-i18n="|\bt\(")(\w+)"/g)) {
    assert.ok(en[m[1]]?.message && de[m[1]]?.message, "missing translation: " + m[1]);
  }
}

async function testUndoPlaceAndBrowserSpelling() {
  const b = fixture();
  await b.connect();
  b.bookmarks.getChildren = async id => [...b.nodes.values()].filter(x => x.parentId === id);
  // Other removals since the deletion shortened the folder: restore at its end, not "unknown".
  const undo = create("https://gone.invalid/");
  undo.restore = true;
  undo.after.index = 40;
  b.reply = () => [undo];
  await b.refresh();
  assert.equal(b.insertIndex, 6);
  assert.equal(b.acks().at(-1).result, "ok");

  // The browser keeps its own spelling of an address. That is still the same bookmark.
  const create0 = b.bookmarks.create;
  b.bookmarks.create = async fields => create0({ ...fields, url: new URL(fields.url).href });
  b.reply = () => [create("https://de.wikipedia.org/wiki/\u00dcber")];
  await b.refresh();
  assert.equal(b.acks().at(-1).result, "ok");
}

async function testOrganizer() {
  testLocales();
  const b = fixture();
  b.put("parent", "pick", "A very long path shared by two distinct personal folders");
  b.put("alpha", "parent", "Guitar / music");
  b.put("beta", "parent", "Expenses");
  const rows = bridge.choices([b.tree("root")], "copy");
  const a = rows.find(row => row.id === "alpha"), z = rows.find(row => row.id === "beta");
  assert.ok(a.label.startsWith("Guitar / music — "));
  assert.ok(z.label.startsWith("Expenses — "));
  assert.equal(a.name, "Favourites / Projects / " + b.nodes.get("parent").title + " / Guitar / music");
  await testUndoPlaceAndBrowserSpelling();
  await testConnector();
  await testBoundaries();
  await testFailureAndUndo();
  await testChunks();
  await testPortsAndConsent();
  await testAllFolders();
  console.log("extension organizer: ok");
}

module.exports = testOrganizer;
if (require.main === module) testOrganizer().catch(e => {console.error(e); process.exitCode = 1;});
