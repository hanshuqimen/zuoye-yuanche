"""Normal training commands pay once, share AP, finish once and survive storage."""

from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import pytest
from natural_building_fixture import command
from training_assist_player_fixture import (
    NOW,
    SLOT,
    assign,
    begin,
    clock,
    inspect,
    make_runtime,
    post,
    sql_rows,
    tables,
)

from terralocal.server.domain import accounts
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_training as training
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m


@pytest.fixture
def world(tmp_path):
    yield from make_runtime(tmp_path)


def test_paid_training_helper_progress_completion_and_retry_use_one_source(world):
    opening = inspect(world)
    assigned = assign(world)
    assert assigned.status_code == 200
    node = assigned.json()["playerDataDelta"]["modified"]["building"]["rooms"]["TRAINING"][SLOT]
    assert node["trainer"] == {"state": 3, "charInstId": 2}
    response = begin(world)
    assert response.status_code == 200
    started = inspect(world)
    assert (started.books, started.material, started.gold) == (opening.books - 2, opening.material - 1, opening.gold - 20)
    assert started.jobs[0]["due_at"] == NOW + 200 and started.starts == 1
    clock(world, 50)
    user = world.runtime.sync(world.token)["user"]
    assert user["building"]["rooms"]["TRAINING"][SLOT]["trainee"]["processPoint"] == 195.0
    assert inspect(world).frame["workers"]["1"]["ap"] == {"numerator": 123, "denominator": 1}
    clock(world, 200)
    world.runtime.sync(world.token)
    finished = inspect(world)
    assert finished.completions == 1 and finished.masteries[(1, "skill")] == 1
    assert finished.frame["workers"]["2"]["ap"] == {"numerator": 9800, "denominator": 1}
    assert begin(world).json() == response.json()
    assert inspect(world).completions == 1 and inspect(world).books == started.books
    clock(world, 400)
    world.runtime.sync(world.token)
    assert inspect(world).frame["workers"]["2"]["ap"] == {"numerator": 9800, "denominator": 1}


def test_mid_job_helper_change_preserves_paid_work_and_original_start_event(world):
    assert assign(world).status_code == 200
    assert begin(world).status_code == 200
    initial = inspect(world)
    clock(world, 50)
    response = assign(world, trainer=3, key="switch-helper")
    assert response.status_code == 200
    switched = inspect(world)
    assert switched.jobs[0]["due_at"] == NOW + 236
    assert switched.jobs[0]["definition"] == initial.jobs[0]["definition"]
    assert switched.jobs[0]["start_event_id"] == initial.jobs[0]["start_event_id"]
    assert (switched.books, switched.material, switched.gold) == (initial.books, initial.material, initial.gold)
    assert switched.production["training_context"]["station"]["work"]["remaining_work"] == {"numerator": 195, "denominator": 1}
    clock(world, 236)
    world.runtime.sync(world.token)
    done = inspect(world)
    assert done.completions == 1
    assert done.frame["workers"]["2"]["ap"] == {"numerator": 9950, "denominator": 1}
    actual = done.frame["workers"]["3"]["ap"]
    assert Fraction(**actual) == 10000 - Fraction(1300, 7)


def test_training_and_ordinary_rooms_release_the_same_operator_in_both_directions(world):
    assert post(world, "assignChar", {"roomSlotId": "dorm_a", "charInstIdList": [2]}, "first-rest").status_code == 200
    assert assign(world).status_code == 200
    assert begin(world).status_code == 200
    clock(world, 50)
    result = post(world, "assignChar", {"roomSlotId": "dorm_a", "charInstIdList": [2]}, "helper-rest")
    assert result.status_code == 200
    after = inspect(world)
    assert after.jobs[0]["due_at"] == NOW + 245
    assert after.production["training_context"]["station"]["trainer_id"] is None
    assert after.frame["workers"]["2"]["slot_id"] == "dorm_a"
    assert after.frame["workers"]["2"]["ap"] == {"numerator": 9950, "denominator": 1}
    assert assign(world, key="return-helper").status_code == 200
    assert inspect(world).jobs[0]["due_at"] == NOW + 200
    before = sql_rows(world.runtime)
    locked = post(world, "assignChar", {"roomSlotId": "dorm_a", "charInstIdList": [1]}, "locked-learner")
    assert locked.status_code == 409 and sql_rows(world.runtime) == before


@pytest.mark.parametrize("ap,duration", [(0, 260), (100, 230)])
def test_empty_or_exhausted_helper_AP_has_a_real_deadline_and_no_learner_drain(tmp_path, ap, duration):
    for world in make_runtime(tmp_path, balances={"1": 123, "2": ap, "3": 10000}):
        assert assign(world).status_code == 200
        assert begin(world).status_code == 200
        assert inspect(world).jobs[0]["due_at"] == NOW + duration
        clock(world, duration + 30)
        world.runtime.sync(world.token)
        done = inspect(world)
        assert done.masteries[(1, "skill")] == 1 and done.completions == 1
        assert done.frame["workers"]["1"]["ap"] == {"numerator": 123, "denominator": 1}
        assert done.frame["workers"]["2"]["ap"] == {"numerator": 0, "denominator": 1}


