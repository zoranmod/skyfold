# Safari bookmarks · supervised protocol study

**A bookmark created and edited entirely in iPhone Safari also acquired a second identity with its old title and URL. No general write support.** The portable client still treats Safari as a read-only source. The lab's LocalAdapter continues to reject real endpoints. A private read-only run used an existing owner-approved session with Skyfold stopped. No account, personal values, raw records, device identifiers, session information or tokens belong in this repository.

## Evidence from the Bookmarks zone

Two full private `changes/zone` reads matched by identity and contents. The reader saw one page on each pass, distinct identities, no server errors, a change tag on every record and no tombstones. The raw archive round-tripped and the parsed HTML link list matched the exported tree. The raw archive is sensitive: the zone also returned `EncryptionInfo` and `MigrationState` records. Never send these to a log or a fixture, or include them in a mutation. HTML is a convenience copy and cannot restore server identities.

| Part | Confirmed on read | Limits |
|---|---|---|
| Envelopes | `BookmarkList` and `BookmarkLeaf` had recordName, recordChangeTag, created/modified metadata, empty pluginFields and boolean deleted=false. | The single folder trial accepted a fresh UUID. Deletion format and other create identifiers remain unverified. |
| Text | Title and leaf URL were ENCRYPTED_BYTES, base64 of UTF-8 in the web response. DateAdded, where present, was ENCRYPTED_BYTES too. | Treat date bytes as opaque. A TIMESTAMP in the old rehearsal is not evidence for a write. |
| Hierarchy | ParentFolder was a REFERENCE with action NONE and a zoneID containing zoneName Bookmarks, zoneType REGULAR_CUSTOM_ZONE and ownerRecordName. The top parent used in the older probe occurs on read. | No evidence for VALIDATE or for writing an existing root. |
| Position | BYTES containing zlib-compressed JSON. Both an empty object on some folders and default.sortValues occur. Observed populated arrays had one entry with integer changeID, string deviceIdentifier and integer sortValue. | A single snapshot cannot establish ordering history, device ownership conventions or rebalance rules. |
| Versions | Both kinds had IdentityHash (BYTES). Observed field groups include ParentAndPosition, TitleAndIdentityHash on folders and TitleURLAndIdentityHash on links, with NUMBER_INT64 generation and STRING deviceIdentifier companions. | Do not borrow opaque values from another item. Whether the service supplies or requires them is unknown. |
| Other fields | ShowIconOnly, MinimumAPIVersion, IsTabGroup and optional preview, feature and image metadata varied. | No write requirements inferred from presence or absence. |

`observe.py` recognizes these field shapes for read-only comparison. Only a single changed identity is accepted. A missing record alone is never evidence of deletion. The synthetic examples in `test_observed_shapes.py` model field types and omit all real identifiers and contents. Test mutations are hypothetical.

