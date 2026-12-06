import pytest

from tgmerger.media import split as split_mod
from tgmerger.media.split import SplitError, plan_split, split_to_limit


def test_no_split_under_limit():
    assert plan_split(100, 60, 200) == [(0, 60)]


def test_split_counts():
    ranges = plan_split(4000, 100, 1950)
    assert len(ranges) == 3
    assert ranges[0][0] == 0 and ranges[-1][1] == 100
    for (_, end), (start, _) in zip(ranges, ranges[1:]):
        assert end == start


def _fake_cut(sizes_by_span):
    """cut() stand-in: writes a file whose size depends on the span's length."""
    calls = []

    async def fake(src, dst, start, end, cancel=None):
        calls.append((start, end))
        dst.write_bytes(b"x" * sizes_by_span(end - start))
        return dst

    return fake, calls


async def test_no_cut_when_small(tmp_path, monkeypatch):
    src = tmp_path / "m.mp4"
    src.write_bytes(b"x" * 50)
    fake, calls = _fake_cut(lambda span: 0)
    monkeypatch.setattr(split_mod, "cut", fake)
    assert await split_to_limit(src, 10.0, 100, tmp_path) == [src]
    assert calls == []


async def test_recut_oversized_piece(tmp_path, monkeypatch):
    src = tmp_path / "m.mp4"
    src.write_bytes(b"x" * 190)  # limit 100 -> plan 2 pieces of 50 s
    # Bitrate is uneven: the first 50 s piece comes out at 120 bytes.
    first = [True]

    def size(span):
        if span == pytest.approx(50.0) and first[0]:
            first[0] = False
            return 120
        return int(span * 1.5)

    fake, calls = _fake_cut(size)
    monkeypatch.setattr(split_mod, "cut", fake)
    pieces = await split_to_limit(src, 100.0, 100, tmp_path)
    assert len(pieces) == 3
    assert all(p.stat().st_size <= 100 for p in pieces)
    assert [p.exists() for p in pieces] == [True, True, True]
    # Playback order: the re-cut first piece's halves come before the second piece.
    starts = [c for c in calls if c[1] - c[0] < 50]
    assert starts[0][0] == 0


async def test_gives_up(tmp_path, monkeypatch):
    src = tmp_path / "m.mp4"
    src.write_bytes(b"x" * 500)
    fake, _ = _fake_cut(lambda span: 1000)
    monkeypatch.setattr(split_mod, "cut", fake)
    with pytest.raises(SplitError):
        await split_to_limit(src, 100.0, 100, tmp_path)


@pytest.mark.ffmpeg
async def test_real_split_under_limit(tmp_path):
    from tests.conftest import make_clip, requires_ffmpeg  # noqa: F401
    from tgmerger.media.probe import probe
    src = make_clip(tmp_path, "m.mp4", w=640, h=360, seconds=6, gop=15)
    size = src.stat().st_size
    limit = int(size * 0.6)
    out = tmp_path / "out"
    out.mkdir()
    pieces = await split_to_limit(src, 6.0, limit, out)
    assert len(pieces) >= 2
    assert all(p.stat().st_size <= limit for p in pieces)
    total = sum([(await probe(p)).duration for p in pieces])
    assert total == pytest.approx(6.0, abs=0.5)
