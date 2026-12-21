"use strict";
const b = globalThis.browser ?? globalThis.chrome;
const panel = document.getElementById("status");
const btn = document.getElementById("sync");

// Texts come from _locales (English and German). The English fallback keeps the popup usable without i18n.
function t(key, fallback, subs) {
  let text = "";
  try {
    text = (b && b.i18n && b.i18n.getMessage(key, subs)) || "";
  } catch {
    text = "";
  }
  if (text) return text;
  return subs === undefined ? fallback : fallback.replace("$1", String(subs));
}

// Put a message with one placeholder into an element, keeping the placeholder in its own tag.
function fill(el, key, fallback, tag, className, inner) {
  const mark = "\u0001";
  const [before, after = ""] = t(key, fallback, mark).split(mark);
  const part = document.createElement(tag);
  if (className) part.className = className;
  part.textContent = inner;
  el.textContent = "";
  el.append(before, part, after);
}

function localise() {
  if (typeof document.querySelectorAll !== "function") return;
  if (b && b.i18n && b.i18n.getUILanguage) document.documentElement.lang = b.i18n.getUILanguage();
  for (const el of document.querySelectorAll("[data-i18n]")) {
    el.textContent = t(el.dataset.i18n, el.textContent);
  }
  document.title = t("popupTitle", document.title);
  fill(document.getElementById("warning-body"), "warningBody",
       "When bookmarks change in Safari, everything inside $1 is replaced.", "span", "folder",
       t("folderQuoted", "“Safari Bookmarks”"));
  fill(document.getElementById("source"), "sourceNote",
       "Uses the copy on this PC. For the latest changes, choose $1 in Skyfold first.", "strong", "",
       t("syncNowLabel", "Sync now"));
}

function addTime(label, iso, target = panel) {
  const row = document.createElement("div");
  row.className = "row";
  const name = document.createElement("span");
  name.textContent = label;
  const date = typeof iso === "string" ? new Date(iso) : null;
  const value = document.createElement("time");
  if (date && Number.isFinite(date.getTime())) {
    value.dateTime = date.toISOString();
    value.textContent = date.toLocaleString(undefined, {
      year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit"
    });
  } else {
    value.textContent = iso ? t("timeUnavailable", "Unavailable") : t("timeNever", "Never");
  }
  row.append(name, value);
  target.append(row);
}

function show(st) {
  panel.textContent = "";
  panel.className = st.error ? "box err" : "box";
  if (st.error) {
    const error = document.createElement("div");
    error.textContent = st.error;
    panel.append(error);
    return;
  }
  if (!Number.isSafeInteger(st.count) || st.count < 0) {
    panel.textContent = t("noCopy", "No copy yet. Choose Update now to check Skyfold.");
    return;
  }
  const count = document.createElement("div");
  count.className = "count";
  count.textContent = st.count === 1 ? t("countOne", "$1 bookmark", st.count.toLocaleString())
                                       : t("countMany", "$1 bookmarks", st.count.toLocaleString());
  panel.append(count);
  addTime(t("readFromIcloud", "Read from iCloud"), st.updated);
  addTime(t("folderChecked", "Folder checked"), st.checked);
}

async function loadStatus() {
  try {
    show(await b.storage.local.get(["count", "updated", "checked", "error"]));
  } catch {
    show({ error: t("errorStatus", "Couldn't read the last status. Try Update now.") });
  } finally {
    btn.disabled = false;
  }
}

btn.addEventListener("click", async () => {
  btn.disabled = true;
  btn.textContent = t("updating", "Updating…");
  try {
    const res = await b.runtime.sendMessage({ cmd: "sync-now" });
    show(res && res.ok ? res : { error: (res && res.error) || t("errorUpdate", "Couldn't update.") });
  } catch {
    show({ error: t("errorReach", "Couldn't reach the extension. Please try again.") });
  } finally {
    btn.disabled = false;
    btn.textContent = t("updateNow", "Update now");
  }
});

localise();
if (typeof document.querySelectorAll === "function") initOrganizer();
else loadStatus();


