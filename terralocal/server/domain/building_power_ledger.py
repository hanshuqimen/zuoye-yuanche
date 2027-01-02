"""v5 charging sources and the existing construction/acceleration wallet.

The immutable AP trajectories carry exact charging phase. NativeBuildingAccount
remains the shared wallet projection; no second spendable balance is created.
"""
import copy
from bisect import bisect_right
from dataclasses import dataclass
from fractions import Fraction
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain import building_power_math as charging
from terralocal.server.domain import building_power_state as power
from terralocal.server.domain import building_production_state as production
from terralocal.server.domain import building_skill_state as skills
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m


def powered(row):
    return type(row.definition) is dict and production.is_power(row.definition.get('production'))


class Flow:
    """Read-only, validated charging integrals at the existing ledger cuts."""
    def __init__(self, data, state, rooms, staff, diy, versions, get):
        from terralocal.server.domain import building_morale as morale

        self.data, self.state, self.get = data, state, get
        self.ordered = sorted(versions, key=lambda row: row.sequence)
        active = [row for row in self.ordered if powered(row)]
        if not active:
            raise power.bad()
        self.rules = power.source(data)
        self.root_frame, self.morale_references = morale.validate(data, state, rooms, staff, diy, self.ordered, get)
        self.adoption = active[0]
        if set(self.adoption.definition['command']) != {'power'}:
            raise power.bad()
        self.initial = self.adoption.definition['production']['power_context']
        self.initial_battery = power.unpack(data, self.initial)
        self.adopted = False
        by_time = {row.observed_at: row for row in active}
        self.points = sorted(by_time)
        self.rows = [by_time[at] for at in self.points]
        self.cache = {}

    def checkpoint(self, value, progress, at, capacity, room_cut, clearing_cut, debit_cut):
        if self.adopted:
            return
        cuts = (room_cut, clearing_cut, debit_cut)
        expected = tuple(self.initial[key] for key in ('room_cut', 'clearing_cut', 'debit_cut'))
        if at == self.adoption.observed_at and cuts == expected:
            if charging.Battery(value, Fraction(progress), capacity) != self.initial_battery:
                raise power.bad()
            self.adopted = True
        elif at > self.adoption.observed_at:
            raise power.bad()

    def _total(self, row, at):
        from terralocal.server.domain import building_morale as morale

        key = row.id, at
        if key not in self.cache:
            if at < row.observed_at:
                raise power.bad()
            value = row.definition['production']
            initial = power.unpack(self.data, value['power_context'])
            frame = morale._unpack(self.data.building_morale_rules, row.definition['frame'])
            result = skills.details(self.data, frame, value, at - row.observed_at)
            self.cache[key] = (result.labor.generated * self.rules.recovery_seconds
                               + result.labor.battery.progress - initial.progress)
        return self.cache[key]

    def work(self, start, end):
        total = Fraction(0)
        while start < end:
            index = bisect_right(self.points, start) - 1
            if index < 0:
                raise power.bad()
            stop = min(end, self.points[index + 1] if index + 1 < len(self.points) else end)
            row = self.rows[index]
            total += self._total(row, stop) - self._total(row, start)
            start = stop
        return total

    def advance(self, value, progress, start, end, capacity, room_cut, clearing_cut, debit_cut):
        from terralocal.server.domain.building_construction import _advance

        if type(start) is not int or type(end) is not int or end < start:
            raise power.bad()
        self.checkpoint(value, progress, start, capacity, room_cut, clearing_cut, debit_cut)
        if not self.adopted:
            stop = min(end, self.adoption.observed_at)
            value, progress = _advance(value, progress, stop - start, capacity, self.rules.recovery_seconds)
            start = stop
            self.checkpoint(value, progress, stop, capacity, room_cut, clearing_cut, debit_cut)
            if end == stop:
                return value, progress
            if not self.adopted:
                raise power.bad()
        result = charging.apply_work(self.rules, charging.Battery(value, Fraction(progress), capacity), self.work(start, end))
        return result.battery.value, result.battery.progress

    def finish(self, value, progress, capacity, room_cut, clearing_cut, debit_cut):
        from terralocal.server.domain import building_morale_cursor as cursor

        if not self.adopted:
            raise power.bad()
        observed = self.get(m.BuildingMoraleCursor, self.state.account_id)
        if observed is None or observed.observed_at != self.state.last_observed_at or not production.is_power(observed.production):
            raise power.bad()
        self.cursor_frame = cursor.validate(self.data, self.state, self.ordered[-1], observed, self.root_frame)
        self.cursor_row = observed
        context = observed.production['power_context']
        if (tuple(context[key] for key in ('room_cut', 'clearing_cut', 'debit_cut')) != (room_cut, clearing_cut, debit_cut)
                or power.unpack(self.data, context) != charging.Battery(value, Fraction(progress), capacity)):
            raise power.bad()


def sync_wallet(ctx, row):
    if not production.is_power(row.production):
        return
    state = ctx.session.get(m.NativeBuildingAccount, ctx.account_id)
    if state is None or row.observed_at < state.last_observed_at:
        raise power.bad()
    battery = power.unpack(ctx.data, row.production['power_context'])
    state.labor_value, state.labor_progress = battery.value, battery.progress.numerator // battery.progress.denominator
    state.last_observed_at = row.observed_at


