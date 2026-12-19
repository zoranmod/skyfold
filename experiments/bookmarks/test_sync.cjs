"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { Lab, Stop, KEY, marker, plan, exportOne, prefix, LIMIT } = require("./browser/sync.js");

// A mutable test profile with a pre-existing production folder. No getTree,
// search, broad read or deletion method is implemented, even in this fake.
function profile() {
  const db = new Map();
  const external = { id: "2", title: "Safari Bookmarks", parentId: "1" };
  db.set("2", structuredClone(external));
  let serial = 2;
  const storage = {};
  const writes = [];
  const copy = x => structuredClone(x);
  const bookmarks = {
    async get(id) {
      assert.notEqual(id, "2");
      return db.has(id) ? [copy(db.get(id))] : [];
    },
    async getChildren(id) {
      assert.ok(db.has(id) && id !== "2");
      return [...db.values()].filter(n => n.parentId === id).map(copy);
    },
    async create(details) {
      assert.notEqual(details.parentId, "2");
      const id = String(++serial);
      const row = { id, dateAdded: serial * 1000, parentId: "1", syncing: false, ...details };
      writes.push(["create", id]);
      db.set(id, row);
      return copy(row);
    },
    async update(id, details) {
      assert.ok(db.get(id)?.url);
      assert.notEqual(id, "2");
      writes.push(["update", id]);
      return copy(Object.assign(db.get(id), details));
    },
    async move(id, { parentId }) {
      assert.ok(db.get(id)?.url && db.has(parentId) && parentId !== "2");
      writes.push(["move", id]);
      return copy(Object.assign(db.get(id), { parentId }));
    }
  };
  const local = {
    async get(key) { return key in storage ? { [key]: copy(storage[key]) } : {}; },
    async set(data) { Object.assign(storage, copy(data)); }
  };
  const browser = { storage: { local }, bookmarks };
  return { browser, db, storage, writes, lab: new Lab(browser), original: () => assert.deepEqual(db.get("2"), external) };
}

const why = reason => err => err instanceof Stop && err.message === reason;
const empty = s => assert.deepEqual(plan(s), { holds: [], changes: [] });
const browserId = row => row.id.split("/")[0];

test("nothing on install, single opt-in folder, stable IDs, never touches the old export", async () => {
  const { lab, browser, writes, original } = profile();
  assert.equal(await lab.load(), null);
  assert.equal(writes.length, 0);
  const s = await lab.start();
  assert.equal(writes.length, 4);
  assert.equal(plan(s).changes[0].kind, "toSafari");
  const done = await lab.sync(s);
  const next = new Lab(browser);
  const reloaded = await next.load();
  assert.deepEqual(reloaded, done);
  empty(await next.sync(done));
  await assert.rejects(() => next.start(), why("stale"));
  assert.equal(writes.length, 4);
  original();
});

test("external PC edits and moves reach the simulator, reverse edits retain the existing ID", async () => {
  const { lab, db, original } = profile();
  let s = await lab.sync(await lab.start());
  const id = browserId(s.pc[0]);
  db.get(id).title = "Changed on PC";
  db.get(id).parentId = s.tree.folders[1].id;
  const before = s;
  await assert.rejects(() => lab.sync(before), why("stale"));
  s = await lab.sync(await lab.load());
  assert.equal(s.safari[0].title, "Changed on PC");
  assert.equal(s.safari[0].folder, "Projects");
  const value = { title: "Čitanje <1>", url: prefix(s.nonce) + "new", folder: "Inbox" };
  s = await lab.sync(await lab.edit(s, "safari", s.safari[0].id, value));
  assert.deepEqual(s.pc, [{ id: before.pc[0].id, ...value }]);
  assert.equal(s.safari[0].id, before.safari[0].id);
  empty(s);
  original();
});

test("two bookmark IDs using the same URL are two links, even in the same folder", async () => {
  const { lab } = profile();
  let s = await lab.start();
  s = await lab.edit(s, "pc", null, s.pc[0]);
  s = await lab.sync(s);
  assert.equal(s.pairs.length, 2);
  assert.notEqual(s.pairs[0].safari, s.pairs[1].safari);
  s = await lab.edit(s, "safari", s.pairs[1].safari, { ...s.pc[0], title: "Second" });
  s = await lab.sync(s);
  assert.equal(s.pc[1].title, "Second");
  assert.notEqual(s.pc[0].title, s.pc[1].title);
  empty(s);
});

