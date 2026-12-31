import copy
import hashlib
import secrets
import time

import pytest
from autochess_native_fixture import ComponentRuntime, headers
from autochess_training_fixture import rows
from autochess_training_fixture import start as internal_start
from test_native_battle_finish import encoded

from terralocal.server.domain import autochess_native_context as native
from terralocal.server.domain import autochess_training as training
from terralocal.server.domain import battle, rogue_battle
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.protocol.autochess_training import PREFIX


@pytest.fixture
def ready(tmp_path):
    runtime = ComponentRuntime(tmp_path / "component.sqlite3")
    with runtime.client() as client:
        yield runtime, client
    runtime.database.close()


def begin(runtime, client, *, key="start", account=1, payload=None):
    return client.post(
        PREFIX + "/startGuideBattle",
        headers=headers(runtime, key, account),
        json=payload if payload is not None else {"activityId": "season_1", "stageId": "terrain"},
    )


def wire(ident, *, state=2, give_up=1, activity="season_1", stage="terrain", login_time=100):
    return {
        **encoded(
            ident,
            login_time=login_time,
            state=state,
            changes={"stageId": stage, "giveUp": give_up, "interrupt": 1 if give_up or state == 1 else 0},
        ),
        "activityId": activity,
    }


def finish(runtime, client, payload, *, key="finish", account=1):
    return client.post(PREFIX + "/finishGuideBattle", headers=headers(runtime, key, account), json=payload)


def test_native_start_retains_private_source_and_repeat_request_is_byte_stable(ready):
    runtime, client = ready
    response = begin(runtime, client)
    assert response.status_code == 200
    result = response.json()
    assert result["result"] == 0 and len(result["battleId"]) == 36
    before = rows(runtime.database.path)
    repeated = begin(runtime, client)
    assert repeated.json() == result and rows(runtime.database.path) == before
    with runtime.database.transaction(write=False) as session:
        row = session.get(m.AutoChessTrainingSession, result["battleId"])
        assert row.policy == native.POLICY and row.native_context["login_time"] == 100
        assert "session_binding" not in str(result) and runtime.tokens[1] not in str(row.native_context)
    training.preflight(runtime.data, runtime.database.path)


@pytest.mark.parametrize("state", [1, 2, 3])
def test_give_up_flag_retains_rank_and_closes_as_non_win_without_claiming_cause(ready, state):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    payload = wire(ident, state=state)
    result = finish(runtime, client, payload)
    assert result.status_code == 200
    body = result.json()
    assert body["result"] == 0 and body["apFailReturn"] == 0
    assert all(body[key] == [] for key in ("rewards", "itemReturn", "unusualRewards", "furnitureRewards"))
    before = rows(runtime.database.path)
    assert finish(runtime, client, payload).json() == body
    assert rows(runtime.database.path) == before
    assert finish(runtime, client, payload, key="new-sequence").status_code == 200
    with runtime.database.transaction(write=False) as session:
        ends = training.records(Context(session, runtime.data, 1))
        assert len(ends) == 1 and ends[0]["outcome"] == "FAILED"
        end = session.get(m.AutoChessTrainingFinish, ident)
        assert end.native_result["give_up"] is True and end.native_result["cause"] is None
        assert end.native_result["complete_state"] == state
    assert begin(runtime, client, key="next-attempt").status_code == 200


@pytest.mark.parametrize("state", [1, 2, 3])
def test_normal_training_win_is_independent_of_the_last_round_rank(ready, state):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    response = finish(runtime, client, wire(ident, state=state, give_up=0))
    assert response.status_code == 200
    with runtime.database.transaction(write=False) as session:
        end = session.get(m.AutoChessTrainingFinish, ident)
        assert end.outcome == "CLEAR" and end.native_result["give_up"] is False
        assert end.native_result["complete_state"] == state


@pytest.mark.parametrize("change", [{"activity": "season_2"}, {"stage": "different"}, {"login_time": 99}])
def test_changed_source_or_login_encoding_cannot_close_the_owned_training(ready, change):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    before = rows(runtime.database.path)
    result = finish(runtime, client, wire(ident, **change))
    assert result.status_code in {400, 409}
    assert rows(runtime.database.path) == before


def test_foreign_owner_is_rejected_before_result_decoding(ready):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    payload = wire(ident)
    payload["data"] = "ab" * 32
    before = rows(runtime.database.path)
    response = finish(runtime, client, payload, account=2)
    assert response.status_code == 404
    assert rows(runtime.database.path) == before


def test_internal_QA_result_has_no_native_login_context_and_cannot_be_adopted(ready):
    runtime, client = ready
    ident = internal_start(runtime.database, runtime.data)["session_id"]
    before = rows(runtime.database.path)
    response = finish(runtime, client, wire(ident))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "AUTOCHESS_NATIVE_CONTEXT"
    assert rows(runtime.database.path) == before


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"activityId": "season_1"},
        {"activityId": True, "stageId": "terrain"},
        {"activityId": "season_1", "stageId": "terrain", "unknown": 1},
    ],
)
def test_native_request_shape_is_strict_and_never_creates_a_partial_attempt(ready, payload):
    runtime, client = ready
    before = rows(runtime.database.path)
    assert begin(runtime, client, payload=payload).status_code == 422
    assert rows(runtime.database.path) == before


