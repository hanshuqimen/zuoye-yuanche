"""Independent office-point arithmetic and strict matched rule admission."""
import copy
from fractions import Fraction as F
from types import SimpleNamespace

import pytest
from hire_persistence_fixture import tables
from test_building_construction import accepted_authored_snapshot

from terralocal.server.domain import building_hire_math as contacts
from terralocal.server.domain.building_skill_effects import RoomEffects
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_hire import HireRules, catalog, validate_table
from terralocal.server.gamedata.repository import validate_tables
from terralocal.server.services.runtime import Runtime


def rules():
    value = tables()
    return HireRules(value['building_data'], data_hash='authored-office',
        locked_strings=value['gamedata_const']['normalRecruitLockedString'])


def test_every_level_uses_its_own_points_speed_capacity_and_explicit_slot_gate():
    source = rules()
    assert source.required_points == 91 and source.worker_speed == F(1, 10)
    assert source.phase(1)[:3] == (7, 2, 1) and source.phase(3)[:3] == (13, 4, 1)
    assert source.slot_levels == {2: 2, 3: 3}
    with pytest.raises(DomainError):
        source.phase(True)


@pytest.mark.parametrize('damage', ['point-bool', 'point-zero', 'speed-zero', 'capacity-bool', 'unknown-phase',
    'phase-count', 'worker-nan', 'room-count-bool', 'lock-count', 'lock-unknown', 'lock-level', 'lock-order'])
def test_declared_bad_office_rules_are_rejected_by_source_validation(damage):
    value = tables()
    table, labels = value['building_data'], value['gamedata_const']['normalRecruitLockedString']
    if damage == 'point-bool':
        table['humanResourceLimit'] = True
    elif damage == 'point-zero':
        table['humanResourceLimit'] = 0
    elif damage == 'speed-zero':
        table['hireData']['phases'][0]['resSpeed'] = 0
    elif damage == 'capacity-bool':
        table['hireData']['phases'][0]['refreshTimes'] = True
    elif damage == 'unknown-phase':
        table['hireData']['phases'][0]['unknown'] = 1
    elif damage == 'phase-count':
        table['hireData']['phases'].pop()
    elif damage == 'worker-nan':
        table['hireData']['basicSpeedBuff'] = float('nan')
    elif damage == 'room-count-bool':
        table['rooms']['HIRE']['maxCount'] = True
    elif damage == 'lock-count':
        labels.pop()
    elif damage == 'lock-unknown':
        labels[2] = 'Unknown unverified unlock'
    elif damage == 'lock-level':
        labels[3] = '人力办公室4级后解锁'
    else:
        labels[2], labels[3] = labels[3], labels[2]
    with pytest.raises(ValueError):
        validate_tables(value)


@pytest.mark.parametrize('damage', ['point', 'speed', 'capacity', 'worker', 'data-identity', 'slot-level'])
def test_each_consumed_rule_changes_the_version_bound_definition(damage):
    value = tables()
    first = rules()
    identity = 'authored-office'
    if damage == 'data-identity':
        identity = 'other-office'
    elif damage == 'point':
        value['building_data']['humanResourceLimit'] += 1
    elif damage == 'worker':
        value['building_data']['hireData']['basicSpeedBuff'] = 0.2
    elif damage == 'slot-level':
        value['gamedata_const']['normalRecruitLockedString'][2] = '人力办公室1级后解锁'
    else:
        value['building_data']['hireData']['phases'][0][{'speed': 'resSpeed', 'capacity': 'refreshTimes'}[damage]] += 1
    second = HireRules(value['building_data'], data_hash=identity,
        locked_strings=value['gamedata_const']['normalRecruitLockedString'])
    assert first.hash != second.hash


def test_missing_optional_source_never_creates_contacts_or_extra_slot_authority():
    assert validate_table({}, constants={}) is None and catalog(None) is None
    assert catalog(SimpleNamespace(construction_catalog=None)) is None
    source = HireRules(tables()['building_data'], data_hash='authored-office')
    assert source.slot_levels == {}


def test_bad_declared_office_source_is_rejected_before_opening_existing_save(tmp_path):
    value = tables()
    value['building_data']['humanResourceLimit'] = 0
    settings, accepted = accepted_authored_snapshot(tmp_path, value)
    sentinel = b'Existing save is not SQLite and must not be opened'
    settings.database_path.write_bytes(sentinel)
    with pytest.raises(ValueError):
        Runtime(settings, accepted_snapshot=accepted)
    assert settings.database_path.read_bytes() == sentinel


def test_exact_completion_and_full_pool_discard_unused_time_without_banked_progress():
    source, before = rules(), contacts.ContactPool(0, F(0))
    first = contacts.advance(source, 1, before, 13, 7)
    assert first.pool == contacts.ContactPool(1, F(0)) and first.completed == 1
    second = contacts.advance(source, 1, first.pool, 10000, 7)
    assert second.pool == contacts.ContactPool(2, F(0)) and second.working_seconds == 13 and second.stopped
    assert contacts.advance(source, 1, second.pool, 100, 7).working_seconds == 0
    assert before == contacts.ContactPool(0, F(0))


def test_partitioned_predictions_keep_the_same_fraction_and_completed_count():
    source, pool = rules(), contacts.ContactPool(0, F(1, 3))
    whole = contacts.advance(source, 3, pool, 100, F(17, 6))
    first = contacts.advance(source, 3, pool, 11, F(17, 6))
    second = contacts.advance(source, 3, first.pool, 89, F(17, 6))
    assert whole.pool == second.pool and whole.completed == first.completed + second.completed
    assert whole.working_seconds == first.working_seconds + second.working_seconds


@pytest.mark.parametrize('pool', [contacts.ContactPool(True, F(0)), contacts.ContactPool(-1, F(0)),
    contacts.ContactPool(3, F(0)), contacts.ContactPool(0, 0.5), contacts.ContactPool(0, F(91)),
    contacts.ContactPool(2, F(1))])
def test_invalid_or_hidden_full_pool_progress_is_not_accepted(pool):
    with pytest.raises(DomainError):
        contacts.advance(rules(), 1, pool, 1, 7)


def test_no_worker_no_work_and_tired_worker_loses_only_the_verified_bonuses():
    source = rules()
    ap = SimpleNamespace(data_hash=source.data_hash, capacities={'HIRE': [1, 1, 1]}, tired_threshold=5)
    frame = {'rooms': {'office': {'kind': 'HIRE', 'level': 1, 'status': 'WORKING'}}, 'workers': {}}
    bonuses = SimpleNamespace(rooms={'office': RoomEffects(hire_speed=F(1, 5))})
    frozen = copy.deepcopy(frame)
    assert contacts.speed(source, ap, frame, bonuses, 'office') == 0 and frame == frozen
    frame['workers']['1'] = {'slot_id': 'office', 'ap': F(6)}
    assert contacts.speed(source, ap, frame, bonuses, 'office') == F(91, 10)
    frame['workers']['1']['ap'] = F(5)
    bonuses.rooms['office'].hire_speed = F(0)  # Supplied by the separately tested exact skill composition.
    assert contacts.speed(source, ap, frame, bonuses, 'office') == 7
    frame['rooms']['office']['status'] = 'STOPPED'
    assert contacts.speed(source, ap, frame, bonuses, 'office') == 0
