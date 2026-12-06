"""Damage receipts drive owned tasks through the public battle protocol.

All battles, growth, drop rules and amounts here are authored QA fixtures.
They do not assert native play or the official backend's rounding policy.
"""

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
from test_module_unlock import unlock
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, login
from test_native_battle_usage import database_rows
from test_output_damage_log_catalog import log_row
from test_template_formations import body as formation_body
from test_template_formations import save as save_formation
from test_template_module_cumulative import start_payload

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.gamedata import import_data
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.backups import backup_existing_save, recover_backup
from terralocal.server.services.runtime import Runtime

CASES = [
    (BASE, "EquipmentDamageTotal", 0),
    (PATCH, "EquipmentDamageTotal", 0),
    (BASE, "EquipmentDamageTotal", 4),
    (BASE, "EquipmentDamageTypeTotal", 5),
    (BASE, "EquipmentDamageStage", 0),
    (BASE, "EquipmentDamageTypeStage", 5),
    (BASE, "EquipmentBattleCharDamage", 0),
]
KEY, FACTS, LEDGER = "module_damage_admission", "module_damage_stats", "module_damage_ledger"


@pytest.fixture(params=CASES)
def damage_task(tmp_path, request):
    actor, kind, index = request.param[:3]
    proxy = len(request.param) >= 4 and request.param[3]
    value = profession_tables(actor, proxy=proxy)
    specified = kind in {"EquipmentDamageStage", "EquipmentDamageTypeStage"}
    params = (["3", "test_1", actor, "3", str(index)] if specified else
              ["2", actor, "3"] if kind == "EquipmentBattleCharDamage" else [actor, "5", str(index)])
    if kind == "EquipmentDamageTotalWithToken":
        value["character_table"]["token_synthetic"] = {"name": "Authored token"}
        value["extra_battlelog_table"] = {"OUTPUT_DAMAGE_TOTAL": {"data": [log_row(actor), log_row("token_synthetic")]}}
        params = [actor + ";token_synthetic", "5", actor]
    value["uniequip_table"]["missionList"][mission_id(actor)].update(
        template=kind, paramList=params, jumpStageId="test_1" if specified else None,
        desc="Authored owned-instance damage task")
    if len(request.param) >= 5 and request.param[4]:
        original = value["uniequip_table"]["missionList"][mission_id(actor)]
        value["uniequip_table"]["missionList"]["root_damage_task"] = {
            **original, "uniEquipMissionId": "root_damage_task", "template": "EquipmentDamageTotal",
            "paramList": [actor, "5", "0"], "desc": "Authored independent root-only task"}
        value["uniequip_table"]["equipDict"][original["uniEquipId"]]["missionList"].append("root_damage_task")
    if len(request.param) >= 6 and not request.param[5]:
        value.pop("extra_battlelog_table", None)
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
        session.add(m.InventoryItem(account_id=1, item_id="material", count=20))
        if proxy:
            session.add(m.StageProgress(account_id=1, stage_id="tr_06", stars=2, unlocked=True))
    qualify(runtime, at=1_800_000_000)
    token = login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert save_formation(client, token, formation_body(current=actor, patch_skill=1)).status_code == 200
    yield runtime, token, actor, kind, index
    runtime.database.close()


def telemetry(kind, index, amount, *, ident=1):
    totals, types = [0] * 6, [0] * 6
    if kind.startswith("EquipmentDamageType"):
        types[index] = amount
    else:
        totals[index] = -amount
    return {"charList": [{"Key": str(ident), "Value": [None, None, [], [], totals, None, types]}]}


def settle(client, task, amount=3, *, name="first", state=3, stats=None, stage="test_1"):
    runtime, token, actor, kind, index = task
    payload = start_payload(template=actor)
    payload["stageId"] = stage
    begun = begin(client, token, payload, key="start-" + name)
    assert begun.status_code == 200, begun.text
    ident = begun.json()["battleId"]
    before = runtime.sync(token)["user"]
    response = complete(client, token, encoded(ident, state=state, changes={"stageId": stage},
        trace_changes={"stats": telemetry(kind, index, amount) if stats is None else stats}), key="finish-" + name)
    return ident, before, response


