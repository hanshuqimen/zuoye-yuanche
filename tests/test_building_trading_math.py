"""Authored ordinary trading inputs; no official assets or protected code."""
import copy
from collections import Counter
from dataclasses import replace
from fractions import Fraction as F

import pytest

from terralocal.server.domain import building_trading_math as trade
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_trading import TradingCatalog, validate_table


def inputs():
    table = {'rooms': {'TRADING': {'phases': [{'maxStationedNum': n} for n in (1, 2, 3)]}},
        'tradingData': {'basicSpeedBuff': 0.01, 'phases': [
            {'orderLimit': cap, 'orderRarity': rarity, 'orderSpeed': 1.0}
            for cap, rarity in zip((2, 3, 4), (1, 2, 3), strict=True)]},
        'tradingLaborCostUnit': 1, 'tradingReduceTimeUnit': 180, 'tradingStrategyUnlockLevel': 3,
        'manufactFormulas': {'made-gold': {'formulaId': 'made-gold', 'formulaType': 'F_GOLD', 'itemId': 'gold', 'count': 1},
            'made-shard': {'formulaId': 'made-shard', 'formulaType': 'F_DIAMOND', 'itemId': 'shard', 'count': 1}}}
    items = {ident: {'itemId': ident, 'itemType': kind} for ident, kind in (
        ('gold', 'MATERIAL'), ('shard', 'MATERIAL'), ('cash', 'GOLD'), ('orundum', 'DIAMOND_SHD'), ('premium', 'DIAMOND'))}
    return table, items


@pytest.fixture
def source():
    return TradingCatalog(*inputs(), data_hash='authored-base-trading-v1')


def interval(seconds, stationed=1, active=0, *, enabled=True, bonus=F(0), capacity=0):
    return trade.Interval(F(seconds), stationed, active, enabled, bonus, capacity)


def started(source, *, strategy='O_GOLD', level=3, draw=0):
    return trade.advance(source, trade.create(source, strategy, level), level, [interval(0)], draws=[draw]).queue


def test_rule_prices_use_shards_and_orundum_instead_of_premium_currency(source):
    assert [(source.rules[key].delivery.count, source.rules[key].gain.count, source.rules[key].work)
            for key in ('GOLD_2', 'GOLD_3', 'GOLD_4')] == [(2, 1000, 8640), (3, 1500, 12600), (4, 2000, 16560)]
    rule = source.rules['DIAMOND_2']
    assert (rule.delivery.item_id, rule.delivery.count) == ('shard', 2)
    assert (rule.gain.item_id, rule.gain.item_type, rule.gain.count, rule.work) == ('orundum', 'DIAMOND_SHD', 20, 7200)


def test_every_integer_choice_has_exact_level_distribution_and_no_unsupported_rarity(source):
    expected = {1: {'GOLD_2': 100}, 2: {'GOLD_2': 60, 'GOLD_3': 40},
                3: {'GOLD_2': 30, 'GOLD_3': 50, 'GOLD_4': 20}}
    for level in (1, 2, 3):
        assert Counter(source.choose('O_GOLD', level, n).rule_id for n in range(100)) == expected[level]
    assert {source.choose('O_DIAMOND', 3, n).rule_id for n in range(100)} == {'DIAMOND_2'}


@pytest.mark.parametrize('damage', ['missing-shard', 'wrong-shard-type', 'ambiguous-money', 'missing-orundum',
                                   'wrong-item-key', 'unsupported-rarity', 'phase-mismatch', 'invalid-speed'])
def test_catalog_refuses_ambiguous_or_unsupported_sources(damage):
    table, items = inputs()
    if damage == 'missing-shard':
        del table['manufactFormulas']['made-shard']
    elif damage == 'wrong-shard-type':
        items['shard']['itemType'] = 'DIAMOND'
    elif damage == 'ambiguous-money':
        items['cash2'] = {'itemId': 'cash2', 'itemType': 'GOLD'}
    elif damage == 'missing-orundum':
        del items['orundum']
    elif damage == 'wrong-item-key':
        items['gold']['itemId'] = 'different'
    elif damage == 'unsupported-rarity':
        table['tradingData']['phases'][0]['orderRarity'] = 4
    elif damage == 'phase-mismatch':
        table['tradingData']['phases'].pop()
    else:
        table['tradingData']['phases'][0]['orderSpeed'] = float('nan')
    with pytest.raises(ValueError):
        validate_table(table, items)


