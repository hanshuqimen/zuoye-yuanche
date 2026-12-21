"""AP continuity across real domain transactions; no native-client or skill-effect claim."""
import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_building_construction_transactions import construct
from test_building_staffing import NOW, assign, start, tables
from test_social_shop import rows

from terralocal.admin.app import create_admin_app
from terralocal.server.domain import building_diy, building_training
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_STAFF_REVISION, REVISION
from terralocal.server.services.runtime import Runtime


@pytest.fixture
def runtime(tmp_path):
    values = tables()
    values['building_data']['manpowerDisplayFactor'] = 36000
    result = start(tmp_path, values)
    yield result
    result.database.close()


def call(runtime, operation, payload, action, key=None):
    return runtime.mutate(runtime._test_token, None, key or operation, operation, payload, action)


def prepare(runtime, balances=None, states=None, key='prepare-morale'):
    with runtime.database.transaction(write=False) as session:
        ctx = Context(session, runtime.data, 1)
        if balances is None:
            balances = {str(op.id): 5000 for op in ctx.rows(m.Operator)}
        if states is None:
            states = {row.slot_id: ('REST' if row.room_id == 'DORMITORY' else 'TRAINEE' if row.room_id == 'TRAINING'
                else 'INSTANT' if row.room_id == 'WORKSHOP' else 'WORKING') for row in ctx.rows(m.BuildingRoomVersion)
                if row.room_id != 'TRANSPORT'}
    payload = {'balances': balances, 'states': states, 'reason': 'Authored explicit base-only trajectory, not retail initial AP'}
    return call(runtime, 'prepare-morale', payload,
        lambda ctx: morale.prepare(ctx, balances, states, reason=payload['reason']), key=key)


def clock(runtime, at):
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = at


def view(runtime):
    with runtime.database.transaction(write=False) as session:
        return morale.inspect(Context(session, runtime.data, 1))


def ap(runtime, ident='1', projected=False):
    result = view(runtime)['projected' if projected else 'stored']['workers'][ident]['ap']
    return Fraction(result['numerator'], result['denominator'])


def versions(runtime):
    with runtime.database.transaction(write=False) as session:
        return [(row.id, row.sequence, row.origin, row.observed_at, copy.deepcopy(row.definition))
                for row in sorted(session.query(m.BuildingMoraleVersion).all(), key=lambda row: row.sequence)]


def sync(runtime):
    return runtime.sync(runtime._test_token)


def reject(runtime, action, status):
    before = rows(runtime)
    with pytest.raises(DomainError) as error:
        action()
    assert error.value.status == status and rows(runtime) == before


def dorm(runtime):
    construct(runtime, 'dorm_a', 'DORMITORY')
    assign(runtime, 'dorm_a', [1])


def dorm_rate(runtime):
    with runtime.database.transaction(write=False) as session:
        layout = session.query(m.BuildingDiyVersion).filter_by(slot_id='dorm_a').one()
        comfort = min(50, layout.definition['comfort_raw'])
    return Fraction(9) + Fraction(comfort, 11)


def test_no_profile_is_implicitly_created_by_sync_assignment_or_cold_start(runtime):
    dorm(runtime)
    sync(runtime)
    assert view(runtime) == {'prepared': False, 'nativeAvailable': False, 'skillEffectsIncluded': False,
        'naturalInitializationVerified': False}
    before = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        assert versions(cold) == [] and rows(cold) == before
    finally:
        cold.database.close()


def test_preparation_freezes_explicit_balances_inputs_and_policy_with_wire_projection(runtime):
    dorm(runtime)
    prepare(runtime, balances={'1': 1234, '2': 2345, '3': 3456})
    result = view(runtime)
    assert result['prepared'] and not result['nativeAvailable'] and not result['skillEffectsIncluded']
    assert ap(runtime) == 1234 and ap(runtime, '2') == 2345
    assert result['stored']['workers']['1']['slot_id'] == 'dorm_a'
    assert result['policy']['new_operator_ap'] == 'explicit-zero'
    assert result['sequence'] == 1 and versions(runtime)[0][2] == 'PREPARE'
    projected = sync(runtime)['user']['building']['chars']['1']
    assert projected['ap'] == 1234 and projected['roomSlotId'] == 'dorm_a'
    reject(runtime, lambda: prepare(runtime, key='replace-not-permitted'), 409)


