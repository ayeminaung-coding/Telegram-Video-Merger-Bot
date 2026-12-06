# Telegram Video Merger Bot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A self-hosted Telegram bot. Users forward video parts in order and send `/merge`. The bot downloads them, merges them with ffmpeg, and sends back one full video (split into pieces only if it's over 1950 MB).

**Architecture:** One asyncio Python process. Telethon (MTProto, bot login) handles Telegram, which allows files up to 2000 MiB. SQLite stores the waiting videos, jobs, allowed users and the heartbeat. A job-runner queue runs the pipeline download → probe → prepare parts → concat → split → upload. Telegram access goes through a small `TelegramPort` interface, so the runner and the command logic are tested with fakes. `bot.py` is the only file that imports Telethon.

**Tech Stack:** Python 3.10+, Telethon, cryptg, python-dotenv, stdlib sqlite3, ffmpeg/ffprobe (external), pytest + pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-12-06-telegram-video-merger-design.md`

## Global Constraints

- Python ≥ 3.10. Runtime deps only: `telethon`, `cryptg`, `python-dotenv`. Dev: `pytest`, `pytest-asyncio`.
- No telemetry, no ads, no forced channel joins, nothing drawn on videos or thumbnails.
- Never commit `.env`, `*.session`, `*.db`, `downloads/`, `data/`.
- Config defaults (verbatim from spec): `ALLOW_EVERYONE=false`, `LANGUAGE=en`, `DOWNLOAD_DIR=./downloads`, `MAX_PARTS=200`, `MAX_CONCURRENT_JOBS=1`, `MAX_UPLOAD_MB=1950`, `SEND_AS=video`, `MAX_JOB_MB=4000`, `MAX_QUEUE=10`, `MERGE_MODE=fast`, `OFFLINE_WARN_HOURS=6`. Added by this plan: `DATA_DIR=./data` (session + `bot.db`).
- Disk check: free space must be ≥ 3 × the job's total part size.
- Progress edits must be ≥ 5 s apart. Always honour `FloodWaitError`.
- Admin is always allowed and is exempt from `MAX_JOB_MB`.
- Every user-facing string comes from `strings.py`, in both `en` and `my`.
- License: MIT.
- Only `tgmerger/bot.py` imports `telethon`.

## Review Focus

1. **A part with no audio track** (common for short clips): the merge still works and that part has silence. Pinned in Task 6 (`test_prepare_part_adds_silence_when_no_audio`).
2. **Mixed portrait and landscape parts:** odd parts are letterboxed to the target size, never stretched. Pinned in Task 5 (`test_choose_target_majority_resolution`) and Task 6 (`test_prepare_part_pads_to_target`).
3. **`/merge` with 0 or 1 waiting videos:** clear "need at least 2" reply, no job created. Pinned in Task 10 (`test_merge_needs_two`).
4. **Bot killed mid-merge:** on restart the job is queued again, its temp folder is wiped and the user is told. Pinned in Task 9 (`test_recover_on_startup`).
5. **Not enough disk space:** the job fails before downloading, with the disk message and a Retry button. Pinned in Task 9 (`test_disk_check_fails_job`).

---

## File Structure

```
pyproject.toml            # metadata, deps, pytest config (asyncio_mode=auto, markers)
.gitignore  .env.example  LICENSE  README.md  Dockerfile  docker-compose.yml
tgmerger/
  __init__.py
  __main__.py             # entry: load config, check ffmpeg, run bot
  config.py               # Config dataclass, load_config, check_binaries
  strings.py              # STRINGS{'en','my'}, t()
  states.py               # JobState, transitions
  db.py                   # Database (sqlite3), VideoRow, Job
  access.py               # is_allowed, is_admin
  ordering.py             # needs_order_prompt, order_videos
  progress.py             # Throttle, human_size, human_duration
  heartbeat.py            # should_warn_offline
  media/
    __init__.py
    probe.py              # VideoFingerprint, ProbeResult, parse_ffprobe, probe
    plan.py               # Target, choose_target, parts_to_reencode
    ffmpeg.py             # run_ffmpeg, prepare_part, concat, thumbnail, cut
    split.py              # plan_split, split_to_limit
  port.py                 # TelegramPort Protocol, Button type
  jobs.py                 # JobRunner (queue, pipeline, cancel, recovery)
  service.py              # BotService: command/intake/callback logic → Reply
  bot.py                  # Telethon glue: TelethonPort, handlers, heartbeat loop
tests/
  conftest.py             # tmp db fixture, fake port, lavfi clip generator
  test_config.py test_strings.py test_db.py test_access.py test_ordering.py
  test_progress.py test_heartbeat.py test_probe_plan.py test_ffmpeg.py
  test_split.py test_jobs.py test_service.py
  fixtures/ffprobe_*.json
