"""Manufacture/trading drone debits, bound to replayable joint AP versions.

No separate wallet or schema is introduced. Existing construction recovery is
replayed at each debit's room/clearing cut, including recovery discarded at cap.
"""
import uuid
from dataclasses import dataclass

from sqlalchemy import select

from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value
from terralocal.server.persistence import models as m

USED = 'BuildingManufactureLaborUsed'
TRADING_USED = 'BuildingTradingLaborUsed'
EVENTS = {USED, TRADING_USED}
KEYS = {'value', 'sequence', 'morale_version_id', 'after_version_sequence', 'after_clearing_sequence',
        'slot_id', 'cost', 'manufacture_catalog_hash', 'unlock_level'}
TRADING_KEYS = KEYS - {'manufacture_catalog_hash'} | {'trading_catalog_hash', 'order_id'}


def _bad():
    return DomainError('BUILDING_MANUFACTURE_LABOR_STATE', '制造无人机来源、扣款或联合版本不匹配', 503)


def is_acceleration(row):
    value = row.definition
    command = value.get('command') if type(value) is dict else None
    return type(command) is dict and any(type(command.get(key)) is dict
        and command[key].get('op') == 'ACCELERATE' for key in ('manufacture', 'trading'))


def _command(version):
    command = version.definition['command']
    key = 'trading' if 'trading' in command else 'manufacture'
    return ('TRADING' if key == 'trading' else 'MANUFACTURE'), key, command[key]


def _catalog(data, kind):
    if kind == 'MANUFACTURE':
        return production.source(data)
    if kind == 'TRADING':
        from terralocal.server.domain.building_trading_state import source

        return source(data)
    raise _bad()


def _gate(data, current, slot, kind='MANUFACTURE'):
    catalog = _catalog(data, kind)
    level = production.source(data).labor_assist_unlock_level
    if level is None:
        raise DomainError('BUILDING_MANUFACTURE_ASSIST_UNVERIFIED', '当前数据缺少明确无人机协助门槛', 501)
    control = current.get(data.construction_catalog.control_slot_id)
    if control is None or control.room_id != 'CONTROL' or control.level < level:
        raise DomainError('BUILDING_MANUFACTURE_ASSIST_LOCKED', '控制中枢尚未解锁无人机协助', 409)
    room = current.get(slot)
    if room is None or room.room_id != kind:
        raise DomainError('BUILDING_MANUFACTURE_ROOM', '当前账号没有匹配的生产设施', 404)
    return catalog


def _payload(data, version, sequence, room_cut, clearing_cut):
    kind, _, action = _command(version)
    catalog = _catalog(data, kind)
    value = {'value': 1, 'sequence': sequence, 'morale_version_id': version.id,
        'after_version_sequence': room_cut, 'after_clearing_sequence': clearing_cut,
        'slot_id': action['slot_id'], 'cost': action['cost'], 'manufacture_catalog_hash': catalog.hash,
        'unlock_level': production.source(data).labor_assist_unlock_level}
    if kind == 'TRADING':
        value['trading_catalog_hash'] = value.pop('manufacture_catalog_hash')
        value['order_id'] = action['order_id']
    return value


class Replay:
    def __init__(self, data, state, rooms, clearings, events, versions, *, charging=None):
        self.data, self.position, self.references = data, 0, set()
        self.charging = charging
        accelerated = [row for row in versions if is_acceleration(row)]
        by_id = {row.id: row for row in accelerated}
        if len(by_id) != len(accelerated):
            raise _bad()
        self.rows = []
        for event in events:
            value = event.payload
            keys = TRADING_KEYS if event.event_type == TRADING_USED else KEYS
            if (type(value) is not dict or set(value) != keys or type(value['sequence']) is not int
                    or value['sequence'] < 1 or type(value['morale_version_id']) is not str):
                raise _bad()
            row = by_id.pop(value['morale_version_id'], None)
            if (row is None or event.account_id != state.account_id or row.account_id != state.account_id
                    or row.uid != state.uid or row.data_hash != state.data_hash or event.event_type not in EVENTS
                    or str(uuid.UUID(event.id)) != event.id or str(uuid.UUID(row.id)) != row.id
                    or row.origin != 'INPUTS' or not production.is_joint(row.definition)
                    or type(row.observed_at) is not int or event.occurred_at != row.observed_at
                    or type(event.occurred_at) is not int
                    or not state.created_at <= event.occurred_at <= state.last_observed_at):
                raise _bad()
            command = row.definition['command']
            kind, key, action = _command(row)
            expected_keys = {'op', 'slot_id', 'cost'} | ({'order_id'} if kind == 'TRADING' else set())
            if (set(command) != {key, 'inventory_delta'} or not same_json_value(command['inventory_delta'], {})
                    or set(action) != expected_keys or type(action['slot_id']) is not str
                    or type(action['cost']) is not int or not 1 <= action['cost'] <= factory.MAX_VALUE):
                raise _bad()
            if ((event.event_type == TRADING_USED) != (kind == 'TRADING')
                    or kind == 'TRADING' and (row.definition['schema'] != production.descriptor(row.definition['production'])[0]
                        or type(action['order_id']) is not int or not 1 <= action['order_id'] <= 9_223_372_036_854_775_807)):
                raise _bad()
            catalog = _catalog(data, kind)
            if action['cost'] % catalog.labor_cost_unit:
                raise _bad()
            rc, cc = value['after_version_sequence'], value['after_clearing_sequence']
            if (type(rc) is not int or not len(state.definition['rooms']) <= rc <= len(rooms)
                    or type(cc) is not int or not 0 <= cc <= len(clearings)
                    or row.definition['bindings']['room_cut'] != rc
                    or not same_json_value(value, _payload(data, row, value['sequence'], rc, cc))):
                raise _bad()
            self.rows.append(event)
        self.rows.sort(key=lambda event: event.payload['sequence'])
        if by_id or [event.payload['sequence'] for event in self.rows] != list(range(1, len(self.rows) + 1)):
            raise _bad()

    def before(self, value, progress, at, capacity, room_cut, clearing_cut, limit, current, interval):
        from terralocal.server.domain.building_construction import _advance

        if type(limit) is not int or limit < at:
            raise _bad()
        while self.position < len(self.rows):
            event = self.rows[self.position]
            payload = event.payload
            rc, cc = payload['after_version_sequence'], payload['after_clearing_sequence']
            if rc < room_cut or cc < clearing_cut:
                raise _bad()
            if rc != room_cut or cc != clearing_cut or event.occurred_at > limit:
                break
            if event.occurred_at < at:
                raise _bad()
            _gate(self.data, current, payload['slot_id'], 'TRADING' if event.event_type == TRADING_USED else 'MANUFACTURE')
            value, progress = (self.charging.advance(value, progress, at, event.occurred_at, capacity,
                room_cut, clearing_cut, self.position) if self.charging is not None
                else _advance(value, progress, event.occurred_at - at, capacity, interval))
            if value < payload['cost']:
                raise _bad()
            value -= payload['cost']
            at = event.occurred_at
            self.references.add(event.id)
            self.position += 1
            if self.charging is not None:
                self.charging.checkpoint(value, progress, at, capacity, room_cut, clearing_cut, self.position)
        return value, progress, at

    def finish(self):
        if self.position != len(self.rows):
            raise _bad()


