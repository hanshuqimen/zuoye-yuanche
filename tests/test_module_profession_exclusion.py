"""Specified-stage exclusion tasks consume the saved formation and deployment."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH, qualify
from test_module_catalog import write_tables
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, login
from test_native_battle_usage import database_rows
from test_native_replay import save as save_replay
from test_template_battles import logged
from test_template_formations import body as formation_body
from test_template_formations import save as save_formation
from test_template_module_cumulative import start_payload
from test_template_module_cumulative import tables as skill_tables

from terralocal.config import Settings
from terralocal.server.domain import accounts, module_squad_missions
from terralocal.server.domain.context import Context
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime


def tables(actor, selector="MEDIC", *, proxy=False):
    value = skill_tables("EquipmentSkillCast")
    if proxy:
        value["stage_table"]["stages"]["tr_06"] = {
            **deepcopy(value["stage_table"]["stages"]["test_1"]), "stageId": "tr_06", "canBattleReplay": False}
    value["character_table"][BASE]["profession"] = "MEDIC" if actor == BASE else "CASTER"
    value["char_patch_table"]["patchChars"][PATCH]["profession"] = "MEDIC" if actor == PATCH else "CASTER"
    key, module_id = ("module_mission", "module_owned") if actor == BASE else ("patch_task", "module_patch")
    module = value["uniequip_table"]["equipDict"][module_id]
    module.update(unlockLevel=1, itemCost={"1": [{"id": "material", "count": 2, "type": "MATERIAL"}]},
                  unlockFavors={"1": 0})
    value["uniequip_table"]["missionList"][key] = {
        "uniEquipMissionId": key, "uniEquipId": module_id, "template": "EquipmentSquadProEx",
        "paramList": ["3", "test_1", actor, selector], "desc": "Authored exclusion of other declared professions",
        "jumpStageId": "test_1", "uniEquipMissionSort": 2}
    for profession in ("MEDIC", "TANK", "SNIPER"):
        other = "char_other_" + profession.lower()
        value["character_table"][other] = deepcopy(value["character_table"][BASE])
        value["character_table"][other]["profession"] = profession
        value["skin_table"]["charSkins"][other + "#1"] = {
            "skinId": other + "#1", "charId": other, "tmplId": None, "isBuySkin": False, "displaySkin": {}}
        value["skin_table"]["buildinEvolveMap"][other] = {"0": other + "#1"}
        value["charword_table"]["voiceLangDict"][other] = deepcopy(value["charword_table"]["voiceLangDict"][BASE])
        value["charword_table"]["charDefaultTypeDict"][other] = value["charword_table"]["charDefaultTypeDict"][BASE]
    return value


@pytest.fixture(params=[BASE, PATCH])
def profession_task(tmp_path, request):
    parameters = request.param if isinstance(request.param, tuple) else (request.param, "MEDIC")
    actor, selector = parameters[:2]
    proxy = len(parameters) == 3 and parameters[2]
    value = tables(actor, selector, proxy=proxy)
    source = tmp_path / "source"
    write_tables(source, value)
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    runtime.drop_rules = {stage: {"rewards": [], "first_rewards": []} for stage in ("test_1", "test_2")}
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, runtime.data, "Doctor")
        ctx = Context(session, runtime.data, 1)
        others = {profession: ctx.acquire_operator("char_other_" + profession.lower())[0].id
                  for profession in ("MEDIC", "TANK", "SNIPER")}
        op = session.get(m.Operator, 1)
        op.evolve_phase, op.level = 2, 4
        session.get(m.SanityState, 1).current = 200
        session.add(m.InventoryItem(account_id=1, item_id="material", count=20))
        if proxy:
            session.add(m.StageProgress(account_id=1, stage_id="tr_06", stars=2, unlocked=True))
    qualify(runtime, at=1_800_000_000)
    token = login(runtime)
    runtime.sync(token)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(current=actor, patch_skill=1)).status_code == 200
    runtime.profession_test_others = others
    yield runtime, token, actor
    runtime.database.close()


def mission_id(actor):
    return "module_mission" if actor == BASE else "patch_task"


def progress(runtime, token, actor):
    return runtime.sync(token)["user"]["equipment"]["missions"][mission_id(actor)]


def usage(*, deployed=BASE, count=1):
    return {"charStats": [{"Key": {"charId": deployed, "counterType": "SPAWN"}, "Value": count}]}


def settle(client, runtime, token, actor, *, key="stage", stats=None, state=3):
    begun = begin(client, token, start_payload(template=actor), key="start-" + key)
    assert begun.status_code == 200, begun.text
    ident = begun.json()["battleId"]
    before = runtime.sync(token)["user"]
    result = complete(client, token, encoded(ident, state=state,
        trace_changes={"stats": usage() if stats is None else stats}), key="finish-" + key)
    return ident, before, result


def test_owner_is_exempt_from_its_profession_and_completion_survives_cold(profession_task):
    runtime, token, actor = profession_task
    with TestClient(create_game_app(runtime)) as client:
        ident, before, result = settle(client, runtime, token, actor)
        assert result.status_code == 200, result.text
        assert apply(before, result.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        assert progress(runtime, token, actor) == {"value": 1, "target": 1}
    held = deepcopy(runtime.sync(token)["user"])
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == held
        with cold.database.transaction(write=False) as session:
            assert session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).one().battle_id == ident
    finally:
        cold.database.close()


@pytest.mark.parametrize("case", ["absent", "null", "empty", "zero", "foreign", "two-stars", "failure", "skill-only"])
def test_deployment_and_required_star_boundaries(profession_task, case):
    runtime, token, actor = profession_task
    stats, state = usage(), 3
    if case == "absent":
        stats = {}
    elif case == "null":
        stats = {"charStats": None}
    elif case == "empty":
        stats = {"charStats": []}
    elif case == "zero":
        stats = usage(count=0)
    elif case == "foreign":
        stats = usage(deployed="char_other_medic")
    elif case == "two-stars":
        state = 2
    elif case == "failure":
        state = 1
    else:
        stats = {"skillTrigStats": [{"Key": {"charId": actor, "skillId": "skill"}, "Value": 9}]}
    with TestClient(create_game_app(runtime)) as client:
        _, before, result = settle(client, runtime, token, actor, stats=stats, state=state)
        assert result.status_code == 200, result.text
        assert apply(before, result.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    assert progress(runtime, token, actor)["value"] == 0
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count() == 0


@pytest.mark.parametrize("profession,expected", [("MEDIC", 0), ("TANK", 1), ("SNIPER", 1)])
def test_other_member_counts_even_without_deployment(profession_task, profession, expected):
    runtime, token, actor = profession_task
    formation = formation_body(current=actor, patch_skill=1)
    formation["slots"].append({"charInstId": runtime.profession_test_others[profession], "skillIndex": 0, "currentEquip": None})
    payload = start_payload(template=actor)
    payload["squad"]["slots"] = formation["slots"]
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation, seq="extra-member").status_code == 200
        response = begin(client, token, payload)
        assert response.status_code == 200, response.text
        ident = response.json()["battleId"]
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": usage()}))
        assert response.status_code == 200, response.text
    assert progress(runtime, token, actor)["value"] == expected


@pytest.mark.parametrize("profession_task", [(BASE, "MEDIC;TANK"), (PATCH, "MEDIC;TANK")], indirect=True)
def test_every_declared_profession_is_excluded(profession_task):
    test_other_member_counts_even_without_deployment(profession_task, "TANK", 0)


def test_selected_form_is_independent_from_current_role_page(profession_task):
    runtime, token, actor = profession_task
    with TestClient(create_game_app(runtime)) as client:
        changed = client.post("/charBuild/changeCharTemplate", headers={"secret": token, "seqnum": "other-role-selection"},
            json={"charInstId": 1, "templateId": PATCH if actor == BASE else BASE})
        assert changed.status_code == 200, changed.text
        _, _, response = settle(client, runtime, token, actor)
        assert response.status_code == 200, response.text
    assert progress(runtime, token, actor)["value"] == 1


def test_another_selected_form_cannot_complete_the_owners_task(profession_task):
    runtime, token, actor = profession_task
    other = PATCH if actor == BASE else BASE
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(current=other, patch_skill=1), seq="other-form").status_code == 200
        _, _, response = settle(client, runtime, token, other)
        assert response.status_code == 200, response.text
    assert progress(runtime, token, actor)["value"] == 0


def test_legacy_start_is_not_admitted_at_finish(profession_task, monkeypatch):
    runtime, token, actor = profession_task
    with TestClient(create_game_app(runtime)) as client:
        begun = begin(client, token, start_payload(template=actor))
        ident = begun.json()["battleId"]
        with runtime.database.transaction() as session:
            battle = session.get(m.BattleSession, ident)
            context = deepcopy(battle.native_context)
            del context[module_squad_missions.KEY]
            battle.native_context = context
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": usage()}))
        assert response.status_code == 200, response.text
    assert progress(runtime, token, actor)["value"] == 0


def test_concurrent_finish_is_one_completion_and_changed_fact_conflicts(profession_task):
    runtime, token, actor = profession_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        request = encoded(ident, state=3, trace_changes={"stats": usage()})
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda key: complete(client, token, request, key=key), ["finish-a", "finish-b"]))
        assert all(r.status_code == 200 for r in results), [r.text for r in results]
        held = database_rows(runtime)
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": usage(count=2)}), key="changed")
        assert response.status_code == 409 and database_rows(runtime) == held
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count() == 1


def test_response_failure_rolls_back_completion(profession_task, monkeypatch):
    runtime, token, actor = profession_task
    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        original = SyncDataAssembler.assemble
        injected = []
        def fail(assembler):
            if assembler.ctx.session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count():
                injected.append(True)
                raise RuntimeError("Authored late response failure")
            return original(assembler)
        with monkeypatch.context() as local:
            local.setattr(SyncDataAssembler, "assemble", fail)
            response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": usage()}))
        assert injected and response.status_code == 500 and database_rows(runtime) == held
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": usage()})).status_code == 200
    assert progress(runtime, token, actor)["value"] == 1


def test_completion_survives_independent_backup_recovery(profession_task, tmp_path):
    runtime, token, actor = profession_task
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, runtime, token, actor)[2].status_code == 200
    held = database_rows(runtime)
    archive = backup_existing_save(runtime.settings)
    destination = tmp_path / "recovered/owned.sqlite3"
    recover_backup(runtime.settings, archive["name"], destination)
    with sqlite3.connect(destination) as db:
        for name, rows in held.items():
            assert db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() == rows


@pytest.mark.parametrize("damage", ["policy", "profession", "empty", "operator", "stage", "basis", "counter", "event"])
def test_resigned_corruption_is_refused_before_writable_initialization(profession_task, monkeypatch, damage):
    runtime, token, actor = profession_task
    with TestClient(create_game_app(runtime)) as client:
        ident, _, response = settle(client, runtime, token, actor)
        assert response.status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (ident,)).fetchone()[0])
        saved = context[module_squad_missions.KEY]
        entry = saved["value"]["entries"][0]
        old_hash = entry["rule_hash"]
        if damage == "policy":
            saved["value"]["policy"] = "unknown"
        elif damage == "profession":
            saved["value"]["members"][0]["profession"] = "SNIPER"
        elif damage == "empty":
            saved["value"]["entries"] = []
        elif damage == "operator":
            entry["operator_id"] = True
        elif damage == "stage":
            entry["rule"]["parameters"][1] = "test_2"
        elif damage == "basis":
            entry["rule"]["basis"]["level"] = 99
        elif damage == "counter":
            context["usage_stats"]["characters"][0][0] = "char_other_medic"
        else:
            db.execute("UPDATE module_mission_events SET observed_count=2 WHERE mission_id=?", (mission_id(actor),))
        entry["rule_hash"] = fingerprint(entry["rule"])
        if entry["rule_hash"] != old_hash:
            for name in ("module_mission_progress", "module_mission_events"):
                db.execute("UPDATE " + name + " SET rule_hash=? WHERE mission_id=?", (entry["rule_hash"], mission_id(actor)))
        saved["hash"] = fingerprint(saved["value"])
        context["usage_hash"] = fingerprint(context["usage_stats"])
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(context), ident))
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


def test_empty_active_admission_cannot_hide_a_qualified_task(profession_task, monkeypatch):
    runtime, token, actor = profession_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (ident,)).fetchone()[0])
        value = context[module_squad_missions.KEY]
        value["value"]["members"] = []
        value["value"]["entries"] = []
        value["hash"] = fingerprint(value["value"])
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(context), ident))
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


@pytest.mark.parametrize("scenario", ["wrong-stage", "practice", "form-deploy-id", "below-display-phase"])
def test_stage_mode_identity_and_growth_are_not_inferred(profession_task, scenario):
    runtime, token, actor = profession_task
    payload, state_stats = start_payload(template=actor), usage()
    if scenario == "wrong-stage":
        payload["stageId"] = "test_2"
    elif scenario == "practice":
        payload["usePracticeTicket"] = True
    elif scenario == "form-deploy-id":
        state_stats = usage(deployed=PATCH)
    else:
        with runtime.database.transaction() as session:
            op = session.get(m.Operator, 1)
            op.evolve_phase, op.level = 1, 1
    with TestClient(create_game_app(runtime)) as client:
        held = database_rows(runtime)
        response = begin(client, token, payload)
        if scenario == "practice":
            # Native practice is still explicitly unsupported by the adapter;
            # this phase does not turn that guard into a successful clear.
            assert response.status_code == 501 and response.json()["error"]["code"] == "BATTLE_MODE_UNSUPPORTED"
            assert database_rows(runtime) == held
            assert progress(runtime, token, actor)["value"] == 0
            return
        assert response.status_code == 200, response.text
        ident = response.json()["battleId"]
        response = complete(client, token, encoded(ident, state=3,
            changes={"stageId": payload["stageId"]}, trace_changes={"stats": state_stats}))
        assert response.status_code == 200, response.text
    assert progress(runtime, token, actor)["value"] == 0


def test_frozen_growth_and_time_are_used_after_current_state_changes(profession_task):
    runtime, token, actor = profession_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            op = session.get(m.Operator, 1)
            op.evolve_phase, op.level = 1, 1
            session.get(m.ServerClockState, 1).fixed_at = 1_650_000_000
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": usage()}))
        assert response.status_code == 200, response.text
    assert progress(runtime, token, actor)["value"] == 1
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert progress(cold, token, actor)["value"] == 1
    finally:
        cold.database.close()


def test_later_clear_keeps_the_first_completion_source(profession_task):
    runtime, token, actor = profession_task
    with TestClient(create_game_app(runtime)) as client:
        first, _, response = settle(client, runtime, token, actor, key="first")
        assert response.status_code == 200
        second, _, response = settle(client, runtime, token, actor, key="later")
        assert response.status_code == 200 and second != first
    with runtime.database.transaction(write=False) as session:
        row = session.query(m.ModuleMissionProgress).filter_by(mission_id=mission_id(actor)).one()
        assert row.progress == 1 and row.battle_id == first
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count() == 1


@pytest.mark.parametrize("profession_task", [pytest.param((BASE, "MEDIC", True), id=BASE),
                                           pytest.param((PATCH, "MEDIC", True), id=PATCH)], indirect=True)
def test_proxy_admits_recorded_form_instead_of_current_saved_squad(profession_task):
    runtime, token, actor = profession_task
    with TestClient(create_game_app(runtime)) as client:
        first, _, response = settle(client, runtime, token, actor, stats=usage(count=0))
        assert response.status_code == 200 and progress(runtime, token, actor)["value"] == 0
        replay = logged(template=actor, skill="skill" if actor == BASE else "patch_second", index=0 if actor == BASE else 1)
        response = save_replay(client, token, first, replay)
        assert response.status_code == 200, response.text
        other = PATCH if actor == BASE else BASE
        assert save_formation(client, token, formation_body(current=other, patch_skill=1), seq="edit-away").status_code == 200
        payload = start_payload(template=actor)
        payload["isReplay"], payload["squad"]["name"] = True, None
        response = begin(client, token, payload, key="proxy-start")
        assert response.status_code == 200, response.text
        proxy = response.json()["battleId"]
        response = complete(client, token, encoded(proxy, state=3, trace_changes={"stats": usage()}), key="proxy-finish")
        assert response.status_code == 200, response.text
    with runtime.database.transaction(write=False) as session:
        battle = session.get(m.BattleSession, proxy)
        assert battle.native_context["formation_mode"] == "AUTO_BATTLE"
        assert battle.native_context["replay_source_battle_id"] == first
        assert battle.squad_snapshot[0]["tmplId"] == actor
        row = session.query(m.ModuleMissionProgress).filter_by(mission_id=mission_id(actor)).one()
        assert row.progress == 1 and row.battle_id == proxy


def test_foreign_account_cannot_complete_an_admitted_task(profession_task):
    runtime, token, actor = profession_task
    with runtime.database.transaction() as session:
        other = accounts.create_account(session, runtime.data, "OtherQA")
        other_auth = accounts.login(session, runtime.settings, name=other.name)
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        response = complete(client, other_auth["secret"], encoded(ident, state=3, trace_changes={"stats": usage()}))
        assert response.status_code == 404, response.text
        assert database_rows(runtime) == held
    assert progress(runtime, token, actor)["value"] == 0


@pytest.mark.parametrize("profession_task", [pytest.param((BASE, "UNRESOLVED"), id=BASE),
                                           pytest.param((PATCH, "UNRESOLVED"), id=PATCH)], indirect=True)
def test_unknown_profession_rule_refuses_start_without_a_charge(profession_task):
    runtime, token, actor = profession_task
    held = database_rows(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response = begin(client, token, start_payload(template=actor))
    assert response.status_code == 503 and response.json()["error"]["code"] == "INVALID_MODULE_SQUAD_STATE"
    assert database_rows(runtime) == held
