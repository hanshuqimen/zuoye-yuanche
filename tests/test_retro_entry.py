"""Archive source, ownership and prerequisites on owned synthetic saves."""

import copy

import pytest
import test_retro_wallet as support
from fastapi.testclient import TestClient
from sqlalchemy import event

from terralocal.server.domain import battle, retro
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.stage_access import StageAccess
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler


def make_entry(tmp_path, monkeypatch, kind, *, missing_retro=False, many=False, release=30):
    data = support.fixture_tables()
    base = data["stage_table"]
    archive = data["retro_table"]
    archive["retroActList"][support.RETRO_ID]["startTime"] = release
    for table in (base["stages"], archive["stageList"]):
        for ident, row in table.items():
            row.update(stageType=kind, mainStageId=ident, apProtectTimes=0)
        table["test_1"]["unlockCondition"] = []
    # A whole selected definition is required; the expired base had no prerequisite.
    base["stages"]["test_2"]["unlockCondition"] = []
    archive["stageList"]["test_2"]["unlockCondition"] = [{"stageId": "test_1", "completeState": "COMPLETE"}]
    if many:
        for i in range(90):
            ident = f"archive_view_{i}"
            for source, validity in ((base["stages"], base["stageValidInfo"]),
                                     (archive["stageList"], archive["stageValidInfo"])):
                source[ident] = {**copy.deepcopy(source["test_1"]), "stageId": ident, "mainStageId": ident}
                validity[ident] = copy.deepcopy(validity["test_1"])
    if missing_retro:
        del data["retro_table"]
    monkeypatch.setattr(support, "fixture_tables", lambda: data)
    return support.create_runtime(tmp_path)


@pytest.fixture(params=["MAIN", "SUB", "ACTIVITY"])
def entry(tmp_path, monkeypatch, request):
    rt, secret = make_entry(tmp_path, monkeypatch, request.param)
    with TestClient(create_game_app(rt)) as client:
        yield rt, secret, client
    rt.database.close()


def state(rt, *, at=None):
    with rt.database.transaction(write=False) as session:
        return SyncDataAssembler(Context(session, rt.data, 1), period_at=at).assemble()


def test_unlock_projects_only_eligible_selected_archive_stages_without_inventing_progress(entry):
    rt, secret, client = entry
    assert "test_1" not in state(rt)["dungeon"]["stages"]
    support.post(rt, client, secret, support.RETRO_ID, "unlock")
    view = state(rt)["dungeon"]["stages"]
    assert view["test_1"]["state"] == 0 and view["test_1"]["startTimes"] == 0
    assert "test_2" not in view
    with rt.database.transaction() as session:
        assert session.query(m.StageProgress).count() == 0
        session.add(m.StageProgress(account_id=1, stage_id="test_1", unlocked=True, stars=1,
                                    start_count=1, clear_count=1, first_clear_claimed=True))
    assert "test_2" not in state(rt)["dungeon"]["stages"]
    with rt.database.transaction() as session:
        session.get(m.StageProgress, (1, "test_1")).stars = 3
    assert state(rt)["dungeon"]["stages"]["test_2"]["state"] == 0
    with rt.database.transaction(write=False) as session:
        assert session.query(m.StageProgress).count() == 1
    retro.preflight(rt.data, rt.database.path)


def test_persisted_unlocked_bit_cannot_bypass_archive_ownership(entry):
    rt, secret, client = entry
    with rt.database.transaction() as session:
        session.add(m.StageProgress(account_id=1, stage_id="test_1", unlocked=True))
    with rt.database.transaction(write=False) as session:
        assert battle.unlocked(Context(session, rt.data, 1), "test_1") is False
    support.post(rt, client, secret, support.RETRO_ID, "own")
    with rt.database.transaction(write=False) as session:
        assert battle.unlocked(Context(session, rt.data, 1), "test_1") is True


def test_current_base_wins_and_gap_or_future_release_never_uses_saved_unlock(entry):
    rt, secret, client = entry
    support.post(rt, client, secret, support.RETRO_ID, "own")
    held = support.rows(rt.database.path)
    with rt.database.transaction(write=False) as session:
        ctx = Context(session, rt.data, 1)
        assert StageAccess(ctx, at=15).select("test_1").source == "stage_table"
        assert StageAccess(ctx, at=25).select("test_1") is None
        with pytest.raises(DomainError) as error:
            StageAccess(ctx, at=25).select("test_1", required=True)
        assert error.value.code == "STAGE_NOT_OPEN"
        assert StageAccess(ctx, at=30).select("test_1").source == "retro_table"
        assert battle.unlocked(ctx, "test_1", access=StageAccess(ctx, at=25)) is False
    assert support.rows(rt.database.path) == held


