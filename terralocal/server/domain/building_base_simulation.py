"""Joint base-only manufacturing/morale clock, with exact stop and fatigue boundaries.

An explicit enable map distinguishes a paused facility from a runnable queue.
Skill execution, save authorization and natural initialization remain separate.
"""
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain.errors import DomainError


@dataclass(frozen=True)
class Boundary:
    duration: Fraction
    became_tired: tuple[str, ...]
    stopped_rooms: tuple[str, ...]


@dataclass(frozen=True)
class Forecast:
    frame: dict
    queues: dict
    completed: dict
    consumed_reservations: dict
    boundaries: tuple[Boundary, ...]
    policy: str = 'base-only-manufacture-morale-v1'
    skill_effects_included: bool = False


def prepare(rules, source, frame, queues, enabled):
    """Shared validated copy; no input dictionaries are modified."""
    if source.data_hash != rules.data_hash:
        raise DomainError('BUILDING_SIMULATION_SOURCE', '制造与心情必须来自同一导入版本', 503)
    frame = morale.normalise(rules, frame)
    slots = {slot for slot, room in frame['rooms'].items() if room['kind'] == 'MANUFACTURE'}
    if (type(queues) is not dict or set(queues) != slots or type(enabled) is not dict
            or set(enabled) != slots or any(type(value) is not bool for value in enabled.values())):
        raise DomainError('BUILDING_SIMULATION_INPUT', '制造队列及明确启用状态必须完整匹配当前制造房间', 409)
    queues = dict(queues)
    workers = {slot: [ident for ident, worker in frame['workers'].items() if worker['slot_id'] == slot]
               for slot in slots}
    for slot in slots:
        level = frame['rooms'][slot]['level']
        _, _, limit = source.phase(level)
        if limit != rules.capacities['MANUFACTURE'][level - 1]:
            raise DomainError('BUILDING_SIMULATION_CAPACITY', '制造与心情目录的进驻容量不一致', 503)
        if queues[slot] is not None:
            factory.validate(source, queues[slot])

    return frame, queues, workers


def statuses(source, frame, queues, enabled, workers):
    for slot in workers:
        queue = queues[slot]
        capacity, _, _ = source.phase(frame['rooms'][slot]['level'])
        can_run = (enabled[slot] and queue is not None and queue.remaining and workers[slot]
                   and (queue.output + 1) * source.recipe(queue.formula_id).weight <= capacity)
        frame['rooms'][slot]['status'] = 'WORKING' if can_run else 'STOPPED'


def next_boundary(rules, source, frame, queues, workers, remaining):
    rates = morale.base_rates(rules, frame)
    duration = remaining
    for ident, worker in frame['workers'].items():
        room = frame['rooms'].get(worker['slot_id'])
        if (room is not None and room['status'] == 'WORKING'
                and worker['ap'] > rules.tired_threshold and rates[ident] < 0):
            duration = min(duration, (worker['ap'] - rules.tired_threshold) / -rates[ident])
    active = {slot: sum(frame['workers'][ident]['ap'] > rules.tired_threshold for ident in workers[slot])
              for slot in workers}
    running = {slot for slot in workers if frame['rooms'][slot]['status'] == 'WORKING'}
    for slot in running:
        queue = queues[slot]
        recipe = source.recipe(queue.formula_id)
        capacity, speed, _ = source.phase(frame['rooms'][slot]['level'])
        speed += active[slot] * source.worker_speed
        solutions = min(queue.remaining, capacity // recipe.weight - queue.output)
        duration = min(duration, (solutions * recipe.cost_point - queue.progress) / speed)
    return duration, rates, active, running


def advance_morale(rules, frame, duration, rates):
    tired = []
    for ident, worker in frame['workers'].items():
        before = worker['ap']
        upper = rules.characters[worker['char_id']]['maximum_ap']
        worker['ap'] = min(Fraction(upper), max(Fraction(0), before + duration * rates[ident]))
        room = frame['rooms'].get(worker['slot_id'])
        if (room is not None and room['status'] == 'WORKING'
                and before > rules.tired_threshold and worker['ap'] <= rules.tired_threshold):
            tired.append(ident)
    return tired


def advance(rules, source, frame, queues, seconds, *, enabled):
    frame, queues, workers = prepare(rules, source, frame, queues, enabled)
    remaining = factory._fraction(seconds)
    statuses(source, frame, queues, enabled, workers)
    boundaries, completed, consumed = [], Counter(), Counter()
    maximum = len(frame['workers']) + len(workers) + 1
    while remaining:
        duration, rates, active, running = next_boundary(rules, source, frame, queues, workers, remaining)
        if duration <= 0 or len(boundaries) >= maximum:
            raise DomainError('BUILDING_SIMULATION_NO_PROGRESS', '制造与心情联合结算未取得有限时间进展', 503)
        tired = advance_morale(rules, frame, duration, rates)
        for slot in running:
            output = factory.advance(source, queues[slot], frame['rooms'][slot]['level'],
                [factory.Interval(duration, len(workers[slot]), active[slot])])
            queues[slot] = output.queue
            completed[slot] += output.completed
            consumed.update(output.consumed_reservation)
        statuses(source, frame, queues, enabled, workers)
        stopped = running - {slot for slot in workers if frame['rooms'][slot]['status'] == 'WORKING'}
        boundaries.append(Boundary(duration, tuple(sorted(tired, key=int)), tuple(sorted(stopped))))
        remaining -= duration
    return Forecast(morale.normalise(rules, frame), queues,
        {slot: count for slot, count in sorted(completed.items()) if count}, dict(consumed), tuple(boundaries))
