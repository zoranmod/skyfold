"use strict";

// No work on startup or install. The user opens the test explicitly.
chrome.action.onClicked.addListener(() => {
  chrome.tabs.create({ url: chrome.runtime.getURL("index.html") });
});
