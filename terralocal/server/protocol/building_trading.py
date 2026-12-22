"""Matched trading DTOs and explicit base-only native wire compatibility policy.

Field names/types come from the existing clear client index. The remaining-work
and success-ack choices are documented compatibility policies, not recovered
official method bodies. Local choice state never enters the player projection.
"""
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_morale_math as maths
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_trading as trading
from terralocal.server.domain import building_trading_state as state

WIRE_POLICY = {'scope': 'explicit-base-only-joint-trading', 'stop': 0, 'run': 1,
    'order_type': 'matched-ordinary-strategy-name', 'process_point': 'remaining-base-work',
    'stopped_speed': 0, 'empty_undeclared_strategy_display': 'O_GOLD-without-orders-or-generation',
    'ordinary_special_fields': 'no-extra-cost-or-special-gold-tag', 'acceleration_result': 'successful-application-ack-zero',
    'drone_cost_boundary': 'exact-positive-cost-reject-excess-or-insufficient',
    'native_consumption_verified': False}
Slot = Annotated[str, Field(strict=True, min_length=1, max_length=32)]
OrderId = Annotated[StrictInt, Field(ge=1, le=9_223_372_036_854_775_807)]


class OrderRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    slotId: Slot
    orderId: OrderId


class StrategyRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    slotId: Slot
    strategy: Literal['O_GOLD', 'O_DIAMOND']


class AccelerateRequest(OrderRequest):
    cost: StrictInt = Field(ge=1, le=2_147_483_647)


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    slotList: list[Slot] = Field(min_length=1)


def _bundle(value):
    return {'id': value.item_id, 'type': value.item_type, 'count': value.count}


def _order(catalog, value):
    rule = catalog.rule(value.rule_id)
    return {'instId': value.inst_id, 'type': rule.strategy, 'delivery': [_bundle(rule.delivery)],
        'gain': _bundle(rule.gain), 'buff': [], 'extraCost': False,
        'specGoldTag': {'activated': False, 'from': ''}}


def snapshot(ctx):
    last, root = morale.history(ctx)
    if last is None or not production.is_trading(last.definition.get('production')):
        return None
    point, frame = cursor.read(ctx, last, root)
    at = max(ctx.now, point.observed_at)
    projected = cursor.project(ctx.data, last, frame, at - point.observed_at, point.production)
    _, stations, _ = state.unpack(ctx.data, projected.production)
    catalog, rules = state.source(ctx.data), ctx.data.building_morale_rules
    skill_bonuses = None
    if production.is_skilled(projected.production):
        from terralocal.server.domain.building_skill_state import bonuses

        skill_bonuses = bonuses(ctx.data, projected.frame, projected.production)
    result = {}
    for slot, station in sorted(stations.items()):
        room = projected.frame['rooms'][slot]
        limit, _, base_speed, _ = catalog.phase(room['level'])
        skill_speed = skill_bonuses.rooms[slot].trading_speed if skill_bonuses else 0
        skill_limit = skill_bonuses.rooms[slot].trading_limit if skill_bonuses else 0
        limit += skill_limit
        workers = [ident for ident, worker in projected.frame['workers'].items() if worker['slot_id'] == slot]
        active = sum(projected.frame['workers'][ident]['ap'] > rules.tired_threshold for ident in workers)
        running = room['status'] == 'WORKING'
        ap_cost = maths.wire_rate_compat(projected.rates[workers[0]]) if running and workers else 0
        base = -(rules.display_factor // 3600) if running else 0
        queue = station.queue if station is not None else None
        pending = queue.pending if queue is not None else None
        next_order = None
        if pending is not None:
            work = catalog.rule(pending.order.rule_id).work
            speed = (base_speed + active * catalog.worker_speed + skill_speed if skill_bonuses
                else base_speed * (1 + active * catalog.worker_speed))
            next_order = {'order': pending.order.inst_id, 'processPoint': float(work - pending.progress),
                'speed': float(speed) if running else 0.0,
                'maxPoint': work}
        result[slot] = {'buff': {'speed': float(active * catalog.worker_speed + skill_speed), 'limit': skill_limit},
            'state': WIRE_POLICY['run'] if running else WIRE_POLICY['stop'], 'lastUpdateTime': at,
            'strategy': queue.strategy if queue is not None else 'O_GOLD', 'stockLimit': limit,
            'apCost': ap_cost, 'stock': [_order(catalog, order) for order in queue.stock] if queue is not None else [],
            'next': next_order, 'display': {'baseBuff': base, 'buff': ap_cost - base}, 'presetQueue': []}
    return result


def router(runtime):
    api = APIRouter()
    source = getattr(runtime, 'building_trading_catalog', None)
    limit = runtime.data.building_morale_rules.room_limits['TRADING'] if source else 5

    class BoundedBatch(BatchRequest):
        slotList: list[Slot] = Field(min_length=1, max_length=limit)

    def mutate(request, operation, payload, action):
        from terralocal.server.main import credentials

        key = request.headers.get('idempotency-key') or request.headers.get('seqnum', '')
        return runtime.mutate(*credentials(request), key, operation, payload, action, account_scoped=True)

    @api.post('/building/deliveryOrder')
    def deliver(payload: OrderRequest, request: Request):
        def action(ctx):
            trading.deliver(ctx, payload.slotId, payload.orderId)
            return {}
        return mutate(request, 'trading-deliver', payload.model_dump(), action)

    @api.post('/building/deleteOrder')
    def delete(payload: OrderRequest, request: Request):
        def action(ctx):
            trading.delete(ctx, payload.slotId, payload.orderId)
            return {}
        return mutate(request, 'trading-delete', payload.model_dump(), action)

    @api.post('/building/changeStrategy')
    def strategy(payload: StrategyRequest, request: Request):
        def action(ctx):
            trading.change_strategy(ctx, payload.slotId, payload.strategy)
            return {}
        return mutate(request, 'trading-strategy', payload.model_dump(), action)

    @api.post('/building/accelerateOrder')
    def accelerate(payload: AccelerateRequest, request: Request):
        def action(ctx):
            trading.accelerate(ctx, payload.slotId, payload.orderId, payload.cost)
            return {'result': 0}
        return mutate(request, 'trading-accelerate', payload.model_dump(), action)

    @api.post('/building/deliveryBatchOrder')
    def batch(payload: BoundedBatch, request: Request):
        return mutate(request, 'trading-batch', payload.model_dump(),
            lambda ctx: {'delivered': trading.batch(ctx, payload.slotList)})

    return api