def test_declared_damage_tasks_persist_cap_and_synchronize(damage_task):
    runtime, token, actor, kind, index = damage_task
    expected = 3 if kind.endswith("Total") else 1
    with TestClient(create_game_app(runtime)) as client:
        first, before, response = settle(client, damage_task)
        assert response.status_code == 200, response.text
        assert progress(runtime, token, actor)["value"] == expected
        assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    held = deepcopy(runtime.sync(token)["user"])
    runtime.database.close()
    cold = Runtime(runtime.settings)
    cold.drop_rules = runtime.drop_rules
    try:
        assert cold.sync(token)["user"] == held
        task = cold, token, actor, kind, index
        with TestClient(create_game_app(cold)) as client:
            second, _, response = settle(client, task, 4, name="second")
            assert response.status_code == 200, response.text
            assert progress(cold, token, actor)["value"] == progress(cold, token, actor)["target"]
            assert settle(client, task, 10, name="after-completion")[2].status_code == 200
        with cold.database.transaction(write=False) as session:
            row = session.query(m.ModuleMissionProgress).filter_by(mission_id=mission_id(actor)).one()
            events = session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).all()
            assert len(events) == (1 if kind.endswith("Stage") else 2)
            assert all(event.observed_count == 1 for event in events)  # Contribution markers, not damage amounts.
            assert row.battle_id == (first if kind.endswith("Stage") else second)
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage_task", CASES[:4], indirect=True)
def test_subinteger_damage_survives_cold_and_real_backup(damage_task):
    runtime, token, actor, kind, index = damage_task
    with TestClient(create_game_app(runtime)) as client:
        first, before, reply = settle(client, damage_task, 0.25)
        assert reply.status_code == 200, reply.text
        assert progress(runtime, token, actor) == {"value": 0, "target": 5}
        assert apply(before, reply.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    runtime.database.close()
    cold = Runtime(runtime.settings)
    cold.drop_rules = runtime.drop_rules
    try:
        assert progress(cold, token, actor)["value"] == 0
        with TestClient(create_game_app(cold)) as client:
            last, _, reply = settle(client, (cold, token, actor, kind, index), 0.75, name="fraction-two")
            assert reply.status_code == 200, reply.text
            assert progress(cold, token, actor)["value"] == 1
        with cold.database.transaction(write=False) as session:
            context = session.get(m.BattleSession, last).native_context
            item = next(r for r in context[LEDGER]["entries"] if r["mission_id"] == mission_id(actor))
            assert item["before_total"] == "0.25" and item["after_total"] == "1"
            assert item["parent_battle_id"] == first
        held = database_rows(cold)
    finally:
        cold.database.close()
    report = backup_existing_save(runtime.settings)
    destination = runtime.settings.data_dir / "restored.sqlite3"
    recover_backup(runtime.settings, report["name"], destination)
    with sqlite3.connect(destination) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        for table, rows in held.items():
            assert db.execute('SELECT * FROM "' + table + '" ORDER BY rowid').fetchall() == rows


@pytest.mark.parametrize("case", ["absent", "null", "empty", "zero", "foreign", "wrong-vector", "failure"])
def test_unknown_foreign_or_other_damage_never_grants_progress(damage_task, case):
    runtime, token, actor, kind, index = damage_task
    stats, state = telemetry(kind, index, 6), 3
    if case == "absent":
        stats = {}
    elif case == "null":
        stats["charList"] = None
    elif case == "empty":
        stats["charList"] = []
    elif case == "zero":
        stats = telemetry(kind, index, 0)
    elif case == "foreign":
        stats = telemetry(kind, index, 6, ident=99)
    elif case == "wrong-vector":
        stats = telemetry("EquipmentDamageTotal" if kind.startswith("EquipmentDamageType") else "EquipmentDamageTypeTotal", index, 6)
    else:
        state = 1
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, damage_task, stats=stats, state=state)[2].status_code == 200
    assert progress(runtime, token, actor)["value"] == 0
    runtime.database.close()
    cold = Runtime(runtime.settings)
    cold.database.close()


def test_concurrent_semantic_retries_are_unique_and_conflicts_are_atomic(damage_task):
    runtime, token, actor, kind, index = damage_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        request = encoded(ident, state=3, trace_changes={"stats": telemetry(kind, index, 3)})
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda seq: complete(client, token, request, key=seq), ["parallel-a", "parallel-b"]))
        assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
        stats = telemetry(kind, index, 3.0)
        stats["charList"] = {row["Key"]: row["Value"] for row in stats["charList"]}
        stats["charList"]["999"] = {"unrelated": "must not be retained"}
        assert complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats}), key="equivalent").status_code == 200
        held = database_rows(runtime)
        reply = complete(client, token, encoded(ident, state=3,
            trace_changes={"stats": telemetry(kind, index, 4)}), key="conflict")
        assert reply.status_code == 409 and database_rows(runtime) == held
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count() == 1
        facts = session.get(m.BattleSession, ident).native_context[FACTS]
        assert [r["operator_id"] for r in facts["values"]] == [1]
        assert "unrelated" not in json.dumps(facts)


