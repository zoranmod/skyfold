/* Skyfold #4. One opt-in test folder. No network, login, bulk replacement or deletion. */
"use strict";

const BookmarksLab = (() => {
  const FOLDERS = ["Inbox", "Projects"];
  const LIMIT = 40;
  const KEY = "skyfold-bookmarks-lab-v1";
  function random() {
    // Some local document contexts expose getRandomValues but not randomUUID.
    if (crypto.randomUUID) return crypto.randomUUID().replaceAll("-", "");
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    return Array.from(bytes, n => n.toString(16).padStart(2, "0")).join("");
  }
  const validId = id => typeof id === "string" && id.length > 0 && id.length <= 128;
  const folderName = nonce => "Skyfold Lab " + nonce.slice(0, 12);
  const prefix = nonce => "https://example.com/skyfold/" + nonce + "/";
  const marker = nonce => ({
    title: "Skyfold test " + nonce.slice(0, 12), url: prefix(nonce) + "test", folder: "Inbox"
  });

  class Stop extends Error {}
  function check(ok, reason = "invalid") {
    if (!ok) throw new Stop(reason);
  }
  function clean(nonce, item) {
    check(typeof item?.title === "string" && item.title === item.title.trim() && item.title.length > 0 &&
          item.title.length <= 100 && !/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/u.test(item.title) &&
          FOLDERS.includes(item.folder), "input");
    const base = prefix(nonce);
    check(typeof item.url === "string" && item.url.startsWith(base) &&
          /^[a-z0-9][a-z0-9_-]{0,47}$/.test(item.url.slice(base.length)), "link");
    return { title: item.title, url: item.url, folder: item.folder };
  }
  const same = (a, b) => !!a && !!b && a.title === b.title && a.url === b.url && a.folder === b.folder;
  const byId = (list, id) => list.find(row => row.id === id);

  function checked(s) {
    check(s?.schema === 1 && typeof s.nonce === "string" &&
          /^[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}$/.test(s.nonce) &&
          Number.isSafeInteger(s.revision) && s.revision >= 0);
    for (const list of [s.pc, s.safari, s.pairs]) check(Array.isArray(list) && list.length <= LIMIT, "limit");
    for (const list of [s.pc, s.safari]) {
      const ids = new Set();
      for (const row of list) {
        check(validId(row?.id) && !ids.has(row.id));
        ids.add(row.id);
        clean(s.nonce, row);
      }
    }
    for (const side of ["pc", "safari"]) {
      const ids = new Set();
      for (const pair of s.pairs) {
        check(validId(pair?.[side]) && !ids.has(pair[side]));
        ids.add(pair[side]);
        clean(s.nonce, pair.base);
      }
    }
    check(s.hidden === null || (validId(s.hidden) && byId(s.safari, s.hidden)));
    return s;
  }

  // Three-way comparison. Row identity never comes from title, folder or URL.
  // The whole run pauses on a conflict, including otherwise valid additions.
  function plan(s) {
    checked(s);
    const changes = [], holds = [];
    const visible = s.safari.filter(row => row.id !== s.hidden);
    for (const pair of s.pairs) {
      const pc = byId(s.pc, pair.pc), safari = byId(visible, pair.safari);
      if (!pc || !safari) {
        holds.push({ kind: "missing", pair });
      } else if (same(pc, safari)) {
        if (!same(pc, pair.base)) changes.push({ kind: "agree", row: pc, pair });
      } else if (same(safari, pair.base)) {
        changes.push({ kind: "toSafari", row: pc, pair });
      } else if (same(pc, pair.base)) {
        changes.push({ kind: "toPC", row: safari, pair });
      } else {
        holds.push({ kind: "conflict", pair });
      }
    }
    const local = s.pc.filter(row => !s.pairs.some(p => p.pc === row.id));
    const remote = visible.filter(row => !s.pairs.some(p => p.safari === row.id));
    if (local.some(a => remote.some(b => same(a, b)))) holds.push({ kind: "ambiguous" });
    for (const row of local) changes.push({ kind: "toSafari", row });
    for (const row of remote) changes.push({ kind: "toPC", row });
    if (s.pairs.length + local.length + remote.length > LIMIT) holds.push({ kind: "limit" });
    return { changes, holds };
  }

  // Extension storage can reorder object keys. Compare ordered values instead.
  const fields = row => [row.id, row.title, row.url, row.folder];
  const pin = f => [f.id, f.parent, f.key];
  const stamp = s => JSON.stringify([s.nonce, s.revision, s.probeTag, s.pc.map(fields), s.safari.map(fields),
    s.pairs.map(p => [p.pc, p.safari, fields(p.base)]), s.hidden,
    s.tree && [pin(s.tree.root), ...s.tree.folders.map(pin)]]);
  const match = (a, b) => check(stamp(a) === stamp(b), "stale");

  function remember(s, pc, safari) {
    check(same(pc, safari));
    const pair = s.pairs.find(p => p.pc === pc.id || p.safari === safari.id);
    const base = clean(s.nonce, pc);
    if (pair) {
      check(pair.pc === pc.id && pair.safari === safari.id);
      pair.base = base;
    } else {
      s.pairs.push({ pc: pc.id, safari: safari.id, base });
    }
  }

  // A deliberately narrow manual bridge. Never render, navigate, import or
  // persist the chosen HTML. Recognize only Skyfold's own one-link test export
  // with the random URL and expected renamed marker in the original folder.
  const FILE_LIMIT = 32768;
  function returnedMarker(nonce, text) {
    check(typeof text === "string" && text.length <= FILE_LIMIT, "file");
    const lines = text.replaceAll("\r\n", "\n").split("\n");
    const item = marker(nonce);
    const renamed = item.title + " from Safari";
    const header = [
      "<!DOCTYPE NETSCAPE-Bookmark-file-1>", "<!-- Skyfold: Safari bookmarks from iCloud -->",
      '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
      "<TITLE>Bookmarks</TITLE>", "<H1>Bookmarks</H1>", "<DL><p>"
    ];
    check(header.every((line, i) => lines[i] === line), "file");
    let depth = 1, testFolder = -1, found = false, wantList = false;
    for (const raw of lines.slice(header.length)) {
      const line = raw.trim();
      if (!line) continue;
      check(depth > 0 && depth < 18, "file");
      if (wantList) {
        check(line === "<DL><p>", "file");
        wantList = false;
        depth++;
      } else if (line === "</DL><p>") {
        if (depth === testFolder) testFolder = -1;
        depth--;
      } else if (/^<DT><H3(?: ADD_DATE="\d{1,15}")?>[^<>]*<\/H3>$/.test(line)) {
        if (line.endsWith(">" + folderName(nonce) + "</H3>")) {
          check(testFolder < 0 && !found, "file");
          testFolder = depth + 1;
        }
        wantList = true;
      } else {
        check(!found && depth === testFolder &&
          line.replace(/ ADD_DATE="\d{1,15}">/, ">") === '<DT><A HREF="' + item.url + '">' + renamed + '</A>', "file");
        found = true;
      }
    }
    check(found && !wantList && depth === 0, "file");
    return { ...item, title: renamed };
  }

  function put(list, item, id = null) {
    if (id !== null) {
      const existing = byId(list, id);
      check(existing, "stale");
      return Object.assign(existing, item);
    }
    check(list.length < LIMIT, "limit");
    const row = { id: random(), ...item };
    list.push(row);
    return row;
  }

  // Browser IDs are scoped to this profile. Also pin the creation timestamp
  // where available to detect ID reuse. Never enumerate the user's other roots.
  const identity = node => node.id + "/" + (node.dateAdded ?? "-");
  function folder(node) {
    check(validId(node?.id) && validId(node.parentId) && !node.url && !node.folderType &&
          !node.unmodifiable && node.syncing !== true, "scope");
    return { id: node.id, parent: node.parentId, key: identity(node) };
  }
  function verify(node, saved, name) {
    const now = folder(node);
    check(now.id === saved.id && now.parent === saved.parent && now.key === saved.key &&
          node.title === name, "scope");
  }

  class BrowserTree {
    constructor(bookmarks) { this.b = bookmarks; }

    async create(nonce) {
      const title = folderName(nonce);
      const root = folder(await this.b.create({ title }));
      const folders = [];
      for (const name of FOLDERS) {
        verify((await this.b.get(root.id))[0], root, title);
        folders.push(folder(await this.b.create({ title: name, parentId: root.id })));
      }
      return { root, folders };
    }

    async read(s) {
      const { root, folders } = s.tree;
      check(folders.length === FOLDERS.length && new Set(folders.map(f => f.id)).size === FOLDERS.length,
            "scope");
      verify((await this.b.get(root.id))[0], root, folderName(s.nonce));
      const children = await this.b.getChildren(root.id);
      check(children.length === folders.length, "scope");
      const rows = [];
      for (const [i, f] of folders.entries()) {
        check(f.parent === root.id, "scope");
        verify(byId(children, f.id), f, FOLDERS[i]);
        const contents = await this.b.getChildren(f.id);
        check(rows.length + contents.length <= LIMIT, "limit");
        for (const node of contents) {
          check(validId(node.id) && node.parentId === f.id && !node.unmodifiable &&
                node.syncing !== true && !node.folderType && node.url, "scope");
          const values = clean(s.nonce, { ...node, folder: FOLDERS[i] });
          rows.push({ id: identity(node), ...values });
        }
      }
      return rows;
    }

    async write(s, before, value) {
      const parentId = s.tree.folders[FOLDERS.indexOf(value.folder)].id;
      const { title, url } = value;
      if (!before) {
        const created = await this.b.create({ title, url, parentId });
        check(created.parentId === parentId && validId(created.id), "pending");
        return identity(created);
      }
      const id = before.id.split("/")[0];
      if (before.title !== title || before.url !== url) {
        await this.b.update(id, { title, url });
      }
      if (before.folder !== value.folder) {
        const expected = s.pc.map(p => p.id === before.id ? { ...p, title, url } : p);
        match({ ...s, pc: expected }, { ...s, pc: await this.read(s) });
        await this.b.move(id, { parentId });
      }
      return before.id;
    }
  }

  // The page serializes transactions across tabs with a Web Lock. Store only the
  // simulated side, confirmed pairs and a write-ahead intent. The PC is re-read.
  class Lab {
    constructor(browser = null) {
      this.browser = browser;
      this.tree = browser ? new BrowserTree(browser.bookmarks) : null;
      this.memory = null;
    }

    async save(s) {
      checked(s);
      s.revision++;
      if (this.browser) {
        const { pc, ...saved } = s;
        await this.browser.storage.local.set({ [KEY]: saved });
      } else {
        this.memory = structuredClone(s);
      }
    }

    async load() {
      if (!this.browser) return structuredClone(this.memory);
      const entry = await this.browser.storage.local.get(KEY);
      if (!Object.hasOwn(entry, KEY)) return null;
      const s = entry[KEY];
      check(s?.tree && s.pending !== undefined, "pending");
      checked({ ...s, pc: [] });
      s.pc = await this.tree.read(s);
      checked(s);
      if (s.pending !== null) {
        // Never guess a lost create by URL. A known ID plus exact values can be acknowledged.
        const { id, value, source } = s.pending;
        const row = byId(s.pc, id);
        check(validId(id) && same(row, value), "pending");
        if (source) remember(s, row, byId(s.safari, source));
        s.pending = null;
        await this.save(s);
      }
      return s;
    }

    async start() {
      check((await this.load()) === null, "stale");
      const nonce = random();
      const s = { schema: 1, nonce, revision: 0, pc: [], safari: [], pairs: [], tree: null,
                  pending: null, hidden: null };
      if (this.tree) {
        await this.save(s);  // interrupted setup never adopts a similarly named folder
        s.tree = await this.tree.create(nonce);
      }
      await this.writePC(s, marker(nonce), null, null);
      return s;
    }

    async current(expected) {
      const s = await this.load();
      check(s && expected, "stale");
      match(s, expected);
      return s;
    }

    async writePC(s, item, id, source) {
      const value = clean(s.nonce, item);
      const before = id === null ? null : byId(s.pc, id);
      check(id === null || before, "stale");
      check(before || s.pc.length < LIMIT, "limit");
      let row;
      if (this.tree) {
        s.pending = { id, value, source };
        await this.save(s);
        try {
          match(s, { ...s, pc: await this.tree.read(s) });
        } catch (error) {
          // The browser has not yet received a mutation. A stale preview or
          // temporary read error should not strand a never-sent write.
          s.pending = null;
          await this.save(s);
          throw error;
        }
        const written = await this.tree.write(s, before, value);
        if (!before) {
          check(!byId(s.pc, written), "pending");
          s.pending.id = written;
          await this.save(s);
        }
        const newRows = await this.tree.read(s);
        row = byId(newRows, written);
        check(same(row, value), "pending");
        // A simultaneous external edit is not part of this preview.
        match({ ...s, pc: s.pc.filter(p => p.id !== written) },
              { ...s, pc: newRows.filter(p => p.id !== written) });
        s.pc = newRows;
        s.pending = null;
      } else {
        row = put(s.pc, value, id);
      }
      if (source !== null) remember(s, row, byId(s.safari, source));
      await this.save(s);
    }

    async edit(expected, side, id, item) {
      const s = await this.current(expected);
      const value = clean(s.nonce, item);
      if (side === "pc") {
        await this.writePC(s, value, id, null);
      } else {
        check(side === "safari" && (!id || s.hidden !== id));
        put(s.safari, value, id);
        await this.save(s);
      }
      return s;
    }

    async simulateMissing(expected) {
      const s = await this.current(expected);
      check(s.pairs.length && byId(s.safari, s.pairs[0].safari), "stale");
      s.hidden = s.hidden ? null : s.pairs[0].safari;
      await this.save(s);
      return s;
    }

    async keepBoth(expected) {
      const s = await this.current(expected);
      const { holds } = plan(s);
      check(holds.length === 1 && holds[0].kind === "conflict" && s.pairs.length < LIMIT, "held");
      // Explicitly split an existing pair. Neither original is overwritten. The
      // next preview will offer to copy the two versions as separate bookmarks.
      s.pairs = s.pairs.filter(p => p !== holds[0].pair);
      check(!plan(s).holds.length, "held");
      await this.save(s);
      return s;
    }

    async stageFile(expected, text) {
      const s = await this.current(expected);
      const value = returnedMarker(s.nonce, text);
      const original = marker(s.nonce);
      check(!s.probeTag && !s.hidden && s.pc.length === 1 && same(s.pc[0], original) &&
            s.safari.length === s.pairs.length && s.safari.length <= 1, "changed");
      if (!s.safari.length) {
        const remote = put(s.safari, original);
        remember(s, s.pc[0], remote);
      }
      check(!plan(s).holds.length && same(s.safari[0], original) && same(s.pairs[0].base, original), "changed");
      Object.assign(s.safari[0], value);
      await this.save(s);
      return s;
    }

    // Test port. The extension has no host permission or listener. The offline
    // browser test supplies the result of the separately launched Python fixture.
    async acceptReadback(expected, reply) {
      const s = await this.current(expected);
      const name = s.nonce.toUpperCase().replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, "$1-$2-$3-$4-$5");
      const original = marker(s.nonce);
      check(s.pc.length === 1 && !s.hidden && reply?.ok === true && reply.offline === true &&
            reply.writes === 1 && reply.recordName === name && validId(reply.tag) &&
            reply.url === original.url && reply.folder === original.folder, "invalid");
      const row = { id: name, ...clean(s.nonce, reply) };
      if (!s.probeTag) {
        check(!s.pairs.length && !s.safari.length && same(s.pc[0], original) && same(row, original));
        s.safari.push(row);
        remember(s, s.pc[0], row);
      } else {
        check(s.safari.length === 1 && s.pairs.length === 1 && s.safari[0].id === name &&
              s.pairs[0].safari === name && s.pairs[0].pc === s.pc[0].id);
        if (s.probeTag === reply.tag) {
          check(same(row, s.safari[0]));
          return s;
        }
        check(same(s.safari[0], original) && row.title === original.title + " from Safari");
        s.safari[0] = row;
      }
      s.probeTag = reply.tag;
      await this.save(s);
      return s;
    }

    async sync(expected) {
      let s = await this.current(expected);
      for (let count = 0; count <= LIMIT; count++) {
        const { holds, changes } = plan(s);
        check(!holds.length, "held");
        if (!changes.length) return s;
        const { kind, row, pair } = changes[0];
        if (kind === "toPC") {
          await this.writePC(s, row, pair?.pc ?? null, row.id);
        } else {
          const remote = kind === "agree" ? byId(s.safari, pair.safari) :
            put(s.safari, clean(s.nonce, row), pair?.safari ?? null);
          remember(s, row, remote);
          await this.save(s);
        }
        s = await this.current(s);
      }
      throw new Stop("limit");
    }
  }

  function exportOne(s, id) {
    checked(s);
    const item = clean(s.nonce, byId(s.pc, id));
    const escape = text => text.replaceAll("&", "&amp;").replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
    const name = folderName(s.nonce);
    return ['<!DOCTYPE NETSCAPE-Bookmark-file-1>',
            '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
            '<TITLE>' + name + '</TITLE>', '<H1>' + name + '</H1>', '<DL><p>',
            '    <DT><H3>' + name + '</H3>', '    <DL><p>',
            '        <DT><A HREF="' + escape(item.url) + '">' + escape(item.title) + '</A>',
            '    </DL><p>', '</DL><p>', ''].join("\r\n");
  }

  return { Lab, Stop, FOLDERS, LIMIT, FILE_LIMIT, KEY, folderName, prefix, marker, plan, exportOne, clean, random, stamp };
})();

if (typeof module !== "undefined") module.exports = BookmarksLab;