def test_partial_unrelated_input_does_not_advertise_trading():
    table, items = inputs()
    table['manufactFormulas'] = {'authored': {'formulaType': 'F_AUTHORED'}}
    assert validate_table(table, items) is None


@pytest.mark.parametrize('strategy,level', [('O_DIAMOND', 2), ('O_COMPOUND', 3), ('unknown', 3), ('O_GOLD', True)])
def test_unsupported_strategy_or_locked_level_is_not_enabled(source, strategy, level):
    with pytest.raises(DomainError):
        trade.create(source, strategy, level)


def test_strategy_change_keeps_current_order_and_applies_to_next_start(source):
    first = trade.advance(source, trade.create(source, 'O_GOLD', 3), 3, [interval(4320)], draws=[0]).queue
    changed = trade.change_strategy(source, first, 3, 'O_DIAMOND')
    assert changed.pending == first.pending
    result = trade.advance(source, changed, 3, [interval(4320)], draws=[99])
    assert [order.rule_id for order in result.queue.stock] == ['GOLD_2']
    assert result.queue.pending.order.rule_id == 'DIAMOND_2'
    assert result.queue.pending.progress == 0 and result.draws_used == 1


def test_acquisition_is_independent_of_wallet_and_delivery_quotes_exact_cost_and_gain(source):
    queue = trade.advance(source, trade.create(source, 'O_GOLD', 1), 1, [interval(8640)], draws=[0, 0]).queue
    assert len(queue.stock) == 1 and queue.pending.order.inst_id == 2
    change = trade.deliver(source, queue, 1)
    assert change.inventory_delta == {'gold': -2, 'cash': 1000}
    assert not change.queue.stock and change.queue.pending == queue.pending
    with pytest.raises(DomainError) as missing:
        trade.deliver(source, change.queue, 1)
    assert missing.value.status == 404
    with pytest.raises(DomainError):
        trade.deliver(source, queue, 2)
    assert trade.delete(source, queue, 1).inventory_delta == {}


def test_full_storage_discards_idle_time_and_resume_requires_new_explicit_choice(source):
    result = trade.advance(source, trade.create(source, 'O_GOLD', 1), 1,
        [interval(10_000_000)], draws=[0, 99])
    assert len(result.queue.stock) == 2 and result.queue.pending is None
    assert result.draws_used == 2 and result.working_seconds == 17280
    blocked = trade.advance(source, result.queue, 1, [interval(10_000_000)], draws=[0])
    assert blocked.queue == result.queue and blocked.draws_used == 0 and blocked.working_seconds == 0
    collected = trade.deliver(source, result.queue, 1).queue
    resumed = trade.advance(source, collected, 1, [interval(0)], draws=[99])
    assert resumed.queue.pending.order.inst_id == 3 and resumed.queue.pending.progress == 0


def test_unstaffed_paused_and_zero_rate_intervals_do_not_start_or_bank_work(source):
    initial = trade.create(source, 'O_GOLD', 3)
    intervals = [interval(1000, stationed=0), interval(1000, enabled=False), interval(1000, bonus=F(-1))]
    stopped = trade.advance(source, initial, 3, intervals, draws=[0])
    assert stopped.queue == initial and stopped.draws_used == 0
    working = trade.advance(source, initial, 3, [interval(1)], draws=[0])
    assert working.queue.pending.progress == 1


def test_exact_fractional_work_and_segmented_choices_are_identical(source):
    initial, draws = trade.create(source, 'O_GOLD', 3), [0, 40, 90, 0]
    whole = trade.advance(source, initial, 3, [interval(21340)], draws=draws)
    first = trade.advance(source, initial, 3, [interval(9000)], draws=draws)
    second = trade.advance(source, first.queue, 3, [interval(12340)], draws=draws[first.draws_used:])
    assert second.queue == whole.queue and first.draws_used + second.draws_used == whole.draws_used
    assert first.completed + second.completed == whole.completed
    assert whole.queue.pending.progress == 100
    fractional = trade.advance(source, initial, 3, [interval(1, stationed=2, active=2, bonus=F(1, 2))], draws=[0])
    assert fractional.queue.pending.progress == F(38, 25)


def test_capacity_reduction_keeps_existing_orders_and_pending_progress(source):
    queue = started(source)
    changed = replace(queue, stock=(trade.Order(1, 'GOLD_2'), trade.Order(2, 'GOLD_3')),
        serial=3, pending=trade.Pending(trade.Order(3, 'GOLD_4'), F(5, 2)))
    blocked = trade.advance(source, changed, 3, [interval(1_000_000, capacity=-3)], draws=[])
    assert blocked.queue == changed and blocked.draws_used == 0


