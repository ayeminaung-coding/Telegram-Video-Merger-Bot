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
