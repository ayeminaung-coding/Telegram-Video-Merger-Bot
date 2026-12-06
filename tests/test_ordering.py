from tests.conftest import make_video
from tgmerger.ordering import needs_order_prompt, order_videos


def vids(posts, channel=100):
    return [make_video(message_id=i + 1, fwd_channel_id=channel, fwd_post_id=p)
            for i, p in enumerate(posts)]


def test_in_order_no_prompt():
    assert not needs_order_prompt(vids([10, 11, 12]))


def test_out_of_order_prompts():
    assert needs_order_prompt(vids([10, 12, 11]))


def test_mixed_channels_no_prompt():
    v = vids([10, 9])
    v[1].fwd_channel_id = 200
    assert not needs_order_prompt(v)


def test_non_forward_no_prompt():
    v = vids([10, 9])
    v[1].fwd_channel_id = None
    v[1].fwd_post_id = None
    assert not needs_order_prompt(v)


def test_single_video_no_prompt():
    assert not needs_order_prompt(vids([5]))


def test_channel_order_sorts():
    out = order_videos(vids([12, 10, 11]), "channel_order")
    assert [v.fwd_post_id for v in out] == [10, 11, 12]


def test_as_sent_uses_message_id():
    v = vids([12, 10, 11])
    out = order_videos(list(reversed(v)), "as_sent")
    assert [x.message_id for x in out] == [1, 2, 3]
