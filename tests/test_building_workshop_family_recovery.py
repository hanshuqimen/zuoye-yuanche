"""New probability provenance is required even for identical old-plan outcomes."""

import copy
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from natural_building_fixture import command
from test_building_workshop import process
from test_friend_relations import full
from test_social_shop import rows
from workshop_family_fixture import CRYSTAL, UNIT, make_room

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
    yield from make_room(tmp_path, cost_rule=CRYSTAL)


def test_cold_new_local_sql_and_cached_v3_receipt_preserve_complete_user_and_every_table(room, tmp_path):
    response = process(room, "build", key="family-cold")
    assert response.status_code == 200
    expected, frozen = full(room), rows(room.runtime)
    room.runtime.database.close()
    cold = Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    try:
        assert cold.sync(room.token)["user"] == expected and rows(cold) == frozen
        target = tmp_path / "family-local-sql"
        target.mkdir()
        shutil.copytree(cold.data.directory, target / "cache" / cold.settings.gamedata_hash)
        cold.database.backup(target / cold.database.path.name)
        accepted = AcceptedDataSnapshot(target / "cache" / cold.settings.gamedata_hash,
            room.runtime._natural_reference.reference, expected_hash=cold.settings.gamedata_hash)
        restored = Runtime(cold.settings.model_copy(update={"data_dir": target}), accepted_snapshot=accepted)
        try:
            assert restored.sync(room.token)["user"] == expected and rows(restored) == frozen
            with TestClient(create_game_app(restored)) as client:
                cached = client.post("/building/workshopSynthesis", json={"formulaId": "build", "times": 1},
                    headers={"secret": room.token, "idempotency-key": "family-cold"})
                assert cached.status_code == 200 and cached.json() == response.json()
            assert rows(restored) == frozen
        finally:
            restored.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", [
    "family-hash", "ap-family-hash", "drop-family", "drop-selection", "plan-v2", "probability", "trace-bool", "craft-event",
])
def test_altered_probability_or_source_is_rejected_before_startup_writes(room, damage):
    assert process(room, "build").status_code == 200
    with room.runtime.database.transaction() as session:
        craft = session.query(m.BuildingWorkshopCraft).one()
        value = copy.deepcopy(craft.definition)
        after = session.get(m.BuildingMoraleVersion, value["after_morale_id"])
        if damage == "family-hash":
            value["processing"]["family_catalog_hash"] = "other-source"
        elif damage == "plan-v2":
            value["processing"]["schema"] = processing.SELECTED_SCHEMA
        elif damage == "probability":
            value["processing"]["probability"]["numerator"] += 1
        elif damage == "trace-bool":
            value["processing"]["trace"][0]["success"] = True
        elif damage == "craft-event":
            session.get(m.DomainEvent, craft.event_id).payload = {}
        else:
            changed = copy.deepcopy(after.definition)
            context = changed["production"]["workshop_context"]
            if damage == "ap-family-hash":
                context["family_catalog_hash"] = "other-source"
            elif damage == "drop-family":
                changed["production"]["workshop_context"] = source.context(room.runtime.data, context["qualifications"], selection=True)
            else:
                del context["selection_catalog_hash"]
            after.definition, after.definition_hash = changed, fingerprint(changed)
            session.get(m.DomainEvent, after.event_id).payload = morale._payload(after)
        craft.definition = value
        if damage != "craft-event":
            session.get(m.DomainEvent, craft.event_id).payload = workshop.payload(craft)
    room.runtime.database.close()
    frozen = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == frozen


def test_late_ap_failure_rolls_back_wallet_histories_and_protocol_then_same_key_succeeds(room, monkeypatch):
    full(room)
    frozen, original, failing = rows(room.runtime), workshop.history, True

    def fail(ctx):
        if failing and ctx.read_rows(m.BuildingWorkshopCraft):
            raise RuntimeError("Injected family probability failure after AP append")
        return original(ctx)

    monkeypatch.setattr(workshop, "history", fail)
    with pytest.raises(RuntimeError, match="Injected"):
        process(room, "build", key="family-rollback")
    assert rows(room.runtime) == frozen
    failing = False
    assert process(room, "build", key="family-rollback").status_code == 200
    assert len(command(room.runtime, workshop.history)) == 1


def test_concurrent_same_intent_reuses_plan_without_second_draw_or_debit(room, monkeypatch):
    draws = []
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: process(room, "build", 2, key="family-shared-intent"), range(2)))
    assert [response.status_code for response in responses] == [200, 200]
    assert responses[0].json() == responses[1].json() and len(draws) == 4
    assert len(command(room.runtime, workshop.history)) == 1


def test_distinct_intents_cannot_spend_the_same_last_reduced_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, cost_rule=CRYSTAL, ap=6 * UNIT):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda key: process(person, "build", 2, key=key), ["family-first", "family-second"]))
        assert sorted(result.status_code for result in results) == [200, 501]
        assert len(command(person.runtime, workshop.history)) == 1


def test_valid_v2_plan_with_identical_outputs_cannot_replace_family_v3_provenance(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, cost_rule=CRYSTAL, family_level=3, family_adopted=True):
        assert process(person, "build").status_code == 200
        with person.runtime.database.transaction() as session:
            craft = session.query(m.BuildingWorkshopCraft).one()
            value, old = craft.definition, craft.definition["processing"]
            legacy = processing.plan(person.runtime.data,
                morale._unpack(person.runtime.data.building_morale_rules, old["frame_before"]),
                old["qualifications"], old["slot_id"], old["formula_id"], old["times"], trace=old["trace"], selection=True).definition()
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


def test_startup_and_read_do_not_adopt_family_rules(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        full(person)
        frozen = rows(person.runtime)
        assert not source.family_enabled(command(person.runtime, manufacture._point)[1].production)
        cold = Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        try:
            assert cold.sync(person.token)["user"] == full(person) and rows(cold) == frozen
            assert not source.family_enabled(command(cold, manufacture._point)[1].production)
        finally:
            cold.database.close()
