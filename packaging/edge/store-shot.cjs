// Developer preview only. No extension, browser profile or native host is required.
"use strict";

const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

async function render() {
  const browser = await chromium.launch({
    channel: "chromium", headless: true, chromiumSandbox: true,
    args: ["--disable-extensions", "--disable-sync", "--disable-background-networking", "--disable-component-update",
           "--proxy-server=http://127.0.0.1:1", "--host-resolver-rules=MAP * ~NOTFOUND"]
  });
  try {
    const ctx = await browser.newContext({
      offline: true, colorScheme: "dark", locale: "en-GB", timezoneId: "UTC",
      viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1
    });
    const popup = await ctx.newPage();
    const words = require("../../extension/_locales/en/messages.json");
    await popup.addInitScript((words) => {
      globalThis.browser = { storage: { local: { get: async () => ({
        count: 48, updated: "2026-12-01T09:30:00Z", checked: "2026-12-01T09:41:00Z"
      }) } }, i18n: { getUILanguage: () => "en", getMessage: (key, subs = []) => (words[key]?.message ?? "").replace(/\$(\w+)\$/g, (_, name) =>
        [].concat(subs)[(words[key].placeholders?.[name.toLowerCase()]?.content.slice(1) ?? 1) - 1] ?? "") } };
    }, words);
    const file = name => pathToFileURL(path.resolve(__dirname, name)).href;
    await popup.goto(file("../../dist/extension/store/popup.html"));
    await popup.getByText("48 bookmarks", { exact: true }).waitFor({ timeout: 5000 });
    assert.ok(await popup.evaluate(() => getComputedStyle(document.body).getPropertyValue("--width").trim()));
    assert.equal(await popup.locator("time").count(), 2);
    assert.ok(await popup.locator("#warning").isVisible());
    await popup.locator("body").screenshot({ path: path.join(__dirname, "popup-sample.png") });

    const listing = await ctx.newPage();
    await listing.goto(file("store-shot.html"));
    await listing.evaluate(() => Promise.all(Array.from(document.images, img => img.decode())));
    const fits = await listing.evaluate(() => {
      const panel = document.querySelector(".popup").getBoundingClientRect();
      const frame = document.querySelector(".win").getBoundingClientRect();
      const menus = Array.from(document.querySelectorAll(".menu"), menu => menu.getBoundingClientRect());
      return panel.left > frame.left && panel.right < frame.right && panel.bottom < frame.bottom &&
        document.querySelector(".head").getBoundingClientRect().bottom <= innerHeight &&
        menus.every(m => m.bottom < panel.top || m.right < panel.left);
    });
    assert.ok(fits, "Check the store preview layout before capturing.");
    await listing.screenshot({ path: path.join(__dirname, "screenshot-1280x800.png") });
  } finally {
    await browser.close();
  }
}
render().catch(error => { console.error(error); process.exitCode = 1; });
