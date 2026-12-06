# Telegram Video Merger Bot — Design

Date: 2026-12-06
Status: draft, awaiting owner approval

## Intent

Burmese-dubbed drama channels on Telegram post a series as many short video
parts ("part 9+10+11", "အပိုင်း ၄၁", "ဇာတ်သိမ်းပိုင်း" = finale; a series can
run 40+ posts, each ~2–6 min). Watching means tapping through every part. The
owner runs such channels and wants a Telegram bot: **forward all the parts to
it in order, send `/merge`, and get back one full-length video.**

Who uses it: the owner and their members. The project is **free, open
source, and self-hosted**. Anyone can download it and run their own copy on their
own computer with their own bot. There is no central hosted service. The
owner's own bot stays private to them and their members (confirmed by the
owner). `ALLOW_EVERYONE` exists for people running their own copy, not for
the owner's bot.

Constraints from the owner: **$0 cost, no hosting.** It runs on the owner's
own computer (it works while the computer is on).

## Goals

- Forward parts in order → `/merge` → receive one merged, streamable video
  in the same chat.
- Handles long series: 40+ parts, outputs of 1 GB+.
- Handles parts whose format differs (resolution, codec, frame rate) without
  breaking the output.
- Several allowed users can queue merges. Their parts never mix.
- Nothing is lost if the bot restarts. If videos might have been missed
  while the computer was off for a long time, the user is told, never left
  to find out.
- Easy for a non-expert to install on Windows, Linux or macOS by following
  the README.

## Non-goals

- A hosted/public instance run by us.
- Reading captions to work out part numbers (the user forwards in order).
- Editing features: trimming, removing watermarks, adding intros, subtitles.
- Uploading to outside sites (StreamTape etc.) or keeping a library of merged
  videos.
- Using a user account ("userbot") to read channels directly.

## Anti-goals (failure even if it "works")

- Producing a merged video with parts out of order or missing, **without
  telling the user**.
- Getting around a channel's "Restrict saving content" setting. The bot only
  merges what the user is allowed to forward. This will not be added.
- Strangers using someone's bot and filling their disk or bandwidth.
- Anything that phones home: no telemetry, no ads, no forced
  "join our channel", no branding stamped on users' videos.
- A setup so complicated that a non-programmer gives up (e.g. requiring a
  database server).

## Key constraints

- **Telegram's HTTP Bot API** limits bots to 20 MB downloads / 50 MB uploads.
  → The bot talks to Telegram directly over **MTProto** using **Telethon**
  (maintained, logs in with a bot token). This allows files up to **2000 MiB**
  each way. Bots can't use the 4 GB Premium limit.
- It needs `API_ID`/`API_HASH` from my.telegram.org (free) in addition to the
  BotFather token.
- `ffmpeg` and `ffprobe` must be installed (README covers each OS; the Docker
  image includes them).
- Disk: a merge needs up to ~3× the total size of its parts in free space at
  its peak. Each stage deletes the previous stage's files as soon as it can.

## Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| Hosting | Oracle free VM | Needs a card | Rejected |
| Hosting | Cloudflare Worker + GitHub Actions | No card, but complex, has a minutes cap and a ToS ban risk | Rejected; owner chose local |
| **Local 1** | **One Python program: Telethon (MTProto) + ffmpeg + SQLite** | One process, simplest install, 2 GB files | **Chosen** |
| Local 2 | Python Bot API library + local `telegram-bot-api` server | Two processes, Docker or a C++ build needed | Rejected: more setup for no gain |
| Reuse | Fork Divkix/VidMergeBot | Archived; Pyrogram unmaintained; MongoDB required; 10-video cap; one user at a time; parts kept only in memory; copy-merge only; built-in public-bot extras | Rejected; ideas borrowed (progress messages, cancel button, concat demuxer) |

## User experience

```
User:  [forwards part 1] [part 2] ... [finale]      ← bot reacts 👍 to each
User:  /merge
Bot:   ⏳ Queued · 41 parts · ~1.2 GB · position 1
Bot:   ⬇️ Downloading 12/41 (310 MB / 1.2 GB)          [Cancel]
Bot:   🔧 Merging… (2 parts need converting)            [Cancel]
Bot:   ⬆️ Uploading 64%                                 [Cancel]
Bot:   [merged video]  "<first line of part 1's caption>
                         ✅ Full version · 41 parts · 3h 12m"
```