```

---

### Task 1: Repo scaffold and config

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `LICENSE` (MIT, holder "Telegram Video Merger contributors"), `tgmerger/__init__.py`, `tgmerger/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces:
  - `class ConfigError(Exception)`: its message lists **every** problem found, one per line.
  - `@dataclass(frozen=True) class Config`: fields `api_id: int, api_hash: str, bot_token: str, admin_id: int, allowed_user_ids: frozenset[int], allow_everyone: bool, language: str, download_dir: Path, data_dir: Path, max_parts: int, max_concurrent_jobs: int, max_upload_mb: int, send_as: str, max_job_mb: int, max_queue: int, merge_mode: str, offline_warn_hours: float`.
  - `load_config(env: Mapping[str, str]) -> Config`
  - `check_binaries(which: Callable[[str], str | None] = shutil.which) -> list[str]`: returns the missing names out of `["ffmpeg", "ffprobe"]`.

- [ ] **Step 1:** `git init` in the project root and commit the existing `docs/` as the first commit (`docs: add design spec and plan`).
- [ ] **Step 2: Write failing tests** in `tests/test_config.py`:
  - `test_minimal_env_uses_defaults`: env with only `API_ID=1, API_HASH=h, BOT_TOKEN=t, ADMIN_ID=9` → `max_parts == 200`, `max_upload_mb == 1950`, `merge_mode == "fast"`, `language == "en"`, `allow_everyone is False`, `offline_warn_hours == 6`, `download_dir == Path("./downloads")`, `data_dir == Path("./data")`.
  - `test_allowed_ids_parsed`: `ALLOWED_USER_IDS=" 1, 2 ,3"` → `frozenset({1, 2, 3})`. An empty string → `frozenset()`.
  - `test_missing_required_lists_all`: empty env → `ConfigError`, and the message contains `API_ID`, `API_HASH`, `BOT_TOKEN`, `ADMIN_ID`.
  - `test_invalid_enums`: `LANGUAGE=fr` → error mentions `LANGUAGE`. `MERGE_MODE=x` → error. `SEND_AS=x` → error.
  - `test_check_binaries`: `which=lambda n: None if n == "ffprobe" else "/x"` → `["ffprobe"]`.
- [ ] **Step 3:** Run `python -m pytest tests/test_config.py -v`. Expected: FAIL (module missing).
- [ ] **Step 4:** Implement `config.py`. `pyproject.toml`: `requires-python=">=3.10"`, deps as in Global Constraints, `[tool.pytest.ini_options] asyncio_mode="auto"`, `markers=["ffmpeg: needs ffmpeg installed"]`. `.gitignore` covers the Global Constraints list plus `__pycache__/`, `.venv/`. `.env.example` lists every key from the spec's Configuration section plus `DATA_DIR`, with the spec's comments.
- [ ] **Step 5:** Run `python -m pytest tests/test_config.py -v`. Expected: PASS.
- [ ] **Step 6:** Commit: `feat: project scaffold and config loading`.

### Task 2: Strings (English + Burmese)

**Files:**
- Create: `tgmerger/strings.py`
- Test: `tests/test_strings.py`

**Interfaces:**
- Produces: `STRINGS: dict[str, dict[str, str]]` and `t(lang: str, key: str, **kw) -> str` (falls back to `en` for a missing key).
- Required keys: `help, not_allowed, duplicate, parts_limit, need_two, already_merging, queue_full, too_big, queued, order_prompt, btn_as_sent, btn_sort, btn_cancel, btn_retry, btn_discard, downloading, merging, uploading, done_caption, failed, err_disk, cancelled, cleared, nothing_waiting, list, status_none, status, myid, restarted, offline_warn, allowed, denied, users`.
- Placeholders (use exactly these names): `not_allowed{user_id}`, `myid{user_id}`, `parts_limit{max}`, `too_big{size}{max}`, `queued{n}{size}{position}`, `downloading{i}{n}{done}{total}`, `merging{reencode}`, `uploading{percent}`, `done_caption{title}{n}{duration}`, `failed{reason}`, `err_disk{need}{free}`, `cleared{n}`, `list{n}{size}{duration}`, `status{state}{position}`, `offline_warn{since}{until}`, `allowed{user_id}`, `denied{user_id}`, `users{ids}`.

- [ ] **Step 1: Write failing tests:**
  - `test_same_keys_in_all_languages`: `set(STRINGS["en"]) == set(STRINGS["my"])` == the required key set.
  - `test_placeholders_match`: for every key, `string.Formatter().parse` gives the same field names in `en` and `my`.
  - `test_t_formats`: `t("en", "myid", user_id=5)` contains `"5"`.
- [ ] **Step 2:** Run `python -m pytest tests/test_strings.py -v`. Expected: FAIL.
- [ ] **Step 3:** Write the strings. English: short, emoji-led, matching the spec's UX mock-up (`⏳ Queued · {n} parts · {size} · position {position}`, `✅ Full version · {n} parts · {duration}`). Burmese: natural Burmese, not word-for-word. Note in the commit message that the owner should review the Burmese.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: English and Burmese bot strings`.

### Task 3: Job states and database

**Files:**
- Create: `tgmerger/states.py`, `tgmerger/db.py`
- Test: `tests/test_db.py`, `tests/conftest.py` (fixture `db` → `Database(tmp_path / "bot.db")`)

