"""Real synthesis receipts, rather than balances or request counts, advance tasks."""

import copy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from natural_building_fixture import command
from test_building_workshop import balance, process
from test_friend_relations import full, post
from test_social_shop import rows
from workshop_mission_fixture import history, make_room, progress

from terralocal.server.domain import building_workshop as workshop
from terralocal.server.domain import building_workshop_processing as processing
from terralocal.server.domain import workshop_missions as tasks
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.workshop_missions import rule
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply


@pytest.fixture
def room(tmp_path):
    yield from make_room(tmp_path)


def test_unstaffed_multiple_primary_outputs_count_items_and_project_the_complete_delta(room):
    before = full(room)
    response = process(room, "skill", 2)
    assert response.status_code == 200
    assert response.json()["results"]["count"] == 4 and not response.json()["additional"]
    assert progress(room, "ws_sub_count") == 4 and progress(room, "ws_sub_after") is None
    assert progress(room, "ws_guide_bonus") == 0
    assert apply(before, response.json()["playerDataDelta"]) == full(room)
    ledger = history(room)
    assert len(ledger["counted"]) == 1
    assert next(iter(ledger["counted"].values()))["amounts"] == {"ws_sub_count": 4}


def test_staffed_secondary_units_are_occurrences_and_not_primary_material_credit(tmp_path, monkeypatch):
    for person in make_room(tmp_path, staffed=True):
        def draw(upper):
            return 0 if upper != 5 else 4
        monkeypatch.setattr(processing.secrets, "randbelow", draw)
        response = process(person, "build", 2)
        assert response.status_code == 200
        assert response.json()["additional"] == [{"id": "material", "type": "MATERIAL", "count": 2}] * 2
        assert progress(person, "ws_guide_primary") == progress(person, "ws_sub_crafted") == 2
        assert progress(person, "ws_guide_bonus") == 2
        assert progress(person, "ws_sub_material") == progress(person, "ws_sub_secondary") == 0
        assert next(iter(history(person)["counted"].values()))["facts"]["byproduct_occurrences"] == 2


def test_cash_or_other_inventory_rewards_do_not_adopt_or_increment_workshop_tasks(room):
    full(room)
    command(room.runtime, lambda ctx: ctx.rewards([{"id": "crafted", "type": "MATERIAL", "count": 5}]))
    assert progress(room, "ws_guide_primary") == 0 and progress(room, "ws_sub_crafted") == 0
    assert history(room) is None
    command(room.runtime, lambda ctx: ctx.emit("ShopPurchased", item_id="crafted"))
    assert history(room) is None and progress(room, "ws_guide_primary") == 0


def test_cached_retry_and_repeated_internal_delivery_keep_one_credit_and_one_payment(room):
    response = process(room, "skill", 2, "same-craft")
    assert response.status_code == 200
    frozen = rows(room.runtime)
    assert process(room, "skill", 2, "same-craft").json() == response.json()
    command(room.runtime, lambda ctx: tasks.record(ctx, workshop.history(ctx)[-1]))
    assert rows(room.runtime) == frozen
    assert progress(room, "ws_sub_count") == 4 and len(history(room)["counted"]) == 1


def test_parallel_same_key_has_one_source_and_parallel_new_keys_have_distinct_real_crafts(room):
    with ThreadPoolExecutor(max_workers=3) as pool:
        same = list(pool.map(lambda _: process(room, "build", 1, "parallel-same"), range(3)))
    assert all(result.status_code == 200 for result in same)
    assert len(history(room)["counted"]) == 1
    with ThreadPoolExecutor(max_workers=3) as pool:
        separate = list(pool.map(lambda key: process(room, "build", 1, key), ["parallel-a", "parallel-b", "parallel-c"]))
    assert all(result.status_code == 200 for result in separate)
    assert progress(room, "ws_sub_crafted") == 4 and len(history(room)["counted"]) == 4


def test_stage_and_group_gates_remain_locked_and_individual_predecessor_needs_a_new_craft(room):
    assert process(room).status_code == 200
    assert progress(room, "ws_guide_after") == 0
    for ident in ("ws_guide_gated", "ws_guide_later", "ws_sub_gated", "ws_sub_later"):
        assert progress(room, ident) is None
    assert post(room, "/mission/confirmMission", {"missionId": "ws_guide_primary"}, seqnum="claim-primary").status_code == 200
    assert progress(room, "ws_guide_after") == 0
    assert process(room, key="after-claim").status_code == 200
    assert progress(room, "ws_guide_primary") == 1 and progress(room, "ws_guide_after") == 1


