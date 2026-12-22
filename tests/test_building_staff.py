"""Authored staff definitions; qualification queries do not claim buff execution."""
import copy
from types import SimpleNamespace

import pytest
from test_building_construction import accepted_authored_snapshot
from test_building_diy import tables as diy_tables
from test_social_shop import rows

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_staff import StaffCatalog, catalog, validate_table
from terralocal.server.gamedata.repository import validate_tables
from terralocal.server.services.runtime import Runtime


def tables():
    values = diy_tables()
    table = values['building_data']
    for index, phase in enumerate(table['rooms']['MANUFACTURE']['phases'], 1):
        phase['maxStationedNum'] = index
    trade = copy.deepcopy(table['rooms']['MANUFACTURE'])
    trade['id'], trade['maxCount'] = 'TRADING', 1
    for index, phase in enumerate(trade['phases'], 1):
        ident = 'TRADING#' + str(index)
        phase['unlockCondId'] = ident
        table['roomUnlockConds'][ident] = {'id': ident, 'number': {'1': {'type': 'CONTROL', 'count': 1, 'level': index}}}
    table['rooms']['TRADING'] = trade
    table['controlData'] = {'basicCostBuff': -2, 'phases': None}
    table['comfortManpowerRecoverFactor'], table['tiredApThreshold'] = 11, 7
    table['manufactManpowerCostByNum'] = [0, 0, -1, -3]
    table['tradingManpowerCostByNum'] = [0, 0, -2, -4]
    for phase, recovery in zip(table['dormData']['phases'], [9, 17], strict=True):
        phase['manpowerRecover'] = recovery
    table['buffs'] = {}
    for ident, room, efficiency in [('early', 'MANUFACTURE', 7), ('later', 'MANUFACTURE', 11),
                                    ('promoted', 'MANUFACTURE', 19), ('rest', 'DORMITORY', 0)]:
        table['buffs'][ident] = {'buffId': ident, 'buffName': 'Authored ' + ident, 'roomType': room,
            'buffCategory': 'AUTHORED', 'description': 'Authored qualification input, not an executable effect',
            'efficiency': efficiency, 'targets': ['AUTHORED_TARGET']}
    table['chars'] = {'char_synthetic': {'charId': 'char_synthetic', 'maxManpower': 86400, 'buffChar': [
        {'buffData': [{'buffId': ident, 'cond': {'phase': phase, 'level': level}} for ident, phase, level in [
            ('early', 'PHASE_0', 1), ('later', 0, 3), ('promoted', 'PHASE_1', 1)]]},
        {'buffData': [{'buffId': 'rest', 'cond': {'phase': 'PHASE_0', 'level': 1}}]}]},
        'char_other': {'charId': 'char_other', 'maxManpower': 43200, 'buffChar': [{'buffData': []}, {'buffData': []}]}}
    values['character_table']['char_other'] = copy.deepcopy(values['character_table']['char_synthetic'])
    values['charword_table']['voiceLangDict']['char_other'] = copy.deepcopy(
        values['charword_table']['voiceLangDict']['char_synthetic'])
    return values


def compile_catalog(values=None, data_hash='authored-staff'):
    values = values or tables()
    return StaffCatalog(values['building_data'], values['character_table'], data_hash=data_hash)


def test_real_level_capacity_and_distinct_per_character_maximum_are_not_hardcoded():
    source = compile_catalog()
    assert source.capacity('MANUFACTURE', 1) == 1 and source.capacity('MANUFACTURE', 3) == 3
    assert source.capacity('DORMITORY', 1) == 1 and source.capacity('DORMITORY', 2) == 1
    assert source.character('char_synthetic')['maximum_ap'] == 86400
    assert source.character('char_other')['maximum_ap'] == 43200
    assert source.character('char_other')['groups'] == [[], []]
    assert source.validate_qualification('char_other', phase=0, level=1) is None
    assert source.active_buffs('char_other', phase=0, level=1) == []
    assert source.display_factor == 7200 and source.comfort_factor == 11
    assert source.control_cost == -2 and source.dorm_recovery == [9, 17]
    assert source.team_cost['MANUFACTURE'] == [0, 0, -1, -3]


@pytest.mark.parametrize(('phase', 'level', 'expected'), [(0, 1, 'early'), (0, 3, 'later'), (1, 1, 'promoted')])
def test_one_skill_per_group_replaces_previous_unlock_and_survives_promotion_level_reset(phase, level, expected):
    source = compile_catalog()
    assert [b['buffId'] for b in source.active_buffs('char_synthetic', phase=phase, level=level)] == [expected, 'rest']
    assert [b['buffId'] for b in source.active_buffs('char_synthetic', phase=phase, level=level,
                                                  room_id='MANUFACTURE')] == [expected]
    assert [b['buffId'] for b in source.active_buffs('char_synthetic', phase=phase, level=level,
                                                  room_id='DORMITORY')] == ['rest']


def test_a_new_tier_that_changes_rooms_replaces_the_old_skill_before_room_filtering():
    values = tables()
    values['building_data']['buffs']['promoted']['roomType'] = 'CONTROL'
    source = compile_catalog(values)
    assert source.active_buffs('char_synthetic', phase=1, level=1, room_id='MANUFACTURE') == []
    assert [b['buffId'] for b in source.active_buffs('char_synthetic', phase=1, level=1,
                                                  room_id='CONTROL')] == ['promoted']


