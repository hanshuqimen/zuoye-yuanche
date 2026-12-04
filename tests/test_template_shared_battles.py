"""Authored mode contracts for effective forms; no native gameplay claim."""

from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_campaign_battles import begin as campaign_start
from test_campaign_battles import body as campaign_body
from test_campaign_catalog import campaign_tables
from test_character_templates import BASE, PATCH, qualify
from test_crisis_v2_native_battles import source as crisis_tables
from test_crisis_v2_native_battles import start as crisis_start
from test_crisis_v2_snapshots import get as snapshots
from test_module_catalog import write_tables
from test_native_battle_finish import encoded
from test_native_battle_start import login
from test_native_replay import journal, packed
from test_template_formations import body, formation_tables, save

from terralocal.config import Settings
from terralocal.server.domain import accounts, battle_templates, crisis_v2_battles, crisis_v2_snapshots
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.crisis_v2_snapshots import TEMPLATE_CAPTURE_VERSION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def shared_runtime(tmp_path, request):
    mode = getattr(request, "param", "crisis")
    tables = formation_tables()
    if mode == "campaign":
        campaign = campaign_tables()
        tables["gamedata_const"]["initCampaignTotalFee"] = 1200
        for key in ("campaign_table", "building_data"):
            tables[key] = campaign[key]
        tables["campaign_table"]["campaignGroups"]["group_synthetic"].update(startTs=900, endTs=2000)
        tables["stage_table"]["stages"]["camp_synthetic"] = campaign["stage_table"]["stages"]["camp_synthetic"]
    else:
        crisis = crisis_tables()
        for key in ("crisis_v2_table", "crisis_v2_server_table"):
            tables[key] = crisis[key]
        tables["item_table"]["items"]["crisis_coin"] = crisis["item_table"]["items"]["crisis_coin"]
        tables["stage_table"]["stages"].update({key: value for key, value in crisis["stage_table"]["stages"].items()
                                                if key.startswith("test_season_")})
        tables["character_table"][BASE]["profession"] = "WARRIOR"
        tables["char_patch_table"]["patchChars"][PATCH]["profession"] = "MEDIC"
        for season in tables["crisis_v2_server_table"]["seasons"].values():
            for detail in season["info"]["mapDetailDataMap"].values():
                detail["commentDataMap"].update({
                    "medic": {"id": "medic", "condition": "PassWithSpecProf", "paramList": ["MEDIC", "1"], "sortId": 2},
                    "base": {"id": "base", "condition": "PassWithSpecProf", "paramList": ["WARRIOR", "1"], "sortId": 3}})
    source = tmp_path / "source"
    write_tables(source, tables)
    if mode == "crisis":
        (source / "data_version.txt").write_text("authored-crisis-v2-fixture", encoding="utf8")
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1001
        accounts.create_account(session, runtime.data, "Doctor")
        session.get(m.SanityState, 1).current = 60
    qualify(runtime, at=1001)
    token = login(runtime)
    runtime.sync(token)
    yield runtime, token
    runtime.database.close()


def selection():
    return {"map_id": "season_a_p", "squad_id": "0", "slots": body(patch_skill=1)["slots"],
            "rune_slots": ["rune", "second"]}


def clear_request(ident, *, template=PATCH, detailed=True, module="", module_level=0):
    log = journal()
    log["journal"]["metadata"]["stageId"] = "test_season_a_p"
    log["journal"]["squad"][0].update(charInstId=1, tmplId=template, skillIndex=1, skillId="patch_second",
                                    uniequipId=module, uniequipLevel=module_level)
    stats = {"charStats": [], "extraBattleInfo": {"SIMPLE,,COST": 10}}
    if detailed:
        stats["leftHp"] = 3
    result = encoded(ident, login_time=1001, state=3, changes={"stageId": "test_season_a_p"},
                     trace_changes={"stats": stats})
    return result | {"battleLog": packed(log)}


