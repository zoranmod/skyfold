/* All inputs are synthetic and local. Bookmark text always goes through textContent. */
"use strict";

(() => {
  const { Lab, Stop, FOLDERS, folderName, prefix, marker, plan, exportOne, stamp } = BookmarksLab;
  const native = location.protocol === "chrome-extension:";
  let lab = new Lab(native ? chrome : null);
  const el = id => document.getElementById(id);
  const set = (id, text) => { el(id).textContent = text; };
  const show = (id, visible) => { el(id).hidden = !visible; };
  const make = (tag, text = "", cls = "") => {
    const e = document.createElement(tag);
    e.textContent = text;
    e.className = cls;
    return e;
  };
  const messages = {
    input: "Only short, plain test titles and the two original folders are supported.",
    link: "An address is outside this test. Only the test's example.com links are accepted.",
    scope: "The folder, profile or browser sync status changed. No folder will be replaced.",
    pending: "An earlier change could not be confirmed. The lab will not retry it. Keep this folder and use a new disposable profile for another test.",
    limit: "This small test allows up to 40 bookmarks.",
    stale: "The preview changed. Review the latest entries before syncing.",
    held: "Resolve the difference before syncing again."
  };
  const holds = {
    conflict: "Both copies changed. Match the values or undo one edit.",
    missing: "One copy is missing. No deletion will be sent.",
    ambiguous: "Both sides have an identical new bookmark. Rename one to keep both.",
    limit: messages.limit
  };
  let busy = false, view = null, editing = null;

  function saveHTML(s, id) {
    const blob = new Blob([exportOne(s, id)], { type: "text/html;charset=utf-8" });
    const link = make("a");
    link.href = URL.createObjectURL(blob);
    link.download = "Skyfold-lab-" + s.nonce.slice(0, 12) + ".html";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    set("notice", "One test bookmark exported. Import it only once in a separate Safari test account.");
  }

  function edit(side, row = null) {
    if (busy || !view) return;
    const label = side === "pc" ? "PC" : "simulated Safari";
    editing = { side, id: row?.id ?? null, before: view };
    el("title").setCustomValidity("");
    set("edit-title", (row ? "Edit " : "Add ") + label + " bookmark");
    el("title").value = row?.title || "";
    el("slug").value = row ? row.url.slice(prefix(view.nonce).length) : "sample-" + BookmarksLab.random().slice(0, 6);
    el("folder").value = row?.folder || FOLDERS[0];
    el("editor").showModal();
    el("title").select();
  }

  function column(s, side, warnings) {
    const list = el(side);
    list.replaceChildren();
    const items = s[side].filter(item => side !== "safari" || item.id !== s.hidden);
    for (const f of FOLDERS) {
      const rows = items.filter(item => item.folder === f);
      const group = make("div", "", "group");
      const label = make("h3", f);
      label.append(make("span", String(rows.length), "number"));
      group.append(label);
      if (!rows.length) group.append(make("p", "Empty", "empty"));
      for (const row of rows) {
        const entry = make("div", "", "entry");
        const text = make("div", "", "name");
        const issue = warnings.find(w => w.pair?.[side] === row.id);
        if (issue) {
          entry.classList.add("flagged");
          text.append(make("span", issue.kind === "conflict" ? "Both versions changed" : "Missing on the other side", "flag"));
        }
        const title = make("bdi", row.title);
        const url = make("span", "example.com/…/" + row.url.slice(prefix(s.nonce).length), "url");
        url.title = row.url;
        text.append(title, url);
        const buttons = make("div", "", "row-actions");
        const button = make("button", "Edit");
        button.setAttribute("aria-label", "Edit " + (side === "pc" ? "PC" : "simulated Safari") + " bookmark " + row.title);
        button.onclick = () => edit(side, row);
        buttons.append(button);
        if (side === "pc") {
          const out = make("button", "Save HTML");
          out.setAttribute("aria-label", "Save HTML for " + row.title);
          out.onclick = () => act(async () => {
            await lab.current(s);
            saveHTML(s, row.id);
            return s;
          });
          buttons.append(out);
        }
        entry.append(text, buttons);
        group.append(entry);
      }
      list.append(group);
    }
  }

  function render(s) {
    view = s;
    show("workspace", !!s);
    show("setup", !s);
    show("problem", false);
    show("retry", false);
    if (!s) return;
    const { changes, holds: warnings } = plan(s);
    const n = changes.length;
    const problem = warnings.length !== 0;
    el("bar").dataset.state = problem ? "hold" : n ? "preview" : "matched";
    set("summary", problem ? "Sync paused" : n ? n + " change" + (n === 1 ? "" : "s") + " to review" :
      "Test copies match");
    set("hint", problem ? "The entire batch is on hold. Both sides are preserved." :
      n ? "Review the direction before applying." : "Try renaming a bookmark on either side.");
    const preview = el("preview");
    preview.className = problem ? "warning" : "";
    preview.replaceChildren();
    if (problem) {
      for (const w of warnings) {
        const label = w.pair ? w.pair.base.title + " · " : "";
        preview.append(make("p", label + holds[w.kind]));
      }
    } else {
      const direction = { toPC: "Simulated Safari → PC", toSafari: "PC → Simulated Safari", agree: "Same change on both sides" };
      for (const step of changes) {
        const line = make("p");
        const { row, pair } = step;
        const edits = [];
        if (pair) {
          if (pair.base.title !== row.title) edits.push("Rename");
          if (pair.base.url !== row.url) edits.push("Change address");
          if (pair.base.folder !== row.folder) edits.push("Move to " + row.folder);
        }
        const description = pair ? edits.join(" · ") : "Add to " + row.folder;
        line.append(make("strong", direction[step.kind]), make("bdi", row.title), make("span", description));
        preview.append(line);
      }
    }
    el("sync").disabled = problem || !n;
    show("both", warnings.length === 1 && warnings[0].kind === "conflict" &&
        s.pairs.length < BookmarksLab.LIMIT);
    el("hide").disabled = !s.pairs.length;
    el("rename").disabled = !s.safari.some(r => r.id !== s.hidden);
    set("hide", s.hidden ? "Restore simulated entry" : "Simulate a deletion");
    set("return-title", marker(s.nonce).title + " from Safari");
    show("reset", !native);
    show("reload", native);
    set("scope", native ? "Only " + folderName(s.nonce) + " is in scope. Refresh after edits in the browser’s bookmark manager." :
      "This demo stays in memory. Reloading the page starts over. Your browser bookmarks are untouched.");
    column(s, "pc", warnings);
    column(s, "safari", warnings);
  }

  function stop(error) {
    const reason = error instanceof Stop ? error.message : "";
    const msg = messages[reason] || "The lab could not verify this test. Recheck the original folder in your disposable profile.";
    set("problem", msg);
    show("problem", true);
    show("retry", true);
    show("setup", false);
    show("workspace", false);
    view = null;
    for (const id of ["pc", "safari", "preview"]) el(id).replaceChildren();
  }

  async function act(work, notice = "") {
    if (busy) return;
    busy = true;
    const root = document.querySelector("main");
    const origin = document.activeElement;
    root.setAttribute("aria-busy", "true");
    root.inert = true;
    set("notice", "");
    try {
      const transaction = async () => {
        const next = await work();
        render(next);
        if (notice) set("notice", notice);
      };
      if (native) {
        await navigator.locks.request("skyfold-bookmark-lab", transaction);
      } else {
        await transaction();
      }
    } catch (error) {
      stop(error);
    } finally {
      root.removeAttribute("aria-busy");
      root.inert = false;
      busy = false;
      if (origin && origin !== document.body) {
        if (origin.isConnected && origin.getClientRects().length && !origin.disabled) {
          origin.focus({ preventScroll: true });
        } else if (!el("problem").hidden) {
          el("retry").focus();
        } else if (!el("workspace").hidden) {
          const target = el("sync").disabled ? el("rename").disabled ? el("hide") : el("rename") : el("sync");
          (target.disabled ? document.querySelector("[data-side=pc]") : target).focus({ preventScroll: true });
        }
      }
    }
  }

  function refresh() {
    return act(() => lab.load(), "Test state refreshed.");
  }

  set("intro", native ? "One real browser folder and a Safari simulator. Nothing is sent to Apple." :
    "Try both sides here. The PC and Safari are simulated. No account or installation needed.");
  set("pc-mode", native ? "Test folder" : "Simulator");
  el("consent").onchange = () => { el("start").disabled = !el("consent").checked; };
  el("start").onclick = () => {
    if (el("consent").checked) act(() => lab.start(), "Test folder created.");
  };
  el("sync").onclick = () => act(() => lab.sync(view), "Changes applied locally. Nothing was sent to Apple.");
  el("both").onclick = () => act(() => lab.keepBoth(view),
    "Both originals are preserved. Sync to add the other version on each side.");
  el("reload").onclick = el("retry").onclick = refresh;
  el("reset").onclick = () => {
    if (!native) {
      lab = new Lab();
      act(() => lab.start());
    }
  };
  el("hide").onclick = () => act(() => lab.simulateMissing(view), "Only the simulated view changed.");
  el("return-button").onclick = () => {
    set("return-result", "");
    el("return-file").click();
  };
  el("return-file").onchange = () => {
    const file = el("return-file").files[0];
    el("return-file").value = "";
    if (!file) return;
    const before = view;
    act(async () => {
      let text;
      try {
        if (file.size > BookmarksLab.FILE_LIMIT || !/\.html$/i.test(file.name)) throw new Stop("file");
        text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      } catch {
        set("return-result", "Choose the single-link test HTML from Skyfold, up to 32 KiB.");
        return before;
      }
      try {
        const s = await lab.stageFile(before, text);
        set("return-result", "The expected rename was found. Review the preview before syncing.");
        return s;
      } catch (e) {
        if (!(e instanceof Stop) || !["changed", "file"].includes(e.message)) throw e;
        set("return-result", e.message === "changed" ? "The original test has changed. Nothing imported." :
          "The file did not match this one-link test and its expected new title. Nothing imported.");
        return before;
      }
    });
  };
  el("rename").onclick = () => {
    const row = view.safari.find(r => r.id !== view.hidden);
    const renamed = marker(view.nonce).title + " from Safari";
    const title = row.title === renamed ? "Reading list example" : renamed;
    act(() => lab.edit(view, "safari", row.id, { ...row, title }), "Review the return trip, then sync.");
  };
  for (const button of document.querySelectorAll("[data-side]")) {
    button.onclick = () => edit(button.dataset.side);
  }
  el("cancel").onclick = () => el("editor").close();
  el("form").onsubmit = e => {
    e.preventDefault();
    if (!el("title").value.trim()) {
      el("title").setCustomValidity("Enter a title.");
      el("title").reportValidity();
      return;
    }
    const { side, id, before } = editing;
    const value = { title: el("title").value.trim(), folder: el("folder").value,
                    url: prefix(before.nonce) + el("slug").value };
    el("editor").close();
    act(() => lab.edit(before, side, id, value), "Saved on one side. Check the preview before syncing.");
  };
  el("title").oninput = () => el("title").setCustomValidity("");
  document.addEventListener("visibilitychange", () => {
    if (native && !document.hidden && view && !el("editor").open && !busy) {
      act(async () => {
        const fresh = await lab.load();
        if (!fresh || stamp(fresh) !== stamp(view)) set("notice", "The test changed. Review the new preview.");
        return fresh;
      });
    }
  });
  act(() => native ? lab.load() : lab.start());
})();
