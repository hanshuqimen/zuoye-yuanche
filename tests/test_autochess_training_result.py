import copy

import pytest
from autochess_fixture import catalog, tables
from autochess_native_fixture import ComponentRuntime, headers
from autochess_training_fixture import rows
from test_autochess_native import begin, finish, wire

from terralocal.server.domain import autochess_activity as activity
from terralocal.server.domain import autochess_training as training
from terralocal.server.domain import autochess_training_result as result_facts
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.autochess_training import PREFIX


@pytest.fixture
def ready(tmp_path):
    runtime = ComponentRuntime(tmp_path / "result.sqlite3")
    with runtime.client() as client:
        yield runtime, client
    runtime.database.close()


def view(runtime, account=1):
    with runtime.database.transaction(write=False) as session:
        return activity.snapshot(Context(session, runtime.data, account))


def test_clear_projects_owned_completion_once_without_currency_band_or_daily_rewards(ready):
    runtime, client = ready
    foreign = view(runtime, 2)
    before = rows(runtime.database.path)
    ident = begin(runtime, client).json()["battleId"]
    payload = wire(ident, give_up=0)
    response = finish(runtime, client, payload)
    assert response.status_code == 200
    assert response.json()["rewards"] == [] and response.json()["apFailReturn"] == 0
    state = view(runtime)
    season = state["seasons"]["season_1"]
    assert season["mode"]["training"] == {"unlock": True, "completeCnt": 1}
    assert season["dailyMission"] == {"process": 0, "state": 0}
    assert season["band"] == {} and season["milestone"] == {"point": 0, "got": []}
    assert state["permanent"] == {"band": {}, "trainingModeFin": {"training": 1}}
    assert view(runtime, 2) == foreign
    after = rows(runtime.database.path)
    assert all(after[key] == value for key, value in before.items() if key not in {
        "autochess_training_sessions", "autochess_training_finishes", "domain_events", "receipts"
    })
    assert finish(runtime, client, payload).json() == response.json()
    assert finish(runtime, client, payload, key="new-finish-key").status_code == 200
    assert view(runtime) == state
    assert len(rows(runtime.database.path)["autochess_training_finishes"]) == 1
    training.preflight(runtime.data, runtime.database.path)
    activity.preflight(runtime.data, runtime.database.path)


def test_only_complete_matched_training_prerequisite_opens_starter_modes(ready):
    runtime, client = ready
    source = tables()
    modes = source["activity_table"]["activity"]["AUTOCHESS_SEASON"]["season_1"]["modeDataDict"]
    for key in ("solo", "multi"):
        modes[key]["unlockText"] = "通关【入门协议】后解锁"
    runtime.data.autochess_catalog = catalog(source)
    ident = begin(runtime, client).json()["battleId"]
    assert finish(runtime, client, wire(ident, give_up=0)).status_code == 200
    state = view(runtime)
    modes = state["seasons"]["season_1"]["mode"]
    assert modes["solo"] == {"unlock": True, "completeCnt": 0}
    assert modes["multi"] == {"unlock": True, "completeCnt": 0}
    assert modes["advanced"] == {"unlock": False, "completeCnt": 0}
    assert not state["seasons"]["season_2"]["mode"]["solo"]["unlock"]


def test_uncompiled_unlock_text_is_not_ignored_when_a_training_completes(ready):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    assert finish(runtime, client, wire(ident, give_up=0)).status_code == 200
    state = view(runtime)["seasons"]["season_1"]
    assert all(not row["unlock"] for key, row in state["mode"].items() if key != "training")


def test_non_win_closes_attempt_with_unknown_cause_and_no_completion_flag(ready):
    runtime, client = ready
    before = view(runtime)
    ident = begin(runtime, client).json()["battleId"]
    assert finish(runtime, client, wire(ident)).status_code == 200
    assert view(runtime) == before
    with runtime.database.transaction(write=False) as session:
        row = session.get(m.AutoChessTrainingFinish, ident)
        event = session.get(m.DomainEvent, row.finish_event_id)
        assert row.outcome == "FAILED"
        assert row.native_result["give_up"] is True and row.native_result["cause"] is None
        assert event.payload["schema"] == result_facts.EVENT_SCHEMA
        assert event.payload["native_result"] == row.native_result