@pytest.mark.parametrize('damage', ['missing-balance', 'unknown-balance', 'int-key', 'negative', 'over-cap',
    'bool', 'float', 'missing-state', 'unknown-state', 'bad-state'])
def test_invalid_preparation_never_fills_missing_values_or_leaves_partial_rows(runtime, damage):
    balances, states = {'1': 5000, '2': 5000, '3': 5000}, {'central': 'WORKING', 'output_a': 'WORKING', 'function_b': 'WORKING'}
    if damage == 'missing-balance':
        balances.pop('3')
    elif damage == 'unknown-balance':
        balances['99999'] = 0
    elif damage == 'int-key':
        balances[1] = balances.pop('1')
    elif damage in {'negative', 'over-cap', 'bool', 'float'}:
        balances['1'] = {'negative': -1, 'over-cap': 86401, 'bool': True, 'float': 1.0}[damage]
    elif damage == 'missing-state':
        states.pop('central')
    elif damage == 'unknown-state':
        states['absent'] = 'WORKING'
    else:
        states['central'] = 'UNKNOWN'
    if damage == 'int-key':
        # JSON object keys are strings; this specifically checks the Python domain boundary.
        reject(runtime, lambda: call(runtime, 'bad-domain-key', {'damage': damage},
            lambda ctx: morale.prepare(ctx, balances, states, reason='Authored malformed domain input')), 409)
        assert versions(runtime) == []
        return
    reject(runtime, lambda: prepare(runtime, balances, states), 409)
    assert versions(runtime) == []


def test_move_settles_old_dorm_inputs_before_switching_to_work(runtime):
    dorm(runtime)
    rate = dorm_rate(runtime)
    prepare(runtime)
    clock(runtime, NOW + 60)
    assign(runtime, 'output_a', [1], key='move-to-work')
    assert ap(runtime) == 5000 + 60 * rate
    sequence = versions(runtime)
    assert [row[2] for row in sequence] == ['PREPARE', 'OBSERVE', 'INPUTS']
    assert sequence[1][4]['frame']['workers']['1']['slot_id'] == 'dorm_a'
    assert sequence[2][4]['frame']['workers']['1']['slot_id'] == 'output_a'
    clock(runtime, NOW + 120)
    sync(runtime)
    assert ap(runtime) == 5000 + 60 * rate - 600


def test_dorm_upgrade_changes_future_recovery_without_rewriting_old_inputs(runtime):
    dorm(runtime)
    rate = dorm_rate(runtime)
    prepare(runtime)
    first = versions(runtime)[0]
    clock(runtime, NOW + 30)
    construct(runtime, 'dorm_a', 'DORMITORY', target=2, key='upgrade-dorm')
    assert ap(runtime) == 5000 + 30 * rate and versions(runtime)[0] == first
    clock(runtime, NOW + 50)
    sync(runtime)
    assert ap(runtime) == 5000 + 30 * rate + 20 * (rate + 8)
    assert view(runtime)['stored']['rooms']['dorm_a']['level'] == 2


def test_diy_change_settles_previous_ambience_and_only_changes_future_recovery(runtime):
    dorm(runtime)
    rate = dorm_rate(runtime)
    prepare(runtime)
    clock(runtime, NOW + 30)
    empty = {'wallPaper': '', 'floor': '', 'carpet': [], 'other': []}
    call(runtime, 'clear-diy', {'solution': empty}, lambda ctx: building_diy.change(ctx, 'dorm_a', empty))
    assert ap(runtime) == 5000 + 30 * rate
    clock(runtime, NOW + 50)
    sync(runtime)
    assert ap(runtime) == 5000 + 30 * rate + 180


