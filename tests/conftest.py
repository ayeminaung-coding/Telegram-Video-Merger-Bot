import pytest

from tgmerger.db import Database, VideoRow


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "bot.db")
    yield d
    d.close()


def make_video(user_id=1, message_id=1, document_id=None, chat_id=None, size=1000,
               duration=60.0, fwd_channel_id=None, fwd_post_id=None, caption="Ep"):
    return VideoRow(
        user_id=user_id,
        chat_id=chat_id if chat_id is not None else user_id,
        message_id=message_id,
        document_id=document_id if document_id is not None else message_id * 100 + user_id,
        file_size=size,
        duration=duration,
        fwd_channel_id=fwd_channel_id,
        fwd_post_id=fwd_post_id,
        caption_first_line=caption,
    )


import shutil
import subprocess

requires_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg not installed",
)


def make_clip(tmp_path, name, w=320, h=240, seconds=2.0, fps=30, audio=True, codec="libx264",
              gop=None):
    """Generate a small test clip with ffmpeg's built-in test sources."""
    out = tmp_path / name
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc=size={w}x{h}:rate={fps}"]
    if audio:
        args += ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100"]
    args += ["-t", str(seconds), "-c:v", codec, "-pix_fmt", "yuv420p"]
    if codec == "libx264":
        args += ["-profile:v", "high", "-preset", "ultrafast"]
    if codec == "libx265":
        args += ["-x265-params", "log-level=error"]
    if gop:
        args += ["-g", str(gop)]
    if audio:
        args += ["-c:a", "aac"]
    args.append(str(out))
    subprocess.run(args, check=True)
    return out
