"""Room ownership tasks consume real completed construction, across all categories."""

import pytest
from natural_building_fixture import command
from natural_building_fixture import start as start_runtime
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_mission_fixture import progress
from workshop_mission_fixture import tables as workshop_tables
from workshop_player_fixture import make_room as player_room

from terralocal.server.domain import building_construction as construction
from terralocal.server.domain import room_missions as rooms
from terralocal.server.domain import workshop_missions
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.room_missions import rule
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime


def tables():
    values = workshop_tables()
    table = values["mission_table"]
    groups = [
        ("room_guide", "GUIDE", None, None, [("room_g_ws", 1, 2, "WORKSHOP", None)]),
        ("room_main", "MAIN", None, None, [("room_m_ws", 1, 3, "WORKSHOP", None)]),
        ("room_sub", "SUB", None, None, [("room_s_first", 1, 1, "WORKSHOP", None),
            ("room_s_after", 1, 3, "WORKSHOP", "room_s_first"), ("room_s_power", 2, 2, "POWER", None),
            ("room_s_meeting", 1, 1, "MEETING", None)]),
        ("room_gate", "SUB", None, "main_00-11#f#", [("room_s_gate", 1, 1, "WORKSHOP", None)]),
        ("room_future", "SUB", "guide_root", None, [("room_s_future", 1, 1, "WORKSHOP", None)]),
    ]
    for group, category, previous, gate, entries in groups:
        table["missionGroups"][group] = {"id": group, "type": category, "missionIds": [row[0] for row in entries],
            "preMissionGroup": previous, "period": None, "startTs": -1, "endTs": -1,
            "rewards": [{"id": "4001", "type": "GOLD", "count": 2}] if category == "GUIDE" else None}
        if category == "GUIDE":
            info = table["guideMissionGroupInfo"]
            info[group] = {"groupId": group, "sortId": max(row["sortId"] for row in info.values()) + 1}
        for ident, count, level, room, predecessor in entries:
            table["missions"][ident] = {"id": ident, "type": category, "template": "HasRoom", "templateType": "0",
                "param": ["0", str(count), str(level), room], "missionGroup": group, "periodicalPoint": 0,
                "countEndTs": -1, "preMissionIds": [predecessor] if predecessor else None,
                "unlockCondition": "StageCondition" if gate else None, "unlockParam": ["3", gate] if gate else None,
                "rewards": [{"id": "4001", "type": "GOLD", "count": 2}]}
    return values


@pytest.fixture
def room(tmp_path):
    yield from player_room(tmp_path, values=tables(), staffed=False)


def test_main_sub_guide_count_matching_room_kind_level_and_current_slot_only(room):
    before = full(room)
    assert progress(room, "room_g_ws") == progress(room, "room_m_ws") == progress(room, "room_s_first") == 1
    assert progress(room, "room_s_after") is None
    assert progress(room, "room_s_power") == 1 and progress(room, "room_s_meeting") == 0
    assert progress(room, "room_s_gate") is progress(room, "room_s_future") is None
    assert full(room) == before and command(room.runtime, workshop_missions.history) is None


def test_native_upgrades_advance_exact_level_and_keep_one_room_despite_three_versions(tmp_path):
    for person in player_room(tmp_path, values=tables(), staffed=False, level=1):
        before = full(person)
        assert progress(person, "room_g_ws") == progress(person, "room_m_ws") == 0
        assert post(person, "/mission/confirmMission", {"missionId": "room_s_first"}, seqnum="claim-owned-room").status_code == 200
        assert progress(person, "room_s_after") == 0
        upgraded = post(person, "/building/upgradeRoom", {"roomSlotId": "function_a", "targetLevel": 2}, "upgrade-room-task-two")
        assert upgraded.status_code == 200
        assert progress(person, "room_g_ws") == 1 and progress(person, "room_m_ws") == 0
        before = full(person)
        upgraded = post(person, "/building/upgradeRoom", {"roomSlotId": "function_a", "targetLevel": 3}, "upgrade-room-task-three")
        assert upgraded.status_code == 200 and apply(before, upgraded.json()["playerDataDelta"]) == full(person)
        assert progress(person, "room_m_ws") == progress(person, "room_s_after") == 1
        versions = command(person.runtime, construction.history)[2]
        assert len([row for row in versions if row.slot_id == "function_a"]) == 3
        assert command(person.runtime, lambda ctx: rooms.value(ctx, ctx.data.table("mission_table")["missions"]["room_m_ws"])) == 1
        frozen = rows(person.runtime)
        assert post(person, "/building/upgradeRoom", {"roomSlotId": "function_a", "targetLevel": 3}, "upgrade-room-task-three").json() == upgraded.json()
        assert rows(person.runtime) == frozen


def test_missing_native_base_is_not_replaced_with_a_successful_legacy_default(tmp_path):
    runtime = start_runtime(tmp_path, tables())
    try:
        definition = runtime.data.table("mission_table")["missions"]["room_m_ws"]
        assert command(runtime, lambda ctx: rooms.value(ctx, definition)) is None
        runtime.sync(runtime._test_token)
        assert command(runtime, lambda ctx: ctx.session.get(m.MissionProgress, (1, "room_m_ws", "permanent")).progress) == 0
    finally:
        runtime.database.close()


