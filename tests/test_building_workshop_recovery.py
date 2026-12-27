"""Durable material receipts, historical staffing cuts and additive migration."""

import copy
import sqlite3
import uuid

import pytest
from natural_building_fixture import command
from test_building_workshop import process
from test_friend_relations import full
from test_social_shop import rows
from workshop_fixture import make_room

from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_workshop as workshop
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import CLUE_RECYCLE_REVISION, REVISION
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def room(tmp_path):
    yield from make_room(tmp_path)


def test_complete_view_all_tables_and_receipts_survive_cold_and_new_local_sql(room, tmp_path):
    assert process(room).status_code == 200
    # A later placement does not rewrite the earlier unstaffed qualification.
    command(room.runtime, lambda ctx: staffing.assign(ctx, "function_a", [1]))
    user, frozen = full(room), rows(room.runtime)
    original = room.runtime
    original.database.close()
    cold = Runtime(original.settings, accepted_snapshot=original._natural_reference)
    try:
        assert cold.sync(room.token)["user"] == user and rows(cold) == frozen
        assert command(cold, workshop.history)[0].staff_cut == 0
        target = tmp_path / "new-local-workshop"
        target.mkdir()
        import shutil

        shutil.copytree(cold.data.directory, target / "cache" / cold.settings.gamedata_hash)
        cold.database.backup(target / cold.database.path.name)
        accepted = AcceptedDataSnapshot(
            target / "cache" / cold.settings.gamedata_hash,
            original._natural_reference.reference,
            expected_hash=cold.settings.gamedata_hash,
        )
        local = Runtime(cold.settings.model_copy(update={"data_dir": target}), accepted_snapshot=accepted)
        try:
            assert local.sync(room.token)["user"] == user and rows(local) == frozen
        finally:
            local.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize(
    "damage",
    [
        "cost",
        "main-output",
        "secondary",
        "mode",
        "catalog",
        "room-cut",
        "staff-cut",
        "room-id",
        "times",
        "future-time",
        "event",
        "orphan-event",
        "orphan-receipt",
        "missing-table",
        "wrong-stamp",
    ],
)
def test_bad_receipts_are_rejected_before_startup_changes_any_table(room, damage):
    assert process(room).status_code == 200
    with room.runtime.database.transaction() as session:
        row = session.query(m.BuildingWorkshopCraft).one()
        if damage in {"cost", "main-output", "secondary", "mode"}:
            value = copy.deepcopy(row.definition)
            if damage == "cost":
                value["debits"][0]["count"] -= 1
            elif damage == "main-output":
                value["response"]["results"]["count"] += 1
            elif damage == "secondary":
                value["response"]["additional"] = [{"id": "secondary", "type": "MATERIAL", "count": 1}]
            else:
                value["mode"] = "STAFFED"
            row.definition = value
        elif damage == "catalog":
            row.catalog_hash = "unverified"
        elif damage == "room-cut":
            row.room_cut += 1
        elif damage == "staff-cut":
            row.staff_cut += 1
        elif damage == "room-id":
            row.room_version_id = session.query(m.BuildingRoomVersion).filter_by(room_id="CONTROL").one().id
        elif damage == "times":
            row.times += 1
        elif damage == "future-time":
            row.processed_at += 1
            session.get(m.DomainEvent, row.event_id).occurred_at = row.processed_at
        if damage not in {"event", "orphan-event", "orphan-receipt", "missing-table", "wrong-stamp"}:
            session.get(m.DomainEvent, row.event_id).payload = workshop.payload(row)
        elif damage == "event":
            session.get(m.DomainEvent, row.event_id).payload = {"value": 1}
        elif damage == "orphan-event":
            session.add(
                m.DomainEvent(
                    id=str(uuid.uuid4()),
                    account_id=1,
                    event_type=workshop.EVENT,
                    occurred_at=row.processed_at,
                    payload=workshop.payload(row),
                )
            )
        elif damage == "orphan-receipt":
            session.delete(row)
    room.runtime.database.close()
    with sqlite3.connect(room.runtime.database.path) as db:
        if damage == "missing-table":
            db.execute("DROP TABLE building_workshop_crafts")
        elif damage == "wrong-stamp":
            db.execute("UPDATE alembic_version SET version_num=?", (CLUE_RECYCLE_REVISION,))
    frozen = rows(room.runtime)
    with pytest.raises(ValueError):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == frozen


def old_save(room):
    room.runtime.database.close()
    with sqlite3.connect(room.runtime.database.path) as db:
        db.execute("DROP TABLE building_workshop_crafts")
        db.execute("UPDATE alembic_version SET version_num=?", (CLUE_RECYCLE_REVISION,))
    return rows(room.runtime)


def test_0085_upgrade_adds_one_empty_table_and_preserves_all_existing_rows(room):
    frozen = old_save(room)
    cold = Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    try:
        after = rows(cold)
        assert (
            set(after) - set(frozen) == {"building_workshop_crafts"}
            and after["building_workshop_crafts"] == []
        )
        assert after["alembic_version"] == [(REVISION,)]
        assert all(after[name] == value for name, value in frozen.items() if name != "alembic_version")
    finally:
        cold.database.close()


def test_failed_0085_ddl_preserves_all_old_rows_and_version(room, monkeypatch):
    frozen = old_save(room)

    def fail(*args, **kwargs):
        raise RuntimeError("Injected workshop DDL failure")

    monkeypatch.setattr(m.BuildingWorkshopCraft.__table__, "create", fail)
    with pytest.raises(RuntimeError, match="Injected workshop DDL failure"):
        Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    assert rows(room.runtime) == frozen


def test_live_command_rejects_downgraded_schema_without_incompatible_receipts(room):
    full(room)
    with room.runtime.database.transaction() as session:
        session.connection().exec_driver_sql(
            "UPDATE alembic_version SET version_num=?", (CLUE_RECYCLE_REVISION,)
        )
    frozen = rows(room.runtime)
    assert process(room).status_code == 503 and rows(room.runtime) == frozen


def test_historical_nonempty_staff_cut_stays_valid_when_worker_moves_after_crafting(room):
    command(room.runtime, lambda ctx: staffing.assign(ctx, "central", [1]))
    assert process(room).status_code == 200
    assert command(room.runtime, workshop.history)[0].staff_cut == 1
    command(room.runtime, lambda ctx: staffing.assign(ctx, "function_a", [1]))
    frozen, expected = rows(room.runtime), full(room)
    room.runtime.database.close()
    cold = Runtime(room.runtime.settings, accepted_snapshot=room.runtime._natural_reference)
    try:
        assert cold.sync(room.token)["user"] == expected and rows(cold) == frozen
    finally:
        cold.database.close()