test("ambiguous new matches pause the batch instead of binding two unknown IDs", async () => {
  const lab = new Lab();
  let s = await lab.start();
  s = await lab.edit(s, "safari", null, s.pc[0]);
  assert.equal(plan(s).holds[0].kind, "ambiguous");
  await assert.rejects(() => lab.sync(s), why("held"));
  assert.deepEqual(await lab.load(), s);
});

test("a conflict blocks all work and is resolved when both copies agree", async () => {
  const { lab, writes } = profile();
  let s = await lab.sync(await lab.start());
  s = await lab.edit(s, "pc", s.pc[0].id, { ...s.pc[0], title: "A" });
  s = await lab.edit(s, "safari", s.safari[0].id, { ...s.safari[0], title: "B" });
  s = await lab.edit(s, "safari", null, { ...s.pc[0], title: "New" });
  const n = writes.length;
  assert.equal(plan(s).holds[0].kind, "conflict");
  await assert.rejects(() => lab.sync(s), why("held"));
  assert.deepEqual(await lab.load(), s);
  assert.equal(writes.length, n);
  s = await lab.edit(s, "safari", s.safari[0].id, s.pc[0]);
  assert.equal(plan(s).changes[0].kind, "agree");
  s = await lab.sync(s);
  assert.equal(s.pc.length, 2);
  assert.equal(writes.length, n + 1);
  empty(s);
});

test("missing simulated link or removed browser link never deletes its counterpart", async () => {
  const { lab, db, writes } = profile();
  let s = await lab.sync(await lab.start());
  s = await lab.simulateMissing(s);
  assert.equal(plan(s).holds[0].kind, "missing");
  await assert.rejects(() => lab.sync(s), why("held"));
  s = await lab.simulateMissing(s);
  empty(s);
  db.delete(browserId(s.pc[0]));
  s = await lab.load();
  assert.equal(s.safari.length, 1);
  assert.equal(plan(s).holds[0].kind, "missing");
  await assert.rejects(() => lab.sync(s), why("held"));
  assert.equal(writes.length, 4);
});

for (const fault of ["removed", "moved", "renamed", "reused", "managed", "syncing",
                     "subfolder", "unexpected", "foreign", "empty", "profile"]) {
  test("refuses changed scope or incomplete profile: " + fault, async () => {
    const { lab, db, writes, original, storage } = profile();
    const s = await lab.sync(await lab.start());
    const root = db.get(s.tree.root.id);
    const item = db.get(browserId(s.pc[0]));
    if (fault === "removed") db.delete(root.id);
    if (fault === "moved") root.parentId = "2";
    if (fault === "renamed") root.title = "My own folder";
    if (fault === "reused") root.dateAdded += 1;
    if (fault === "managed") root.unmodifiable = "managed";
    if (fault === "syncing") root.syncing = true;
    if (fault === "subfolder") db.get(s.tree.folders[0].id).title = "My private folder";
    if (fault === "unexpected") db.set("9", { parentId: root.id, id: "9", title: "Third folder" });
    if (fault === "foreign") item.url = "https://private.example/my-link";
    if (fault === "empty") delete item.url;
    if (fault === "profile") storage[KEY].nonce = crypto.randomUUID().replaceAll("-", "");
    await assert.rejects(() => lab.sync(s), e => e instanceof Stop && !e.message.includes("private"));
    assert.equal(writes.length, 4);
    original();
  });
}

for (const bad of ["javascript:alert(0)", "file:///C:/Users/", "https://example.com.evil.invalid/",
                   "data:text/html,hi", "https://example.com/", "?query", "../test", "%2f", "new\nline"]) {
  test("does not accept arbitrary links: " + bad, async () => {
    const { lab, writes } = profile();
    const s = await lab.start();
    for (const url of [bad, prefix(s.nonce) + bad]) {
      await assert.rejects(() => lab.edit(s, "pc", null, { ...s.pc[0], url }), why("link"));
    }
    assert.equal(writes.length, 4);
  });
}

