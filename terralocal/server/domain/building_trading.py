"""Ordinary trading transactions on explicitly adopted v3 joint trajectories.

Caller owns the account transaction and the protocol receipt. Native routes and
projection are separate; no official authentication or implicit save adoption.
"""
import copy
import secrets

from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_manufacture_labor as labor
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_trading_state as trading
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value


def _bad():
    return DomainError('BUILDING_TRADING_COMMAND', '贸易操作需要明确的房间、策略或来源', 409)


def _point(ctx, *, adopted=True):
    last, point, frame = manufacture._point(ctx)
    if adopted and not production.is_trading(point.production):
        raise DomainError('BUILDING_TRADING_ADOPTION_REQUIRED', '贸易需要明确采用联合版本', 409)
    return last, point, frame


def _commit(ctx, last, point, frame, action, *, labor_quote=None):
    result, delta, delivered = trading.transition(ctx.data, frame, point.production, action)
    if not delta and same_json_value(result.production, point.production) and same_json_value(
            morale._pack(result.frame), morale._pack(frame)):
        return delivered
    for ident, count in delta.items():
        if count < 0 and ctx.balance(ident) < -count:
            raise DomainError('INSUFFICIENT_ITEM', '贸易交付材料不足', 409)
    last = morale._freeze_observation(ctx, last, point, frame)
    for ident, count in sorted(delta.items(), key=lambda row: (row[1] >= 0, row[0])):
        ctx.change_item(ident, count)
    definition = morale._definition(last.definition['bindings'], result.frame, last.definition['members'],
        last.definition['reason'], {'trading': copy.deepcopy(action), 'inventory_delta': delta},
        data=ctx.data, production=result.production)
    version = morale._append(ctx, last, 'INPUTS', definition)
    if labor_quote is not None:
        labor.commit(ctx, labor_quote, version)
    morale.history(ctx)
    return delivered


def _declaration(value):
    if type(value) is not dict or set(value) != {'strategy', 'enabled'} or type(value['enabled']) is not bool:
        raise _bad()
    if type(value['strategy']) is not str:
        raise _bad()
    return {**value, 'seed': secrets.token_hex(32)}


def adopt(ctx, plans, *, reason):
    from terralocal.server.persistence.migrations import BUILDING_TRADING_REVISION, revision_at_least

    stamp = ctx.session.connection().exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one()
    if not revision_at_least(stamp, BUILDING_TRADING_REVISION):
        raise DomainError('BUILDING_TRADING_SCHEMA_REQUIRED', '贸易联合版本需要先完成数据库迁移', 503)
    last, point, frame = _point(ctx, adopted=False)
    if production.is_trading(point.production):
        raise DomainError('BUILDING_TRADING_ALREADY_ADOPTED', '已有贸易来源不能重新采用或重抽', 409)
    if type(plans) is not dict or not plans or not set(plans) <= trading.slots(frame):
        raise _bad()
    declarations = {slot: _declaration(value) for slot, value in plans.items()}
    return _commit(ctx, last, point, frame, {'op': 'ADOPT', 'reason': reason, 'declarations': declarations})


def initialize(ctx, slot_id, strategy, *, enabled, reason):
    last, point, frame = _point(ctx)
    if type(slot_id) is str and point.production['stations'].get(slot_id) is not None:
        raise DomainError('BUILDING_TRADING_ALREADY_INITIALIZED', '已有贸易订单来源不能重新初始化', 409)
    return _commit(ctx, last, point, frame, {'op': 'INITIALIZE', 'slot_id': slot_id, 'reason': reason,
        'declaration': _declaration({'strategy': strategy, 'enabled': enabled})})


def change_strategy(ctx, slot_id, strategy):
    last, point, frame = _point(ctx)
    return _commit(ctx, last, point, frame, {'op': 'STRATEGY', 'slot_id': slot_id, 'strategy': strategy})


def deliver(ctx, slot_id, order_id):
    last, point, frame = _point(ctx)
    return _commit(ctx, last, point, frame, {'op': 'DELIVER', 'slot_id': slot_id, 'order_id': order_id})


def delete(ctx, slot_id, order_id):
    last, point, frame = _point(ctx)
    return _commit(ctx, last, point, frame, {'op': 'DELETE', 'slot_id': slot_id, 'order_id': order_id})


def batch(ctx, slots):
    last, point, frame = _point(ctx)
    if (type(slots) is not list or not slots or any(type(slot) is not str for slot in slots)
            or len(set(slots)) != len(slots)):
        raise DomainError('BUILDING_TRADING_BATCH_INVALID', '贸易批量交付需要不重复的房间', 409)
    stations = point.production['stations']
    if not set(slots) <= set(stations):
        raise DomainError('BUILDING_TRADING_ROOM', '当前账号没有匹配的贸易站', 404)
    if any(stations[slot] is None for slot in slots):
        raise DomainError('BUILDING_TRADING_INITIALIZATION_REQUIRED', '贸易站需要明确初始化订单来源', 409)
    identifiers = trading.batch_inputs(ctx.data, point.production, slots)
    balances = {ident: ctx.balance(ident) for ident in sorted(identifiers)}
    selected = trading.batch_selection(ctx.data, point.production, slots, balances)
    return _commit(ctx, last, point, frame,
        {'op': 'BATCH', 'slots': slots, 'balances': balances, 'selected': selected})


def accelerate(ctx, slot_id, order_id, cost):
    last, point, frame = _point(ctx)
    quote = labor.quote(ctx, slot_id, cost, kind='TRADING', order_id=order_id)
    return _commit(ctx, last, point, frame,
        {'op': 'ACCELERATE', 'slot_id': slot_id, 'order_id': order_id, 'cost': cost}, labor_quote=quote)


def inspect(ctx):
    last, root = morale.history(ctx)
    if last is None or not production.is_trading(last.definition.get('production')):
        return {'adopted': False, 'nativeAvailable': False,
            'nativeProtocolAvailable': getattr(ctx.data, 'building_trading_catalog', None) is not None}
    point, frame = cursor.read(ctx, last, root)
    result = cursor.project(ctx.data, last, frame, max(0, ctx.now - point.observed_at), point.production)
    return {'adopted': True, 'nativeAvailable': False, 'nativeProtocolAvailable': True, 'policy': dict(trading.POLICY),
        'observedAt': point.observed_at, 'projectedAt': max(ctx.now, point.observed_at),
        'frame': morale._pack(result.frame), 'production': result.production}
