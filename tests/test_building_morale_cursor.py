"""Bounded observation, legacy adoption and corrupt-state admission guards."""
import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from sqlalchemy import event
from test_building_morale import ap, call, clock, dorm, dorm_rate, prepare, sync, versions, view
from test_building_morale import runtime as runtime
from test_building_staffing import NOW, assign, start, tables
from test_social_shop import rows

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_MORALE_REVISION, REVISION
from terralocal.server.services.runtime import Runtime


def head(runtime):
    with runtime.database.transaction(write=False) as session:
        row = session.get(m.BuildingMoraleCursor, 1)
        return {column.name: copy.deepcopy(getattr(row, column.name)) for column in m.BuildingMoraleCursor.__table__.columns}


def legacy(runtime):
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('DROP TABLE building_morale_cursors')
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_MORALE_REVISION,))


def test_polling_updates_one_cursor_without_appending_immutable_versions_or_events(runtime):
    dorm(runtime)
    prepare(runtime)
    frozen = versions(runtime)
    rate = dorm_rate(runtime)
    with runtime.database.transaction(write=False) as session:
        event_ids = {row.id for row in ctx_events(session)}
    for offset in range(1, 33):
        clock(runtime, NOW + offset)
        sync(runtime)
    assert versions(runtime) == frozen and ap(runtime) == 5000 + 32 * rate
    point = head(runtime)
    assert point['observed_at'] == NOW + 32 and point['version_id'] == frozen[-1][0]
    assert view(runtime)['versionObservedAt'] == NOW and view(runtime)['observationStorage'] == 'cursor'
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.BuildingMoraleCursor).count() == 1
        assert {row.id for row in ctx_events(session)} == event_ids
    before = rows(runtime)
    sync(runtime)
    assert rows(runtime) == before


def ctx_events(session):
    return session.query(m.DomainEvent).filter_by(account_id=1, event_type=morale.CHANGED).all()


def test_query_count_does_not_grow_with_observation_count(runtime):
    dorm(runtime)
    prepare(runtime)
    counts, counter = [], [0]

    def count(*args):
        counter[0] += 1

    event.listen(runtime.database.engine, 'before_cursor_execute', count)
    try:
        for offset in range(1, 25):
            clock(runtime, NOW + offset)
            counter[0] = 0
            sync(runtime)
            if offset in {4, 24}:
                counts.append(counter[0])
    finally:
        event.remove(runtime.database.engine, 'before_cursor_execute', count)
    assert counts[1] <= counts[0] + 5 and len(versions(runtime)) == 1


def test_input_change_freezes_one_old_endpoint_after_many_polls_then_starts_new_rate(runtime):
    dorm(runtime)
    prepare(runtime)
    rate = dorm_rate(runtime)
    initial = versions(runtime)[0]
    for offset in (1, 7, 15, 30):
        clock(runtime, NOW + offset)
        sync(runtime)
    assign(runtime, 'output_a', [1], key='after-poll-move')
    records = versions(runtime)
    assert len(records) == 3 and records[0] == initial
    assert [row[2] for row in records] == ['PREPARE', 'OBSERVE', 'INPUTS']
    assert records[1][3] == records[2][3] == NOW + 30
    assert records[1][4]['frame']['workers']['1']['slot_id'] == 'dorm_a'
    clock(runtime, NOW + 60)
    sync(runtime)
    assert len(versions(runtime)) == 3 and ap(runtime) == 5000 + 30 * rate - 300


def test_same_activity_state_after_polling_does_not_create_an_input_boundary(runtime):
    assign(runtime, 'output_a', [1])
    prepare(runtime)
    initial = versions(runtime)
    clock(runtime, NOW + 60)
    call(runtime, 'same-activity', {'state': 'WORKING'}, lambda ctx: morale.set_activity(ctx, {'output_a': 'WORKING'}))
    assert versions(runtime) == initial and ap(runtime) == 4400