**Interfaces:**
- Produces (`states.py`):
  - `class JobState(str, Enum)`: values `awaiting_order, queued, running, done, failed, cancelled`.
  - `ACTIVE_STATES = {AWAITING_ORDER, QUEUED, RUNNING}`.
  - `can_transition(a: JobState, b: JobState) -> bool`. Allowed: `awaiting_order→{queued, cancelled}`, `queued→{running, cancelled}`, `running→{done, failed, cancelled, queued}`, `failed→{queued}`.
  - `class InvalidTransition(Exception)`.
- Produces (`db.py`):
  - `@dataclass class VideoRow`: `user_id: int, chat_id: int, message_id: int, document_id: int, file_size: int, duration: float, fwd_channel_id: int | None, fwd_post_id: int | None, caption_first_line: str | None, id: int | None = None, job_id: int | None = None, created_at: float | None = None`.
  - `@dataclass class Job`: `id: int, user_id: int, chat_id: int, status_msg_id: int, state: JobState, mode: str, error: str | None, created_at: float`. `mode` is `"as_sent"` or `"channel_order"`.
  - `class Database(path: Path)`: synchronous, one connection with `check_same_thread=False`, WAL mode, schema created on open. The schema follows the spec's Data section plus `meta`. Methods:
    - `add_video(v: VideoRow) -> bool`: `False` if the same `document_id` is already waiting for this user.
    - `waiting_videos(user_id) -> list[VideoRow]`: ordered by `message_id`.
    - `clear_waiting(user_id) -> int`
    - `claim_job(user_id, chat_id, status_msg_id, state: JobState, mode: str) -> Job | None`: in one transaction, creates the job and moves all waiting videos into it. Returns `None` if nothing is waiting.
    - `job_videos(job_id) -> list[VideoRow]`: ordered by `message_id`.
    - `get_job(job_id) -> Job | None`
    - `active_job(user_id) -> Job | None`
    - `jobs_in_state(state) -> list[Job]`: oldest first.
    - `set_state(job_id, new: JobState, error: str | None = None) -> None`: raises `InvalidTransition`.
    - `set_mode(job_id, mode)`
    - `set_status_msg(job_id, msg_id)`
    - `delete_job(job_id) -> None`: also deletes its videos.
    - `allow_user(user_id, added_by)`, `deny_user(user_id) -> bool`, `allowed_users() -> set[int]`
    - `get_meta(key) -> str | None`, `set_meta(key, value)`
    - `users_with_waiting() -> list[tuple[int, int]]`: `(user_id, chat_id)` pairs.

- [ ] **Step 1: Write failing tests:**
  - `test_transitions`: `can_transition(QUEUED, RUNNING)` is True. `can_transition(DONE, QUEUED)` is False. `can_transition(FAILED, QUEUED)` is True.
  - `test_add_video_rejects_duplicate_waiting`: the same `document_id` added twice → `True`, then `False`. After claiming, adding it again → `True`.
  - `test_waiting_ordered_by_message_id`: insert message IDs 5, 3, 4 → returned 3, 4, 5.
  - `test_claim_moves_waiting_into_job`: 3 waiting → `claim_job` returns a Job, `waiting_videos == []`, `len(job_videos(id)) == 3`. Claiming again → `None`.
  - `test_users_isolated`: user A's videos never show up in user B's waiting list or claim.
  - `test_set_state_invalid_raises`: `DONE → RUNNING` → `InvalidTransition`.
  - `test_active_job`: a job in `queued` is returned. After `set_state(FAILED)` → `None`.
  - `test_delete_job_removes_videos`, `test_allowed_users_roundtrip`, `test_meta_roundtrip`.
- [ ] **Step 2:** Run `python -m pytest tests/test_db.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `states.py` and `db.py`. Timestamps come from `time.time()`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: job states and SQLite storage`.

### Task 4: Access, ordering, progress and heartbeat helpers

**Files:**
- Create: `tgmerger/access.py`, `tgmerger/ordering.py`, `tgmerger/progress.py`, `tgmerger/heartbeat.py`
- Test: `tests/test_access.py`, `tests/test_ordering.py`, `tests/test_progress.py`, `tests/test_heartbeat.py`

**Interfaces:**
- Consumes: `Config`, `VideoRow`.
- Produces:
  - `is_admin(user_id: int, cfg: Config) -> bool`
  - `is_allowed(user_id: int, cfg: Config, db_allowed: set[int]) -> bool`: true if admin, in `cfg.allowed_user_ids`, in `db_allowed`, or `cfg.allow_everyone` is set.
  - `needs_order_prompt(videos: Sequence[VideoRow]) -> bool`: True only if ≥ 2 videos, **every** video has `fwd_channel_id` set, they're all the same channel, and `fwd_post_id` (in the given order) is not strictly increasing.
  - `order_videos(videos: Sequence[VideoRow], mode: str) -> list[VideoRow]`: `"as_sent"` → by `message_id`. `"channel_order"` → stable sort by `fwd_post_id`.
  - `class Throttle(min_interval: float = 5.0, clock: Callable[[], float] = time.monotonic)`: `ready() -> bool` is true the first time, then only after `min_interval`.
  - `human_size(n: int) -> str` (`"1.2 GB"`, `"310 MB"`), `human_duration(sec: float) -> str` (`"3h 12m"`, `"5m 30s"`).
  - `should_warn_offline(last_seen: float | None, now: float, hours: float) -> bool`: `False` if `last_seen` is None (first run).

