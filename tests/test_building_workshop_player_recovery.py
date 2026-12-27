"""Cross-bound AP/craft history survives changes and rejects corrupted saved facts."""

import copy
import sqlite3

import pytest
from natural_building_fixture import command
from test_building_workshop import process
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_player_fixture import make_room

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    yield from make_room(tmp_path)


def test_cold_and_new_local_sql_keep_complete_user_ap_both_histories_and_all_tables(room, tmp_path):
    assert process(room).status_code == 200
    expected, frozen = full(room), rows(room.runtime)
    room.runtime.database.close()
    cold = Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    try:
        assert cold.sync(room.token)["user"] == expected and rows(cold) == frozen
        target = tmp_path / "new-local-staffed"
        target.mkdir()
        import shutil

        shutil.copytree(cold.data.directory, target / "cache" / cold.settings.gamedata_hash)
        cold.database.backup(target / cold.database.path.name)
        accepted = AcceptedDataSnapshot(
            target / "cache" / cold.settings.gamedata_hash,
            room.runtime._natural_reference.reference,
            expected_hash=cold.settings.gamedata_hash,
        )
        restored = Runtime(cold.settings.model_copy(update={"data_dir": target}), accepted_snapshot=accepted)
        try:
            assert restored.sync(room.token)["user"] == expected and rows(restored) == frozen
        finally:
            restored.database.close()
    finally:
        cold.database.close()


def test_later_stationing_and_growth_do_not_change_the_old_processing_qualification_or_cut(room):
    assert process(room).status_code == 200
    earlier = command(room.runtime, workshop.history)[0]
    original = copy.deepcopy(earlier.definition)
    assert (
        post(
            room, "/building/assignChar", {"roomSlotId": "central", "charInstIdList": [3]}, "later-move"
        ).status_code
        == 200
    )

    def grow(ctx):
        ctx.operator(3).level = 3
        ctx.session.flush()
        morale.refresh(ctx)

    command(room.runtime, grow)
    assert command(room.runtime, workshop.history)[0].definition == original
    assert original["processing"]["qualifications"]["3"]["level"] == 1
    assert (
        command(room.runtime, manufacture._point)[1].production["workshop_context"]["qualifications"]["3"][
            "level"
        ]
        == 3
    )
    expected = full(room)
    room.runtime.database.close()
    cold = Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    try:
        assert cold.sync(room.token)["user"] == expected
    finally:
        cold.database.close()


@pytest.mark.parametrize("first_staffed", [False, True])
def test_unstaffed_and_staffed_receipts_coexist_at_their_real_staff_cuts(
    tmp_path, monkeypatch, first_staffed
):
    monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: 0)
    for person in make_room(tmp_path, staffed=first_staffed):
        assert process(person, key="first").status_code == 200
        positions = [-1] if first_staffed else [3]
        assert (
            post(
                person,
                "/building/assignChar",
                {"roomSlotId": "function_a", "charInstIdList": positions},
                "switch-mode",
            ).status_code
            == 200
        )
        assert process(person, key="second").status_code == 200
        records = command(person.runtime, workshop.history)
        assert [row.definition["mode"] for row in records] == (
            ["STAFFED", "UNSTAFFED"] if first_staffed else ["UNSTAFFED", "STAFFED"]
        )
        assert records[0].staff_cut < records[1].staff_cut
        expected = full(person)
        person.runtime.database.close()
        cold = Runtime(person.runtime.settings, accepted_snapshot=person.runtime._natural_reference)
        try:
            assert cold.sync(person.token)["user"] == expected
        finally:
            cold.database.close()


@pytest.mark.parametrize(
    "damage",
    [
        "before-id",
        "after-id",
        "trace",
        "probability",
        "gross",
        "secondary",
        "response",
        "policy",
        "ap-after",
        "ap-source",
        "ap-event",
        "craft-event",
        "missing-craft",
        "missing-ap",
        "wrong-owner",
        "room-cut",
        "staff-cut",
        "times",
        "orphan-processing-command",
        "ap-reference-list",
        "command-reference-list",
    ],
)
def test_corrupt_cross_links_and_results_are_rejected_before_startup_can_write(room, damage):
    assert process(room).status_code == 200
    with room.runtime.database.transaction() as session:
        craft = session.query(m.BuildingWorkshopCraft).one()
        after = session.get(m.BuildingMoraleVersion, craft.definition["after_morale_id"])
        value = copy.deepcopy(craft.definition)
        if damage == "before-id":
            value["before_morale_id"] = value["after_morale_id"]
        elif damage == "ap-reference-list":
            value["before_morale_id"] = []
        elif damage == "after-id":
            value["after_morale_id"] = value["before_morale_id"]
        elif damage == "trace":
            value["processing"]["trace"][0]["success"] = 49
        elif damage == "probability":
            value["processing"]["probability"]["numerator"] += 1
        elif damage == "gross":
            value["debits"][0]["count"] -= 1
        elif damage == "secondary":
            value["processing"]["secondary"][0]["count"] += 1
        elif damage == "response":
            value["response"]["additional"] = []
        elif damage == "policy":
            value["policy"]["payment"] = "netted"
        elif damage in {"ap-after", "ap-source", "orphan-processing-command", "command-reference-list"}:
            altered = copy.deepcopy(after.definition)
            if damage == "ap-after":
                altered["frame"]["workers"]["3"]["ap"]["numerator"] += 1
            elif damage == "ap-source":
                altered["production"]["workshop_context"]["skill_catalog_hash"] = "other"
            elif damage == "command-reference-list":
                altered["command"]["workshop"]["craft_id"] = []
            else:
                altered["command"]["workshop"]["craft_id"] = "00000000-0000-0000-0000-000000000000"
            after.definition, after.definition_hash = altered, fingerprint(altered)
            session.get(m.DomainEvent, after.event_id).payload = morale._payload(after)
        elif damage == "ap-event":
            session.get(m.DomainEvent, after.event_id).payload = {}
        elif damage == "craft-event":
            session.get(m.DomainEvent, craft.event_id).payload = {}
        elif damage == "missing-craft":
            session.delete(craft)
        elif damage in {"missing-ap", "wrong-owner"}:
            pass  # Damage the closed file below; live foreign keys correctly reject both edits.
        elif damage == "room-cut":
            craft.room_cut -= 1
        elif damage == "staff-cut":
            craft.staff_cut -= 1
        else:
            craft.times += 1
        craft.definition = value
        if damage not in {"craft-event", "missing-craft"}:
            session.get(m.DomainEvent, craft.event_id).payload = workshop.payload(craft)
    room.runtime.database.close()
    if damage in {"missing-ap", "wrong-owner"}:
        with sqlite3.connect(room.runtime.database.path) as database:
            database.execute("PRAGMA foreign_keys=OFF")
            if damage == "missing-ap":
                database.execute("DELETE FROM building_morale_versions WHERE id=?", (after.id,))
            else:
                database.execute(
                    "UPDATE building_workshop_crafts SET account_id=account_id+1000 WHERE id=?", (craft.id,)
                )
                database.execute(
                    "UPDATE domain_events SET account_id=account_id+1000 WHERE id=?", (craft.event_id,)
                )
    frozen = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == frozen