def test_returned_quotes_and_source_mutation_do_not_change_the_catalog():
    values = tables()
    source = compile_catalog(values)
    definition = source.character('char_synthetic')
    definition['maximum_ap'] = 1
    definition['groups'].clear()
    returned = source.active_buffs('char_synthetic', phase=0, level=1)
    returned[0]['targets'].clear()
    values['building_data']['buffs']['early']['targets'].clear()
    values['building_data']['chars']['char_synthetic']['maxManpower'] = 1
    assert source.character('char_synthetic')['maximum_ap'] == 86400
    assert source.active_buffs('char_synthetic', phase=0, level=1)[0]['targets'] == ['AUTHORED_TARGET']


@pytest.mark.parametrize('change', ['identity', 'capacity', 'condition', 'description', 'recovery'])
def test_every_consumed_rule_change_alters_its_domain_catalog_identity(change):
    values = tables()
    first = compile_catalog(values)
    if change == 'identity':
        second = compile_catalog(values, data_hash='other-authored-source')
    else:
        table = values['building_data']
        if change == 'capacity':
            table['rooms']['DORMITORY']['phases'][0]['maxStationedNum'] = 2
        elif change == 'condition':
            table['chars']['char_synthetic']['buffChar'][0]['buffData'][1]['cond']['level'] = 2
        elif change == 'description':
            table['buffs']['early']['description'] = 'Changed authored description'
        else:
            table['dormData']['phases'][0]['manpowerRecover'] = 10
        second = compile_catalog(values)
    assert first.hash != second.hash


@pytest.mark.parametrize(('phase', 'level'), [(True, 1), (0, True), (-1, 1), (2, 1), (0, 0), (0, 4)])
def test_invalid_operator_state_cannot_unlock_a_skill(phase, level):
    source = compile_catalog()
    for lookup in (source.active_buffs, source.validate_qualification):
        with pytest.raises(DomainError) as error:
            lookup('char_synthetic', phase=phase, level=level)
        assert error.value.status == 409


@pytest.mark.parametrize('room', ['PRIVATE', 'UNKNOWN', ['CONTROL']])
def test_unmatched_rooms_do_not_get_default_worker_capacity(room):
    with pytest.raises(DomainError) as error:
        compile_catalog().capacity(room, 1)
    assert error.value.status == 501


def test_absent_optional_source_does_not_claim_general_staffing_support():
    assert validate_table({}, {}) is None and catalog(None) is None
    assert catalog(SimpleNamespace(construction_catalog=None)) is None
    with pytest.raises(DomainError) as error:
        compile_catalog().character('absent')
    assert error.value.status == 501
    with pytest.raises(DomainError) as error:
        compile_catalog().validate_qualification('absent', phase=0, level=1)
    assert error.value.status == 501


def damage(values, case):
    table = values['building_data']
    group = table['chars']['char_synthetic']['buffChar'][0]['buffData']
    if case == 'missing_char':
        table['chars']['char_synthetic']['charId'] = 'absent'
    elif case == 'missing_buff':
        group[0]['buffId'] = 'absent'
    elif case == 'duplicate_condition':
        group.append(copy.deepcopy(group[0]))
    elif case == 'phase':
        group[0]['cond']['phase'] = 'PHASE_02'
    elif case == 'level':
        group[0]['cond']['level'] = 4
    elif case == 'no_list':
        table['chars']['char_other']['buffChar'][0]['buffData'] = None
    elif case == 'nan':
        table['buffs']['early']['efficiency'] = float('nan')
    elif case == 'bool_max':
        table['chars']['char_synthetic']['maxManpower'] = True
    elif case == 'bad_room':
        table['buffs']['early']['roomType'] = 'PRIVATE'
    elif case == 'capacity':
        table['rooms']['DORMITORY']['phases'][0]['maxStationedNum'] = 0
    elif case == 'cost_shape':
        table['manufactManpowerCostByNum'].pop()
    else:
        table['dormData']['phases'].pop()


@pytest.mark.parametrize('case', ['missing_char', 'missing_buff', 'duplicate_condition', 'phase', 'level', 'no_list',
                                  'nan', 'bool_max', 'bad_room', 'capacity', 'cost_shape', 'dorm_shape'])
def test_incomplete_or_ambiguous_staff_sources_are_rejected(case):
    values = tables()
    damage(values, case)
    with pytest.raises(ValueError):
        compile_catalog(values)


def test_runtime_loads_staff_inputs_without_initializing_workers_or_changing_any_rows(tmp_path):
    settings, accepted = accepted_authored_snapshot(tmp_path, tables())
    runtime = Runtime(settings, accepted_snapshot=accepted)
    try:
        assert runtime.building_staff_catalog is runtime.data.building_staff_catalog
        frozen = rows(runtime)
        assert frozen['building_assignments'] == [] and frozen['native_building_accounts'] == []
        cold = Runtime(settings, accepted_snapshot=accepted)
        try:
            assert rows(cold) == frozen
        finally:
            cold.database.close()
    finally:
        runtime.database.close()


def test_invalid_staff_source_fails_import_and_runtime_before_opening_existing_save(tmp_path):
    values = tables()
    damage(values, 'missing_buff')
    with pytest.raises(ValueError):
        validate_tables(values)
    settings, accepted = accepted_authored_snapshot(tmp_path, values)
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    sentinel = b'Preserved authored database sentinel, never open or migrate'
    settings.database_path.write_bytes(sentinel)
    with pytest.raises(ValueError):
        Runtime(settings, accepted_snapshot=accepted)
    assert settings.database_path.read_bytes() == sentinel