- [ ] **Step 1: Write failing tests:**
  - Access: admin is allowed with an empty allowlist. A stranger is refused. A stranger is allowed when `allow_everyone=True`. An ID in `db_allowed` is allowed.
  - Ordering: `test_in_order_no_prompt` (post IDs 10, 11, 12 → False); `test_out_of_order_prompts` (10, 12, 11 → True); `test_mixed_channels_no_prompt`; `test_non_forward_no_prompt` (one `fwd_channel_id=None` → False); `test_channel_order_sorts` (post IDs 12, 10, 11 → 10, 11, 12).
  - Progress: with a fake clock, `ready()` is True, then False at +4.9 s, then True at +5.0 s. `human_size(1_288_490_189) == "1.2 GB"`. `human_duration(11520) == "3h 12m"`. `human_duration(330) == "5m 30s"`.
  - Heartbeat: `(None, now, 6) → False`; `(now - 7*3600, now, 6) → True`; `(now - 3600, now, 6) → False`.
- [ ] **Step 2:** Run `python -m pytest tests/test_access.py tests/test_ordering.py tests/test_progress.py tests/test_heartbeat.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the four modules.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: access, ordering, progress and heartbeat helpers`.

### Task 5: Probe and target choice (pure)

**Files:**
- Create: `tgmerger/media/__init__.py`, `tgmerger/media/probe.py`, `tgmerger/media/plan.py`, `tests/fixtures/ffprobe_h264_720p.json`, `tests/fixtures/ffprobe_hevc_noaudio.json`
- Test: `tests/test_probe_plan.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class VideoFingerprint`: `codec, profile, level: str, width, height: int, sar, pix_fmt, r_frame_rate, avg_frame_rate, time_base: str`.
  - `@dataclass(frozen=True) class ProbeResult`: `path: Path, duration: float, size: int, video: VideoFingerprint, has_audio: bool`.
  - `parse_ffprobe(data: dict, path: Path, size: int) -> ProbeResult`: uses the first video stream. A missing `sample_aspect_ratio` → `"1:1"`. A missing `level` → `""`. No video stream → `ValueError`.
  - `async probe(path: Path) -> ProbeResult`: runs `ffprobe -v error -show_streams -show_format -of json <path>`.
  - `@dataclass(frozen=True) class Target`: `fingerprint: VideoFingerprint, reencode_all: bool`.
  - `choose_target(results: Sequence[ProbeResult], merge_mode: str) -> Target`
  - `parts_to_reencode(results: Sequence[ProbeResult], target: Target) -> list[bool]`

- [ ] **Step 1:** Write the two fixture JSON files by hand, in real ffprobe output shape. The first has an h264 High 1280×720 30/1 stream with `time_base 1/15360` and an aac stream. The second is hevc, 720×1280, with no audio stream.
- [ ] **Step 2: Write failing tests:**
  - `test_parse_h264`: fields match the fixture. `has_audio is True`.
  - `test_parse_no_audio`: `has_audio is False`.
  - `test_choose_target_majority`: 3 identical h264 parts + 1 different → target = the majority fingerprint, `reencode_all False`, and `parts_to_reencode == [False, False, False, True]`.
  - `test_choose_target_majority_resolution`: majority hevc (2× 720×1280) + 1 h264 1280×720 → `codec "h264"`, `width 720`, `height 1280`, `pix_fmt "yuv420p"`, `reencode_all True`.
  - `test_tie_prefers_earliest`: a 1-vs-1 tie → the first part's fingerprint.
  - `test_safe_mode_reencodes_all`: `merge_mode="safe"` → all True.
- [ ] **Step 3:** Run `python -m pytest tests/test_probe_plan.py -v`. Expected: FAIL.
- [ ] **Step 4:** Implement. `choose_target` algorithm:
  ```
  fp = most common fingerprint (ties: first occurrence wins)
  if fp.codec == "h264":
      return Target(fp, reencode_all = (merge_mode == "safe"))
  w, h = most common (width, height) among parts
  fps  = most common r_frame_rate
  synth = VideoFingerprint("h264", "High", "4.1", w, h, "1:1", "yuv420p",
                           fps, fps, "1/15360")
  return Target(synth, reencode_all=True)
  ```
  `parts_to_reencode`: if `target.reencode_all`, all True. Otherwise True wherever `r.video != target.fingerprint`.
- [ ] **Step 5:** Run the tests. Expected: PASS.
- [ ] **Step 6:** Commit: `feat: ffprobe parsing and merge target selection`.

### Task 6: ffmpeg operations

**Files:**
- Create: `tgmerger/media/ffmpeg.py`
- Modify: `tests/conftest.py`. Add `make_clip(tmp_path, name, w, h, seconds, fps=30, audio=True, codec="libx264") -> Path`, built with `ffmpeg -f lavfi testsrc` and `sine`. Add a `requires_ffmpeg` skip marker.
- Test: `tests/test_ffmpeg.py` (all marked `ffmpeg`)

