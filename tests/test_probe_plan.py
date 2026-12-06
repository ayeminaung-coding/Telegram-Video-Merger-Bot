import json
from dataclasses import replace
from pathlib import Path

import pytest

from tgmerger.media.plan import Target, choose_target, parts_to_reencode
from tgmerger.media.probe import ProbeResult, VideoFingerprint, parse_ffprobe

FIX = Path(__file__).parent / "fixtures"


def load(name):
    data = json.loads((FIX / f"{name}.json").read_text())
    return parse_ffprobe(data, Path(f"/x/{name}.mp4"), 1000)


def test_parse_h264():
    r = load("ffprobe_h264_720p")
    v = r.video
    assert (v.codec, v.profile, v.level) == ("h264", "High", "31")
    assert (v.width, v.height, v.sar, v.pix_fmt) == (1280, 720, "1:1", "yuv420p")
    assert (v.r_frame_rate, v.avg_frame_rate, v.time_base) == ("30/1", "30/1", "1/15360")
    assert r.duration == pytest.approx(2.0)
    assert r.size == 1000
    assert r.has_audio is True


def test_parse_no_audio():
    r = load("ffprobe_hevc_noaudio")
    assert r.has_audio is False and r.video.codec == "hevc"
    assert (r.video.width, r.video.height) == (720, 1280)


def test_parse_missing_optional_fields():
    data = {"streams": [{"codec_type": "video", "codec_name": "h264", "width": 10, "height": 20,
                         "pix_fmt": "yuv420p", "r_frame_rate": "25/1", "avg_frame_rate": "25/1",
                         "time_base": "1/12800"}],
            "format": {"duration": "3.5"}}
    r = parse_ffprobe(data, Path("/x"), 5)
    assert r.video.sar == "1:1" and r.video.level == "" and r.video.profile == ""
    assert r.duration == 3.5


def test_parse_no_video_raises():
    with pytest.raises(ValueError):
        parse_ffprobe({"streams": [{"codec_type": "audio"}], "format": {}}, Path("/x"), 1)


def _with(r: ProbeResult, **video) -> ProbeResult:
    return replace(r, video=replace(r.video, **video))


def test_choose_target_majority():
    a = load("ffprobe_h264_720p")
    odd = _with(a, width=640, height=360)
    parts = [a, a, a, odd]
    target = choose_target(parts, "fast")
    assert target == Target(a.video, False)
    assert parts_to_reencode(parts, target) == [False, False, False, True]


def test_choose_target_majority_resolution():
    hevc = load("ffprobe_hevc_noaudio")
    h264 = load("ffprobe_h264_720p")
    target = choose_target([hevc, hevc, h264], "fast")
    fp = target.fingerprint
    assert (fp.codec, fp.width, fp.height, fp.pix_fmt) == ("h264", 720, 1280, "yuv420p")
    assert fp.sar == "1:1"
    assert target.reencode_all is True
    assert parts_to_reencode([hevc, hevc, h264], target) == [True, True, True]


def test_tie_prefers_earliest():
    a = load("ffprobe_h264_720p")
    b = _with(a, width=640, height=360)
    assert choose_target([b, a], "fast").fingerprint == b.video


def test_safe_mode_reencodes_all():
    a = load("ffprobe_h264_720p")
    target = choose_target([a, a], "safe")
    assert target.reencode_all is True
    assert parts_to_reencode([a, a], target) == [True, True]
