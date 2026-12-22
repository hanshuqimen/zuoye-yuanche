"""Versioned charging balances, canonical phase and existing shared debit commands."""
import copy
from fractions import Fraction as F
from types import SimpleNamespace

import pytest
from test_building_power import power_case, source
from test_building_skill_effects import CHARS, frame, room

from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_power_math as charging
from terralocal.server.domain import building_power_state as power
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain import building_trade_simulation as joint
from terralocal.server.domain import building_trading_state as trade
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m

MEMBERS = {str(i): {'char_id': char, 'phase': 0, 'level': 1, 'template': None} for i, char in enumerate(CHARS, 1)}


def adopt(value, current, *, base=None, battery=None):
    base = production.pack(value, {}, {}) if base is None else base
    battery = charging.Battery(10, F(1, 7), 100) if battery is None else battery
    context = power.pack(value, battery, room_cut=len(current['rooms']), clearing_cut=0, debit_cut=0)
    action = {'op': 'ADOPT', 'reason': 'Explicit authored charging source', 'context': context}
    return skills.adopt_power(value, current, base, MEMBERS, action)


def test_charging_adoption_preserves_explicit_balance_phase_and_old_source():
    value, current = power_case()
    base = production.pack(value, {}, {})
    frozen = copy.deepcopy(base)
    adopted = adopt(value, current, base=base)
    assert production.descriptor(adopted.production) == (skills.POWER_TRAJECTORY_SCHEMA, skills.POWER_POLICY)
    assert power.unpack(value, adopted.production['power_context']) == charging.Battery(10, F(1, 7), 100)
    assert current['workers']['1']['ap'] == adopted.frame['workers']['1']['ap']
    assert base == frozen and 'power_context' not in base


def test_v5_forecast_saves_fractional_charge_and_never_moves_the_source_in_place():
    value, current = power_case()
    adopted = adopt(value, current)
    frozen = copy.deepcopy(adopted.production)
    result = production.forecast(value, adopted.frame, adopted.production, 37)
    assert power.unpack(value, result.production['power_context']) == charging.Battery(14, F(179, 28), 100)
    assert result.frame['workers']['1']['ap'] == 963
    assert production.input_signature(result.production) == production.input_signature(adopted.production)
    assert adopted.production == frozen


def test_repeated_and_partitioned_v5_predictions_keep_charge_and_all_inputs_equal():
    value, current = power_case(10)
    adopted = adopt(value, current)
    whole = production.forecast(value, adopted.frame, adopted.production, 37)
    first = production.forecast(value, adopted.frame, adopted.production, 7)
    second = production.forecast(value, first.frame, first.production, 30)
    assert whole == second
    assert whole == production.forecast(value, adopted.frame, adopted.production, 37)


def test_manufacture_drone_action_debits_the_shared_v5_balance_without_time_or_ap():
    value, _ = power_case()
    current = frame({'power': room('POWER'), 'factory': room('MANUFACTURE')}, ['power', 'factory', ''])
    queue = factory.create(value.building_manufacture_catalog, 'made-gold', 10).queue
    adopted = adopt(value, current, base=production.pack(value, {'factory': queue}, {'factory': True}))
    result, delta = production.transition(value, adopted.frame, adopted.production,
        {'op': 'ACCELERATE', 'slot_id': 'factory', 'cost': 1})
    assert power.unpack(value, result.production['power_context']) == charging.Battery(9, F(1, 7), 100)
    assert result.production['power_context']['debit_cut'] == 1 and delta == {}
    assert result.frame['workers'] == adopted.frame['workers']
    assert production.unpack(value, result.production)[0]['factory'].output > 0


def test_trading_drone_action_uses_the_same_v5_wallet_and_stable_order_identity():
    value, _ = power_case()
    current = frame({'power': room('POWER'), 'trade': room('TRADING')}, ['power', 'trade', ''])
    station = joint.create_station(value.building_trading_catalog, 'O_GOLD', 1, '01' * 32)
    base = trade.pack(value, production.pack(value, {}, {}), {'trade': station}, {'trade': True})
    adopted = adopt(value, current, base=base)
    before = trade.unpack(value, adopted.production)[1]['trade']
    result, delta, _ = trade.transition(value, adopted.frame, adopted.production,
        {'op': 'ACCELERATE', 'slot_id': 'trade', 'order_id': before.queue.pending.order.inst_id, 'cost': 1})
    assert production.is_trading(result.production) and power.unpack(value, result.production['power_context']).value == 9
    assert result.production['power_context']['debit_cut'] == 1 and delta == {}
    assert result.frame['workers'] == adopted.frame['workers']


