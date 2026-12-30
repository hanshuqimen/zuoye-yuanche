import copy
from concurrent.futures import ThreadPoolExecutor

import pytest
from autochess_training_fixture import context, finish, rows, setup, source, start
from sqlalchemy import select

from terralocal.server.domain import autochess_training as training
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database


@pytest.fixture
def ready(tmp_path):
    db, data = setup(tmp_path / "authored.sqlite3")
    yield db, data
    db.close()


@pytest.mark.parametrize("outcome", ["CLEAR", "FAILED", "ABANDONED"])
def test_owned_attempt_outcome_is_durable_idempotent_and_never_grants_items(ready, outcome):
    db, data = ready
    before = rows(db.path)
    first = start(db, data)
    assert start(db, data) == first
    result = finish(db, data, first["session_id"], outcome)
    assert result["currency_rewards"] is False and result["band_unlock"] is False
    after = rows(db.path)
    assert finish(db, data, first["session_id"], outcome, at=180) == result
    assert start(db, data, at=500) == first  # Retry refers to the old admitted attempt.
    assert rows(db.path) == after
    changed = {"autochess_training_sessions", "autochess_training_finishes", "domain_events"}
    assert all(after[key] == value for key, value in before.items() if key not in changed)
    training.preflight(data, db.path)
    with db.transaction(write=False) as session:
        assert training.records(context(session, data)) == [
            {
                "session_id": first["session_id"],
                "activity_id": "season_1",
                "mode_id": "training",
                "ended_at": 130,
                "outcome": outcome,
            }
        ]


def test_clear_failure_abandon_and_two_seasons_keep_distinct_records_without_strategy_unlock(ready):
    db, data = ready
    for index, outcome in enumerate(["FAILED", "ABANDONED", "CLEAR"]):
        item = start(db, data, at=110 + index * 10, key=str(index))
        finish(db, data, item["session_id"], outcome, at=115 + index * 10)
    item = start(db, data, season="season_2", at=310, key="second-season")
    finish(db, data, item["session_id"], at=330, season="season_2")
    with db.transaction(write=False) as session:
        records = training.records(context(session, data))
        assert [r["outcome"] for r in records] == ["FAILED", "ABANDONED", "CLEAR", "CLEAR"]
        assert records[-1]["activity_id"] == "season_2"
        assert not session.scalars(select(m.EventProgress)).all()


@pytest.mark.parametrize(
    "change",
    [
        dict(key=""),
        dict(key=True),
        dict(key=[]),
        dict(key="has space"),
        dict(at=True),
        dict(at=-1),
        dict(at=110.0),
        dict(season=True),
        dict(stage=[]),
        dict(at=99),
        dict(at=200),
        dict(stage="missing"),
        dict(season="old_variant"),
    ],
)
def test_invalid_or_closed_start_is_atomic_and_creates_no_session_or_event(ready, change):
    db, data = ready
    before = rows(db.path)
    with pytest.raises(DomainError):
        start(db, data, **change)
    assert rows(db.path) == before


def test_missing_source_is_explicit_and_does_not_fabricate_a_success(ready):
    db, _data = ready
    before = rows(db.path)
    with pytest.raises(DomainError, match="匹配"):
        start(db, None)
    assert rows(db.path) == before


@pytest.mark.parametrize("change", [dict(stage="different"), dict(season="season_2", at=310)])
def test_same_request_cannot_be_reused_for_another_training(ready, change):
    db, data = ready
    start(db, data)
    before = rows(db.path)
    with pytest.raises(DomainError) as raised:
        start(db, data, **change)
    assert raised.value.code == "AUTOCHESS_TRAINING_RETRY"
    assert rows(db.path) == before


def test_pending_attempt_and_clock_rollback_do_not_replace_saved_progress(ready):
    db, data = ready
    item = start(db, data)
    with pytest.raises(DomainError) as raised:
        start(db, data, key="next")
    assert raised.value.code == "AUTOCHESS_TRAINING_PENDING"
    finish(db, data, item["session_id"])
    before = rows(db.path)
    with pytest.raises(DomainError, match="历史"):
        start(db, data, key="next", at=120)
    assert rows(db.path) == before


@pytest.mark.parametrize(
    "change",
    [
        dict(account=2),
        dict(season="season_2"),
        dict(outcome=True),
        dict(outcome="UNKNOWN"),
        dict(at=109),
        dict(at=False),
        dict(at=130.0),
    ],
)
def test_wrong_owner_activity_outcome_or_time_cannot_finish_an_attempt(ready, change):
    db, data = ready
    item = start(db, data)
    before = rows(db.path)
    with pytest.raises(DomainError):
        finish(db, data, item["session_id"], **change)
    assert rows(db.path) == before


