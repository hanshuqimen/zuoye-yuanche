import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from autochess_native_fixture import headers
from autochess_pool_fixture import PoolRuntime, deployment, source, tables
from autochess_training_fixture import context, rows
from pydantic import ValidationError
from sqlalchemy import event, select

from terralocal.server.domain import autochess_activity as activity
from terralocal.server.domain import autochess_pool as pool
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.autochess import AutoChessCatalog
from terralocal.server.gamedata.autochess_pool import AutoChessPoolCatalog, validate_available
from terralocal.server.persistence import migrations
from terralocal.server.persistence import models as m
from terralocal.server.protocol.autochess_state import OwnedPoolSlot


@pytest.fixture
def ready(tmp_path):
    runtime = PoolRuntime(tmp_path / "pool.sqlite3")
    yield runtime
    runtime.database.close()


def apply(runtime, requested, *, account=1, at=110, season="season_1"):
    with runtime.database.transaction() as session:
        return pool.set_deploy(context(session, runtime.data, account, at), season, requested)


def view(runtime, account=1):
    with runtime.database.transaction(write=False) as session:
        return pool.snapshot(context(session, runtime.data, account))


def test_source_is_immutable_and_does_not_change_training_identity():
    values = tables()
    training = AutoChessCatalog(values["activity_table"], values["character_table"], data_hash="authored")
    identity = training.hash
    catalog = AutoChessPoolCatalog(training, values["activity_table"], values["character_table"])
    plan = catalog.owned_plan("season_1", "piece_alpha", 100)
    assert plan["skill_indices"] == [0, 1]
    assert catalog.load_owned_plan(plan) == plan
    values["activity_table"]["autoChessData"]["cultivateEffectList"][0]["effectId"] = "tampered"
    detached = catalog.definition()
    detached["cultivation"].clear()
    assert catalog.cultivation_effect(2, 60) == "effect_elite60"
    assert catalog.definition()["cultivation"]
    assert training.hash == identity
    with pytest.raises(TypeError):
        catalog.seasons["season_1"]["piece_alpha"] = None
    assert catalog.owned_plan("season_1", "piece_alpha", 100) == plan


def test_metadata_only_source_is_distinct_from_an_incomplete_pool():
    from autochess_fixture import tables as metadata_tables

    values = metadata_tables()
    training = AutoChessCatalog(values["activity_table"], values["character_table"], data_hash="authored")
    assert validate_available(training, values["activity_table"], values["character_table"]) is None
    values["activity_table"]["activity"]["AUTOCHESS_SEASON"]["season_1"]["charShopChessDatas"] = {}
    with pytest.raises((ValueError, KeyError)):
        validate_available(training, values["activity_table"], values["character_table"])


@pytest.mark.parametrize("field,value", [("shopLevelSortId", -2), ("defaultSkillIndex", True),
    ("defaultSkillIndex", 2), ("charId", "absent"), ("goldenChessId", "missing_gold")])
def test_source_rejects_typed_or_reference_contradictions(field, value):
    values = tables()
    values["activity_table"]["activity"]["AUTOCHESS_SEASON"]["season_1"]["charShopChessDatas"]["piece_alpha"][field] = value
    with pytest.raises((ValueError, KeyError)):
        source(values)


def test_partial_update_keeps_other_entries_and_reads_growth_without_changing_permanent_roster(ready):
    before = rows(ready.database.path)
    assert view(ready) == {}
    apply(ready, deployment("alpha", "beta"))
    apply(ready, deployment("alpha", skill=0, module="module_alpha"))
    state = view(ready)["season_1"]
    assert set(state) == {"piece_alpha", "piece_beta"}
    assert state["piece_alpha"]["skillIndex"] == 0
    assert state["piece_alpha"]["currentEquip"] == "module_alpha"
    assert state["piece_beta"]["skillIndex"] == 1  # Fixed mode skill, though permanent phase is zero.
    assert state["piece_beta"]["cultivateEffect"] == "effect_base"
    assert state["piece_beta"]["type"] == 0
    after = rows(ready.database.path)
    assert all(after[key] == value for key, value in before.items()
        if key not in {"autochess_pool_changes", "domain_events"})
    with ready.database.transaction() as session:
        op = session.get(m.Operator, 2)
        op.evolve_phase, op.level, op.potential = 2, 60, 5
    assert view(ready)["season_1"]["piece_beta"]["cultivateEffect"] == "effect_elite60"
    assert view(ready)["season_1"]["piece_beta"]["potentialRank"] == 5
    assert len(rows(ready.database.path)["autochess_pool_changes"]) == 2