**Interfaces:**
- Consumes: `ProbeResult`, `VideoFingerprint`, `probe`.
- Produces:
  - `class FfmpegError(Exception)` (holds the last 20 lines of stderr), `class JobCancelled(Exception)`.
  - `async run_ffmpeg(args: list[str], cancel: asyncio.Event | None = None) -> None`: starts `ffmpeg -hide_banner -y ...`. If `cancel` is set, it kills the process and raises `JobCancelled`.
  - `async prepare_part(src: ProbeResult, dst: Path, target: VideoFingerprint, reencode_video: bool, cancel=None) -> Path`
  - `async concat(parts: list[Path], dst: Path, cancel=None) -> Path`
  - `async thumbnail(src: Path, dst: Path, at: float) -> Path`
  - `async cut(src: Path, dst: Path, start: float, end: float, cancel=None) -> Path`

- [ ] **Step 1: Write failing tests:**
  - `test_prepare_part_copy_keeps_video`: an h264 clip with `reencode_video=False` → output codec h264 with the same width and height, and audio is aac at 48000 Hz with 2 channels.
  - `test_prepare_part_adds_silence_when_no_audio`: a clip with `audio=False` → the output has an audio stream, and the duration is within 0.2 s of the source.
  - `test_prepare_part_pads_to_target`: a 720×1280 clip with a 1280×720 target and `reencode_video=True` → output is 1280×720 with SAR 1:1.
  - `test_concat_three_parts`: three 2 s clips → duration ≈ 6 s (± 0.3), and the `moov` atom comes before `mdat` (faststart: check the first 64 KB of bytes contain `moov`).
  - `test_cancel_kills`: set `cancel` right after starting a long lavfi encode → raises `JobCancelled` within 3 s.
- [ ] **Step 2:** Run `python -m pytest tests/test_ffmpeg.py -v -m ffmpeg`. Expected: FAIL.
- [ ] **Step 3:** Implement with these flags:
  - `prepare_part`:
    - Audio is always `-c:a aac -ar 48000 -ac 2 -b:a 128k`. With no audio, add `-f lavfi -i anullsrc=r=48000:cl=stereo -shortest`, then `-map 0:v:0 -map 1:a:0`.
    - Video copy: `-c:v copy`.
    - Video re-encode: `-c:v libx264 -preset veryfast -crf 20 -profile:v high -pix_fmt <pix_fmt> -r <r_frame_rate> -vf "scale=W:H:force_original_aspect_ratio=decrease,pad=W:H:(ow-iw)/2:(oh-ih)/2,setsar=1"`.
    - Both: `-video_track_timescale <denominator of target time_base> -avoid_negative_ts make_zero`, output `.mp4`.
  - `concat`: write `list.txt` (`file '<abs path>'`, escape `'`), then `-f concat -safe 0 -i list.txt -c copy -movflags +faststart`.
  - `cut`: `-ss <start> -to <end> -i src -c copy -avoid_negative_ts make_zero -movflags +faststart`.
  - `thumbnail`: `-ss <at> -i src -frames:v 1 -vf scale=320:-2`.
- [ ] **Step 4:** Run the same command. Expected: PASS. If ffmpeg is missing, the tests SKIP and the task is not done.
- [ ] **Step 5:** Commit: `feat: ffmpeg part preparation, concat, cut, thumbnail`.

### Task 7: Size-based splitting

**Files:**
- Create: `tgmerger/media/split.py`
- Test: `tests/test_split.py`

**Interfaces:**
- Consumes: `cut`, `JobCancelled`.
- Produces:
  - `plan_split(size: int, duration: float, limit: int) -> list[tuple[float, float]]`: returns `[(0, duration)]` if `size <= limit`. Otherwise `k = ceil(size / (0.95 * limit))` equal time ranges that cover `[0, duration]` exactly.
  - `class SplitError(Exception)`
  - `async split_to_limit(src: Path, duration: float, limit: int, out_dir: Path, cancel=None, max_rounds: int = 3) -> list[Path]`: cuts according to the plan, checks each piece's real size, and re-splits any piece over `limit` (recursively, with its own duration). Pieces come back in playback order. Raises `SplitError` after `max_rounds`.

- [ ] **Step 1: Write failing tests:**
  - `test_no_split_under_limit`: `plan_split(100, 60, 200) == [(0, 60)]`.
  - `test_split_counts`: `plan_split(4000, 100, 1950)` has 3 ranges, starting at 0 and ending at 100, and contiguous.
  - `test_recut_oversized_piece`: monkeypatch `cut` with a fake that writes files whose sizes come from a scripted list: the first piece comes out too big, and after re-cutting it is under the limit. The result has 3 paths in order, all ≤ limit.
  - `test_gives_up`: a fake that always writes oversized files → `SplitError`.
- [ ] **Step 2:** Run `python -m pytest tests/test_split.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: size-checked splitting under upload limit`.

### Task 8: Telegram port and fake

**Files:**
- Create: `tgmerger/port.py`
- Modify: `tests/conftest.py`. Add `FakePort` (records calls; `download_video` copies a configured local clip to `dest`) and a `fake_port` fixture.

