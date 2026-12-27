"""Versioned selected processing survives restarts and refuses altered provenance."""

import copy
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from test_building_workshop import process
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_processing_fixture import add_buff
from workshop_selected_fixture import IRON, UNIT, make_room, tables

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_staffed as staffed
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    yield from make_room(tmp_path)


def test_cold_new_local_sql_and_cached_player_receipt_keep_all_tables_and_complete_user(room, tmp_path):
    result = process(room, "build", 2, key="selected-cold")
    assert result.status_code == 200
    expected, frozen = full(room), rows(room.runtime)
    room.runtime.database.close()
    cold = Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    try:
        assert cold.sync(room.token)["user"] == expected and rows(cold) == frozen
        target = tmp_path / "selected-local-sql"
        target.mkdir()
        shutil.copytree(cold.data.directory, target / "cache" / cold.settings.gamedata_hash)
        cold.database.backup(target / cold.database.path.name)
        accepted = AcceptedDataSnapshot(target / "cache" / cold.settings.gamedata_hash,
            room.runtime._natural_reference.reference, expected_hash=cold.settings.gamedata_hash)
        restored = Runtime(cold.settings.model_copy(update={"data_dir": target}), accepted_snapshot=accepted)
        try:
            assert restored.sync(room.token)["user"] == expected and rows(restored) == frozen
            with TestClient(create_game_app(restored)) as client:
                cached = client.post("/building/workshopSynthesis", json={"formulaId": "build", "times": 2},
                    headers={"secret": room.token, "idempotency-key": "selected-cold"})
                assert cached.status_code == 200 and cached.json() == result.json()
            assert rows(restored) == frozen
        finally:
            restored.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", [
    "selection-hash", "plan-schema", "receipt-schema", "trace-bool", "response", "extra-plan-field",
    "ap-selection-hash", "ap-selection-missing", "ap-selection-downgrade", "ap-event", "craft-event",
    "before-reference", "missing-input", "missing-craft", "wrong-owner",
])
def test_changed_context_plan_or_receipt_is_rejected_before_startup_writes(room, damage):
    assert process(room, "build").status_code == 200
    with room.runtime.database.transaction() as session:
        craft = session.query(m.BuildingWorkshopCraft).one()
        after = session.get(m.BuildingMoraleVersion, craft.definition["after_morale_id"])
        value = copy.deepcopy(craft.definition)
        if damage == "selection-hash":
            value["processing"]["selection_catalog_hash"] = "other-selection"
        elif damage == "plan-schema":
            value["processing"]["schema"] = processing.SCHEMA
        elif damage == "receipt-schema":
            value["schema"] = "building-workshop-staffed-receipt-v1"
        elif damage == "trace-bool":
            value["processing"]["trace"][0]["success"] = True
        elif damage == "response":
            value["response"]["recoverCost"] = 1
        elif damage == "extra-plan-field":
            value["processing"]["unprovenRefund"] = 1
        elif damage.startswith("ap-selection"):
            altered = copy.deepcopy(after.definition)
            context = altered["production"]["workshop_context"]
            if damage == "ap-selection-hash":
                context["selection_catalog_hash"] = "other-selection"
            elif damage == "ap-selection-missing":
                del context["selection_catalog_hash"]
            else:
                altered["production"]["workshop_context"] = source.context(room.runtime.data, context["qualifications"])
            after.definition, after.definition_hash = altered, fingerprint(altered)
            session.get(m.DomainEvent, after.event_id).payload = morale._payload(after)
        elif damage == "ap-event":
            session.get(m.DomainEvent, after.event_id).payload = {}
        elif damage == "craft-event":
            session.get(m.DomainEvent, craft.event_id).payload = {}
        elif damage == "before-reference":
            value["before_morale_id"] = []
        craft.definition = value
        if damage != "craft-event":
            session.get(m.DomainEvent, craft.event_id).payload = workshop.payload(craft)
    room.runtime.database.close()
    if damage in {"missing-input", "missing-craft", "wrong-owner"}:
        with sqlite3.connect(room.runtime.database.path) as db:
            db.execute("PRAGMA foreign_keys=OFF")
            if damage == "missing-input":
                db.execute("DELETE FROM building_morale_versions WHERE id=?", (after.id,))
            elif damage == "missing-craft":
                db.execute("DELETE FROM building_workshop_crafts")
            else:
                db.execute("UPDATE building_workshop_crafts SET account_id=99999")
    frozen = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == frozen


