"""Strict source admission and independent clue/type numbering."""
import copy
from dataclasses import FrozenInstanceError
from fractions import Fraction as F
from types import SimpleNamespace

import pytest
from meeting_fixture import tables
from test_building_construction import accepted_authored_snapshot

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_meeting import MeetingRules, catalog, validate_table
from terralocal.server.gamedata.repository import validate_tables
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


def rules(values=None, identity='authored-meeting-v1'):
    values = tables() if values is None else values
    return MeetingRules(values['building_data'], values['clue_data'], values['item_table']['items'], data_hash=identity)


def test_record_variants_and_type_display_numbers_remain_independent():
    source = rules()
    assert source.types == {'AUTH_A': 1, 'AUTH_B': 2}
    assert len(source.clues) == len(source.pairs) == 4
    assert source.clue('AUTH_A2').type == 'AUTH_A' and source.clue('AUTH_A2').number == 2
    assert source.clue('AUTH_B1').number == 1 and source.types['AUTH_B'] == 2
    assert source.pairs['AUTH_A', 2] == 'AUTH_A2'
    assert source.required_points == 91 and source.inventory_limit == 3
    assert source.worker_speed == F(7, 100) and source.fold_duration == F(5, 2)
    assert source.phase(1).gathering_speed == 11 and source.phase(3).gathering_speed == 19
    assert source.phase(2).friend_slots == 4 and source.phase(2).visitors == 5 and source.phase(2).staff == 2
    assert source.receive_bonuses == {1: 9, 2: 3}


def test_catalog_is_immutable_and_input_or_returned_definition_changes_cannot_rewrite_it():
    values = tables()
    source = rules(values)
    before, identity = source.definition(), source.hash
    values['clue_data']['clues'][0]['clueName'] = 'Changed after construction'
    source.definition()['clues'][0]['clueName'] = 'Changed output copy'
    with pytest.raises(TypeError):
        source.types['AUTH_A'] = 2
    with pytest.raises(TypeError):
        source.constants['cluePointLimit'] = 1
    with pytest.raises(FrozenInstanceError):
        source.clues['AUTH_A1'].name = 'Changed frozen row'
    with pytest.raises(FrozenInstanceError):
        source.phases[0].gathering_speed = 900
    with pytest.raises(FrozenInstanceError):
        source.data_hash = 'Changed frozen binding'
    assert source.definition() == before and source.hash == identity


def test_unordered_records_have_stable_definitions_but_stage_order_is_preserved():
    values = tables()
    initial = rules(values)
    for key in ('clues', 'clueTypes', 'receiveTimeBonus'):
        values['clue_data'][key].reverse()
    assert rules(values).definition() == initial.definition() and rules(values).hash == initial.hash
    values['building_data']['meetingData']['phases'].reverse()
    assert rules(values).hash != initial.hash


@pytest.mark.parametrize('damage', ['missing-point', 'point-bool', 'zero-inventory', 'unknown-table-field',
    'duplicate-id', 'duplicate-pair', 'unknown-type', 'unknown-number', 'duplicate-type-number',
    'missing-type-records', 'noncontiguous-type-number', 'unknown-clue-field', 'bad-credit-item',
    'missing-credit-item', 'bad-bonus', 'duplicate-bonus', 'missing-board-field', 'boolean-board',
    'fold-infinite', 'worker-nan', 'phase-mismatch', 'unknown-phase-field', 'zero-phase-speed',
    'boolean-staff', 'duplicate-room-policy', 'unknown-slot', 'slot-size', 'slot-category'])
