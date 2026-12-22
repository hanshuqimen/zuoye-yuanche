"""Manufacture drone debits, cross-bound to replayable joint AP versions.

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
EVENTS = {USED}
KEYS = {'value', 'sequence', 'morale_version_id', 'after_version_sequence', 'after_clearing_sequence',
        'slot_id', 'cost', 'manufacture_catalog_hash', 'unlock_level'}


def _bad():
    return DomainError('BUILDING_MANUFACTURE_LABOR_STATE', '制造无人机来源、扣款或联合版本不匹配', 503)


def is_acceleration(row):
    value = row.definition
    command = value.get('command') if type(value) is dict else None
    action = command.get('manufacture') if type(command) is dict else None
    return type(action) is dict and action.get('op') == 'ACCELERATE'


def _gate(data, current, slot):
    catalog = production.source(data)
    level = catalog.labor_assist_unlock_level
    if level is None:
        raise DomainError('BUILDING_MANUFACTURE_ASSIST_UNVERIFIED', '当前数据缺少明确无人机协助门槛', 501)
    control = current.get(data.construction_catalog.control_slot_id)
    if control is None or control.room_id != 'CONTROL' or control.level < level:
        raise DomainError('BUILDING_MANUFACTURE_ASSIST_LOCKED', '控制中枢尚未解锁无人机协助', 409)
    room = current.get(slot)
    if room is None or room.room_id != 'MANUFACTURE':
        raise DomainError('BUILDING_MANUFACTURE_ROOM', '当前账号没有匹配的制造站', 404)
    return catalog


def _payload(data, version, sequence, room_cut, clearing_cut):
    action = version.definition['command']['manufacture']
    catalog = production.source(data)
    return {'value': 1, 'sequence': sequence, 'morale_version_id': version.id,
        'after_version_sequence': room_cut, 'after_clearing_sequence': clearing_cut,
        'slot_id': action['slot_id'], 'cost': action['cost'], 'manufacture_catalog_hash': catalog.hash,
        'unlock_level': catalog.labor_assist_unlock_level}


class Replay:
    def __init__(self, data, state, rooms, clearings, events, versions):
        self.data, self.position, self.references = data, 0, set()
        accelerated = [row for row in versions if is_acceleration(row)]
        by_id = {row.id: row for row in accelerated}
        if len(by_id) != len(accelerated):
            raise _bad()
        self.rows = []
        for event in events:
            value = event.payload
            if (type(value) is not dict or set(value) != KEYS or type(value['sequence']) is not int
                    or value['sequence'] < 1 or type(value['morale_version_id']) is not str):
                raise _bad()
            row = by_id.pop(value['morale_version_id'], None)
            if (row is None or event.account_id != state.account_id or row.account_id != state.account_id
                    or row.uid != state.uid or row.data_hash != state.data_hash or event.event_type != USED
                    or str(uuid.UUID(event.id)) != event.id or str(uuid.UUID(row.id)) != row.id
                    or row.origin != 'INPUTS' or not production.is_joint(row.definition)
                    or type(row.observed_at) is not int or event.occurred_at != row.observed_at
                    or type(event.occurred_at) is not int
                    or not state.created_at <= event.occurred_at <= state.last_observed_at):
                raise _bad()
            command = row.definition['command']
            action = command['manufacture']
            if (set(command) != {'manufacture', 'inventory_delta'} or not same_json_value(command['inventory_delta'], {})
                    or set(action) != {'op', 'slot_id', 'cost'} or type(action['slot_id']) is not str
                    or type(action['cost']) is not int or not 1 <= action['cost'] <= factory.MAX_VALUE):
                raise _bad()
            catalog = production.source(data)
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
            _gate(self.data, current, payload['slot_id'])
            value, progress = _advance(value, progress, event.occurred_at - at, capacity, interval)
            if value < payload['cost']:
                raise _bad()
            value -= payload['cost']
            at = event.occurred_at
            self.references.add(event.id)
            self.position += 1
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


def quote(ctx, slot_id, cost):
    from terralocal.server.domain import building_construction as construction

    source, state, slots, rooms, current = construction._account(ctx)
    catalog = _gate(ctx.data, current, slot_id)
    factory._int(cost, 1)
    if cost % catalog.labor_cost_unit:
        raise DomainError('BUILDING_MANUFACTURE_ACCEL_COST', '无人机消耗不符合当前计量单位', 409)
    value, progress = construction._advance(state.labor_value, state.labor_progress,
        ctx.now - state.last_observed_at, source.capacity([slot.slot_id for slot in slots]), source.labor_recover_time)
    if value < cost:
        raise DomainError('INSUFFICIENT_LABOR', '无人机不足', 409)
    events = ctx.session.scalars(select(m.DomainEvent).where(
        m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type == USED)).all()
    return Quote(state, (state.labor_value, state.labor_progress, state.last_observed_at), ctx.now,
        cost, slot_id, value, progress, len(rooms), len(ctx.rows(m.BuildingSlotClearing)), len(events) + 1)


def commit(ctx, value, version):
    state = value.state
    if (state.account_id != ctx.account_id or ctx.now != value.at
            or (state.labor_value, state.labor_progress, state.last_observed_at) != value.before
            or version.definition['command']['manufacture'] != {
                'op': 'ACCELERATE', 'slot_id': value.slot_id, 'cost': value.cost}):
        raise _bad()
    state.labor_value, state.labor_progress, state.last_observed_at = value.value - value.cost, value.progress, value.at
    payload = _payload(ctx.data, version, value.sequence, value.room_cut, value.clearing_cut)
    ctx.emit(USED, **{key: item for key, item in payload.items() if key != 'value'})
    ctx.session.flush()
