"""Who may use the bot."""

from __future__ import annotations

from tgmerger.config import Config


def is_admin(user_id: int, cfg: Config) -> bool:
    return user_id == cfg.admin_id


def is_allowed(user_id: int, cfg: Config, db_allowed: set[int]) -> bool:
    return (
        is_admin(user_id, cfg)
        or cfg.allow_everyone
        or user_id in cfg.allowed_user_ids
        or user_id in db_allowed
    )
