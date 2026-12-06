import asyncio

import pytest

from tests.conftest import FakePort, make_clip, make_video, requires_ffmpeg
from tgmerger.config import load_config
from tgmerger.jobs import JobRunner
from tgmerger.states import JobState

BASE = {"API_ID": "1", "API_HASH": "h", "BOT_TOKEN": "t", "ADMIN_ID": "9"}
BIG_DISK = lambda p: 10 ** 12  # noqa: E731


def cfg_for(tmp_path, **extra):
    env = {**BASE, "DOWNLOAD_DIR": str(tmp_path / "dl"), **{k: str(v) for k, v in extra.items()}}
    return load_config(env)


def setup_job(db, tmp_path, n=3, mode="as_sent", posts=None, user=1, clips=True, seconds=1.0):
    port_clips = {}
    for i in range(n):
        mid = i + 1
        post = posts[i] if posts else None
        db.add_video(make_video(user_id=user, message_id=mid, size=10_000,
                                fwd_channel_id=100 if posts else None, fwd_post_id=post,
                                caption=f"Drama ep{mid}\nmore text" if mid == 1 else None))
        if clips:
            port_clips[(user, mid)] = make_clip(tmp_path, f"src{mid}.mp4", seconds=seconds, gop=15)
    job = db.claim_job(user, user, 500, JobState.QUEUED, mode)
    return job, FakePort(clips=port_clips)


@pytest.mark.ffmpeg
@requires_ffmpeg
async def test_happy_path(db, tmp_path):
    job, port = setup_job(db, tmp_path)
    cfg = cfg_for(tmp_path)
    runner = JobRunner(db, cfg, port, disk_free=BIG_DISK)
    await runner.run_job(job.id)
    assert len(port.videos) == 1
    sent = port.videos[0]
    assert "Drama ep1" in sent["caption"] and "more text" not in sent["caption"]
    assert "Full version · 🎞 3 parts" in sent["caption"]
    assert sent["duration"] == pytest.approx(3.0, abs=0.4)
    assert (sent["width"], sent["height"]) == (320, 240)
    assert sent["as_document"] is False
    assert db.get_job(job.id) is None
    assert db.job_videos(job.id) == []
    assert not (cfg.download_dir / str(job.id)).exists()


@pytest.mark.ffmpeg
@requires_ffmpeg
async def test_channel_order_mode(db, tmp_path):
    job, port = setup_job(db, tmp_path, posts=[12, 10, 11], mode="channel_order")
    runner = JobRunner(db, cfg_for(tmp_path), port, disk_free=BIG_DISK)
    await runner.run_job(job.id)
    assert port.downloads == [(1, 2), (1, 3), (1, 1)]


async def test_disk_check_fails_job(db, tmp_path):
    job, port = setup_job(db, tmp_path, clips=False)
    runner = JobRunner(db, cfg_for(tmp_path), port, disk_free=lambda p: 0)
    await runner.run_job(job.id)
    assert db.get_job(job.id).state is JobState.FAILED
    _, msg_id, text, buttons = port.texts[-1]
    assert msg_id == 500
    assert "not enough disk space" in text
    assert [b[1] for b in buttons[0]] == [f"retry:{job.id}", f"discard:{job.id}"]
    assert port.downloads == []
    assert len(db.job_videos(job.id)) == 3  # kept for Retry


async def test_missing_message_fails(db, tmp_path):
    job, port = setup_job(db, tmp_path, clips=False)
    cfg = cfg_for(tmp_path)
    runner = JobRunner(db, cfg, port, disk_free=BIG_DISK)
    await runner.run_job(job.id)
    j = db.get_job(job.id)
    assert j.state is JobState.FAILED and j.error
    assert "Merge failed" in port.texts[-1][2]
    assert str(tmp_path) not in port.texts[-1][2]
    assert not (cfg.download_dir / str(job.id)).exists()


async def test_cancel_during_run(db, tmp_path):
    job, port = setup_job(db, tmp_path, clips=False)
    cfg = cfg_for(tmp_path)
    runner = JobRunner(db, cfg, port, disk_free=BIG_DISK)

    async def hook(chat_id, message_id):
        assert runner.cancel(job.id) is True
        await asyncio.sleep(0.05)

    port.on_download = hook
    port.clips = {(1, 1): tmp_path / "x"}
    (tmp_path / "x").write_bytes(b"1")
    await runner.run_job(job.id)
    assert db.get_job(job.id) is None  # job removed...
    assert len(db.waiting_videos(1)) == 3  # ...and its parts go back to the waiting list
    assert port.videos == []
    assert "Cancelled" in port.texts[-1][2]
    assert not (cfg.download_dir / str(job.id)).exists()


async def test_cancel_queued_job(db, tmp_path):
    job, port = setup_job(db, tmp_path, clips=False)
    runner = JobRunner(db, cfg_for(tmp_path), port, disk_free=BIG_DISK)
    runner.enqueue(job.id)
    assert runner.queue_position(job.id) == 1
    assert runner.cancel(job.id) is True
    assert runner.queue_position(job.id) is None
    assert db.get_job(job.id) is None
    assert len(db.waiting_videos(1)) == 3