def test_0070_adoption_copies_verified_endpoint_and_preserves_every_old_row(runtime):
    dorm(runtime)
    prepare(runtime, balances={'1': 1234, '2': 2345, '3': 3456})
    original = versions(runtime)
    legacy(runtime)
    before = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        after = rows(cold)
        added = after.pop('building_morale_cursors')
        assert len(added) == 1 and head(cold)['frame'] == original[-1][4]['frame']
        assert head(cold)['observed_at'] == original[-1][3] and versions(cold) == original
        assert after.pop('alembic_version') == [(REVISION,)]
        before.pop('alembic_version')
        assert after == before and ap(cold) == 1234
        cold._test_token = runtime._test_token
        clock(cold, NOW + 10)
        sync(cold)
        assert versions(cold) == original and ap(cold) == 1234 + 10 * dorm_rate(cold)
    finally:
        cold.database.close()


def test_legacy_future_endpoint_refuses_before_creating_cursor_or_changing_any_row(runtime):
    prepare(runtime)
    with runtime.database.transaction() as session:
        row = session.query(m.BuildingMoraleVersion).one()
        row.observed_at = NOW + 10
        session.get(m.DomainEvent, row.event_id).occurred_at = NOW + 10
    legacy(runtime)
    before = rows(runtime)
    with pytest.raises(ValueError, match='基建心情观察'):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == before


def test_observed_fraction_and_watermark_survive_cold_start_without_new_versions(runtime):
    dorm(runtime)
    prepare(runtime)
    rate = dorm_rate(runtime)
    clock(runtime, NOW + 1)
    sync(runtime)
    point, frozen = head(runtime), versions(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    cold._test_token = runtime._test_token
    try:
        assert head(cold) == point and versions(cold) == frozen
        clock(cold, NOW + 60)
        sync(cold)
        assert ap(cold) == 5000 + 60 * rate and versions(cold) == frozen
        clock(cold, NOW + 59)
        before = rows(cold)
        with pytest.raises(DomainError) as error:
            sync(cold)
        assert error.value.status == 409 and rows(cold) == before
    finally:
        cold.database.close()


@pytest.mark.parametrize('damage', ['balance', 'hash', 'noncanonical', 'denominator', 'uid', 'data', 'catalog',
    'old-time', 'future-time', 'wrong-version', 'missing-row', 'missing-table', 'old-stamp'])
def test_corrupt_cursor_fails_cold_readonly_without_rebuilding_or_reinitializing(runtime, damage):
    dorm(runtime)
    prepare(runtime)
    clock(runtime, NOW + 60)
    assign(runtime, 'output_a', [1], key='prepare-corrupt-head')
    if damage in {'missing-table', 'missing-row', 'old-stamp'}:
        with sqlite3.connect(runtime.settings.database_path) as db:
            if damage == 'missing-table':
                db.execute('DROP TABLE building_morale_cursors')
            elif damage == 'missing-row':
                db.execute('DELETE FROM building_morale_cursors')
            else:
                db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_MORALE_REVISION,))
    else:
        with runtime.database.transaction() as session:
            row = session.get(m.BuildingMoraleCursor, 1)
            if damage in {'balance', 'noncanonical', 'denominator'}:
                frame = copy.deepcopy(row.frame)
                value = frame['workers']['1']['ap']
                if damage == 'balance':
                    value['numerator'] += 1
                elif damage == 'noncanonical':
                    value['numerator'] *= 2
                    value['denominator'] *= 2
                else:
                    value['denominator'] = 0
                row.frame = frame
            elif damage == 'hash':
                row.state_hash = 'broken'
            elif damage == 'uid':
                row.uid = 'wrong-owner'
            elif damage == 'data':
                row.data_hash = 'wrong-data'
            elif damage == 'catalog':
                row.catalog_hash = 'wrong-rules'
            elif damage == 'old-time':
                row.observed_at -= 1
            elif damage == 'future-time':
                row.observed_at += 1
            elif damage == 'wrong-version':
                row.version_id = session.query(m.BuildingMoraleVersion).order_by(m.BuildingMoraleVersion.sequence).first().id
            if damage != 'hash':
                row.state_hash = cursor._hash({key: getattr(row, key) for key in cursor.FIELDS})
    before = rows(runtime)
    with pytest.raises(ValueError, match='基建心情观察'):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == before


def test_missing_declared_empty_cursor_table_is_not_treated_as_legacy(runtime):
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('DROP TABLE building_morale_cursors')
    before = rows(runtime)
    with pytest.raises(ValueError, match='基建心情观察'):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == before