def test_fractional_remainder_survives_restart_and_split_observations(runtime):
    dorm(runtime)
    rate = dorm_rate(runtime)
    prepare(runtime)
    clock(runtime, NOW + 1)
    sync(runtime)
    original = versions(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    cold._test_token = runtime._test_token
    try:
        assert versions(cold) == original and ap(cold) == 5000 + rate
        for offset in (2, 7, 31, 60):
            clock(cold, NOW + offset)
            sync(cold)
        assert ap(cold) == 5000 + 60 * rate
        before = rows(cold)
        sync(cold)
        assert rows(cold) == before
    finally:
        cold.database.close()


def test_cached_receipt_does_not_reapply_time_or_placement(runtime):
    dorm(runtime)
    prepare(runtime)
    first = assign(runtime, 'output_a', [1], key='one-move')
    clock(runtime, NOW + 100)
    before = rows(runtime)
    assert assign(runtime, 'output_a', [1], key='one-move') == first
    assert rows(runtime) == before
    sync(runtime)
    assert ap(runtime) == 4000


def test_clock_rollback_refuses_without_rewriting_any_trajectory_or_other_rows(runtime):
    assign(runtime, 'output_a', [1])
    prepare(runtime)
    clock(runtime, NOW + 60)
    sync(runtime)
    clock(runtime, NOW + 59)
    reject(runtime, lambda: sync(runtime), 409)
    assert ap(runtime) == 4400 and view(runtime)['clockBackwards']


def test_activity_transition_charges_only_the_previous_active_interval(runtime):
    assign(runtime, 'output_a', [1])
    prepare(runtime)
    clock(runtime, NOW + 60)
    call(runtime, 'stop-facility', {'states': {'output_a': 'STOPPED'}},
        lambda ctx: morale.set_activity(ctx, {'output_a': 'STOPPED'}))
    assert ap(runtime) == 4400
    clock(runtime, NOW + 120)
    sync(runtime)
    assert ap(runtime) == 4400
    call(runtime, 'resume-facility', {'states': {'output_a': 'WORKING'}},
        lambda ctx: morale.set_activity(ctx, {'output_a': 'WORKING'}))
    clock(runtime, NOW + 150)
    sync(runtime)
    assert ap(runtime) == 4100
    reject(runtime, lambda: call(runtime, 'bad-state', {}, lambda ctx: morale.set_activity(ctx, {'absent': 'WORKING'})), 409)


def test_training_transition_releases_dorm_and_keeps_trainee_base_ap_constant(runtime):
    dorm(runtime)
    construct(runtime, 'function_a', 'TRAINING')
    prepare(runtime)
    rate = dorm_rate(runtime)
    clock(runtime, NOW + 60)
    call(runtime, 'assign-trainee', {'id': 1}, lambda ctx: building_training.assign(ctx, 'function_a', [-1, 1]))
    expected = 5000 + 60 * rate
    assert ap(runtime) == expected
    assert view(runtime)['stored']['workers']['1']['index'] == 1
    clock(runtime, NOW + 120)
    sync(runtime)
    assert ap(runtime) == expected


def test_concurrent_duplicate_move_has_one_input_transition_and_one_elapsed_interval(runtime):
    dorm(runtime)
    prepare(runtime)
    rate = dorm_rate(runtime)
    clock(runtime, NOW + 60)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: assign(runtime, 'output_a', [1], key='concurrent-move'), range(2)))
    assert replies[0] == replies[1]
    assert ap(runtime) == 5000 + 60 * rate
    assert [row[2] for row in versions(runtime)] == ['PREPARE', 'OBSERVE', 'INPUTS']


def test_failure_after_old_ap_observation_rolls_back_staff_labor_events_and_receipt(runtime, monkeypatch):
    dorm(runtime)
    prepare(runtime)
    clock(runtime, NOW + 60)
    old_emit = Context.emit

    def fail(ctx, name, **payload):
        if name == morale.CHANGED and payload['origin'] == 'INPUTS':
            raise RuntimeError('Authored AP input checkpoint failure')
        return old_emit(ctx, name, **payload)

    monkeypatch.setattr(Context, 'emit', fail)
    before = rows(runtime)
    with pytest.raises(RuntimeError, match='AP input checkpoint'):
        assign(runtime, 'output_a', [1], key='failing-move')
    assert rows(runtime) == before and ap(runtime) == 5000


def test_0069_migration_adds_an_empty_trajectory_table_without_initializing_balances(runtime):
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute('DROP TABLE building_morale_versions')
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_STAFF_REVISION,))
    before = rows(runtime)
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        after = rows(cold)
        assert after.pop('building_morale_versions') == []
        assert after.pop('alembic_version') == [(REVISION,)]
        before.pop('alembic_version')
        assert after == before
    finally:
        cold.database.close()


