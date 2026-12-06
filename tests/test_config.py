from pathlib import Path

import pytest

from tgmerger.config import ConfigError, check_binaries, load_config

BASE = {"API_ID": "1", "API_HASH": "h", "BOT_TOKEN": "t", "ADMIN_ID": "9"}


def test_minimal_env_uses_defaults():
    cfg = load_config(BASE)
    assert cfg.api_id == 1 and cfg.admin_id == 9
    assert cfg.max_parts == 200
    assert cfg.max_upload_mb == 1950
    assert cfg.max_job_mb == 4000
    assert cfg.max_queue == 10
    assert cfg.max_concurrent_jobs == 1
    assert cfg.merge_mode == "fast"
    assert cfg.send_as == "video"
    assert cfg.language == "en"
    assert cfg.allow_everyone is False
    assert cfg.offline_warn_hours == 6
    assert cfg.download_dir == Path("./downloads")
    assert cfg.data_dir == Path("./data")
    assert cfg.allowed_user_ids == frozenset()


def test_allowed_ids_parsed():
    cfg = load_config({**BASE, "ALLOWED_USER_IDS": " 1, 2 ,3"})
    assert cfg.allowed_user_ids == frozenset({1, 2, 3})
    assert load_config({**BASE, "ALLOWED_USER_IDS": ""}).allowed_user_ids == frozenset()


def test_allow_everyone_true():
    assert load_config({**BASE, "ALLOW_EVERYONE": "true"}).allow_everyone is True


def test_missing_required_lists_all():
    with pytest.raises(ConfigError) as e:
        load_config({})
    msg = str(e.value)
    for key in ("API_ID", "API_HASH", "BOT_TOKEN", "ADMIN_ID"):
        assert key in msg


@pytest.mark.parametrize("key,value", [("LANGUAGE", "fr"), ("MERGE_MODE", "x"), ("SEND_AS", "x")])
def test_invalid_enums(key, value):
    with pytest.raises(ConfigError) as e:
        load_config({**BASE, key: value})
    assert key in str(e.value)


def test_non_integer_reported():
    with pytest.raises(ConfigError) as e:
        load_config({**BASE, "MAX_PARTS": "lots"})
    assert "MAX_PARTS" in str(e.value)


def test_check_binaries():
    assert check_binaries(lambda n: None if n == "ffprobe" else "/x") == ["ffprobe"]
    assert check_binaries(lambda n: "/x") == []


def test_env_example_has_no_inline_comments():
    # Docker Compose reads "KEY=   # note" as the value "# note"; keep notes on their own line.
    from pathlib import Path

    example = Path(__file__).parent.parent / ".env.example"
    for line in example.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            assert "#" not in line, line