def test_sub_claim_and_auto_claim_do_not_retroactively_count_a_locked_successor(room):
    assert process(room, "skill", 2).status_code == 200
    before = balance(room, "4001")
    response = post(room, "/mission/autoConfirmMissions", {"type": "SUB"}, "claim-sub")
    assert response.status_code == 200
    assert balance(room, "4001") == before + 3
    assert progress(room, "ws_sub_after") == 0
    assert process(room, "skill", 2, "later-primary").status_code == 200
    assert progress(room, "ws_sub_after") == 4
    again = post(room, "/mission/autoConfirmMissions", {"type": "SUB"}, "claim-after")
    assert again.status_code == 200 and balance(room, "4001") == before + 6
    frozen = rows(room.runtime)
    assert post(room, "/mission/autoConfirmMissions", {"type": "SUB"}, "claim-after").json() == again.json()
    assert rows(room.runtime) == frozen


def test_failure_after_task_credit_rolls_back_all_tables_and_same_key_retry_counts_once(room, monkeypatch):
    full(room)
    frozen = rows(room.runtime)
    original = tasks.record

    def fail(ctx, craft):
        original(ctx, craft)
        raise DomainError("QA_WORKSHOP_TASK_ROLLBACK", "Authored late task failure", 409)
    with monkeypatch.context() as patch:
        patch.setattr(tasks, "record", fail)
        assert process(room, "skill", 2, "late-failure").status_code == 409
    assert rows(room.runtime) == frozen and history(room) is None
    assert process(room, "skill", 2, "late-failure").status_code == 200
    assert progress(room, "ws_sub_count") == 4 and len(history(room)["counted"]) == 1


def test_rejected_material_cost_does_not_create_a_task_source_or_baseline(room):
    full(room)
    frozen = rows(room.runtime)
    assert process(room, "build", 1000).status_code == 400
    assert rows(room.runtime) == frozen and history(room) is None


@pytest.mark.parametrize("damage", ["account", "time", "id", "definition"])
def test_fabricated_or_changed_crafts_cannot_credit_tasks(room, damage):
    assert process(room).status_code == 200
    frozen = rows(room.runtime)

    def attempt(ctx):
        real = workshop.history(ctx)[-1]
        fake = SimpleNamespace(id=real.id, account_id=real.account_id, processed_at=real.processed_at,
            definition=copy.deepcopy(real.definition))
        if damage == "account":
            fake.account_id += 1
        elif damage == "time":
            fake.processed_at += 1
        elif damage == "id":
            fake.id = "00000000-0000-4000-8000-000000000001"
        else:
            fake.definition["response"]["results"]["count"] += 1
        tasks.record(ctx, fake)
    with pytest.raises(DomainError):
        command(room.runtime, attempt)
    assert rows(room.runtime) == frozen


def test_old_crafts_remain_legacy_and_are_never_replayed_from_reads_or_baseline_adoption(room, monkeypatch):
    source = room.runtime.data.workshop_mission_catalog
    with monkeypatch.context() as patch:
        patch.setattr(room.runtime.data, "workshop_mission_catalog", None)
        assert process(room, "build", 2, "legacy-before-consumer").status_code == 200
    assert room.runtime.data.workshop_mission_catalog is source
    legacy = copy.deepcopy(command(room.runtime, workshop.history)[0].definition)
    full(room)
    assert history(room) is None and progress(room, "ws_sub_crafted") == 0
    assert process(room, "build", 1, "new-consumer-craft").status_code == 200
    state = history(room)
    assert state["baseline"].payload["definition"]["cut"] == 1
    assert progress(room, "ws_sub_crafted") == 1 and len(state["counted"]) == 1
    assert command(room.runtime, workshop.history)[0].definition == legacy


@pytest.mark.parametrize("template,params,subtype,category", [
    ("WorkshopSynthesis", ["0", "1"], "0", "SUB"),
    ("WorkshopSynthesis", ["0", "1", ""], "0", "SUB"),
    ("WorkshopSynthesis", ["1", "1", "crafted"], "1", "SUB"),
    ("WorkshopSynthesis", ["0", "-1", "crafted"], "0", "SUB"),
    ("WorkshopSynthesis", ["0", "1", "crafted"], "1", "SUB"),
    ("WorkshopSynthesis", ["0", "1", "crafted"], "0", "DAILY"),
    ("WorkshopExBonus", ["0", "1", "crafted"], "0", "GUIDE"),
    ("WorkshopExBonus", ["0", 1], "0", "GUIDE"),
])
def test_unknown_task_layouts_never_use_a_default_count(template, params, subtype, category):
    with pytest.raises(DomainError):
        rule({"type": category, "template": template, "param": params, "templateType": subtype})


