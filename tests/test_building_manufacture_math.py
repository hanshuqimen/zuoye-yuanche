"""Authored manufacturing inputs; no official tables, method bodies, or client fixtures."""
import copy
from dataclasses import replace
from fractions import Fraction as F

import pytest

from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_manufacture import ManufactureCatalog, validate_table


def inputs():
    items = {ident: {'itemId': ident, 'itemType': kind} for ident, kind in
             [('output', 'MATERIAL'), ('input', 'MATERIAL'), ('currency', 'GOLD'), ('alternate', 'MATERIAL')]}
    rooms = {'MANUFACTURE': {'maxCount': 3, 'phases': [{'maxStationedNum': n} for n in (1, 2, 3)]},
             'CONTROL': {'maxCount': 1, 'phases': [{}]}}
    recipe = {'formulaId': 'costed', 'buffType': 'M_AUTHORED', 'formulaType': 'F_AUTHORED',
        'itemId': 'output', 'count': 2, 'costPoint': 10, 'weight': 5,
        'costs': [{'id': 'input', 'type': 'MATERIAL', 'count': 2}, {'id': 'currency', 'type': 'GOLD', 'count': 7}],
        'requireRooms': [{'roomId': 'MANUFACTURE', 'roomLevel': 2, 'roomCount': 1}], 'requireStages': ['stage']}
    free = {**copy.deepcopy(recipe), 'formulaId': 'free', 'costs': [], 'itemId': 'alternate', 'count': 1}
    table = {'rooms': rooms, 'manufactData': {'basicSpeedBuff': 0.01,
        'phases': [{'outputCapacity': n, 'speed': 1.0} for n in (11, 16, 21)]},
        'manufactInputCapacity': 99, 'manufactLaborCostUnit': 1, 'manufactReduceTimeUnit': 180,
        'manufactFormulas': {'costed': recipe, 'free': free}}
    return table, items, {'stage': {}}


@pytest.fixture
def source():
    return ManufactureCatalog(*inputs(), data_hash='authored-manufacturing-v1')


def step(duration, stationed=1, active=0, bonus=F(0), capacity=0):
    return factory.Interval(F(duration), stationed, active, F(bonus), capacity)


def test_material_reservation_resize_and_completed_consumption_are_separate(source):
    created = factory.create(source, 'costed', 4)
    assert created.inventory_delta == {'input': -8, 'currency': -28}
    half = factory.advance(source, created.queue, 1, [step(9)])
    assert half.completed == 0 and half.consumed_reservation == {}
    assert factory.reserved(source, half.queue) == {'input': 8, 'currency': 28}
    one = factory.advance(source, half.queue, 1, [step(1)])
    assert one.completed == 1 and one.consumed_reservation == {'input': 2, 'currency': 7}
    resized = factory.resize(source, one.queue, 1)
    assert resized.inventory_delta == {'input': 4, 'currency': 14}
    assert resized.queue.output == 1 and factory.reserved(source, resized.queue) == {'input': 2, 'currency': 7}
    increase = factory.resize(source, resized.queue, 3)
    assert increase.inventory_delta == {'input': -4, 'currency': -14}


def test_capacity_counts_recipe_volume_not_product_quantity_and_discards_blocked_time(source):
    q = factory.create(source, 'costed', 9).queue
    filled = factory.advance(source, q, 1, [step(1_000_000)])
    assert filled.completed == 2 and filled.queue.output == 2 and filled.queue.remaining == 7
    assert filled.queue.progress == 0 and filled.working_seconds == 20
    assert factory.collect(source, filled.queue).inventory_delta == {'output': 4}
    empty = factory.collect(source, filled.queue).queue
    after = factory.advance(source, empty, 1, [step(1)])
    assert after.completed == 0 and after.queue.progress == 1  # No million-second bank.


def test_tired_workers_keep_base_production_but_empty_facility_does_not(source):
    q = factory.create(source, 'free', 3).queue
    empty = factory.advance(source, q, 1, [step(100, stationed=0, active=0, bonus=10)])
    assert empty.queue == q and empty.working_seconds == 0
    tired = factory.advance(source, q, 1, [step(10)])
    assert tired.completed == 1 and tired.queue.saved_time == 0
    active = factory.advance(source, q, 1, [step(10, active=1)])
    assert active.completed == 1 and active.queue.progress == F(1, 10) and active.queue.saved_time == F(1, 10)


def test_exact_fatigue_boundary_interval_and_partition_invariance(source):
    q = factory.create(source, 'costed', 9).queue
    split = [step(F(100, 101), active=1), step(9, active=0)]
    combined = factory.advance(source, q, 3, split)
    a = factory.advance(source, q, 3, split[:1])
    b = factory.advance(source, a.queue, 3, split[1:])
    assert combined.queue == b.queue
    assert combined.completed == 1 and combined.queue.progress == 0
    assert combined.queue.saved_time == F(1, 101)
    assert a.completed + b.completed == combined.completed
    assert a.working_seconds + b.working_seconds == combined.working_seconds


