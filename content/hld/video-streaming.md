# Design video streaming (YouTube)

Bytes dominate this design. The metadata service is an ordinary read-heavy system; the interesting parts are getting large files in, turning one file into many versions, and sending them out at a price you can afford.

## Requirements

**Functional**

1. Upload a video of up to 10 GB, resuming after a lost connection.
2. Convert it so any device can play it.
3. Watch with fast start and quality that adapts to the network.

**Non-functional**

- An acknowledged upload is never lost.
- A 10-minute video is playable, in at least one quality, within about 5 minutes of upload.
- Playback starts in under 2 seconds at p95; rebuffering below 1% of watch time.
- Playback availability of 99.99%, higher than upload at 99.9%.

**Out of scope:** live streaming, recommendations, comments, ads, copyright matching (we leave a hook for it).

## Estimates

Assumptions: 500 hours uploaded per minute (YouTube says it receives more than this), source files at 10 Mbit/s, 1 billion hours watched per day at an average of 3 Mbit/s, and evening peak at twice average.

```
uploaded     = 500 x 1,440 minutes           = 720,000 hours per day
source size  = 10 Mbit/s x 3,600 / 8         = 4.5 GB per hour
source total = 720,000 x 4.5 GB              = 3.2 PB per day
ladder       = 0.365 + 1.1 + 3 + 6 Mbit/s    = 10.5 Mbit/s, so 3.4 PB per day
compute      = 720,000 x 10 core-hours       = 7.2M core-hours = 300,000 busy cores

viewers      = 1B hours / 24                 = 42M watching at once
egress       = 42M x 3 Mbit/s                = 125 Tbit/s, 250 at peak
volume       = 1B x 1.35 GB                  = 1.35 EB per day
origin at 95% byte hit rate = 250 x 0.05     = 12.5 Tbit/s at peak
```

The 10 core-hours per source hour is a guess; it varies hugely by codec and preset.

**Conclusion:** we send out several hundred times more bytes than we take in (1.35 EB against 3.2 PB). Delivery decides the cost, so a CDN is mandatory, and spending more compute to make popular files smaller is worthwhile. Average bitrate is the most sensitive assumption.

## API

```
POST /videos              {title, size, checksum} -> {video_id, upload_id, part_size}
POST /uploads/{id}/parts  {part_numbers}          -> pre-signed URLs, valid 1 hour
GET  /uploads/{id}                                -> parts already received
POST /uploads/{id}/complete {parts, etags}        -> 202
GET  /videos/{id}                                 -> metadata, status, manifest_url
POST /videos/{id}/progress {position_s}           -> 204, sent every 10 s
```

Video bytes never pass through our application servers.

## Data model

| Data | Store | Key |
|---|---|---|
| `video` | Sharded SQL or wide-column | `video_id`; `owner_id`, `status`, `duration`, `encode_version` |
| `rendition` | Same shard | `(video_id, encode_version, name)`; codec, bitrate, state |
| `videos_by_owner` | Same type of store | partition `owner_id`, sort `created_at` descending |
| Media | Object storage | `media/{video_id}/{encode_version}/{rendition}/{segment}.m4s` |
| Watch events | Log | partitioned by `video_id` |

Metadata access is almost always by `video_id`, so it spreads evenly by hash. Rows are small and cacheable: `video:{id}` with a 5-minute TTL, deleted on edit. Media objects are immutable. A new encode uses a new `encode_version`, so we never need to purge segments from the CDN to fix a file.

## High-level design

```mermaid
flowchart LR
  C["Creator"] -->|"parts"| RAW["Object storage: source"]
  C --> API["Video API"]
  API --> DB["Metadata store"]
  API --> Q["Job queue"]
  Q --> O["Pipeline orchestrator"]
  O --> W["Transcode workers"]
  RAW --> W
  W --> MED["Object storage: segments"]
  O --> DB
  V["Viewer"] --> API
  V --> CDN["CDN edge"]
  CDN --> SH["Origin shield cache"]
  SH --> MED
```

**Write path.** The client uploads parts directly to object storage. `complete` verifies the checksum, marks the video `UPLOADED` and enqueues a job in the same transaction using an outbox. Workers write segments and a manifest, then the orchestrator sets `READY`.

**Read path.** The player gets metadata and a manifest URL, then fetches segments from the nearest CDN edge. A miss goes to the shield, a regional cache that merges duplicate misses, and only then to object storage.

## Deep dive 1: resumable upload

| Option | Verdict |
|---|---|
| One large PUT | Any drop restarts 10 GB |
| Sequential session: ask for the stored offset, continue from it | Simple and safe; one stream at a time |
| Independent numbered parts | Parallel, and only the failed part is resent; needs tracking and cleanup |

Choose numbered parts of 8 MiB. A 10 GB file is 1,193 parts, inside S3's limit of 10,000. The client uploads 4 in parallel and stores `upload_id` locally. After a crash it calls `GET /uploads/{id}` and sends only what is missing, so a failure costs at most a few parts.

Every part carries a checksum. `complete` is idempotent on `upload_id`. A lifecycle rule deletes unfinished uploads after 7 days, or they quietly cost money.

