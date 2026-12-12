"""Owned task/telemetry fixtures; native routes, no client or GameData file SHA."""

import copy
import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import miniature
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_accepted_data import forbid_digest
from test_mainline_records import build_runtime, claim, login
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, body

from terralocal.server.domain import accounts
from terralocal.server.domain.mainline_record_missions import FACTS, FACTS_HASH, KEY
from terralocal.server.gamedata import battle_rules as profile
from terralocal.server.gamedata import repository
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.drops import DefinitionDropCatalog
from terralocal.server.gamedata.mainline_records import MainlineRecordCatalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import MAINLINE_RECORD_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

STAGE, ENEMY = "record_mission", "enemy_owned_spy"


def mission_tables(tables):
    tables["favor_table"] = miniature()["favor_table"]
    stages = tables["stage_table"]["stages"]
    for ident in ("record_normal", STAGE):
        stages[ident].update(mainStageId=ident, levelId="Owned/"+ident, isPredefined=False,
            isHardPredefined=False, isStagePatch=False, apProtectTimes=0, canPractice=True,
            diamondOnceDrop=0, goldGain=0, expGain=0, completeFavor=0, passFavor=0,
            stageDropInfo={"firstCompleteRewards":None, "firstPassRewards":None, "displayDetailRewards":[]})
    tables["stage_table"]["diffGroupTable"] = {"record_normal": {
        "normalId":"record_normal", "easyId":None, "toughId":STAGE}}
    row = tables["zone_table"]["zoneMetaData"]["ZoneRecordMissionData"][STAGE]
    row["templateDesc"] = f"以3评价通关关卡{STAGE}，且reachExit事件的{ENEMY}事件id组(;区分)数量发生至少1次"


@pytest.fixture(autouse=True)
def no_table_digest(monkeypatch):
    monkeypatch.setattr(repository, "fingerprint", forbid_digest)


@pytest.fixture
def mission_runtime(tmp_path, monkeypatch):
    rt, accepted, tables = build_runtime(tmp_path, change=mission_tables)
    for name, value in (("VERSION",rt.data.manifest["version"]),
            ("STAGE_HASH",rt.data.manifest["tables"]["stage_table"]),
            ("CONSTANTS_HASH",rt.data.manifest["tables"]["gamedata_const"])):
        monkeypatch.setattr(profile, name, value)
    rules = {ident:{"ap_cost":rt.data.stage(ident)["apCost"], "sample_count":1, "interval_start":0,
        "patterns":[{"weight":1,"rewards":[]}], "guaranteed_rewards":[], "custom_rewards":[],
        "debug_rewards":[], "first_pass_rewards":[], "first_complete_rewards":[],
        "first_pass_basis":"Owned empty QA rewards"} for ident in ("record_normal",STAGE)}
    catalog = DefinitionDropCatalog.model_validate({"schema_version":2,
        "gamedata_hash":rt.data.manifest["hash"], "policy_version":"owned-mainline-mission-qa",
        "mode":"official-like", "sources":[{"name":"Owned empty QA battle rewards",
            "url":"https://example.invalid/owned-mainline-task", "sha256":"0"*64,"license":"Owned"}],
        "furniture_pool":[],
        "furniture_policy":"No furniture in this QA battle", "stages":rules,
        "stage_sources":dict.fromkeys(rules,"stage_table")})
    rt.drop_rules = catalog.rules(rt.data)
    rt.qa_accepted, rt.qa_tables = accepted, tables
    with rt.database.transaction() as session:
        session.get(m.SanityState, 1).current = 100
    yield rt
    rt.database.close()


def enemy_row(*, enemy=ENEMY, kind="REACH_EXIT", count=1, flag=False):
    return {"Key":{"enemyId":enemy,"counterType":kind,"isInvalidKilled":flag},"Value":count}


def start_task(client, token, key="mission-start", **changes):
    response = begin(client, token, {**body(),"stageId":STAGE,**changes}, key)
    assert response.status_code == 200, response.text
    return response.json()["battleId"]


def finish_body(battle_id, enemies, *, stars=3, stage=STAGE):
    stats = {"charStats":[]}
    if enemies != "missing":
        stats["enemyStats"] = enemies
    return encoded(battle_id,state=stars,changes={"stageId":stage},trace_changes={"stats":stats})


