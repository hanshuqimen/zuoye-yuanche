"""Authored Crisis/campaign gear flows, independent of native gameplay proof."""

import json
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from test_campaign_battles import begin as campaign_begin
from test_campaign_battles import body as campaign_body
from test_campaign_battles import campaign_journal
from test_campaign_battles import finish as campaign_finish
from test_campaign_catalog import campaign_tables
from test_crisis_v2_clears import request, setup
from test_crisis_v2_native_battles import finish, source, start
from test_crisis_v2_snapshots import get, snapshot, stats
from test_equipment_battles import formation, source_row
from test_equipment_selection import choose
from test_module_catalog import module_table, write_tables
from test_module_unlock import unlock
from test_native_battle_usage import database_rows
from test_native_replay import journal, packed, save

from terralocal.config import Settings
from terralocal.server.domain import accounts, module_equipment
from terralocal.server.gamedata import import_data
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.crisis_v2_snapshots import EQUIPMENT_CAPTURE_VERSION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


def with_equipment(tables):
    gear = module_table()
    gear["missionList"] = {}
    gear["equipDict"]["module_owned"].update(hasUnlockMission=False,missionList=[],
        showEvolvePhase="PHASE_0",showLevel=1,unlockEvolvePhase="PHASE_0",unlockLevel=1,
        uniEquipGetTime=0)
    tables["uniequip_table"] = gear
    tables["favor_table"] = {"maxFavor":20,"favorFrames":[
        {"level":0,"data":{"favorPoint":0,"percent":0,"battlePhase":0}},
        {"level":20,"data":{"favorPoint":20,"percent":100,"battlePhase":50}}]}
    return tables


@pytest.fixture
def crisis_ready(tmp_path):
    runtime, token, payload = setup(tmp_path,tables=with_equipment(source()))
    with TestClient(create_game_app(runtime)) as client:
        assert unlock(client,token).status_code == 200
        assert choose(client,token).status_code == 200
        payload["slots"][0]["currentEquip"] = "module_owned"
        response = client.post("/quest/squadFormation",headers={"secret":token,"seqnum":"crisis-gear"},
            json={"squadId":payload["squad_id"],"changeSkill":False,"slots":payload["slots"]})
        assert response.status_code == 200,response.text
        yield runtime, client, token, payload
    runtime.database.close()


def crisis_request(ident,payload,*,module="module_owned",level=1,iv=b"synthetic-IV-001"):
    body = request(ident,payload,stats=stats(3),iv=iv)
    log = journal()
    log["journal"]["metadata"]["stageId"] = "test_"+payload["map_id"]
    log["journal"]["squad"][0].update(uniequipId=module,uniequipLevel=level)
    body.battleLog = packed(log)
    return body