> **What a senior candidate says:** "The server's list of received parts is the truth, not the client's progress bar."

## Deep dive 2: the transcoding pipeline

Processing a one-hour video as one job is slow, and a crash at minute 59 wastes everything. Instead, split it at keyframes into chunks of about 60 seconds, each decodable alone. One hour gives 60 chunks x 4 renditions = 240 independent tasks.

1. **Inspect:** validate the container, reject bad files, run in a sandbox. Uploaded files are hostile input.
2. **Split** at keyframes.
3. **Encode** each chunk for each rendition, in parallel.
4. **Package** into aligned 6-second segments and write the manifest.
5. **Publish** once 360p and 720p are complete; add other renditions later.

Tasks run on interruptible machines. Each has a lease of 5 minutes, renewed by heartbeat. If a worker dies, the lease ends and another runs it. Output names are deterministic, so a repeat overwrites with an equivalent result. After 3 failures the task goes to a dead-letter queue and the creator sees an error.

**How many versions?**

| Option | Compute | Egress |
|---|---|---|
| Every codec for every video | Very high, mostly wasted on videos few people watch | Lowest |
| H.264 only | Low | Highest |
| H.264 for all, newer codec for popular videos | Moderate | Low where it matters |

Choose the third. When a video passes a view threshold, queue a second encode with a newer codec such as AV1. New uploads get a separate high-priority queue so these jobs never delay publishing.

> **What a senior candidate says:** "Encoding is paid once; delivery is paid per view. So I spend compute in proportion to views."

## Deep dive 3: adaptive playback and CDN cost

A single file forces one quality on everyone. With adaptive streaming, the manifest lists every rendition, and the player picks per segment using measured throughput and buffer level. It starts low, climbs as the buffer grows, and drops before it empties. The server stays stateless.

Segment length is a trade-off:

- **2 seconds:** quick switching and start, but 3 times the requests and less efficient compression.
- **6 seconds:** what Apple recommends for HLS. At 3 Mbit/s a segment is 2.25 MB.

Choose 6 seconds for on-demand video, with keyframes every 2 seconds. Segments must line up across renditions so the player can switch cleanly.

**Delivery cost.** At an illustrative price of 0.5 cents per GB, 1.35 EB per day costs 6.75 million dollars per day. A 10% smaller average bitrate would save 675,000 dollars per day. In order:

1. Give segments `Cache-Control: max-age=31536000, immutable`. Give the manifest 60 seconds.
2. Leave the signed access token out of the CDN cache key, but validate it at the edge. Otherwise each viewer creates a separate cache entry and the hit rate collapses.
3. Push predictable hits to edges off-peak. Netflix does this with appliances placed inside internet providers' networks.
4. Serve the long tail from regional caches or origin. Copying rarely watched videos to every edge wastes space.

Our own edge network is cheaper per byte at huge volume but needs hardware and peering staff. Start with two commercial CDNs, which also gives failover.

> **What a senior candidate says:** "I track byte hit rate, not request hit rate, because bytes are what we pay for."

## Failure modes

- **CDN outage:** the player tries the second CDN host listed in the playback response. The origin cannot absorb this traffic, so shed low-priority load.
- **Sudden viral video:** thousands of edges miss together. Shields merge them into one origin fetch per region.
- **Metadata store down:** serve cached metadata; active players continue because they already hold a manifest.
- **Queue backlog:** publishing slows, playback is unaffected. Scale on the age of the oldest job, and pause re-encodes.
- **Source region lost:** replicate source files to a second region. Renditions can be rebuilt from them.

## Trade-offs

- Publishing low quality first gives speed; early viewers may see a blurry video.
- Keeping source files allows future encodes but adds petabytes. Move them to cold storage after 30 days.
- View counts are approximate live and corrected later by a batch job.

## Follow-ups

- **Private videos?** Check permission in the API, then issue a token for that video path lasting a few hours. The edge validates it.
- **How is a video deleted?** Mark it deleted, stop issuing manifests, delete objects, and purge the CDN by path prefix.
- **How would live differ?** Encode in real time, shorter segments, a manifest updated constantly, and far less time to retry.
- **How do you count views?** Send events to a log, deduplicate by session and video, aggregate per minute.

## Rubric

- Shows that egress dominates and lets that drive the design
- Uploads directly to object storage with resumable parts
- Splits transcoding into parallel, idempotent, retryable tasks
- Explains adaptive bitrate, aligned segments and client control
- Uses immutable segment names with suitable CDN TTLs
- Matches encoding effort to popularity
- Handles CDN failure and viral traffic
- Treats uploaded files as untrusted

## Sources

- [YouTube blog: new era of video infrastructure](https://blog.youtube/inside-youtube/new-era-video-infrastructure/)
- [YouTube API: resumable uploads](https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol)
- [Amazon S3: multipart upload limits](https://docs.aws.amazon.com/us_en/AmazonS3/latest/userguide/qfacts.html)
- [Apple: HLS authoring specification](https://developer.apple.com/documentation/http-live-streaming/hls-authoring-specification-for-apple-devices)
- [Netflix: Open Connect overview](https://openconnect.netflix.com/Open-Connect-Overview.pdf)