test("manual export escapes the title and contains only the explicitly chosen bookmark", async () => {
  const lab = new Lab();
  let s = await lab.start();
  s = await lab.edit(s, "pc", null, { ...s.pc[0], title: 'Čaj & <a>"' });
  const html = exportOne(s, s.pc[1].id);
  assert.equal(html.match(/<A HREF=/g).length, 1);
  assert.match(html, /Čaj &amp; &lt;a&gt;&quot;/);
  assert.ok(!html.includes(s.pc[0].title));
  assert.throws(() => exportOne(s, "missing"), Stop);
});

test("lost reply after creation never replays the browser create", async () => {
  const { lab, browser, writes } = profile();
  let s = await lab.sync(await lab.start());
  s = await lab.edit(s, "safari", null, { ...s.pc[0], title: "Second" });
  const create = browser.bookmarks.create.bind(browser.bookmarks);
  browser.bookmarks.create = async details => { await create(details); throw new Error("lost"); };
  await assert.rejects(() => lab.sync(s), /lost/);
  const restarted = new Lab(browser);
  await assert.rejects(() => restarted.load(), why("pending"));
  await assert.rejects(() => restarted.sync(s), why("pending"));
  assert.equal(writes.length, 5);
});

test("a known ID and exact values recover an interrupted edit, with no duplicate write", async () => {
  const { lab, browser, writes } = profile();
  let s = await lab.sync(await lab.start());
  s = await lab.edit(s, "safari", s.safari[0].id, { ...s.pc[0], title: "Return" });
  const update = browser.bookmarks.update.bind(browser.bookmarks);
  browser.bookmarks.update = async (...args) => { await update(...args); throw new Error("lost"); };
  await assert.rejects(() => lab.sync(s), /lost/);
  const restored = await new Lab(browser).load();
  empty(restored);
  assert.equal(restored.pc[0].title, "Return");
  assert.equal(writes.length, 5);
});

test("a changed bookmark between update and move cannot be silently overwritten", async () => {
  const { lab, browser, writes, db } = profile();
  let s = await lab.sync(await lab.start());
  s = await lab.edit(s, "safari", s.safari[0].id, { ...s.pc[0], title: "Return", folder: "Projects" });
  const update = browser.bookmarks.update.bind(browser.bookmarks);
  browser.bookmarks.update = async (id, patch) => {
    const result = await update(id, patch);
    db.get(id).title = "External";
    return result;
  };
  await assert.rejects(() => lab.sync(s), why("stale"));
  assert.equal(db.get(browserId(s.pc[0])).title, "External");
  await assert.rejects(() => lab.load(), why("pending"));
  assert.equal(writes.at(-1)[0], "update");
});

test("storage failure before sending prevents any browser write", async () => {
  const { lab, browser, writes } = profile();
  const s = await lab.start();
  browser.storage.local.set = async () => { throw new Error("disk"); };
  await assert.rejects(() => lab.edit(s, "pc", null, s.pc[0]), /disk/);
  assert.equal(writes.length, 4);
});

test("duplicated IDs and malformed pair data stop the planner", async () => {
  const lab = new Lab();
  const s = await lab.sync(await lab.start());
  assert.throws(() => plan({ ...s, pc: [s.pc[0], s.pc[0]] }), Stop);
  assert.throws(() => plan({ ...s, pairs: [s.pairs[0], s.pairs[0]] }), Stop);
  assert.throws(() => plan({ ...s, pairs: [{ ...s.pairs[0], base: {} }] }), Stop);
  assert.throws(() => plan({ ...s, safari: null }), Stop);
});

test("batch limit applies to the combined result before writing", async () => {
  const lab = new Lab();
  let s = await lab.start();
  for (let i = 1; i < LIMIT; i++) s = await lab.edit(s, "pc", null, { ...marker(s.nonce), title: "PC " + i });
  s = await lab.edit(s, "safari", null, { ...marker(s.nonce), title: "Remote" });
  await assert.rejects(() => lab.sync(s), why("held"));
  assert.equal((await lab.load()).pairs.length, 0);
});