@pytest.mark.parametrize('damage', ['ap-with-recomputed-hash', 'noncanonical-fraction', 'event', 'members',
    'cuts', 'denominator', 'orphan-event', 'old-stamp', 'missing-table', 'empty-table-missing-column'])
def test_bad_history_fails_cold_before_any_migration_or_repair(runtime, damage):
    if damage != 'empty-table-missing-column':
        assign(runtime, 'output_a', [1])
        prepare(runtime)
        clock(runtime, NOW + 60)
        sync(runtime)
    if damage in {'old-stamp', 'missing-table', 'orphan-event', 'empty-table-missing-column'}:
        with sqlite3.connect(runtime.settings.database_path) as db:
            if damage in {'missing-table', 'empty-table-missing-column'}:
                db.execute('DROP TABLE building_morale_versions')
                if damage == 'empty-table-missing-column':
                    db.execute('CREATE TABLE building_morale_versions(id TEXT)')
            elif damage == 'orphan-event':
                db.execute('DELETE FROM building_morale_versions')
            else:
                db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_STAFF_REVISION,))
    else:
        with runtime.database.transaction() as session:
            row = session.query(m.BuildingMoraleVersion).order_by(m.BuildingMoraleVersion.sequence.desc()).first()
            value = copy.deepcopy(row.definition)
            if damage == 'ap-with-recomputed-hash':
                value['frame']['workers']['1']['ap']['numerator'] += 1
            elif damage == 'noncanonical-fraction':
                value['frame']['workers']['1']['ap']['numerator'] *= 2
                value['frame']['workers']['1']['ap']['denominator'] *= 2
            elif damage == 'members':
                value['members']['1']['buff_ids'] = ['unverified']
            elif damage == 'cuts':
                value['bindings']['staff_cut'] = 0
            elif damage == 'denominator':
                value['frame']['workers']['1']['ap']['denominator'] = 0
            else:
                event = session.get(m.DomainEvent, row.event_id)
                event.payload = {**event.payload, 'sequence': 999}
            row.definition, row.definition_hash = value, fingerprint(value)
    before = rows(runtime)
    with pytest.raises(ValueError, match='基建心情'):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    assert rows(runtime) == before


def test_invalid_restore_cannot_trigger_safety_backup_or_replace_live_database(runtime, monkeypatch):
    from terralocal.server.services import backups

    prepare(runtime)
    service = backups.BackupService(runtime)
    path = service.directory / 'manual-20261221T020000.000000Z.sqlite3'
    runtime.database.backup(path)
    with sqlite3.connect(path) as db:
        db.execute('DROP TABLE building_morale_versions')
    saved = SimpleNamespace(path=path, info=backups._configuration_hashes(runtime))
    monkeypatch.setattr(backups, '_sha256', lambda *args: pytest.fail('File SHA must not run'))
    monkeypatch.setattr(backups, '_read_snapshot', lambda *args, **kwargs: saved)
    monkeypatch.setattr(backups, '_check_copied_database', lambda *args: None)
    monkeypatch.setattr(service, '_create', lambda *args, **kwargs: pytest.fail('Safety backup must not precede admission'))
    before = rows(runtime)
    with pytest.raises(ValueError, match='基建心情'):
        service.restore(path.name)
    assert rows(runtime) == before


def test_management_projects_ap_without_changing_rows_or_claiming_native_support(runtime):
    dorm(runtime)
    prepare(runtime)
    rate = dorm_rate(runtime)
    clock(runtime, NOW + 60)
    before = rows(runtime)
    with TestClient(create_admin_app(runtime), base_url='http://127.0.0.1:8080') as client:
        assert client.get('/api/session').json()['authenticated']
        response = client.get('/api/accounts/1')
    assert response.status_code == 200
    result = response.json()['construction']['morale']
    value = result['projected']['workers']['1']['ap']
    assert Fraction(value['numerator'], value['denominator']) == 5000 + 60 * rate
    assert not result['nativeAvailable'] and not result['skillEffectsIncluded']
    assert rows(runtime) == before and ap(runtime) == 5000


