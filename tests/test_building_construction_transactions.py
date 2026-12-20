"""Domain transactions only; no claim of native routes or retail initialization."""
import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from construction_fixture import tables
from fastapi.testclient import TestClient
from test_building_construction import accepted_authored_snapshot
from test_social_shop import clock, rows

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import accounts, building_training
from terralocal.server.domain import building_construction as construction
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_TRAINING_REVISION, REVISION
from terralocal.server.services.runtime import Runtime

NOW = 1_800_100_000


def start_runtime(tmp_path, *, nonzero_time=False, realistic_chain=False):
    values = tables()
    for room in values["building_data"]["rooms"].values():
        for phase in room["phases"]:
            phase["buildCost"]["time"] = 0
    values["building_data"]["roomUnlockConds"]["HIRE#1"]["number"]["1"] = {"type": "WORKSHOP", "count": 1, "level": 1}
    if realistic_chain:
        table = values["building_data"]
        trade = copy.deepcopy(table["rooms"]["MANUFACTURE"])
        trade["id"], trade["maxCount"] = "TRADING", 1
        for level, phase in enumerate(trade["phases"], 1):
            ident = "TRADING#" + str(level)
            phase["unlockCondId"], phase["electricity"] = ident, -4 * level
            table["roomUnlockConds"][ident] = {"id": ident, "number": {"1": {
                "type": "MANUFACTURE" if level == 1 else "CONTROL", "count": 1, "level": level}}}
        table["rooms"]["TRADING"] = trade
        table["roomUnlockConds"]["MANUFACTURE#1"]["number"]["1"] = {"type": "POWER", "count": 1, "level": 1}
        table["roomUnlockConds"]["WORKSHOP#1"]["number"]["1"] = {"type": "TRADING", "count": 1, "level": 1}
    if nonzero_time:
        values["building_data"]["rooms"]["WORKSHOP"]["phases"][1]["buildCost"]["time"] = 8
    settings, snapshot = accepted_authored_snapshot(tmp_path, values)
    result = Runtime(settings, accepted_snapshot=snapshot)
    with result.database.transaction() as session:
        state = session.get(m.ServerClockState, 1)
        state.mode, state.fixed_at = "fixed", NOW
        accounts.create_account(session, result.data, "Doctor")
        ctx = Context(session, result.data, 1)
        ctx.change_item("material", 500)
        result._test_token = accounts.login(session, settings, name="Doctor")["secret"]
    return result


@pytest.fixture
def runtime(tmp_path):
    result = start_runtime(tmp_path)
    yield result
    result.database.close()


def prepare(runtime, *, labor=None, progress=0, control_level=3, power_level=3, omit=()):
    source = runtime.construction_catalog
    cleared = [ident for ident in source.slot_ids if ident not in omit]
    with runtime.database.transaction() as session:
        return construction.prepare(Context(session, runtime.data, 1), cleared,
            {"central": {"room_id": "CONTROL", "level": control_level},
             "output_a": {"room_id": "POWER", "level": power_level}},
            labor_value=source.capacity(cleared) if labor is None else labor, labor_progress=progress,
            reason="Authored isolated baseline, not natural game initialization")


def construct(runtime, slot, kind, target=None, key=None):
    payload = {"slot": slot, "room": kind, "target": target}
    return runtime.mutate(runtime._test_token, None, key or str(payload), "canonical-building-construction", payload,
        lambda ctx: construction.construct(ctx, slot, kind, target_level=target), account_scoped=True)


def state(runtime):
    with runtime.database.transaction(write=False) as session:
        return construction.inspect(Context(session, runtime.data, 1))


def assert_rejected_unchanged(runtime, action, status):
    before = rows(runtime)
    with pytest.raises(DomainError) as failure:
        action()
    assert failure.value.status == status and rows(runtime) == before


def test_no_implicit_baseline_and_unprepared_command_cannot_charge(runtime):
    assert state(runtime) == {"available": True, "prepared": False, "nativeInitializationVerified": False}
    assert_rejected_unchanged(runtime, lambda: construct(runtime, "function_a", "WORKSHOP"), 501)