**Interfaces:**
- Produces:
  - `Button = tuple[str, str]` (label, callback data). `Buttons = list[list[Button]]`.
  - `class TelegramPort(Protocol)`:
    - `async download_video(chat_id: int, message_id: int, dest: Path, progress: Callable[[int, int], None]) -> Path`: raises `FileNotFoundError` if the message or video is gone.
    - `async send_video(chat_id: int, path: Path, caption: str, duration: float, width: int, height: int, thumb: Path | None, as_document: bool, progress: Callable[[int, int], None]) -> None`
    - `async send_text(chat_id: int, text: str, buttons: Buttons | None = None) -> int`: returns the message ID.
    - `async edit_text(chat_id: int, msg_id: int, text: str, buttons: Buttons | None = None) -> None`: ignores "message not modified".
  - Callback data formats (used by Tasks 9–11): `ord:as:<job_id>`, `ord:ch:<job_id>`, `ord:x:<job_id>`, `retry:<job_id>`, `discard:<job_id>`, `cancel:<job_id>`.

- [ ] **Step 1:** Write `port.py` and the `FakePort`. Add `test_fake_port_records` to `tests/test_service.py` as a smoke test.
- [ ] **Step 2:** Run `python -m pytest tests/test_service.py -v`. Expected: PASS.
- [ ] **Step 3:** Commit: `feat: Telegram port interface and test fake`.

### Task 9: Job runner

**Files:**
- Create: `tgmerger/jobs.py`
- Test: `tests/test_jobs.py`

**Interfaces:**
- Consumes: `Database`, `Config`, `TelegramPort`, `order_videos`, `probe`, `choose_target`, `parts_to_reencode`, `prepare_part`, `concat`, `thumbnail`, `split_to_limit`, `Throttle`, `t`, `human_size`, `human_duration`.
- Produces: `class JobRunner(db: Database, cfg: Config, port: TelegramPort, disk_free: Callable[[Path], int] = lambda p: shutil.disk_usage(p).free)`:
  - `async start() -> None`: starts `cfg.max_concurrent_jobs` worker tasks, then enqueues the existing `queued` jobs oldest first.
  - `enqueue(job_id: int) -> None`
  - `queue_position(job_id: int) -> int | None`: 1-based, `0` if running, `None` if not in the queue.
  - `cancel(job_id: int) -> bool`: sets that job's cancel event or removes it from the queue. Marks it `cancelled`.
  - `async run_job(job_id: int) -> None`: the full pipeline (callable directly in tests).
  - `recover_on_startup() -> list[Job]`: `running → queued`, deletes `download_dir/<job_id>/`, returns those jobs.

- [ ] **Step 1: Write failing tests** (FakePort, real tiny clips; mark `ffmpeg` where the pipeline runs):
  - `test_happy_path`: 3 waiting clips → claim → `run_job`. The port gets one `send_video` call whose caption contains the first part's `caption_first_line` and the `done_caption` text. The job ends `done`, its rows are deleted and `download_dir/<id>` no longer exists.
  - `test_channel_order_mode`: `mode="channel_order"` → downloads happen in `fwd_post_id` order.
  - `test_disk_check_fails_job`: `disk_free=lambda p: 0` → job `failed`. The last `edit_text` contains the `err_disk` text with buttons `retry:<id>` and `discard:<id>`. There are no download calls.
  - `test_missing_message_fails`: `download_video` raises `FileNotFoundError` → job `failed`, reason shown, temp folder removed.
  - `test_cancel_during_run`: cancelling while downloading → job `cancelled`, temp folder removed, no `send_video`.
  - `test_recover_on_startup`: a job left `running` with a temp folder → after `recover_on_startup()` it's `queued`, the folder is gone and the job is in the returned list.
  - `test_progress_throttled`: with a fake clock, 100 progress callbacks in 1 s → at most 1 `edit_text`.
  - `test_split_when_over_limit`: `cfg.max_upload_mb` tiny → several `send_video` calls with captions containing `(1/N)`…`(N/N)`.
- [ ] **Step 2:** Run `python -m pytest tests/test_jobs.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `run_job` in this order:
  1. Set the state to `running`.
  2. Space check (≥ 3 × the sum of `file_size`).
  3. Download into `download_dir/<id>/part_NNN.<ext>` in `order_videos` order, showing the `downloading` progress.
  4. `probe` each part, then `choose_target` and `parts_to_reencode`.
  5. Show `merging` (with the number of parts being re-encoded) and run `prepare_part` on each. Delete each raw download after its prepared copy exists.
  6. `concat`, then delete the prepared parts.
  7. `split_to_limit(limit = max_upload_mb * 1024 * 1024)`.
  8. Thumbnail at 10 % of each piece.
  9. `send_video` with `as_document = cfg.send_as == "document"`, showing `uploading`.
  10. Set the state to `done` and run `delete_job`.

  Wrap everything in `try/finally` that removes the job folder. `JobCancelled` → `cancelled` + `cancelled` text. Any other exception → `failed` + `failed{reason}`, using a short reason (the exception class and first line, no paths) and Retry/Discard buttons.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: job runner pipeline with cancel, cleanup and recovery`.

### Task 10: Bot service (commands, intake, callbacks)

**Files:**
- Create: `tgmerger/service.py`
- Test: `tests/test_service.py`