@pytest.mark.parametrize('case', ['catalog', 'fraction', 'boolean-cut', 'missing-field', 'extra-field', 'capacity', 'boolean-value'])
def test_noncanonical_charging_sources_are_rejected(case):
    value, current = power_case()
    state = adopt(value, current).production
    context = state['power_context']
    if case == 'catalog':
        context['catalog_hash'] = 'other-source'
    elif case == 'fraction':
        context['battery']['progress'] = {'numerator': 2, 'denominator': 14}
    elif case == 'boolean-cut':
        context['debit_cut'] = False
    elif case == 'missing-field':
        del state['power_context']
    elif case == 'extra-field':
        context['ignored'] = 0
    elif case == 'capacity':
        context['battery']['capacity'] = 9
    else:
        context['battery']['value'] = True
    with pytest.raises(DomainError):
        production.unpack(value, state)


def test_charging_mode_cannot_be_adopted_again_to_reset_its_phase_or_balance():
    value, current = power_case()
    adopted = adopt(value, current)
    with pytest.raises(DomainError):
        adopt(value, adopted.frame, base=adopted.production)


def test_new_room_labor_is_bound_to_the_next_existing_room_version():
    value, current = power_case()
    adopted = adopt(value, current)
    after = copy.deepcopy(adopted.frame)
    after['rooms']['new_factory'] = room('MANUFACTURE', status='STOPPED')
    record = SimpleNamespace(account_id=1, data_hash=value.building_morale_rules.data_hash, started_at=20,
                             sequence=2, origin='BUILD', definition={'labor': 3})
    result = skills.labor_action(value, after, adopted.production, {'op': 'ROOM', 'source_id': 'authored-room'},
        get=lambda model, ident: record if model is m.BuildingRoomVersion and ident == 'authored-room' else None,
        account_id=1, at=20)
    assert power.unpack(value, result.production['power_context']) == charging.Battery(7, F(1, 7), 100)
    assert result.production['power_context']['room_cut'] == 2
    assert production.unpack(value, result.production)[0]['new_factory'] is None


def test_clearing_debit_grant_and_capacity_change_preserve_fractional_charge():
    value, current = power_case()
    adopted = adopt(value, current)
    record = SimpleNamespace(account_id=1, data_hash=value.building_morale_rules.data_hash, cleared_at=20,
        sequence=1, after_version_sequence=1, automatic_version_id=None,
        definition={'capacity_before': 100, 'capacity_after': 110, 'price': {'labor': 2}, 'labor_grant': 10})
    result = skills.labor_action(value, adopted.frame, adopted.production, {'op': 'CLEAR', 'source_id': 'authored-clear'},
        get=lambda model, ident: record if model is m.BuildingSlotClearing and ident == 'authored-clear' else None,
        account_id=1, at=20)
    assert power.unpack(value, result.production['power_context']) == charging.Battery(18, F(1, 7), 110)
    assert result.production['power_context']['clearing_cut'] == 1 and result.production['power_context']['room_cut'] == 1


@pytest.mark.parametrize('wrong', ['account', 'sequence', 'time'])
def test_room_debits_cannot_borrow_another_account_version_or_reorder_sources(wrong):
    value, current = power_case()
    adopted = adopt(value, current)
    record = SimpleNamespace(account_id=2 if wrong == 'account' else 1, data_hash=value.building_morale_rules.data_hash,
        started_at=21 if wrong == 'time' else 20, sequence=3 if wrong == 'sequence' else 2,
        origin='BUILD', definition={'labor': 3})
    with pytest.raises(DomainError):
        skills.labor_action(value, adopted.frame, adopted.production, {'op': 'ROOM', 'source_id': 'bad-room'},
            get=lambda model, ident: record, account_id=1, at=20)


def test_charging_adoption_from_fixed_skills_keeps_its_existing_qualified_sources():
    value = source()
    current = frame({'power': room('POWER')}, ['power', '', ''])
    base = production.pack(value, {}, {})
    old = skills.adopt(value, current, base, MEMBERS,
        {'op': 'ADOPT', 'reason': 'Existing fixed skills', 'catalog_hash': value.building_skill_effects_catalog.hash})
    after = adopt(value, old.frame, base=old.production)
    assert after.production['skill_context'] == old.production['skill_context']
    assert power.unpack(value, after.production['power_context']).value == 10