def test_finish_facts_cannot_change_on_a_new_sequence_or_be_added_to_a_legacy_end(ready):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    assert finish(runtime, client, wire(ident, give_up=0)).status_code == 200
    before = rows(runtime.database.path)
    assert finish(runtime, client, wire(ident), key="changed-winner").status_code == 409
    assert finish(runtime, client, wire(ident, state=3, give_up=0), key="changed-rank").status_code == 409
    assert rows(runtime.database.path) == before


def test_legacy_abandon_event_and_alternate_sequence_receipt_stay_unchanged(ready):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    with runtime.database.transaction() as session:
        training.finish(Context(session, runtime.data, 1), ident, "season_1", "ABANDONED")
    before = rows(runtime.database.path)
    assert finish(runtime, client, wire(ident), key="legacy-retry").status_code == 200
    after = rows(runtime.database.path)
    assert all(after[key] == value for key, value in before.items() if key != "receipts")
    with runtime.database.transaction(write=False) as session:
        end = session.get(m.AutoChessTrainingFinish, ident)
        assert end.outcome == "ABANDONED" and end.native_result is None
        assert session.get(m.DomainEvent, end.finish_event_id).payload["schema"] == training.POLICY
    saved = rows(runtime.database.path)
    assert finish(runtime, client, wire(ident, give_up=0), key="legacy-relabel").status_code == 409
    assert rows(runtime.database.path) == saved
    assert view(runtime)["permanent"]["trainingModeFin"] == {}


def test_completed_state_survives_sqlite_backup_and_fresh_engine_without_new_rows(ready, tmp_path):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    assert finish(runtime, client, wire(ident, give_up=0)).status_code == 200
    expected = view(runtime)
    destination = tmp_path / "restored.sqlite3"
    runtime.database.backup(destination)
    before = rows(destination)
    cold = Database(destination)
    try:
        training.preflight(runtime.data, destination)
        activity.preflight(runtime.data, destination)
        cold.initialize()
        with cold.transaction(write=False) as session:
            assert activity.snapshot(Context(session, runtime.data, 1)) == expected
        assert rows(destination) == before
    finally:
        cold.close()


def test_result_written_then_late_failure_rolls_back_and_original_request_can_retry(ready, monkeypatch):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    payload = wire(ident, give_up=0)
    before = rows(runtime.database.path)
    history = training.history

    def fail_after_save(ctx):
        starts, ends = history(ctx)
        if any(end.native_result is not None for end in ends):
            raise DomainError("AUTHORED_RESULT_FAILURE", "Injected after owned result save", 409)
        return starts, ends

    monkeypatch.setattr(training, "history", fail_after_save)
    assert finish(runtime, client, payload).status_code == 409
    assert rows(runtime.database.path) == before
    monkeypatch.setattr(training, "history", history)
    assert finish(runtime, client, payload).status_code == 200
    assert view(runtime)["seasons"]["season_1"]["mode"]["training"]["completeCnt"] == 1


@pytest.mark.parametrize("field,value", [
    ("give_up", True), ("complete_state", True), ("complete_state", 4),
    ("cause", "manual-exit"), ("stage_id", "other"), ("profile", "other"), ("extra", 1),
])
def test_matching_event_tamper_cannot_hide_invalid_facts_or_an_invented_cause(ready, field, value):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    assert finish(runtime, client, wire(ident, give_up=0)).status_code == 200
    with runtime.database.transaction() as session:
        end = session.get(m.AutoChessTrainingFinish, ident)
        altered = {**end.native_result, field: value}
        end.native_result = altered
        event = session.get(m.DomainEvent, end.finish_event_id)
        event.payload = {**event.payload, "native_result": copy.deepcopy(altered)}
    before = rows(runtime.database.path)
    with pytest.raises(ValueError, match="卫戍训练保存"):
        training.preflight(runtime.data, runtime.database.path)
    assert rows(runtime.database.path) == before


def test_syncinfo_reports_complete_season_and_permanent_key_without_online_match(ready):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    assert finish(runtime, client, wire(ident, give_up=0)).status_code == 200
    response = client.post(PREFIX + "/syncInfo", headers=headers(runtime, "sync"), json={"actId": "season_1"})
    assert response.status_code == 200
    body = response.json()
    assert body["battleInfo"] is None and body["changed"] == []
    delta = body["playerDataDelta"]["modified"]
    assert delta["autochessPerm"]["trainingModeFin"] == {"training": 1}
    assert delta["activity"]["AUTOCHESS_SEASON"]["season_1"]["mode"]["training"]["completeCnt"] == 1
