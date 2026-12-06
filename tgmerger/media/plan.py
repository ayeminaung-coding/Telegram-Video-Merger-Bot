"""Decide the merged video's format and which parts must be re-encoded."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Sequence

from tgmerger.media.probe import ProbeResult, VideoFingerprint


@dataclass(frozen=True)
class Target:
    fingerprint: VideoFingerprint
    reencode_all: bool


def _most_common(items: list):
    """Most common item; ties go to the item seen first."""
    counts = Counter(items)
    best = max(counts.values())
    return next(i for i in items if counts[i] == best)


def choose_target(results: Sequence[ProbeResult], merge_mode: str) -> Target:
    fp = _most_common([r.video for r in results])
    if fp.codec == "h264":
        return Target(fp, reencode_all=(merge_mode == "safe"))
    w, h = _most_common([(r.video.width, r.video.height) for r in results])
    fps = _most_common([r.video.r_frame_rate for r in results])
    synth = VideoFingerprint("h264", "High", "4.1", w, h, "1:1", "yuv420p", fps, fps, "1/15360")
    return Target(synth, reencode_all=True)


def parts_to_reencode(results: Sequence[ProbeResult], target: Target) -> list[bool]:
    if target.reencode_all:
        return [True] * len(results)
    return [r.video != target.fingerprint for r in results]