def test_orphan_cursor_after_deleting_all_trajectory_evidence_is_rejected(runtime):
    prepare(runtime)
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('DELETE FROM building_morale_versions')
        db.execute('DELETE FROM domain_events WHERE event_type=?', (morale.CHANGED,))
    before = rows(runtime)
    with pytest.raises(ValueError, match='基建心情观察'):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    with pytest.raises(DomainError, match='基建心情'):
        view(runtime)
    assert rows(runtime) == before


def test_restore_refuses_missing_cursor_before_any_safety_backup_or_live_change(runtime, monkeypatch):
    from terralocal.server.services import backups

    prepare(runtime)
    service = backups.BackupService(runtime)
    path = service.directory / 'manual-20261221T070000.000000Z.sqlite3'
    runtime.database.backup(path)
    with sqlite3.connect(path) as db:
        db.execute('DROP TABLE building_morale_cursors')
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(runtime))
    monkeypatch.setattr(backups, '_sha256', lambda *args: pytest.fail('File SHA must not run'))
    monkeypatch.setattr(backups, '_read_snapshot', lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, '_check_copied_database', lambda *args: None)
    monkeypatch.setattr(service, '_create', lambda *args, **kwargs: pytest.fail('Safety backup must follow admission'))
    before = rows(runtime)
    with pytest.raises(ValueError, match='基建心情观察'):
        service.restore(path.name)
    assert rows(runtime) == before


def test_cursor_updates_and_new_boundary_both_roll_back_if_input_event_fails(runtime, monkeypatch):
    dorm(runtime)
    prepare(runtime)
    clock(runtime, NOW + 60)
    before = rows(runtime)
    old = Context.emit

    def fail(ctx, name, **payload):
        if name == morale.CHANGED and payload['origin'] == 'INPUTS':
            raise RuntimeError('Authored observation/input atomicity failure')
        return old(ctx, name, **payload)

    monkeypatch.setattr(Context, 'emit', fail)
    with pytest.raises(RuntimeError, match='observation/input'):
        assign(runtime, 'output_a', [1], key='atomic-move')
    assert rows(runtime) == before and len(versions(runtime)) == 1


def test_concurrent_same_time_syncs_advance_one_cursor_once_without_versions(runtime):
    dorm(runtime)
    prepare(runtime)
    rate = dorm_rate(runtime)
    clock(runtime, NOW + 60)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: sync(runtime), range(2)))
    assert replies[0] == replies[1] and len(versions(runtime)) == 1
    assert ap(runtime) == 5000 + 60 * rate and head(runtime)['observed_at'] == NOW + 60


def test_fatigue_boundaries_are_exact_across_cursor_observations_without_history_growth(tmp_path):
    values = tables()
    values['building_data']['manpowerDisplayFactor'] = 36000
    # This fixture explicitly admits two controllers; the shared fixture admits only one.
    values['building_data']['rooms']['CONTROL']['phases'][2]['maxStationedNum'] = 2
    runtime = start(tmp_path, values)
    try:
        assign(runtime, 'central', [1, 2], key='two-controllers')
        assign(runtime, 'output_a', [3], key='one-worker')
        rules = runtime.data.building_morale_rules
        assert rules.display_factor == 36000 and rules.control_cost == -2
        threshold = rules.tired_threshold
        prepare(runtime, balances={'1': threshold + 900, '2': threshold + 1900, '3': threshold + 7900})
        frozen = versions(runtime)
        for offset in (149, 151, 274, 276, 300):
            clock(runtime, NOW + offset)
            sync(runtime)
        # The two controller eligibility changes occur at 150 and 275 seconds.
        assert ap(runtime) == max(0, threshold - 1250)
        assert ap(runtime, '2') == max(0, threshold - 250)
        assert ap(runtime, '3') == threshold + 5750
        assert versions(runtime) == frozen
    finally:
        runtime.database.close()


def test_empty_declared_cursor_table_missing_fields_is_rejected_readonly(runtime):
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('DROP TABLE building_morale_cursors')
        db.execute('CREATE TABLE building_morale_cursors(account_id INTEGER PRIMARY KEY)')
    before = rows(runtime)
    with pytest.raises(ValueError, match='基建心情观察'):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == before