def test_valid_started_training_can_finish_after_window_with_original_source_and_no_rewards(ready):
    db, data = ready
    item = start(db, data, at=199)
    result = finish(db, data, item["session_id"], at=250)
    assert result["ended_at"] == 250 and not result["currency_rewards"]
    training.preflight(data, db.path)


def test_changed_repeat_outcome_is_rejected_without_duplicate_finish(ready):
    db, data = ready
    item = start(db, data)
    finish(db, data, item["session_id"])
    before = rows(db.path)
    with pytest.raises(DomainError, match="更换"):
        finish(db, data, item["session_id"], "FAILED")
    assert rows(db.path) == before


def test_different_accounts_can_each_have_a_pending_training_and_never_see_other_records(ready):
    db, data = ready
    first, second = start(db, data), start(db, data, account=2)
    finish(db, data, second["session_id"], account=2)
    with db.transaction(write=False) as session:
        assert training.records(context(session, data)) == []
        assert training.records(context(session, data, 2))[0]["session_id"] == second["session_id"]
        assert session.get(m.AutoChessTrainingSession, first["session_id"]).state == "OPEN"


def test_serialized_concurrent_starts_and_duplicate_completions_are_exactly_once(ready):
    db, data = ready

    def attempt(key):
        try:
            return start(db, data, key=key)
        except DomainError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ["a", "b"]))
    accepted = next(value for value in results if type(value) is dict)
    assert sum(value == "AUTOCHESS_TRAINING_PENDING" for value in results) == 1
    with ThreadPoolExecutor(max_workers=2) as pool:
        finishes = list(pool.map(lambda _index: finish(db, data, accepted["session_id"]), range(2)))
    assert finishes[0] == finishes[1]
    with db.transaction(write=False) as session:
        assert len(training.history(context(session, data))[0]) == 1
        assert len(training.records(context(session, data))) == 1


@pytest.mark.parametrize("operation", ["start", "finish"])
def test_late_failure_rolls_back_all_sql_and_allows_the_original_retry(ready, operation):
    db, data = ready
    item = start(db, data) if operation == "finish" else None
    before = rows(db.path)
    with pytest.raises(RuntimeError, match="late failure"):
        with db.transaction() as session:
            ctx = context(session, data, now=130)
            if operation == "start":
                training.start(ctx, "season_1", "terrain", "rollback")
            else:
                training.finish(ctx, item["session_id"], "season_1", "CLEAR")
            raise RuntimeError("Authored late failure after both row and event writes")
    assert rows(db.path) == before
    if operation == "start":
        assert start(db, data, key="rollback")["session_id"]
    else:
        assert finish(db, data, item["session_id"])["outcome"] == "CLEAR"


def test_cold_restart_keeps_pending_and_finished_rows_exactly_and_retry_is_stable(ready):
    db, data = ready
    first = start(db, data)
    finish(db, data, first["session_id"])
    second = start(db, data, key="second", at=140)
    before = rows(db.path)
    db.close()
    training.preflight(source(), db.path)
    reopened = Database(db.path)
    reopened.initialize()
    try:
        assert rows(reopened.path) == before
        assert start(reopened, source(), key="second", at=500) == second
        assert rows(reopened.path) == before
    finally:
        reopened.close()


@pytest.mark.parametrize(
    "field",
    [
        "policy",
        "uid",
        "data_hash",
        "mode_id",
        "source",
        "start_event",
        "start_time",
        "sequence",
        "finish_uid",
        "finish_time",
        "finish_event",
        "orphan_event",
    ],
)
def test_startup_rejects_corrupt_full_provenance_without_changing_any_saved_row(ready, field):
    db, data = ready
    first = start(db, data)
    finish(db, data, first["session_id"])
    with db.transaction() as session:
        begin = session.get(m.AutoChessTrainingSession, first["session_id"])
        end = session.get(m.AutoChessTrainingFinish, first["session_id"])
        if field in {"policy", "uid", "data_hash", "mode_id"}:
            setattr(begin, field, "wrong")
        elif field == "source":
            value = copy.deepcopy(begin.source)
            value["initial_hp"] = True
            begin.source = value
        elif field in {"start_event", "finish_event"}:
            event = session.get(
                m.DomainEvent, begin.start_event_id if field == "start_event" else end.finish_event_id
            )
            event.payload = {**event.payload, "extra": True}
        elif field == "start_time":
            begin.started_at = 200
        elif field == "sequence":
            begin.sequence = 2
        elif field == "finish_uid":
            end.uid = "wrong"
        elif field == "finish_time":
            end.ended_at = 1
        else:
            session.add(
                m.DomainEvent(
                    id="orphan", account_id=1, occurred_at=130, event_type=training.EVENT, payload={}
                )
            )
    before = rows(db.path)
    with pytest.raises(ValueError, match="卫戍训练保存"):
        training.preflight(data, db.path)
    assert rows(db.path) == before
