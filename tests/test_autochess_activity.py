import pytest
from autochess_native_fixture import ComponentRuntime
from autochess_training_fixture import finish, rows, start
from pydantic import ValidationError

from terralocal.server.domain import autochess_activity as activity
from terralocal.server.domain import autochess_native_context as native
from terralocal.server.domain import autochess_training as training
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.sessions import authenticate_session
from terralocal.server.persistence import models as m
from terralocal.server.protocol.autochess_state import PermanentInitialState, SeasonInitialState
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler


@pytest.fixture
def ready(tmp_path):
    runtime = ComponentRuntime(tmp_path / "state.sqlite3")
    runtime.data.login_activities = None
    runtime.data.checkin_activities = None
    runtime.data.manifest = {"tables": {}}
    yield runtime
    runtime.database.close()


def context(runtime, session, *, account=1, at=110):
    account_record, origin = authenticate_session(session, runtime.tokens[account])
    ctx = Context(session, runtime.data, account_record.id, local_session=origin)
    ctx.now = at
    return ctx


def initial():
    """Independent authored wire example from the clear 2.7.71 declarations."""
    return {
        "mode": {
            "training": {"unlock": True, "completeCnt": 0},
            "solo": {"unlock": False, "completeCnt": 0},
            "multi": {"unlock": False, "completeCnt": 0},
            "advanced": {"unlock": False, "completeCnt": 0},
        },
        "dailyMission": {"process": 0, "state": 0},
        "band": {},
        "protectTs": 0,
        "trophyNum": 0,
        "milestone": {"point": 0, "got": []},
        "match": None,
        "scene": {"lastMate": []},
        "globalBan": False,
        "chessSquad": {},
    }


def test_full_activity_view_is_typed_detached_and_read_only(ready):
    before = rows(ready.database.path)
    with ready.database.transaction(write=False) as session:
        ctx = context(ready, session)
        state = activity.snapshot(ctx)
        assert state["seasons"]["season_1"] == initial()
        assert state["permanent"] == {"band": {}, "trainingModeFin": {}}
        assert set(state["seasons"]) == {"season_1", "season_2"}
        assert SeasonInitialState.model_validate(state["seasons"]["season_1"]).model_dump() == initial()
        state["seasons"]["season_1"]["mode"]["training"]["unlock"] = False
        assert activity.snapshot(ctx)["seasons"]["season_1"] == initial()
    assert rows(ready.database.path) == before


@pytest.mark.parametrize(
    "at,active", [(99, False), (100, True), (199, True), (200, False), (219, False), (300, False)]
)
def test_initial_training_availability_uses_play_window_not_reward_window(ready, at, active):
    with ready.database.transaction(write=False) as session:
        state = activity.snapshot(context(ready, session, at=at))
        first = state["seasons"]["season_1"]
        assert first["mode"]["training"] == {"unlock": active, "completeCnt": 0}
        assert all(not row["unlock"] for key, row in first["mode"].items() if key != "training")


@pytest.mark.parametrize("at", [True, 110.0, -1, float("nan")])
def test_invalid_view_clock_is_not_silently_projected_as_closed_empty_progress(ready, at):
    with ready.database.transaction(write=False) as session:
        with pytest.raises(DomainError) as failure:
            activity.snapshot(context(ready, session, at=at))
        assert failure.value.code == "AUTOCHESS_STATE_TIME"


@pytest.mark.parametrize("outcome", ["CLEAR", "FAILED", "ABANDONED"])
def test_internal_QA_results_cannot_be_promoted_to_native_counts_or_strategy_ownership(ready, outcome):
    item = start(ready.database, ready.data)
    finish(ready.database, ready.data, item["session_id"], outcome, at=130)
    with ready.database.transaction(write=False) as session:
        state = activity.snapshot(context(ready, session, at=140))
        assert state["seasons"]["season_1"] == initial()
        assert state["permanent"] == {"band": {}, "trainingModeFin": {}}


def native_attempt(runtime, outcome):
    with runtime.database.transaction() as session:
        ctx = context(runtime, session)
        captured = native.capture(ctx, "season_1", "terrain")
        item = training.start(ctx, "season_1", "terrain", "native-state", native_context=captured)
        ctx.now = 130
        training.finish(ctx, item["session_id"], "season_1", outcome)


def test_owned_native_abandon_remains_zero_progress_after_cold_admission(ready):
    native_attempt(ready, "ABANDONED")
    activity.preflight(ready.data, ready.database.path)
    with ready.database.transaction(write=False) as session:
        assert activity.snapshot(context(ready, session, at=140))["seasons"]["season_1"] == initial()


