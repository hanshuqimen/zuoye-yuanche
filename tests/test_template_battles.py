"""Owned template squads, frozen starts and template-bound native journals."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH
from test_character_templates import change as change_template
from test_module_catalog import write_tables
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin
from test_native_battle_start import body as start_body
from test_native_battle_usage import database_rows
from test_native_replay import journal, load, packed
from test_native_replay import save as save_replay
from test_template_formations import body as formation_body
from test_template_formations import formation_tables, ready
from test_template_formations import save as save_formation

from terralocal.config import Settings
from terralocal.server.api.schemas import SquadSlot
from terralocal.server.domain import accounts, battle, battle_templates
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.battles import StartRequest
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def template_battle_runtime(tmp_path, request):
    tables = formation_tables()
    if getattr(request, "param", None) == "advanced":
        tables["uniequip_table"]["equipDict"]["module_patch"]["type"] = "ADVANCED"
    for stage in tables["stage_table"]["stages"].values():
        stage.update(stageType="MAIN", difficulty="NORMAL", diffGroup="NONE", apProtectTimes=0,
                     isPredefined=False, isHardPredefined=False, isStagePatch=False)
    tables["stage_table"]["apProtectZoneInfo"] = {}
    tables["stage_table"]["stages"]["tr_06"] = {
        **deepcopy(tables["stage_table"]["stages"]["test_1"]), "stageId": "tr_06", "canBattleReplay": False}
    source = tmp_path / "source"
    write_tables(source, tables)
    manifest = import_data(source, tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    runtime.drop_rules = {key: {"rewards": [], "first_rewards": []} for key in ("test_1", "test_2")}
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 30
        accounts.create_account(session, runtime.data, "Doctor")
        session.get(m.SanityState, 1).current = 60
        session.add(m.StageProgress(account_id=1, stage_id="tr_06", stars=2, unlocked=True))
    yield runtime
    runtime.database.close()


def request(*, current=PATCH, skill=1):
    value = start_body()
    value["squad"]["slots"] = formation_body(current=current, patch_skill=skill)["slots"]
    return value


def test_template_native_start_finish_and_immutable_selected_form(template_battle_runtime):
    runtime, token = template_battle_runtime, ready(template_battle_runtime)
    formation = formation_body(patch_skill=1)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation).status_code == 200
        before = runtime.sync(token)["user"]
        response = begin(client, token, request())
        assert response.status_code == 200, response.text
        source_id = response.json()["battleId"]
        assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        with runtime.database.transaction(write=False) as session:
            source = session.get(m.BattleSession, source_id)
            member = deepcopy(source.squad_snapshot[0])
            assert member["charId"] == BASE and member["tmplId"] == PATCH and member["skillIndex"] == 1
            assert member["templateSnapshot"]["skinId"] == PATCH + "#2"
            assert [row["skillId"] for row in member["templateSnapshot"]["skills"]] == ["patch_skill", "patch_second"]
        assert save_formation(client, token, formation_body(current=BASE), seq="later-squad").status_code == 200
        finished = complete(client, token, encoded(source_id, login_time=30, state=3))
        assert finished.status_code == 200, finished.text
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, source_id)
        assert source.state == "FINISHED" and source.squad_snapshot[0] == member


def logged(*, module="", level=0, template=PATCH, skill="patch_second", index=1):
    value = journal()
    value["journal"]["squad"][0].update(tmplId=template, skillId=skill, skillIndex=index,
                                         uniequipId=module, uniequipLevel=level)
    return packed(value)


def test_template_replay_keeps_identity_but_uses_current_owned_growth(template_battle_runtime):
    runtime, token = template_battle_runtime, ready(template_battle_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(patch_skill=1)).status_code == 200
        first = begin(client, token, request()).json()["battleId"]
        assert complete(client, token, encoded(first, login_time=30, state=3)).status_code == 200
        replay = logged()
        assert save_replay(client, token, first, replay).status_code == 200
        assert load(client, token).json()["battleReplay"] == replay
        with runtime.database.transaction(write=False) as session:
            original = deepcopy(session.get(m.BattleSession, first).squad_snapshot)
        assert save_formation(client, token, formation_body(current=BASE), seq="edit-away").status_code == 200
    with runtime.database.transaction() as session:
        session.get(m.Operator, 1).level = 2  # Authored current-growth QA precondition.
        session.query(m.OperatorSkill).filter_by(operator_id=1, skill_id="patch_second").one().mastery = 2
    runtime.database.close()
    cold = Runtime(runtime.settings)
    cold.drop_rules = runtime.drop_rules
    try:
        payload = request()
        payload["isReplay"], payload["squad"]["name"] = 1, None
        with TestClient(create_game_app(cold)) as client:
            response = begin(client, token, payload, key="proxy-start")
            assert response.status_code == 200, response.text
        with cold.database.transaction(write=False) as session:
            source = session.get(m.BattleSession, response.json()["battleId"])
            assert source.native_context["replay_source_battle_id"] == first
            member = source.squad_snapshot[0]
            assert member["tmplId"] == PATCH and member["level"] == 2
            assert member["templateSnapshot"]["skills"][1]["specializeLevel"] == 2
            assert session.get(m.BattleSession, first).squad_snapshot == original
    finally:
        cold.database.close()


@pytest.mark.parametrize("template_battle_runtime", ["advanced"], indirect=True)
def test_template_replay_preserves_recorded_equipment_level(template_battle_runtime):
    runtime, token = template_battle_runtime, ready(template_battle_runtime)
    with runtime.database.transaction() as session:
        session.add(m.OperatorModule(operator_id=1, module_id="module_patch", unlocked=True, level=1))
    formation = formation_body(patch_skill=1)
    formation["slots"][0]["tmpl"][PATCH]["currentEquip"] = "module_patch"
    start = request()
    start["squad"]["slots"] = formation["slots"]
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation).status_code == 200
        response = begin(client, token, start)
        assert response.status_code == 200, response.text
        first = response.json()["battleId"]
        assert complete(client, token, encoded(first, login_time=30, state=3)).status_code == 200
        assert save_replay(client, token, first, logged(module="module_patch", level=1)).status_code == 200
        with runtime.database.transaction() as session:
            session.query(m.OperatorModule).filter_by(operator_id=1, module_id="module_patch").one().level = 3
        start["isReplay"] = 1
        response = begin(client, token, start, key="proxy-gear")
        assert response.status_code == 200, response.text
    with runtime.database.transaction(write=False) as session:
        for ident in (first, response.json()["battleId"]):
            source = session.get(m.BattleSession, ident)
            assert source.squad_snapshot[0]["uniequipLevel"] == 1
            assert source.native_context["equipment_snapshot"]["policy"].endswith("v3")


@pytest.mark.parametrize("damage", ["selected-template", "active-skill", "inactive-skill", "equipment"])
def test_template_start_rejects_unsaved_selections_without_charges(template_battle_runtime, damage):
    runtime, token = template_battle_runtime, ready(template_battle_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(patch_skill=1)).status_code == 200
        payload = request()
        slot = payload["squad"]["slots"][0]
        if damage == "selected-template":
            slot["currentTmpl"] = BASE
        elif damage == "active-skill":
            slot["tmpl"][PATCH]["skillIndex"] = 0
        elif damage == "inactive-skill":
            slot["tmpl"][BASE]["skillIndex"] = 1
        else:
            slot["tmpl"][PATCH]["currentEquip"] = "module_patch"
        before = runtime.sync(token)
        response = begin(client, token, payload)
        assert response.status_code == 409, response.text
        assert runtime.sync(token) == before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.BattleSession).count() == 0


def test_base_template_squad_is_independent_from_role_page_selector(template_battle_runtime):
    runtime, token = template_battle_runtime, ready(template_battle_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert change_template(client, token).status_code == 200
        assert save_formation(client, token, formation_body(current=BASE)).status_code == 200
        response = begin(client, token, request(current=BASE, skill=0))
        assert response.status_code == 200, response.text
    with runtime.database.transaction(write=False) as session:
        member = session.get(m.BattleSession, response.json()["battleId"]).squad_snapshot[0]
        assert member["tmplId"] == BASE and member["templateSnapshot"]["skinId"] == BASE + "#1"
        assert [skill["skillId"] for skill in member["templateSnapshot"]["skills"]] == ["skill", "base_second"]
        assert session.get(m.Operator, 1).current_template == PATCH


def test_legacy_native_start_receipt_keeps_original_plain_slot_hash(template_battle_runtime):
    runtime, token = template_battle_runtime, ready(template_battle_runtime)
    payload = start_body()
    # Independent pre-extension three-field slot normalization. In particular,
    # this does not use the new NativeSquadSlot.wire implementation.
    command = {**StartRequest.model_validate(payload).model_dump(exclude={"squad"}),
               "squad": {**payload["squad"], "slots": [SquadSlot.model_validate(slot).model_dump()
                                                       if slot else None for slot in payload["squad"]["slots"]]}}
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, {"squadId": "0", "changeSkill": 0,
                                             "slots": payload["squad"]["slots"]}).status_code == 200
        first = runtime.mutate(token, None, "old-start", "native-battle-start", command,
            lambda ctx: battle.native_start(ctx, "test_1", "0", command["squad"]["slots"], drop_rules=runtime.drop_rules))
        before = database_rows(runtime)
        repeated = begin(client, token, payload, key="old-start")
        assert repeated.status_code == 200 and repeated.json() == first
        assert database_rows(runtime) == before


def test_concurrent_template_start_has_one_snapshot_and_charge(template_battle_runtime):
    runtime, token = template_battle_runtime, ready(template_battle_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(patch_skill=1)).status_code == 200
        before = runtime.sync(token)["user"]["status"]["ap"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(lambda _: begin(client, token, request()), range(4)))
        assert all(response.status_code == 200 and response.json() == responses[0].json() for response in responses)
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.BattleSession).count() == 1
        source = session.query(m.BattleSession).one()
        assert source.squad_snapshot[0]["tmplId"] == PATCH
        assert session.get(m.SanityState, 1).current == before - source.sanity_cost


def test_template_start_late_response_failure_rolls_back_every_write(template_battle_runtime, monkeypatch):
    runtime, token = template_battle_runtime, ready(template_battle_runtime)
    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        assert save_formation(client, token, formation_body(patch_skill=1)).status_code == 200
        before = database_rows(runtime)
        original = SyncDataAssembler.assemble

        def fail_after_start(self):
            if self.ctx.session.query(m.BattleSession).count():
                raise RuntimeError("Authored failure after battle snapshot, AP and admission writes")
            return original(self)

        monkeypatch.setattr(SyncDataAssembler, "assemble", fail_after_start)
        response = begin(client, token, request())
        assert response.status_code == 500
    assert database_rows(runtime) == before


@pytest.mark.parametrize("damage", ["identity", "skill", "equipment"])
def test_template_replay_conflicts_preserve_existing_record(template_battle_runtime, damage):
    runtime, token = template_battle_runtime, ready(template_battle_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(patch_skill=1)).status_code == 200
        ident = begin(client, token, request()).json()["battleId"]
        assert complete(client, token, encoded(ident, login_time=30, state=3)).status_code == 200
        assert save_replay(client, token, ident, logged()).status_code == 200
        before = database_rows(runtime)
        bad = logged(template=BASE) if damage == "identity" else (
            logged(skill="skill") if damage == "skill" else logged(module="module_patch", level=1))
        response = client.post("/quest/saveBattleReplay", json={"battleId": ident, "battleReplay": bad},
                               headers={"secret": token, "seqnum": "conflicting-journal"})
        assert response.status_code == 409, response.text
        assert database_rows(runtime) == before and load(client, token).json()["battleReplay"] == logged()


@pytest.mark.parametrize("damage", ["marker", "policy", "data-hash", "unknown-template", "wrong-skin", "skill-id",
                                   "mastery", "index", "growth", "ownership", "foreign-account"])
def test_template_battle_corruption_is_rejected_before_writable_start(template_battle_runtime, monkeypatch, damage):
    runtime, token = template_battle_runtime, ready(template_battle_runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(patch_skill=1)).status_code == 200
        first = begin(client, token, request()).json()["battleId"]
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        row = db.execute("SELECT squad_snapshot,native_context FROM battle_sessions WHERE id=?", (first,)).fetchone()
        squad, context = json.loads(row[0]), json.loads(row[1])
        member = squad[0]
        if damage == "marker":
            del context[battle_templates.KEY]
        elif damage == "policy":
            context[battle_templates.KEY]["policy"] = "unknown-policy"
        elif damage == "data-hash":
            member["templateSnapshot"]["data_hash"] = "0" * 64
        elif damage == "unknown-template":
            member["tmplId"] = "unknown-template"
        elif damage == "wrong-skin":
            member["templateSnapshot"]["skinId"] = BASE + "#1"
        elif damage == "skill-id":
            member["templateSnapshot"]["skills"][1]["skillId"] = "skill"
        elif damage == "mastery":
            member["templateSnapshot"]["skills"][1]["specializeLevel"] = True
        elif damage == "index":
            member["skillIndex"] = 2
        elif damage == "growth":
            member["level"] = 9999
        elif damage == "ownership":
            db.execute("UPDATE squad_slots SET template_state=NULL")
            db.execute("DELETE FROM operator_templates")
        else:
            db.execute("UPDATE battle_sessions SET account_id=999")
        if damage not in {"marker", "policy"}:
            context[battle_templates.KEY]["hash"] = fingerprint(squad)
        # Also rehash other envelopes: semantic validation must survive a
        # recalculated plain checksum, not merely detect stale hashes.
        for key in ("module_mission_admission", "module_cumulative_admission"):
            context[key]["value"]["formation_hash"] = fingerprint(squad)
            context[key]["hash"] = fingerprint(context[key]["value"])
        db.execute("UPDATE battle_sessions SET squad_snapshot=?,native_context=? WHERE id=?",
                   (json.dumps(squad), json.dumps(context), first))
    held = runtime.settings.database_path.read_bytes()
    writable = []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError, match="形态战斗"):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held