def test_furniture_decomposition_never_counts_material_synthesis_and_does_not_break_later_credit(tmp_path):
    from decomposition_fixture import PARTS, A, add_decomposition
    from decomposition_fixture import process as decompose
    from workshop_mission_fixture import tables

    values = add_decomposition(tables())
    target = values["mission_table"]["missions"]["ws_sub_crafted"]
    target["param"][2] = PARTS
    for person in make_room(tmp_path, values=values):
        command(person.runtime, lambda ctx: ctx.change_item(A, 2))
        full(person)
        assert decompose(person).status_code == 200
        assert progress(person, "ws_sub_crafted") == 0 and history(person) is None
        assert process(person, "skill", 2, "after-decomposition").status_code == 200
        saved = history(person)
        assert saved["baseline"].payload["definition"]["cut"] == 1 and len(saved["counted"]) == 1
        assert decompose(person, key="after-task-adoption").status_code == 200
        assert progress(person, "ws_sub_crafted") == 0 and len(history(person)["counted"]) == 1
        assert process(person, "skill", 1, "after-second-decomposition").status_code == 200
        assert progress(person, "ws_sub_count") == 6 and len(history(person)["counted"]) == 2


def test_other_account_cannot_observe_or_advance_the_owners_task_ledger(room):
    from terralocal.server.domain import accounts

    with room.runtime.database.transaction() as session:
        owner = accounts.create_account(session, room.runtime.data, "WorkshopTaskOther")
        token = accounts.login(session, room.runtime.settings, name="WorkshopTaskOther")["secret"]
        other_id = owner.id
    other = SimpleNamespace(runtime=room.runtime, client=room.client, token=token, id=other_id)
    expected = full(other)
    assert process(room).status_code == 200
    craft = command(room.runtime, workshop.history)[-1]
    with pytest.raises(DomainError):
        command(room.runtime, lambda ctx: tasks.record(ctx, craft), other_id)
    assert full(other) == expected and history(other) is None
    assert progress(other, "ws_guide_primary") == 0
    with room.runtime.database.transaction(write=False) as session:
        assert tasks.FLAG not in session.get(m.PlayerProfile, other_id).flags


def test_synthesis_does_not_increment_periodic_manufacture_or_other_daily_sources(tmp_path):
    from periodic_fixture import mission_table
    from workshop_mission_fixture import tables

    values, periodic = tables(), mission_table()
    for key in ("missions", "missionGroups"):
        values["mission_table"][key].update(periodic.pop(key))
    values["mission_table"].update(periodic)
    for person in make_room(tmp_path, values=values):
        before = full(person)["mission"]["missions"]
        assert process(person).status_code == 200
        after = full(person)["mission"]["missions"]
        assert after["DAILY"] == before["DAILY"] and after["WEEKLY"] == before["WEEKLY"]
        with person.runtime.database.transaction(write=False) as session:
            assert not session.query(m.PeriodicMissionEvent).filter_by(account_id=person.id).all()


def test_counter_guaranteed_byproduct_advances_the_same_occurrence_task_once(tmp_path, monkeypatch):
    from workshop_bonus_player_fixture import make_room as bonus_room
    from workshop_bonus_player_fixture import prime_cause
    from workshop_bonus_player_fixture import tables as bonus_tables
    from workshop_mission_fixture import tables

    for person in bonus_room(tmp_path, values=tables(bonus_tables())):
        monkeypatch.setattr(processing.secrets, "randbelow", lambda upper: upper - 1)
        prime_cause(person)
        assert progress(person, "ws_guide_bonus") == 0
        result = process(person, "self", 1, "guaranteed-task-source")
        assert result.status_code == 200 and len(result.json()["additional"]) == 1
        assert progress(person, "ws_guide_bonus") == 1
        frozen = rows(person.runtime)
        assert process(person, "self", 1, "guaranteed-task-source").json() == result.json()
        assert rows(person.runtime) == frozen


@pytest.mark.parametrize("damage", ["unknown-item", "missing-group", "bad-id", "missing-prior", "mission-cycle", "group-cycle"])
def test_catalog_rejects_unknown_targets_and_broken_prerequisites_without_defaulting(room, damage):
    from terralocal.server.gamedata.workshop_missions import WorkshopMissionCatalog

    table = copy.deepcopy(room.runtime.data.table("mission_table"))
    target = table["missions"]["ws_sub_count"]
    if damage == "unknown-item":
        target["param"][2] = "unknown-workshop-target"
    elif damage == "missing-group":
        target["missionGroup"] = "missing-workshop-group"
    elif damage == "bad-id":
        target["id"] = "different-id"
    elif damage == "missing-prior":
        target["preMissionIds"] = ["missing-workshop-prior"]
    elif damage == "mission-cycle":
        target["preMissionIds"] = ["ws_sub_after"]
    else:
        table["missionGroups"]["ws_sub_open"]["preMissionGroup"] = "ws_sub_open"
    data = SimpleNamespace(table=lambda name: table, item=room.runtime.data.item,
        manifest=room.runtime.data.manifest, stages=room.runtime.data.stages)
    with pytest.raises(ValueError):
        WorkshopMissionCatalog(data)
