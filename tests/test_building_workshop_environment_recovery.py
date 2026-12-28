"""Exact environmental snapshots cannot be replaced by current or old-version inputs."""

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
from workshop_environment_fixture import DORM4, UNIT, make_room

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


def test_cold_new_local_sql_and_cached_v4_receipt_preserve_complete_user_and_all_tables(room, tmp_path):
    response = process(room, "build", key="environment-cold")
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
                response2 = client.post("/building/workshopSynthesis", json={"formulaId": "build", "times": 1},
                    headers={"secret": room.token, "idempotency-key": "environment-cold"})
                assert response2.status_code == 200 and response2.json() == response.json()
            assert rows(restored) == frozen
        finally:
            restored.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", ["environment-hash", "quote-members", "quote-groups-bool", "quote-extra", "dorm-ap",
    "context-hash", "context-schema-list", "context-downgrade", "receipt-schema", "event"])
def test_altered_environment_frame_or_quote_is_rejected_before_startup_writes(room, damage):
    assert process(room, "build").status_code == 200
    with room.runtime.database.transaction() as session:
        craft = session.query(m.BuildingWorkshopCraft).one()
        changed = copy.deepcopy(craft.definition)
        after = session.get(m.BuildingMoraleVersion, changed["after_morale_id"])
        if damage == "environment-hash":
            changed["processing"]["environment_catalog_hash"] = "other-environment"
        elif damage == "quote-members":
            changed["processing"]["environment_quotes"][DORM4]["eligible_worker_ids"] = []
        elif damage == "quote-groups-bool":
            changed["processing"]["environment_quotes"][DORM4]["groups"] = True
        elif damage == "quote-extra":
            changed["processing"]["environment_quotes"][DORM4]["unverified"] = 1
        elif damage == "dorm-ap":
            changed["processing"]["frame_before"]["workers"]["2"]["ap"]["numerator"] += 1
        elif damage.startswith("context-"):
            value = copy.deepcopy(after.definition)
            context = value["production"]["workshop_context"]
            if damage == "context-hash":
                context["environment_catalog_hash"] = "other-environment"
            elif damage == "context-schema-list":
                context["schema"] = []
            else:
                value["production"]["workshop_context"] = source.context(room.runtime.data, context["qualifications"])
            after.definition, after.definition_hash = value, fingerprint(value)
            session.get(m.DomainEvent, after.event_id).payload = morale._payload(after)
        elif damage == "receipt-schema":
            changed["schema"] = staffed.SCHEMA
        else:
            session.get(m.DomainEvent, craft.event_id).payload = {}
        craft.definition = changed
        if damage == "quote-groups-bool":
            flag_modified(craft, "definition")
        if damage != "event":
            event = session.get(m.DomainEvent, craft.event_id)
            event.payload = workshop.payload(craft)
            if damage == "quote-groups-bool":
                flag_modified(event, "payload")
    room.runtime.database.close()
    if damage == "quote-groups-bool":
        with sqlite3.connect(room.runtime.database.path) as connection:
            saved = json.loads(connection.execute("SELECT definition FROM building_workshop_crafts").fetchone()[0])
            payload = json.loads(connection.execute("SELECT payload FROM domain_events WHERE id=?", (craft.event_id,)).fetchone()[0])
        assert type(saved["processing"]["environment_quotes"][DORM4]["groups"]) is bool
        assert type(payload["definition"]["processing"]["environment_quotes"][DORM4]["groups"]) is bool
    frozen = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == frozen


def test_failure_after_ap_append_rolls_back_dorm_inputs_wallet_histories_and_receipt_then_retries(room, monkeypatch):
    full(room)
    frozen, original, failing = rows(room.runtime), workshop.history, True

    def fail(ctx):
        if failing and ctx.read_rows(m.BuildingWorkshopCraft):
            raise RuntimeError("Injected environment failure after AP append")
        return original(ctx)

    monkeypatch.setattr(workshop, "history", fail)
    with pytest.raises(RuntimeError, match="Injected"):
        process(room, "build", key="environment-late-retry")
    assert rows(room.runtime) == frozen
    failing = False
    assert process(room, "build", key="environment-late-retry").status_code == 200
    assert len(command(room.runtime, workshop.history)) == 1


def test_concurrent_same_intent_reuses_one_environment_plan_without_new_draw(room, monkeypatch):
    draws = []
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: process(room, "build", 2, key="shared-environment-intent"), range(2)))
    assert [response.status_code for response in results] == [200, 200]
    assert results[0].json() == results[1].json() and len(draws) == 4
    assert len(command(room.runtime, workshop.history)) == 1


def test_distinct_intents_cannot_spend_same_environment_adjusted_remaining_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, ap=8 * UNIT):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda key: process(person, "build", 2, key=key), ["environment-first", "environment-second"]))
        assert sorted(response.status_code for response in results) == [200, 501]
        assert len(command(person.runtime, workshop.history)) == 1


def test_valid_old_plan_with_identical_wallet_ap_and_outputs_cannot_replace_v4_source(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, level=3, environment=True):
        assert process(person, "build").status_code == 200
        with person.runtime.database.transaction() as session:
            craft = session.query(m.BuildingWorkshopCraft).one()
            value, old = craft.definition, craft.definition["processing"]
            legacy = processing.plan(person.runtime.data,
                morale._unpack(person.runtime.data.building_morale_rules, old["frame_before"]), old["qualifications"],
                old["slot_id"], old["formula_id"], old["times"], trace=old["trace"]).definition()
            assert processing.replay(person.runtime.data, legacy).definition() == legacy
            assert legacy["frame_after"] == old["frame_after"] and legacy["inventory_delta"] == old["inventory_delta"]
            base = {key: value[key] for key in ("data_hash", "catalog_hash", "room_ids", "stages")}
            craft.definition = staffed.definition(base, legacy, value["before_morale_id"], value["after_morale_id"])
            session.get(m.DomainEvent, craft.event_id).payload = workshop.payload(craft)
        person.runtime.database.close()
        frozen = rows(person.runtime)
        with pytest.raises(ValueError):
            Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        assert rows(person.runtime) == frozen


def test_read_and_startup_do_not_adopt_environment_source_or_fabricate_population(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        full(person)
        frozen = rows(person.runtime)
        assert not source.environment_enabled(command(person.runtime, manufacture._point)[1].production)
        cold = Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        try:
            assert cold.sync(person.token)["user"] == full(person) and rows(cold) == frozen
            assert not source.environment_enabled(command(cold, manufacture._point)[1].production)
        finally:
            cold.database.close()