Commands (all users who are allowed):
- `/merge`: merge the videos waiting in your list.
- `/list`: how many videos are waiting, total size and duration.
- `/cancel`: clear your waiting list, or stop your running/queued merge.
- `/status`: your job's state and place in the queue.
- `/myid`: your Telegram user ID (works for anyone, even users who aren't allowed).
- `/start`, `/help`: how to use it.

Admin only:
- `/allow <user_id>`, `/deny <user_id>`, `/users`: manage access without a
  restart (stored in the database, in addition to `ALLOWED_USER_IDS` in config).

Bot text is in **English and Burmese**, picked by a `LANGUAGE` setting
(`en` | `my`). Messages live in one strings file, so other languages can be
added.

## Ordering

**Order = the order the user sent the videos** (message ID in the user's
chat with the bot). Selecting several posts in a channel and forwarding them
in one go keeps them in order.

Safety net, checked on `/merge` before downloading: forwarded channel posts
carry their original post ID (`fwd_from.channel_post`). If the videos all come
from one channel and those IDs don't go up in send order, the bot asks:
**[Merge as sent] [Sort by channel order] [Cancel]**. Videos that aren't
forwards, or that come from mixed sources, are always merged as sent.

## Architecture

One Python process (asyncio):

```
Telethon client (bot login, catch_up=True)
   │  incoming updates
   ▼
Handlers ── access check ── commands / video intake
   │                              │
   │                              ▼
   │                         SQLite (bot.db)
   │                              ▲
   ▼                              │
Job queue worker (N = MAX_CONCURRENT_JOBS, default 1)
   download parts → probe → normalize odd parts → concat → split if > limit
   → upload → clean up temp files
```

Modules (suggested): `config`, `db`, `access`, `handlers`, `jobs` (queue +
worker), `media` (ffprobe/ffmpeg logic, pure where possible), `progress`,
`strings`.

### Data (SQLite)

```
videos(id PK, user_id, chat_id, message_id, document_id, file_size, duration,
       fwd_channel_id NULL, fwd_post_id NULL, caption_first_line NULL,
       job_id NULL, created_at)        -- job_id NULL = waiting in the user's list
jobs(id PK, user_id, chat_id, status_msg_id, state, mode,
     created_at, started_at, finished_at, error)
     -- state: awaiting_order | queued | running | done | failed | cancelled
     -- mode:  as_sent | channel_order
allowed_users(user_id PK, added_by, added_at)
meta(key PK, value)                    -- last_seen heartbeat, schema version
```

Files are **not** saved at intake. Only the message ID is stored. At merge
time the worker re-fetches the messages (`get_messages(chat, ids=[...])`),
which also gets fresh file references. Telethon's session file caches the
user's access hash from the incoming updates.

### Video intake

Accept `video` messages, or documents with a `video/*` MIME type, from allowed
users, in private chat only. Insert a row (including the Telegram `document.id`)
and react 👍. The 👍 is the user's receipt: a part with no 👍 wasn't received. A
duplicate (same `document.id` already in the waiting list) is skipped with a
short text reply ("already in your list"). Reactions are limited to Telegram's
standard set, so a reaction can't mark duplicates. If a user has more than `MAX_PARTS` (default 200) waiting,
reply with a warning and stop accepting. Users who aren't allowed get one reply:
"not allowed: send this ID to the bot's admin: `<id>`".

If the bot was offline, `catch_up=True` processes the videos forwarded in the
meantime, in order, when it starts. This is best effort only: Telegram keeps a
bot's missed updates for a limited time, and bots can't read chat history
later. So the bot saves a `last_seen` time (heartbeat every minute). When it
starts and has been offline for more than `OFFLINE_WARN_HOURS` (default 6),
or Telegram reports the gap was too long, it messages every user who has
waiting videos or forwarded during the gap: "The bot was offline from X to Y.
Check `/list`; re-forward any part without a 👍." *(Builder call, settled by
the designer.)*

### Merge job

1. **Claim:** `/merge` moves the user's waiting videos into a new job (one
   transaction) and checks the order. If the order looks wrong, the job waits in
   state `awaiting_order` with the buttons. If the user already has a job
   `awaiting_order`, `queued` or `running`, the bot replies "already merging"
   instead. A `failed` job doesn't block a new `/merge`.
2. **Space check:** if free disk space is less than 3× the total size, fail
   with a clear message.
3. **Download** each part into `DOWNLOAD_DIR/<job_id>/`, one at a time, with
   throttled progress edits (≥ 5 s apart; handle `FloodWaitError`).
4. **Probe** each part with `ffprobe` and build a strict **video fingerprint**:
   codec, profile, level, width, height, SAR, pixel format, frame rate
   (r_frame_rate and avg_frame_rate, to catch variable frame rate) and time base.
5. **Normalize video** (default `MERGE_MODE=fast`): target = the most common
   fingerprint, if it's H.264. Otherwise target = H.264 at the most common
   resolution. **Re-encode only the parts whose fingerprint differs**
   (`libx264 -preset veryfast`, same profile/level/fps/time base as the
   target; scale + pad to keep the aspect ratio). Matching parts keep their
   video stream as it is. With `MERGE_MODE=safe`, every part is re-encoded
   (slow, for when fast mode gives glitches). *(Designer's call: fast by default
   because a 3-hour series can take hours to re-encode on a home computer, and
   most uploads from one channel match.)*
