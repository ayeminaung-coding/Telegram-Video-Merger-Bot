"""What the bot does for each command, video and button press.

Returns Reply objects; bot.py turns them into Telegram messages and reactions.
Long-lived status messages are sent and edited through the TelegramPort.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass

from tgmerger.access import is_admin, is_allowed
from tgmerger.config import Config
from tgmerger.db import Database, Job, VideoRow
from tgmerger.heartbeat import should_warn_offline
from tgmerger.ordering import needs_order_prompt
from tgmerger.port import Buttons, TelegramPort
from tgmerger.progress import human_duration, human_size
from tgmerger.states import JobState
from tgmerger.strings import t

log = logging.getLogger(__name__)
MB = 1024 * 1024


@dataclass
class Reply:
    text: str | None = None
    buttons: Buttons | None = None
    react: str | None = None


@dataclass
class IncomingVideo:
    user_id: int
    chat_id: int
    message_id: int
    document_id: int
    file_size: int
    duration: float
    fwd_channel_id: int | None
    fwd_post_id: int | None
    caption_first_line: str | None


class BotService:
    def __init__(self, db: Database, cfg: Config, runner, port: TelegramPort,
                 summary_delay: float = 2.0):
        self.db = db
        self.cfg = cfg
        self.runner = runner
        self.port = port
        # "N parts received" message: posted once a burst of forwards goes quiet,
        # then edited as more parts arrive, so a 40-part forward gives one message.
        self.summary_delay = summary_delay
        self._summary_msg: dict[int, tuple[int, int]] = {}  # user -> (chat, message)
        self._summary_task: dict[int, asyncio.Task] = {}

    # --- helpers ------------------------------------------------------------
    def _t(self, key: str, **kw) -> str:
        return t(self.cfg.language, key, **kw)

    def _allowed(self, user_id: int) -> bool:
        return is_allowed(user_id, self.cfg, self.db.allowed_users())

    def _refuse(self, user_id: int) -> Reply:
        return Reply(text=self._t("not_allowed", user_id=user_id))

    def _order_buttons(self, job_id: int) -> Buttons:
        return [[(self._t("btn_as_sent"), f"ord:as:{job_id}")],
                [(self._t("btn_sort"), f"ord:ch:{job_id}")],
                [(self._t("btn_cancel"), f"ord:x:{job_id}")]]

    def _queued_text(self, job: Job) -> str:
        videos = self.db.job_videos(job.id)
        position = self.runner.queue_position(job.id)
        return self._t("queued", n=len(videos), size=human_size(sum(v.file_size for v in videos)),
                       position=position if position is not None else "-")

    def _cancel_buttons(self, job_id: int) -> Buttons:
        return [[(self._t("btn_cancel"), f"cancel:{job_id}")]]

    async def _queue(self, job: Job) -> None:
        self.runner.enqueue(job.id)
        await self.port.edit_text(job.chat_id, job.status_msg_id, self._queued_text(job),
                                  self._cancel_buttons(job.id))

    # --- intake -------------------------------------------------------------
    async def on_video(self, user_id: int, chat_id: int, v: IncomingVideo) -> Reply:
        if not self._allowed(user_id):
            return self._refuse(user_id)
        if len(self.db.waiting_videos(user_id)) >= self.cfg.max_parts:
            return Reply(text=self._t("parts_limit", max=self.cfg.max_parts))
        row = VideoRow(user_id=user_id, chat_id=chat_id, message_id=v.message_id,
                       document_id=v.document_id, file_size=v.file_size, duration=v.duration,
                       fwd_channel_id=v.fwd_channel_id, fwd_post_id=v.fwd_post_id,
                       caption_first_line=v.caption_first_line)
        if not self.db.add_video(row):
            return Reply(text=self._t("duplicate"))
        self._schedule_summary(user_id, chat_id)
        return Reply(react="👍")

    def _schedule_summary(self, user_id: int, chat_id: int) -> None:
        old = self._summary_task.get(user_id)
        if old is not None:
            old.cancel()
        self._summary_task[user_id] = asyncio.create_task(self._post_summary(user_id, chat_id))

    async def _post_summary(self, user_id: int, chat_id: int) -> None:
        await asyncio.sleep(self.summary_delay)
        self._summary_task.pop(user_id, None)
        waiting = self.db.waiting_videos(user_id)
        if not waiting:
            return
        text = self._t("received", n=len(waiting),
                       size=human_size(sum(v.file_size for v in waiting)),
                       duration=human_duration(sum(v.duration for v in waiting)))
        buttons = [[(self._t("btn_merge"), "merge")]]
        existing = self._summary_msg.get(user_id)
        if existing is not None:
            try:
                await self.port.edit_text(existing[0], existing[1], text, buttons)
                return
            except Exception:
                log.info("could not edit summary for %s; sending a new one", user_id,
                         exc_info=True)
        msg_id = await self._send_safe(chat_id, text, buttons)
        if msg_id:
            self._summary_msg[user_id] = (chat_id, msg_id)

    def _drop_summary(self, user_id: int) -> None:
        """The waiting list was used or cleared: the next forward starts a new message."""
        task = self._summary_task.pop(user_id, None)
        if task is not None:
            task.cancel()
        self._summary_msg.pop(user_id, None)

    # --- commands -----------------------------------------------------------
    async def on_merge(self, user_id: int, chat_id: int) -> Reply:
        if not self._allowed(user_id):
            return self._refuse(user_id)
        if self.db.active_job(user_id):
            return Reply(text=self._t("already_merging"))
        waiting = self.db.waiting_videos(user_id)
        if len(waiting) < 2:
            return Reply(text=self._t("need_two"))
        total = sum(v.file_size for v in waiting)
        if not is_admin(user_id, self.cfg) and total > self.cfg.max_job_mb * MB:
            return Reply(text=self._t("too_big", size=human_size(total),
                                      max=human_size(self.cfg.max_job_mb * MB)))
        if self.runner.queued_count() >= self.cfg.max_queue:
            return Reply(text=self._t("queue_full"))

        prompt = needs_order_prompt(waiting)
        state = JobState.AWAITING_ORDER if prompt else JobState.QUEUED
        # Claim first (the buttons need the job ID); enqueue only after the status
        # message exists so the runner always has a message to edit.
        job = self.db.claim_job(user_id, chat_id, 0, state, "as_sent")
        if job is None:
            return Reply(text=self._t("need_two"))
        self._drop_summary(user_id)
        try:
            if prompt:
                msg_id = await self.port.send_text(chat_id, self._t("order_prompt"),
                                                   self._order_buttons(job.id))
                self.db.set_status_msg(job.id, msg_id)
                return Reply()
            position = self.runner.queued_count() + 1
            msg_id = await self.port.send_text(chat_id, self._t(
                "queued", n=len(waiting), size=human_size(total), position=position),
                self._cancel_buttons(job.id))
        except BaseException:
            # No status message means nobody could ever see or cancel this job.
            self.db.release_job(job.id)
            raise
        self.db.set_status_msg(job.id, msg_id)
        self.runner.enqueue(job.id)
        return Reply()

    async def on_list(self, user_id: int) -> Reply:
        if not self._allowed(user_id):
            return self._refuse(user_id)
        waiting = self.db.waiting_videos(user_id)
        if not waiting:
            return Reply(text=self._t("nothing_waiting"))
        return Reply(text=self._t("list", n=len(waiting),
                                  size=human_size(sum(v.file_size for v in waiting)),
                                  duration=human_duration(sum(v.duration for v in waiting))))

    async def on_cancel(self, user_id: int) -> Reply:
        if not self._allowed(user_id):
            return self._refuse(user_id)
        job = self.db.active_job(user_id)
        if job is not None:
            return await self._cancel_job(job)
        n = self.db.clear_waiting(user_id)
        self._drop_summary(user_id)
        return Reply(text=self._t("cleared", n=n) if n else self._t("nothing_waiting"))

    async def _cancel_job(self, job: Job) -> Reply:
        if job.state is JobState.AWAITING_ORDER:
            self.db.set_state(job.id, JobState.CANCELLED)
            self.db.release_job(job.id)
            await self.port.edit_text(job.chat_id, job.status_msg_id, self._t("cancelled"))
            return Reply()
        was_running = self.runner.queue_position(job.id) == 0
        self.runner.cancel(job.id)
        if was_running:
            return Reply()  # the runner edits the status message when it stops
        await self.port.edit_text(job.chat_id, job.status_msg_id, self._t("cancelled"))
        return Reply()

    async def on_status(self, user_id: int) -> Reply:
        if not self._allowed(user_id):
            return self._refuse(user_id)
        job = self.db.active_job(user_id)
        if job is None:
            return Reply(text=self._t("status_none"))
        position = self.runner.queue_position(job.id)
        return Reply(text=self._t("status", state=job.state.value,
                                  position=position if position is not None else "-"))

    async def on_myid(self, user_id: int) -> Reply:
        return Reply(text=self._t("myid", user_id=user_id))

    async def on_help(self, user_id: int) -> Reply:
        return Reply(text=self._t("help"))

    # --- admin --------------------------------------------------------------
    async def on_allow(self, admin_id: int, arg: str) -> Reply:
        if not is_admin(admin_id, self.cfg):
            return self._refuse(admin_id)
        user_id = int(arg)
        self.db.allow_user(user_id, added_by=admin_id)
        return Reply(text=self._t("allowed", user_id=user_id))

    async def on_deny(self, admin_id: int, arg: str) -> Reply:
        if not is_admin(admin_id, self.cfg):
            return self._refuse(admin_id)
        user_id = int(arg)
        self.db.deny_user(user_id)
        return Reply(text=self._t("denied", user_id=user_id))

    async def on_users(self, admin_id: int) -> Reply:
        if not is_admin(admin_id, self.cfg):
            return self._refuse(admin_id)
        ids = sorted(set(self.cfg.allowed_user_ids) | self.db.allowed_users())
        return Reply(text=self._t("users", ids=", ".join(map(str, ids)) or "-"))

    # --- buttons ------------------------------------------------------------
    async def on_callback(self, user_id: int, data: str, chat_id: int | None = None) -> Reply:
        if data == "merge":
            return await self.on_merge(user_id, chat_id if chat_id is not None else user_id)
        parts = data.split(":")
        try:
            job_id = int(parts[-1])
        except ValueError:
            return Reply()
        job = self.db.get_job(job_id)
        if job is None or job.user_id != user_id:
            return Reply()
        action = parts[0] if parts[0] != "ord" else f"ord:{parts[1]}"

        if action in ("ord:as", "ord:ch") and job.state is JobState.AWAITING_ORDER:
            self.db.set_mode(job.id, "as_sent" if action == "ord:as" else "channel_order")
            self.db.set_state(job.id, JobState.QUEUED)
            await self._queue(self.db.get_job(job.id))
        elif action == "ord:x" and job.state is JobState.AWAITING_ORDER:
            await self._cancel_job(job)
        elif action == "retry" and job.state is JobState.FAILED:
            if self.db.active_job(user_id):
                return Reply(text=self._t("already_merging"))
            self.db.set_state(job.id, JobState.QUEUED)
            await self._queue(self.db.get_job(job.id))
        elif action == "discard" and job.state is JobState.FAILED:
            self.db.delete_job(job.id)
            await self.port.edit_text(job.chat_id, job.status_msg_id, self._t("cancelled"))
        elif action == "cancel" and job.state in (JobState.QUEUED, JobState.RUNNING):
            await self._cancel_job(job)
        return Reply()

    # --- lifecycle ----------------------------------------------------------
    async def on_startup(self, now: float) -> None:
        for job in self.runner.recover_on_startup():
            await self._send_safe(job.chat_id, self._t("restarted"))
        for job in self.db.jobs_in_state(JobState.AWAITING_ORDER):
            msg_id = await self._send_safe(job.chat_id, self._t("order_prompt"),
                                           self._order_buttons(job.id))
            if msg_id:
                self.db.set_status_msg(job.id, msg_id)
        last = self.db.get_meta("last_seen")
        last_seen = float(last) if last else None
        if should_warn_offline(last_seen, now, self.cfg.offline_warn_hours):
            fmt = "%Y-%m-%d %H:%M"
            since = time.strftime(fmt, time.localtime(last_seen))
            until = time.strftime(fmt, time.localtime(now))
            for _user, chat in self.db.users_with_waiting():
                await self._send_safe(chat, self._t("offline_warn", since=since, until=until))
        self.heartbeat(now)

    def heartbeat(self, now: float) -> None:
        self.db.set_meta("last_seen", repr(now))

    async def _send_safe(self, chat_id: int, text: str, buttons: Buttons | None = None) -> int:
        try:
            return await self.port.send_text(chat_id, text, buttons)
        except Exception:
            log.info("could not message chat %s", chat_id, exc_info=True)
            return 0
