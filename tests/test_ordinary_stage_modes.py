"""Standard/SUB native flow, calendar charging boundaries and observed drops.

Tables and telemetry are authored QA. These checks do not assert natural client
consumption, official rewards, activity access or easy/tough progression.
"""

import json
from copy import deepcopy

import pytest
from conftest import miniature
from fastapi.testclient import TestClient
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, body, login

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.penguin import compile_penguin
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

AT = 1_800_000_000


def tables():
    value = miniature()
    stages = value["stage_table"]["stages"]
    for stage in stages.values():
        stage.update(stageType="MAIN", difficulty="NORMAL", diffGroup="NONE", zoneId="base",
                     apProtectTimes=0, isPredefined=False, isHardPredefined=False, isStagePatch=False)
    base = deepcopy(stages["test_1"])
    for ident, changes in (
        ("standard", {"diffGroup": "NORMAL", "zoneId": "expired", "apCost": 7, "apFailReturn": 7}),
        ("standard_two", {"diffGroup": "NORMAL", "zoneId": "expired", "apCost": 8, "apFailReturn": 8}),
        ("side", {"stageType": "SUB", "apCost": 6, "apFailReturn": 6,
                  "unlockCondition": [{"stageId": "test_1", "completeState": "PASS"}]}),
        ("locked_side", {"stageType": "SUB", "unlockCondition": [{"stageId": "test_2", "completeState": "PASS"}]}),
        ("window", {"diffGroup": "NORMAL", "zoneId": "window"}),
        ("easy", {"diffGroup": "EASY"}),
        ("tough", {"diffGroup": "TOUGH"}),
        ("shared", {"diffGroup": "ALL"}),
        ("bad_binding", {"diffGroup": "NORMAL", "mainStageId": "another_standard"}),
        ("bad_related_missing", {"diffGroup": "NORMAL"}),
        ("bad_related_group", {"diffGroup": "NORMAL"}),
        ("bad_group_type", {"diffGroup": []}),
        ("bad_stage_type", {"stageType": {}}),
        ("bad_calendar", {"zoneId": "unknown"}),
        ("negative_calendar", {"zoneId": "negative"}),
        ("activity", {"stageType": "ACTIVITY", "apProtectTimes": 1}),
    ):
        stage = {**deepcopy(base), "stageId": ident, "mainStageId": ident, "unlockCondition": [], **changes}
        stage["stageDropInfo"] = {"displayRewards": [{"id": "2001", "type": "CARD_EXP", "dropType": "NORMAL"}],
                                  "displayDetailRewards": [{"id": "2001", "type": "CARD_EXP", "dropType": "NORMAL"}]}
        stages[ident] = stage
    value["stage_table"]["diffGroupTable"] = {
        key: {"normalId": key, "easyId": "easy_" + key, "toughId": "tough_" + key}
        for key in ("standard", "standard_two", "window", "bad_related_missing", "bad_related_group")}
    value["stage_table"]["diffGroupTable"]["standard_two"]["toughId"] = None
    for key in ("standard", "standard_two", "window"):
        for name, group in (("easyId", "EASY"), ("toughId", "TOUGH")):
            ident = value["stage_table"]["diffGroupTable"][key][name]
            if ident is not None:
                stages[ident] = {**deepcopy(stages[key]), "stageId": ident, "mainStageId": ident, "diffGroup": group}
    value["stage_table"]["diffGroupTable"]["bad_related_group"]["easyId"] = "test_1"
    value["stage_table"]["apProtectZoneInfo"] = {
        "expired": {"zoneId": "expired", "timeRanges": [{"startTs": AT - 100, "endTs": AT - 10}]},
        "window": {"zoneId": "window", "timeRanges": [{"startTs": AT + 10, "endTs": AT + 20}]},
        "unknown": {},
        "negative": {"zoneId": "negative", "timeRanges": [{"startTs": -1, "endTs": AT}]}}
    return value