def test_noop_empty_string_and_new_session_retries_do_not_duplicate_history(ready):
    apply(ready, deployment("alpha", module=""))
    before = rows(ready.database.path)
    apply(ready, deployment("alpha", module=None))
    assert rows(ready.database.path) == before


@pytest.mark.parametrize("requested,account,at,season,code", [
    ({}, 1, 110, "season_1", "AUTOCHESS_POOL_EMPTY"),
    (deployment("alpha"), 2, 110, "season_1", "AUTOCHESS_POOL_NOT_OWNED"),
    (deployment("missing"), 1, 110, "season_1", "AUTOCHESS_POOL_NOT_OWNED"),
    (deployment("preset"), 1, 110, "season_1", "AUTOCHESS_POOL_VARIANT_UNSUPPORTED"),
    (deployment("diy"), 1, 110, "season_1", "AUTOCHESS_POOL_VARIANT_UNSUPPORTED"),
    (deployment("alpha"), 1, 200, "season_1", "AUTOCHESS_SEASON_CLOSED"),
    (deployment("alpha"), 1, 110, "season_2", "AUTOCHESS_SEASON_CLOSED"),
    (deployment("alpha", skill=True), 1, 110, "season_1", "AUTOCHESS_POOL_SKILL"),
    (deployment("alpha", skill=2), 1, 110, "season_1", "AUTOCHESS_POOL_SKILL"),
    (deployment("alpha", module="other_module"), 1, 110, "season_1", "AUTOCHESS_POOL_MODULE_UNSUPPORTED"),
])
def test_invalid_deployments_fail_before_any_partial_write(ready, requested, account, at, season, code):
    before = rows(ready.database.path)
    with pytest.raises(DomainError) as failure:
        apply(ready, requested, account=account, at=at, season=season)
    assert failure.value.code == code
    assert rows(ready.database.path) == before


def test_bad_second_entry_and_late_response_failure_roll_back_entire_patch(ready):
    before = rows(ready.database.path)
    with pytest.raises(DomainError):
        apply(ready, deployment("alpha", "missing"))
    assert rows(ready.database.path) == before
    with pytest.raises(RuntimeError):
        with ready.database.transaction() as session:
            pool.set_deploy(context(session, ready.data), "season_1", deployment("alpha"))
            raise RuntimeError("authored response assembly failure")
    assert rows(ready.database.path) == before


def test_concurrent_distinct_patches_serialize_without_lost_selection(ready):
    with ThreadPoolExecutor(max_workers=2) as workers:
        list(workers.map(lambda name: apply(ready, deployment(name)), ("alpha", "beta")))
    assert set(view(ready)["season_1"]) == {"piece_alpha", "piece_beta"}
    assert len(rows(ready.database.path)["autochess_pool_changes"]) == 2


def test_account_and_season_state_are_independent_and_cold_restart_retains_choices(ready):
    apply(ready, deployment("alpha"))
    apply(ready, deployment("beta", skill=0), season="season_2", at=310)
    expected = view(ready)
    assert view(ready, 2) == {}
    pool.preflight(ready.data, ready.database.path)
    ready.database.close()
    ready.database.initialize()
    assert view(ready) == expected
    with ready.database.transaction(write=False) as session:
        ctx = context(session, ready.data)
        ctx.profile = session.get(m.PlayerProfile, 1)
        state = activity.snapshot(ctx)
        assert state["seasons"]["season_1"]["chessSquad"] == expected["season_1"]
        assert state["seasons"]["season_2"]["chessSquad"] == expected["season_2"]
        assert not state["permanent"]["trainingModeFin"]


@pytest.mark.parametrize("target", ["patch", "event", "sequence", "orphan", "missing_owner"])
def test_corrupt_history_is_refused_both_live_and_before_migration(ready, target):
    apply(ready, deployment("alpha"))
    with ready.database.transaction() as session:
        row = session.scalar(select(m.AutoChessPoolChange))
        if target == "patch":
            patch = copy.deepcopy(row.patch)
            patch["piece_alpha"]["source"]["default_skill"] = 0
            row.patch = patch
        elif target == "event":
            session.get(m.DomainEvent, row.event_id).payload = {"unbound": True}
        elif target == "sequence":
            row.sequence = 2
        elif target == "orphan":
            import uuid

            session.add(m.DomainEvent(id=str(uuid.uuid4()), account_id=1, event_type=pool.EVENT, payload={}, occurred_at=110))
        else:
            session.get(m.Operator, 1).account_id = 2
    before = rows(ready.database.path)
    with pytest.raises(DomainError, match="棋子池保存"):
        view(ready)
    with pytest.raises(ValueError, match="棋子池保存"):
        pool.preflight(ready.data, ready.database.path)
    assert rows(ready.database.path) == before


