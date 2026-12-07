import asyncio
import subprocess
import time

import pytest

from tests.conftest import make_clip, requires_ffmpeg
from tgmerger.media.ffmpeg import JobCancelled, concat, cut, prepare_part, run_ffmpeg, thumbnail
from tgmerger.media.plan import choose_target
from tgmerger.media.probe import probe

pytestmark = [pytest.mark.ffmpeg, requires_ffmpeg]


async def _audio_props(path):
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
        "stream=codec_name,sample_rate,channels", "-of", "csv=p=0", str(path),
        stdout=asyncio.subprocess.PIPE)
    out, _ = await proc.communicate()
    return out.decode().strip().splitlines()[0]


async def test_prepare_part_copy_keeps_video(tmp_path):
    src = await probe(make_clip(tmp_path, "a.mp4"))
    target = choose_target([src], "fast").fingerprint
    out = await prepare_part(src, tmp_path / "p.mp4", target, reencode_video=False)
    res = await probe(out)
    assert res.video.codec == "h264"
    assert (res.video.width, res.video.height) == (320, 240)
    assert await _audio_props(out) == "aac,48000,2"


async def test_prepare_part_adds_silence_when_no_audio(tmp_path):
    src = await probe(make_clip(tmp_path, "a.mp4", audio=False))
    target = choose_target([src], "fast").fingerprint
    out = await prepare_part(src, tmp_path / "p.mp4", target, reencode_video=False)
    res = await probe(out)
    assert res.has_audio
    assert res.duration == pytest.approx(src.duration, abs=0.2)


async def test_prepare_part_pads_to_target(tmp_path):
    land = await probe(make_clip(tmp_path, "land.mp4", w=1280, h=720, seconds=1))
    port = await probe(make_clip(tmp_path, "port.mp4", w=720, h=1280, seconds=1))
    target = land.video
    out = await prepare_part(port, tmp_path / "p.mp4", target, reencode_video=True)
    res = await probe(out)
    assert (res.video.width, res.video.height) == (1280, 720)
    assert res.video.sar == "1:1"


async def test_concat_three_parts(tmp_path):
    srcs = [await probe(make_clip(tmp_path, f"c{i}.mp4")) for i in range(3)]
    target = choose_target(srcs, "fast").fingerprint
    parts = [await prepare_part(s, tmp_path / f"p{i}.mp4", target, False)
             for i, s in enumerate(srcs)]
    out = await concat(parts, tmp_path / "out's.mp4")
    res = await probe(out)
    assert res.duration == pytest.approx(6.0, abs=0.3)
    head = out.read_bytes()[:65536]
    assert b"moov" in head and head.index(b"moov") < (head.index(b"mdat") if b"mdat" in head else 10**9)


