"""Source/cut corruption is rejected before startup writes, without weakening DIY."""

import copy
import json
import sqlite3

import pytest
from decomposition_fixture import A, make_room, process
from natural_building_fixture import command
from sqlalchemy.orm.attributes import flag_modified
from test_building_construction_transactions import construct
from test_friend_relations import full
from test_social_shop import rows

from terralocal.server.domain import building_workshop as workshop
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def room(tmp_path):
    yield from make_room(tmp_path)


@pytest.mark.parametrize("damage", [
    "cut-bool", "cut-future", "tip-id", "layout-ids", "reserved", "owned-after", "debit", "output",
    "event-type", "missing-receipt", "missing-layout-event", "current-stock", "catalog", "schema",
    "times", "subject", "wrong-owner", "orphan-event",
])
def test_corrupt_layout_and_processing_sources_fail_before_startup_writes(room, damage):
    runtime = room.runtime
    construct(runtime, "dorm_a", "DORMITORY")
    assert process(room).status_code == 200
    with runtime.database.transaction() as session:
        craft = session.query(m.BuildingWorkshopCraft).one()
        value = copy.deepcopy(craft.definition)
        if damage == "cut-bool":
            value["diy_cut"] = True
        elif damage == "cut-future":
            value["diy_cut"] += 1
        elif damage == "tip-id":
            value["diy_tip_id"] = "00000000-0000-0000-0000-000000000000"
        elif damage == "layout-ids":
            value["layout_ids"] = []
        elif damage == "reserved":
            value["in_use_before"] = 0
        elif damage == "owned-after":
            value["owned_after"] += 1
        elif damage == "debit":
            value["debits"][0]["count"] += 1
        elif damage == "output":
            value["response"]["results"]["count"] += 1
        elif damage == "event-type":
            session.get(m.DomainEvent, craft.event_id).event_type = workshop.EVENT
        elif damage == "catalog":
            craft.catalog_hash = "other-catalog"
        elif damage == "schema":
            value["schema"] = "unknown-furniture-codec"
        elif damage == "times":
            craft.times += 1
        elif damage == "subject":
            craft.formula_id = "unknown-furniture"
        craft.definition = value
        event = session.get(m.DomainEvent, craft.event_id)
        event.payload = workshop.payload(craft)
        if damage == "cut-bool":
            # SQLAlchemy's equality considers True == 1; force the distinct JSON
            # type into the file so startup actually sees the intended damage.
            flag_modified(craft, "definition")
            flag_modified(event, "payload")
    runtime.database.close()
    with sqlite3.connect(runtime.database.path) as database:
        database.execute("PRAGMA foreign_keys=OFF")
        if damage == "missing-receipt":
            database.execute("DELETE FROM building_workshop_crafts")
        elif damage == "missing-layout-event":
            database.execute("DELETE FROM domain_events WHERE event_type='BuildingDiySolutionSaved'")
        elif damage == "current-stock":
            database.execute("UPDATE owned_furniture SET count=0 WHERE item_id=?", (A,))
        elif damage == "wrong-owner":
            database.execute("UPDATE building_workshop_crafts SET account_id=99999")
        elif damage == "orphan-event":
            database.execute(
                "INSERT INTO domain_events(id,account_id,event_type,occurred_at,payload) "
                "SELECT ?,account_id,?,occurred_at,? FROM domain_events WHERE id=?",
                ("00000000-0000-0000-0000-000000000000", workshop.DECOMPOSED, json.dumps({}), craft.event_id),
            )
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == frozen


def test_huge_batch_refuses_without_allocating_per_piece_results_or_changing_any_table(room):
    command(room.runtime, lambda ctx: ctx.change_item(A, 2_000_000_000 - ctx.balance(A)))
    full(room)
    frozen = rows(room.runtime)
    assert process(room, times=2_000_000_000).status_code == 400
    assert rows(room.runtime) == frozen


def test_clock_rewind_cannot_insert_a_processing_event_behind_saved_history(room):
    assert process(room, key="before-rewind").status_code == 200
    with room.runtime.database.transaction() as session:
        state = session.get(m.ServerClockState, 1)
        state.fixed_at -= 1
    frozen = rows(room.runtime)
    assert process(room, key="after-rewind").status_code == 409
    assert rows(room.runtime) == frozen