Apple documents [CloudKit modify operations](https://developer.apple.com/library/archive/documentation/DataManagement/Conceptual/CloudKitWebServicesReference/ModifyRecords.html) and [version tags](https://developer.apple.com/documentation/cloudkit/ckrecord/recordchangetag). Neither establishes Safari-specific write permissions or schema. A changed parent tag can matter, so any unexpected secondary change requires a stop.

### Supervised folder observation

After a Mac-side creation, repeated reads showed one additional empty BookmarkList with a populated Position, a version tag and the folder field groups above. All earlier records were unchanged. The new folder initially had a default name and a reference to Favorites. The requested top-level name and parent were **not** established by that delta. The timing alone does not identify a user action. No CloudKit mutation was sent.

A separate iPhone creation was verified. Two complete reads matched. Exactly one new empty BookmarkList appeared with the expected title, both at the raw top parent and once at the top of the exported tree. No previous record changed, including the earlier folder. This confirms the iPhone-to-web read path only. It does not establish Mac delivery, write permissions, or whether CloudKit supplies any of these fields on create.

This iPhone folder contained Title, IdentityHash, ParentFolder, Position (populated sortValues), DateAdded, MinimumAPIVersion and the generation/device pairs for TitleAndIdentityHash, ParentAndPosition, DateAdded and MinimumAPIVersion. The ShowIconOnly and IsTabGroup groups were absent. The synthetic test reproduces this shape without replaying any private value.

On the iPhone rename, two fresh complete reads agreed. The same recordName had a new recordChangeTag. ParentFolder and Position stayed identical and the new title appeared once. The changed fields were Title, IdentityHash, TitleAndIdentityHash_deviceIdentifier and TitleAndIdentityHash_generation. A title-only fixture update is not a verified Safari rename. This observation does not show who produces the companion values or that a web write could omit them.

The owner then confirmed the renamed folder was visible in Safari on the Mac after restarting Safari. This verifies delivery of this particular iPhone rename to the Mac. It cannot distinguish propagation delay from a refresh on restart. The Windows observer only read the change. No PC-to-Safari write was tested.

Two additional empty folders appeared in the same interval, one at the top and another under Favorites. Their source cannot be inferred from timing. No other existing record changed. The whole-zone single-change guard correctly stopped. Comparing the two versions of the known folder separately is useful **only for read diagnostics**. Never filter out other changes to pass a write preflight. Use a new verified snapshot as the next baseline.

The next manual link creation added a single BookmarkLeaf at the top, with the page title and expected address. Both complete reads agreed. The intended destination folder stayed empty, and no previous record changed. A matching URL alone would have incorrectly confirmed delivery to that folder. The leaf included the TitleURLAndIdentityHash, ParentAndPosition, FeatureText, DateAdded and MinimumAPIVersion field groups. The raw parent and visible tree must agree before confirming a subsequent move.

Use `check_new_top_folder` against the pre-creation snapshot to verify the raw parent as well as the displayed title and location. The export can also put an item with an absent parent at the top. Compare subsequent snapshots separately with `observe` to distinguish a rename on the same identity from another new item. Neither result grants permission to write to the observed folder.

### Supervised folder creation and follow-up

A private runner outside the repository sent one atomic create after a verified complete backup and exact dry run. The repository's `root_trial.py` only prepares and checks data. It has no session or send function. The real request used a fresh UUID, BookmarkList, Title, Position and ParentFolder with action NONE. No existing folder was an operation target. The HTTP 200 receipt matched two fresh reads showing exactly one new empty top-level folder. All prior records were unchanged at that point. The owner confirmed the name and location on the iPhone.

On the Mac the owner saw an unnamed folder after restarting Safari. Its identity was initially unclear. Later identical reads still showed the expected Title on the original record and no blank folder title anywhere in the zone. The trial folder had new position metadata and a new version tag, but still lacked IdentityHash and the TitleAndIdentityHash companions present on all other folders. This is a difference, not proof of the cause. Do not replay the create, guess missing fields, overwrite the changed version, or target an unnamed folder by appearance. The owner renamed the known trial folder on the iPhone. The formerly unnamed Mac folder immediately showed the new title. Two complete reads matched. The trial identity, parent and position were unchanged, and no other record changed. Along with the new Title and change tag, the record gained IdentityHash, MinimumAPIVersion and the generation and deviceIdentifier pairs for TitleAndIdentityHash and MinimumAPIVersion. This confirms a workaround for this folder, not which field triggered the display change.

The owner restored the folder title on the iPhone. The original identity, position and title metadata groups were retained. After a verified backup and dry run, a single conditional-scope create in the empty folder produced one BookmarkLeaf. The owner reported seeing it on both iPhone and Mac. The initial receipt and repeat full reads agreed on the name, parent and URL. No prior record changed. Opening the address on each device was not independently confirmed. The request used new local generation and device values for the title/URL, position and minimum API groups. The returned leaf had no IdentityHash. This does not establish which metadata fields Safari requires.

The isolated first-rename trial permits only a tagged update of that exact leaf at the version returned by creation. It changes the title and its group generation, checks an independent read and never retries. The network runner and all private artifacts remain outside this repository.

The earlier manually added link subsequently appeared in the intended folder with the requested title and original identity. A second link to the same address appeared at the top under a different identity. The origin of that second record is unknown. Neither link was created by the runner. A URL match is insufficient to deduplicate or select an edit target.

### Delayed duplicate after rename — stop

The conditional update received HTTP 200. Two immediate full reads showed the new title on the original identity, unchanged address and position, and no other changes. The owner first saw the new title alone on the iPhone. After reopening Safari on the Mac, the owner saw both titles on the Mac and then on the iPhone.

Two later full reads showed a separate live record for the old title in the same folder with the same URL. Its creation timestamp was about ten minutes after the rename. The confirmed renamed record and every other previously observed record were unchanged. The new record had IdentityHash and a different position. The renamed record still lacked IdentityHash. Source metadata on the additional record matched that of the earlier extra copy of a manually added link and Mac-associated observation folders. This is consistent with a device replaying older data. It does not prove which client caused it, whether missing metadata contributed, or whether a particular waiting period is sufficient.

Immediate confirmation proves only that the server accepted the change at that point. Recheck the confirmed snapshot after device sync and before any subsequent trial operation. `rename_trial.recheck` rejects a later second identity even if the original receipt is still valid. Do not adopt or delete the extra record, retry the rename, or advance to other mutations. Keep both copies for diagnosis. A future controlled retest should include a native-only baseline and an offline client rejoining before judging success.

### Separate control after the owner disabled Safari sync on the Mac

The previous rename trial remains stopped. The owner reported disabling sync on the Mac. This cannot be established from a Windows zone read. The separate control permits a single new link to a different example domain, in the original folder and only with both previous identities preserved. The runner requires the entire zone to match the saved post-duplicate snapshot before dispatch. Neither previous link is a target. A clean immediate read cannot rule out another late duplicate or prove which device caused one.

The owner saw the new control on the iPhone. A fresh backup and exact dry run preceded one conditional rename, which changed only the title and its generation. The original record identity, position, URL and parent stayed the same. The owner saw the new name once and no old name on iPhone. Paired full reads immediately after the update, after 10 minutes 51 seconds and after 15 minutes 25 seconds agreed. There was one control URL and no new record. Both earlier links were preserved.

The owner then re-enabled Safari sync on the Mac and selected Merge. The Mac briefly showed the earlier control title, then only the new one alongside the two original links. Two complete reads after that report and another two 15 minutes 22 seconds later matched the confirmed post-rename snapshot exactly. The control retained its identity and had one URL occurrence. Both older records remained present. No programmatic write took place during the rejoin test.

The transient display of the old name is not evidence of a separate CloudKit record. In contrast, the earlier duplicate had a distinct identity. This control used a different URL and a fresh identity. It cannot determine the cause of the earlier duplication or guarantee that later merges are safe. Keep production Safari writes disabled.

### Address edit after the Mac rejoined

The Mac's Safari Edit Bookmarks address column showed the original URL before dispatch. One atomic conditional update of the confirmed leaf changed only URL and the title/URL group generation. The HTTP 200 receipt, a pair of immediate full reads and further reads at approximately one, five and fifteen minutes agreed on the new URL. The identifier, title, parent, position and all unrelated records were unchanged. No extra record appeared. No retry was sent.

The owner reported the old address on the iPhone at initial inspection. Direct checks of the Mac address column still showed the old address initially, after five minutes and after fifteen minutes. The menu title alone could not distinguish the two values. This demonstrates failed end-to-end confirmation during observation, without establishing the cause or ruling out later delivery. Do not advance to move, reorder or deletion while the views disagree.

An independent Rust client [documents a different write path](https://github.com/euank/icloud-safari-rs/blob/2612b004c30185a7df4b7b5af543336ad827ff7b/docs/WRITE-PROTOCOL.md#implemented-safe-subset). Its [validation limits](https://github.com/euank/icloud-safari-rs/blob/2612b004c30185a7df4b7b5af543336ad827ff7b/docs/VALIDATION.md#L29-L36) distinguish server readback from native display. The [live bookmark test](https://github.com/euank/icloud-safari-rs/blob/2612b004c30185a7df4b7b5af543336ad827ff7b/tests/live_crud.rs#L151-L172) changes the title. It does not establish a fix for URL delivery. A useful separate control would be a native Safari URL edit on an independent test link, comparing both devices and read-only web snapshots. No live experiment should assume server acknowledgement alone proves device convergence.

### Delayed address delivery and second duplicate

Paired complete web reads still agreed with the original edit more than 100 minutes after dispatch. There was one edited leaf. The owner subsequently saw the new address on the iPhone without another edit. The Mac still showed the previous address in one row in Edit Bookmarks. The exact time the phone received the edit is unknown.

After the owner quit and reopened Safari on the Mac, the Mac address column showed two leaves with the same title, one at each address. Two complete reads found one additional record and no removals. The original matched its receipt exactly, including its new URL and version. The old address appeared with another record name approximately 111 minutes after dispatch. Only one other record changed, an earlier trial sibling that gained preview and feature metadata. No record outside the trial folder changed. Neither copy was deleted. No write was repeated.

The new copy and the earlier delayed copy following the first rename shared the same creating device field and the same title group writer. These differed from the trial originals. Both additional leaves carried IdentityHash. Both originals lacked it. This establishes a repeated pattern, not which physical device initiated the change, whether the field was causal, or whether reopening Safari triggered a reconciliation that was already pending. The web receipts for creation, rename and address edit had intact writer fields and successive title group versions. They do not establish the local merge state on either device.

A [third-party reconstruction for iOS 26.1](https://github.com/EthanArbuckle/iPhone18-3_26.1_23B85_Restore/blob/90aa0cfe59d9682b4265e1354c8b19ec3c7823ab/System/Library/PrivateFrameworks/WebBookmarks.framework/WebBookmarks/WebBookmarkCollection.mm#L13394-L13462) shows one duplicate check comparing both title and address for different server identities. This could explain why two versions survive. It does not explain the creation of the second identity or establish the behavior of the tested Mac.

The isolated URL trial now checks its original writer companions. After server readback, `url_trial.recheck` requires an unchanged later zone and a single matching address independently observed in the trial folder on each device. No application code consumes this helper as permission to write. The observed case fails both checks. Do not try to correct it with another update, a force operation, or an automatic deletion. A separate disposable-account comparison of native-only creation and editing with both clients online would help isolate restart and merge behavior.

### Native iPhone control in the same trial folder

The owner saved a distinct bookmark on the iPhone. It initially appeared at the top level, matching the location the owner saw in Edit Bookmark. Moving it into the existing trial folder on the iPhone preserved the record name. Only the parent, position and their version and writer fields changed. The Mac and two full zone reads showed one matching entry in that folder.

The owner edited only the address and confirmed that the iPhone retained the new value after reopening Safari. For roughly 56 minutes the last observed Mac and CloudKit values remained the old address. After the owner changed only the title, both the new title and the new address appeared on the original record. The title group counter had advanced by two since the move. The position was unchanged. There was no intermediate web observation of the new address alone.

A second record with the old title and address was created 16.23 seconds after the original record's modification, according to server timestamps. The Mac showed both entries. Four full zone reads agreed on the result. All pre-existing records except the control were unchanged. The new record's creator and title group writer matched those on both earlier delayed copies. Both differed from the iPhone control's corresponding values. Both control versions had IdentityHash before and after the edit.

Skyfold issued no Safari mutation during this control. This reproduces the symptom without a web edit or a missing IdentityHash on the edited bookmark. It does not identify the client responsible, prove that renaming forced delivery, or clear the experimental write path. The parent was still the original trial folder and the account and other clients were shared. Preserve both identities. Never deduplicate by title, address or creation time alone.

## Boundaries of this run

The owner authorized the main account for a supervised test. Stop all Skyfold copies before a session read. Validate the existing saved session only. No fallback login. Keep the verified raw and HTML backup private, outside the repository. Recheck it against a fresh complete snapshot immediately before writing and create a fresh backup if the snapshot changed.

A manually made observation folder is never owned by the experiment. Only one new top-level **Skyfold test** folder and new descendants created by this run may be targets. Never adopt a same-name folder, change a protected root, or target an existing bookmark. Every request needs a local dry run, a durable attempt record, independent readback and device confirmation before the next operation. Do not automatically resend an uncertain operation. A server reply alone cannot prove Safari interoperability. Keep production writes off until all device checks and recovery tests pass.

## Request contract and synthetic timeline

Each step is one POST to records/modify, atomic true, one operation in the zone. No force, replace, redirect, bulk edit, cascading folder deletion or automatic retry. A fixed list of synthetic operations limits the experiment. The client checks the entire snapshot against previously confirmed creations, including unchanged siblings and parents. It starts from an empty simulated zone and cannot adopt an existing folder, even by matching name. It serializes via the pinned pyicloud CKModifyRequest model. The local adapter accepts only its two fixture routes. The synthetic server is in test_transport.py.

| Order / dry-run argument | Operation | Checked in the fixture |
|---|---|---|
| 1 root | create BookmarkList | One Skyfold test at the top |
| 2 link | create BookmarkLeaf | First appears once in the new folder |
| 3 rename | update Title | Same identity, new tag and title, unchanged address |
| 4 url | update URL | Same identity and edited title, new address and version |
| 5 folder | create BookmarkList | One Shelf under the test root |
| 6 move | update ParentFolder | Same First identity under Shelf, no copy at the old location |
| 7 second | create BookmarkLeaf | Two different identities, ordered First then Second |
| 8 reorder | update Position | Second comes first. The other record is unchanged. |
| 9 delete | delete Second with its tag | One explicit tombstone. Only First remains visible. **Do not run as written:** see "What Apple's own client does" below. |
| 10 conflict | update First with its now stale tag | The simulated device wins. The server returns CONFLICT. The unsent PC version and the device copy are held separately in memory. Processing stops. |

The conflict pair is volatile. The proposed PC copy has no change tag and is never automatically sent. Closing this experiment discards it. The browser lab's explicit keep-both choice is a separate simulation. No durable conflict queue, live bridge or device proof exists.

After a dispatch, even a timeout triggers a fresh zone read attempt. Confirmation requires exactly one successful matching response, a fresh tag for a live record, and the entire expected readback. A changed count, unknown field, wrong identity, extra response, stale tag, lost reply or ambiguous deletion latches a stop. Only the fully expected simulated conflict produces a pair. A failed call cannot be replayed on that writer.

## Repeat without a login

From the repository root in the development environment, run these commands. Dry-run prints one synthetic JSON request with a fictional tag on updates and deletes. It never starts a server or submits the preceding operations.

~~~powershell
python -m experiments.bookmarks.transport --dry-run move
python -m pytest -q experiments/bookmarks
node --test experiments/bookmarks/test_sync.cjs
~~~

The existing browser exercise is described in experiments/bookmarks/README.md. It checks a temporary Chromium profile, a local extension, and a separate single-create native framing exercise. That exercise uses probe.py. It does not connect the new ten-step rehearsal to a device.

## What Apple's own client does (code reading, December 2026)

Source: the public third-party reconstruction of iOS 26.1 (`EthanArbuckle/iPhone18-3_26.1_23B85_Restore`, commit `90aa0cfe59d9682b4265e1354c8b19ec3c7823ab`, `SafariSupport.bundle`). It is decompiled iOS code, not Apple documentation, and says nothing certain about the Mac. No request was sent for this reading.

- A server record is matched to a local bookmark by record name only. Title, address, position and IdentityHash are not used to find a match.
- Changed fields merge per group. The higher generation wins. Receiving an edited record changes the existing bookmark and never creates a second one.
- A new record name appears only when a client reports a local bookmark that has no server identity as a new one. This fits the delayed copies above, including the one that appeared without any Skyfold write. Which client did it is still unproven.
- A mismatched IdentityHash is only logged. Its absence is not the cause of the duplicates.
- Deletion is a field, `Deleted` = 1 with a raised generation, not removal of the record. Step 9 of the trial, which deletes the record, does not match and must be redesigned before anyone runs it.
- Records with MinimumAPIVersion above 4 are treated as deleted by this version.

A web write therefore cannot prevent the duplicates: a client that adds its old copy again does so on its own. Direct Safari writes stay off. Next check without any Skyfold write: turn off Safari in iCloud on the Mac, edit the title and address of a trial bookmark on the iPhone, and compare on another device a day later.
