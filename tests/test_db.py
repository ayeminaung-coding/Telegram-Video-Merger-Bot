import pytest

from tests.conftest import make_video
from tgmerger.states import InvalidTransition, JobState, can_transition


def test_transitions():
    assert can_transition(JobState.QUEUED, JobState.RUNNING)
    assert not can_transition(JobState.DONE, JobState.QUEUED)
    assert can_transition(JobState.FAILED, JobState.QUEUED)
    assert can_transition(JobState.RUNNING, JobState.QUEUED)
    assert not can_transition(JobState.CANCELLED, JobState.RUNNING)


def test_add_video_rejects_duplicate_waiting(db):
    assert db.add_video(make_video(message_id=1, document_id=7)) is True
    assert db.add_video(make_video(message_id=2, document_id=7)) is False
    db.claim_job(1, 1, 99, JobState.QUEUED, "as_sent")
    assert db.add_video(make_video(message_id=3, document_id=7)) is True


def test_waiting_ordered_by_message_id(db):
    for mid in (5, 3, 4):
        db.add_video(make_video(message_id=mid))
    assert [v.message_id for v in db.waiting_videos(1)] == [3, 4, 5]


def test_claim_moves_waiting_into_job(db):
    for mid in (1, 2, 3):
        db.add_video(make_video(message_id=mid))
    job = db.claim_job(1, 1, 99, JobState.QUEUED, "as_sent")
    assert job is not None and job.state is JobState.QUEUED and job.status_msg_id == 99
    assert db.waiting_videos(1) == []
    assert [v.message_id for v in db.job_videos(job.id)] == [1, 2, 3]
    assert db.claim_job(1, 1, 100, JobState.QUEUED, "as_sent") is None


def test_users_isolated(db):
    db.add_video(make_video(user_id=1, message_id=1))
    db.add_video(make_video(user_id=2, message_id=1))
    assert len(db.waiting_videos(2)) == 1
    job = db.claim_job(1, 1, 5, JobState.QUEUED, "as_sent")
    assert [v.user_id for v in db.job_videos(job.id)] == [1]
    assert len(db.waiting_videos(2)) == 1


def test_set_state_invalid_raises(db):
    db.add_video(make_video(message_id=1))
    job = db.claim_job(1, 1, 5, JobState.QUEUED, "as_sent")
    db.set_state(job.id, JobState.RUNNING)
    db.set_state(job.id, JobState.DONE)
    with pytest.raises(InvalidTransition):
        db.set_state(job.id, JobState.RUNNING)


def test_set_state_records_error(db):
    db.add_video(make_video(message_id=1))
    job = db.claim_job(1, 1, 5, JobState.QUEUED, "as_sent")
    db.set_state(job.id, JobState.RUNNING)
    db.set_state(job.id, JobState.FAILED, error="boom")
    assert db.get_job(job.id).error == "boom"


def test_active_job(db):
    db.add_video(make_video(message_id=1))
    job = db.claim_job(1, 1, 5, JobState.QUEUED, "as_sent")
    assert db.active_job(1).id == job.id
    db.set_state(job.id, JobState.RUNNING)
    db.set_state(job.id, JobState.FAILED)
    assert db.active_job(1) is None


def test_jobs_in_state_oldest_first(db):
    ids = []
    for u in (1, 2):
        db.add_video(make_video(user_id=u, message_id=1))
        ids.append(db.claim_job(u, u, 5, JobState.QUEUED, "as_sent").id)
    assert [j.id for j in db.jobs_in_state(JobState.QUEUED)] == ids


def test_mode_and_status_msg(db):
    db.add_video(make_video(message_id=1))
    job = db.claim_job(1, 1, 5, JobState.AWAITING_ORDER, "as_sent")
    db.set_mode(job.id, "channel_order")
    db.set_status_msg(job.id, 77)
    j = db.get_job(job.id)
    assert j.mode == "channel_order" and j.status_msg_id == 77


def test_delete_job_removes_videos(db):
    db.add_video(make_video(message_id=1))
    job = db.claim_job(1, 1, 5, JobState.QUEUED, "as_sent")
    db.delete_job(job.id)
    assert db.get_job(job.id) is None
    assert db.job_videos(job.id) == []


def test_clear_waiting(db):
    for mid in (1, 2):
        db.add_video(make_video(message_id=mid))
    assert db.clear_waiting(1) == 2
    assert db.waiting_videos(1) == []


def test_allowed_users_roundtrip(db):
    db.allow_user(42, added_by=9)
    assert db.allowed_users() == {42}
    assert db.deny_user(42) is True
    assert db.deny_user(42) is False
    assert db.allowed_users() == set()


def test_meta_roundtrip(db):
    assert db.get_meta("last_seen") is None
    db.set_meta("last_seen", "123.5")
    db.set_meta("last_seen", "124.5")
    assert db.get_meta("last_seen") == "124.5"


def test_users_with_waiting(db):
    db.add_video(make_video(user_id=1, message_id=1))
    db.add_video(make_video(user_id=1, message_id=2))
    db.add_video(make_video(user_id=3, message_id=1))
    assert sorted(db.users_with_waiting()) == [(1, 1), (3, 3)]


def test_reopen_keeps_data(tmp_path):
    from tgmerger.db import Database
    d = Database(tmp_path / "x.db")
    d.add_video(make_video(message_id=1))
    d.close()
    d2 = Database(tmp_path / "x.db")
    assert len(d2.waiting_videos(1)) == 1
    d2.close()


def test_release_job_returns_videos(db):
    for mid in (1, 2):
        db.add_video(make_video(message_id=mid))
    job = db.claim_job(1, 1, 5, JobState.AWAITING_ORDER, "as_sent")
    db.release_job(job.id)
    assert db.get_job(job.id) is None
    assert [v.message_id for v in db.waiting_videos(1)] == [1, 2]


def test_language_pref_roundtrip(db):
    assert db.get_language(1) is None
    db.set_language(1, "my")
    assert db.get_language(1) == "my"
    db.set_language(1, "en")
    assert db.get_language(1) == "en"
    assert db.get_language(2) is None