def test_manufacture_trading_workshop_hire_training_dependency_chain_is_enforced(tmp_path):
    runtime = start_runtime(tmp_path, realistic_chain=True)
    try:
        prepare(runtime)
        assert_rejected_unchanged(runtime, lambda: construct(runtime, "function_a", "WORKSHOP"), 409)
        construct(runtime, "output_b", "MANUFACTURE")
        assert_rejected_unchanged(runtime, lambda: construct(runtime, "function_b", "HIRE"), 409)
        construct(runtime, "output_c", "TRADING")
        construct(runtime, "function_a", "WORKSHOP")
        construct(runtime, "function_b", "HIRE")
        construct(runtime, "function_c", "TRAINING")
        assert [row["roomId"] for row in state(runtime)["versions"] if row["origin"] == "BUILD"] == [
            "MANUFACTURE", "TRADING", "WORKSHOP", "HIRE", "TRAINING"]
    finally:
        runtime.database.close()


def test_same_second_dependencies_costs_and_append_only_room_versions(runtime):
    prepare(runtime)
    initial = rows(runtime)
    with runtime.database.transaction(write=False) as session:
        seeds = [copy.deepcopy(row.__dict__) for row in session.query(m.BuildingRoomVersion).all()]
        for row in seeds:
            row.pop("_sa_instance_state")
    first = construct(runtime, "function_a", "WORKSHOP", key="workshop")
    construct(runtime, "function_b", "HIRE", key="hire")
    construct(runtime, "function_c", "TRAINING", key="training-one")
    middle = state(runtime)
    old = next(row for row in middle["versions"] if row["slotId"] == "function_c")
    construct(runtime, "function_c", "TRAINING", 2, "training-two")
    construct(runtime, "function_c", "TRAINING", 3, "training-three")
    view = state(runtime)
    assert view["rooms"]["function_c"]["level"] == 3
    assert [row["level"] for row in view["versions"] if row["slotId"] == "function_c"] == [1, 2, 3]
    assert next(row for row in view["versions"] if row["id"] == old["id"]) == old
    assert view["power"] == {"generation": 100, "consumption": 45, "available": 55}
    assert view["labor"]["stored"] == view["labor"]["capacity"] - 24
    with runtime.database.transaction(write=False) as session:
        ctx = Context(session, runtime.data, 1)
        assert ctx.balance("material") == 492
        assert len([r for r in ctx.rows(m.DomainEvent) if r.event_type == construction.STARTED]) == 5
        assert len([r for r in ctx.rows(m.DomainEvent) if r.event_type == construction.COMPLETED]) == 5
        for frozen in seeds:
            row = session.get(m.BuildingRoomVersion, frozen["id"])
            assert {key: getattr(row, key) for key in frozen} == frozen
    assert first["room_slot_id"] == "function_a"
    assert initial != rows(runtime)


def test_idempotency_across_login_and_changed_payload_keeps_receipt_and_all_rows(runtime):
    prepare(runtime)
    expected = construct(runtime, "function_a", "WORKSHOP", key="same")
    before = rows(runtime)
    assert construct(runtime, "function_a", "WORKSHOP", key="same") == expected and rows(runtime) == before
    with runtime.database.transaction() as session:
        runtime._test_token = accounts.login(session, runtime.settings, name="Doctor")["secret"]
    before = rows(runtime)
    assert construct(runtime, "function_a", "WORKSHOP", key="same") == expected and rows(runtime) == before
    assert_rejected_unchanged(runtime, lambda: construct(runtime, "function_b", "WORKSHOP", key="same"), 409)
    assert_rejected_unchanged(runtime, lambda: construct(runtime, "function_a", "WORKSHOP", key="other"), 409)


