from tgmerger.access import is_admin, is_allowed
from tgmerger.config import load_config

BASE = {"API_ID": "1", "API_HASH": "h", "BOT_TOKEN": "t", "ADMIN_ID": "9"}


def test_admin_allowed_with_empty_allowlist():
    cfg = load_config(BASE)
    assert is_admin(9, cfg) and is_allowed(9, cfg, set())


def test_stranger_refused():
    assert not is_allowed(5, load_config(BASE), set())


def test_config_allowlist():
    assert is_allowed(5, load_config({**BASE, "ALLOWED_USER_IDS": "5"}), set())


def test_allow_everyone():
    assert is_allowed(5, load_config({**BASE, "ALLOW_EVERYONE": "true"}), set())


def test_db_allowed():
    cfg = load_config(BASE)
    assert is_allowed(5, cfg, {5}) and not is_admin(5, cfg)
