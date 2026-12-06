"""Read video properties with ffprobe."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class VideoFingerprint:
    """Everything that must match for two parts' video streams to be joined
    without re-encoding."""

    codec: str
    profile: str
    level: str
    width: int
    height: int
    sar: str
    pix_fmt: str
    r_frame_rate: str
    avg_frame_rate: str
    time_base: str


@dataclass(frozen=True)
class ProbeResult:
    path: Path
    duration: float
    size: int
    video: VideoFingerprint
    has_audio: bool


def parse_ffprobe(data: dict, path: Path, size: int) -> ProbeResult:
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise ValueError(f"no video stream in {path.name}")
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    sar = video.get("sample_aspect_ratio") or "1:1"
    if sar in ("0:1", "N/A"):
        sar = "1:1"
    fp = VideoFingerprint(
        codec=str(video.get("codec_name", "")),
        profile=str(video.get("profile", "")),
        level=str(video.get("level", "")),
        width=int(video.get("width", 0)),
        height=int(video.get("height", 0)),
        sar=sar,
        pix_fmt=str(video.get("pix_fmt", "")),
        r_frame_rate=str(video.get("r_frame_rate", "")),
        avg_frame_rate=str(video.get("avg_frame_rate", "")),
        time_base=str(video.get("time_base", "")),
    )
    duration_raw = data.get("format", {}).get("duration") or video.get("duration") or 0
    return ProbeResult(path=path, duration=float(duration_raw), size=size, video=fp,
                       has_audio=has_audio)


async def probe(path: Path) -> ProbeResult:
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise ValueError(f"ffprobe could not read {path.name}: {err.decode(errors='replace')[-300:]}")
    return parse_ffprobe(json.loads(out), path, path.stat().st_size)