def test_crisis_gear_snapshot_and_finish_keep_start_level_after_upgrade_and_cold(crisis_ready):
    runtime, client, token, payload = crisis_ready
    begun = start(client,token,payload)
    assert begun.status_code == 200,begun.text
    ident = begun.json()["battleId"]
    frozen = source_row(runtime,ident)
    captured = frozen["context"]["snapshot_squad"]
    assert captured["version"] == EQUIPMENT_CAPTURE_VERSION
    assert captured["squad"][0]["currentEquip"] == "module_owned"
    assert captured["squad"][0]["equip"] == {"module_owned":{"locked":False,"level":1}}
    with runtime.database.transaction() as session:
        session.query(m.OperatorModule).one().level = 2
    assert source_row(runtime,ident) == frozen
    before = runtime.sync(token)["user"]
    response = finish(client,token,crisis_request(ident,payload))
    assert response.status_code == 200,response.text
    assert apply(before,response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    detail = snapshot(get(client,token))["detail"]["season_a"]["squad"][0]
    assert detail["currentEquip"] == "module_owned"
    assert detail["equip"] == {"module_owned":{"locked":False,"level":1}}
    again = finish(client,token,crisis_request(ident,payload,iv=b"synthetic-IV-002"),"repeat-module-finish")
    assert again.status_code == 200,again.text
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        with TestClient(create_game_app(cold)) as current:
            assert snapshot(get(current,token))["detail"]["season_a"]["squad"][0] == detail
        assert source_row(cold,ident) == frozen
    finally:
        cold.database.close()


@pytest.mark.parametrize("module,level",[("",0),("module_owned",0),("module_owned",2),("unknown",1)])
def test_crisis_log_gear_must_match_frozen_selection(crisis_ready,module,level):
    runtime, client, token, payload = crisis_ready
    ident = start(client,token,payload).json()["battleId"]
    before = database_rows(runtime)
    response = finish(client,token,crisis_request(ident,payload,module=module,level=level))
    assert response.status_code == 409,response.text
    assert database_rows(runtime) == before


@pytest.mark.parametrize("damage",["selected-id","selected-level","locked","missing-entry"])
def test_crisis_capture_corruption_rejected_before_writable_start(crisis_ready,monkeypatch,damage):
    runtime, client, token, payload = crisis_ready
    ident = start(client,token,payload).json()["battleId"]
    runtime.database.close()
    path = runtime.database.path
    with closing(sqlite3.connect(path)) as db, db:
        raw = db.execute("SELECT native_context FROM battle_sessions WHERE id=?",(ident,)).fetchone()[0]
        context = json.loads(raw)
        char = context["snapshot_squad"]["squad"][0]
        if damage == "selected-id":
            char["currentEquip"] = None
        elif damage == "selected-level":
            char["equip"]["module_owned"]["level"] = 2
        elif damage == "locked":
            char["equip"]["module_owned"]["locked"] = True
        else:
            char["equip"] = {}
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?",(json.dumps(context),ident))
    before = path.read_bytes()
    writable = []
    monkeypatch.setattr(Database,"initialize",lambda self:writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert writable == [] and path.read_bytes() == before


@pytest.fixture
def campaign_ready(tmp_path):
    tables = with_equipment(campaign_tables())
    tables["campaign_table"]["campaignGroups"]["group_synthetic"].update(
        startTs=1_799_999_900,endTs=1_800_000_500)
    folder = tmp_path/"campaign-source"
    write_tables(folder,tables)
    manifest = import_data(folder,tmp_path/"data/cache")
    settings = Settings(data_dir=tmp_path/"data",gamedata_hash=manifest["hash"],tls=False)
    settings.save()
    runtime = Runtime(settings)
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState,1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session,runtime.data,"CampaignDoctor")
        progress = session.get(m.StageProgress,(1,"test_1"))
        if progress is None:
            progress = m.StageProgress(account_id=1,stage_id="test_1",unlocked=True)
            session.add(progress)
        progress.stars = 1
        token = accounts.login(session,runtime.settings,name="CampaignDoctor")["secret"]
    with TestClient(create_game_app(runtime)) as client:
        assert unlock(client,token).status_code == 200
        assert choose(client,token).status_code == 200
        assert formation(client,token).status_code == 200
        yield runtime, client, token
    runtime.database.close()


def campaign_equipped_body():
    value = campaign_body()
    value["squad"]["slots"][0]["currentEquip"] = "module_owned"
    return value


def test_campaign_equipment_in_start_abort_journal_and_restart(campaign_ready):
    runtime, client, token = campaign_ready
    begun = campaign_begin(client,token,campaign_equipped_body())
    assert begun.status_code == 200,begun.text
    ident = begun.json()["battleId"]
    frozen = source_row(runtime,ident)
    assert frozen["squad"][0]["uniequipId"] == "module_owned"
    assert frozen["context"][module_equipment.KEY]["policy"] == module_equipment.POLICY
    with runtime.database.transaction() as session:
        session.query(m.OperatorModule).one().level = 2
    assert campaign_finish(client,token,ident).status_code == 200
    log = campaign_journal()
    log["journal"]["squad"][0].update(uniequipId="module_owned",uniequipLevel=1)
    wire = packed(log)
    assert save(client,token,ident,wire).status_code == 200
    row = source_row(runtime,ident)
    assert row["squad"] == frozen["squad"]
    assert row["context"]["campaign_journal"]["battleReplay"] == wire
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        with TestClient(create_game_app(cold)) as current:
            assert save(current,token,ident,wire,key="cold-journal").status_code == 200
        assert source_row(cold,ident) == row
    finally:
        cold.database.close()


def test_campaign_changed_equipment_binding_preserves_pending_result(campaign_ready):
    runtime, client, token = campaign_ready
    ident = campaign_begin(client,token,campaign_equipped_body()).json()["battleId"]
    with runtime.database.transaction() as session:
        row = session.get(m.BattleSession,ident)
        row.native_context = {**row.native_context,module_equipment.KEY:{"policy":module_equipment.POLICY,"hash":"0"*64}}
    before = database_rows(runtime)
    response = campaign_finish(client,token,ident)
    assert response.status_code == 503,response.text
    assert database_rows(runtime) == before


def test_explicit_owned_initial_crisis_capture_finish_and_cold(crisis_ready):
    runtime, client, token, payload = crisis_ready
    with runtime.database.transaction() as session:
        session.add(m.OperatorModule(operator_id=1,module_id="module_initial",level=1,unlocked=True))
    assert choose(client,token,"initial-default",equipId="module_initial").status_code == 200
    payload["slots"][0]["currentEquip"] = "module_initial"
    response = client.post("/quest/squadFormation",headers={"secret":token,"seqnum":"initial-crisis-squad"},
        json={"squadId":payload["squad_id"],"changeSkill":False,"slots":payload["slots"]})
    assert response.status_code == 200,response.text
    begun = start(client,token,payload)
    assert begun.status_code == 200,begun.text
    ident = begun.json()["battleId"]
    frozen = source_row(runtime,ident)
    captured = frozen["context"]["snapshot_squad"]["squad"][0]
    assert captured["currentEquip"] == "module_initial"
    assert captured["equip"]["module_initial"] == {"locked":False,"level":1}
    assert captured["equip"]["module_owned"] == {"locked":False,"level":1}
    assert choose(client,token,"back-to-advanced").status_code == 200
    response = finish(client,token,crisis_request(ident,payload,module="module_initial"))
    assert response.status_code == 200,response.text
    detail = snapshot(get(client,token))["detail"]["season_a"]["squad"][0]
    assert detail["currentEquip"] == "module_initial"
    assert detail["equip"] == captured["equip"]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        with TestClient(create_game_app(cold)) as current:
            assert snapshot(get(current,token))["detail"]["season_a"]["squad"][0] == detail
        assert source_row(cold,ident)["squad"] == frozen["squad"]
    finally:
        cold.database.close()


def test_explicit_owned_initial_campaign_start_finish_and_journal(campaign_ready):
    runtime, client, token = campaign_ready
    with runtime.database.transaction() as session:
        session.add(m.OperatorModule(operator_id=1,module_id="module_initial",level=1,unlocked=True))
    assert formation(client,token,"module_initial",key="initial-campaign-squad").status_code == 200
    payload = campaign_equipped_body()
    payload["squad"]["slots"][0]["currentEquip"] = "module_initial"
    begun = campaign_begin(client,token,payload)
    assert begun.status_code == 200,begun.text
    ident = begun.json()["battleId"]
    frozen = source_row(runtime,ident)
    assert frozen["squad"][0]["uniequipId"] == "module_initial"
    assert frozen["squad"][0]["uniequipLevel"] == 1
    assert campaign_finish(client,token,ident).status_code == 200
    log = campaign_journal()
    log["journal"]["squad"][0].update(uniequipId="module_initial",uniequipLevel=1)
    assert save(client,token,ident,packed(log)).status_code == 200
    assert source_row(runtime,ident)["squad"] == frozen["squad"]
