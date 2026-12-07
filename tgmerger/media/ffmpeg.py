"""ffmpeg operations: prepare parts, join them, cut pieces, grab a thumbnail.

Prepared parts are MPEG-TS. TS repeats the H.264 parameter sets in-band, so a
part re-encoded by us can be joined with parts copied from the channel (whose
encoder settings differ) without corrupting playback after the join.
"""

from __future__ import annotations

import asyncio
from collections import deque
from pathlib import Path

from tgmerger.media.probe import ProbeResult, VideoFingerprint

_X264_PROFILES = {"high": "high", "main": "main", "baseline": "baseline",
                  "constrained baseline": "baseline"}


class FfmpegError(Exception):
    def __init__(self, message: str, stderr_tail: str = ""):
        super().__init__(message)
        self.stderr_tail = stderr_tail


class JobCancelled(Exception):
    pass


async def _read_stderr(stream: asyncio.StreamReader, tail: deque[str]) -> None:
    """Drain stream to EOF, keeping its last lines in tail.

    Reads raw chunks, not lines: ffmpeg ends progress updates with '\\r', so a long
    encode writes far more than readline()'s 64 KiB limit without a '\\n'. A
    readline-based reader dies there, the pipe fills, ffmpeg blocks writing to it,
    and proc.wait() never returns.
    """
    pending = b""
    while chunk := await stream.read(65536):
        *lines, pending = (pending + chunk).replace(b"\r", b"\n").split(b"\n")
        tail.extend(s for s in (ln.decode(errors="replace").rstrip() for ln in lines) if s)
    if pending.strip():
        tail.append(pending.decode(errors="replace").rstrip())


async def run_ffmpeg(args: list[str], cancel: asyncio.Event | None = None) -> None:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-nostdin", "-y", *args,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    tail: deque[str] = deque(maxlen=20)
    assert proc.stderr is not None
    reader = asyncio.create_task(_read_stderr(proc.stderr, tail))
    waiter = asyncio.create_task(proc.wait())
    cancel_wait = asyncio.create_task(cancel.wait()) if cancel else None
    try:
        pending = {waiter} | ({cancel_wait} if cancel_wait else set())
        done, _ = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        if waiter not in done:
            proc.kill()
            await proc.wait()
            raise JobCancelled()
    except asyncio.CancelledError:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise
    finally:
        if cancel_wait:
            cancel_wait.cancel()
        await reader
    if proc.returncode != 0:
        text = "\n".join(tail)
        raise FfmpegError(f"ffmpeg exited with code {proc.returncode}", text)


async def prepare_part(src: ProbeResult, dst: Path, target: VideoFingerprint,
                       reencode_video: bool, cancel: asyncio.Event | None = None) -> Path:
    """Write src as MPEG-TS with normalized audio (AAC 48 kHz stereo; silence if
    it has none) and video either copied or re-encoded to match target."""
    args = ["-i", str(src.path)]
    if src.has_audio:
        # Pad short audio with silence and stop at the video's end, so every part's
        # audio is exactly as long as its video and joins don't drift.
        args += ["-map", "0:v:0", "-map", "0:a:0",
                 "-af", "aresample=async=1:first_pts=0,apad", "-shortest"]
    else:
        args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                 "-map", "0:v:0", "-map", "1:a:0", "-shortest"]
    if reencode_video:
        w, h = target.width, target.height
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
              f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1")
        profile = _X264_PROFILES.get(target.profile.lower(), "high")
        args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                 "-profile:v", profile, "-pix_fmt", target.pix_fmt or "yuv420p",
                 "-r", target.r_frame_rate, "-vf", vf]
    else:
        args += ["-c:v", "copy"]
    args += ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
             "-avoid_negative_ts", "make_zero", "-f", "mpegts", str(dst)]
    await run_ffmpeg(args, cancel)
    return dst


def _concat_line(path: Path) -> str:
    escaped = str(path.resolve()).replace("'", "'\\''")
    return f"file '{escaped}'\n"


async def concat(parts: list[Path], dst: Path, cancel: asyncio.Event | None = None) -> Path:
    list_file = dst.with_name(dst.stem + "_list.txt")
    list_file.write_text("".join(_concat_line(p) for p in parts), encoding="utf-8")
    try:
        await run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(list_file),
                          "-c", "copy", "-bsf:a", "aac_adtstoasc",
                          "-movflags", "+faststart", str(dst)], cancel)
    finally:
        list_file.unlink(missing_ok=True)
    return dst


async def cut(src: Path, dst: Path, start: float, end: float,
              cancel: asyncio.Event | None = None) -> Path:
    await run_ffmpeg(["-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", str(src),
                      "-map", "0", "-c", "copy", "-avoid_negative_ts", "make_zero",
                      "-movflags", "+faststart", str(dst)], cancel)
    return dst


async def thumbnail(src: Path, dst: Path, at: float) -> Path:
    await run_ffmpeg(["-ss", f"{at:.3f}", "-i", str(src), "-frames:v", "1",
                      "-vf", "scale=320:320:force_original_aspect_ratio=decrease", str(dst)])
    return dst