@pytest.fixture
def ordinary_runtime(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    for name, value in tables().items():
        (source / (name + ".json")).write_bytes(json.dumps(value).encode())
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    runtime.drop_rules = {ident: {"rewards": [], "first_rewards": []} for ident in runtime.data.stages}
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", AT
        accounts.create_account(session, runtime.data, "Doctor")
        session.add(m.StageProgress(account_id=1, stage_id="test_1", stars=1, start_count=1,
                                    clear_count=1, first_clear_claimed=True, unlocked=True))
    yield runtime
    runtime.database.close()


@pytest.mark.parametrize("ident", ["standard", "standard_two", "side"])
@pytest.mark.parametrize("rank", [1, 2, 3])
def test_native_result_delta_refund_retry_and_cold_state(ordinary_runtime, ident, rank):
    runtime = ordinary_runtime
    token = login(runtime)
    before = runtime.sync(token)["user"]
    payload = body()
    payload["stageId"] = ident
    with TestClient(create_game_app(runtime)) as client:
        started = begin(client, token, payload)
        assert started.status_code == 200
        value = started.json()
        assert value["isApProtect"] is False and value["inApProtectPeriod"] is False
        after_start = runtime.sync(token)["user"]
        assert apply(before, value["playerDataDelta"]) == after_start
        cost = runtime.data.stage(ident)["apCost"]
        assert after_start["status"]["ap"] == before["status"]["ap"] - cost
        wire = encoded(value["battleId"], state=rank, changes={"stageId": ident})
        response = complete(client, token, wire)
        assert response.status_code == 200
        final = runtime.sync(token)["user"]
        assert apply(after_start, response.json()["playerDataDelta"]) == final
        assert final["dungeon"]["stages"][ident]["state"] == rank
        assert final["status"]["ap"] == before["status"]["ap"] - (0 if rank == 1 else cost)
        assert complete(client, token, wire).json() == response.json()
        assert complete(client, token, wire, key="semantic-retry").status_code == 200
        assert runtime.sync(token)["user"] == final
    with runtime.database.transaction(write=False) as session:
        saved = session.get(m.BattleSession, value["battleId"])
        assert saved.state != "STARTED" and saved.native_context["gamedata_hash"] == runtime.data.manifest["hash"]
        stage = session.get(m.StageProgress, (1, ident))
        assert stage.stars == (0 if rank == 1 else rank) and stage.clear_count == int(rank > 1)
    runtime.database.close()
    restarted = Runtime(runtime.settings)
    try:
        restarted.drop_rules = runtime.drop_rules
        assert restarted.sync(token)["user"] == final
        with TestClient(create_game_app(restarted)) as client:
            assert complete(client, token, wire).json() == response.json()
    finally:
        restarted.database.close()


@pytest.mark.parametrize("at,expected", [(AT + 9, 200), (AT + 10, 501), (AT + 19, 501), (AT + 20, 200), (0, 501)])
def test_calendar_boundaries_use_server_time_and_do_not_spend_when_protected(ordinary_runtime, at, expected):
    runtime = ordinary_runtime
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = at
    token = login(runtime)
    before = runtime.sync(token)
    payload = body()
    payload.update(stageId="window", startTs=AT + 9 if expected == 501 else AT + 10)
    with TestClient(create_game_app(runtime)) as client:
        response = begin(client, token, payload)
    assert response.status_code == expected
    if expected == 501:
        assert response.json()["error"]["code"] == "AP_PROTECTION_UNSUPPORTED"
        assert runtime.sync(token) == before
        with runtime.database.transaction(write=False) as session:
            assert session.query(m.BattleSession).count() == session.query(m.Receipt).count() == 0
    else:
        assert response.json()["isApProtect"] is False


@pytest.mark.parametrize("ident", ["easy", "tough", "shared", "bad_binding", "bad_group_type",
                                   "bad_stage_type", "bad_related_missing", "bad_related_group",
                                   "bad_calendar", "negative_calendar", "activity", "locked_side"])
def test_other_modes_unverified_calendars_and_prerequisites_remain_atomic(ordinary_runtime, ident):
    runtime = ordinary_runtime
    token = login(runtime)
    before = runtime.sync(token)
    payload = body()
    payload["stageId"] = ident
    with TestClient(create_game_app(runtime)) as client:
        result = begin(client, token, payload)
    assert result.status_code in (400, 501)
    assert runtime.sync(token) == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.BattleSession).count() == session.query(m.Receipt).count() == 0


def test_unplayed_side_stage_view_uses_prerequisites_without_writing_progress(ordinary_runtime):
    runtime = ordinary_runtime
    token = login(runtime)
    before = runtime.sync(token)
    assert before["user"]["dungeon"]["stages"]["side"] == {
        "stageId": "side", "state": 0, "completeTimes": 0, "startTimes": 0,
        "practiceTimes": 0, "hasBattleReplay": 0, "noCostCnt": 0}
    assert "locked_side" not in before["user"]["dungeon"]["stages"]
    assert runtime.sync(token) == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.StageProgress).count() == 1
        assert session.query(m.BattleSession).count() == 0


def test_compiler_prepares_standard_and_sub_rules_without_authorizing_protection(ordinary_runtime, tmp_path):
    runtime = ordinary_runtime
    rows, patterns = [], []
    for ident, kind in (("standard", "MAIN"), ("side", "SUB"), ("window", "MAIN")):
        rows.append({"stageId": ident, "stageType": kind, "apCost": runtime.data.stage(ident)["apCost"],
                     "existence": {"CN": {"exist": True}},
                     "dropInfos": [{"itemId": "2001", "bounds": {"lower": 1, "upper": 1}}]})
        patterns.append({"stageId": ident, "start": 1, "end": None, "times": 3, "quantity": 3,
                         "pattern": {"drops": [{"itemId": "2001", "quantity": 1}]}})
    source, stages = tmp_path / "patterns.json", tmp_path / "bounds.json"
    source.write_bytes(json.dumps({"pattern_matrix": patterns}).encode())
    stages.write_bytes(json.dumps(rows).encode())
    catalog, _ = compile_penguin(source, stages, runtime.data)
    assert set(catalog.stages) == {"standard", "side", "window"}
    assert catalog.stages["side"].sample_count == 3
    rows[1]["stageType"] = "MAIN"
    stages.write_bytes(json.dumps(rows).encode())
    changed, report = compile_penguin(source, stages, runtime.data)
    assert "side" not in changed.stages and "来源关卡类型" in report["excluded_stages"]["side"]
