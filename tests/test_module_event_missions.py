"""Owned, pinned death-detail tasks consume only their admitted event keys."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from test_character_templates import BASE, PATCH, qualify
from test_module_catalog import write_tables
from test_module_profession_exclusion import mission_id, progress
from test_module_profession_exclusion import tables as profession_tables
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, login
from test_native_battle_usage import database_rows
from test_native_replay import save as save_replay
from test_template_battles import logged
from test_template_formations import body as formation_body
from test_template_formations import save as save_formation
from test_template_module_cumulative import start_payload

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.domain import module_event_missions as events
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime


def event_key(actor):
    return "DEATHDETAIL," + actor + ",enemy_synthetic"


@pytest.fixture(params=[BASE, PATCH])
def event_task(tmp_path, request):
    parameters = request.param if isinstance(request.param, tuple) else (request.param, event_key(request.param))
    actor, key = parameters[:2]
    proxy = len(parameters) == 3 and parameters[2]
    value = profession_tables(actor, proxy=proxy)
    row = value["uniequip_table"]["missionList"][mission_id(actor)]
    row.update(template="EquipmentEventStageMore", paramList=["3", "test_1", actor, key, "2"],
               desc="Authored non-assist owner deployment and two exact death-detail events")
    write_tables(tmp_path / "source", value)
    manifest = import_data(tmp_path / "source", tmp_path / "data/cache")
    settings = Settings(data_dir=tmp_path / "data", gamedata_hash=manifest["hash"], tls=False)
    settings.save()
    runtime = Runtime(settings)
    runtime.drop_rules = {stage: {"rewards": [], "first_rewards": []} for stage in ("test_1", "test_2")}
    with runtime.database.transaction() as session:
        clock = session.get(m.ServerClockState, 1)
        clock.mode, clock.fixed_at = "fixed", 1_800_000_000
        accounts.create_account(session, runtime.data, "Doctor")
        op = session.get(m.Operator, 1)
        op.evolve_phase, op.level = 2, 4
        session.get(m.SanityState, 1).current = 200
        if proxy:
            session.add(m.StageProgress(account_id=1, stage_id="tr_06", stars=2, unlocked=True))
    qualify(runtime, at=1_800_000_000)
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(current=actor, patch_skill=1)).status_code == 200
    yield runtime, token, actor, key
    runtime.database.close()


def stats(key, count=2):
    return {"charStats": [{"Key": {"charId": BASE, "counterType": "SPAWN"}, "Value": 1}],
            "extraBattleInfo": [{"Key": key, "Value": count}]}


def settle(client, runtime, token, actor, telemetry, *, name="event", state=3, stage="test_1"):
    payload = start_payload(template=actor)
    payload["stageId"] = stage
    response = begin(client, token, payload, key="start-" + name)
    assert response.status_code == 200, response.text
    ident = response.json()["battleId"]
    before = runtime.sync(token)["user"]
    response = complete(client, token, encoded(ident, state=state, changes={"stageId": stage},
        trace_changes={"stats": telemetry}), key="finish-" + name)
    return ident, before, response


def test_exact_death_detail_and_selected_form_survive_cold(event_task):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        ident, before, response = settle(client, runtime, token, actor, stats(key))
        assert response.status_code == 200, response.text
        assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
        assert progress(runtime, token, actor) == {"value": 1, "target": 1}
    held = deepcopy(runtime.sync(token)["user"])
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == held
        with cold.database.transaction(write=False) as session:
            event = session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).one()
            assert event.battle_id == ident and event.observed_count == 2
    finally:
        cold.database.close()


@pytest.mark.parametrize("case", ["absent", "null", "empty", "zero", "below", "enemy", "other-form", "kill-count",
                                  "no-deploy", "form-deploy", "two-stars", "failure", "stage", "runtime-pool"])
def test_incomplete_or_unrelated_facts_never_credit(event_task, case):
    runtime, token, actor, key = event_task
    telemetry, state, stage = stats(key), 3, "test_1"
    if case == "absent":
        telemetry.pop("extraBattleInfo")
    elif case == "null":
        telemetry["extraBattleInfo"] = None
    elif case == "empty":
        telemetry["extraBattleInfo"] = []
    elif case in {"zero", "below"}:
        telemetry["extraBattleInfo"][0]["Value"] = 0 if case == "zero" else 1
    elif case in {"enemy", "other-form", "kill-count"}:
        telemetry["extraBattleInfo"][0]["Key"] = {"enemy": key + "_wrong",
            "other-form": event_key(PATCH if actor == BASE else BASE), "kill-count": "KILL_COUNT," + actor}[case]
    elif case == "no-deploy":
        telemetry["charStats"] = []
    elif case == "form-deploy":
        telemetry["charStats"][0]["Key"]["charId"] = PATCH
    elif case == "two-stars":
        state = 2
    elif case == "failure":
        state = 1
    elif case == "stage":
        stage = "test_2"
    else:
        telemetry["extraBattleInfoStats"] = telemetry.pop("extraBattleInfo")
    with TestClient(create_game_app(runtime)) as client:
        _, before, response = settle(client, runtime, token, actor, telemetry, state=state, stage=stage)
        assert response.status_code == 200, response.text
        assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    assert progress(runtime, token, actor)["value"] == 0
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count() == 0


@pytest.mark.parametrize("event_task", [(BASE, "DEATHDETAIL,skill_alias"), (PATCH, "DEATHDETAIL,skill_alias")], indirect=True)
def test_override_suffix_is_matched_literally(event_task):
    test_exact_death_detail_and_selected_form_survive_cold(event_task)


@pytest.mark.parametrize("event_task", [(BASE, "SIMPLE,enemy_synthetic,unknown_event"),
                                       (PATCH, "SIMPLE,*,unknown_event")], indirect=True)
def test_simple_is_not_guessed_from_the_death_detail_rule(event_task):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        ident, _, response = settle(client, runtime, token, actor, stats(key))
        assert response.status_code == 200
    assert progress(runtime, token, actor)["value"] == 0
    with runtime.database.transaction(write=False) as session:
        context = session.get(m.BattleSession, ident).native_context
        assert not context[events.KEY]["value"]["entries"] and events.FACTS not in context


@pytest.mark.parametrize("damage", ["boolean", "duplicate", "negative", "too-many"])
def test_malformed_pool_rolls_back_every_write(event_task, damage):
    runtime, token, actor, key = event_task
    telemetry = stats(key)
    if damage == "boolean":
        telemetry["extraBattleInfo"][0]["Value"] = True
    elif damage == "duplicate":
        telemetry["extraBattleInfo"] *= 2
    elif damage == "negative":
        telemetry["extraBattleInfo"][0]["Value"] = -1
    else:
        telemetry["extraBattleInfo"] *= 4097
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": telemetry}))
        assert response.status_code == 400 and response.json()["error"]["code"] == "INVALID_BATTLE_EVENT_STATS"
        assert database_rows(runtime) == held


def test_concurrency_retry_privacy_and_conflict(event_task):
    runtime, token, actor, key = event_task
    telemetry = stats(key)
    telemetry["extraBattleInfo"].append({"Key": "unrelated-private-fact", "Value": 29})
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        payload = encoded(ident, state=3, trace_changes={"stats": telemetry})
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(lambda seq: complete(client, token, payload, key=seq), ["finish-a", "finish-b"]))
        assert all(r.status_code == 200 for r in result), [r.text for r in result]
        equivalent = stats(key)
        equivalent["extraBattleInfo"] = {key: 2, "another-ignored-fact": 5}
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": equivalent}), key="equivalent")
        assert response.status_code == 200, response.text
        held = database_rows(runtime)
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(key, 3)}), key="conflict")
        assert response.status_code == 409 and database_rows(runtime) == held
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, ident)
        assert source.native_context[events.FACTS]["values"] == [[key, 2]]
        assert "unrelated-private-fact" not in str(source.native_context)
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count() == 1


def test_late_response_failure_rolls_back_event_and_battle(event_task, monkeypatch):
    runtime, token, actor, key = event_task
    injected, original = [], SyncDataAssembler.assemble

    def fail(assembler):
        if assembler.ctx.session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count():
            injected.append(True)
            raise RuntimeError("Authored late event response failure")
        return original(assembler)

    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        with monkeypatch.context() as local:
            local.setattr(SyncDataAssembler, "assemble", fail)
            response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(key)}))
        assert injected and response.status_code == 500 and database_rows(runtime) == held
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(key)})).status_code == 200
    assert progress(runtime, token, actor)["value"] == 1


def test_cold_backup_contains_identical_rows(event_task, tmp_path):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, runtime, token, actor, stats(key))[2].status_code == 200
    held = database_rows(runtime)
    archive = backup_existing_save(runtime.settings)
    target = tmp_path / "restored/owned.sqlite3"
    recover_backup(runtime.settings, archive["name"], target)
    with sqlite3.connect(target) as db:
        for table, rows in held.items():
            assert db.execute('SELECT * FROM "' + table + '" ORDER BY rowid').fetchall() == rows


@pytest.mark.parametrize("damage", ["policy", "empty", "owner", "stage", "basis", "literal", "counter", "keys", "observed"])
def test_resigned_corruption_is_rejected_before_initialization(event_task, damage, monkeypatch):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        ident, _, response = settle(client, runtime, token, actor, stats(key))
        assert response.status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (ident,)).fetchone()[0])
        saved = context[events.KEY]
        entry, old_hash = saved["value"]["entries"][0], saved["value"]["entries"][0]["rule_hash"]
        if damage == "policy":
            saved["value"]["policy"] = "unknown"
        elif damage == "empty":
            saved["value"]["entries"] = []
        elif damage == "owner":
            entry["operator_id"] = True
        elif damage == "stage":
            entry["rule"]["parameters"][1] = "test_2"
        elif damage == "basis":
            entry["rule"]["basis"]["level"] = 99
        elif damage == "literal":
            entry["rule"]["parameters"][3] += "_wrong"
        elif damage == "counter":
            context[events.FACTS]["values"][0][1] = 1
        elif damage == "keys":
            context[events.FACTS]["keys"] = [key + "_wrong"]
        else:
            db.execute("UPDATE module_mission_events SET observed_count=3 WHERE mission_id=?", (mission_id(actor),))
        entry["rule_hash"] = fingerprint(entry["rule"])
        if old_hash != entry["rule_hash"]:
            for table in ("module_mission_progress", "module_mission_events"):
                db.execute("UPDATE " + table + " SET rule_hash=? WHERE mission_id=?", (entry["rule_hash"], mission_id(actor)))
        saved["hash"] = fingerprint(saved["value"])
        context[events.FACTS_HASH] = fingerprint(context[events.FACTS])
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(context), ident))
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


def test_active_empty_admission_cannot_hide_task(event_task, monkeypatch):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (ident,)).fetchone()[0])
        value = context[events.KEY]["value"]
        value["entries"], value["members"] = [], []
        context[events.KEY]["hash"] = fingerprint(value)
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(context), ident))
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


def test_old_start_does_not_backfill_and_plain_rest_finish_stays_unknown(event_task):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            source = session.get(m.BattleSession, ident)
            source.native_context = {k: v for k, v in source.native_context.items() if k != events.KEY}
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(key)})).status_code == 200
        ident = begin(client, token, start_payload(template=actor), key="plain-start").json()["battleId"]
        response = client.post("/local/v1/battle/finish", headers={"secret": token, "seqnum": "plain-finish"},
                               json={"battleId": ident, "stars": 3})
        assert response.status_code == 200, response.text
        held = database_rows(runtime)
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(key)}), key="after-plain")
        assert response.status_code == 409 and database_rows(runtime) == held
    assert progress(runtime, token, actor)["value"] == 0
    held = runtime.sync(token)["user"]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == held
    finally:
        cold.database.close()


def test_selected_form_is_independent_of_role_page_and_later_clears(event_task):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        response = client.post("/charBuild/changeCharTemplate", headers={"secret": token, "seqnum": "role-page"},
                               json={"charInstId": 1, "templateId": PATCH if actor == BASE else BASE})
        assert response.status_code == 200
        first, _, response = settle(client, runtime, token, actor, stats(key))
        assert response.status_code == 200
        second, _, response = settle(client, runtime, token, actor, stats(key), name="second")
        assert response.status_code == 200 and first != second
    with runtime.database.transaction(write=False) as session:
        row = session.query(m.ModuleMissionProgress).filter_by(mission_id=mission_id(actor)).one()
        assert row.progress == 1 and row.battle_id == first
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count() == 1


def test_wrong_selected_form_and_below_growth_do_not_admit(event_task):
    runtime, token, actor, key = event_task
    other = PATCH if actor == BASE else BASE
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(current=other, patch_skill=1), seq="wrong-form").status_code == 200
        assert settle(client, runtime, token, other, stats(key), name="wrong-form")[2].status_code == 200
        assert progress(runtime, token, actor)["value"] == 0
        assert save_formation(client, token, formation_body(current=actor, patch_skill=1), seq="right-form").status_code == 200
        with runtime.database.transaction() as session:
            op = session.get(m.Operator, 1)
            op.evolve_phase, op.level = 1, 1
        assert settle(client, runtime, token, actor, stats(key), name="low-growth")[2].status_code == 200
    assert progress(runtime, token, actor)["value"] == 0


def test_growth_and_clock_are_frozen_at_start(event_task):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            op = session.get(m.Operator, 1)
            op.evolve_phase, op.level = 1, 1
            session.get(m.ServerClockState, 1).fixed_at = 1_650_000_000
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(key)}))
        assert response.status_code == 200, response.text
    assert progress(runtime, token, actor)["value"] == 1
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert progress(cold, token, actor)["value"] == 1
    finally:
        cold.database.close()


@pytest.mark.parametrize("event_task", [(BASE, event_key(BASE), True), (PATCH, event_key(PATCH), True)], indirect=True)
def test_saved_proxy_form_is_admitted_independently(event_task):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        first, _, response = settle(client, runtime, token, actor, stats(key, 0), name="record")
        assert response.status_code == 200
        replay = logged(template=actor, skill="skill" if actor == BASE else "patch_second", index=0 if actor == BASE else 1)
        assert save_replay(client, token, first, replay).status_code == 200
        other = PATCH if actor == BASE else BASE
        assert save_formation(client, token, formation_body(current=other, patch_skill=1), seq="edit-away").status_code == 200
        payload = start_payload(template=actor)
        payload["isReplay"], payload["squad"]["name"] = True, None
        response = begin(client, token, payload, key="proxy-start")
        assert response.status_code == 200, response.text
        ident = response.json()["battleId"]
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(key)}), key="proxy-finish")
        assert response.status_code == 200, response.text
    assert progress(runtime, token, actor)["value"] == 1
    with runtime.database.transaction(write=False) as session:
        source = session.get(m.BattleSession, ident)
        assert source.native_context["formation_mode"] == "AUTO_BATTLE"
        assert source.native_context[events.KEY]["value"]["entries"][0]["operator_id"] == 1


def test_foreign_account_cannot_submit_selected_counters(event_task):
    runtime, token, actor, key = event_task
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "OtherQA")
        other = accounts.login(session, runtime.settings, name="OtherQA")["secret"]
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        response = complete(client, other, encoded(ident, state=3, trace_changes={"stats": stats(key)}))
        assert response.status_code == 404 and database_rows(runtime) == held
    assert progress(runtime, token, actor)["value"] == 0


def test_empty_admission_cannot_bypass_finish_validation(event_task):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            source = session.get(m.BattleSession, ident)
            context = deepcopy(source.native_context)
            value = context[events.KEY]["value"]
            value["entries"], value["members"] = [], []
            context[events.KEY]["hash"] = fingerprint(value)
            source.native_context = context
        held = database_rows(runtime)
        response = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(key)}))
        assert response.status_code == 503 and response.json()["error"]["code"] == "INVALID_MODULE_EVENT_STATE"
        assert database_rows(runtime) == held


def test_old_v1_death_detail_admission_and_receipt_keep_their_codec(event_task):
    runtime, token, actor, key = event_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            source = session.get(m.BattleSession, ident)
            context = deepcopy(source.native_context)
            value = context[events.KEY]["value"]
            value["policy"] = events.POLICY
            context[events.KEY]["hash"] = fingerprint(value)
            source.native_context = context
        result = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(key)}))
        assert result.status_code == 200, result.text
        assert progress(runtime, token, actor)["value"] == 1
        with runtime.database.transaction(write=False) as session:
            context = session.get(m.BattleSession, ident).native_context
            assert context[events.FACTS]["codec"] == "cn-android-2.7.71-module-events-v1"
        repeat = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats(key)}), key="v1-repeat")
        assert repeat.status_code == 200, repeat.text
    held = runtime.sync(token)["user"]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert cold.sync(token)["user"] == held
    finally:
        cold.database.close()