6. **Audio is always re-encoded** (AAC, one sample rate/channel layout; silent
   track added if a part has none). Audio encoding is cheap, and it prevents the
   small gaps and slow drift that copying AAC across 40 joins can cause.
7. **Concat** with ffmpeg's concat demuxer (video `-c copy`), MP4
   `+faststart`. Delete the downloads and normalized parts once concat
   succeeds.
8. **Split** if the output is over `MAX_UPLOAD_MB` (default 1950): plan cuts
   by size (target ≈ 95 % of the limit per piece), cut with stream copy at
   keyframes, then **check every piece's real size** and re-cut any piece
   still over the limit. Captions: "Full (1/2)", "Full (2/2)".
9. **Upload** as a streamable video with duration, width, height and a
   thumbnail (a frame from about 10 % in, with nothing drawn on it). Caption: the first
   line of the first part's caption + "✅ Full version · N parts · duration".
   The user can choose a file instead with `SEND_AS=document`.
10. **Clean up** the job's temp folder whatever the outcome. Mark the job done
   and delete its video rows.

**Cancel** kills the running ffmpeg/transfer, cleans up, and marks the job
cancelled.
**Failure** edits the status message with a short reason and
**[🔁 Retry] [🗑 Discard]** buttons. The videos stay attached to the failed job
(Retry downloads again). The user can keep forwarding new parts into a new
waiting list and run `/merge` meanwhile. Discard deletes the job and its rows.

Job states: `awaiting_order → queued → running → done | failed | cancelled`.

What `/cancel` does: it stops the user's `awaiting_order`/`queued`/`running` job
if there is one; otherwise it clears the waiting list. Failed jobs are only
removed with Discard.

**Restart recovery:** on start-up, jobs left `running` go back to `queued`,
their temp folders are wiped, and the user is told "bot restarted, your merge
will start again". Jobs left `awaiting_order` get their buttons sent again.

## Configuration (`.env`)

```
API_ID=            # my.telegram.org
API_HASH=
BOT_TOKEN=         # @BotFather
ADMIN_ID=          # your Telegram user ID (use /myid)
ALLOWED_USER_IDS=  # optional, comma-separated; admin is always allowed
ALLOW_EVERYONE=false
MAX_JOB_MB=4000    # largest total size one merge may download
MAX_QUEUE=10       # jobs waiting at once, across all users
MERGE_MODE=fast    # fast | safe
OFFLINE_WARN_HOURS=6
LANGUAGE=en        # en | my
DOWNLOAD_DIR=./downloads
MAX_PARTS=200
MAX_CONCURRENT_JOBS=1
MAX_UPLOAD_MB=1950
SEND_AS=video      # video | document
```

Limits apply to everyone, including when `ALLOW_EVERYONE=true`: one active
job per user, `MAX_PARTS`, `MAX_JOB_MB` and `MAX_QUEUE`. Users who reach a limit
get a clear reply. Admins are exempt from `MAX_JOB_MB`.

The bot refuses to start with a clear error if required values are
missing or `ffmpeg`/`ffprobe` aren't found.

## Open-source packaging

- **License: MIT** (simple; anyone can use and change it).
- Repo contents: source, `requirements.txt` (`telethon`, `cryptg` for faster
  transfers, `python-dotenv`), `.env.example`, `Dockerfile` +
  `docker-compose.yml` (includes ffmpeg; mounts `downloads/` and the session/DB),
  `README.md` (English) with a short Burmese section.
- README covers: creating the bot (BotFather), getting API ID/hash, installing
  Python + ffmpeg on Windows/Linux/macOS, the first run, finding your ID with
  `/myid`, adding members, running it automatically at start-up (systemd / Task
  Scheduler / Docker `restart: unless-stopped`), and a short FAQ (2 GB limit,
  disk space, "Restrict saving content" channels can't be forwarded).
- Never commit `.env`, `*.session`, `bot.db` or `downloads/` (`.gitignore`).
- Tests (pytest) for the pure logic: order check, fingerprint comparison and
  target choice, split planning and re-cut, job state transitions, config
  validation. The ffmpeg steps get one small end-to-end test
  using tiny generated clips (`ffmpeg -f lavfi`).

## Left to the builder

- Exact module layout and how SQLite is accessed (stdlib + `asyncio.to_thread`
  or `aiosqlite`).
- Exact ffmpeg flags (timestamp fixes such as `-fflags +genpts`, CRF value).
- Progress message formatting and wording (short; English + Burmese strings).
- Python minimum version (3.10+ suggested).