def test_live_legacy_job_is_adopted_at_remaining_work_without_another_payment(world):
    assert assign(world, trainer=-1).status_code == 200
    original_reply = begin(world)
    assert original_reply.status_code == 200
    original = inspect(world)
    clock(world, 60)
    assert assign(world, key="adopt-paid-old-job").status_code == 200
    adopted = inspect(world)
    assert adopted.jobs[0]["due_at"] == NOW + 214
    assert adopted.jobs[0]["definition"] == original.jobs[0]["definition"]
    assert "assistance" not in adopted.jobs[0]["definition"]
    assert (adopted.books, adopted.material, adopted.gold) == (original.books, original.material, original.gold)
    assert begin(world).json() == original_reply.json()
    clock(world, 214)
    world.runtime.sync(world.token)
    assert inspect(world).completions == 1 and inspect(world).masteries[(1, "skill")] == 1


def test_all_three_paid_masteries_keep_their_distinct_material_sources(world):
    assert assign(world).status_code == 200
    opening = inspect(world)
    elapsed = 0
    for level, duration in ((1, 200), (2, 400), (3, 600)):
        assert begin(world, key="level-" + str(level)).status_code == 200
        elapsed += duration
        clock(world, elapsed)
        world.runtime.sync(world.token)
        assert inspect(world).masteries[(1, "skill")] == level
    done = inspect(world)
    assert (done.books, done.material, done.gold) == (opening.books - 9, opening.material - 6, opening.gold - 60)
    assert done.starts == done.completions == 3
    assert done.frame["workers"]["2"]["ap"] == {"numerator": 8800, "denominator": 1}


@pytest.mark.parametrize("same_key", [True, False])
def test_concurrent_start_has_only_one_payment_and_one_job(world, same_key):
    assert assign(world).status_code == 200
    before = inspect(world)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda key: begin(world, key=key), ["parallel", "parallel" if same_key else "other"]))
    assert sorted(response.status_code for response in results) == ([200, 200] if same_key else [200, 409])
    after = inspect(world)
    assert after.starts == 1 and len(after.jobs) == 1 and after.books == before.books - 2


@pytest.mark.parametrize("failure", ["start", "complete"])
def test_late_failure_rolls_back_materials_AP_job_versions_events_and_receipt(world, monkeypatch, failure):
    assert assign(world).status_code == 200
    original = morale._append
    if failure == "complete":
        assert begin(world).status_code == 200
        clock(world, 200)
    before = sql_rows(world.runtime)

    def fail(ctx, previous, origin, definition, **kwargs):
        result = original(ctx, previous, origin, definition, **kwargs)
        if "training" in definition["command"]:
            raise DomainError("AUTHORED_TRAINING_FAULT", "Authored failure after the new boundary", 409)
        return result

    monkeypatch.setattr(morale, "_append", fail)
    response = begin(world) if failure == "start" else post(world, "sync", {}, "completion-fault")
    assert response.status_code == 409 and sql_rows(world.runtime) == before
    monkeypatch.setattr(morale, "_append", original)
    recovered = begin(world) if failure == "start" else post(world, "sync", {}, "completion-fault")
    assert recovered.status_code == 200
    assert inspect(world).starts == 1 and inspect(world).completions == (1 if failure == "complete" else 0)


def test_unsupported_idle_helper_is_rejected_without_adopting_or_refilling_AP(tmp_path):
    values = tables()
    values["building_data"]["buffs"]["training-helper"]["description"] = "进驻训练室协助位时，根据未绑定累计次数改变下一次训练"
    for world in make_runtime(tmp_path, values=values):
        before = sql_rows(world.runtime)
        assert assign(world).status_code == 501
        assert sql_rows(world.runtime) == before


def test_readonly_view_never_completes_and_backwards_clock_never_advances_the_job(world):
    assert assign(world).status_code == 200
    assert begin(world).status_code == 200
    clock(world, 220)
    before = sql_rows(world.runtime)
    with world.runtime.database.transaction(write=False) as session:
        result = training.inspect(Context(session, world.runtime.data, 1))
        assert result["instructorsSupported"] and result["jobs"][0]["state"] == "DUE"
    assert sql_rows(world.runtime) == before
    clock(world, -1)
    before = sql_rows(world.runtime)
    with pytest.raises(DomainError) as error:
        world.runtime.sync(world.token)
    assert error.value.status == 409 and sql_rows(world.runtime) == before


def test_insufficient_materials_do_not_leave_a_job_or_payment_source(world):
    assert assign(world).status_code == 200
    command(world.runtime, lambda ctx: ctx.change_item("book", -ctx.balance("book")))
    before = sql_rows(world.runtime)
    assert begin(world).status_code == 400
    assert sql_rows(world.runtime) == before


def test_foreign_owned_operator_cannot_enter_either_training_role(world):
    with world.runtime.database.transaction() as session:
        accounts.create_account(session, world.runtime.data, "Other")
        foreign = session.query(m.Operator).filter_by(account_id=2).first().id
    before = sql_rows(world.runtime)
    assert assign(world, trainer=foreign).status_code == 404
    assert sql_rows(world.runtime) == before


def test_no_existing_AP_source_never_creates_a_maximum_balance(tmp_path):
    for world in make_runtime(tmp_path, ap_prepared=False):
        before = sql_rows(world.runtime)
        assert assign(world).status_code == 409
        assert sql_rows(world.runtime) == before
