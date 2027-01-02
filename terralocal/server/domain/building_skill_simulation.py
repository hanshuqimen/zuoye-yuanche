"""Exact fixed-skill joint production/AP clock with explicitly bound consumers.

Only effects with actual consumers are admitted. Positive control AP requires
the separately bound R6 regime; other positive work rates remain unverified.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction

from terralocal.server.domain import building_base_simulation as base
from terralocal.server.domain import building_control_recovery as control_recovery
from terralocal.server.domain import building_dorm_single_clock as dorm
from terralocal.server.domain import building_hire_math as hire
from terralocal.server.domain import building_manufacture_math as factory
from terralocal.server.domain import building_meeting_math as meeting
from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain import building_power_math as power
from terralocal.server.domain import building_skill_effects as effects
from terralocal.server.domain import building_trade_simulation as joint
from terralocal.server.domain import building_trading_choices as choices
from terralocal.server.domain import building_trading_math as trade
from terralocal.server.domain import building_training_clock as training
from terralocal.server.domain import building_worldly_clock as worldly
from terralocal.server.domain.building_dorm_single_clock import Board as DormBoard
from terralocal.server.domain.building_training_clock import Station as TrainingStation
from terralocal.server.domain.errors import DomainError

POLICY = 'fixed-skills-manufacture-trading-ap-clock-v1'
POWER_POLICY = 'fixed-skills-manufacture-trading-power-ap-clock-v1'
HIRE_POLICY = 'fixed-skills-manufacture-trading-office-ap-clock-v1'
HIRE_POWER_POLICY = 'fixed-skills-manufacture-trading-power-office-ap-clock-v1'


@dataclass(frozen=True)
class Forecast:
    frame: dict
    rates: dict
    queues: dict
    trading: dict
    completed: dict
    consumed_reservations: dict
    orders_completed: dict
    boundaries: tuple[joint.Boundary, ...]
    effects: effects.Effects
    policy: str = POLICY
    skill_effects_included: bool = True
    labor: power.Projection | None = None
    hire_pools: dict | None = None
    contacts_completed: dict | None = None
    hire_rates: dict | None = None
    contact_deadlines: dict | None = None
    meeting_pools: dict | None = None
    clues_completed: dict | None = None
    meeting_rates: dict | None = None
    clue_deadlines: dict | None = None
    training: TrainingStation | None = None
    training_completed_after: Fraction | None = None
    training_terms: object | None = None
    dorm: DormBoard | None = None


def _scope(data, frame, qualifications, queues, *, power_enabled=False, hire_enabled=False, meeting_enabled=False,
           workshop_enabled=False, workshop_selection_enabled=False, workshop_family_enabled=False,
           workshop_environment_enabled=False, workshop_outcome_enabled=False, workshop_original_cost_enabled=False,
           workshop_r6_enabled=False, workshop_bonus_enabled=False, training_enabled=False, training_carry_enabled=False,
           training_groups_enabled=False, worldly_enabled=False, training_worldly_enabled=False, control_training_enabled=False, control_groups_enabled=False, control_trade_enabled=False, dorm_state=None, control_lda_enabled=False, control_support_enabled=False):
    formulas = {slot: queue.formula_id for slot, queue in queues.items() if queue is not None}
    result = effects.compose(data, frame, qualifications, formulas, workshop_enabled=workshop_enabled,
        workshop_selection_enabled=workshop_selection_enabled, workshop_family_enabled=workshop_family_enabled,
        workshop_environment_enabled=workshop_environment_enabled, workshop_outcome_enabled=workshop_outcome_enabled,
        workshop_original_cost_enabled=workshop_original_cost_enabled, workshop_r6_enabled=workshop_r6_enabled,
        workshop_bonus_enabled=workshop_bonus_enabled, training_enabled=training_enabled,
        training_carry_enabled=training_carry_enabled, training_groups_enabled=training_groups_enabled,
        worldly_enabled=worldly_enabled, training_worldly_enabled=training_worldly_enabled,
        control_training_enabled=control_training_enabled, control_groups_enabled=control_groups_enabled, control_trade_enabled=control_trade_enabled, dorm_single_enabled=dorm_state is not None, control_lda_enabled=control_lda_enabled, control_support_enabled=control_support_enabled)
    if dorm_state is not None:
        extra, _ = dorm.quote(data, frame, qualifications, dorm_state)
        for ident, amount in extra.items():
            result.ap_rate_delta[ident] += amount
    if any((room.drone_speed and not power_enabled) or (room.hire_speed and not hire_enabled)
           or (room.meeting_speed and not meeting_enabled) or (room.training_speed and not training_enabled)
           for room in result.rooms.values()):
        raise DomainError('BUILDING_SKILL_CONSUMER_UNAVAILABLE', '发电、人力或线索技能尚缺对应结算来源，不能忽略其效果', 501)
    return result


def _rates(rules, frame, bonuses, *, positive_control=False, training_enabled=False):
    result = morale.base_rates(rules, frame, training_enabled=training_enabled)
    for ident, delta in bonuses.ap_rate_delta.items():
        result[ident] += delta
        room = frame['rooms'].get(frame['workers'][ident]['slot_id'])
        if (room is not None and room['status'] == 'WORKING' and result[ident] > 0
                and not (positive_control and room['kind'] == 'CONTROL')):
            raise DomainError('BUILDING_SKILL_POSITIVE_WORK_AP_UNVERIFIED', '工作区恢复与涣散重新激活的规则尚未绑定', 501)
    return result


def advance(data, frame, queues, stations, seconds, qualifications, *, enabled, trading_enabled, labor=None,
            hire_pools=None, hire_enabled=None, meeting_pools=None, meeting_enabled=None, meeting_sources=None,
            workshop_enabled=False, workshop_selection_enabled=False, workshop_family_enabled=False,
            workshop_environment_enabled=False, workshop_outcome_enabled=False, workshop_original_cost_enabled=False,
            workshop_r6_enabled=False, workshop_bonus_enabled=False, training_station=None, worldly_enabled=False,
            control_training_enabled=False, control_groups_enabled=False, control_trade_enabled=False, dorm_state=None, control_lda_enabled=False, control_support_enabled=False):
    rules, manufacture, trading = data.building_morale_rules, data.building_manufacture_catalog, data.building_trading_catalog
    if training_station is not None and training_station.worldly and not worldly_enabled:
        raise DomainError('BUILDING_TRAINING_WORLDLY_GLOBAL_REQUIRED', '烟火训练必须绑定全局心情及恢复消费者', 501)
    if trading.data_hash != rules.data_hash:
        raise DomainError('BUILDING_SKILL_CLOCK_SOURCE', '技能联合计时需要一致的数据版本', 503)
    frame, queues, factory_workers = base.prepare(rules, manufacture, frame, queues, enabled)
    if dorm_state is not None:
        dorm_state = dorm.validate(data, frame, qualifications, dorm_state)
    if training_station is not None:
        training_station = training.validate(data, frame, qualifications, training_station)
    slots = {slot for slot, room in frame['rooms'].items() if room['kind'] == 'TRADING'}
    if (type(stations) is not dict or set(stations) != slots or type(trading_enabled) is not dict
            or set(trading_enabled) != slots or any(type(flag) is not bool for flag in trading_enabled.values())):
        raise joint._bad()
    stations = dict(stations)
    trade_workers = {slot: [ident for ident, worker in frame['workers'].items() if worker['slot_id'] == slot] for slot in slots}
    for slot in slots:
        level = frame['rooms'][slot]['level']
        if trading.phase(level)[3] != rules.capacities['TRADING'][level - 1]:
            raise joint._bad()
        if stations[slot] is not None:
            joint.validate_station(trading, stations[slot])
    remaining = factory._fraction(seconds)
    power_rules = getattr(data, 'building_power_rules', None) if labor is not None else None
    if labor is not None:
        if power_rules is None:
            raise DomainError('BUILDING_POWER_SOURCE', '充能消费者缺少匹配数据，不能按默认速度替代', 503)
        labor = power.validate(power_rules, labor)
    hire_rules = getattr(data, 'building_hire_rules', None) if hire_pools is not None else None
    if hire_pools is None:
        if hire_enabled is not None:
            raise DomainError('BUILDING_HIRE_INPUT', '办公室启用状态缺少明确联络池', 409)
        hire_workers = {}
    else:
        if hire_rules is None:
            raise DomainError('BUILDING_HIRE_SOURCE', '联络消费者缺少匹配的办公室规则', 503)
        if hire_rules.data_hash != rules.data_hash:
            raise DomainError('BUILDING_HIRE_SOURCE', '联络与心情计时必须使用同一版本来源', 503)
        hire_slots = {slot for slot, room in frame['rooms'].items() if room['kind'] == 'HIRE'}
        if (type(hire_pools) is not dict or set(hire_pools) != hire_slots or type(hire_enabled) is not dict
                or set(hire_enabled) != hire_slots or any(type(flag) is not bool for flag in hire_enabled.values())):
            raise DomainError('BUILDING_HIRE_INPUT', '联络池和启用状态需要匹配全部办公室', 409)
        hire_pools = {slot: hire.validate(hire_rules, frame['rooms'][slot]['level'], pool) if pool is not None else None
                      for slot, pool in hire_pools.items()}
        hire_workers = {slot: [ident for ident, worker in frame['workers'].items() if worker['slot_id'] == slot]
                        for slot in hire_slots}
    meeting_rules = getattr(data, 'building_meeting_rules', None) if meeting_pools is not None else None
    if meeting_pools is None:
        if meeting_enabled is not None or meeting_sources is not None:
            raise meeting.bad()
        meeting_workers = {}
    else:
        if meeting_rules is None or meeting_rules.data_hash != rules.data_hash:
            raise DomainError('BUILDING_MEETING_CLOCK_SOURCE', '采集消费者缺少同版本会客室规则', 503)
        meeting_slots = {slot for slot, room in frame['rooms'].items() if room['kind'] == 'MEETING'}
        if (type(meeting_pools) is not dict or set(meeting_pools) != meeting_slots
                or type(meeting_enabled) is not dict or set(meeting_enabled) != meeting_slots
                or any(type(flag) is not bool for flag in meeting_enabled.values())
                or type(meeting_sources) is not dict or set(meeting_sources) != meeting_slots):
            raise meeting.bad()
        meeting_pools = dict(meeting_pools)
        meeting_sources = dict(meeting_sources)
        for slot in meeting_slots:
            meeting_rules.phase(frame['rooms'][slot]['level'])
            if meeting_pools[slot] is None:
                if meeting_enabled[slot] or meeting_sources[slot] is not None:
                    raise meeting.bad()
            else:
                meeting_pools[slot] = meeting.validate(meeting_rules, meeting_pools[slot])
                meeting_sources[slot] = meeting.rate_source(frame, slot, meeting_sources[slot])
        meeting_workers = {slot: [ident for ident, worker in frame['workers'].items() if worker['slot_id'] == slot]
            for slot in meeting_slots}
    generated = stored = overflow = 0

    def scope(current):
        return _scope(data, current, qualifications, queues, power_enabled=power_rules is not None,
                      hire_enabled=hire_rules is not None, meeting_enabled=meeting_rules is not None,
                      workshop_enabled=workshop_enabled, workshop_selection_enabled=workshop_selection_enabled,
                      workshop_family_enabled=workshop_family_enabled, workshop_environment_enabled=workshop_environment_enabled,
                      workshop_outcome_enabled=workshop_outcome_enabled, workshop_original_cost_enabled=workshop_original_cost_enabled,
                      workshop_r6_enabled=workshop_r6_enabled, workshop_bonus_enabled=workshop_bonus_enabled,
                      training_enabled=training_station is not None,
                      training_carry_enabled=training_station is not None and training_station.carry is not None,
                      training_groups_enabled=training_station is not None and training_station.groups,
                      worldly_enabled=worldly_enabled,
                      training_worldly_enabled=training_station is not None and training_station.worldly,
                      control_training_enabled=control_training_enabled, control_groups_enabled=control_groups_enabled, control_trade_enabled=control_trade_enabled, dorm_state=dorm_state, control_lda_enabled=control_lda_enabled, control_support_enabled=control_support_enabled)

    def interval_scope():
        if worldly_enabled:
            return worldly.view(data, frame, scope, training_enabled=training_station is not None)
        return (control_recovery.view(rules, frame, scope, training_enabled=training_station is not None)
            if workshop_r6_enabled or control_groups_enabled or control_lda_enabled or control_support_enabled else (frame, scope(frame)))

    def training_quote():
        if training_station is None:
            return None
        quote = training.terms(data, calculation_frame if training_station.worldly else frame, qualifications, training_station)
        return (replace(quote, skill_speed=quote.skill_speed + bonuses.rooms[training_station.slot_id].training_speed)
            if quote is not None else None)

    def normalize():
        nonlocal dorm_state
        if training_station is not None:
            training.normalize(frame, training_station)
        if dorm_state is not None:
            dorm_state = dorm.normalize(data, frame, qualifications, dorm_state)
        # Capacity skills depend on stationing/AP, not on the stale queue status.
        calculation = interval_scope()
        _, bonuses = calculation
        prior_statuses = {slot: room['status'] for slot, room in frame['rooms'].items()}
        for slot in factory_workers:
            queue = queues[slot]
            capacity = factory._int(manufacture.phase(frame['rooms'][slot]['level'])[0]
                + bonuses.rooms[slot].manufacture_capacity, 1)
            running = (enabled[slot] and queue is not None and queue.remaining and factory_workers[slot]
                and (queue.output + 1) * manufacture.recipe(queue.formula_id).weight <= capacity)
            frame['rooms'][slot]['status'] = 'WORKING' if running else 'STOPPED'
            active = sum(frame['workers'][ident]['ap'] > rules.tired_threshold for ident in factory_workers[slot])
            if running and manufacture.phase(frame['rooms'][slot]['level'])[1] + active * manufacture.worker_speed + bonuses.rooms[slot].manufacture_speed < 0:
                raise DomainError('BUILDING_MANUFACTURE_RATE_UNVERIFIED', '技能组合产生负生产速度，不能倒退结算', 501)
        for slot in slots:
            capacity = trade._capacity(trading, frame['rooms'][slot]['level'], bonuses.rooms[slot].trading_limit)[0]
            running = (trading_enabled[slot] and stations[slot] is not None and trade_workers[slot]
                and len(stations[slot].queue.stock) < capacity)
            frame['rooms'][slot]['status'] = 'WORKING' if running else 'STOPPED'
        for slot, workers in hire_workers.items():
            pool = hire_pools[slot]
            capacity = hire_rules.phase(frame['rooms'][slot]['level'])[1]
            running = hire_enabled[slot] and pool is not None and pool.count < capacity and workers
            frame['rooms'][slot]['status'] = 'WORKING' if running else 'STOPPED'
        for slot, workers in meeting_workers.items():
            pool, declared = meeting_pools[slot], meeting_sources[slot]
            eligible = workers and (declared is not None and (declared['allow_tired']
                or any(frame['workers'][ident]['ap'] > rules.tired_threshold for ident in workers)))
            running = meeting_enabled[slot] and pool is not None and not pool.ready and eligible
            frame['rooms'][slot]['status'] = 'WORKING' if running else 'STOPPED'
        # Only room activity changes in the loops above. Reuse this call's
        # complete right-limit view when its inputs stayed the same; a changed
        # activity must re-evaluate AP, Worldly bands and all complete effects.
        if all(room['status'] == prior_statuses[slot] for slot, room in frame['rooms'].items()):
            return calculation
        return interval_scope()

    def move_trade(slot, duration, active, bonuses):
        station = stations[slot]
        room = bonuses.rooms[slot]
        result = trade.advance(trading, station.queue, frame['rooms'][slot]['level'],
            [trade.Interval(duration, len(trade_workers[slot]), active, True, room.trading_speed, room.trading_limit)],
            draws=choices.peek(station.choices, 1), defer_endpoint_start=True)
        stations[slot] = joint.Station(result.queue, choices.consume(station.choices, result.draws_used))
        return result

    def begin_ready(bonuses):
        for slot in sorted(slots):
            if frame['rooms'][slot]['status'] == 'WORKING' and stations[slot].queue.pending is None:
                active = sum(frame['workers'][ident]['ap'] > rules.tired_threshold for ident in trade_workers[slot])
                move_trade(slot, Fraction(0), active, bonuses)

    calculation_frame, bonuses = normalize()
    if power_rules is not None:
        power.speed(power_rules, rules, frame, bonuses)
    begin_ready(bonuses)
    boundaries, completed, consumed, orders = [], Counter(), Counter(), defaultdict(list)
    contacts_completed = Counter()
    training_completed_after = None
    clues_completed, clue_deadlines = Counter(), {}
    contact_deadlines, elapsed = {}, Fraction(0)
    # Legacy fixed work rates remain nonpositive. Explicit R6 control recovery
    # adds a small finite active-set budget; no numerical time step is used.
    maximum = 1 + len(frame['workers']) + len(factory_workers) + len(hire_workers) + len(meeting_workers)
    if dorm_state is not None:
        maximum += sum(ident is not None for _, lane in dorm_state.lanes for ident in lane.positions)
    if training_station is not None:
        maximum += 2  # Assistant zero-AP and training completion are independent exact boundaries.
    if workshop_r6_enabled or worldly_enabled or control_groups_enabled or control_lda_enabled or control_support_enabled:
        count = sum(room['kind'] == 'CONTROL' for worker in frame['workers'].values()
            if (room := frame['rooms'].get(worker['slot_id'])) is not None)
        regimes = (count + 1) * (1 << count)
        maximum += regimes * (1 + count * len(worldly.thresholds(data.building_worldly_catalog)) if worldly_enabled else 1)
    external_trade_capacity = {}
    if control_trade_enabled:
        from terralocal.server.domain.building_control_trade_state import source as trade_source

        external_trade_capacity = trade_source(data).capacity_bounds(frame, qualifications)
    for slot in slots:
        source = data.building_skill_effects_catalog
        positive = sum(int(effect.amount) for ident in trade_workers[slot]
            for buff in source.staff.active_buffs(frame['workers'][ident]['char_id'], **qualifications[ident], room_id='TRADING')
            for effect in source.supported.get(buff['buffId'], ()) if effect.metric == 'trading_limit' and effect.amount > 0)
        positive += external_trade_capacity.get(slot, 0)
        maximum += max(0, trading.phase(frame['rooms'][slot]['level'])[0] + positive
            - (len(stations[slot].queue.stock) if stations[slot] is not None else 0))
    while remaining:
        rates = _rates(rules, calculation_frame, bonuses, positive_control=workshop_r6_enabled or worldly_enabled or control_groups_enabled or control_lda_enabled or control_support_enabled,
            training_enabled=training_station is not None)
        training_terms = training_quote()
        training_running = training.running(training_station)
        if training_station is not None:
            rates = training.rates(data, training_station, training_terms, rates)
        if dorm_state is not None and any(rate < 0 and frame['rooms'].get(frame['workers'][ident]['slot_id'], {}).get('kind') == 'DORMITORY'
                for ident, rate in rates.items()):
            raise DomainError('BUILDING_DORM_SINGLE_NEGATIVE_AP_UNVERIFIED', '单人宿舍的负恢复重新激活尚缺完整边界来源', 501)
        duration = remaining
        if training_running:
            duration = min(duration, training_station.work.remaining_work / training_terms.speed)
        if training_station is not None and training_station.trainer_id is not None:
            trainer = training_station.trainer_id
            if frame['workers'][trainer]['ap'] > 0 and rates[trainer] < 0:
                duration = min(duration, frame['workers'][trainer]['ap'] / -rates[trainer])
        for ident, worker in frame['workers'].items():
            room = frame['rooms'].get(worker['slot_id'])
            if room is not None and room['status'] == 'WORKING' and worker['ap'] > rules.tired_threshold and rates[ident] < 0:
                duration = min(duration, (worker['ap'] - rules.tired_threshold) / -rates[ident])
            if ((workshop_r6_enabled or worldly_enabled or control_groups_enabled or control_lda_enabled or control_support_enabled) and room is not None and room['kind'] == 'CONTROL' and room['status'] == 'WORKING'
                    and worker['ap'] < rules.tired_threshold < rules.characters[worker['char_id']]['maximum_ap']
                    and rates[ident] > 0):
                duration = min(duration, (rules.tired_threshold - worker['ap']) / rates[ident])
        if worldly_enabled:
            duration = worldly.cut(data, frame, rates, duration)
        if dorm_state is not None:
            duration = dorm.cut(data, frame, dorm_state, rates, duration)
        factory_running = {slot for slot in factory_workers if frame['rooms'][slot]['status'] == 'WORKING'}
        trade_running = {slot for slot in slots if frame['rooms'][slot]['status'] == 'WORKING'}
        hire_running = {slot for slot in hire_workers if frame['rooms'][slot]['status'] == 'WORKING'}
        meeting_running = {slot for slot in meeting_workers if frame['rooms'][slot]['status'] == 'WORKING'}
        active = {slot: sum(frame['workers'][ident]['ap'] > rules.tired_threshold for ident in members)
            for slot, members in {**factory_workers, **trade_workers}.items()}
        for slot in factory_running:
            queue, room = queues[slot], bonuses.rooms[slot]
            recipe = manufacture.recipe(queue.formula_id)
            capacity, speed, _ = manufacture.phase(frame['rooms'][slot]['level'])
            speed += active[slot] * manufacture.worker_speed + room.manufacture_speed
            if speed < 0:
                raise DomainError('BUILDING_MANUFACTURE_RATE_UNVERIFIED', '技能组合产生负生产速度，不能倒退结算', 501)
            if speed:
                possible = min(queue.remaining, max(0, (capacity + room.manufacture_capacity) // recipe.weight - queue.output))
                duration = min(duration, (possible * recipe.cost_point - queue.progress) / speed)
        for slot in trade_running:
            station = stations[slot]
            speed = trading.phase(frame['rooms'][slot]['level'])[2] + active[slot] * trading.worker_speed + bonuses.rooms[slot].trading_speed
            if speed < 0:
                raise DomainError('BUILDING_TRADING_RATE_UNVERIFIED', '技能组合产生负订单速度，不能倒退结算', 501)
            if speed:
                if station.queue.pending is None:
                    raise joint._bad()
                needed = trading.rule(station.queue.pending.order.rule_id).work - station.queue.pending.progress
                duration = min(duration, needed / speed)
        hire_rates = {slot: hire.speed(hire_rules, rules, frame, bonuses, slot) for slot in hire_running}
        for slot, rate in hire_rates.items():
            if rate:
                pool = hire_pools[slot]
                needed = (hire_rules.phase(frame['rooms'][slot]['level'])[1] - pool.count) * hire_rules.required_points - pool.progress
                duration = min(duration, needed / rate)
        meeting_rates = {slot: meeting.speed(meeting_rules, rules, frame, bonuses, slot, meeting_sources[slot])
            for slot in meeting_running}
        for slot, rate in meeting_rates.items():
            if rate:
                duration = min(duration, (meeting_rules.required_points - meeting_pools[slot].progress) / rate)
        if duration <= 0 or len(boundaries) >= maximum:
            raise DomainError('BUILDING_SKILL_CLOCK_NO_PROGRESS', '技能联合计时没有取得有界时间进展', 503)
        if power_rules is not None:
            charge = power.advance(power_rules, labor, duration, power.speed(power_rules, rules, frame, bonuses))
            labor = charge.battery
            generated += charge.generated
            stored += charge.stored
            overflow += charge.overflow
        tired = base.advance_morale(rules, frame, duration, rates)
        if training_station is not None:
            training_station = training.advance(training_station, duration, training_terms, data=data)
            if training_running and not training.running(training_station):
                training_completed_after = elapsed + duration
        for slot in hire_running:
            before = hire_pools[slot]
            result = hire.advance(hire_rules, frame['rooms'][slot]['level'], hire_pools[slot], duration, hire_rates[slot])
            if result.completed and slot not in contact_deadlines:
                contact_deadlines[slot] = elapsed + (hire_rules.required_points - before.progress) / hire_rates[slot]
            hire_pools[slot] = result.pool
            contacts_completed[slot] += result.completed
        for slot in meeting_running:
            before = meeting_pools[slot]
            result = meeting.advance(meeting_rules, before, duration, meeting_rates[slot])
            if result.completed:
                clue_deadlines[slot] = elapsed + result.working_seconds
            meeting_pools[slot] = result.pool
            clues_completed[slot] += result.completed
        for slot in factory_running:
            room = bonuses.rooms[slot]
            result = factory.advance(manufacture, queues[slot], frame['rooms'][slot]['level'],
                [factory.Interval(duration, len(factory_workers[slot]), active[slot], room.manufacture_speed, room.manufacture_capacity)])
            queues[slot] = result.queue
            completed[slot] += result.completed
            consumed.update(result.consumed_reservation)
        finished = []
        for slot in sorted(trade_running):
            result = move_trade(slot, duration, active[slot], bonuses)
            orders[slot].extend(result.completed)
            finished.extend((slot, order.inst_id) for order in result.completed)
        calculation_frame, bonuses = normalize()
        begin_ready(bonuses)
        running_after = {slot for slot in set(factory_workers) | slots | set(hire_workers) | set(meeting_workers)
            if frame['rooms'][slot]['status'] == 'WORKING'}
        stopped = (factory_running | trade_running | hire_running | meeting_running) - running_after
        if training_running and not training.running(training_station):
            stopped.add(training_station.slot_id)
        boundaries.append(joint.Boundary(duration, tuple(sorted(tired, key=int)), tuple(sorted(stopped)), tuple(finished)))
        remaining -= duration
        elapsed += duration
    labor_projection = (power.Projection(labor, power.speed(power_rules, rules, frame, bonuses), generated, stored, overflow)
        if power_rules is not None else None)
    policy = (HIRE_POWER_POLICY if power_rules is not None else HIRE_POLICY) if hire_rules is not None else (
        POWER_POLICY if power_rules is not None else POLICY)
    if meeting_rules is not None:
        policy = policy.removesuffix('-v1') + '-meeting-v1'
    if workshop_enabled:
        policy = policy.removesuffix('-v1') + '-workshop-v1'
    if workshop_selection_enabled:
        policy = policy.removesuffix('-v1') + '-selected-v1'
    if workshop_family_enabled:
        policy = policy.removesuffix('-v1') + '-family-v1'
    if workshop_environment_enabled:
        policy = policy.removesuffix('-v1') + '-environment-v1'
    if workshop_outcome_enabled:
        policy = policy.removesuffix('-v1') + '-outcome-v1'
    if workshop_original_cost_enabled:
        policy = policy.removesuffix('-v1') + '-original-cost-v1'
    if workshop_r6_enabled:
        policy = policy.removesuffix('-v1') + '-r6-v1'
    if workshop_bonus_enabled:
        policy = policy.removesuffix('-v1') + '-bonus-v1'
    if training_station is not None:
        policy = policy.removesuffix('-v1') + '-training-v1'
        if training_station.carry is not None:
            policy = policy.removesuffix('-v1') + '-carry-v1'
    if worldly_enabled:
        policy = policy.removesuffix('-v1') + '-worldly-v1'
    if training_station is not None and training_station.worldly:
        policy = policy.removesuffix('-v1') + '-worldly-training-v1'
    if control_training_enabled:
        policy = policy.removesuffix('-v1') + '-control-training-v1'
    if control_groups_enabled:
        policy = policy.removesuffix('-v1') + '-control-groups-v1'
    if control_trade_enabled:
        policy = policy.removesuffix('-v1') + '-control-trade-v1'
    if control_support_enabled:
        policy = policy.removesuffix('-v1') + '-control-support-v1'
    if control_lda_enabled:
        policy = policy.removesuffix('-v1') + '-control-lda-v1'
    if dorm_state is not None:
        policy = policy.removesuffix('-v1') + '-dorm-single-v1'
    hire_rates = ({slot: hire.speed(hire_rules, rules, frame, bonuses, slot) for slot in hire_workers}
                  if hire_rules is not None else None)
    meeting_rates = ({slot: meeting.speed(meeting_rules, rules, frame, bonuses, slot, meeting_sources[slot])
        if meeting_pools[slot] is not None else Fraction(0) for slot in meeting_workers}
        if meeting_rules is not None else None)
    rates = _rates(rules, calculation_frame, bonuses, positive_control=workshop_r6_enabled or worldly_enabled or control_groups_enabled or control_lda_enabled or control_support_enabled,
        training_enabled=training_station is not None)
    final_training_terms = training_quote()
    if training_station is not None:
        rates = training.rates(data, training_station, final_training_terms, rates)
    return Forecast(morale.normalise(rules, frame), rates, queues, stations,
        {slot: count for slot, count in sorted(completed.items()) if count}, dict(consumed),
        {slot: tuple(values) for slot, values in sorted(orders.items()) if values}, tuple(boundaries), bonuses,
        policy=policy, labor=labor_projection, hire_pools=hire_pools,
        contacts_completed=dict(contacts_completed) if hire_rules is not None else None, hire_rates=hire_rates,
        contact_deadlines=contact_deadlines if hire_rules is not None else None,
        meeting_pools=meeting_pools, clues_completed=dict(clues_completed) if meeting_rules is not None else None,
        meeting_rates=meeting_rates, clue_deadlines=clue_deadlines if meeting_rules is not None else None,
        training=training_station, training_completed_after=training_completed_after, training_terms=final_training_terms,
        dorm=dorm_state)
