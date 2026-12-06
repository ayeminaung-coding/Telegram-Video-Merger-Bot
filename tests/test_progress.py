from tgmerger.progress import Throttle, human_duration, human_size


def test_throttle():
    now = [100.0]
    th = Throttle(5.0, clock=lambda: now[0])
    assert th.ready()
    now[0] = 104.9
    assert not th.ready()
    now[0] = 105.0
    assert th.ready()


def test_human_size():
    assert human_size(1_288_490_189) == "1.2 GB"
    assert human_size(310 * 1024 * 1024) == "310 MB"
    assert human_size(512) == "512 B"


def test_human_duration():
    assert human_duration(11520) == "3h 12m"
    assert human_duration(330) == "5m 30s"
    assert human_duration(42) == "42s"
