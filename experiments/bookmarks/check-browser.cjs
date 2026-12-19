/* Developer QA only. Playwright must own a new, throwaway, signed-out profile.
 *   node experiments/bookmarks/check-browser.cjs dist/bookmarks-lab
 *   node experiments/bookmarks/check-browser.cjs dist/bookmarks-lab --edge-demo
 *   node experiments/bookmarks/check-browser.cjs dist/bookmarks-lab --webkit-demo
 */
"use strict";
const { chromium, webkit } = require("playwright-core");
const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs/promises");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const root = path.resolve(process.argv[2]);
const edge = process.argv.includes("--edge-demo");
const wk = process.argv.includes("--webkit-demo");
const label = wk ? "webkit" : edge ? "edge" : "chromium";
const args = ["--disable-background-networking", "--disable-sync", "--disable-component-update",
              "--no-first-run", "--no-default-browser-check", "--host-resolver-rules=MAP * ~NOTFOUND",
              "--proxy-server=http://127.0.0.1:1"];
const ext = path.join(root, "extension");
const issues = [];
const picture = process.env.LAB_PICTURES;
async function snap(page, name) {
  // WebKit screenshots inject a stylesheet the page correctly rejects. Keep
  // CSP intact and test layout via computed styles and dimensions in that port.
  if (picture && !wk) await page.screenshot({path: path.join(picture, name + ".png"), fullPage: true});
}
async function prepare(context, url) {
  const page = await context.newPage();
  page.setDefaultTimeout(6500);
  page.on("pageerror", error => issues.push(error.message));
  page.on("console", m => { if (m.type() === "error") issues.push(m.text().slice(0, 250)); });
  page.on("request", r => { if (/^https?:/.test(r.url())) issues.push("Network request"); });
  if (wk) {
    // On Windows the offline WebKit port can reject file: navigations.
    await page.setContent(await fs.readFile(path.join(root, "Skyfold-Bookmark-Lab.html"), "utf8"));
  } else {
    await page.goto(url, {waitUntil: "load"});
  }
  return page;
}
async function title(page, side) {
  await page.waitForFunction(() => !document.querySelector("main").inert);
  return page.locator("#" + side + " .name bdi").first().innerText();
}

// Bytes in both directions are native-messaging frames. There is deliberately
// no registry change, production native host, live login or browser permission.
function fixtureMessages(ticket) {
  const { nonce } = ticket;
  const messages = [ticket, { cmd: "read", nonce }, { cmd: "simulate-rename", nonce }, { cmd: "read", nonce }];
  const frames = messages.flatMap(m => {
    const b = Buffer.from(JSON.stringify(m));
    const n = Buffer.alloc(4);
    n.writeUInt32LE(b.length);
    return [n, b];
  });
  const py = spawnSync(process.env.LAB_PYTHON || "python", ["-m", "experiments.bookmarks.loopback"], {
    input: Buffer.concat(frames), timeout: 30000, windowsHide: true
  });
  if (py.status !== 0) throw new Error("The offline Python fixture did not start. Check LAB_PYTHON.");
  let tail = py.stdout;
  const results = messages.map(() => {
    const n = tail.readUInt32LE();
    const msg = JSON.parse(tail.subarray(4, 4 + n));
    tail = tail.subarray(n + 4);
    assert.ok(msg.ok && msg.offline && msg.writes === 1);
    return msg;
  });
  assert.equal(tail.length, 0);
  assert.deepEqual(results[0], results[1]);
  assert.deepEqual(results[2], results[3]);
  assert.equal(results[0].recordName, results[2].recordName);
  assert.notEqual(results[0].tag, results[2].tag);
  return results;
}