def test_ap_append_fault_rolls_back_wallet_both_histories_and_protocol_then_same_key_succeeds(room, monkeypatch):
    full(room)
    frozen, original, failing = rows(room.runtime), workshop.history, True

    def fail(ctx):
        if failing and ctx.read_rows(m.BuildingWorkshopCraft):
            raise RuntimeError("Injected selected workshop failure after AP append")
        return original(ctx)

    monkeypatch.setattr(workshop, "history", fail)
    with pytest.raises(RuntimeError, match="Injected"):
        process(room, "build", key="selected-rollback")
    assert rows(room.runtime) == frozen
    failing = False
    assert process(room, "build", key="selected-rollback").status_code == 200
    assert len(command(room.runtime, workshop.history)) == 1


def test_other_unsupported_workshop_statement_cannot_be_hidden_by_selection_binding(tmp_path):
    values = tables()
    add_buff(values, "authored-unimplemented", "每次未知条件触发一个没有实现的状态效果")
    values["building_data"]["chars"]["char_staff_third"]["buffChar"].append({
        "buffData": [{"buffId": "authored-unimplemented", "cond": {"phase": 0, "level": 1}}],
    })
    for person in make_room(tmp_path, values=values, staffed=False):
        full(person)
        frozen = rows(person.runtime)
        response = post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "unknown-with-selected")
        assert response.status_code == 501 and rows(person.runtime) == frozen
        assert not source.selection_enabled(command(person.runtime, manufacture._point)[1].production)


def test_concurrent_different_intents_cannot_both_spend_the_same_last_selected_budget(tmp_path, monkeypatch):
    for person in make_room(tmp_path, rule=IRON, ap=6 * UNIT):
        draws = []
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 0)
        full(person)
        with ThreadPoolExecutor(max_workers=2) as workers:
            replies = list(workers.map(lambda key: process(person, "skill", 4, key=key), ("distinct-one", "distinct-two")))
        assert sorted(response.status_code for response in replies) == [200, 501]
        assert len(draws) == 8 and len(command(person.runtime, workshop.history)) == 1


def test_matching_material_never_grants_a_locked_stage_condition(room):
    def revoke(ctx):
        progress = ctx.session.get(m.StageProgress, (ctx.account_id, "main_00-11"))
        progress.stars, progress.clear_count = 0, 0

    command(room.runtime, revoke)
    full(room)
    frozen = rows(room.runtime)
    assert process(room, "high").status_code == 409
    assert rows(room.runtime) == frozen


def test_even_a_valid_legacy_plan_cannot_replace_selected_plan_with_identical_wallet_and_ap(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, selected_level=3, selection=True):
        assert process(person, "build").status_code == 200
        with person.runtime.database.transaction() as session:
            craft = session.query(m.BuildingWorkshopCraft).one()
            value = craft.definition
            before = session.get(m.BuildingMoraleVersion, value["before_morale_id"])
            plan = value["processing"]
            legacy = processing.plan(person.runtime.data,
                morale._unpack(person.runtime.data.building_morale_rules, plan["frame_before"]),
                plan["qualifications"], plan["slot_id"], plan["formula_id"], plan["times"], trace=plan["trace"]).definition()
            assert processing.replay(person.runtime.data, legacy).definition() == legacy
            assert legacy["frame_after"] == plan["frame_after"] and legacy["inventory_delta"] == plan["inventory_delta"]
            assert source.selection_enabled(before.definition["production"])
            base = {key: value[key] for key in ("data_hash", "catalog_hash", "room_ids", "stages")}
            craft.definition = staffed.definition(base, legacy, value["before_morale_id"], value["after_morale_id"])
            session.get(m.DomainEvent, craft.event_id).payload = workshop.payload(craft)
        person.runtime.database.close()
        frozen = rows(person.runtime)
        with pytest.raises(ValueError):
            Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        assert rows(person.runtime) == frozen


def test_loading_a_catalog_does_not_adopt_selected_inputs_on_startup_or_read(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        full(person)
        assert not source.selection_enabled(command(person.runtime, manufacture._point)[1].production)
        frozen = rows(person.runtime)
        cold = Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        try:
            assert cold.sync(person.token)["user"] == full(person)
            assert not source.selection_enabled(command(cold, manufacture._point)[1].production)
            assert rows(cold) == frozen
        finally:
            cold.database.close()
