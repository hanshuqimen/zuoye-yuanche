"""Counter provenance, concurrent payment, late rollback and persistent replay."""

import copy
import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from sqlalchemy.orm.attributes import flag_modified
from test_building_workshop import process
from test_building_workshop_player import ap
from test_friend_relations import full
from test_social_shop import rows
from workshop_bonus_player_fixture import OWNER, UNIT, bank, make_room, tables

from terralocal.server.domain import accounts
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
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 9 if upper == 10 else 0)
    yield from make_room(tmp_path)


def test_cold_and_new_local_SQL_keep_bank_complete_user_all_tables_and_cached_response(room, tmp_path, monkeypatch):
    response = process(room, "self", key="bonus-cold")
    assert response.status_code == 200 and bank(room) == {OWNER: [1, 0]}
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
            monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: pytest.fail("Cold counter request rerolled"))
            with TestClient(create_game_app(restored)) as client:
                result = client.post("/building/workshopSynthesis", json={"formulaId": "self", "times": 1},
                    headers={"secret": room.token, "idempotency-key": "bonus-cold"})
                assert result.status_code == 200 and result.json() == response.json()
            assert rows(restored) == frozen
        finally:
            restored.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", ["source", "bank-before", "bank-after", "bool-bank", "kernel-step",
    "context-end", "context-drop", "receipt-v7", "event"])
def test_corrupt_v8_counters_or_endpoints_fail_startup_without_writes(room, damage):
    assert process(room, "self").status_code == 200
    with room.runtime.database.transaction() as session:
        craft = session.query(m.BuildingWorkshopCraft).one()
        value = copy.deepcopy(craft.definition)
        plan = value["processing"]
        after = session.get(m.BuildingMoraleVersion, value["after_morale_id"])
        if damage == "source":
            plan["bonus_catalog_hash"] = "other-source"
        elif damage == "bank-before":
            plan["bonus_before"][OWNER][0] = 1
        elif damage == "bank-after":
            plan["bonus_after"][OWNER][0] = 2
        elif damage == "bool-bank":
            plan["bonus_after"][OWNER][0] = True
        elif damage == "kernel-step":
            plan["bonus_plan"]["steps"][0]["changes"][0]["gain"] = 2
        elif damage in {"context-end", "context-drop"}:
            changed = copy.deepcopy(after.definition)
            current = changed["production"]["workshop_context"]
            if damage == "context-end":
                current["bonus"][OWNER][0] = 2
            else:
                changed["production"]["workshop_context"] = source.context(room.runtime.data, current["qualifications"])
            after.definition, after.definition_hash = changed, fingerprint(changed)
            flag_modified(after, "definition")
            event = session.get(m.DomainEvent, after.event_id)
            event.payload = morale._payload(after)
            flag_modified(event, "payload")
        elif damage == "receipt-v7":
            value["schema"] = staffed.R6_SCHEMA
        else:
            session.get(m.DomainEvent, craft.event_id).payload = {}
        craft.definition = value
        flag_modified(craft, "definition")
        if damage != "event":
            event = session.get(m.DomainEvent, craft.event_id)
            event.payload = workshop.payload(craft)
            flag_modified(event, "payload")
    room.runtime.database.close()
    if damage == "bool-bank":
        with sqlite3.connect(room.runtime.database.path) as connection:
            saved = json.loads(connection.execute("SELECT definition FROM building_workshop_crafts").fetchone()[0])
        assert type(saved["processing"]["bonus_after"][OWNER][0]) is bool
    frozen = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == frozen