@dataclass(frozen=True)
class Quote:
    state: object
    before: tuple
    at: int
    cost: int
    slot_id: str
    value: int
    progress: int
    room_cut: int
    clearing_cut: int
    sequence: int
    kind: str = 'MANUFACTURE'
    order_id: int | None = None


def quote(ctx, slot_id, cost, *, kind='MANUFACTURE', order_id=None):
    from terralocal.server.domain import building_construction as construction
    from terralocal.server.domain import building_power_ledger as power_ledger

    source, state, slots, rooms, current = construction._account(ctx)
    catalog = _gate(ctx.data, current, slot_id, kind)
    if (kind == 'TRADING' and (type(order_id) is not int or not 1 <= order_id <= 9_223_372_036_854_775_807)
            or kind == 'MANUFACTURE' and order_id is not None):
        raise _bad()
    factory._int(cost, 1)
    if cost % catalog.labor_cost_unit:
        raise DomainError('BUILDING_MANUFACTURE_ACCEL_COST', '无人机消耗不符合当前计量单位', 409)
    powered = power_ledger.current(ctx, observe=True)
    if powered is not None:
        value, progress = powered.battery.value, powered.battery.progress
    else:
        value, progress = construction._advance(state.labor_value, state.labor_progress,
            ctx.now - state.last_observed_at, source.capacity([slot.slot_id for slot in slots]), source.labor_recover_time)
    if value < cost:
        raise DomainError('INSUFFICIENT_LABOR', '无人机不足', 409)
    events = ctx.session.scalars(select(m.DomainEvent).where(
        m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type.in_(EVENTS))).all()
    return Quote(state, (state.labor_value, state.labor_progress, state.last_observed_at), ctx.now,
        cost, slot_id, value, progress, len(rooms), len(ctx.rows(m.BuildingSlotClearing)), len(events) + 1, kind, order_id)


def commit(ctx, value, version):
    state = value.state
    kind, _, action = _command(version)
    expected = {'op': 'ACCELERATE', 'slot_id': value.slot_id, 'cost': value.cost}
    if value.kind == 'TRADING':
        expected['order_id'] = value.order_id
    if (state.account_id != ctx.account_id or ctx.now != value.at
            or (state.labor_value, state.labor_progress, state.last_observed_at) != value.before
            or kind != value.kind or not same_json_value(action, expected)):
        raise _bad()
    if production.is_power(version.definition['production']):
        from terralocal.server.domain.building_power_math import Battery
        from terralocal.server.domain.building_power_state import unpack

        context = version.definition['production']['power_context']
        if (unpack(ctx.data, context) != Battery(value.value - value.cost, value.progress,
                ctx.data.construction_catalog.capacity([row.slot_id for row in ctx.rows(m.NativeBuildingSlot)]))
                or context['debit_cut'] != value.sequence):
            raise _bad()
        progress = value.progress.numerator // value.progress.denominator
    else:
        progress = value.progress
    state.labor_value, state.labor_progress, state.last_observed_at = value.value - value.cost, progress, value.at
    payload = _payload(ctx.data, version, value.sequence, value.room_cut, value.clearing_cut)
    ctx.emit(TRADING_USED if kind == 'TRADING' else USED, **{key: item for key, item in payload.items() if key != 'value'})
    ctx.session.flush()