def test_recover_on_startup(db, tmp_path):
    job, port = setup_job(db, tmp_path, clips=False)
    db.set_state(job.id, JobState.RUNNING)
    cfg = cfg_for(tmp_path)
    leftover = cfg.download_dir / str(job.id)
    leftover.mkdir(parents=True)
    (leftover / "part_001.mp4").write_bytes(b"x")
    runner = JobRunner(db, cfg, port, disk_free=BIG_DISK)
    recovered = runner.recover_on_startup()
    assert [j.id for j in recovered] == [job.id]
    assert db.get_job(job.id).state is JobState.QUEUED
    assert not leftover.exists()


async def test_progress_throttled(db, tmp_path):
    job, _ = setup_job(db, tmp_path, n=2, clips=False)

    class ChattyPort(FakePort):
        async def download_video(self, chat_id, message_id, dest, progress):
            self.downloads.append((chat_id, message_id))
            for i in range(100):
                progress(i, 100)
            raise FileNotFoundError("stop here")

    port = ChattyPort()
    runner = JobRunner(db, cfg_for(tmp_path), port, disk_free=BIG_DISK, clock=lambda: 50.0)
    await runner.run_job(job.id)
    downloading = [t for t in port.texts if t[2].startswith("⬇️")]
    assert len(downloading) <= 1


async def test_queue_runs_jobs_in_order(db, tmp_path):
    ran = []
    runner = JobRunner(db, cfg_for(tmp_path), FakePort(), disk_free=BIG_DISK)

    async def fake_run(job_id):
        ran.append(job_id)

    runner.run_job = fake_run
    ids = []
    for u in (1, 2):
        db.add_video(make_video(user_id=u, message_id=1))
        ids.append(db.claim_job(u, u, 5, JobState.QUEUED, "as_sent").id)
    await runner.start()
    for _ in range(50):
        if len(ran) == 2:
            break
        await asyncio.sleep(0.01)
    await runner.stop()
    assert ran == ids


@pytest.mark.ffmpeg
@requires_ffmpeg
async def test_split_when_over_limit(db, tmp_path, monkeypatch):
    job, port = setup_job(db, tmp_path, n=2, seconds=3.0)
    runner = JobRunner(db, cfg_for(tmp_path, MAX_UPLOAD_MB=1), port, disk_free=BIG_DISK)
    # Shrink "1 MB" so the limit is ~60 % of the merged size, forcing a split.
    total = sum(p.stat().st_size for p in port.clips.values())
    limit = int(total * 0.6)
    monkeypatch.setattr("tgmerger.jobs.MB", limit)
    await runner.run_job(job.id)
    n = len(port.videos)
    assert n >= 2
    captions = [v["caption"] for v in port.videos]
    assert captions[0].endswith(f"(1/{n})") and captions[-1].endswith(f"({n}/{n})")
    assert all(v["size"] <= limit for v in port.videos)


async def test_progress_has_cancel_button(db, tmp_path):
    job, _ = setup_job(db, tmp_path, n=2, clips=False)

    class OnceProgress(FakePort):
        async def download_video(self, chat_id, message_id, dest, progress):
            progress(1, 2)
            await asyncio.sleep(0)
            raise FileNotFoundError("stop")

    port = OnceProgress()
    await JobRunner(db, cfg_for(tmp_path), port, disk_free=BIG_DISK).run_job(job.id)
    downloading = [t for t in port.texts if t[2].startswith("⬇️")]
    assert downloading and downloading[0][3] == [[("❌ Cancel", f"cancel:{job.id}")]]


async def test_cancel_job_unknown_to_runner_releases(db, tmp_path):
    job, port = setup_job(db, tmp_path, clips=False)  # queued in DB, never enqueued
    runner = JobRunner(db, cfg_for(tmp_path), port, disk_free=BIG_DISK)
    assert runner.cancel(job.id) is True
    assert db.get_job(job.id) is None
    assert len(db.waiting_videos(1)) == 3


async def test_retry_during_final_edit_is_not_lost(db, tmp_path):
    job, _ = setup_job(db, tmp_path, clips=False)
    holder = {}

    class RetryOnFail(FakePort):
        async def edit_text(self, chat_id, msg_id, text, buttons=None):
            await super().edit_text(chat_id, msg_id, text, buttons)
            if text.startswith("❌") and not holder.get("done"):
                holder["done"] = True
                db.set_state(job.id, JobState.QUEUED)  # what the Retry button does
                holder["runner"].enqueue(job.id)

    runner = JobRunner(db, cfg_for(tmp_path), RetryOnFail(), disk_free=BIG_DISK)
    holder["runner"] = runner
    await runner.run_job(job.id)
    assert db.get_job(job.id).state is JobState.QUEUED
    assert runner.queue_position(job.id) == 1


@pytest.mark.ffmpeg
@requires_ffmpeg
async def test_job_messages_use_users_language(db, tmp_path):
    job, port = setup_job(db, tmp_path, clips=False)
    db.set_language(1, "my")
    runner = JobRunner(db, cfg_for(tmp_path), port, disk_free=BIG_DISK)
    await runner.run_job(job.id)
    text, buttons = port.texts[-1][2], port.texts[-1][3]
    assert "ပေါင်းလို့ မရပါ" in text and "ပြန် forward" in text
    assert buttons[0][0][0] == "🔁 ထပ်ကြိုးစားမယ်"