def current(ctx, *, observe=False):
    from terralocal.server.domain import building_morale as morale
    from terralocal.server.domain import building_morale_cursor as cursor

    observed = ctx.session.get(m.BuildingMoraleCursor, ctx.account_id)
    if observed is None or not production.is_power(observed.production):
        return None
    if observe:
        morale.reconcile(ctx)
    last, root = morale.history(ctx)
    point, frame = cursor.read(ctx, last, root)
    if observe and ctx.now < point.observed_at:
        raise DomainError('BUILDING_CLOCK_REWOUND', '服务器时间早于已观察的无人机充能', 409)
    at = max(ctx.now, point.observed_at)
    result = cursor.project(ctx.data, last, frame, at - point.observed_at, point.production)
    return SimpleNamespace(battery=power.unpack(ctx.data, result.production['power_context']),
                           production=result.production, frame=result.frame, at=at)


@dataclass(frozen=True)
class Prepared:
    version: object
    frame: dict
    production: dict


def prepare_change(ctx):
    from terralocal.server.domain import building_manufacture as manufacture
    from terralocal.server.domain import building_morale as morale

    observed = ctx.session.get(m.BuildingMoraleCursor, ctx.account_id)
    if observed is None or not production.is_power(observed.production):
        return None
    last, point, frame = manufacture._point(ctx)
    last = morale._freeze_observation(ctx, last, point, frame)
    return Prepared(last, copy.deepcopy(frame), copy.deepcopy(point.production))


def finish_change(ctx, prepared, kind, source_id):
    from terralocal.server.domain import building_morale as morale
    from terralocal.server.domain.building_training_assist import current_binding

    if prepared is None:
        return
    rooms = sorted(ctx.rows(m.BuildingRoomVersion), key=lambda row: row.sequence)
    staff = sorted(ctx.rows(m.BuildingStaffVersion), key=lambda row: row.sequence)
    diy = sorted(ctx.rows(m.BuildingDiyVersion), key=lambda row: row.sequence)
    latest = {row.slot_id: row for row in rooms}
    trainee = ctx.session.get(m.NativeTrainingRoom, ctx.account_id)
    bindings = {'room_cut': len(rooms), 'staff_cut': len(staff), 'diy_cut': len(diy),
        'training': current_binding(trainee, ctx.rows(m.TrainingAssistVersion))}
    old = prepared.version.definition
    statuses = {slot: prepared.frame['rooms'][slot]['status'] if slot in prepared.frame['rooms']
        and prepared.frame['rooms'][slot]['kind'] == row.room_id else morale._inactive(row.room_id)
        for slot, row in latest.items() if row.room_id not in morale.NON_STAFF_ROOMS}
    frame = morale._frame(ctx.data.building_morale_rules, rooms, staff, diy, bindings, statuses, old['members'],
                          {ident: worker['ap'] for ident, worker in prepared.frame['workers'].items()})
    action = {'op': kind, 'source_id': source_id}
    result = skills.labor_action(ctx.data, frame, prepared.production, action,
                                get=ctx.session.get, account_id=ctx.account_id, at=ctx.now)
    definition = morale._definition(bindings, result.frame, old['members'], old['reason'], {'labor': action},
                                     data=ctx.data, production=result.production)
    morale._append(ctx, prepared.version, 'INPUTS', definition)


def adopt(ctx, *, reason):
    from terralocal.server.domain import building_construction as construction
    from terralocal.server.domain import building_manufacture as manufacture
    from terralocal.server.domain import building_manufacture_labor as labor
    from terralocal.server.domain import building_morale as morale
    from terralocal.server.persistence.migrations import BUILDING_POWER_REVISION, revision_at_least

    stamp = ctx.session.connection().exec_driver_sql('SELECT version_num FROM alembic_version').scalar_one()
    if not revision_at_least(stamp, BUILDING_POWER_REVISION):
        raise DomainError('BUILDING_POWER_SCHEMA_REQUIRED', '充能联合轨迹需要先完成数据库迁移', 503)
    last, point, frame = manufacture._point(ctx)
    if production.is_power(point.production):
        raise DomainError('BUILDING_POWER_ALREADY_ADOPTED', '充能轨迹不能重复采用或重置余额', 409)
    construction.reconcile(ctx)
    source, state, slots, rooms, _ = construction._account(ctx)
    debit_cut = len(ctx.session.scalars(select(m.DomainEvent).where(
        m.DomainEvent.account_id == ctx.account_id, m.DomainEvent.event_type.in_(labor.EVENTS))).all())
    context = power.pack(ctx.data, charging.Battery(state.labor_value, Fraction(state.labor_progress),
        source.capacity([slot.slot_id for slot in slots])), room_cut=len(rooms),
        clearing_cut=len(ctx.rows(m.BuildingSlotClearing)), debit_cut=debit_cut)
    action = {'op': 'ADOPT', 'reason': reason, 'context': context}
    result = skills.adopt_power(ctx.data, frame, point.production, last.definition['members'], action)
    last = morale._freeze_observation(ctx, last, point, frame)
    definition = morale._definition(last.definition['bindings'], result.frame, last.definition['members'],
        last.definition['reason'], {'power': action}, data=ctx.data, production=result.production)
    morale._append(ctx, last, 'INPUTS', definition)
    morale.history(ctx)
    return {}


def inspect(ctx):
    point = current(ctx)
    if point is None:
        return {'adopted': False, 'catalog': power.source(ctx.data).definition(), 'nativeAcceptanceVerified': False}
    details = skills.details(ctx.data, point.frame, point.production, 0)
    return {'adopted': True, 'catalog': power.source(ctx.data).definition(), 'policy': dict(skills.POWER_POLICY),
        'projectedAt': point.at, 'powerContext': copy.deepcopy(point.production['power_context']),
        'speed': {'numerator': details.labor.speed.numerator, 'denominator': details.labor.speed.denominator},
        'nativeAcceptanceVerified': False}
