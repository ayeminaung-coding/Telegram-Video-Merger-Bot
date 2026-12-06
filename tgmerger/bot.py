"""Telethon glue: the only module that talks to Telegram directly."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from pathlib import Path

from telethon import Button, TelegramClient, events, functions, types
from telethon.errors import FloodWaitError, MessageNotModifiedError

from tgmerger.config import Config
from tgmerger.db import Database
from tgmerger.jobs import JobRunner
from tgmerger.port import Buttons, Progress
from tgmerger.service import BotService, IncomingVideo, Reply
from tgmerger.strings import MENU_COMMANDS

log = logging.getLogger(__name__)

COMMAND = re.compile(r"^/(start|help|merge|list|cancel|status|myid|users|language)(@\w+)?\s*$")
ADMIN_COMMAND = re.compile(r"^/(allow|deny)(@\w+)?\s+(\d+)\s*$")
HEARTBEAT_SECONDS = 60


def is_video_message(msg) -> bool:
    if getattr(msg, "gif", None):
        return False
    if getattr(msg, "video", None):
        return True
    doc = getattr(msg, "document", None)
    mime = getattr(getattr(msg, "file", None), "mime_type", None) or ""
    return doc is not None and mime.startswith("video/")


def incoming_video(msg) -> IncomingVideo:
    doc = msg.video or msg.document
    fwd = msg.fwd_from
    channel_id = post_id = None
    if fwd is not None and isinstance(getattr(fwd, "from_id", None), types.PeerChannel):
        channel_id = fwd.from_id.channel_id
        post_id = getattr(fwd, "channel_post", None)
    text = (msg.message or "").strip()
    return IncomingVideo(
        user_id=msg.sender_id,
        chat_id=msg.chat_id,
        message_id=msg.id,
        document_id=doc.id,
        file_size=msg.file.size or getattr(doc, "size", 0) or 0,
        duration=float(msg.file.duration or 0),
        fwd_channel_id=channel_id,
        fwd_post_id=post_id,
        caption_first_line=text.splitlines()[0] if text else None,
    )


def bot_commands() -> list:
    """The commands Telegram lists under the chat's Menu button."""
    return [types.BotCommand(command=c, description=d) for c, d in MENU_COMMANDS]


async def set_menu(client: TelegramClient) -> None:
    try:
        await client(functions.bots.SetBotCommandsRequest(
            scope=types.BotCommandScopeDefault(), lang_code="", commands=bot_commands()))
    except Exception:
        log.warning("could not set the command menu", exc_info=True)


def to_telethon_buttons(buttons: Buttons | None):
    if buttons is None:
        return None
    return [[Button.inline(label, data.encode()) for label, data in row] for row in buttons]


class TelethonPort:
    def __init__(self, client: TelegramClient):
        self.client = client

    async def _retry(self, make):
        try:
            return await make()
        except FloodWaitError as e:
            await asyncio.sleep(e.seconds + 1)
            return await make()

    async def download_video(self, chat_id: int, message_id: int, dest: Path,
                             progress: Progress) -> Path:
        msg = await self.client.get_messages(chat_id, ids=message_id)
        if msg is None or msg.media is None:
            raise FileNotFoundError(f"message {message_id} has no video")
        path = await self.client.download_media(msg, file=str(dest), progress_callback=progress)
        if not path:
            raise FileNotFoundError(f"message {message_id} could not be downloaded")
        return Path(path)

    async def send_video(self, chat_id: int, path: Path, caption: str, duration: float,
                         width: int, height: int, thumb: Path | None, as_document: bool,
                         progress: Progress) -> None:
        attrs = [types.DocumentAttributeVideo(duration=duration, w=width, h=height,
                                              supports_streaming=True)]
        await self._retry(lambda: self.client.send_file(
            chat_id, str(path), caption=caption, thumb=str(thumb) if thumb else None,
            force_document=as_document, supports_streaming=not as_document,
            attributes=None if as_document else attrs, progress_callback=progress))

    async def send_text(self, chat_id: int, text: str, buttons: Buttons | None = None) -> int:
        msg = await self._retry(lambda: self.client.send_message(
            chat_id, text, buttons=to_telethon_buttons(buttons)))
        return msg.id

    async def edit_text(self, chat_id: int, msg_id: int, text: str,
                        buttons: Buttons | None = None) -> None:
        try:
            await self._retry(lambda: self.client.edit_message(
                chat_id, msg_id, text, buttons=to_telethon_buttons(buttons)))
        except MessageNotModifiedError:
            pass