test("keep both proposes two additions, preserving both original IDs without an overwrite", async () => {
  const { lab, writes, browser } = profile();
  let s = await lab.sync(await lab.start());
  const [pc, safari] = [s.pc[0], s.safari[0]];
  s = await lab.edit(s, "pc", pc.id, { ...pc, title: "PC version" });
  s = await lab.edit(s, "safari", safari.id, { ...safari, title: "Other version" });
  const n = writes.length;
  s = await lab.keepBoth(s);
  assert.equal(writes.length, n);
  assert.deepEqual(plan(s).changes.map(x => x.kind), ["toSafari", "toPC"]);
  s = await new Lab(browser).sync(s);
  assert.equal(s.pc.find(r => r.id === pc.id).title, "PC version");
  assert.equal(s.safari.find(r => r.id === safari.id).title, "Other version");
  for (const list of [s.pc, s.safari]) {
    assert.deepEqual(list.map(r => r.title).sort(), ["Other version", "PC version"]);
  }
  assert.deepEqual(writes.slice(n).map(x => x[0]), ["create"]);
  empty(s);
});

test("reused browser ID is never silently linked after its creation date changes", async () => {
  const { lab, db, writes } = profile();
  const s = await lab.sync(await lab.start());
  const local = db.get(browserId(s.pc[0]));
  local.dateAdded++;
  const changed = await lab.load();
  assert.equal(plan(changed).holds[0].kind, "missing");
  await assert.rejects(() => lab.sync(changed), why("held"));
  assert.equal(writes.length, 4);
});

test("a stale preview in another tab must be refreshed before creating a bookmark", async () => {
  const { lab, browser, writes } = profile();
  const first = await lab.start();
  const tab = new Lab(browser);
  const stale = await tab.load();
  const fresh = await lab.edit(first, "safari", null, { ...first.pc[0], title: "New on device" });
  await assert.rejects(() => tab.sync(stale), why("stale"));
  assert.equal(writes.length, 4);
  const saved = await lab.sync(fresh);
  assert.equal(saved.pairs.length, 2);
  empty(await tab.load());
});

test("a simultaneous new PC link is not uploaded as part of an earlier preview", async () => {
  const { lab, browser } = profile();
  let s = await lab.sync(await lab.start());
  s = await lab.edit(s, "safari", null, { ...s.pc[0], title: "From remote" });
  const create = browser.bookmarks.create.bind(browser.bookmarks);
  browser.bookmarks.create = async details => {
    const result = await create(details);
    await create({ ...details, title: "Later on PC" });
    return result;
  };
  await assert.rejects(() => lab.sync(s), why("stale"));
  const next = await new Lab(browser).load();
  assert.equal(next.pairs.length, 2);
  assert.equal(next.safari.length, 2);
  assert.equal(plan(next).changes[0].row.title, "Later on PC");
});

test("two copies of a known success survive a crash between browser creation and pairing", async () => {
  const { lab, browser, writes } = profile();
  let s = await lab.sync(await lab.start());
  s = await lab.edit(s, "safari", null, { ...s.pc[0], title: "New" });
  const save = browser.storage.local.set;
  browser.storage.local.set = async value => {
    await save(value);
    if (value[KEY].pending?.id) throw new Error("interrupted");
  };
  await assert.rejects(() => lab.sync(s), /interrupted/);
  const recovered = await new Lab(browser).load();
  empty(recovered);
  assert.equal(recovered.pairs.length, 2);
  assert.equal(writes.length, 5);
});

test("the readback bridge accepts only this canary and its later tagged rename", async () => {
  const { lab, writes } = profile();
  const s = await lab.start();
  const recordName = s.nonce.toUpperCase().replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, "$1-$2-$3-$4-$5");
  const row = { ok: true, offline: true, writes: 1, ...marker(s.nonce), recordName, tag: "v1" };
  for (const patch of [{ ok: false }, { offline: false }, { recordName: "other" }, { tag: "" },
                       { writes: 2 }, { url: "https://private.invalid/" }, { folder: "Other" }]) {
    await assert.rejects(() => lab.acceptReadback(s, { ...row, ...patch }), Stop);
  }
  const first = await lab.acceptReadback(s, row);
  const changed = { ...row, title: row.title + " from Safari" };
  await assert.rejects(() => lab.acceptReadback(first, changed), Stop);
  const staged = await lab.acceptReadback(first, { ...changed, tag: "v2" });
  await assert.rejects(() => lab.acceptReadback(staged, row), Stop);
  assert.equal(writes.length, 4);
  const after = await lab.sync(staged);
  assert.deepEqual(after.pc[0], { ...s.pc[0], title: changed.title });
  assert.equal(writes.length, 5);
});

