"""The small interface the job runner and service use to talk to Telegram.

bot.py implements it with Telethon; tests use a fake.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Protocol

Button = tuple[str, str]  # (label, callback data)
Buttons = list[list[Button]]
Progress = Callable[[int, int], None]


class TelegramPort(Protocol):
    async def download_video(self, chat_id: int, message_id: int, dest: Path,
                             progress: Progress) -> Path:
        """Download the video in the message to dest. Raises FileNotFoundError if
        the message or its video no longer exists."""

    async def send_video(self, chat_id: int, path: Path, caption: str, duration: float,
                         width: int, height: int, thumb: Path | None, as_document: bool,
                         progress: Progress) -> None: ...

    async def send_text(self, chat_id: int, text: str, buttons: Buttons | None = None) -> int:
        """Send a message and return its ID."""

    async def edit_text(self, chat_id: int, msg_id: int, text: str,
                        buttons: Buttons | None = None) -> None:
        """Edit a message; "message not modified" is ignored."""
