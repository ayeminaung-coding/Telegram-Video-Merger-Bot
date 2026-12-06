from types import SimpleNamespace

from telethon.tl.types import MessageFwdHeader, PeerChannel, PeerUser

from tgmerger.bot import incoming_video, is_video_message, to_telethon_buttons


def msg(mime="video/mp4", video=True, gif=False, fwd=None, text="Ep 41 title\nline 2",
        size=12345, duration=330.5, doc_id=777):
    doc = SimpleNamespace(id=doc_id, size=size)
    return SimpleNamespace(
        id=55, chat_id=1, sender_id=1, message=text, fwd_from=fwd, gif=gif,
        video=doc if video else None, document=doc,
        file=SimpleNamespace(mime_type=mime, size=size, duration=duration),
    )


def test_is_video_message():
    assert is_video_message(msg())
    assert is_video_message(msg(video=False, mime="video/x-matroska"))
    assert not is_video_message(msg(video=False, mime="application/pdf"))
    assert not is_video_message(msg(gif=True))
    m = msg(video=False)
    m.document = None
    assert not is_video_message(m)


def test_incoming_video_from_channel_forward():
    fwd = MessageFwdHeader(date=None, from_id=PeerChannel(channel_id=4242), channel_post=41)
    v = incoming_video(msg(fwd=fwd))
    assert (v.user_id, v.chat_id, v.message_id) == (1, 1, 55)
    assert (v.document_id, v.file_size, v.duration) == (777, 12345, 330.5)
    assert (v.fwd_channel_id, v.fwd_post_id) == (4242, 41)
    assert v.caption_first_line == "Ep 41 title"


def test_incoming_video_not_forwarded_or_from_user():
    assert incoming_video(msg()).fwd_channel_id is None
    fwd = MessageFwdHeader(date=None, from_id=PeerUser(user_id=5))
    v = incoming_video(msg(fwd=fwd, text="", duration=None))
    assert v.fwd_channel_id is None and v.fwd_post_id is None
    assert v.caption_first_line is None and v.duration == 0.0


def test_to_telethon_buttons():
    rows = to_telethon_buttons([[("A", "ord:as:1")], [("B", "ord:x:1")]])
    d = rows[0][0].to_dict()
    assert d["text"] == "A" and d["type"]["data"] == b"ord:as:1"
    assert to_telethon_buttons(None) is None


async def test_run_registers_handlers_before_catching_up(tmp_path):
    from types import SimpleNamespace as NS

    from tgmerger.bot import run
    from tgmerger.config import load_config

    order = []

    class FakeClient:
        def __init__(self, session, api_id, api_hash, catch_up=False):
            order.append(("init", catch_up))

        def on(self, event):
            def deco(fn):
                order.append(("handler", type(event).__name__))
                return fn
            return deco

        async def start(self, bot_token=None):
            order.append(("start",))

        async def get_me(self):
            return NS(username="testbot")

        async def catch_up(self):
            order.append(("catch_up",))

        async def run_until_disconnected(self):
            order.append(("run",))

    cfg = load_config({"API_ID": "1", "API_HASH": "h", "BOT_TOKEN": "t", "ADMIN_ID": "9",
                       "DATA_DIR": str(tmp_path / "data"), "DOWNLOAD_DIR": str(tmp_path / "dl")})
    await run(cfg, client_factory=FakeClient)
    names = [o[0] for o in order]
    assert order[0] == ("init", False)  # no automatic catch-up before handlers exist
    assert names.count("handler") == 2
    assert names.index("catch_up") > max(i for i, n in enumerate(names) if n == "handler")
    assert names.index("catch_up") < names.index("run")


def test_menu_commands_cover_user_commands():
    from tgmerger.bot import COMMAND, bot_commands

    cmds = bot_commands()
    names = [c.command for c in cmds]
    assert {"merge", "list", "cancel", "status", "help", "language", "myid"} <= set(names)
    for c in cmds:
        assert COMMAND.match(f"/{c.command}")
        assert " · " in c.description and len(c.description) <= 256