def test_acceleration_targets_one_order_uses_base_work_and_discards_last_drone_overflow(source):
    initial = started(source, level=1)
    partial = trade.accelerate(source, initial, 1, 1, 2, running=True, draws=[])
    assert partial.queue.pending.progress == 360 and partial.draws_used == 0 and partial.working_seconds == 0
    almost = replace(initial, pending=replace(initial.pending, progress=F(8639, 1)))
    finished = trade.accelerate(source, almost, 1, 1, 1, running=True, draws=[0])
    assert len(finished.completed) == 1 and finished.queue.stock[0].inst_id == 1
    assert finished.queue.pending.order.inst_id == 2 and finished.queue.pending.progress == 0
    assert finished.working_seconds == 0
    with pytest.raises(DomainError):
        trade.accelerate(source, initial, 1, 1, 49, running=True, draws=[0])


@pytest.mark.parametrize('mode', ['cost-bool', 'cost-zero', 'cost-float', 'paused', 'wrong-id', 'no-choice'])
def test_acceleration_invalid_cost_target_or_choice_is_rejected(source, mode):
    queue = started(source, level=1)
    cost = {'cost-bool': True, 'cost-zero': 0, 'cost-float': 1.0}.get(mode, 1)
    if mode == 'no-choice':
        cost = 48
    with pytest.raises(DomainError):
        trade.accelerate(source, queue, 1, 2 if mode == 'wrong-id' else 1, cost,
            running=mode != 'paused', draws=[])


def test_canonical_codec_preserves_int64_order_ids_and_exact_fractions(source):
    ident = 2**53 + 7
    queue = trade.Queue(source.hash, 'O_DIAMOND', ident + 1, (trade.Order(ident, 'GOLD_4'),),
        trade.Pending(trade.Order(ident + 1, 'DIAMOND_2'), F(1, 3)))
    raw = trade.pack(source, queue)
    assert trade.unpack(source, copy.deepcopy(raw)) == queue
    raw['pending']['progress'] = {'numerator': 2, 'denominator': 6}
    with pytest.raises(DomainError):
        trade.unpack(source, raw)


@pytest.mark.parametrize('damage', ['duplicate', 'unknown-rule', 'wrong-catalog', 'serial-bool', 'completed-progress'])
def test_queue_identity_or_source_corruption_is_rejected(source, damage):
    queue = started(source)
    if damage == 'duplicate':
        queue = replace(queue, stock=(queue.pending.order,))
    elif damage == 'unknown-rule':
        queue = replace(queue, pending=trade.Pending(trade.Order(1, 'placeholder')))
    elif damage == 'wrong-catalog':
        queue = replace(queue, catalog_hash='different-source')
    elif damage == 'serial-bool':
        queue = replace(queue, serial=True)
    else:
        queue = replace(queue, pending=replace(queue.pending, progress=F(8640)))
    with pytest.raises(DomainError):
        trade.validate(source, queue)


def test_zero_time_reads_and_exact_completion_do_not_resample_current_identity(source):
    initial = trade.create(source, 'O_GOLD', 1)
    selected = trade.advance(source, initial, 1, [interval(0)], draws=[0])
    again = trade.advance(source, selected.queue, 1, [interval(0)], draws=[])
    assert again.queue == selected.queue and again.draws_used == 0
    finished = trade.advance(source, again.queue, 1, [interval(8640)], draws=[99])
    assert len(finished.completed) == 1 and finished.draws_used == 1
    assert finished.queue.pending.order.inst_id == 2 and finished.queue.pending.progress == 0
    stable = trade.advance(source, finished.queue, 1, [interval(0)], draws=[])
    assert stable.queue == finished.queue and stable.draws_used == 0


def test_tired_stationed_workers_keep_base_production_without_active_bonus(source):
    result = trade.advance(source, trade.create(source, 'O_GOLD', 3), 3,
        [interval(100, stationed=3, active=3), interval(100, stationed=3, active=0)], draws=[0])
    assert result.queue.pending.progress == 203
    assert result.working_seconds == 200 and result.draws_used == 1


def test_unverified_negative_rate_is_rejected_without_reversing_work(source):
    initial = started(source)
    with pytest.raises(DomainError) as error:
        trade.advance(source, initial, 3, [interval(100, bonus=F(-2))], draws=[])
    assert error.value.status == 501 and initial.pending.progress == 0