function initOrganizer() {
  const el = id => document.getElementById(id);
  const notice = el("notice");
  let current, busy = false, folders = [], consentRequired = false;

  function page(name) {
    for (const id of ["picker", "mirror", "link", "off", "confirm"]) el(id).hidden = id !== name;
    el("setup").hidden = name !== "mirror" && name !== "off";
    const mirror = name === "mirror";
    el("badge").hidden = !mirror;
    document.title = el("heading").textContent = mirror ? t("popupTitle") : t("organizer");
    el("direction").textContent = mirror ? t("route") : t("organizerRoute");
    notice.textContent = "";
  }

  async function render() {
    const st = await b.storage.local.get(["organizer", "organizerStatus", "mirrorPaused"]);
    current = st.organizer;
    if (!current) {
      page(st.mirrorPaused ? "off" : "mirror");
      if (!st.mirrorPaused) await loadStatus();
      return;
    }
    page("link");
    el("profile-name").textContent = current.browser + " · " + current.label;
    el("scope-name").textContent = "";
    // Only resolve the linked folder, never build a picker on popup open.
    try {
      if (current.root === "@all") el("scope-name").textContent = t("allFolders");
      else {
        const [n] = await b.bookmarks.get(current.root);
        if (String(n.dateAdded ?? "") === current.stamp) el("scope-name").textContent = n.title;
      }
    } catch { /* Removed or temporarily unavailable. Check now will revalidate. */ }
    const summary = el("summary"), status = st.organizerStatus;
    summary.textContent = "";
    if (status?.error) notice.textContent = t(status.error);
    else if (Number.isSafeInteger(status?.count)) {
      summary.textContent = t(status.count === 1 ? "countOne" : "countMany", "", status.count.toLocaleString());
      addTime(t("folderChecked"), status.checked, summary);
    } else summary.textContent = t("checking");
  }

  async function run(msg) {
    if (busy) return;
    busy = true;
    for (const button of document.querySelectorAll("button")) button.disabled = true;
    notice.textContent = "";
    el("refresh").textContent = t("checking");
    try {
      const response = await b.runtime.sendMessage(msg);
      if (!response?.ok && msg.cmd === "connect" && !(await b.storage.local.get(["organizer"])).organizer) {
        // Keep form values when pairing failed before creating a connection.
        notice.textContent = response?.error || t("checkSkyfold");
        return;
      }
      await render();
      if (response?.detached === false) notice.textContent = t("localOnly");
      if (!response?.ok && !notice.textContent) notice.textContent = response?.error || t("errorUpdate");
    } catch {
      notice.textContent = t("errorReach");
    } finally {
      busy = false;
      el("refresh").textContent = t("syncFolder");
      for (const button of document.querySelectorAll("button")) button.disabled = false;
    }
  }

  function showCurrent() {
    render().catch(() => { notice.textContent = t("errorStatus"); });
  }
  const products = el("browser-name");
  products.add(new Option(t("chooseBrowser"), ""));
  for (const name of Organizer.browsers) products.add(new Option(name, name));
  const ua = navigator.userAgent;
  if (/Firefox\//.test(ua)) products.value = "Firefox";
  else if (/Edg\//.test(ua)) products.value = "Edge";
  else if (/OPR\//.test(ua)) products.value = "Opera";
  el("folders").onchange = () => {
    const id = el("folders").value;
    const all = id === "@all";
    const path = el("folder-path");
    path.textContent = folders.find(row => row.id === id)?.name || "";
    path.hidden = !path.textContent;
    el("wide").hidden = !all;
    el("whole").required = all;
    el("whole").checked = false;
  };
  // Chromium browsers often share the same UA. Ask rather than guess.
  el("setup").onclick = async () => {
    if (busy) return;
    busy = true;
    page("picker");
    const picker = el("folders");
    picker.replaceChildren(new Option(t("choose"), ""));
    picker.onchange();
    el("connect").disabled = true;
    try {
      const { folderId } = await b.storage.local.get(["folderId"]);
      consentRequired = !(await Organizer.canShare(b));
      folders = Organizer.choices(await b.bookmarks.getTree(), folderId);
      if (el("picker").hidden) return;
      const list = document.createDocumentFragment();
      for (const row of folders) list.append(new Option(row.id === "@all" ? t("allFolders") : row.label, row.id));
      picker.append(list);
      if (!folders.length) notice.textContent = t("chooseFolder");
      else el("connect").disabled = false;
    } catch {
      notice.textContent = t("errorStatus");
    } finally { busy = false; }
  };
  el("picker").onsubmit = async e => {
    e.preventDefault();
    const row = folders.find(n => n.id === el("folders").value);
    if (!row || busy || (row.id === "@all" && !el("whole").checked)) return;
    const form = { browser: products.value, label: el("label").value.trim(), root: row.id, stamp: row.stamp };
    if (consentRequired) {
      const granted = await b.permissions.request({ data_collection: ["bookmarksInfo"] }).catch(() => false);
      if (!granted) { notice.textContent = t("allowSharing"); return; }
    }
    if (!el("picker").hidden) run({ cmd: "connect", form });
  };
  el("unlink").onclick = () => page("confirm");
  el("back").onclick = el("cancel").onclick = showCurrent;
  el("disconnect").onclick = () => run({ cmd: "disconnect", profile: current.profile });
  el("refresh").onclick = () => run({ cmd: "sync-now" });
  el("resume").onclick = () => run({ cmd: "resume-mirror" });
  showCurrent();
}
