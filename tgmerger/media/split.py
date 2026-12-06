"""Split a merged video into pieces under Telegram's upload limit."""

from __future__ import annotations

import asyncio
import itertools
import math
from pathlib import Path

from tgmerger.media.ffmpeg import cut

FILL = 0.95  # aim each piece at 95 % of the limit


class SplitError(Exception):
    pass


def plan_split(size: int, duration: float, limit: int) -> list[tuple[float, float]]:
    """Equal time ranges covering [0, duration], enough of them that each is
    expected to stay under limit."""
    if size <= limit:
        return [(0, duration)]
    k = math.ceil(size / (FILL * limit))
    step = duration / k
    edges = [i * step for i in range(k)] + [duration]
    return list(zip(edges[:-1], edges[1:]))


async def split_to_limit(src: Path, duration: float, limit: int, out_dir: Path,
                         cancel: asyncio.Event | None = None,
                         max_rounds: int = 3) -> list[Path]:
    """Cut src into pieces no larger than limit, in playback order. Pieces that
    come out too big (keyframe placement, uneven bitrate) are cut again."""
    if src.stat().st_size <= limit:
        return [src]
    counter = itertools.count(1)

    async def pieces_for(start: float, end: float, size: int, round_: int) -> list[Path]:
        if round_ > max_rounds:
            raise SplitError(f"could not get pieces under {limit} bytes")
        result: list[Path] = []
        for a, b in plan_split(size, end - start, limit):
            dst = out_dir / f"piece_{next(counter):03d}.mp4"
            await cut(src, dst, start + a, start + b, cancel)
            piece_size = dst.stat().st_size
            if piece_size <= limit:
                result.append(dst)
                continue
            dst.unlink(missing_ok=True)
            # Force at least two sub-pieces so a stubborn piece always shrinks.
            result += await pieces_for(start + a, start + b, max(piece_size, limit + 1),
                                       round_ + 1)
        return result

    return await pieces_for(0.0, duration, src.stat().st_size, 1)
