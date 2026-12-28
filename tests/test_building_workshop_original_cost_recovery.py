"""A different probability source cannot replace history even when its outputs happen to match."""

import copy
import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from sqlalchemy.orm.attributes import flag_modified
from test_building_workshop import process
from test_friend_relations import full
from test_social_shop import rows
from workshop_original_cost_fixture import UNIT, make_room

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_adoption as adoption
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import building_workshop_staffed as staffed
from terralocal.server.domain import building_workshop_state as source
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.building_workshop_original_cost import RULE
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    yield from make_room(tmp_path)


def test_cold_v6_and_new_local_SQL_keep_all_tables(room, tmp_path):
    response = process(room, "skill", key="original-cold")
    assert response.status_code == 200
    expected, frozen = full(room), rows(room.runtime)
    room.runtime.database.close()
    cold = Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    try:
        assert cold.sync(room.token)["user"] == expected and rows(cold) == frozen
        target = tmp_path / "copy"
        target.mkdir()
        shutil.copytree(cold.data.directory, target / "cache" / cold.settings.gamedata_hash)
        cold.database.backup(target / cold.database.path.name)
        accepted = AcceptedDataSnapshot(target / "cache" / cold.settings.gamedata_hash,
            room.runtime._natural_reference.reference, expected_hash=cold.settings.gamedata_hash)
        restored = Runtime(cold.settings.model_copy(update={"data_dir": target}), accepted_snapshot=accepted)
        try:
            assert restored.sync(room.token)["user"] == expected and rows(restored) == frozen
            with TestClient(create_game_app(restored)) as client:
                result = client.post("/building/workshopSynthesis", json={"formulaId": "skill", "times": 1},
                    headers={"secret": room.token, "idempotency-key": "original-cold"})
                assert result.status_code == 200 and result.json() == response.json()
            assert rows(restored) == frozen
        finally:
            restored.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", ["source", "quote-AP", "selected-int", "quote-missing", "context-drop", "receipt-v5", "event"])
def test_altered_v6_source_is_rejected_before_startup_writes(room, damage):
    assert process(room, "skill").status_code == 200
    with room.runtime.database.transaction() as session:
        craft = session.query(m.BuildingWorkshopCraft).one()
        value = copy.deepcopy(craft.definition)
        after = session.get(m.BuildingMoraleVersion, value["after_morale_id"])
        plan = value["processing"]
        if damage == "source":
            plan["original_cost_catalog_hash"] = "other-source"
        elif damage == "quote-AP":
            plan["original_cost_quotes"][RULE]["original_ap_cost"] += 1
        elif damage == "selected-int":
            plan["original_cost_quotes"][RULE]["selected"] = 1
        elif damage == "quote-missing":
            plan["original_cost_quotes"] = {}
        elif damage == "context-drop":
            changed = copy.deepcopy(after.definition)
            current = changed["production"]["workshop_context"]
            changed["production"]["workshop_context"] = source.context(room.runtime.data, current["qualifications"])
            after.definition, after.definition_hash = changed, fingerprint(changed)
            session.get(m.DomainEvent, after.event_id).payload = morale._payload(after)
        elif damage == "receipt-v5":
            value["schema"] = staffed.OUTCOME_SCHEMA
        else:
            session.get(m.DomainEvent, craft.event_id).payload = {}
        craft.definition = value
        flag_modified(craft, "definition")
        if damage != "event":
            event = session.get(m.DomainEvent, craft.event_id)
            event.payload = workshop.payload(craft)
            flag_modified(event, "payload")
    room.runtime.database.close()
    if damage == "selected-int":
        with sqlite3.connect(room.runtime.database.path) as connection:
            saved = json.loads(connection.execute("SELECT definition FROM building_workshop_crafts").fetchone()[0])
        assert type(saved["processing"]["original_cost_quotes"][RULE]["selected"]) is int
    frozen = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == frozen


def test_failure_after_AP_append_rolls_back_and_same_key_retries(room, monkeypatch):
    full(room)
    frozen, old, failing = rows(room.runtime), workshop.history, True

    def fail(ctx):
        if failing and ctx.read_rows(m.BuildingWorkshopCraft):
            raise RuntimeError("Injected original cost failure after AP append")
        return old(ctx)

    monkeypatch.setattr(workshop, "history", fail)
    with pytest.raises(RuntimeError, match="Injected"):
        process(room, "skill", key="original-late-retry")
    assert rows(room.runtime) == frozen
    failing = False
    assert process(room, "skill", key="original-late-retry").status_code == 200
    assert len(command(room.runtime, workshop.history)) == 1


def test_same_key_concurrent_requests_draw_once(room, monkeypatch):
    draws = []
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: process(room, "skill", 2, key="original-shared"), range(2)))
    assert [row.status_code for row in results] == [200, 200] and results[0].json() == results[1].json()
    assert len(draws) == 4 and len(command(room.runtime, workshop.history)) == 1


def test_distinct_keys_cannot_double_spend_remaining_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, ap=3 * UNIT):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda key: process(person, "skill", key=key), ["original-first", "original-second"]))
        assert sorted(row.status_code for row in results) == [200, 501]
        assert len(command(person.runtime, workshop.history)) == 1


def test_valid_equal_legacy_plan_cannot_replace_explicit_v6(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, level=3, staffed=False):
        command(person.runtime, lambda ctx: adoption.adopt(ctx, reason="Authored source before skill unlock", original_cost=True))
        from test_friend_relations import post

        assert post(person, "/building/assignChar", {"roomSlotId": "function_a", "charInstIdList": [3]}, "legacy-v6-assign").status_code == 200
        assert process(person, "skill").status_code == 200
        with person.runtime.database.transaction() as session:
            craft = session.query(m.BuildingWorkshopCraft).one()
            value, current = craft.definition, craft.definition["processing"]
            legacy = processing.plan(person.runtime.data,
                morale._unpack(person.runtime.data.building_morale_rules, current["frame_before"]), current["qualifications"],
                current["slot_id"], current["formula_id"], current["times"], trace=current["trace"]).definition()
            assert processing.replay(person.runtime.data, legacy).definition() == legacy
            assert legacy["frame_after"] == current["frame_after"] and legacy["inventory_delta"] == current["inventory_delta"]
            base = {key: value[key] for key in ("data_hash", "catalog_hash", "room_ids", "stages")}
            craft.definition = staffed.definition(base, legacy, value["before_morale_id"], value["after_morale_id"])
            session.get(m.DomainEvent, craft.event_id).payload = workshop.payload(craft)
        person.runtime.database.close()
        frozen = rows(person.runtime)
        with pytest.raises(ValueError):
            Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        assert rows(person.runtime) == frozen


def test_read_and_startup_never_adopt_v6(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        full(person)
        frozen = rows(person.runtime)
        assert not source.original_cost_enabled(command(person.runtime, manufacture._point)[1].production)
        cold = Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        try:
            assert cold.sync(person.token)["user"] == full(person) and rows(cold) == frozen
            assert not source.original_cost_enabled(command(cold, manufacture._point)[1].production)
        finally:
            cold.database.close()