@pytest.mark.parametrize("failure", ["materials", "labor", "prerequisite", "floor", "uncleared", "functional"])
def test_business_rejection_rolls_back_every_table(runtime, failure):
    prepare(runtime, labor=0 if failure == "labor" else None,
        control_level=1 if failure in {"floor", "functional"} else 3,
        power_level=1 if failure in {"floor", "functional"} else 3,
        omit=("function_a",) if failure == "uncleared" else ())
    if failure == "materials":
        with runtime.database.transaction() as session:
            ctx = Context(session, runtime.data, 1)
            ctx.change_item("material", -ctx.balance("material"))
    args = {"prerequisite": ("function_b", "HIRE"), "floor": ("output_new", "MANUFACTURE"),
            "functional": ("central", "CONTROL", 2)}.get(failure, ("function_a", "WORKSHOP"))
    assert_rejected_unchanged(runtime, lambda: construct(runtime, *args),
                             400 if failure == "materials" else 501 if failure == "functional" else 409)


def test_upgrade_reserves_absolute_power_and_refuses_skips_without_consumption(runtime):
    prepare(runtime, power_level=1)
    construct(runtime, "function_a", "WORKSHOP")
    construct(runtime, "function_b", "HIRE")
    construct(runtime, "function_c", "TRAINING")
    construct(runtime, "output_b", "MANUFACTURE")
    assert state(runtime)["power"]["available"] == 0
    assert_rejected_unchanged(runtime, lambda: construct(runtime, "function_c", "TRAINING", 2), 409)
    assert_rejected_unchanged(runtime, lambda: construct(runtime, "function_a", "WORKSHOP", 3), 409)
    assert_rejected_unchanged(runtime, lambda: construct(runtime, "function_a", "WORKSHOP", True), 409)


def test_nonzero_duration_is_explicitly_unsupported_instead_of_inventing_a_timer(tmp_path):
    runtime = start_runtime(tmp_path, nonzero_time=True)
    try:
        prepare(runtime)
        construct(runtime, "function_a", "WORKSHOP")
        assert_rejected_unchanged(runtime, lambda: construct(runtime, "function_a", "WORKSHOP", 2), 501)
    finally:
        runtime.database.close()


def test_injected_failure_after_material_debit_has_no_partial_room_labor_event_or_receipt(runtime, monkeypatch):
    prepare(runtime)

    def fail(*args, **kwargs):
        raise DomainError("INJECTED", "Authored failure after consumption", 503)

    monkeypatch.setattr(construction, "_emit", fail)
    assert_rejected_unchanged(runtime, lambda: construct(runtime, "function_a", "WORKSHOP"), 503)


def test_concurrent_unique_room_limit_serializes_without_double_payment(runtime):
    prepare(runtime)

    def attempt(slot):
        try:
            construct(runtime, slot, "WORKSHOP", key=slot)
            return 200
        except DomainError as failure:
            return failure.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ("function_a", "function_b")))
    assert sorted(results) == [200, 409]
    with runtime.database.transaction(write=False) as session:
        ctx = Context(session, runtime.data, 1)
        assert ctx.balance("material") == 499
    assert len([r for r in state(runtime)["versions"] if r["origin"] == "BUILD"]) == 1


def test_drone_recovery_at_capacity_discards_whole_overflow_and_keeps_fraction(runtime):
    prepare(runtime)
    interval = runtime.construction_catalog.labor_recover_time
    clock(runtime, NOW + interval * 2 + interval - 1)
    with runtime.database.transaction() as session:
        assert construction.reconcile(Context(session, runtime.data, 1))
    full = state(runtime)
    assert full["labor"]["stored"] == full["labor"]["capacity"] and full["labor"]["progressSeconds"] == interval - 1
    construct(runtime, "function_a", "WORKSHOP")
    clock(runtime, NOW + interval * 3)
    with runtime.database.transaction() as session:
        assert construction.reconcile(Context(session, runtime.data, 1))
        assert not construction.reconcile(Context(session, runtime.data, 1))
    view = state(runtime)
    assert view["labor"]["stored"] == view["labor"]["capacity"] - 2 and view["labor"]["progressSeconds"] == 0