async def _decode_errors(path):
    """Decoder errors only. The null muxer's 'non monotonically increasing dts'
    note is excluded: it rounds timestamps to the frame rate and flags joins whose
    real (90 kHz) timestamps are distinct and increasing."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-",
        stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    lines = [ln for ln in err.decode().splitlines()
             if ln.strip() and "non monotonically increasing dts" not in ln]
    return "\n".join(lines)


async def _frame_count(path):
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-count_frames", "-select_streams", "v",
        "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path),
        stdout=asyncio.subprocess.PIPE)
    out, _ = await proc.communicate()
    return int(out.decode().strip())


async def test_concat_mixed_encoders_decodes_cleanly(tmp_path):
    a = await probe(make_clip(tmp_path, "a.mp4", w=640, h=360))
    b = await probe(make_clip(tmp_path, "b.mp4", w=640, h=360))
    odd = await probe(make_clip(tmp_path, "odd.mp4", w=360, h=640, codec="libx265"))
    srcs = [a, odd, b]
    target = choose_target(srcs, "fast")
    from tgmerger.media.plan import parts_to_reencode
    flags = parts_to_reencode(srcs, target)
    assert flags == [False, True, False]
    parts = [await prepare_part(s, tmp_path / f"p{i}.ts", target.fingerprint, f)
             for i, (s, f) in enumerate(zip(srcs, flags))]
    out = await concat(parts, tmp_path / "out.mp4")
    assert (await probe(out)).duration == pytest.approx(6.0, abs=0.3)
    assert await _decode_errors(out) == ""
    assert await _frame_count(out) == 180


async def test_cut_and_thumbnail(tmp_path):
    src = make_clip(tmp_path, "a.mp4", seconds=4)
    piece = await cut(src, tmp_path / "piece.mp4", 0, 2)
    assert (await probe(piece)).duration == pytest.approx(2.0, abs=0.5)
    th = await thumbnail(src, tmp_path / "t.jpg", 1.0)
    assert th.exists() and th.stat().st_size > 0


async def test_cancel_kills(tmp_path):
    cancel = asyncio.Event()
    args = ["-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=30", "-t", "600",
            "-c:v", "libx264", "-preset", "veryslow", str(tmp_path / "long.mp4")]
    task = asyncio.create_task(run_ffmpeg(args, cancel))
    await asyncio.sleep(0.3)
    started = time.monotonic()
    cancel.set()
    with pytest.raises(JobCancelled):
        await asyncio.wait_for(task, 5)
    assert time.monotonic() - started < 3


async def _stream_duration(path, sel):
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-select_streams", sel, "-show_entries", "packet=pts_time,duration_time",
        "-of", "csv=p=0", str(path), stdout=asyncio.subprocess.PIPE)
    out, _ = await proc.communicate()
    rows = [r.split(",") for r in out.decode().split() if r.count(",") >= 1]
    total = sum(float(d) for _, d, *rest in rows if d not in ("", "N/A"))
    return total


async def test_prepare_part_pads_short_audio_to_video_length(tmp_path):
    src_path = tmp_path / "short_audio.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30",
                    "-f", "lavfi", "-i", "sine=sample_rate=44100", "-t", "3",
                    "-filter_complex", "[1:a]atrim=0:2.6[a]", "-map", "0:v", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(src_path)],
                   check=True)
    src = await probe(src_path)
    target = choose_target([src], "fast").fingerprint
    out = await prepare_part(src, tmp_path / "p.ts", target, reencode_video=False)
    audio = await _stream_duration(out, "a:0")
    video = await _stream_duration(out, "v:0")
    assert audio == pytest.approx(video, abs=0.1)


async def test_thumbnail_fits_320_box_for_portrait(tmp_path):
    src = make_clip(tmp_path, "port.mp4", w=720, h=1280, seconds=1)
    th = await thumbnail(src, tmp_path / "t.jpg", 0.5)
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0",
        str(th), stdout=asyncio.subprocess.PIPE)
    out, _ = await proc.communicate()
    w, h = map(int, out.decode().strip().split(","))
    assert w <= 320 and h <= 320 and h == 320


async def test_stderr_reader_survives_long_progress_without_newlines():
    """ffmpeg ends progress updates with '\\r', not '\\n'. A long re-encode writes far
    more than asyncio's 64 KiB line limit between newlines; the reader must keep
    draining (or ffmpeg blocks on a full pipe and the job hangs forever)."""
    from collections import deque

    from tgmerger.media.ffmpeg import _read_stderr

    stream = asyncio.StreamReader()
    progress = b"frame=  100 fps=110 q=26.0 size=  1234KiB time=00:00:04.00 speed=3.7x    \r"
    stream.feed_data(progress * 3000)  # ~230 KiB, no '\n'
    stream.feed_data(b"[aac @ 0x1] real error here\n")
    stream.feed_eof()
    tail: deque[str] = deque(maxlen=20)
    await asyncio.wait_for(_read_stderr(stream, tail), timeout=5)
    assert stream.at_eof()
    assert tail[-1] == "[aac @ 0x1] real error here"