def test_late_room_predicate_failure_rolls_back_upgrade_resources_and_all_tables(tmp_path, monkeypatch):
    for person in player_room(tmp_path, values=tables(), staffed=False, level=1):
        full(person)
        frozen = rows(person.runtime)
        original = rooms.reconcile

        def fail(ctx):
            changed = original(ctx)
            if construction.history(ctx)[3]["function_a"].level == 2:
                raise DomainError("QA_ROOM_TASK_ROLLBACK", "Authored room predicate rollback", 409)
            return changed
        with monkeypatch.context() as local:
            local.setattr(rooms, "reconcile", fail)
            result = post(person, "/building/upgradeRoom", {"roomSlotId": "function_a", "targetLevel": 2}, "room-task-late-failure")
            assert result.status_code == 409
        assert rows(person.runtime) == frozen
        assert post(person, "/building/upgradeRoom", {"roomSlotId": "function_a", "targetLevel": 2}, "room-task-late-failure").status_code == 200
        assert progress(person, "room_g_ws") == 1


def test_corrupt_room_history_is_rejected_instead_of_skipped_or_used_for_progress(room):
    full(room)
    with room.runtime.database.transaction() as session:
        row = next(row for row in session.query(m.BuildingRoomVersion).filter_by(account_id=room.id).all()
            if row.slot_id == "function_a")
        row.definition_hash = "damaged-room-input"
    frozen = rows(room.runtime)
    with pytest.raises(DomainError):
        command(room.runtime, rooms.reconcile)
    assert rows(room.runtime) == frozen


def test_room_predicates_and_claim_state_survive_cold_without_extra_progress(room):
    full(room)
    assert post(room, "/mission/confirmMission", {"missionId": "room_s_first"}, seqnum="claim-before-cold").status_code == 200
    expected, frozen = full(room), rows(room.runtime)
    previous = room.runtime
    previous.database.close()
    cold = Runtime(previous.settings, accepted_snapshot=previous._natural_reference)
    try:
        assert cold.sync(room.token)["user"] == expected and rows(cold) == frozen
    finally:
        cold.database.close()


def test_two_matching_completed_facilities_satisfy_a_two_room_target(tmp_path):
    runtime = start_runtime(tmp_path, tables())
    try:
        def prepare(ctx):
            source = runtime.construction_catalog
            construction.prepare(ctx, list(source.slot_ids), {
                "central": {"room_id": "CONTROL", "level": 3},
                "output_a": {"room_id": "POWER", "level": 2},
                "output_b": {"room_id": "POWER", "level": 2}},
                labor_value=source.capacity(source.slot_ids), reason="Explicit authored two-facility predicate QA")
        command(runtime, prepare)
        runtime.sync(runtime._test_token)
        assert command(runtime, lambda ctx: ctx.session.get(m.MissionProgress, (1, "room_s_power", "permanent")).progress) == 2
    finally:
        runtime.database.close()


def test_real_room_predicate_claim_unlocks_only_later_synthesis_progress(tmp_path):
    from test_building_workshop import process

    values = tables()
    values["mission_table"]["missions"]["ws_sub_count"]["preMissionIds"] = ["room_s_first"]
    for person in player_room(tmp_path, values=values, staffed=False):
        full(person)
        assert progress(person, "room_s_first") == 1 and progress(person, "ws_sub_count") is None
        assert process(person, "skill", 2, "before-room-claim").status_code == 200
        assert progress(person, "ws_sub_count") is None
        result = post(person, "/mission/confirmMission", {"missionId": "room_s_first"}, seqnum="unlock-real-room-task")
        assert result.status_code == 200 and progress(person, "ws_sub_count") == 0
        assert process(person, "skill", 2, "after-room-claim").status_code == 200
        assert progress(person, "ws_sub_count") == 4
        assert len(command(person.runtime, workshop_missions.history)["counted"]) == 2


@pytest.mark.parametrize("category", ["MAIN", "SUB", "GUIDE"])
def test_each_supported_category_uses_the_same_explicit_count_and_minimum_level(category):
    assert rule({"type": category, "template": "HasRoom", "templateType": "0", "param": ["0", "2", "3", "POWER"]}) == {
        "template": "HasRoom", "target": 2, "minimum_level": 3, "room_id": "POWER"}


@pytest.mark.parametrize("params,category,subtype", [(["0", "1", "1"], "SUB", "0"),
    (["0", "1", "0", "WORKSHOP"], "SUB", "0"), (["0", "1", "10", "WORKSHOP"], "SUB", "0"),
    (["0", "1", "1", "unknown-room"], "SUB", "0"), (["0", "1", "1", "WORKSHOP"], "DAILY", "0"),
    (["0", 1, "1", "WORKSHOP"], "MAIN", "0"), (["0", "1", "1", "WORKSHOP"], "SUB", "1")])
def test_unknown_room_layouts_are_explicitly_rejected(params, category, subtype):
    with pytest.raises(DomainError):
        rule({"type": category, "template": "HasRoom", "templateType": subtype, "param": params})
