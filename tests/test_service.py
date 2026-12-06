from tests.conftest import FakePort


async def test_fake_port_records(tmp_path):
    src = tmp_path / "clip.mp4"
    src.write_bytes(b"data")
    port = FakePort(clips={(1, 10): src})
    seen = []
    out = await port.download_video(1, 10, tmp_path / "d.mp4", lambda a, b: seen.append((a, b)))
    assert out.read_bytes() == b"data"
    assert seen[-1] == (4, 4)
    mid = await port.send_text(1, "hi", [[("A", "a:1")]])
    await port.edit_text(1, mid, "edited")
    assert port.texts[-1] == (1, mid, "edited", None)
    assert ("send_text", 1, "hi") in [c[:3] for c in port.calls]
