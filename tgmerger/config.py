"""Load and validate bot settings from environment variables."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

REQUIRED = ("API_ID", "API_HASH", "BOT_TOKEN", "ADMIN_ID")
LANGUAGES = ("en", "my")
MERGE_MODES = ("fast", "safe")
SEND_AS = ("video", "document")


class ConfigError(Exception):
    """Raised with every configuration problem, one per line."""


@dataclass(frozen=True)
class Config:
    api_id: int
    api_hash: str
    bot_token: str
    admin_id: int
    allowed_user_ids: frozenset[int]
    allow_everyone: bool
    language: str
    download_dir: Path
    data_dir: Path
    max_parts: int
    max_concurrent_jobs: int
    max_upload_mb: int
    send_as: str
    max_job_mb: int
    max_queue: int
    merge_mode: str
    offline_warn_hours: float


def load_config(env: Mapping[str, str]) -> Config:
    problems: list[str] = []

    def get(key: str, default: str = "") -> str:
        return (env.get(key) or default).strip()

    for key in REQUIRED:
        if not get(key):
            problems.append(f"{key} is required")

    def as_int(key: str, default: str) -> int:
        raw = get(key, default)
        try:
            value = int(raw)
        except ValueError:
            problems.append(f"{key} must be a whole number (got {raw!r})")
            return 0
        if value < 0:
            problems.append(f"{key} must not be negative")
        return value

    def as_float(key: str, default: str) -> float:
        raw = get(key, default)
        try:
            return float(raw)
        except ValueError:
            problems.append(f"{key} must be a number (got {raw!r})")
            return 0.0

    def choice(key: str, default: str, allowed: tuple[str, ...]) -> str:
        value = get(key, default).lower()
        if value not in allowed:
            problems.append(f"{key} must be one of {', '.join(allowed)} (got {value!r})")
        return value

    allowed_ids: set[int] = set()
    for part in get("ALLOWED_USER_IDS").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            allowed_ids.add(int(part))
        except ValueError:
            problems.append(f"ALLOWED_USER_IDS has a value that is not a user ID: {part!r}")

    api_id = as_int("API_ID", "0") if get("API_ID") else 0
    admin_id = as_int("ADMIN_ID", "0") if get("ADMIN_ID") else 0
    cfg_values = dict(
        api_id=api_id,
        api_hash=get("API_HASH"),
        bot_token=get("BOT_TOKEN"),
        admin_id=admin_id,
        allowed_user_ids=frozenset(allowed_ids),
        allow_everyone=get("ALLOW_EVERYONE", "false").lower() in ("1", "true", "yes", "on"),
        language=choice("LANGUAGE", "en", LANGUAGES),
        download_dir=Path(get("DOWNLOAD_DIR", "./downloads")),
        data_dir=Path(get("DATA_DIR", "./data")),
        max_parts=as_int("MAX_PARTS", "200"),
        max_concurrent_jobs=as_int("MAX_CONCURRENT_JOBS", "1"),
        max_upload_mb=as_int("MAX_UPLOAD_MB", "1950"),
        send_as=choice("SEND_AS", "video", SEND_AS),
        max_job_mb=as_int("MAX_JOB_MB", "4000"),
        max_queue=as_int("MAX_QUEUE", "10"),
        merge_mode=choice("MERGE_MODE", "fast", MERGE_MODES),
        offline_warn_hours=as_float("OFFLINE_WARN_HOURS", "6"),
    )
    if cfg_values["max_concurrent_jobs"] == 0 and "MAX_CONCURRENT_JOBS" in env:
        problems.append("MAX_CONCURRENT_JOBS must be at least 1")
    if problems:
        raise ConfigError("\n".join(problems))
    return Config(**cfg_values)


def check_binaries(which: Callable[[str], str | None] = shutil.which) -> list[str]:
    """Return the names of required programs that are not installed."""
    return [name for name in ("ffmpeg", "ffprobe") if which(name) is None]