test("a transient read error before handoff does not leave a never-sent operation pending", async () => {
  const { lab, browser, storage, writes } = profile();
  const s = await lab.start();
  const get = browser.bookmarks.get;
  browser.bookmarks.get = async id => {
    if (storage[KEY].pending) throw new Error("busy");
    return get(id);
  };
  const addition = { ...s.pc[0], title: "New entry" };
  await assert.rejects(() => lab.edit(s, "pc", null, addition), /busy/);
  assert.equal(writes.length, 4);
  assert.equal(storage[KEY].pending, null);
  browser.bookmarks.get = get;
  const again = new Lab(browser);
  const fresh = await again.load();
  const next = await again.edit(fresh, "pc", null, addition);
  assert.equal(next.pc.length, 2);
  assert.equal(writes.length, 5);
});

test("manual return is only accepted for an unchanged, single synthetic PC bookmark", async () => {
  const { lab, writes } = profile();
  let s = await lab.start();
  const ret = exportOne(s, s.pc[0].id)
    .replace(/<META/, "<!-- Skyfold: Safari bookmarks from iCloud -->\r\n<META")
    .replace(/<TITLE>.*<\/TITLE>/, "<TITLE>Bookmarks</TITLE>")
    .replace(/<H1>.*<\/H1>/, "<H1>Bookmarks</H1>")
    .replace(s.pc[0].title, s.pc[0].title + " from Safari");
  const staged = await lab.stageFile(s, ret);
  assert.ok(staged.safari[0].title.endsWith(" from Safari"));
  assert.equal(writes.length, 4);
  await assert.rejects(() => lab.stageFile(staged, ret), why("changed"));
  s = await lab.edit(staged, "pc", s.pc[0].id, { ...s.pc[0], title: "PC changed too" });
  await assert.rejects(() => lab.stageFile(s, ret), why("changed"));
  await assert.rejects(() => lab.sync(s), why("held"));
  const unrelated = await new Lab().start();
  assert.notEqual(unrelated.nonce, s.nonce);
  await assert.rejects(() => lab.stageFile(s, ret.replace(s.nonce, unrelated.nonce)), why("file"));
  assert.ok(!JSON.stringify(await lab.load()).includes("<!DOCTYPE"));
});

test("all pairs of local and remote edits converge or preserve the conflict without any write", async () => {
  // Exhaust a small edit matrix against the same baseline, including simultaneous
  // equal edits, divergent edits, moves and a deletion on one or both sides.
  const variants = ["same", "rename", "other", "url", "move", "gone"];
  for (const left of variants) for (const right of variants) {
    const { lab, writes, db, storage } = profile();
    const base = await lab.sync(await lab.start());
    const local = db.get(browserId(base.pc[0]));
    const remote = storage[KEY].safari[0];
    const edit = (item, action, pc) => {
      if (action === "rename" || action === "other") item.title = action;
      if (action === "url") item.url = prefix(base.nonce) + "moved";
      if (action === "move") {
        if (pc) item.parentId = base.tree.folders[1].id;
        else item.folder = "Projects";
      }
      if (action === "gone") {
        if (pc) db.delete(item.id);
        else storage[KEY].safari = [];
      }
    };
    edit(local, left, true);
    edit(remote, right, false);
    const s = await lab.load();
    const conflict = left === "gone" || right === "gone" ||
      (left !== "same" && right !== "same" && left !== right);
    const n = writes.length;
    if (conflict) {
      await assert.rejects(() => lab.sync(s), why("held"));
      assert.deepEqual(await lab.load(), s);
      assert.equal(writes.length, n);
    } else {
      const { title, url, folder } = left === "same" ? s.safari[0] : s.pc[0];
      const after = await lab.sync(s);
      for (const side of ["pc", "safari"]) assert.deepEqual(after[side], [{id: base[side][0].id, title, url, folder}]);
      const count = writes.length;
      empty(await lab.sync(after));
      assert.equal(writes.length, count);
    }
  }
});
