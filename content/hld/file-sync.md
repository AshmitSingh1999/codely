# Design file storage and sync (Dropbox)

Storing files is the easy part. The question is really about agreement: several devices change the same folder, sometimes offline, and all must end with the same content without losing anyone's work.

## Requirements

**Functional**

1. Put a file in a folder on one device and see it on the others.
2. Edit offline and sync later.
3. Share a folder with other users.
4. Restore older versions for 30 days.

**Non-functional**

- Never lose or silently overwrite an acknowledged change.
- A small change reaches other online devices within 5 seconds at p95.
- Upload only the parts that changed.
- Metadata order is strict within one shared folder. Order between folders does not matter.

**Out of scope:** real-time co-editing, full-text search, previews, end-to-end encryption.

## Estimates

Assumptions: 50M daily users, 10 file changes each per day, 1 MB of new block data per change after deduplication, 500 bytes of metadata per change, 30M devices online at once, and peak at 3 times average.

```
commits       = 50M x 10                 = 500M per day
              = 500M / 86,400            = 5,800 per second, 17,400 at peak
new blocks    = 500M x 1 MB              = 500 TB per day = 183 PB per year
with 1.5x redundancy                     = 274 PB per year
metadata      = 500M x 500 B             = 250 GB per day = 91 TB per year
notify tier   = 30M / 100,000 per server = 300 servers
10 GB file    = 10,000 MB / 4 MB         = 2,500 blocks
its blocklist = 2,500 x 32 B             = 80 KB
```

The 100,000 connections per server is an assumption to load-test.

**Conclusion:** file bytes belong in object storage, away from metadata. Metadata needs sharding for both size and write rate. The connection tier is large but holds no important state, so a server can die safely.

## API

```
POST /commit   {ns_id, file_id, path, base_rev, blocklist[]}
               -> 200 {rev, jid} | 409 conflict | 422 {need_blocks[]}
PUT  /blocks/{sha256}                    body: up to 4 MB, may be compressed
GET  /blocks/{sha256}?ns_id=...&file_id=...
GET  /changes?ns_id=...&cursor=8841      -> entries[], new cursor, has_more
GET  /longpoll?cursors=...               -> {changed: [ns_id]} or timeout after 60 s
```

`base_rev` is the version the client edited. It makes conflicts detectable.

## Data model

A **namespace** is a root folder or one shared folder. Dropbox uses the same idea, with a journal per namespace.

| Table | Key | Columns |
|---|---|---|
| `namespace` | `ns_id` | `last_jid`, `owner` |
| `journal` | `(ns_id, jid)` | `file_id`, `path`, `rev`, `blocklist`, `op`, `created_at` |
| `file_current` | `(ns_id, file_id)` | `path`, `rev`, `blocklist`, `deleted`; unique `(ns_id, path)` while not deleted |
| `member` | `(user_id, ns_id)` | role |
| `block` | `sha256` | `size`, `location`, `state` |

Use sharded relational databases partitioned by `ns_id`. A commit changes the journal, the current file and the counter together, all on one shard. `block` is a separate store partitioned by hash, which spreads evenly. Block bytes live in object storage.

`file_id` stays the same when a file moves. Without it, a move looks like a delete plus an add, and a failure between the two makes the file vanish.

## High-level design

```mermaid
sequenceDiagram
  participant A as Laptop
  participant M as Metadata service
  participant B as Block service
  participant N as Notifier
  participant P as Phone
  A->>M: commit blocklist with base_rev 7
  M-->>A: need_blocks h3
  A->>B: put block h3
  B-->>A: stored
  A->>M: commit again
  M-->>A: rev 8 at jid 8842
  M->>N: namespace changed
  N-->>P: long poll returns
  P->>M: changes since cursor 8841
  M-->>P: file with rev 8 and blocklist
  P->>B: get missing block h3
```

**Write path.** The client watches the file system, waits until the file stops changing, splits it into blocks and hashes them. It tries to commit, uploads whatever the server lacks, and commits again. The file becomes visible only on that final commit, so other devices never see half a file.

**Read path.** A device wakes, asks for changes after its cursor, downloads the blocks it does not have, builds the file in a temporary location, checks hashes, then renames it into place. It saves the cursor after the changes are applied.

## Deep dive 1: chunking, deduplication and delta sync

| Option | Edit in the middle | Insert at the start | Cost |
|---|---|---|---|
| Whole file | Resend all | Resend all | None |
| Fixed 4 MB blocks | One block | Every block shifts and changes | Cheap; easy random access |
| Content-defined chunks | One or two chunks | One or two chunks | More client CPU; variable sizes |
| Rolling-checksum delta (rsync style) | Few KB | Few KB | Needs the old version on both ends; server CPU |

Choose fixed 4 MB blocks, the size Dropbox has described using. Many large files, such as photos and videos, are written once, so shifting rarely matters. Compress each block when it helps. Then measure bytes uploaded against bytes changed; if some file types do badly, use content-defined chunks for those.

For example, changing 1 KB inside a 100 MB file resends 4 MB instead of 100. Inserting 1 KB at the beginning still resends all 25 blocks.