def test_auth_profile_window_and_source_failures_are_atomic(ready):
    runtime, client = ready
    before = rows(runtime.database.path)
    assert (
        client.post(
            PREFIX + "/startGuideBattle",
            headers={"seqnum": "s"},
            json={"activityId": "season_1", "stageId": "terrain"},
        ).status_code
        == 401
    )
    assert begin(runtime, client, payload={"activityId": "season_2", "stageId": "terrain"}).status_code == 409
    assert begin(runtime, client, payload={"activityId": "missing", "stageId": "terrain"}).status_code == 404
    runtime.protocol_profile = "unsupported"
    assert begin(runtime, client).status_code == 501
    assert rows(runtime.database.path) == before


def test_sync_is_read_only_scoped_to_known_season_and_never_invents_online_presence(ready):
    runtime, client = ready
    begin(runtime, client)
    before = rows(runtime.database.path)
    response = client.post(PREFIX + "/syncInfo", headers=headers(runtime), json={"actId": "season_1"})
    assert response.status_code == 200
    body = response.json()
    assert body['changed'] == [] and body['battleInfo'] is None and body['ts'] == 110
    assert body['playerDataDelta']['deleted'] == {}
    modified = body['playerDataDelta']['modified']
    assert set(modified) == {'activity', 'autochessPerm'}
    assert set(modified['activity']['AUTOCHESS_SEASON']) == {'season_1'}
    assert modified['autochessPerm'] == {'band': {}, 'trainingModeFin': {}}
    assert modified['activity']['AUTOCHESS_SEASON']['season_1']['mode']['training'] == {
        'unlock': True, 'completeCnt': 0}
    assert (
        client.post(PREFIX + "/syncInfo", headers=headers(runtime), json={"actId": "season_2"}).status_code
        == 200
    )
    assert (
        client.post(PREFIX + "/syncInfo", headers=headers(runtime), json={"actId": "missing"}).status_code
        == 404
    )
    assert (
        client.post(PREFIX + "/syncInfo", headers=headers(runtime), json={"actId": "old_variant"}).status_code
        == 501
    )
    assert rows(runtime.database.path) == before


@pytest.mark.parametrize("entry", ["ordinary", "rogue", "shared"])
def test_native_pending_prevents_cross_mode_battle_starts(ready, entry):
    runtime, client = ready
    begin(runtime, client)
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        with pytest.raises(DomainError) as failure:
            if entry == "ordinary":
                battle.start(ctx, "unused", None)
            elif entry == "rogue":
                rogue_battle.start(ctx, None, None, None)
            else:
                rogue_battle.ensure_no_active(ctx)
        assert failure.value.code == "AUTOCHESS_TRAINING_PENDING"


def test_internal_legacy_pending_does_not_become_an_unverified_native_battle_lock(ready):
    runtime, _client = ready
    internal_start(runtime.database, runtime.data)
    with runtime.database.transaction() as session:
        training.ensure_no_native_pending(Context(session, runtime.data, 1))


@pytest.mark.parametrize("kind", ["stale", "sdk", "foreign_uid"])
def test_wrong_login_identity_cannot_start_a_native_training(ready, kind):
    runtime, client = ready
    request_headers = headers(runtime)
    with runtime.database.transaction() as session:
        if kind == "stale":
            token = secrets.token_hex(24)
            session.add(
                m.LocalSession(
                    account_id=1,
                    kind="game",
                    expires_at=int(time.time()) + 3600,
                    token_hash=hashlib.sha256(token.encode()).hexdigest(),
                )
            )
        elif kind == "sdk":
            session.get(m.LocalSession, 1).kind = "sdk"
        else:
            request_headers["uid"] = "2"
    before = rows(runtime.database.path)
    response = client.post(
        PREFIX + "/startGuideBattle",
        headers=request_headers,
        json={"activityId": "season_1", "stageId": "terrain"},
    )
    assert response.status_code == 401
    assert rows(runtime.database.path) == before


def test_saved_login_context_still_decodes_after_profile_login_time_changes(ready):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    with runtime.database.transaction() as session:
        profile = session.get(m.PlayerProfile, 1)
        profile.flags = {"loginTime": 120}
        profile.last_online_at = 120
    assert finish(runtime, client, wire(ident)).status_code == 200
    training.preflight(runtime.data, runtime.database.path)


@pytest.mark.parametrize(
    "field", ["schema", "profile", "login_time", "session_binding", "request", "extra", "policy"]
)
def test_cold_admission_rejects_modified_context_or_a_legacy_policy_coverup(ready, field):
    runtime, client = ready
    ident = begin(runtime, client).json()["battleId"]
    with runtime.database.transaction() as session:
        row = session.get(m.AutoChessTrainingSession, ident)
        value = copy.deepcopy(row.native_context)
        if field == "policy":
            row.policy = training.POLICY
        elif field == "login_time":
            value[field] = True
        elif field == "session_binding":
            value[field] = "not-a-binding"
        elif field == "request":
            value[field]["stageId"] = "different"
        else:
            value[field] = "wrong"
        row.native_context = value
    before = rows(runtime.database.path)
    with pytest.raises(ValueError, match="卫戍训练保存"):
        training.preflight(runtime.data, runtime.database.path)
    assert rows(runtime.database.path) == before
