"""Part order: send order by default, with a check against the channel's order."""

from __future__ import annotations

from typing import Sequence

from tgmerger.db import VideoRow


def needs_order_prompt(videos: Sequence[VideoRow]) -> bool:
    """True when every part is a forward from one channel and the channel post
    IDs don't go up in the given order."""
    if len(videos) < 2:
        return False
    if any(v.fwd_channel_id is None or v.fwd_post_id is None for v in videos):
        return False
    if len({v.fwd_channel_id for v in videos}) != 1:
        return False
    posts = [v.fwd_post_id for v in videos]
    return any(b <= a for a, b in zip(posts, posts[1:]))


def order_videos(videos: Sequence[VideoRow], mode: str) -> list[VideoRow]:
    by_sent = sorted(videos, key=lambda v: v.message_id)
    if mode == "channel_order":
        return sorted(by_sent, key=lambda v: (v.fwd_post_id is None, v.fwd_post_id or 0))
    return by_sent
