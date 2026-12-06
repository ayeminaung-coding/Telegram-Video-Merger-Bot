from tgmerger.heartbeat import should_warn_offline

NOW = 1_000_000.0


def test_first_run_no_warning():
    assert not should_warn_offline(None, NOW, 6)


def test_long_gap_warns():
    assert should_warn_offline(NOW - 7 * 3600, NOW, 6)


def test_short_gap_no_warning():
    assert not should_warn_offline(NOW - 3600, NOW, 6)
