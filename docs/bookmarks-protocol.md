# Safari bookmarks · isolated write rehearsal

**Status: offline only. No Apple session, zone capture, device observation or live write.** The test account and device session were deferred by the owner. There is no real write timeline, device screenshot, recovery confirmation time or sanitized Apple fixture. The shipping extension and app still export one way.

## What the reader knows

Skyfold's existing reader posts to the private Safari bookmarks database, zone Bookmarks, at changes/zone. It collects pages using the next sync token. See skyfold/bookmarks.py, fetch, build, _text and _order. Reading a field does not establish that a web session can write it. The list used for display drops placeholders, some deleted items, Reading List and tab groups. Never compare the display list to authorize a write.

| Part | Reader behaviour or locally tested representation | Still unknown on a device |
|---|---|---|
| Identity | recordName identifies a BookmarkLeaf or BookmarkList. The lab invents identifiers and never derives identity from a URL, title or path. | Allowed identifier format, reserved parents and ownership conventions |
| Version | In the experiment an update or delete carries the last confirmed recordChangeTag. A create has no tag. | Exact conflict status, error body, field partials and tag changes in related records |
| Title, URL | The reader accepts strings and decodes ENCRYPTED_BYTES. The candidate uses UTF-8 then base64. URL is absent on folders. | Accepted field types, device metadata and server processing. Base64 is an encoding only. |
| ParentFolder | A REFERENCE with a recordName. The experiment adds action VALIDATE. It uses the existing probe's TOP constant only for the new test root. | Whether TOP is writable, the action and whether moving also updates either parent |
| DateAdded | Candidate TIMESTAMP in milliseconds, unchanged after creation | Required timestamps, generated values and units on write |
| Position | The reader looks for sortValues under default or at the top level. It considers the highest changeID and numeric or string sortValue. It tries compressed or raw JSON. The candidate only emits base64 of zlib JSON with one integer sortValue, integer changeID and a fictional deviceIdentifier. | How Safari combines positions across devices, maintains history, chooses an identifier or rebalances siblings. A changed sort value in the mock is no proof of a valid Safari reorder. |
| Deletion | Reader recognises a top-level deleted flag and a Deleted field. The fixture requires a single explicit tombstone with the correct identity. | Actual tombstone, field type, lifetime and whether a separate record must change |
| Other fields | Unknown metadata or extra fields stop the rehearsal. Nothing is copied from an unrelated record. | Required server fields, integrity values, checksums, or any device-only data. No computation or acceptance is assumed. |

## Request contract and synthetic timeline

Each step is one POST to records/modify, atomic true, one operation in the zone. No force, replace, redirect, bulk edit, cascading folder deletion or automatic retry. A fixed list of synthetic operations limits the experiment. The client checks the entire snapshot against previously confirmed creations, including unchanged siblings and parents. It starts from an empty simulated zone and cannot adopt an existing folder, even by matching name. It serializes via the pinned pyicloud CKModifyRequest model. The local adapter accepts only its two fixture routes. The synthetic server is in test_transport.py.

| Order / dry-run argument | Operation | Checked in the fixture |
|---|---|---|
| 1 root | create BookmarkList | One Skyfold test at the top |
| 2 link | create BookmarkLeaf | First appears once in the new folder |
| 3 rename | update Title | Same identity, new tag and title, unchanged address |
| 4 folder | create BookmarkList | One Shelf under the test root |
| 5 move | update ParentFolder | Same First identity under Shelf, no copy at the old location |
| 6 second | create BookmarkLeaf | Two different identities, ordered First then Second |
| 7 reorder | update Position | Second comes first. The other record is unchanged. |
| 8 delete | delete Second with its tag | One explicit tombstone. Only First remains visible. |
| 9 conflict | update First with its now stale tag | The simulated device wins. The server returns CONFLICT. The unsent PC version and the device copy are held separately in memory. Processing stops. |

The conflict pair is volatile. The proposed PC copy has no change tag and is never automatically sent. Closing this experiment discards it. The browser lab's explicit keep-both choice is a separate simulation. No durable conflict queue, live bridge or device proof exists.

After a dispatch, even a timeout triggers a fresh zone read attempt. Confirmation requires exactly one successful matching response, a fresh tag for a live record, and the entire expected readback. A changed count, unknown field, wrong identity, extra response, stale tag, lost reply or ambiguous deletion latches a stop. Only the fully expected simulated conflict produces a pair. A failed call cannot be replayed on that writer.

## Repeat without a login

From the repository root in the development environment, run these commands. Dry-run prints one synthetic JSON request with a fictional tag. It never starts a server or submits the preceding operations.

~~~powershell
python -m experiments.bookmarks.transport --dry-run move
python -m pytest -q experiments/bookmarks
node --test experiments/bookmarks/test_sync.cjs
~~~

The existing browser exercise is described in experiments/bookmarks/README.md. It checks a temporary Chromium profile, a local extension, and a separate single-create native framing exercise. That exercise uses probe.py. It does not connect the new nine-step rehearsal to a device.

## Gate for a later, supervised test

1. Use a separate portable build, a fresh data directory and the owner's separate test account only. The owner enters all credentials and codes personally. No main app profile or installed session may be opened. No live transport exists in this branch.
2. Start read-only. Collect two raw, complete snapshots in memory around **one** manual Safari change at a time. Try add, rename, move, reorder and delete separately. Observe the real types, metadata, zone counts and identities. The observe module reports only known shapes and rejects ambiguity. A new type or multi-record change calls for review. Never save raw replies or personal values. Reconstruct redacted fixtures with fictional values before adapting the protocol.
3. Before any write, obtain and timestamp the owner's confirmation that Safari sync is on for the separate account, bookmarks were exported and the owner knows Settings → Data Recovery → Restore Bookmarks on iCloud.com. Stop if any condition is missing. Never use a manually created Safari record as the target.
4. Review the actual schema and recovery plan before enabling any separate live adapter. Use a durable per-run ownership and attempt journal with no raw identities. One new Skyfold test folder only. Confirm every step by an independent read and a visual device check before advancing. Stop on any unexpected response or change. Leave all foreign records alone.
5. Finally use an empty Chromium or Edge profile and the portable build, test one change at a time each way and verify a conflict with a simultaneous device rename. Device screenshots must exclude unrelated content and account identifiers. Do not enable shipping writes until that evidence exists.
