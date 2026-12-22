"""Matched manufacture DTOs/routes and explicitly documented base-only wire policy."""
import math
from fractions import Fraction
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, StrictInt, model_validator

from terralocal.server.domain import building_base_simulation as simulation
from terralocal.server.domain import building_manufacture as manufacture
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_morale_math as maths
from terralocal.server.domain import building_production_state as production

WIRE_POLICY = {'scope': 'explicit-base-only-joint-manufacture', 'stop': 0, 'run': 1,
    'process_point': 'work-points-towards-next-solution', 'save_time': 'nonnegative-floor-derived-saving',
    'complete_work_time': 'ceil-next-automatic-facility-stop', 'supplement_response': 'acknowledge-request-flag',
    'change_response': 'successful-plan-application', 'native_consumption_verified': False,
    'drone_cost_boundary': 'exact-positive-cost-reject-excess-or-insufficient',
    'drone_work': 'base-speed-only-no-wall-time-or-AP',
    'drone_alias': 'indexed-slotId-or-public-reference-roomSlotId-reject-both'}
Slot = Annotated[str, Field(strict=True, min_length=1, max_length=32)]


class ChangeManufacture(BaseModel):
    model_config = ConfigDict(extra='forbid')
    roomSlotId: Slot
    targetFormulaId: str = Field(strict=True, min_length=0, max_length=128)
    solutionCount: StrictInt = Field(ge=0)


class SettleManufacture(BaseModel):
    model_config = ConfigDict(extra='forbid')
    roomSlotIdList: list[Slot] = Field(min_length=1)
    supplement: StrictInt = Field(ge=0, le=1)


class AccelerateManufacture(BaseModel):
    model_config = ConfigDict(extra='forbid')
    slotId: Slot = Field(validation_alias=AliasChoices('slotId', 'roomSlotId'))
    cost: StrictInt = Field(ge=1, le=2_147_483_647)

    @model_validator(mode='before')
    @classmethod
    def one_slot_name(cls, value):
        if type(value) is dict and 'slotId' in value and 'roomSlotId' in value:
            raise ValueError('无人机加速只能提交一种房间字段')
        return value