async def _apply(client: TelegramClient, event, reply: Reply) -> None:
    if reply.react:
        try:
            await client(functions.messages.SendReactionRequest(
                peer=event.chat_id, msg_id=event.message.id,
                reaction=[types.ReactionEmoji(emoticon=reply.react)]))
        except Exception:
            log.debug("reaction failed", exc_info=True)
    if reply.text:
        await event.respond(reply.text, buttons=to_telethon_buttons(reply.buttons))


async def run(cfg: Config, client_factory=TelegramClient) -> None:
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    cfg.download_dir.mkdir(parents=True, exist_ok=True)
    # catch_up=False: missed updates are fetched explicitly (client.catch_up()) only
    # after the handlers below exist; otherwise Telethon replays them into an empty
    # handler list and the forwarded parts are silently lost.
    client = client_factory(str(cfg.data_dir / "bot"), cfg.api_id, cfg.api_hash, catch_up=False)
    db = Database(cfg.data_dir / "bot.db")
    port = TelethonPort(client)
    runner = JobRunner(db, cfg, port)
    service = BotService(db, cfg, runner, port)

    @client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
    async def on_message(event):
        msg = event.message
        user_id = event.sender_id
        try:
            if is_video_message(msg):
                reply = await service.on_video(user_id, event.chat_id, incoming_video(msg))
            elif m := COMMAND.match(msg.message or ""):
                cmd = m.group(1)
                reply = await {
                    "start": lambda: service.on_help(user_id),
                    "help": lambda: service.on_help(user_id),
                    "merge": lambda: service.on_merge(user_id, event.chat_id),
                    "list": lambda: service.on_list(user_id),
                    "cancel": lambda: service.on_cancel(user_id),
                    "status": lambda: service.on_status(user_id),
                    "myid": lambda: service.on_myid(user_id),
                    "users": lambda: service.on_users(user_id),
                    "language": lambda: service.on_language(user_id),
                }[cmd]()
            elif m := ADMIN_COMMAND.match(msg.message or ""):
                handler = service.on_allow if m.group(1) == "allow" else service.on_deny
                reply = await handler(user_id, m.group(3))
            else:
                return
            await _apply(client, event, reply)
        except Exception:
            log.exception("error handling message from %s", user_id)

    @client.on(events.CallbackQuery())
    async def on_button(event):
        try:
            reply = await service.on_callback(event.sender_id, event.data.decode(), event.chat_id)
            await event.answer()
            buttons = to_telethon_buttons(reply.buttons)
            if reply.text and reply.edit:
                try:
                    await event.edit(reply.text, buttons=buttons)
                except MessageNotModifiedError:
                    pass
            elif reply.text:
                await event.respond(reply.text, buttons=buttons)
        except Exception:
            log.exception("error handling button from %s", event.sender_id)

    async def heartbeat() -> None:
        while True:
            service.heartbeat(time.time())
            await asyncio.sleep(HEARTBEAT_SECONDS)

    beat = None
    try:
        await client.start(bot_token=cfg.bot_token)
        me = await client.get_me()
        log.info("logged in as @%s", me.username)
        await set_menu(client)
        await service.on_startup(time.time())
        await runner.start()
        await client.catch_up()
        beat = asyncio.create_task(heartbeat())
        log.info("bot is running")
        await client.run_until_disconnected()
    finally:
        if beat:
            beat.cancel()
        await runner.stop()
        db.close()