def test_capacity_bonus_loss_preserves_existing_output_and_resumes_after_collection(source):
    q = factory.create(source, 'free', 8).queue
    high = factory.advance(source, q, 1, [step(50, capacity=20)])
    assert high.queue.output == 5
    shrunk = factory.advance(source, high.queue, 1, [step(100)])
    assert shrunk.queue == high.queue and shrunk.completed == 0
    claimed = factory.collect(source, shrunk.queue)
    resumed = factory.advance(source, claimed.queue, 1, [step(10)])
    assert claimed.inventory_delta == {'alternate': 5} and resumed.completed == 1


def test_exact_negative_savings_are_retained_but_zero_rate_freezes_progress(source):
    q = factory.create(source, 'free', 3).queue
    slow = factory.advance(source, q, 1, [step(10, bonus=F(-1, 2))])
    assert slow.queue.progress == 5 and slow.queue.saved_time == -5
    paused = factory.advance(source, slow.queue, 1, [step(100, bonus=-1)])
    assert paused.queue == slow.queue


def test_exhausted_queue_cannot_keep_partial_progress_or_gain_extra_output(source):
    q = factory.create(source, 'free', 1).queue
    done = factory.advance(source, q, 1, [step(20, active=1)])
    assert done.queue.remaining == 0 and done.queue.output == 1 and done.queue.progress == 0
    assert done.working_seconds == F(1000, 101)
    assert factory.advance(source, done.queue, 1, [step(1000)]).queue == done.queue


def test_partial_progress_survives_resize_but_not_cancel_and_formula_switch(source):
    q = factory.advance(source, factory.create(source, 'costed', 3).queue, 1, [step(7)]).queue
    assert factory.resize(source, q, 2).queue.progress == 7
    cancelled = factory.resize(source, q, 0)
    assert cancelled.inventory_delta == {'input': 6, 'currency': 21}
    assert cancelled.queue.progress == 0
    changed = factory.switch(source, q, 'free', 9)
    assert changed.inventory_delta == {'input': 6, 'currency': 21}
    assert changed.queue.formula_id == 'free' and changed.queue.progress == changed.queue.saved_time == 0


def test_switch_refuses_to_relabel_uncollected_outputs_and_nets_same_material_reservation(source):
    q = factory.create(source, 'costed', 3).queue
    delta = factory.switch(source, q, 'costed', 1).inventory_delta
    assert delta == {'input': 4, 'currency': 14}
    done = factory.advance(source, q, 1, [step(10)]).queue
    with pytest.raises(DomainError, match='切换制造配方'):
        factory.switch(source, done, 'free', 1)


def test_collection_only_grants_completed_outputs_and_never_reserves_paid_refills(source):
    costed = factory.advance(source, factory.create(source, 'costed', 4).queue, 1, [step(11)]).queue
    collected = factory.collect(source, costed, auto_replenish=True)
    assert collected.inventory_delta == {'output': 2}
    assert collected.queue.remaining == 3 and collected.queue.progress == 1 and not collected.auto_replenished
    assert factory.collect(source, collected.queue, auto_replenish=True).inventory_delta == {}
    free = factory.advance(source, factory.create(source, 'free', 2).queue, 1, [step(10)]).queue
    refill = factory.collect(source, free, auto_replenish=True)
    assert refill.queue.remaining == 99 and refill.auto_replenished and refill.inventory_delta == {'alternate': 1}
    idle = factory.create(source, 'free', 0).queue
    assert factory.collect(source, idle, auto_replenish=True).queue == idle


def test_pack_round_trip_preserves_exact_signed_values_and_input_objects(source):
    q = factory.advance(source, factory.create(source, 'costed', 5).queue, 3,
        [step(F(13, 3), stationed=2, active=2, bonus=F(-1, 7))]).queue
    raw = factory.pack(source, q)
    before = copy.deepcopy(raw)
    assert factory.unpack(source, raw) == q and raw == before
    assert q.remaining == 5 and q.output == 0


@pytest.mark.parametrize('edit', ['different-version', 'bool-remaining', 'float-progress', 'finished-progress',
                                 'unreduced-progress', 'zero-denominator', 'extra-key'])