def test_changed_data_source_is_not_implicitly_adopted(ready):
    apply(ready, deployment("alpha"))
    values = tables()
    values["activity_table"]["autoChessData"]["cultivateEffectList"][0]["atkPer"] += 1
    ready.data = source(values)
    before = rows(ready.database.path)
    with pytest.raises(DomainError):
        view(ready)
    with pytest.raises(ValueError):
        pool.preflight(ready.data, ready.database.path)
    assert rows(ready.database.path) == before


def test_http_frozen_request_auth_receipt_conflict_and_sync_projection(ready):
    client = ready.client()
    route = "/activity/autochessSeason/setChessPoolDeploy"
    body = {"actId": "season_1", "chessPool": deployment("alpha")}
    first = client.post(route, json=body, headers=headers(ready, "deploy"))
    assert first.status_code == 200
    assert client.post(route, json=body, headers=headers(ready, "deploy")).json() == first.json()
    altered = {"actId": "season_1", "chessPool": deployment("alpha", skill=0)}
    assert client.post(route, json=altered, headers=headers(ready, "deploy")).status_code == 409
    assert client.post(route, json=body, headers={"seqnum": "unauthenticated"}).status_code == 401
    assert client.post(route, json={**body, "newerField": 1}, headers=headers(ready, "extra")).status_code == 422
    response = client.post("/activity/autochessSeason/syncInfo", json={"actId": "season_1"}, headers=headers(ready, "sync"))
    assert response.status_code == 200
    state = response.json()["playerDataDelta"]["modified"]["activity"]["AUTOCHESS_SEASON"]["season_1"]
    assert state["chessSquad"]["piece_alpha"]["skillIndex"] == 1
    assert response.json()["battleInfo"] is None
    assert len(rows(ready.database.path)["autochess_pool_changes"]) == 1


@pytest.mark.parametrize("late_failure", [False, True])
def test_0090_migration_adds_empty_pool_table_without_changing_old_rows_and_is_atomic(ready, late_failure):
    ready.database.close()
    with closing(sqlite3.connect(ready.database.path)) as db:
        db.execute("DROP TABLE autochess_pool_changes")
        db.execute("UPDATE alembic_version SET version_num=?", (migrations.AUTOCHESS_RESULT_REVISION,))
        db.commit()
    before = rows(ready.database.path)
    pool.preflight(ready.data, ready.database.path)
    if late_failure:
        def fail(_db, _cursor, statement, _params, _ctx, _many):
            if statement.startswith("UPDATE alembic_version"):
                raise RuntimeError("authored pool migration failure")

        event.listen(ready.database.engine, "before_cursor_execute", fail)
        with pytest.raises(RuntimeError, match="pool migration"):
            ready.database.initialize()
        event.remove(ready.database.engine, "before_cursor_execute", fail)
        assert rows(ready.database.path) == before
    ready.database.initialize()
    after = rows(ready.database.path)
    assert after["autochess_pool_changes"] == []
    assert after["alembic_version"] == [(migrations.REVISION,)]
    assert all(after[key] == value for key, value in before.items() if key != "alembic_version")


def test_current_stamp_does_not_repair_lost_pool_table(ready):
    ready.database.close()
    with closing(sqlite3.connect(ready.database.path)) as db:
        db.execute("DROP TABLE autochess_pool_changes")
        db.commit()
    before = rows(ready.database.path)
    with pytest.raises(ValueError, match="棋子池保存"):
        pool.preflight(ready.data, ready.database.path)
    assert rows(ready.database.path) == before


def test_wire_slot_refuses_later_variants_and_bool_potential(ready):
    apply(ready, deployment("alpha"))
    slot = view(ready)["season_1"]["piece_alpha"]
    for altered in ({**slot, "type": 3}, {**slot, "type": False},
            {**slot, "potentialRank": True}, {**slot, "borrowedFrom": "peer"}):
        with pytest.raises(ValidationError):
            OwnedPoolSlot.model_validate(altered)
