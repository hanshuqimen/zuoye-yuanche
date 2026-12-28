"""Cross-bound original draws, mapped rewards and source capabilities survive restart or reject corruption."""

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
from workshop_outcome_fixture import UNIT, make_room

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


def test_cold_new_local_SQL_and_cached_v5_receipt_preserve_complete_user_and_all_tables(room, tmp_path):
    response = process(room, "build", key="outcome-cold")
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
                result = client.post("/building/workshopSynthesis", json={"formulaId": "build", "times": 1},
                    headers={"secret": room.token, "idempotency-key": "outcome-cold"})
                assert result.status_code == 200 and result.json() == response.json()
            assert rows(restored) == frozen
        finally:
            restored.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage", ["source", "original", "mapped", "selected-int", "index-bool", "quote-extra",
    "receipt-schema", "context-source", "context-downgrade", "event"])
def test_altered_original_mapped_quote_or_source_is_rejected_before_startup_writes(room, damage):
    assert process(room, "build").status_code == 200
    with room.runtime.database.transaction() as session:
        craft = session.query(m.BuildingWorkshopCraft).one()
        changed = copy.deepcopy(craft.definition)
        after = session.get(m.BuildingMoraleVersion, changed["after_morale_id"])
        quote = changed["processing"]["outcome_quotes"][0]
        if damage == "source":
            changed["processing"]["outcome_catalog_hash"] = "other-source"
        elif damage == "original":
            quote["original"]["id"] = "material"
        elif damage == "mapped":
            quote["result"]["id"] = "secondary"
        elif damage == "selected-int":
            quote["selected"] = 1
        elif damage == "index-bool":
            quote["index"] = False
        elif damage == "quote-extra":
            quote["unverified"] = True
        elif damage == "receipt-schema":
            changed["schema"] = staffed.SCHEMA
        elif damage.startswith("context-"):
            value = copy.deepcopy(after.definition)
            context = value["production"]["workshop_context"]
            if damage == "context-source":
                context["outcome_catalog_hash"] = "other-source"
            else:
                value["production"]["workshop_context"] = source.context(room.runtime.data, context["qualifications"])
            after.definition, after.definition_hash = value, fingerprint(value)
            session.get(m.DomainEvent, after.event_id).payload = morale._payload(after)
        else:
            session.get(m.DomainEvent, craft.event_id).payload = {}
        craft.definition = changed
        flag_modified(craft, "definition")
        if damage != "event":
            event = session.get(m.DomainEvent, craft.event_id)
            event.payload = workshop.payload(craft)
            flag_modified(event, "payload")
    room.runtime.database.close()
    if damage in {"selected-int", "index-bool"}:
        field, expected = ("selected", int) if damage == "selected-int" else ("index", bool)
        with sqlite3.connect(room.runtime.database.path) as connection:
            saved = json.loads(connection.execute("SELECT definition FROM building_workshop_crafts").fetchone()[0])
            payload = json.loads(connection.execute("SELECT payload FROM domain_events WHERE id=?", (craft.event_id,)).fetchone()[0])
        assert type(saved["processing"]["outcome_quotes"][0][field]) is expected
        assert type(payload["definition"]["processing"]["outcome_quotes"][0][field]) is expected
    frozen = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == frozen


def test_failure_after_AP_append_rolls_back_all_tables_then_same_key_retries_once(room, monkeypatch):
    full(room)
    frozen, original, failing = rows(room.runtime), workshop.history, True

    def fail(ctx):
        if failing and ctx.read_rows(m.BuildingWorkshopCraft):
            raise RuntimeError("Injected outcome failure after AP append")
        return original(ctx)

    monkeypatch.setattr(workshop, "history", fail)
    with pytest.raises(RuntimeError, match="Injected"):
        process(room, "build", key="outcome-late-retry")
    assert rows(room.runtime) == frozen
    failing = False
    assert process(room, "build", key="outcome-late-retry").status_code == 200
    assert len(command(room.runtime, workshop.history)) == 1


def test_concurrent_same_intent_uses_one_original_draw_and_one_mapping(room, monkeypatch):
    draws = []
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: draws.append(upper) or 0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: process(room, "build", 2, key="shared-outcome-intent"), range(2)))
    assert [response.status_code for response in results] == [200, 200]
    assert results[0].json() == results[1].json() and len(draws) == 4
    assert len(command(room.runtime, workshop.history)) == 1


def test_distinct_intents_cannot_spend_the_same_remaining_outcome_processing_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, ap=6 * UNIT):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda key: process(person, "build", key=key), ["outcome-first-intent", "outcome-second-intent"]))
        assert sorted(response.status_code for response in results) == [200, 501]
        assert len(command(person.runtime, workshop.history)) == 1


def test_mapped_target_inventory_overflow_rolls_back_primary_payment_AP_and_receipts(room, monkeypatch):
    target = room.runtime.building_workshop_outcome_catalog.rules["workshop_formula_drop[020]"].item_id
    command(room.runtime, lambda ctx: ctx.change_item(target, 2_000_000_000 - ctx.balance(target)))
    full(room)
    frozen = rows(room.runtime)
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    assert process(room, "build", key="outcome-target-overflow").status_code == 400
    assert rows(room.runtime) == frozen


def test_valid_legacy_plan_with_equal_inventory_and_AP_cannot_replace_v5_capability(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, level=3, outcome=True):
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


def test_read_and_startup_do_not_adopt_outcome_capability(tmp_path):
    for person in make_room(tmp_path, staffed=False):
        full(person)
        frozen = rows(person.runtime)
        assert not source.outcome_enabled(command(person.runtime, manufacture._point)[1].production)
        cold = Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        try:
            assert cold.sync(person.token)["user"] == full(person) and rows(cold) == frozen
            assert not source.outcome_enabled(command(cold, manufacture._point)[1].production)
        finally:
            cold.database.close()