def test_legacy_start_is_not_backfilled(damage_task):
    runtime, token, actor, kind, index = damage_task
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        with runtime.database.transaction() as session:
            source = session.get(m.BattleSession, ident)
            source.native_context = {k: v for k, v in source.native_context.items() if k != KEY}
        assert complete(client, token, encoded(ident, state=3,
            trace_changes={"stats": telemetry(kind, index, 6)})).status_code == 200
    assert progress(runtime, token, actor)["value"] == 0
    with runtime.database.transaction(write=False) as session:
        assert FACTS not in session.get(m.BattleSession, ident).native_context


def test_late_response_failure_rolls_back_every_damage_write(damage_task, monkeypatch):
    runtime, token, actor, kind, index = damage_task
    original, injected = SyncDataAssembler.assemble, []

    def fail(assembler):
        if assembler.ctx.session.query(m.ModuleMissionEvent).filter_by(mission_id=mission_id(actor)).count():
            injected.append(True)
            raise RuntimeError("Authored damage response failure")
        return original(assembler)

    with TestClient(create_game_app(runtime), raise_server_exceptions=False) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        request = encoded(ident, state=3, trace_changes={"stats": telemetry(kind, index, 3)})
        held = database_rows(runtime)
        with monkeypatch.context() as local:
            local.setattr(SyncDataAssembler, "assemble", fail)
            reply = complete(client, token, request)
        assert injected and reply.status_code == 500 and database_rows(runtime) == held
        assert complete(client, token, request).status_code == 200


@pytest.mark.parametrize("damage_task", CASES[:4], indirect=True)
def test_material_unlock_waits_for_exact_accumulated_target(damage_task):
    runtime, token, actor, kind, index = damage_task
    module = "module_owned" if actor == BASE else "module_patch"
    kwargs = {"equipId": module, "templateId": None if actor == BASE else PATCH}
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, damage_task, 4.75)[2].status_code == 200
        held = database_rows(runtime)
        assert unlock(client, token, seq="pending", **kwargs).status_code == 409
        assert database_rows(runtime) == held
        assert settle(client, damage_task, 0.25, name="target")[2].status_code == 200
        reply = unlock(client, token, seq="unlocked", **kwargs)
        assert reply.status_code == 200, reply.text
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.InventoryItem, (1, "material")).count == 18


@pytest.mark.parametrize("damage_task", [CASES[0]], indirect=True)
@pytest.mark.parametrize("corruption", ["fraction", "parent", "cycle", "observation", "codec", "selection", "marker",
    "progress", "orphan", "empty-admission", "target", "basis", "ledger-hash", "legacy-with-facts"])
def test_resigned_damage_corruption_is_readonly_rejected(damage_task, corruption, monkeypatch):
    runtime, token, actor, kind, index = damage_task
    with TestClient(create_game_app(runtime)) as client:
        first, _, reply = settle(client, damage_task, 0.25)
        assert reply.status_code == 200
        last, _, reply = settle(client, damage_task, 0.75, name="second")
        assert reply.status_code == 200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        context = json.loads(db.execute("SELECT native_context FROM battle_sessions WHERE id=?", (last,)).fetchone()[0])
        item = context[LEDGER]["entries"][0]
        if corruption == "fraction":
            item.update(before_total="0.5", after_total="1.25")
        elif corruption == "parent":
            item["parent_battle_id"] = None
        elif corruption == "cycle":
            item["parent_battle_id"] = last
        elif corruption == "observation":
            context[FACTS]["values"][0]["totals"][0] = "-0.5"
        elif corruption == "codec":
            context[FACTS]["codec"] += "-unknown"
        elif corruption == "selection":
            context[FACTS]["operators"] = [99]
        elif corruption == "marker":
            db.execute("UPDATE module_mission_events SET observed_count=2 WHERE battle_id=?", (last,))
        elif corruption == "progress":
            db.execute("UPDATE module_mission_progress SET progress=2 WHERE mission_id=?", (mission_id(actor),))
        elif corruption == "orphan":
            db.execute("DELETE FROM module_mission_events WHERE battle_id=?", (first,))
        elif corruption == "empty-admission":
            context[KEY]["value"]["entries"] = []
        elif corruption == "target":
            context[KEY]["value"]["entries"][0]["rule"]["target"] += 1
        elif corruption == "basis":
            context[KEY]["value"]["entries"][0]["rule"]["basis"]["module_get_time"] += 1
        elif corruption == "legacy-with-facts":
            del context[KEY]
        if KEY in context:
            context[KEY]["hash"] = fingerprint(context[KEY]["value"])
        context["module_damage_hash"] = fingerprint(context[FACTS])
        context["module_damage_ledger_hash"] = "0" * 64 if corruption == "ledger-hash" else fingerprint(context[LEDGER])
        db.execute("UPDATE battle_sessions SET native_context=? WHERE id=?", (json.dumps(context), last))
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held