def test_backward_clock_freezes_observation_and_refuses_new_spending(runtime):
    prepare(runtime, labor=40)
    clock(runtime, NOW + 20)
    with runtime.database.transaction() as session:
        construction.reconcile(Context(session, runtime.data, 1))
    clock(runtime, NOW - 10)
    before = rows(runtime)
    with runtime.database.transaction() as session:
        assert not construction.reconcile(Context(session, runtime.data, 1))
    assert rows(runtime) == before
    view = state(runtime)
    assert view["observedAt"] == NOW + 20 and view["labor"]["projected"] == view["labor"]["stored"]
    assert_rejected_unchanged(runtime, lambda: construct(runtime, "function_a", "WORKSHOP"), 409)


def test_completion_ack_does_not_reaward_or_rewrite_a_version(runtime):
    prepare(runtime)
    result = construct(runtime, "function_a", "WORKSHOP")
    before = rows(runtime)
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        assert construction.complete(ctx, "function_a", 1)["room_version_id"] == result["room_version_id"]
        assert construction.complete(ctx, "function_a", 1)["room_version_id"] == result["room_version_id"]
    assert rows(runtime) == before
    with runtime.database.transaction() as session:
        with pytest.raises(DomainError):
            construction.complete(Context(session, runtime.data, 1), "function_a", 2)
    assert rows(runtime) == before


def test_read_only_inspection_and_cold_start_preserve_old_versions_and_progress(runtime):
    prepare(runtime, labor=40)
    construct(runtime, "function_a", "WORKSHOP")
    clock(runtime, NOW + 100)
    before = rows(runtime)
    assert state(runtime)["labor"]["projected"] > state(runtime)["labor"]["stored"]
    construction.preflight(runtime.data, runtime.settings.database_path)
    assert rows(runtime) == before
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        assert state(cold) == state(runtime) and rows(cold) == before
    finally:
        cold.database.close()


def test_training_preparation_cannot_overwrite_a_versioned_base(runtime):
    prepare(runtime)
    before = rows(runtime)
    with pytest.raises(DomainError) as failure:
        with runtime.database.transaction() as session:
            building_training.prepare_room(Context(session, runtime.data, 1), "function_a", 3, preparation="Must refuse")
    assert failure.value.status == 409 and rows(runtime) == before


def test_existing_training_is_not_silently_adopted_as_a_building_baseline(runtime):
    with runtime.database.transaction() as session:
        building_training.prepare_room(Context(session, runtime.data, 1), "function_a", 3, preparation="Existing training QA")
    before = rows(runtime)
    with pytest.raises(DomainError) as failure:
        prepare(runtime)
    assert failure.value.status == 409 and rows(runtime) == before


def test_same_key_and_room_kind_are_isolated_between_accounts(runtime):
    prepare(runtime)
    first = construct(runtime, "function_a", "WORKSHOP", key="shared")
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "Second")
        ctx = Context(session, runtime.data, 2)
        ctx.change_item("material", 500)
        construction.prepare(ctx, list(runtime.construction_catalog.slot_ids),
            {"central": {"room_id": "CONTROL", "level": 3}, "output_a": {"room_id": "POWER", "level": 3}},
            labor_value=50, reason="Second authored account; no retail initialization")
        runtime._test_token = accounts.login(session, runtime.settings, name="Second")["secret"]
    first_view = state(runtime)
    second = construct(runtime, "function_a", "WORKSHOP", key="shared")
    assert first["room_version_id"] != second["room_version_id"] and state(runtime) == first_view
    with runtime.database.transaction(write=False) as session:
        other = construction.inspect(Context(session, runtime.data, 2))
        assert other["rooms"]["function_a"]["versionId"] == second["room_version_id"]
        assert Context(session, runtime.data, 1).balance("material") == Context(session, runtime.data, 2).balance("material") == 499