def test_both_start_paths_refuse_archives_before_any_cost_or_receipt(entry):
    rt, secret, client = entry
    body = {"stageId": "test_1", "squad": None, "usePracticeTicket": False,
            "assistFriend": None, "isReplay": False, "startTs": 1, "isRetro": False,
            "pry": 0, "battleType": 0, "multiple": None, "extra": None}
    for paid, expected, code in ((False, 409, "RETRO_STAGE_LOCKED"),
                                 (True, 501, "RETRO_BATTLE_UNSUPPORTED")):
        if paid:
            support.post(rt, client, secret, support.RETRO_ID, "paid")
        held = support.rows(rt.database.path)
        reply = client.post("/quest/battleStart", json=body, headers={"secret": secret, "seqnum": "native"})
        assert reply.status_code == expected and code in reply.text
        with pytest.raises(DomainError) as error:
            rt.mutate(secret, None, "legacy", "legacy-entry-probe", {},
                      lambda ctx: battle.start(ctx, "test_1", None))
        assert error.value.code == code
        assert support.rows(rt.database.path) == held


def test_missing_optional_archive_data_omits_views_but_requests_fail_explicitly(tmp_path, monkeypatch):
    rt, secret = make_entry(tmp_path, monkeypatch, "MAIN", missing_retro=True)
    try:
        held = support.rows(rt.database.path)
        assert "test_1" not in state(rt)["dungeon"]["stages"]
        with pytest.raises(DomainError) as error:
            rt.mutate(secret, None, "missing", "entry-probe", {},
                      lambda ctx: battle.start(ctx, "test_1", None))
        assert error.value.code == "RETRO_DATA_MISSING"
        assert support.rows(rt.database.path) == held
    finally:
        rt.database.close()


def test_calendar_delta_adds_newly_available_archive_views_from_the_held_time(entry):
    rt, secret, client = entry
    support.post(rt, client, secret, support.RETRO_ID, "own")
    support.set_time(rt, 25)
    with rt.database.transaction() as session:
        profile = session.get(m.PlayerProfile, 1)
        profile.flags = {**profile.flags, "lastRefreshTs": 25}
    before = state(rt)
    assert "test_1" not in before["dungeon"]["stages"]
    support.set_time(rt, 30)
    response = client.post("/account/syncStatus", json={"modules": 3207}, headers={"secret": secret})
    assert response.status_code == 200, response.text
    after = state(rt)
    assert after["dungeon"]["stages"]["test_1"]["state"] == 0
    assert apply(before, response.json()["playerDataDelta"]) == after


def test_valid_stage_window_does_not_replace_the_owning_activity_release(tmp_path, monkeypatch):
    rt, secret = make_entry(tmp_path, monkeypatch, "ACTIVITY", release=50)
    try:
        with rt.database.transaction() as session:
            ctx = Context(session, rt.data, 1)
            retro.unlock(ctx, support.RETRO_ID)
        held = support.rows(rt.database.path)
        with rt.database.transaction(write=False) as session:
            ctx = Context(session, rt.data, 1)
            assert rt.data.select_stage("test_1", 49).source == "retro_table"
            assert StageAccess(ctx, at=49).select("test_1") is None
            assert StageAccess(ctx, at=50).select("test_1").source == "retro_table"
        assert support.rows(rt.database.path) == held
    finally:
        rt.database.close()


def test_large_projection_reads_block_ownership_once_per_snapshot(tmp_path, monkeypatch):
    rt, secret = make_entry(tmp_path, monkeypatch, "ACTIVITY", many=True)
    try:
        with rt.database.transaction() as session:
            retro.unlock(Context(session, rt.data, 1), support.RETRO_ID)
        reads = []
        def capture(connection, cursor, statement, parameters, context, executemany):
            if "FROM retro_blocks" in statement:
                reads.append(statement)
        event.listen(rt.database.engine, "before_cursor_execute", capture)
        try:
            view = state(rt)["dungeon"]["stages"]
        finally:
            event.remove(rt.database.engine, "before_cursor_execute", capture)
        assert len(view) == 91  # 90 additional roots and test_1; test_2 still locked.
        assert len(reads) == 2  # Access plus the independent retro snapshot, not per stage.
        with rt.database.transaction(write=False) as session:
            assert session.query(m.StageProgress).count() == 0
    finally:
        rt.database.close()