async function loopback(page) {
  const before = await page.evaluate(async () => new BookmarksLab.Lab(chrome).load());
  const { nonce, pc } = before;
  assert.equal(pc.length, 1);
  const { title, url, folder } = pc[0];
  const responses = fixtureMessages({ cmd: "start", nonce, title, url, folder });
  await page.evaluate(async ({ before, responses }) => {
    const lab = new BookmarksLab.Lab(chrome);
    await navigator.locks.request("skyfold-bookmark-lab", async () => {
      let s = before;
      for (const response of responses) s = await lab.acceptReadback(s, response);
    });
  }, { before, responses });
  await page.locator("#reload").click();
  await page.waitForFunction(() => document.querySelector("#preview").textContent.includes("Simulated Safari → PC"));
  await page.locator("#sync").click();
  await page.waitForFunction(() => !document.querySelector("main").inert);
  const after = await page.evaluate(async () => new BookmarksLab.Lab(chrome).load());
  assert.equal(after.pc.length, 1);
  assert.equal(after.pc[0].id, pc[0].id);
  assert.equal(after.pc[0].url, url);
  assert.equal(after.pc[0].title, title + " from Safari");
  assert.equal(after.pairs[0].safari, responses[2].recordName);
  assert.equal(after.probeTag, responses[2].tag);
  console.log("PASS real browser ID → native frames → offline Python zone → same browser ID, one create");
}

async function checkFile(page) {
  const before = await page.evaluate(async () => new BookmarksLab.Lab(chrome).load());
  const { nonce, pc } = before;
  const { title, url, folder } = pc[0];
  const replies = fixtureMessages({ cmd: "start", nonce, title, url, folder });
  const old = replies[0].html, positive = replies[2].html;
  const cases = [old, positive.replace(nonce, "other"), "x".repeat(33000),
                 positive.replace("</A>", "</A><script>throw 1</script>"),
                 positive.replace("</A>", "</A>\n<DT><A HREF=\"https://other.invalid/\">Other</A>"),
                 positive.replace("Skyfold Lab", "Different"), positive.slice(0, -10)];
  await page.locator("summary").last().click();
  for (const html of [...cases, positive.replaceAll("\n", "\r\n")]) {
    await page.locator("#return-file").setInputFiles({
      name: "Safari Bookmarks.html", mimeType: "text/html", buffer: Buffer.from(html)
    });
    await page.waitForFunction(() => !document.querySelector("main").inert);
    const result = await page.locator("#return-result").innerText();
    if (cases.includes(html)) {
      assert.match(result, /Nothing imported|32 KiB/);
      assert.equal(await page.locator("#safari .entry").count(), 0);
    } else {
      assert.match(result, /expected rename was found/);
      assert.equal(await page.locator("#safari .entry").count(), 1);
    }
    assert.equal(await page.locator("#pc bdi").innerText(), title);
  }
  await page.locator("#sync").click();
  await page.waitForFunction(() => !document.querySelector("main").inert);
  const after = await page.evaluate(async () => new BookmarksLab.Lab(chrome).load());
  assert.equal(after.pc[0].id, pc[0].id);
  assert.equal(after.pc[0].url, pc[0].url);
  assert.equal(after.pc[0].title, title + " from Safari");
  console.log("PASS actual Skyfold HTML → staged title → original browser ID, seven rejected files");
}

