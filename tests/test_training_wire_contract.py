"""Independent room/position contract, separate from the original training QA assumptions."""
import copy

import pytest
from test_building_training import prepare, start, state
from test_building_training import runtime as training_runtime
from test_social_shop import clock, rows

from terralocal.server.domain import accounts
from terralocal.server.domain.sessions import account_receipt_key
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.protocol.training_projection import adapt

runtime = training_runtime


def native_assign(client, token, positions, key="native-position"):
    return client.post("/building/assignChar", json={"roomSlotId": "slot_qa", "charInstIdList": positions},
                       headers={"secret": token, "seqnum": key})


def test_prepared_room_is_projected_as_built_instead_of_empty(runtime, token):
    prepare(runtime)
    slot = runtime.sync(token)["user"]["building"]["roomSlots"]["slot_qa"]
    assert slot["roomId"] == "TRAINING" and slot["level"] == 3
    assert slot["state"] == 2


def test_native_learner_uses_second_sparse_position(runtime, client, token):
    prepare(runtime)
    response = native_assign(client, token, [-1, 1])
    assert response.status_code == 200, response.text
    view = runtime.sync(token)["user"]["building"]
    assert view["roomSlots"]["slot_qa"]["charInstIds"] == [-1, 1]
    assert view["rooms"]["TRAINING"]["slot_qa"]["trainee"]["charInstId"] == 1
    assert view["rooms"]["TRAINING"]["slot_qa"]["trainer"]["charInstId"] == -1


def test_first_position_is_not_silently_treated_as_the_learner(runtime, client, token):
    prepare(runtime)
    runtime.sync(token)
    before = rows(runtime)
    response = native_assign(client, token, [1, -1])
    assert response.status_code == 501 and rows(runtime) == before


def legacy_projection(runtime, key="start", *, operation="training-start"):
    with runtime.database.transaction() as session:
        receipt = session.get(m.Receipt, (1, account_receipt_key(operation, key)))
        frozen = copy.deepcopy(receipt.result)
        slot = frozen["playerDataDelta"]["modified"]["building"]["roomSlots"]["slot_qa"]
        slot["state"], slot["charInstIds"] = 0, [slot["charInstIds"][1], -1]
        receipt.result = frozen
        return frozen


@pytest.mark.parametrize("at_due", [False, True])
@pytest.mark.parametrize("relogin", [False, True])
def test_old_start_reply_is_reprojected_without_debit_completion_or_receipt_changes(runtime, client, token, at_due, relogin):
    prepare(runtime)
    assert native_assign(client, token, [-1, 1]).status_code == 200
    response = start(client, token)
    assert response.status_code == 200
    expected = response.json()
    frozen = legacy_projection(runtime)
    if at_due:
        clock(runtime, 1_800_000_100)
    if relogin:
        with runtime.database.transaction() as session:
            token = accounts.login(session, runtime.settings, name="Doctor")["secret"]
    before = rows(runtime)
    assert start(client, token).json() == expected
    assert rows(runtime) == before
    saved = state(runtime)
    assert saved.books == 28 and len(saved.jobs) == 1 and saved.jobs[0].state == "RUNNING"
    assert saved.events == []
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.Receipt, (1, account_receipt_key("training-start", "start"))).result == frozen


@pytest.mark.parametrize("damage", ["second-position", "room-level", "node-mismatch", "foreign-binding",
                                   "trainer-state", "learner-state", "boolean-trainer-state", "boolean-learner-state"])
def test_unknown_legacy_shape_or_binding_is_refused_without_silent_repair(runtime, client, token, damage):
    prepare(runtime)
    assert native_assign(client, token, [-1, 1]).status_code == 200
    assert start(client, token).status_code == 200
    frozen = legacy_projection(runtime)
    building = frozen["playerDataDelta"]["modified"]["building"]
    if damage == "second-position":
        building["roomSlots"]["slot_qa"]["charInstIds"][1] = 1
    elif damage == "room-level":
        building["roomSlots"]["slot_qa"]["level"] = 2
    elif damage == "node-mismatch":
        building["rooms"]["TRAINING"]["slot_qa"]["trainee"]["charInstId"] = -1
    elif damage in {"trainer-state", "boolean-trainer-state"}:
        building["rooms"]["TRAINING"]["slot_qa"]["trainer"]["state"] = 3 if damage == "trainer-state" else False
    elif damage in {"learner-state", "boolean-learner-state"}:
        building["rooms"]["TRAINING"]["slot_qa"]["trainee"]["state"] = 2 if damage == "learner-state" else True
    with runtime.database.transaction() as session:
        # Force type-changing JSON corruption rather than Python's 0==False/1==True no-op comparison.
        session.execute(m.Receipt.__table__.update().where(m.Receipt.account_id == 1,
            m.Receipt.key == account_receipt_key("training-start", "start")).values(result=frozen))
        if damage == "foreign-binding":
            session.get(m.NativeTrainingRoom, 1).uid = "foreign"
    before = rows(runtime)
    assert start(client, token).status_code == 503 and rows(runtime) == before


@pytest.mark.parametrize(("kind", "wire_state", "level"), [
    ("TRAINING", 0, 0), ("TRAINING", 1, 1), ("TRAINING", 2, 1), ("MANUFACTURE", 0, 1)])
def test_compatible_or_unrelated_projection_never_needs_a_training_context(kind, wire_state, level):
    result = {"result": 0, "items": [{"id": "book", "count": 2}], "playerDataDelta": {"modified": {
        "building": {"roomSlots": {"authored": {"roomId": kind, "state": wire_state, "level": level}}}}, "deleted": {}}}
    before = copy.deepcopy(result)
    assert adapt(None, result) is result and result == before


def test_changed_assignment_request_does_not_reuse_or_rewrite_old_request_identity(runtime, client, token):
    prepare(runtime)
    assert native_assign(client, token, [-1, 1]).status_code == 200
    frozen = legacy_projection(runtime, key="native-position", operation="training-assign")
    with runtime.database.transaction() as session:
        receipt = session.get(m.Receipt, (1, account_receipt_key("training-assign", "native-position")))
        receipt.request_hash = fingerprint({"operation": "training-assign", "payload": {
            "roomSlotId": "slot_qa", "charInstIdList": [1, -1]}})
    before = rows(runtime)
    assert native_assign(client, token, [-1, 1]).status_code == 409
    response = native_assign(client, token, [1, -1])
    assert response.status_code == 200
    assert response.json()["playerDataDelta"]["modified"]["building"]["roomSlots"]["slot_qa"]["charInstIds"] == [-1, 1]
    assert rows(runtime) == before
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.Receipt, (1, account_receipt_key("training-assign", "native-position"))).result == frozen