def test_late_failure_after_AP_append_rolls_back_bank_wallet_and_retry_once(room, monkeypatch):
    full(room)
    frozen, original, failed = rows(room.runtime), workshop.history, True

    def fail(ctx):
        if failed and ctx.read_rows(m.BuildingWorkshopCraft):
            raise RuntimeError("Injected counter failure after AP append")
        return original(ctx)

    monkeypatch.setattr(workshop, "history", fail)
    with pytest.raises(RuntimeError, match="Injected counter"):
        process(room, "self", key="bonus-late-retry")
    assert rows(room.runtime) == frozen and bank(room) == {OWNER: [0, 0]}
    failed = False
    assert process(room, "self", key="bonus-late-retry").status_code == 200
    assert bank(room) == {OWNER: [1, 0]} and ap(room) == 23 * UNIT
    assert len(command(room.runtime, workshop.history)) == 1


def test_concurrent_same_key_has_one_counter_transition_and_one_draw_sequence(room, monkeypatch):
    draws = []
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 9)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: process(room, "self", 2, key="bonus-shared"), range(2)))
    assert [row.status_code for row in results] == [200, 200] and results[0].json() == results[1].json()
    assert draws == [10, 10] and bank(room) == {OWNER: [2, 0]} and ap(room) == 22 * UNIT
    assert len(command(room.runtime, workshop.history)) == 1


def test_concurrent_distinct_keys_cannot_double_spend_AP_or_duplicate_counter_gain(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 9)
    for person in make_room(tmp_path, ap=4 * UNIT):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda key: process(person, "build", key=key), ["counter-first", "counter-second"]))
        assert sorted(row.status_code for row in results) == [200, 501]
        assert bank(person) == {OWNER: [4, 0]} and ap(person) == 0
        assert len(command(person.runtime, workshop.history)) == 1


def test_internally_valid_plan_cannot_replace_the_bound_incoming_bank(room):
    assert process(room, "self").status_code == 200
    with room.runtime.database.transaction() as session:
        craft = session.query(m.BuildingWorkshopCraft).one()
        value, current = craft.definition, craft.definition["processing"]
        forged = processing.plan(room.runtime.data,
            morale._unpack(room.runtime.data.building_morale_rules, current["frame_before"]), current["qualifications"],
            current["slot_id"], current["formula_id"], current["times"], trace=current["trace"],
            bonus=True, bonus_state={OWNER: [1, 0]}).definition()
        assert processing.replay(room.runtime.data, forged).definition() == forged
        assert forged["frame_after"] == current["frame_after"] and forged["inventory_delta"] == current["inventory_delta"]
        base = {key: value[key] for key in ("data_hash", "catalog_hash", "room_ids", "stages")}
        craft.definition = staffed.definition(base, forged, value["before_morale_id"], value["after_morale_id"])
        session.get(m.DomainEvent, craft.event_id).payload = workshop.payload(craft)
    room.runtime.database.close()
    frozen = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == frozen


def test_equal_legacy_plan_cannot_remove_explicit_counter_capability(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, values=tables(cause_level=3), bonus_adopted=True):
        assert process(person, "build").status_code == 200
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


def test_reads_and_cold_start_never_adopt_or_initialize_counter_bank(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        expected = full(person)
        assert expected["building"]["status"]["workshop"]["bonus"] == {}
        frozen = rows(person.runtime)
        person.runtime.database.close()
        cold = Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        try:
            assert cold.sync(person.token)["user"] == expected and rows(cold) == frozen
        finally:
            cold.database.close()


def test_other_account_cannot_observe_or_mutate_counter_state(room, monkeypatch):
    # Processing's forced randbelow shares the stdlib module with UID allocation.
    monkeypatch.setattr(accounts, "_new_uid", lambda session: "876543210")
    with room.runtime.database.transaction() as session:
        accounts.create_account(session, room.runtime.data, "Other")
        token = accounts.login(session, room.runtime.settings, name="Other")["secret"]
    other = SimpleNamespace(runtime=room.runtime, client=room.client, token=token, id=2)
    expected = full(other)
    assert process(room, "self", key="isolated-counter").status_code == 200
    assert bank(room) == {OWNER: [1, 0]}
    assert full(other) == expected
    assert "building" not in expected  # This new account has not initialized a base.