// Drive the real bookmark API outside the lab's model. This test runs only in
// the disposable Playwright profile and never reads a pre-existing browser tree.
async function manager(page) {
  const seed = await page.evaluate(async () => {
    const state = await new BookmarksLab.Lab(chrome).load();
    const other = await chrome.bookmarks.create({title: "Safari Bookmarks"});
    const separate = await chrome.bookmarks.create({parentId: other.id, title: "Outside the experiment",
                                                    url: "https://example.com/outside"});
    return { id: state.pc[0].id.split("/")[0], folder: state.tree.folders[1].id,
             root: state.tree.root.id, other: other.id, separate: separate.id };
  });
  await page.locator("#sync").click();
  await page.waitForFunction(() => !document.querySelector("main").inert);
  await page.evaluate(async seed => {
    await chrome.bookmarks.update(seed.id, { title: "Edited with the browser" });
    await chrome.bookmarks.move(seed.id, { parentId: seed.folder });
  }, seed);
  await page.locator("#reload").click();
  await page.waitForFunction(() => document.querySelector("#preview").textContent.includes("Move to Projects"));
  await page.locator("#sync").click();
  assert.equal(await title(page, "safari"), "Edited with the browser");
  const external = await page.evaluate(async seed => {
    const s = await new BookmarksLab.Lab(chrome).load();
    return chrome.bookmarks.create({title: "New in browser", parentId: seed.folder,
                                    url: BookmarksLab.prefix(s.nonce) + "new-in-manager"});
  }, seed);
  await page.locator("#reload").click();
  await page.locator("#sync").click();
  await page.waitForFunction(() => !document.querySelector("main").inert);
  assert.equal(await page.locator("#safari .entry").count(), 2);
  await page.evaluate(async ({id, other}) => {
    await chrome.bookmarks.move(id, {parentId: other});
  }, {id: external.id, other: seed.other});
  await page.locator("#reload").click();
  await page.waitForFunction(() => document.querySelector("#preview").textContent.includes("One copy is missing"));
  assert.ok(await page.locator("#sync").isDisabled());
  assert.equal(await page.locator("#safari .entry").count(), 2);
  assert.equal(await page.locator("#pc .entry").count(), 1);
  await page.evaluate(async seed => {
    await chrome.bookmarks.update(seed.root, { title: "No longer a lab" });
  }, seed);
  await page.locator("#reload").click();
  await page.locator("#problem").waitFor();
  assert.ok(await page.locator("#workspace").isHidden());
  const others = await page.evaluate(outer => chrome.bookmarks.getChildren(outer), seed.other);
  assert.deepEqual(others.map(n => n.id), [seed.separate, external.id]);
  assert.equal(others[0].title, "Outside the experiment");
  console.log("PASS native edit, move, external creation, missing link, renamed test root, untouched other folder");
}
async function testFlow(page, native) {
  const first = await title(page, "pc");
  assert.match(first, /^Skyfold test [a-f0-9]{12}$/);
  await page.locator("#sync").click();
  assert.equal(await title(page, "safari"), first);
  await page.locator("#rename").click();
  const renamed = first + " from Safari";
  assert.equal(await title(page, "safari"), renamed);
  assert.equal(await title(page, "pc"), first);
  await page.locator("#sync").click();
  assert.equal(await title(page, "pc"), renamed);
  await page.locator("#safari .row-actions button").first().click();
  await page.locator("#slug").fill("new-address");
  await page.locator("#folder").selectOption("Projects");
  await page.locator("#form [type=submit]").click();
  await page.locator("#sync").click();
  assert.equal(await title(page, "pc"), renamed);
  assert.equal(await page.locator("#pc .group").last().locator(".entry").count(), 1);
  assert.match(await page.locator("#pc .url").innerText(), /new-address$/);
  await page.locator("#hide").click();
  assert.equal(await title(page, "pc"), renamed);
  assert.equal(await page.locator("#sync").isDisabled(), true);
  assert.equal(await page.locator("#safari .entry").count(), 0);
  await page.locator("#hide").click();
  assert.equal(await title(page, "safari"), renamed);
  await page.locator("[data-side=safari]").click();
  await page.locator("#title").fill("Another & <test>");
  await page.locator("#slug").fill("new-address");
  await page.locator("#form [type=submit]").click();
  await page.locator("#sync").click();
  await page.waitForFunction(() => !document.querySelector("main").inert);
  assert.equal(await page.locator("#pc .entry").count(), 2);
  const download = page.waitForEvent("download");
  await page.locator("#pc .row-actions button").nth(1).click();
  const downloaded = await download;
  const html = await fs.readFile(await downloaded.path(), "utf-8");
  assert.match(html, /Another &amp; &lt;test&gt;/);
  assert.equal(html.match(/<A HREF=/g).length, 1);
  assert.ok(!html.includes(first));
  await downloaded.delete();
  if (native) {
    await page.reload();
    assert.equal(await title(page, "pc"), "Another & <test>");
    assert.equal(await page.locator("#pc .entry").count(), 2);
    assert.equal(await page.locator("#sync").isDisabled(), true);
  }
  for (const side of ["pc", "safari"]) {
    await page.locator("#" + side + " .group").last().locator(".row-actions button").first().click();
    await page.locator("#title").fill("Different " + side);
    await page.locator("#form [type=submit]").click();
  }
  await page.waitForFunction(() => !document.querySelector("main").inert);
  assert.match(await page.locator("#preview").innerText(), /Both copies changed/);
  assert.ok(await page.locator("#sync").isDisabled());
  if (native) await snap(page, "extension-conflict");
  await page.locator("#both").click();
  await page.locator("#sync").click();
  await page.waitForFunction(() => !document.querySelector("main").inert);
  for (const side of ["pc", "safari"]) {
    const labels = await page.locator("#" + side + " bdi").allTextContents();
    assert.deepEqual(labels.sort(), ["Another & <test>", "Different pc", "Different safari"]);
  }
  assert.ok(await page.locator("#sync").isDisabled());
  console.log("PASS create, return rename, move, address edit, deletion hold, duplicate URL, export, conflict, keep both");
}
async function run() {
  if (!edge && !wk) args.push("--disable-extensions-except=" + ext, "--load-extension=" + ext);
  // A blank directory argument makes Playwright create and remove a temporary profile.
  const launchOptions = {
    channel: edge ? "msedge" : "chromium",
    ...(process.env.LAB_BROWSER ? {executablePath: process.env.LAB_BROWSER} : {}),
    timeout: 20000, headless: true, args, chromiumSandbox: true
  };
  const previewOptions = {
    offline: true, acceptDownloads: true,
    colorScheme: "dark", viewport: {width: 1190, height: 800}
  };
  const browser = wk ? await webkit.launch({ headless: true, timeout: 20000 }) :
    edge ? await chromium.launch(launchOptions) : null;
  const context = browser ? await browser.newContext(previewOptions) :
    await chromium.launchPersistentContext("", { ...launchOptions, ...previewOptions });
  try {
    console.log("New temporary profile", context.browser()?.version(), label);
    const demo = await prepare(context, pathToFileURL(path.join(root, "Skyfold-Bookmark-Lab.html")).href);
    await demo.locator("#workspace").waitFor();
    assert.equal(await demo.locator(".grid").evaluate(e => getComputedStyle(e).display), "grid");
    await snap(demo, label + "-demo");
    for (const width of [320, 375, 768, 1024, 1280]) {
      await demo.setViewportSize({ width, height: 800 });
      assert.ok(await demo.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "Overflow at " + width);
    }
    await demo.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await demo.setViewportSize({ width: 375, height: 812 });
    await snap(demo, label + "-small");
    await testFlow(demo, false);
    if (browser) {
      assert.deepEqual(issues, []);
      return;
    }
    const worker = context.serviceWorkers().find(w => w.url().endsWith("/open.js")) ||
      await context.waitForEvent("serviceworker", { predicate: w => w.url().endsWith("/open.js"), timeout: 6500 });
    const url = new URL("index.html", worker.url()).href;
    const page = await prepare(context, url);
    await page.locator("#setup").waitFor();
    assert.ok(await page.locator("#start").isDisabled());
    await page.locator("#consent").check();
    await page.locator("#start").click();
    await page.locator("#workspace").waitFor();
    console.log("PASS explicit setup with browser bookmarks API");
    if (process.argv.includes("--wire")) await loopback(page);
    else if (process.argv.includes("--return-file")) await checkFile(page);
    else if (process.argv.includes("--manager")) await manager(page);
    else await testFlow(page, true);
  } catch (error) {
    if (issues.length) console.error(issues);
    throw error;
  } finally {
    await context.close();
    await browser?.close();
  }
  assert.deepEqual(issues, []);
}
run().catch(error => { console.error(error); process.exitCode = 1; });
