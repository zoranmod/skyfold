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

function addTime(label, iso) {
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
  panel.append(row);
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
loadStatus();