def test_new_operator_uses_explicit_zero_policy_without_reinitializing_existing_workers(tmp_path):
    values = tables()
    values['building_data']['manpowerDisplayFactor'] = 36000
    char, old = 'char_staff_fourth', 'char_staff_third'
    values['character_table'][char] = copy.deepcopy(values['character_table'][old])
    for field in ('voiceLangDict', 'charDefaultTypeDict'):
        values['charword_table'][field][char] = copy.deepcopy(values['charword_table'][field][old])
    values['building_data']['chars'][char] = copy.deepcopy(values['building_data']['chars'][old])
    values['building_data']['chars'][char]['charId'] = char
    result = start(tmp_path, values)
    try:
        assign(result, 'output_a', [1])
        prepare(result)
        clock(result, NOW + 60)
        call(result, 'authored-new-character', {'character': char},
            lambda ctx: {'granted': ctx.rewards([{'id': char, 'count': 1}])})
        with result.database.transaction(write=False) as session:
            ident = str(session.query(m.Operator).filter_by(char_id=char).one().id)
        assert ap(result) == 4400 and ap(result, ident) == 0
        assert len(versions(result)[0][4]['members']) == 3
        assert versions(result)[-1][2] == 'INPUTS'
    finally:
        result.database.close()


def test_changed_qualification_is_frozen_at_transition_and_never_rewrites_previous_members(runtime):
    prepare(runtime)
    initial = versions(runtime)[0]
    clock(runtime, NOW + 10)

    def authored_change(ctx):
        ctx.operator(2).level = 2
        return {}

    call(runtime, 'authored-level-input', {'operator': 2, 'level': 2}, authored_change)
    assert versions(runtime)[0] == initial and versions(runtime)[-1][4]['members']['2']['level'] == 2
    assert ap(runtime, '2') == 5000
    cold = Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    try:
        assert versions(cold) == versions(runtime)
    finally:
        cold.database.close()


def test_unrecorded_external_assignment_is_rejected_instead_of_retroactively_rebasing(runtime):
    from terralocal.server.domain import building_staffing

    dorm(runtime)
    prepare(runtime)
    with runtime.database.transaction() as session:
        building_staffing.assign(Context(session, runtime.data, 1), 'output_a', [1])
    before = rows(runtime)
    with pytest.raises(ValueError, match='基建心情'):
        Runtime(runtime.settings, accepted_snapshot=runtime.data._accepted_snapshot)
    with pytest.raises(DomainError, match='心情'):
        view(runtime)
    assert rows(runtime) == before


def test_new_facility_and_placement_do_not_silently_claim_production_has_started(runtime):
    prepare(runtime)
    clock(runtime, NOW + 60)
    construct(runtime, 'output_b', 'MANUFACTURE', key='new-manufacture')
    assert view(runtime)['stored']['rooms']['output_b']['status'] == 'STOPPED'
    assign(runtime, 'output_b', [1], key='new-staff')
    clock(runtime, NOW + 120)
    sync(runtime)
    assert ap(runtime) == 5000


def test_identical_request_keys_and_operator_balances_are_isolated_between_accounts(runtime):
    from terralocal.server.domain import accounts, building_construction

    assign(runtime, 'output_a', [1])
    prepare(runtime)
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, 'OtherDoctor')
        ctx = Context(session, runtime.data, 2)
        building_construction.prepare(ctx, list(runtime.construction_catalog.slot_ids),
            {'central': {'room_id': 'CONTROL', 'level': 3}, 'output_a': {'room_id': 'POWER', 'level': 3}},
            labor_value=runtime.construction_catalog.capacity(list(runtime.construction_catalog.slot_ids)),
            reason='Authored independent empty-worker base')
        ident = str(ctx.rows(m.Operator)[0].id)
        token = accounts.login(session, runtime.settings, name='OtherDoctor')['secret']
    runtime.mutate(token, None, 'prepare-morale', 'prepare-morale', {'account': 2},
        lambda ctx: morale.prepare(ctx, {ident: 3000}, {'central': 'WORKING', 'output_a': 'WORKING'},
            reason='Authored independent explicit balance'))
    clock(runtime, NOW + 60)
    sync(runtime)
    runtime.sync(token)
    assert ap(runtime) == 4400
    with runtime.database.transaction(write=False) as session:
        other = morale.inspect(Context(session, runtime.data, 2))
    assert other['stored']['workers'][ident]['ap'] == {'numerator': 3000, 'denominator': 1}
    assert len(other['stored']['workers']) == 1