**Interfaces:**
- Consumes: `Database`, `Config`, `JobRunner`, `is_allowed`, `is_admin`, `needs_order_prompt`, `t`, `JobState`.
- Produces:
  - `@dataclass class Reply`: `text: str | None = None, buttons: Buttons | None = None, react: str | None = None`. `react` is one emoji from Telegram's standard set; only `"👍"` is used.
  - `@dataclass class IncomingVideo`: the `VideoRow` fields minus `id`, `job_id` and `created_at`.
  - `class BotService(db, cfg, runner, port)` with async methods that return `Reply`:
    - `on_video(user_id, chat_id, v: IncomingVideo)`: not allowed → `not_allowed`; at `max_parts` → `parts_limit`; duplicate → `duplicate`; otherwise `Reply(react="👍")`.
    - `on_merge(user_id, chat_id)`: the order of checks is:
      1. not allowed;
      2. active job → `already_merging`;
      3. fewer than 2 waiting → `need_two`;
      4. not admin and the size is over `max_job_mb` → `too_big`;
      5. queued count ≥ `max_queue` → `queue_full`.

      If all checks pass, send the status message via the port, then `claim_job` with state `awaiting_order` and the `order_prompt` buttons if `needs_order_prompt`, or state `queued` (then `runner.enqueue`) and the `queued` text otherwise. Returns `Reply()`, since the status message was already sent.
    - `on_list`, `on_cancel` (active job → `runner.cancel`; else `clear_waiting` → `cleared{n}`, or `nothing_waiting`), `on_status`, `on_myid` (works for anyone), `on_help`.
    - `on_allow(admin_id, arg)`, `on_deny`, `on_users`: refused for non-admins with `not_allowed`.
    - `on_callback(user_id, data) -> Reply`:
      - The job must belong to `user_id`, otherwise ignore.
      - `ord:as`/`ord:ch` → `set_mode`, `queued`, enqueue.
      - `ord:x` → `cancelled`, and the videos go back to waiting.
      - `retry` → only from `failed`, sets `queued` and enqueues.
      - `discard` → `delete_job`.
      - `cancel` → `runner.cancel`.
    - `async on_startup(now: float) -> None`:
      1. Use `runner.recover_on_startup()` and send `restarted` to those users.
      2. Re-send the `order_prompt` buttons for `awaiting_order` jobs.
      3. If `should_warn_offline(meta last_seen, now, cfg.offline_warn_hours)`, send `offline_warn` to `users_with_waiting()`.
    - `heartbeat(now: float) -> None`: `set_meta("last_seen", now)`.

  Videos going back to waiting after `ord:x`: add `Database.release_job(job_id)` (sets `job_id=NULL` on its videos and deletes the job) to `db.py`, with a test in `test_db.py`.

- [ ] **Step 1: Write failing tests:**
  - `test_not_allowed_gets_id`: the reply contains the user's ID.
  - `test_video_reacts`: the first video → `react == "👍"`. The same document again → the `duplicate` text and no reaction.
  - `test_parts_limit`: with `max_parts=2`, the third video → the `parts_limit` text.
  - `test_merge_needs_two`: 0 and 1 waiting → `need_two`, and no job is created.
  - `test_merge_queues_and_enqueues`: 2 in-order videos → the job is `queued`, `runner.enqueue` was called, and the port's status text contains `2`.
  - `test_merge_out_of_order_prompts`: forwarded post IDs 11, 10 → the job is `awaiting_order` and the buttons have data `ord:as:<id>`, `ord:ch:<id>`, `ord:x:<id>`.
  - `test_merge_while_active`: `already_merging`.
  - `test_failed_job_does_not_block_merge`.
  - `test_too_big_non_admin_only`: a non-admin over `max_job_mb` → `too_big`; the admin → queued.
  - `test_queue_full`.
  - `test_callback_other_user_ignored`.
  - `test_order_cancel_returns_videos`: after `ord:x`, `waiting_videos` has the 2 videos again.
  - `test_cancel_clears_waiting`: no active job → `cleared` with n=3.
  - `test_admin_allow_deny`: `/allow 42` → 42 can now send a video. A non-admin's `/allow` is refused.
  - `test_offline_warning_sent`: `last_seen` 7 h ago and one user with waiting videos → the port gets `send_text` with `offline_warn` for that chat. `last_seen` unset → no warning.
- [ ] **Step 2:** Run `python -m pytest tests/test_service.py tests/test_db.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. Use a stub runner in the tests (it records `enqueue`/`cancel`).
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: bot service for commands, intake and callbacks`.

### Task 11: Telethon glue and entry point

**Files:**
- Create: `tgmerger/bot.py`, `tgmerger/__main__.py`
- Test: manual smoke test (below). This file only translates between Telethon and `BotService`.

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `class TelethonPort(TelegramPort)`, wrapping `TelegramClient`.
  - `async run(cfg: Config) -> None`
  - `python -m tgmerger`

