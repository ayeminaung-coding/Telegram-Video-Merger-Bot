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


class FakePort:
    """Records every call; download_video copies a configured local clip."""

    def __init__(self, clips=None, fail_download=None):
        self.clips = dict(clips or {})  # (chat_id, message_id) -> Path
        self.fail_download = fail_download  # exception to raise, or None
        self.calls = []
        self.texts = []  # (chat_id, msg_id, text, buttons) for send and edit
        self.videos = []  # dicts of send_video arguments
        self.downloads = []  # (chat_id, message_id)
        self._next_id = 1000
        self.on_download = None  # optional async hook(chat_id, message_id)

    async def download_video(self, chat_id, message_id, dest, progress):
        self.calls.append(("download_video", chat_id, message_id))
        self.downloads.append((chat_id, message_id))
        if self.on_download:
            await self.on_download(chat_id, message_id)
        if self.fail_download:
            raise self.fail_download
        src = self.clips.get((chat_id, message_id))
        if src is None:
            raise FileNotFoundError(f"message {message_id} not found")
        data = src.read_bytes()
        dest.write_bytes(data)
        progress(len(data), len(data))
        return dest

    async def send_video(self, chat_id, path, caption, duration, width, height, thumb,
                         as_document, progress):
        self.calls.append(("send_video", chat_id, caption))
        self.videos.append(dict(chat_id=chat_id, path=path, size=path.stat().st_size,
                                caption=caption, duration=duration, width=width,
                                height=height, thumb=thumb, as_document=as_document))
        progress(1, 1)

    async def send_text(self, chat_id, text, buttons=None):
        self._next_id += 1
        self.calls.append(("send_text", chat_id, text, buttons))
        self.texts.append((chat_id, self._next_id, text, buttons))
        return self._next_id

    async def edit_text(self, chat_id, msg_id, text, buttons=None):
        self.calls.append(("edit_text", chat_id, text, buttons))
        self.texts.append((chat_id, msg_id, text, buttons))


@pytest.fixture
def fake_port():
    return FakePort()
