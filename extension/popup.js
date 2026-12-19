"use strict";
const b = globalThis.browser ?? globalThis.chrome;
const panel = document.getElementById("status");
const btn = document.getElementById("sync");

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
    value.textContent = iso ? "Unavailable" : "Never";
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
    panel.textContent = "No copy yet. Choose Update now to check Skyfold.";
    return;
  }
  const count = document.createElement("div");
  count.className = "count";
  count.textContent = st.count.toLocaleString() + (st.count === 1 ? " bookmark" : " bookmarks");
  panel.append(count);
  addTime("Read from iCloud", st.updated);
  addTime("Folder checked", st.checked);
}

async function loadStatus() {
  try {
    show(await b.storage.local.get(["count", "updated", "checked", "error"]));
  } catch {
    show({ error: "Couldn't read the last status. Try Update now." });
  } finally {
    btn.disabled = false;
  }
}

btn.addEventListener("click", async () => {
  btn.disabled = true;
  btn.textContent = "Updating…";
  try {
    const res = await b.runtime.sendMessage({ cmd: "sync-now" });
    show(res && res.ok ? res : { error: (res && res.error) || "Couldn't update." });
  } catch {
    show({ error: "Couldn't reach the extension. Please try again." });
  } finally {
    btn.disabled = false;
    btn.textContent = "Update now";
  }
});

loadStatus();