@pytest.mark.parametrize("detailed", [True, False])
def test_crisis_template_clear_effective_profession_history_and_recovery(shared_runtime, tmp_path, detailed):
    runtime, token = shared_runtime
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token, body(patch_skill=1)).status_code == 200
        before = runtime.sync(token)["user"]
        response = crisis_start(client, token, selection())
        assert response.status_code == 200, response.text
        ident = response.json()["battleId"]
        assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        with runtime.database.transaction(write=False) as session:
            parent = session.get(m.BattleSession, ident)
            frozen = deepcopy(parent.native_context["snapshot_squad"])
            assert frozen["version"] == TEMPLATE_CAPTURE_VERSION
            assert frozen["squad"][0]["tmpl"][PATCH]["skillIndex"] == 1
        assert save(client, token, body(current=BASE), seq="later").status_code == 200
        before = runtime.sync(token)["user"]
        result = client.post("/crisisV2/battleFinish", json=clear_request(ident, detailed=detailed),
                             headers={"secret": token, "seqnum": "clear"})
        assert result.status_code == 200, result.text
        assert "medic" in result.json()["commentNew"] and "base" not in result.json()["commentNew"]
        assert apply(before, result.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        history = snapshots(client, token)
        assert history.status_code == 200, history.text
        view = history.json()
        if detailed:
            assert view["simple"] == {}
            shared = view["detail"]["season_a"]["squad"][0]
            assert shared["currentTmpl"] == PATCH and shared["tmpl"][PATCH]["skillIndex"] == 1
            assert shared["tmpl"][PATCH]["skinId"] == PATCH + "#2"
            assert shared["tmpl"][PATCH]["currentEquip"] is None and shared["skillIndex"] == 0
        else:
            assert view["detail"] == {} and view["simple"]["season_a"]["squad"][0]["tmplId"] == PATCH
    archive = backup_existing_save(runtime.settings)
    target = tmp_path / "restore/own.sqlite3"
    recover_backup(runtime.settings, archive["name"], target)
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        with TestClient(create_game_app(cold)) as client:
            recovered = snapshots(client, token, "cold").json()
        assert recovered["simple"] == view["simple"] and recovered["detail"] == view["detail"]
        with cold.database.transaction(write=False) as session:
            assert session.get(m.BattleSession, ident).native_context["snapshot_squad"] == frozen
    finally:
        cold.database.close()


def test_crisis_template_log_conflict_is_atomic(shared_runtime):
    runtime, token = shared_runtime
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token, body(patch_skill=1)).status_code == 200
        response = crisis_start(client, token, selection())
        assert response.status_code == 200, response.text
        ident = response.json()["battleId"]
        before = runtime.sync(token)
        bad = client.post("/crisisV2/battleFinish", json=clear_request(ident, template=BASE),
                          headers={"secret": token, "seqnum": "bad-template"})
        assert bad.status_code == 409, bad.text
        assert runtime.sync(token) == before
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.BattleSession, ident).state == "STARTED"


def test_crisis_template_equipment_is_scoped_and_frozen_in_shared_history(shared_runtime):
    runtime, token = shared_runtime
    # Owned initial gear is an explicit QA prerequisite, not an unlock result.
    with runtime.database.transaction() as session:
        session.add(m.OperatorModule(operator_id=1, module_id="module_patch", unlocked=True, level=1))
    formation = body(patch_skill=1)
    formation["slots"][0]["tmpl"][PATCH]["currentEquip"] = "module_patch"
    payload = selection() | {"slots": formation["slots"]}
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token, formation).status_code == 200
        begun = crisis_start(client, token, payload)
        assert begun.status_code == 200, begun.text
        ident = begun.json()["battleId"]
        result = client.post("/crisisV2/battleFinish", json=clear_request(ident, module="module_patch", module_level=1),
                             headers={"secret": token, "seqnum": "clear-module"})
        assert result.status_code == 200, result.text
        value = snapshots(client, token).json()["detail"]["season_a"]["squad"][0]
        assert value["currentEquip"] is None and "module_patch" not in value["equip"]
        assert value["tmpl"][PATCH]["currentEquip"] == "module_patch"
        assert value["tmpl"][PATCH]["equip"]["module_patch"] == {"locked": False, "level": 1}
        assert "module_patch" not in value["tmpl"][BASE]["equip"]


@pytest.mark.parametrize("damage", ["skin", "growth", "skills", "selector"])
def test_crisis_capture_rehashed_cross_record_conflicts_are_rejected(shared_runtime, damage):
    runtime, token = shared_runtime
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token, body(patch_skill=1)).status_code == 200
        response = crisis_start(client, token, selection())
        assert response.status_code == 200, response.text
    with runtime.database.transaction(write=False) as session:
        parent = crisis_v2_battles._values(session.get(m.BattleSession, response.json()["battleId"]))
    changed = deepcopy(parent)
    member = changed["squad_snapshot"][0]
    if damage == "selector":
        changed["native_context"]["snapshot_squad"]["squad"][0]["currentTmpl"] = BASE
    else:
        frozen = member["templateSnapshot"]
        if damage == "skin":
            frozen["skinId"] = BASE + "#1"
        elif damage == "growth":
            frozen["mainSkillLvl"] = 2
        else:
            frozen["skills"][0]["specializeLevel"] = 1
        changed["native_context"][battle_templates.KEY]["hash"] = fingerprint(changed["squad_snapshot"])
    with pytest.raises(ValueError):
        crisis_v2_snapshots.validate_capture(runtime.data, changed)
    assert parent != changed


@pytest.mark.parametrize("shared_runtime", ["campaign"], indirect=True)
def test_campaign_template_uses_shared_start_and_retains_snapshot_on_abort(shared_runtime):
    runtime, token = shared_runtime
    with TestClient(create_game_app(runtime)) as client:
        assert save(client, token, body(patch_skill=1)).status_code == 200
        payload = campaign_body()
        payload["squad"]["slots"] = body(patch_skill=1)["slots"]
        response = campaign_start(client, token, payload)
        assert response.status_code == 200, response.text
        ident = response.json()["battleId"]
        with runtime.database.transaction(write=False) as session:
            frozen = deepcopy(session.get(m.BattleSession, ident).squad_snapshot)
            assert frozen[0]["tmplId"] == PATCH
        finish = encoded(ident, login_time=1001, state=2, changes={
            "stageId": "camp_synthetic", "interrupt": 1, "giveUp": 0, "percent": 0})
        result = client.post("/campaignV2/battleFinish", json=finish, headers={"secret": token, "seqnum": "abort"})
        assert result.status_code == 200, result.text
    with runtime.database.transaction(write=False) as session:
        row = session.get(m.BattleSession, ident)
        assert row.state == "ABORTED" and row.squad_snapshot == frozen