def test_corrupt_queue_inputs_are_rejected(source, edit):
    q = factory.create(source, 'costed', 1).queue
    with pytest.raises(DomainError):
        if edit == 'different-version':
            factory.validate(source, replace(q, catalog_hash='other'))
        elif edit == 'bool-remaining':
            factory.validate(source, replace(q, remaining=True))
        elif edit == 'float-progress':
            factory.validate(source, replace(q, progress=0.5))
        elif edit == 'finished-progress':
            factory.validate(source, replace(q, remaining=0, progress=F(1)))
        else:
            raw = factory.pack(source, q)
            if edit == 'unreduced-progress':
                raw['progress'] = {'numerator': 2, 'denominator': 4}
            elif edit == 'zero-denominator':
                raw['progress']['denominator'] = 0
            else:
                raw['unknown'] = 1
            factory.unpack(source, raw)


@pytest.mark.parametrize('interval', [factory.Interval(F(-1), 1, 1), factory.Interval(F(1), 0, 1),
    factory.Interval(F(1), True, 0), factory.Interval(F(1), 4, 1), factory.Interval(0.1, 1, 1),
    factory.Interval(F(1), 1, 1, F(-2)), factory.Interval(F(1), 1, 1, capacity_bonus=-11)])
def test_invalid_or_unknown_production_intervals_fail_instead_of_guessing(source, interval):
    with pytest.raises(DomainError):
        factory.advance(source, factory.create(source, 'free', 2).queue, 1, [interval])


def test_unlock_uses_historical_levels_not_only_current_level_and_requires_stage(source):
    history = [{'slot_id': 'a', 'room_id': 'MANUFACTURE', 'level': 2},
               {'slot_id': 'a', 'room_id': 'MANUFACTURE', 'level': 1}]
    assert source.unlocked('costed', history, {'stage'})
    assert not source.unlocked('costed', history, set())
    assert not source.unlocked('costed', history[-1:], {'stage'})


def test_room_counts_use_distinct_simultaneous_slots_not_number_of_versions():
    table, items, stages = inputs()
    table['manufactFormulas']['costed']['requireRooms'][0]['roomCount'] = 2
    source = ManufactureCatalog(table, items, stages, data_hash='authored-counts')
    a = {'slot_id': 'a', 'room_id': 'MANUFACTURE', 'level': 2}
    assert not source.unlocked('costed', [a, a], {'stage'})
    assert source.unlocked('costed', [a, {**a, 'slot_id': 'b'}], {'stage'})


def test_multiple_unlock_conditions_must_coexist_at_a_historical_checkpoint():
    table, items, stages = inputs()
    table['manufactFormulas']['costed']['requireRooms'].append({'roomId': 'CONTROL', 'roomLevel': 1, 'roomCount': 1})
    source = ManufactureCatalog(table, items, stages, data_hash='authored-coexist')
    a = {'slot_id': 'a', 'room_id': 'MANUFACTURE', 'level': 2}
    central = {'slot_id': 'a', 'room_id': 'CONTROL', 'level': 1}
    assert not source.unlocked('costed', [a, central], {'stage'})
    assert source.unlocked('costed', [a, {**central, 'slot_id': 'b'}], {'stage'})


@pytest.mark.parametrize('edit', ['bad-item', 'wrong-cost-kind', 'duplicate-cost', 'unknown-room', 'bad-stage',
                                 'zero-time', 'bool-weight', 'unknown-field', 'missing-capacity', 'nan-speed'])
def test_catalog_rejects_bad_references_units_and_partial_definitions(edit):
    table, items, stages = inputs()
    recipe = table['manufactFormulas']['costed']
    if edit == 'bad-item':
        recipe['itemId'] = 'missing'
    elif edit == 'wrong-cost-kind':
        recipe['costs'][0]['type'] = 'GOLD'
    elif edit == 'duplicate-cost':
        recipe['costs'].append(copy.deepcopy(recipe['costs'][0]))
    elif edit == 'unknown-room':
        recipe['requireRooms'][0]['roomId'] = 'UNVERIFIED'
    elif edit == 'bad-stage':
        recipe['requireStages'] = ['unknown']
    elif edit == 'zero-time':
        recipe['costPoint'] = 0
    elif edit == 'bool-weight':
        recipe['weight'] = True
    elif edit == 'unknown-field':
        recipe['extra'] = 1
    elif edit == 'missing-capacity':
        del table['manufactData']['phases'][0]['outputCapacity']
    else:
        table['manufactData']['basicSpeedBuff'] = float('nan')
    with pytest.raises(ValueError):
        ManufactureCatalog(table, items, stages, data_hash='invalid-authored')


def test_absent_old_catalog_is_not_silently_initialized_but_declared_empty_is_invalid():
    assert validate_table({}, {}, {}) is None
    table, items, stages = inputs()
    table['manufactFormulas'] = {}
    with pytest.raises(ValueError):
        validate_table(table, items, stages)


@pytest.mark.parametrize('amount', [True, -1, 100, 1.0])
def test_invalid_queue_quantities_never_create_reservations(source, amount):
    with pytest.raises(DomainError):
        factory.create(source, 'costed', amount)
