"""Merge job queue and pipeline: download → probe → prepare → concat → split → upload."""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
from pathlib import Path
from typing import Awaitable, Callable, TypeVar

from tgmerger.config import Config
from tgmerger.db import Database, Job
from tgmerger.media.ffmpeg import JobCancelled, concat, prepare_part, thumbnail
from tgmerger.media.plan import choose_target, parts_to_reencode
from tgmerger.media.probe import probe
from tgmerger.media.split import split_to_limit
from tgmerger.ordering import order_videos
from tgmerger.port import Buttons, TelegramPort
from tgmerger.progress import Throttle, human_duration, human_size
from tgmerger.states import JobState
from tgmerger.strings import t

log = logging.getLogger(__name__)

MB = 1024 * 1024
DISK_FACTOR = 3
T = TypeVar("T")


class DiskSpaceError(Exception):
    def __init__(self, need: int, free: int):
        super().__init__("not enough disk space")
        self.need = need
        self.free = free


def _default_disk_free(path: Path) -> int:
    path.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(path).free


class JobRunner:
    def __init__(self, db: Database, cfg: Config, port: TelegramPort,
                 disk_free: Callable[[Path], int] = _default_disk_free,
                 clock: Callable[[], float] = time.monotonic):
        self.db = db
        self.cfg = cfg
        self.port = port
        self.disk_free = disk_free
        self.clock = clock
        self._order: list[int] = []
        self._running: set[int] = set()
        self._cancel: dict[int, asyncio.Event] = {}
        self._wakeup: asyncio.Event | None = None
        self._workers: list[asyncio.Task] = []
        self._completed: dict[int, bool] = {}

    # --- queue --------------------------------------------------------------
    async def start(self) -> None:
        self._wakeup = asyncio.Event()
        for job in self.db.jobs_in_state(JobState.QUEUED):
            self.enqueue(job.id)
        self._workers = [asyncio.create_task(self._worker())
                         for _ in range(max(1, self.cfg.max_concurrent_jobs))]

    async def stop(self) -> None:
        for w in self._workers:
            w.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers = []

    def enqueue(self, job_id: int) -> None:
        if job_id not in self._order and job_id not in self._running:
            self._order.append(job_id)
            if self._wakeup:
                self._wakeup.set()

    def queue_position(self, job_id: int) -> int | None:
        if job_id in self._running:
            return 0
        if job_id in self._order:
            return self._order.index(job_id) + 1
        return None

    def queued_count(self) -> int:
        return len(self._order)

    def cancel(self, job_id: int) -> bool:
        if job_id in self._running:
            self._cancel.setdefault(job_id, asyncio.Event()).set()
            return True
        if job_id in self._order:
            self._order.remove(job_id)
        job = self.db.get_job(job_id)
        if job is not None and job.state is JobState.QUEUED:
            # Also covers a queued job the runner never heard of (e.g. lost enqueue).
            self.db.set_state(job_id, JobState.CANCELLED)
            self.db.release_job(job_id)
            return True
        return False

    async def _worker(self) -> None:
        assert self._wakeup is not None
        while True:
            if not self._order:
                self._wakeup.clear()
                await self._wakeup.wait()
                continue
            job_id = self._order.pop(0)
            try:
                await self.run_job(job_id)
            except Exception:  # run_job reports its own failures; never kill the worker
                log.exception("job %s crashed", job_id)

    def recover_on_startup(self) -> list[Job]:
        recovered = []
        for job in self.db.jobs_in_state(JobState.RUNNING):
            self.db.set_state(job.id, JobState.QUEUED)
            shutil.rmtree(self._workdir(job.id), ignore_errors=True)
            recovered.append(self.db.get_job(job.id))
        return recovered

    # --- pipeline -----------------------------------------------------------
    def _workdir(self, job_id: int) -> Path:
        return self.cfg.download_dir / str(job_id)

    def _t(self, user_id: int, key: str, /, **kw) -> str:
        return t(self.db.get_language(user_id) or self.cfg.language, key, **kw)

    async def run_job(self, job_id: int) -> None:
        job = self.db.get_job(job_id)
        if job is None or job.state is not JobState.QUEUED:
            return
        self._running.add(job_id)
        cancel = self._cancel.setdefault(job_id, asyncio.Event())
        workdir = self._workdir(job_id)
        edits: set[asyncio.Task] = set()
        throttle = Throttle(5.0, clock=self.clock)

        cancel_button = [[(self._t(job.user_id, "btn_cancel"), f"cancel:{job_id}")]]

        def status(text: str, buttons: Buttons | None = None, force: bool = False,
                   cancellable: bool = True) -> None:
            if buttons is None and cancellable:
                buttons = cancel_button
            if force or throttle.ready():
                task = asyncio.create_task(self._safe_edit(job.chat_id, job.status_msg_id,
                                                           text, buttons))
                edits.add(task)
                task.add_done_callback(edits.discard)

        error: Exception | None = None
        cancelled = False
        try:
            try:
                self.db.set_state(job_id, JobState.RUNNING)
                await self._pipeline(job, workdir, cancel, status)
            except JobCancelled:
                cancelled = True
            except Exception as exc:  # report every failure to the user
                log.warning("job %s failed", job_id, exc_info=True)
                error = exc
            await self._drain(edits)
        finally:
            # Clean up and leave the running set *before* telling the user, so a
            # Retry pressed right away is queued instead of ignored.
            shutil.rmtree(workdir, ignore_errors=True)
            self._cancel.pop(job_id, None)
            if not (cancelled or error):
                self._finish(job_id)

        if cancelled:
            self.db.set_state(job_id, JobState.CANCELLED)
            self.db.release_job(job_id)
            self._running.discard(job_id)
            await self._safe_edit(job.chat_id, job.status_msg_id, self._t(job.user_id, "cancelled"))
        elif error is not None:
            reason = self._reason(error, job.user_id)
            self.db.set_state(job_id, JobState.FAILED, error=reason)
            self._running.discard(job_id)
            await self._safe_edit(
                job.chat_id, job.status_msg_id, self._t(job.user_id, "failed", reason=reason),
                [[(self._t(job.user_id, "btn_retry"), f"retry:{job_id}"),
                  (self._t(job.user_id, "btn_discard"), f"discard:{job_id}")]],
            )

    def _finish(self, job_id: int) -> None:
        """Mark a job done if it completed; always leave the running set."""
        try:
            job = self.db.get_job(job_id)
            if job is not None and job.state is JobState.RUNNING and self._completed.pop(job_id, False):
                self.db.set_state(job_id, JobState.DONE)
                self.db.delete_job(job_id)
        finally:
            self._running.discard(job_id)

    async def _pipeline(self, job: Job, workdir: Path, cancel: asyncio.Event, status) -> None:
        videos = order_videos(self.db.job_videos(job.id), job.mode)
        n = len(videos)
        total = sum(v.file_size for v in videos)
        need = total * DISK_FACTOR
        free = self.disk_free(self.cfg.download_dir)
        if free < need:
            raise DiskSpaceError(need, free)
        workdir.mkdir(parents=True, exist_ok=True)

        # 1. download
        raw: list[Path] = []
        done_before = 0
        for i, v in enumerate(videos, 1):
            dest = workdir / f"part_{i:03d}.mp4"

            def on_progress(cur: int, _tot: int, i=i, base=done_before) -> None:
                status(self._t(job.user_id, "downloading", i=i, n=n, done=human_size(base + cur),
                               total=human_size(total)))

            await self._cancellable(
                self.port.download_video(v.chat_id, v.message_id, dest, on_progress), cancel)
            raw.append(dest)
            done_before += v.file_size

        # 2. probe and plan
        probes = [await probe(p) for p in raw]
        target = choose_target(probes, self.cfg.merge_mode)
        flags = parts_to_reencode(probes, target)
        status(self._t(job.user_id, "merging", reencode=sum(flags)), force=True)

        # 3. prepare parts, freeing each download as soon as it is converted
        prepared: list[Path] = []
        for i, (pr, flag) in enumerate(zip(probes, flags), 1):
            out = await prepare_part(pr, workdir / f"prep_{i:03d}.ts", target.fingerprint,
                                     flag, cancel)
            pr.path.unlink(missing_ok=True)
            prepared.append(out)

        # 4. join
        merged = await concat(prepared, workdir / "merged.mp4", cancel)
        for p in prepared:
            p.unlink(missing_ok=True)
        merged_info = await probe(merged)

        # 5. split if over the upload limit
        pieces = await split_to_limit(merged, merged_info.duration,
                                      self.cfg.max_upload_mb * MB, workdir, cancel)
        if pieces != [merged]:
            merged.unlink(missing_ok=True)

        # 6. upload
        lines = (videos[0].caption_first_line or "").strip().splitlines()
        title = lines[0].strip() if lines else ""
        caption = self._t(job.user_id, "done_caption", title=title, n=n,
                          duration=human_duration(merged_info.duration)).strip()
        for k, piece in enumerate(pieces, 1):
            info = await probe(piece)
            thumb = await self._thumb(piece, workdir / f"thumb_{k:03d}.jpg", info.duration)
            text = caption if len(pieces) == 1 else f"{caption} ({k}/{len(pieces)})"

            def on_upload(cur: int, tot: int) -> None:
                pct = int(cur * 100 / tot) if tot else 100
                status(self._t(job.user_id, "uploading", percent=pct))

            await self._cancellable(
                self.port.send_video(job.chat_id, piece, text, info.duration, info.video.width,
                                     info.video.height, thumb, self.cfg.send_as == "document",
                                     on_upload),
                cancel)
        status(caption, force=True, cancellable=False)
        self._completed[job.id] = True

    # --- helpers --------------------------------------------------------------
    @staticmethod
    async def _cancellable(coro: Awaitable[T], cancel: asyncio.Event) -> T:
        if cancel.is_set():
            if asyncio.iscoroutine(coro):
                coro.close()
            raise JobCancelled()
        task = asyncio.ensure_future(coro)
        waiter = asyncio.create_task(cancel.wait())
        try:
            await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waiter.cancel()
        if cancel.is_set():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise JobCancelled()
        return task.result()

    async def _thumb(self, piece: Path, dst: Path, duration: float) -> Path | None:
        try:
            return await thumbnail(piece, dst, duration * 0.1)
        except Exception:
            log.info("thumbnail failed for %s", piece.name, exc_info=True)
            return None

    async def _safe_edit(self, chat_id: int, msg_id: int, text: str,
                         buttons: Buttons | None = None) -> None:
        try:
            await self.port.edit_text(chat_id, msg_id, text, buttons)
        except Exception:
            log.info("could not edit status message", exc_info=True)

    @staticmethod
    async def _drain(edits: set[asyncio.Task]) -> None:
        if edits:
            await asyncio.gather(*list(edits), return_exceptions=True)

    def _reason(self, exc: Exception, user_id: int) -> str:
        if isinstance(exc, DiskSpaceError):
            return self._t(user_id, "err_disk", need=human_size(exc.need), free=human_size(exc.free))
        if isinstance(exc, FileNotFoundError):
            return self._t(user_id, "err_missing")
        first = str(exc).splitlines()[0] if str(exc) else ""
        name = type(exc).__name__
        return f"{name}: {first}"[:200] if first else name