def test_declared_bad_source_is_rejected_without_changing_input(damage):
    values = tables()
    clue, building, items = values['clue_data'], values['building_data'], values['item_table']['items']
    if damage == 'missing-point':
        del clue['cluePointLimit']
    elif damage == 'point-bool':
        clue['cluePointLimit'] = True
    elif damage == 'zero-inventory':
        clue['inventoryLimit'] = 0
    elif damage == 'unknown-table-field':
        clue['unknown'] = 1
    elif damage == 'duplicate-id':
        clue['clues'][1]['clueId'] = clue['clues'][0]['clueId']
    elif damage == 'duplicate-pair':
        clue['clues'][1]['number'] = 1
    elif damage == 'unknown-type':
        clue['clues'][0]['clueType'] = 'UNKNOWN'
    elif damage == 'unknown-number':
        clue['clues'][0]['number'] = 3
    elif damage == 'duplicate-type-number':
        clue['clueTypes'][1]['clueNumber'] = 1
    elif damage == 'missing-type-records':
        clue['clues'] = clue['clues'][:2]
    elif damage == 'noncontiguous-type-number':
        clue['clueTypes'][1]['clueNumber'] = 3
    elif damage == 'unknown-clue-field':
        clue['clues'][0]['enabled'] = True
    elif damage == 'bad-credit-item':
        items['SOCIAL_PT']['itemType'] = 'MATERIAL'
    elif damage == 'missing-credit-item':
        del items['SOCIAL_PT']
    elif damage == 'bad-bonus':
        clue['receiveTimeBonus'][0]['receiveBonus'] = False
    elif damage == 'duplicate-bonus':
        clue['receiveTimeBonus'].append(copy.deepcopy(clue['receiveTimeBonus'][0]))
    elif damage == 'missing-board-field':
        del clue['messageLeaveBoardConstData']['visitorBonusLimit']
    elif damage == 'boolean-board':
        clue['messageLeaveBoardConstData']['visitorToWeek'] = True
    elif damage == 'fold-infinite':
        clue['commuFoldDuration'] = float('inf')
    elif damage == 'worker-nan':
        building['meetingData']['basicSpeedBuff'] = float('nan')
    elif damage == 'phase-mismatch':
        building['meetingData']['phases'].pop()
    elif damage == 'unknown-phase-field':
        building['meetingData']['phases'][0]['default'] = 1
    elif damage == 'zero-phase-speed':
        building['meetingData']['phases'][0]['gatheringSpeed'] = 0
    elif damage == 'boolean-staff':
        building['rooms']['MEETING']['phases'][0]['maxStationedNum'] = True
    elif damage == 'duplicate-room-policy':
        building['rooms']['MEETING']['maxCount'] = 2
    elif damage == 'unknown-slot':
        building['meetingSlotId'] = 'UNKNOWN'
    elif damage == 'slot-size':
        building['rooms']['MEETING']['size'] = {'col': 100, 'row': 100}
    else:
        building['rooms']['MEETING']['category'] = 'CUSTOM'
    before = copy.deepcopy(values)
    with pytest.raises(ValueError):
        rules(values)
    # NaN is not equal to itself; the serialized source is preserved for it.
    if damage != 'worker-nan':
        assert values == before


@pytest.mark.parametrize('change', ['source', 'speed', 'capacity', 'variant-name', 'record-number', 'type-number',
    'receive-bonus', 'visitor-text', 'credit-bonus', 'communication-duration'])
def test_each_consumed_source_change_requires_a_new_rule_identity(change):
    values = tables()
    original = rules(values)
    ident = 'other-source' if change == 'source' else original.data_hash
    clue = values['clue_data']
    if change == 'speed':
        values['building_data']['meetingData']['phases'][0]['gatheringSpeed'] += 1
    elif change == 'capacity':
        clue['inventoryLimit'] += 1
    elif change == 'variant-name':
        clue['clues'][0]['clueName'] = 'Different authored name'
    elif change == 'record-number':
        clue['clues'][0]['number'], clue['clues'][1]['number'] = 2, 1
    elif change == 'type-number':
        clue['clueTypes'][0]['clueNumber'], clue['clueTypes'][1]['clueNumber'] = 2, 1
    elif change == 'receive-bonus':
        clue['receiveTimeBonus'][0]['receiveBonus'] += 1
    elif change == 'visitor-text':
        clue['messageLeaveBoardConstData']['recordsTextTip'] = 'Changed authored tip'
    elif change == 'credit-bonus':
        clue['transferBonus'] += 1
    elif change == 'communication-duration':
        clue['communicationDuration'] += 1
    assert rules(values, ident).hash != original.hash


def test_missing_optional_table_never_advertises_a_clue_inventory():
    assert catalog(None) is None
    assert catalog(SimpleNamespace(manifest={'tables': {'building_data': 'authored'}})) is None
    assert validate_table({}, None, {}) is None
    with pytest.raises(ValueError):
        catalog(SimpleNamespace(manifest={'tables': {'clue_data': 'authored'}}))
    with pytest.raises(DomainError):
        rules().clue('MISSING')
    for level in (True, 0, 4):
        with pytest.raises(DomainError):
            rules().phase(level)


def test_bad_declared_table_is_rejected_before_opening_or_migrating_a_save(tmp_path):
    values = tables()
    values['clue_data']['clues'][0]['clueType'] = 'UNDECLARED'
    settings, accepted = accepted_authored_snapshot(tmp_path, values)
    sentinel = b'Existing save sentinel must remain unopened'
    settings.database_path.write_bytes(sentinel)
    with pytest.raises(ValueError):
        Runtime(settings, accepted_snapshot=accepted)
    assert settings.database_path.read_bytes() == sentinel


def test_runtime_exposes_the_declared_catalog_without_creating_a_base_or_clue_wallet(tmp_path):
    values = tables()
    settings, accepted = accepted_authored_snapshot(tmp_path, values)
    runtime = Runtime(settings, accepted_snapshot=accepted)
    try:
        source = runtime.building_meeting_rules
        assert source is runtime.data.building_meeting_rules and len(source.clues) == 4
        assert source.slot_id == 'function_c'
        with runtime.database.transaction(write=False) as session:
            assert session.query(m.NativeBuildingAccount).count() == 0 and session.query(m.Building).count() == 0
    finally:
        runtime.database.close()


def test_source_validation_rejects_a_declared_clue_table_without_its_building_source():
    values = tables()
    del values['building_data']
    with pytest.raises(ValueError):
        validate_tables(values)