def test_native_finish_task_delta_claim_cold_retry_and_sql_backup(mission_runtime, tmp_path):
    rt = mission_runtime
    token = login(rt)
    with TestClient(create_game_app(rt)) as client:
        ident = start_task(client, token)
        before = rt.sync(token)["user"]
        request = finish_body(ident,[enemy_row()])
        with ThreadPoolExecutor(max_workers=6) as workers:
            replies = list(workers.map(lambda _:complete(client,token,request),range(6)))
        response = replies[0]
        assert all(r.json() == response.json() for r in replies)
        assert response.status_code == 200,response.text
        after = rt.sync(token)["user"]
        assert apply(before,response.json()["playerDataDelta"]) == after
        assert after["mainline"]["additionalMission"][STAGE] == {
            "state":1,"process":{"target":1,"value":1}}
        assert STAGE not in after["mainline"]["record"]
        paid = claim(client,token,[STAGE])
        assert paid.status_code == 200 and paid.json()["items"] == [
            {"id":"material","type":"MATERIAL","count":3,"charGet":None}]
        assert complete(client,token,request).json() == response.json()
        assert complete(client,token,request,key="new-finish-sequence").status_code == 200
        assert claim(client,token,[STAGE],key="new-claim-sequence").json()["items"] == []
    with rt.database.transaction(write=False) as session:
        assert session.query(m.MainlineRecordMission).count() == 1
        assert session.get(m.MainlineRecordMission,(1,STAGE)).battle_id == ident
        assert len([r for r in session.query(m.DomainEvent).all()
                    if r.event_type == "MainlineRecordMissionCompleted"]) == 1
    after = rt.sync(token)["user"]
    backup = rt.database.backup(tmp_path/"saved.sqlite3")
    rt.database.close()
    restarted = Runtime(rt.settings,accepted_snapshot=rt.qa_accepted)
    try:
        assert restarted.sync(token)["user"] == after
        with TestClient(create_game_app(restarted)) as client:
            assert complete(client,token,request).json() == response.json()
            assert claim(client,token,[STAGE]).json() == paid.json()
    finally:
        restarted.database.close()
    restored_data = tmp_path/"restored-data"
    source_cache = rt.settings.data_dir/"cache"/rt.settings.gamedata_hash
    restored_cache = restored_data/"cache"/rt.settings.gamedata_hash
    shutil.copytree(source_cache,restored_cache)
    restored_settings = rt.settings.model_copy(update={"data_dir":restored_data})
    shutil.copy2(backup,restored_settings.database_path)
    def sql_rows(path):
        with sqlite3.connect(path) as db:
            return {name:sorted(list(db.execute(f'SELECT * FROM "{name}"')),key=repr)
                    for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    expected = sql_rows(backup)
    restored = Runtime(restored_settings,accepted_snapshot=AcceptedDataSnapshot(
        restored_cache,source_cache,expected_hash=rt.settings.gamedata_hash))
    try:
        assert sql_rows(restored.database.path) == expected
        assert restored.sync(token)["user"] == after
    finally:
        restored.database.close()


@pytest.mark.parametrize("enemies,stars", [("missing",3),(None,3),([],3),([enemy_row(count=0)],3),
    ([enemy_row(enemy="enemy_other")],3),([enemy_row(kind="HP_ZERO")],3),
    ([enemy_row(kind="DEADLIKE_REACH_EXIT")],3),([enemy_row(flag=True)],3),
    ([enemy_row()],2),([enemy_row()],1)])
def test_only_matching_exit_and_three_stars_qualify(mission_runtime, enemies, stars):
    rt = mission_runtime
    token = login(rt)
    with TestClient(create_game_app(rt)) as client:
        ident = start_task(client,token)
        result = complete(client,token,finish_body(ident,enemies,stars=stars))
        assert result.status_code == 200,result.text
        assert rt.sync(token)["user"]["mainline"]["additionalMission"] == {}
        blocked = claim(client,token,[STAGE])
        assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "MAINLINE_RECORD_MISSION_NOT_COMPLETE"
    with rt.database.transaction(write=False) as session:
        assert session.query(m.MainlineRecordMission).count() == session.query(m.MainlineRecordClaim).count() == 0


@pytest.mark.parametrize("enemies", [[enemy_row(),enemy_row()], [enemy_row(count=True)],
    [enemy_row(count=-1)], [enemy_row(kind=2)], [enemy_row(flag=1)], {}])
def test_malformed_pool_rejects_before_settlement(mission_runtime, enemies):
    rt = mission_runtime
    token = login(rt)
    with TestClient(create_game_app(rt)) as client:
        ident = start_task(client,token)
        before = rt.sync(token)
        result = complete(client,token,finish_body(ident,enemies))
        assert result.status_code == 400 and result.json()["error"]["code"] == "INVALID_MAINLINE_MISSION_COUNTERS"
        assert rt.sync(token) == before
    with rt.database.transaction(write=False) as session:
        assert session.get(m.BattleSession,ident).state == "STARTED"


def test_changed_exit_facts_cannot_upgrade_a_finished_attempt(mission_runtime):
    rt = mission_runtime
    token = login(rt)
    with TestClient(create_game_app(rt)) as client:
        ident = start_task(client,token)
        assert complete(client,token,finish_body(ident,[])).status_code == 200
        before = rt.sync(token)
        retry = complete(client,token,finish_body(ident,[enemy_row()]),key="changed-exit")
        assert retry.status_code == 409 and retry.json()["error"]["code"] == "SETTLEMENT_CONFLICT"
        assert rt.sync(token) == before


def test_legacy_battle_without_task_binding_is_not_backfilled(mission_runtime):
    rt = mission_runtime
    token = login(rt)
    with TestClient(create_game_app(rt)) as client:
        ident = start_task(client,token)
        with rt.database.transaction() as session:
            source = session.get(m.BattleSession,ident)
            source.native_context = {k:v for k,v in source.native_context.items() if k != KEY}
        assert complete(client,token,finish_body(ident,[enemy_row()])).status_code == 200
        assert claim(client,token,[STAGE]).status_code == 409
        assert rt.sync(token)["user"]["mainline"]["additionalMission"] == {}


def test_old_stars_practice_normal_stage_and_other_account_do_not_supply_task(mission_runtime):
    rt = mission_runtime
    with rt.database.transaction() as session:
        session.add(m.StageProgress(account_id=1,stage_id=STAGE,stars=3,clear_count=1,unlocked=True))
        accounts.create_account(session,rt.data,"OtherTaskDoctor")
    token, other = login(rt), login(rt,"OtherTaskDoctor")
    with TestClient(create_game_app(rt)) as client:
        assert claim(client,token,[STAGE]).status_code == 409
        ident = start_task(client,token,usePracticeTicket=1)
        assert complete(client,token,finish_body(ident,[enemy_row()])).status_code == 200
        assert claim(client,token,[STAGE],key="after-practice").status_code == 409
        normal = begin(client,token,{**body(),"stageId":"record_normal"},"normal-start")
        assert normal.status_code == 200,normal.text
        assert complete(client,token,finish_body(normal.json()["battleId"],[enemy_row()],stage="record_normal"),
                        key="normal-finish").status_code == 200
        assert claim(client,token,[STAGE],key="after-normal").status_code == 409
        ident = start_task(client,token,key="real-task")
        assert complete(client,token,finish_body(ident,[enemy_row()]),key="real-finish").status_code == 200
        assert claim(client,other,[STAGE]).status_code == 409
        assert rt.sync(other)["user"]["mainline"]["additionalMission"] == {}


def test_receipt_failure_rolls_back_battle_task_and_reward_transaction(mission_runtime):
    rt = mission_runtime
    token = login(rt)
    with TestClient(create_game_app(rt),raise_server_exceptions=False) as client:
        ident = start_task(client,token)
        before = rt.sync(token)
        def fail_receipt(mapper, connection, target):
            raise RuntimeError("Owned receipt insertion failure")
        event.listen(m.Receipt,"before_insert",fail_receipt)
        try:
            assert complete(client,token,finish_body(ident,[enemy_row()])).status_code == 500
        finally:
            event.remove(m.Receipt,"before_insert",fail_receipt)
        assert rt.sync(token) == before
    with rt.database.transaction(write=False) as session:
        assert session.get(m.BattleSession,ident).state == "STARTED"
        assert session.query(m.MainlineRecordMission).count() == 0


@pytest.mark.parametrize("damage", ["table","binding","facts","source","progress","owner","stars","proof-missing",
    "proof-before-claim","outcome-binding","early-facts"])
def test_damaged_mission_proof_rejects_before_database_changes(mission_runtime, damage):
    rt = mission_runtime
    token = login(rt)
    with TestClient(create_game_app(rt)) as client:
        ident = start_task(client,token)
        assert complete(client,token,finish_body(ident,[enemy_row()])).status_code == 200
        if damage != "proof-before-claim":
            assert claim(client,token,[STAGE]).status_code == 200
    rt.database.close()
    path = rt.database.path
    with sqlite3.connect(path) as db:
        if damage == "table":
            db.execute("DROP TABLE mainline_record_missions")
        elif damage in {"binding","facts","outcome-binding"}:
            value = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?",(ident,)).fetchone()[0])
            if damage == "binding":
                value[KEY]["mission_id"] = "other_mission"
            elif damage == "outcome-binding":
                value.pop("settlement_hash")
            else:
                value[FACTS]["rows"] = []
                value[FACTS_HASH] = "f"*64
            db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?",(json.dumps(value),ident))
        elif damage == "source":
            db.execute("UPDATE mainline_record_missions SET battle_id='missing-battle'")
        elif damage == "progress":
            db.execute("UPDATE stage_progress SET stars=2 WHERE stage_id=?",(STAGE,))
        elif damage == "owner":
            db.execute("UPDATE battle_sessions SET account_id=1234 WHERE id=?",(ident,))
        elif damage == "stars":
            value = json.loads(db.execute("SELECT settlement FROM battle_sessions WHERE id=?",(ident,)).fetchone()[0])
            value["stars"] = 2
            db.execute("UPDATE battle_sessions SET settlement=? WHERE id=?",(json.dumps(value),ident))
        elif damage == "early-facts":
            db.execute("UPDATE battle_sessions SET state='STARTED' WHERE id=?",(ident,))
        else:
            db.execute("DELETE FROM mainline_record_missions")
    before = path.read_bytes()
    with pytest.raises(ValueError):
        Runtime(rt.settings,accepted_snapshot=rt.qa_accepted)
    assert path.read_bytes() == before


def test_additive_0044_migration_keeps_old_rows_without_inferring_tasks(mission_runtime):
    rt = mission_runtime
    rt.database.close()
    path = rt.database.path
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE mainline_record_missions")
        db.execute("UPDATE alembic_version SET version_num=?",(MAINLINE_RECORD_REVISION,))
        old = {n:list(db.execute(f'SELECT * FROM "{n}"')) for n, in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'") if n != "alembic_version"}
    restarted = Runtime(rt.settings,accepted_snapshot=rt.qa_accepted)
    restarted.database.close()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (REVISION,)
        assert db.execute("SELECT COUNT(*) FROM mainline_record_missions").fetchone() == (0,)
        assert all(list(db.execute(f'SELECT * FROM "{name}"')) == rows for name,rows in old.items())


@pytest.mark.parametrize("change,invalid", [("other-stage",True),("duplicate-enemy",True),
    ("not-tough",True),("different-event",False),("missing-description",False)])
def test_mission_catalog_binds_supported_grammar_and_concrete_stage(mission_runtime, change, invalid):
    tables = copy.deepcopy(mission_runtime.qa_tables)
    row = tables["zone_table"]["zoneMetaData"]["ZoneRecordMissionData"][STAGE]
    if change == "other-stage":
        row["templateDesc"] = row["templateDesc"].replace("关卡"+STAGE,"关卡record_easy")
    elif change == "duplicate-enemy":
        row["templateDesc"] = row["templateDesc"].replace(ENEMY,ENEMY+";"+ENEMY)
    elif change == "not-tough":
        tables["stage_table"]["stages"][STAGE]["diffGroup"] = "NORMAL"
    elif change == "different-event":
        row["templateDesc"] = row["templateDesc"].replace("reachExit","differentEvent")
    else:
        row.pop("templateDesc")
    if invalid:
        with pytest.raises(ValueError):
            MainlineRecordCatalog(tables["zone_table"],tables["stage_table"]["stages"])
    else:
        catalog = MainlineRecordCatalog(tables["zone_table"],tables["stage_table"]["stages"])
        assert catalog.missions == {}
        assert catalog.claims[STAGE].mission_id is not None