- [ ] **Step 1: Implement `TelethonPort`:**
  - `download_video`: `client.get_messages(chat_id, ids=message_id)`. `None` or no media → `FileNotFoundError`. Then `client.download_media(msg, file=dest, progress_callback=progress)`.
  - `send_video`: `client.send_file(chat_id, path, caption=..., thumb=..., force_document=as_document, supports_streaming=True, attributes=[DocumentAttributeVideo(duration=int(duration), w=width, h=height, supports_streaming=True)], progress_callback=progress)`.
  - `send_text` / `edit_text`: convert `Buttons` with `Button.inline(label, data.encode())`. Catch `MessageNotModifiedError`. On `FloodWaitError`, sleep `e.seconds` and retry once.
- [ ] **Step 2: Implement `run(cfg)`:**
  1. Create `data_dir` and `download_dir`.
  2. Start `TelegramClient(str(cfg.data_dir / "bot"), cfg.api_id, cfg.api_hash, catch_up=True)` with `bot_token`.
  3. Build `Database(cfg.data_dir / "bot.db")`, `JobRunner`, and `BotService`.
  4. Call `await service.on_startup(time.time())`, then `await runner.start()`.
  5. Register handlers for private chats only:
     - `NewMessage(pattern=r"^/(start|help|merge|list|cancel|status|myid|users)(@\w+)?$")` and `NewMessage(pattern=r"^/(allow|deny)(@\w+)?\s+(\d+)$")` → the matching service method.
     - `NewMessage(func=is_video)`, where `is_video` means `msg.video` is set, or a document has a `video/*` MIME type → build `IncomingVideo`:
       - `document_id = msg.document.id`
       - `file_size = msg.document.size`
       - duration from `DocumentAttributeVideo`, or 0
       - `fwd_channel_id = msg.fwd_from.from_id.channel_id` if it's a `PeerChannel`
       - `fwd_post_id = msg.fwd_from.channel_post`
       - `caption_first_line` = the first line of `msg.message`, or None
     - `CallbackQuery` → `on_callback`, then `event.answer()`.
     - Apply each `Reply`: `react` → `SendReactionRequest(peer, msg_id, [ReactionEmoji(r.react)])`, and on failure fall back to silence; `text` → `event.respond(text, buttons=…)`.
  6. A heartbeat task calls `service.heartbeat(time.time())` every 60 s.
  7. `await client.run_until_disconnected()`.
- [ ] **Step 3: Implement `__main__.py`:**
  - `load_dotenv()`, then `load_config(os.environ)`. On `ConfigError`, print the problems and exit with code 2.
  - `check_binaries()`. If anything is missing, print "Install ffmpeg: see README" and exit with code 2.
  - Log at INFO without tokens, then `asyncio.run(run(cfg))`.
- [ ] **Step 4:** Run `python -m pytest -v`. Expected: all PASS (`ffmpeg` tests running, not skipped).
- [ ] **Step 5:** Run `python -m tgmerger` with an empty `.env`. Expected: exit code 2 and a list of the missing keys.
- [ ] **Step 6: Manual smoke test** with a real test bot. Record each result in the commit message:
  - (a) `/myid` from a non-allowed account → shows the ID.
  - (b) Forward 3 parts from a channel → three 👍.
  - (c) `/merge` → status updates, then one video that plays straight through with sound across the joins.
  - (d) Forward 2 parts in reverse, then `/merge` → the order prompt. **Sort by channel order** → correct order.
  - (e) Kill the process during download and restart → "restarted" message, and the merge completes.
  - (f) `/cancel` during a merge → cancelled, and the temp folder is gone.
- [ ] **Step 7:** Commit: `feat: Telethon bot wiring and entry point`.

### Task 12: Packaging and README

**Files:**
- Create: `Dockerfile`, `docker-compose.yml`, `README.md`

- [ ] **Step 1:** `Dockerfile`: `python:3.12-slim`, `apt-get install -y --no-install-recommends ffmpeg`, `pip install .`, a non-root user, `CMD ["python", "-m", "tgmerger"]`. `docker-compose.yml`: `env_file: .env`, volumes `./data:/app/data` and `./downloads:/app/downloads`, `restart: unless-stopped`.
- [ ] **Step 2:** `README.md` (English), with sections in this order:
  1. What it does (2 lines + the UX example from the spec)
  2. Requirements
  3. Create your bot (BotFather)
  4. Get API ID/hash (my.telegram.org)
  5. Install on Windows / Linux / macOS (Python, ffmpeg, `pip install .`)
  6. Configure (`.env` table copied from `.env.example`)
  7. First run, and finding your ID with `/myid`
  8. Adding members (`ALLOWED_USER_IDS` or `/allow`)
  9. Run at start-up (systemd unit example, Windows Task Scheduler steps, Docker)
  10. Commands
  11. FAQ: the 2 GB limit, splitting, disk space (3×), the offline warning, why "Restrict saving content" channels can't be used, `MERGE_MODE=safe` if a merge glitches
  12. A short Burmese section (`မြန်မာ`: what it is, the 5 setup steps, the commands)
  13. License (MIT)
- [ ] **Step 3:** Run `docker build -t tgmerger .`. Expected: success. Then `docker run --rm tgmerger python -c "import tgmerger"`. Expected: exit code 0.
- [ ] **Step 4:** Commit: `docs: README, Dockerfile and compose for self-hosting`.