def test_management_endpoint_reports_projected_labor_without_settling_it(runtime):
    prepare(runtime, labor=40)
    clock(runtime, NOW + 100)
    before = rows(runtime)
    with TestClient(create_admin_app(runtime), base_url="http://127.0.0.1:8080") as client:
        assert client.get("/api/accounts/1").status_code == 401
        assert client.get("/api/session").json()["authenticated"]
        response = client.get("/api/accounts/1")
    assert response.status_code == 200
    view = response.json()["construction"]
    assert view["prepared"] and not view["nativeInitializationVerified"]
    assert view["labor"]["projected"] > view["labor"]["stored"]
    assert rows(runtime) == before


def test_restore_checks_building_candidate_before_active_save_replacement(runtime, monkeypatch):
    from terralocal.server.services import backups

    prepare(runtime)
    construct(runtime, "function_a", "WORKSHOP")
    monkeypatch.setattr(backups, "_sha256", lambda *args: pytest.fail("File SHA must not run"))
    service = backups.BackupService(runtime)
    path = service.directory / "manual-20261220T010000.000000Z.sqlite3"
    runtime.database.backup(path)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE native_building_accounts SET uid='foreign'")
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(runtime))
    monkeypatch.setattr(backups, "_read_snapshot", lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, "_check_copied_database", lambda *args: None)
    before = rows(runtime)
    with pytest.raises(ValueError, match="基建"):
        service.restore(path.name)
    assert rows(runtime) == before


@pytest.mark.parametrize("damage", ["uid", "labor", "progress", "current-version", "definition", "event", "orphan"])
def test_corrupt_state_is_rejected_read_only_before_startup_migration(runtime, damage):
    prepare(runtime)
    construct(runtime, "function_a", "WORKSHOP")
    with runtime.database.transaction() as session:
        state_row = session.get(m.NativeBuildingAccount, 1)
        if damage == "uid":
            state_row.uid = "foreign"
        elif damage == "labor":
            state_row.labor_value += 1
        elif damage == "progress":
            state_row.labor_progress = runtime.construction_catalog.labor_recover_time
        elif damage == "current-version":
            first = session.query(m.BuildingRoomVersion).filter_by(slot_id="central").one()
            session.get(m.NativeBuildingSlot, (1, "function_a")).current_version = first.id
        elif damage == "definition":
            row = session.query(m.BuildingRoomVersion).filter_by(slot_id="function_a").one()
            corrupted = copy.deepcopy(row.definition)
            corrupted["level"] = True
            session.execute(m.BuildingRoomVersion.__table__.update().where(m.BuildingRoomVersion.id == row.id).values(
                definition=corrupted, definition_hash=fingerprint(corrupted)))
        elif damage == "event":
            row = session.get(m.DomainEvent, state_row.preparation_event_id)
            row.payload = {**row.payload, "unexplained": 1}
        else:
            session.add(m.DomainEvent(id="00000000-0000-0000-0000-000000000001", account_id=1,
                event_type=construction.COMPLETED, payload={"value": 1}, occurred_at=NOW))
    before = rows(runtime)
    with pytest.raises(ValueError):
        construction.preflight(runtime.data, runtime.settings.database_path)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == before


def test_missing_version_table_in_declared_schema_cannot_be_recreated_silently(runtime):
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE building_room_versions")
    with pytest.raises(ValueError, match="缺少"):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    with sqlite3.connect(runtime.settings.database_path) as db:
        assert db.execute("SELECT 1 FROM sqlite_master WHERE name='building_room_versions'").fetchone() is None


def test_0065_migration_only_adds_empty_version_tables_and_preserves_all_existing_rows(runtime):
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        for table in ("building_slot_clearings", "native_building_slots", "building_room_versions", "native_building_accounts"):
            db.execute('DROP TABLE "' + table + '"')
        db.execute("UPDATE alembic_version SET version_num=?", (BUILDING_TRAINING_REVISION,))
    before = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        after = rows(cold)
        for table, value in before.items():
            if table != "alembic_version":
                assert after[table] == value
        assert set(after) - set(before) == {"native_building_accounts", "native_building_slots", "building_room_versions",
                                           "building_slot_clearings"}
        assert after["alembic_version"] == [(REVISION,)]
    finally:
        cold.database.close()