def _deadlines(data, frame, queues, enabled, trading_state=None):
    if production.is_skilled(trading_state):
        from terralocal.server.domain.building_skill_state import deadlines

        return deadlines(data, frame, trading_state)
    source = production.source(data)
    running = [slot for slot in queues if frame['rooms'][slot]['status'] == 'WORKING']
    if not running:
        return {}
    upper = Fraction(0)
    for slot in running:
        queue = queues[slot]
        recipe = source.recipe(queue.formula_id)
        capacity, speed, _ = source.phase(frame['rooms'][slot]['level'])
        count = min(queue.remaining, capacity // recipe.weight - queue.output)
        upper = max(upper, (count * recipe.cost_point - queue.progress) / speed)
    if production.is_trading(trading_state):
        from terralocal.server.domain import building_trade_simulation as joint
        from terralocal.server.domain import building_trading_state as trading

        _, stations, trading_enabled = trading.unpack(data, trading_state)
        projected = joint.advance(data.building_morale_rules, source, trading.source(data), frame,
            queues, stations, upper, enabled=enabled, trading_enabled=trading_enabled)
    else:
        projected = simulation.advance(data.building_morale_rules, source, frame, queues, upper, enabled=enabled)
    deadlines, elapsed = {}, Fraction(0)
    for boundary in projected.boundaries:
        elapsed += boundary.duration
        for slot in boundary.stopped_rooms:
            if slot in running:
                deadlines[slot] = math.ceil(elapsed)
    return deadlines


def snapshot(ctx):
    last, root = morale.history(ctx)
    if last is None or not production.is_joint(last.definition):
        return None
    point, frame = cursor.read(ctx, last, root)
    at = max(ctx.now, point.observed_at)
    projected = cursor.project(ctx.data, last, frame, at - point.observed_at, point.production)
    frame = projected.frame
    queues, enabled = production.unpack(ctx.data, projected.production)
    source, rules = production.source(ctx.data), ctx.data.building_morale_rules
    deadlines = _deadlines(ctx.data, frame, queues, enabled, projected.production)
    skill_bonuses = None
    if production.is_skilled(projected.production):
        from terralocal.server.domain.building_skill_state import bonuses

        skill_bonuses = bonuses(ctx.data, frame, projected.production)
    result = {}
    for slot, queue in sorted(queues.items()):
        room = frame['rooms'][slot]
        capacity, _, _ = source.phase(room['level'])
        skill_speed = skill_bonuses.rooms[slot].manufacture_speed if skill_bonuses else 0
        skill_capacity = skill_bonuses.rooms[slot].manufacture_capacity if skill_bonuses else 0
        capacity += skill_capacity
        workers = [ident for ident, worker in frame['workers'].items() if worker['slot_id'] == slot]
        active = sum(frame['workers'][ident]['ap'] > rules.tired_threshold for ident in workers)
        running = room['status'] == 'WORKING'
        ap_cost = maths.wire_rate_compat(projected.rates[workers[0]]) if running and workers else 0
        base = -(rules.display_factor // 3600) if running else 0
        result[slot] = {'buff': {'speed': float(active * source.worker_speed + skill_speed), 'capacity': skill_capacity},
            'state': WIRE_POLICY['run'] if running else WIRE_POLICY['stop'],
            'formulaId': queue.formula_id if queue is not None else '',
            'remainSolutionCnt': queue.remaining if queue is not None else 0,
            'outputSolutionCnt': queue.output if queue is not None else 0,
            'lastUpdateTime': at, 'processPoint': float(queue.progress) if queue is not None else 0.0,
            'saveTime': max(0, math.floor(queue.saved_time)) if queue is not None else 0,
            'completeWorkTime': at + deadlines[slot] if slot in deadlines else -1,
            'capacity': capacity, 'apCost': ap_cost, 'display': {'baseBuff': base, 'buff': ap_cost - base},
            'presetQueue': []}
    return result


def router(runtime):
    api = APIRouter()
    source = getattr(runtime, 'building_manufacture_catalog', None)
    count_limit = source.input_capacity if source else 99
    room_limit = runtime.data.building_morale_rules.room_limits['MANUFACTURE'] if source else 5

    class BoundedChange(ChangeManufacture):
        solutionCount: StrictInt = Field(ge=0, le=count_limit)

    class BoundedSettle(SettleManufacture):
        roomSlotIdList: list[Slot] = Field(min_length=1, max_length=room_limit)

    def mutate(request, operation, payload, action):
        from terralocal.server.main import credentials

        key = request.headers.get('idempotency-key') or request.headers.get('seqnum', '')
        return runtime.mutate(*credentials(request), key, operation, payload, action, account_scoped=True)

    @api.post('/building/changeManufactureSolution')
    def change(payload: BoundedChange, request: Request):
        def action(ctx):
            if not payload.targetFormulaId:
                if payload.solutionCount:
                    from terralocal.server.domain.errors import DomainError

                    raise DomainError('BUILDING_MANUFACTURE_PLAN_INVALID', '清空配方时制造份数必须为零', 409)
                manufacture.cancel(ctx, payload.roomSlotId)
            else:
                manufacture.plan(ctx, payload.roomSlotId, payload.targetFormulaId, payload.solutionCount)
            return {'change': True}

        return mutate(request, 'manufacture-plan', payload.model_dump(), action)

    @api.post('/building/settleManufacture')
    def settle(payload: BoundedSettle, request: Request):
        def action(ctx):
            manufacture.collect(ctx, payload.roomSlotIdList, auto_replenish=bool(payload.supplement))
            return {'supplement': payload.supplement}

        return mutate(request, 'manufacture-collect', payload.model_dump(), action)

    @api.post('/building/accelerateSolution')
    def accelerate(payload: AccelerateManufacture, request: Request):
        return mutate(request, 'manufacture-accelerate', payload.model_dump(),
            lambda ctx: manufacture.accelerate(ctx, payload.slotId, payload.cost))

    return api