@pytest.mark.parametrize("outcome", ["CLEAR", "FAILED"])
def test_unproven_stored_native_result_refuses_projection_and_startup_instead_of_zeroing(ready, outcome):
    native_attempt(ready, outcome)
    before = rows(ready.database.path)
    with ready.database.transaction(write=False) as session:
        with pytest.raises(DomainError) as failure:
            activity.snapshot(context(ready, session, at=140))
        assert failure.value.code == "AUTOCHESS_NATIVE_RESULT_UNVERIFIED"
    with pytest.raises(ValueError, match="明确来源"):
        activity.preflight(ready.data, ready.database.path)
    assert rows(ready.database.path) == before


@pytest.mark.parametrize(
    "flags",
    [
        {"autochessPerm": {"trainingModeFin": {"training": 1}}},
        {"AUTOCHESS_SEASON": {"season_1": {"mode": {}}}},
        {"activity": {"AUTOCHESS_SEASON": {"season_1": {}}}},
    ],
)
def test_old_profile_overrides_are_not_overwritten_with_a_default_object(ready, flags):
    with ready.database.transaction() as session:
        session.get(m.PlayerProfile, 1).flags = flags
    before = rows(ready.database.path)
    with ready.database.transaction(write=False) as session:
        with pytest.raises(DomainError, match="覆盖"):
            activity.snapshot(context(ready, session))
    with pytest.raises(ValueError, match="明确来源"):
        activity.preflight(ready.data, ready.database.path)
    assert rows(ready.database.path) == before


def test_generic_event_progress_requires_an_explicit_migration_even_if_its_payload_is_empty(ready):
    with ready.database.transaction() as session:
        session.add(m.EventProgress(account_id=1, event_id="season_1", key="legacy", value={}))
    before = rows(ready.database.path)
    with ready.database.transaction(write=False) as session:
        with pytest.raises(DomainError, match="隐式"):
            activity.snapshot(context(ready, session))
    with pytest.raises(ValueError, match="明确来源"):
        activity.preflight(ready.data, ready.database.path)
    assert rows(ready.database.path) == before


def test_foreign_account_legacy_state_does_not_change_this_account_view(ready):
    with ready.database.transaction() as session:
        session.add(m.EventProgress(account_id=2, event_id="season_1", key="legacy", value={"complete": 2}))
    with ready.database.transaction(write=False) as session:
        assert activity.snapshot(context(ready, session))["seasons"]["season_1"] == initial()
        with pytest.raises(DomainError):
            activity.snapshot(context(ready, session, account=2))


def test_sync_delta_contains_only_requested_season_and_preserves_other_activity_groups(ready):
    original = {
        "activity": {
            "LOGIN_ONLY": {"existing": {"reward": 1}},
            "AUTOCHESS_SEASON": {"season_2": {"preserve": "unrequested"}},
        },
        "unrelated": {"value": [1]},
    }
    with ready.database.transaction(write=False) as session:
        delta = activity.delta(context(ready, session), "season_1")
    after = apply(original, delta)
    assert after["activity"]["LOGIN_ONLY"] == original["activity"]["LOGIN_ONLY"]
    assert (
        after["activity"]["AUTOCHESS_SEASON"]["season_2"]
        == original["activity"]["AUTOCHESS_SEASON"]["season_2"]
    )
    assert after["activity"]["AUTOCHESS_SEASON"]["season_1"] == initial()
    assert after["unrelated"] == original["unrelated"]
    assert after["autochessPerm"] == {"band": {}, "trainingModeFin": {}}


def test_full_sync_activities_includes_the_new_group_without_forcing_login_avatar_initialization(ready):
    before = rows(ready.database.path)
    with ready.database.transaction(write=False) as session:
        value = SyncDataAssembler(context(ready, session)).activities()
        assert set(value) == {"activity", "autochessPerm"}
        assert value["activity"]["AUTOCHESS_SEASON"]["season_1"] == initial()
    assert rows(ready.database.path) == before


def test_optional_catalog_absence_preserves_previous_activity_output(ready):
    ready.data.autochess_catalog = None
    with ready.database.transaction(write=False) as session:
        ctx = context(ready, session)
        assert activity.snapshot(ctx) is None
        assert SyncDataAssembler(ctx).activities() == {}
    activity.preflight(ready.data, ready.database.path)


@pytest.mark.parametrize(
    "path,value",
    [
        (("trophyNum",), True),
        (("protectTs",), 1.0),
        (("dailyMission", "process"), False),
        (("mode", "training", "completeCnt"), 0.0),
        (("mode", "training", "unlock"), 1),
        (("milestone", "point"), True),
    ],
)
def test_current_wire_fields_reject_bool_number_and_float_coercions(path, value):
    example = initial()
    parent = example
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    with pytest.raises(ValidationError):
        SeasonInitialState.model_validate(example)


def test_newer_team_and_permanent_seasons_fields_are_not_smuggled_into_the_frozen_contract():
    newer = {**initial(), "team": {"teamId": "unsupported"}}
    with pytest.raises(ValidationError):
        SeasonInitialState.model_validate(newer)
    with pytest.raises(ValidationError):
        PermanentInitialState.model_validate({"band": {}, "trainingModeFin": {}, "seasons": {}})