**Deduplication scope matters.** If the server says "I already have this block" to any user, anyone with a hash can test whether a file exists, or even claim it. So `need_blocks` skips an upload only when this user can already access that block or has just uploaded it. The server may still store identical blocks once, internally.

**Deleting blocks.** Reference counts drift after crashes. Use mark and sweep: find blocks not referenced by any retained version, wait 7 days, check again, then delete. A commit that reuses a marked block must clear the mark.

> **What a senior candidate says:** "The commit is the atomic step. Uploaded blocks without a commit are just garbage, which makes retries safe."

## Deep dive 2: conflicts

Laptop and phone both start at `rev 7`. The laptop commits `rev 8`. The phone returns from a flight and commits with `base_rev 7`.

| Option | Problem |
|---|---|
| Last writer wins | Silently loses the laptop's work |
| Automatic merge | Possible for known formats, impossible for arbitrary binary files |
| Keep both | User must tidy up, but nothing is lost |

Choose keep both. In one transaction the server locks the `namespace` row, compares `base_rev` with `file_current.rev`, and rejects a mismatch with 409. The client then downloads `rev 8` to the original name and commits its own copy as "report (Asha's conflicted copy).docx". If both blocklists are identical, there is no conflict.

An edit against a delete keeps the edit. Two folder moves that would form a loop: the server accepts the first and rejects the second.

> **What a senior candidate says:** "I will not guess at merging someone's spreadsheet. Detect it reliably, keep both, and make it visible."

## Deep dive 3: telling devices about changes

- **Polling every 30 seconds:** 30M / 30 = 1M requests per second, nearly all empty, and too slow for the 5-second target.
- **WebSocket carrying the changes:** quick, but now that channel must be reliable and ordered.
- **Long poll as a hint, plus a cursor:** the connection only says "namespace 42 changed", and the client then reads the journal.

Choose the hint. A lost or repeated message does no harm, because the journal is the truth. The client also checks its cursor on reconnect and every 10 minutes.

Cursors work only if `jid` values become visible in order. If two transactions took 8842 and 8843 and the second committed first, a reader could move past 8842 and miss it forever. The namespace row lock allocates `jid` and holds until commit, so this cannot happen.

The cost is that commits to one namespace run one at a time. At 5 ms each that is 200 per second, so clients batch many small files into one commit.

A shared folder with 10,000 members needs one journal row and a notification to each online device, not 10,000 copies.

> **What a senior candidate says:** "Push is for speed, the cursor is for correctness."

## Failure modes

- **Client crashes mid-upload:** no commit happened. On restart it asks which blocks are missing and continues.
- **Commit response is lost:** the client retries. The server sees the current blocklist already equals the one sent and returns the existing `rev`.
- **Notifier dies:** clients reconnect elsewhere with random delay, then compare cursors.
- **Metadata primary fails:** promote a synchronous replica. Losing acknowledged commits would break cursors.
- **Corrupt block:** the hash does not match, so fetch another copy. A background job also checks stored blocks.
- **Client bug deletes everything:** pause and confirm unusual mass deletions; version history allows a full restore.

## Trade-offs

- Strict order per namespace makes clients simple, but limits write rate in very busy shared folders.
- Larger blocks mean less metadata; smaller ones mean smaller deltas.
- Access-limited deduplication wastes some upload bandwidth to protect privacy.

## Follow-ups

- **New device with 500 GB?** Download a snapshot of `file_current` with its cursor, show placeholders, and fetch content on demand.
- **Journal grows forever?** Compact rows past the 30-day history. A client with an older cursor gets a reset and takes a snapshot.
- **Sharing removed?** Delete the membership row; the device learns this, unmounts the folder and loses access to block downloads.
- **Two devices on one network?** They can exchange blocks directly by hash, after checking they share the namespace.

## Rubric

- Separates block storage from metadata, with an atomic commit
- Compares chunking methods using a concrete edit
- Sees the privacy risk in cross-user deduplication
- Detects conflicts with a base revision and never loses data silently
- Uses a per-namespace journal and cursor
- Treats notifications as hints
- Keeps file identity stable across moves
- Explains garbage collection and retry behaviour

## Sources

- [Dropbox: streaming file synchronization](https://dropbox.tech/infrastructure/streaming-file-synchronization)
- [Dropbox: rewriting the heart of our sync engine](https://dropbox.tech/infrastructure/rewriting-the-heart-of-our-sync-engine)
- [Dropbox: Broccoli, syncing faster by syncing less](https://dropbox.tech/infrastructure/-broccoli--syncing-faster-by-syncing-less)
- [Dropbox: inside LAN sync](https://dropbox.tech/infrastructure/inside-lan-sync)
- [Dropbox help: conflicted copies](https://help.dropbox.com/organize/conflicted-copy)
- [USENIX ATC 2016: FastCDC](https://www.usenix.org/conference/atc16/technical-sessions/presentation/xia)
- [The rsync algorithm](https://rsync.samba.org/tech_report/node2.html)
- [Proofs of ownership in remote storage systems](https://eprint.iacr.org/2011/207)
