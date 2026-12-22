"""Manufacturing transactions on explicit v2 joint AP/queue boundaries.

Callers use the enclosing account transaction; original client consumption of
the documented wire compatibility policies remains independently unverified.
"""
import copy

from terralocal.server.domain import building_manufacture_labor as labor
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m


def _point(ctx, *, require_joint=True):
    morale.reconcile(ctx)
    last, root = morale.history(ctx)
    if last is None:
        raise DomainError('BUILDING_MANUFACTURE_AP_REQUIRED', '制造需要明确准备的心情来源', 409)
    if require_joint and not production.is_joint(last.definition):
        raise DomainError('BUILDING_MANUFACTURE_ADOPTION_REQUIRED', '制造需要明确采用联合队列版本', 409)
    point, frame = cursor.read(ctx, last, root)
    return last, point, frame


def _commit(ctx, last, point, frame, action, *, labor_quote=None):
    prior = point.production if production.is_joint(last.definition) else None
    result, delta = production.transition(ctx.data, frame, prior, action)
    if prior is not None and not delta and same_json_value(result.production, prior) and same_json_value(
            morale._pack(result.frame), morale._pack(frame)):
        return {}
    last = morale._freeze_observation(ctx, last, point, frame)
    # All quantities are netted before writes; refunds and completed outputs can
    # fund the replacement plan. Overflow/shortage rolls back the whole account transaction.
    for ident, count in delta.items():
        if count < 0 and ctx.balance(ident) < -count:
            raise DomainError('INSUFFICIENT_ITEM', '制造方案原料不足', 409)
    for ident, count in sorted(delta.items(), key=lambda row: (row[1] >= 0, row[0])):
        ctx.change_item(ident, count)
    value = morale._definition(last.definition['bindings'], result.frame, last.definition['members'],
        last.definition['reason'], {'manufacture': copy.deepcopy(action), 'inventory_delta': delta},
        data=ctx.data, production=result.production)
    version = morale._append(ctx, last, 'INPUTS', value)
    if labor_quote is not None:
        labor.commit(ctx, labor_quote, version)
    morale.history(ctx)
    return {}


def adopt(ctx, *, reason):
    if type(reason) is not str or not reason.strip() or len(reason) > 500:
        raise DomainError('BUILDING_MANUFACTURE_ADOPTION_INVALID', '采用联合版本需要明确记录原因', 409)
    last, point, frame = _point(ctx, require_joint=False)
    if production.is_joint(last.definition):
        raise DomainError('BUILDING_MANUFACTURE_ALREADY_ADOPTED', '已有联合队列版本不能重新采用覆盖', 409)
    return _commit(ctx, last, point, frame, {'op': 'ADOPT', 'reason': reason})


def plan(ctx, slot_id, formula_id, remaining, *, enabled=True):
    if type(enabled) is not bool:
        raise DomainError('BUILDING_MANUFACTURE_PLAN_INVALID', '制造启用状态必须是明确布尔值', 409)
    last, point, frame = _point(ctx)
    catalog = production.source(ctx.data)
    recipe = catalog.recipe(formula_id)
    if recipe.stage_requirements:
        raise DomainError('BUILDING_MANUFACTURE_STAGE_SOURCE_UNVERIFIED', '配方关卡资格需要独立的历史来源', 501)
    history = [{'slot_id': r.slot_id, 'room_id': r.room_id, 'level': r.level}
               for r in sorted(ctx.rows(m.BuildingRoomVersion), key=lambda r: r.sequence)]
    if not catalog.unlocked(formula_id, history, set()):
        raise DomainError('BUILDING_MANUFACTURE_LOCKED', '制造配方尚未满足历史设施等级条件', 409)
    return _commit(ctx, last, point, frame, {'op': 'PLAN', 'slot_id': slot_id, 'formula_id': formula_id,
        'remaining': remaining, 'enabled': enabled})


def collect(ctx, slots, *, auto_replenish=False):
    last, point, frame = _point(ctx)
    if (type(slots) is not list or not slots or any(type(slot) is not str for slot in slots)
            or len(set(slots)) != len(slots) or type(auto_replenish) is not bool):
        raise DomainError('BUILDING_MANUFACTURE_COLLECTION_INVALID', '制造领取需要不重复的房间及明确补货设置', 409)
    if not set(slots) <= set(production.unpack(ctx.data, point.production)[0]):
        raise DomainError('BUILDING_MANUFACTURE_ROOM', '当前账号没有匹配的制造站', 404)
    return _commit(ctx, last, point, frame, {'op': 'COLLECT', 'slots': slots, 'auto_replenish': auto_replenish})


def cancel(ctx, slot_id):
    last, point, frame = _point(ctx)
    if type(slot_id) is not str or slot_id not in production.unpack(ctx.data, point.production)[0]:
        raise DomainError('BUILDING_MANUFACTURE_ROOM', '当前账号没有匹配的制造站', 404)
    return _commit(ctx, last, point, frame, {'op': 'CLEAR', 'slot_id': slot_id})


def accelerate(ctx, slot_id, cost):
    last, point, frame = _point(ctx)
    if type(slot_id) is not str or slot_id not in production.unpack(ctx.data, point.production)[0]:
        raise DomainError('BUILDING_MANUFACTURE_ROOM', '当前账号没有匹配的制造站', 404)
    quote = labor.quote(ctx, slot_id, cost)
    return _commit(ctx, last, point, frame, {'op': 'ACCELERATE', 'slot_id': slot_id, 'cost': cost}, labor_quote=quote)


def inspect(ctx):
    last, root = morale.history(ctx)
    if last is None or not production.is_joint(last.definition):
        return {'adopted': False, 'nativeAvailable': False,
                'nativeProtocolAvailable': getattr(ctx.data, 'building_manufacture_catalog', None) is not None}
    point, frame = cursor.read(ctx, last, root)
    projected = cursor.project(ctx.data, last, frame, max(0, ctx.now - point.observed_at), point.production)
    return {'adopted': True, 'nativeAvailable': False, 'nativeProtocolAvailable': True,
        'nativeAcceptanceVerified': False, 'policy': dict(production.descriptor(last.definition['production'])[1]),
        'observedAt': point.observed_at, 'projectedAt': max(ctx.now, point.observed_at),
        'production': projected.production, 'frame': morale._pack(projected.frame)}