def test_saved_form_and_signed_damage_direction_are_bound(damage_task):
    runtime, token, actor, kind, index = damage_task
    with TestClient(create_game_app(runtime)) as client:
        if not kind.startswith("EquipmentDamageType"):
            reply = settle(client, damage_task, -6)[2]  # Increasing HP/EP is not outgoing damage.
            assert reply.status_code == 200, reply.text
            assert progress(runtime, token, actor)["value"] == 0
        other = PATCH if actor == BASE else BASE
        assert save_formation(client, token, formation_body(current=other, patch_skill=1), seq="other-form").status_code == 200
        task = runtime, token, other, kind, index
        assert settle(client, task, 6, name="wrong-form")[2].status_code == 200
    assert progress(runtime, token, actor)["value"] == 0


@pytest.mark.parametrize("damage_task", CASES[4:], indirect=True)
def test_per_battle_threshold_cannot_be_joined_across_battles(damage_task):
    runtime, token, actor, kind, index = damage_task
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, damage_task, 1.5)[2].status_code == 200
        assert settle(client, damage_task, 1.5, name="second")[2].status_code == 200
    assert progress(runtime, token, actor)["value"] == 0


@pytest.mark.parametrize("damage_task", CASES[4:6], indirect=True)
def test_specified_stage_and_star_rank_are_both_required(damage_task):
    runtime, token, actor, kind, index = damage_task
    with TestClient(create_game_app(runtime)) as client:
        assert settle(client, damage_task, 6, state=2)[2].status_code == 200
        reply = settle(client, damage_task, 6, name="other-stage", stage="test_2")[2]
        assert reply.status_code == 200, reply.text
    assert progress(runtime, token, actor)["value"] == 0


@pytest.mark.parametrize("damage_task", [CASES[0]], indirect=True)
@pytest.mark.parametrize("malformed", ["boolean", "short", "duplicate", "negative-absolute"])
def test_bad_damage_is_rejected_before_any_settlement(damage_task, malformed):
    runtime, token, actor, kind, index = damage_task
    stats = telemetry(kind, index, 3)
    value = stats["charList"][0]["Value"]
    if malformed == "boolean":
        value[4][0] = True
    elif malformed == "short":
        value[4].pop()
    elif malformed == "duplicate":
        stats["charList"] *= 2
    else:
        value[6][0] = -3
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        reply = complete(client, token, encoded(ident, state=3, trace_changes={"stats": stats}))
        assert reply.status_code == 400 and reply.json()["error"]["code"] == "INVALID_BATTLE_DAMAGE_STATS"
        assert database_rows(runtime) == held


@pytest.mark.parametrize("damage_task", [CASES[0]], indirect=True)
def test_foreign_battle_is_rejected_before_damage_decoding(damage_task):
    runtime, token, actor, kind, index = damage_task
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "OtherDamageQA")
        other = accounts.login(session, runtime.settings, name="OtherDamageQA")["secret"]
    with TestClient(create_game_app(runtime)) as client:
        ident = begin(client, token, start_payload(template=actor)).json()["battleId"]
        held = database_rows(runtime)
        reply = complete(client, other, encoded(ident, state=3,
            trace_changes={"stats": {"charList": True}}))
        assert reply.status_code == 404 and database_rows(runtime) == held


@pytest.mark.parametrize("damage_task", [CASES[0]], indirect=True)
def test_zero_visible_progress_still_requires_its_fractional_source(damage_task, monkeypatch):
    runtime, token, actor, kind, index = damage_task
    with TestClient(create_game_app(runtime)) as client:
        ident, _, reply = settle(client, damage_task, 0.25)
        assert reply.status_code == 200 and progress(runtime, token, actor)["value"] == 0
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DELETE FROM module_mission_events WHERE battle_id=?", (ident,))
    held, writable = runtime.settings.database_path.read_bytes(), []
    monkeypatch.setattr(Database, "initialize", lambda self: writable.append(True))
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert not writable and runtime.settings.database_path.read_bytes() == held
