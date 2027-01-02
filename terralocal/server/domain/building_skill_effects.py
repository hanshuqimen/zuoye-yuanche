"""Exact fixed-bonus composition for the next versioned joint-clock adapter.

This pure layer does not change any saved trajectory or infer missing rules.
"""
from dataclasses import dataclass, field
from fractions import Fraction

from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain.errors import DomainError


@dataclass
class RoomEffects:
    manufacture_speed: Fraction = Fraction(0)
    manufacture_capacity: int = 0
    trading_speed: Fraction = Fraction(0)
    trading_limit: int = 0
    drone_speed: Fraction = Fraction(0)
    hire_speed: Fraction = Fraction(0)
    meeting_speed: Fraction = Fraction(0)
    training_speed: Fraction = Fraction(0)


@dataclass
class Effects:
    catalog_hash: str
    rooms: dict[str, RoomEffects]
    ap_rate_delta: dict[str, Fraction]
    unsupported: tuple[tuple[str, str], ...] = ()
    dorm_all_recovery: dict[str, Fraction] = field(default_factory=dict)


def _bad():
    return DomainError('BUILDING_SKILL_INPUT', '基建技能输入需要匹配房间、持有实例、养成阶段和配方', 409)


def _highest(values, key, amount):
    values[key] = max(values[key], amount) if key in values else amount


def compose(data, frame, qualifications, formulas=None, *, require_complete=True, workshop_enabled=False,
            workshop_selection_enabled=False, workshop_family_enabled=False, workshop_environment_enabled=False,
            workshop_outcome_enabled=False, workshop_original_cost_enabled=False, workshop_r6_enabled=False,
            workshop_bonus_enabled=False, training_enabled=False, training_carry_enabled=False, training_groups_enabled=False,
            worldly_enabled=False, training_worldly_enabled=False, control_training_enabled=False, control_groups_enabled=False,
            control_trade_enabled=False, dorm_single_enabled=False, control_lda_enabled=False, control_support_enabled=False):
    source = getattr(data, 'building_skill_effects_catalog', None)
    if source is None:
        raise DomainError('BUILDING_SKILLS_UNAVAILABLE', '当前数据没有匹配的技能效果目录', 501)
    if (type(require_complete) is not bool or type(workshop_enabled) is not bool
            or type(workshop_selection_enabled) is not bool or type(workshop_family_enabled) is not bool
            or type(workshop_environment_enabled) is not bool
            or type(workshop_outcome_enabled) is not bool
            or type(workshop_original_cost_enabled) is not bool
            or type(workshop_r6_enabled) is not bool
            or type(workshop_bonus_enabled) is not bool
            or type(training_enabled) is not bool
            or type(training_carry_enabled) is not bool or training_carry_enabled and not training_enabled
            or type(training_groups_enabled) is not bool or training_groups_enabled and not training_enabled
            or type(worldly_enabled) is not bool
            or type(training_worldly_enabled) is not bool or training_worldly_enabled and not (training_enabled and worldly_enabled)
            or type(control_training_enabled) is not bool
            or type(control_groups_enabled) is not bool
            or type(control_trade_enabled) is not bool
            or type(dorm_single_enabled) is not bool
            or type(control_lda_enabled) is not bool
            or type(control_support_enabled) is not bool
            or type(qualifications) is not dict
            or (workshop_selection_enabled or workshop_family_enabled or workshop_environment_enabled
                or workshop_outcome_enabled or workshop_original_cost_enabled or workshop_r6_enabled or workshop_bonus_enabled) and not workshop_enabled):
        raise _bad()
    if control_trade_enabled and not control_groups_enabled:
        raise DomainError('BUILDING_CONTROL_TRADE_GROUP_REQUIRED', '完整中枢贸易必须绑定群体恢复依赖', 501)
    dorm_single = getattr(data, 'building_dorm_single_catalog', None) if dorm_single_enabled else None
    if dorm_single_enabled and (dorm_single is None or dorm_single.staff_hash != source.staff.hash
            or dorm_single.data_hash != data.building_morale_rules.data_hash):
        raise DomainError('BUILDING_DORM_SINGLE_SOURCE', '单人宿舍需要完整同版独立恢复来源', 501)
    workshop = getattr(data, 'building_workshop_skill_catalog', None) if workshop_enabled else None
    if workshop_enabled and (workshop is None or workshop.staff.hash != source.staff.hash):
        raise DomainError('BUILDING_WORKSHOP_SOURCE_REQUIRED', '加工消费者需要同一版本的独立技能来源', 501)
    selected = getattr(data, 'building_workshop_selection_catalog', None) if workshop_selection_enabled else None
    if workshop_selection_enabled and (selected is None or selected.workshop is not workshop.workshop):
        raise DomainError('BUILDING_WORKSHOP_SELECTION_SOURCE_REQUIRED', '指定材料消费者需要匹配选择来源', 501)
    family = getattr(data, 'building_workshop_family_catalog', None) if workshop_family_enabled else None
    if workshop_family_enabled and (family is None or family.workshop is not workshop.workshop):
        raise DomainError('BUILDING_WORKSHOP_FAMILY_SOURCE_REQUIRED', '材料概率消费者需要匹配来源', 501)
    environment = getattr(data, 'building_workshop_environment_catalog', None) if workshop_environment_enabled else None
    if workshop_environment_enabled and (environment is None or environment.workshop is not workshop.workshop
            or environment.staff is not source.staff):
        raise DomainError('BUILDING_WORKSHOP_ENVIRONMENT_SOURCE_REQUIRED', '宿舍加工条件需要匹配完整来源', 501)
    outcome = getattr(data, 'building_workshop_outcome_catalog', None) if workshop_outcome_enabled else None
    if workshop_outcome_enabled and (outcome is None or outcome.workshop is not workshop.workshop or outcome.staff is not source.staff):
        raise DomainError('BUILDING_WORKSHOP_OUTCOME_SOURCE_REQUIRED', '指定副产物需要匹配来源', 501)
    original_cost = getattr(data, 'building_workshop_original_cost_catalog', None) if workshop_original_cost_enabled else None
    if workshop_original_cost_enabled and (original_cost is None or original_cost.workshop is not workshop.workshop
            or original_cost.staff is not source.staff):
        raise DomainError('BUILDING_WORKSHOP_ORIGINAL_COST_SOURCE_REQUIRED', '原始心情概率条件需要匹配来源', 501)
    r6 = getattr(data, 'building_r6_conditions_catalog', None) if workshop_r6_enabled else None
    if workshop_r6_enabled and (r6 is None or r6.workshop is not workshop.workshop or r6.staff is not source.staff
            or r6.morale_rules.hash != data.building_morale_rules.hash):
        raise DomainError('BUILDING_R6_SOURCE_REQUIRED', 'R6条件消费者需要完整同版来源', 501)
    bonus = getattr(data, 'building_workshop_bonus_catalog', None) if workshop_bonus_enabled else None
    if workshop_bonus_enabled and (bonus is None or bonus.workshop is not workshop.workshop or bonus.staff is not source.staff):
        raise DomainError('BUILDING_WORKSHOP_BONUS_SOURCE_REQUIRED', '加工累计消费者需要完整同版来源', 501)
    rules = data.building_morale_rules
    training = getattr(data, 'building_training_skill_catalog', None) if training_enabled else None
    if training_enabled and (training is None or training.staff_catalog_hash != source.staff.hash
            or training.data_hash != rules.data_hash or training.display_factor != rules.display_factor
            or training.tired_threshold != rules.tired_threshold):
        raise DomainError('BUILDING_TRAINING_SOURCE_REQUIRED', '训练消费者需要同版独立技能及心情来源', 501)
    training_carry = getattr(data, 'building_training_carry_catalog', None) if training_carry_enabled else None
    if training_carry_enabled and (training_carry is None or training_carry.ordinary.hash != training.hash):
        raise DomainError('BUILDING_TRAINING_CARRY_SOURCE', '训练继承消费者缺少同版独立完整来源', 501)
    if training_groups_enabled:
        from terralocal.server.domain.building_training_clock import group_source

        group_source(data)
    frame = morale.normalise(rules, frame)
    if set(qualifications) != set(frame['workers']):
        raise _bad()
    worldly = getattr(data, 'building_worldly_catalog', None) if worldly_enabled else None
    recovery = getattr(data, 'building_worldly_recovery_catalog', None) if worldly_enabled else None
    if worldly_enabled and (worldly is None or recovery is None or recovery.worldly is not worldly
            or worldly.definition()['staff_hash'] != source.staff.hash or worldly.data_hash != rules.data_hash):
        raise DomainError('BUILDING_WORLDLY_SOURCE_REQUIRED', '烟火心情消费者需要完整同版依赖和恢复比较来源', 501)
    context = worldly.bind(frame, qualifications) if worldly_enabled else None
    worldly_quote = context.quote() if context is not None else None
    recovery_quote = recovery.quote(context) if context is not None else None
    control_training = None
    if control_training_enabled:
        from terralocal.server.domain.building_control_training_state import source as control_training_source

        control_training = control_training_source(data)
    control_quote = control_training.quote(frame, qualifications) if control_training is not None else None
    group_source = None
    if control_groups_enabled:
        from terralocal.server.domain.building_control_group_state import source as group_catalog

        group_source = group_catalog(data)
    group_quote = group_source.quote(frame, qualifications) if group_source is not None else None
    support_source = None
    if control_support_enabled:
        from terralocal.server.domain.building_control_support_state import source as support_catalog

        support_source = support_catalog(data)
    support_quote = support_source.quote(frame, qualifications) if support_source is not None else None
    lda_source = None
    if control_lda_enabled:
        from terralocal.server.domain.building_control_lda_state import source as lda_catalog

        lda_source = lda_catalog(data)
    lda_quote = lda_source.quote(frame, qualifications) if lda_source is not None else None
    trade_source = None
    if control_trade_enabled:
        from terralocal.server.domain.building_control_trade_state import source as trade_catalog

        trade_source = trade_catalog(data)
    trade_quote = trade_source.quote(frame, qualifications) if trade_source is not None else None
    r6_quotes = r6.quotes(frame, qualifications) if r6 is not None else {}
    formulas = {} if formulas is None else formulas
    if type(formulas) is not dict or not set(formulas) <= set(frame['rooms']):
        raise _bad()
    formula_types = {}
    for slot, ident in formulas.items():
        if frame['rooms'][slot]['kind'] != 'MANUFACTURE' or type(ident) is not str:
            raise _bad()
        formula_types[slot] = data.building_manufacture_catalog.recipe(ident).formula_type
    result = Effects(source.hash, {slot: RoomEffects() for slot in frame['rooms']},
        {ident: Fraction(0) for ident in frame['workers']})
    unsupported, dorm_all, control_recovery, global_output = [], {}, {}, {}
    hourly_unit = Fraction(rules.display_factor, 3600)
    own_control = {ident: Fraction(0) for ident in frame['workers']}
    for ident, worker in frame['workers'].items():
        qualification = qualifications[ident]
        if type(qualification) is not dict or set(qualification) != {'phase', 'level'}:
            raise _bad()
        # Qualification validation also applies to unassigned operators.
        buffs = source.staff.active_buffs(worker['char_id'], **qualification)
        slot = worker['slot_id']
        if not slot:
            continue
        room = frame['rooms'][slot]
        if room['kind'] == 'TRAINING' and worker['index'] == 1:
            continue  # The trainee does not provide an instructor's base skill.
        if room['kind'] == 'TRAINING':
            if training is None:
                raise DomainError('BUILDING_TRAINING_CONSUMER_REQUIRED', '训练协助技能需要明确的共同时间轴消费者', 501)
            from terralocal.server.domain.building_training_clock import assistant_source

            member = {'char_id': worker['char_id'], **qualification}
            assistant_source(data, member, groups=training_groups_enabled, carrying=training_carry_enabled,
                worldly=training_worldly_enabled).active_buffs(**member)
            continue  # The bound training clock consumes every complete training effect.
        for buff in buffs:
            if buff['roomType'] != room['kind']:
                continue
            if dorm_single is not None and room['kind'] == 'DORMITORY' and buff['buffId'] in dorm_single.rules:
                continue  # The bound target clock supplies both single and own terms together.
            if support_source is not None and buff['buffId'] in support_source.rules:
                continue  # The bound whole source supplies highest meeting speed and named recovery.
            if lda_source is not None and buff['buffId'] in lda_source.rules:
                continue  # The bound whole source supplies all and LDA-only extra recovery together.
            if trade_source is not None and buff['buffId'] in trade_source.rules:
                continue  # Both the target speed penalty and capacity are supplied below.
            if group_source is not None and buff['buffId'] in group_source.rules:
                continue  # The independently bound full-frame source supplies these AP deltas below.
            if control_training is not None and buff['buffId'] in control_training.rules:
                continue  # The explicit global source consumes the complete conditional effect.
            if worldly_enabled and (buff['buffId'] in worldly.rules or buff['buffId'] in recovery.rules):
                if room['kind'] == 'CONTROL' and room['status'] != 'WORKING':
                    raise DomainError('BUILDING_WORLDLY_CONTROL_STATUS_UNVERIFIED', '烟火控制室停工状态尚缺切换合同', 501)
                if (room['kind'] == 'CONTROL' and worker['ap'] > rules.tired_threshold
                        and buff['buffId'] in worldly.rules and worldly.rules[buff['buffId']].kind == 'LOW_CONTROL'):
                    own_control[ident] += worldly.rules[buff['buffId']].values[0] * hourly_unit
                continue
            if workshop is not None and room['kind'] == 'WORKSHOP' and buff['buffId'] in workshop.supported:
                continue  # Instant fixed terms are consumed by a separately bound processing transaction.
            if selected is not None and room['kind'] == 'WORKSHOP' and buff['buffId'] in selected.rules:
                continue  # Only the explicitly versioned selection consumer may skip these instant terms.
            if family is not None and room['kind'] == 'WORKSHOP' and buff['buffId'] in family.rules:
                continue  # Material probability is consumed by the explicitly bound instant plan only.
            if environment is not None and room['kind'] == 'WORKSHOP' and buff['buffId'] in environment.rules:
                continue  # Exact dorm conditions use the same-instant processing frame, never hourly AP.
            if environment is not None and room['kind'] == 'DORMITORY' and buff['buffId'] in environment.dorm_rules:
                quoted = environment.dorm_quote(buff['buffId'], ident, frame)
                result.ap_rate_delta[ident] += Fraction(**quoted['hourly_bonus']) * hourly_unit
                continue
            if outcome is not None and room['kind'] == 'WORKSHOP' and buff['buffId'] in outcome.rules:
                continue  # Only a separately bound realized-outcome plan consumes these rules.
            if original_cost is not None and room['kind'] == 'WORKSHOP' and buff['buffId'] in original_cost.rules:
                continue  # Original-cost probability belongs to an explicitly bound instant plan.
            if bonus is not None and room['kind'] == 'WORKSHOP' and buff['buffId'] in bonus.rules:
                if worker['char_id'] not in bonus.owners:
                    raise _bad()
                continue  # Only the bound instant plan may advance cumulative counters.
            if r6 is not None and buff['buffId'] in r6.rules:
                if room['kind'] == 'WORKSHOP':
                    continue  # Instant probability must be consumed by the bound processing plan.
                if worker['ap'] <= rules.tired_threshold:
                    continue
                if room['kind'] == 'CONTROL' and room['status'] != 'WORKING':
                    continue
                quote = r6_quotes[buff['buffId']]
                if 'control_room_recovery' in quote:
                    control_recovery[slot] = control_recovery.get(slot, Fraction(0)) + Fraction(**quote['control_room_recovery'])
                    own_control[ident] += Fraction(**quote['control_room_recovery']) * hourly_unit
                if 'hire_speed' in quote:
                    result.rooms[slot].hire_speed += Fraction(**quote['hire_speed'])
                if 'meeting_speed' in quote:
                    result.rooms[slot].meeting_speed += Fraction(**quote['meeting_speed'])
                if 'manufacture_capacity' in quote:
                    result.rooms[slot].manufacture_capacity += quote['manufacture_capacity']
                    if formula_types.get(slot) in quote['formula_types']:
                        result.rooms[slot].manufacture_speed += Fraction(**quote['manufacture_speed'])
                continue
            effects = source.effects(buff['buffId'])
            if effects is None:
                unsupported.append((ident, buff['buffId']))
                continue
            if room['kind'] != 'DORMITORY' and worker['ap'] <= rules.tired_threshold:
                continue
            for effect in effects:
                metric, amount = effect.metric, effect.amount
                if metric == 'manufacture_speed':
                    if formula_types.get(slot) in effect.targets:
                        result.rooms[slot].manufacture_speed += amount
                elif metric in {'manufacture_capacity', 'trading_limit'}:
                    setattr(result.rooms[slot], metric, getattr(result.rooms[slot], metric) + int(amount))
                elif metric.startswith('global_'):
                    if room['status'] == 'WORKING':
                        _highest(global_output, metric, amount)
                elif metric == 'dorm_all_recovery':
                    _highest(dorm_all, slot, amount)
                elif metric == 'control_room_recovery':
                    if room['status'] == 'WORKING':
                        control_recovery[slot] = control_recovery.get(slot, Fraction(0)) + amount
                        own_control[ident] += amount * hourly_unit
                elif metric == 'self_ap_recovery':
                    result.ap_rate_delta[ident] += amount * hourly_unit
                    if room['kind'] == 'CONTROL':
                        own_control[ident] += amount * hourly_unit
                elif metric == 'self_ap_cost':
                    if room['status'] == 'WORKING':
                        result.ap_rate_delta[ident] -= amount * hourly_unit
                        if room['kind'] == 'CONTROL':
                            own_control[ident] -= amount * hourly_unit
                else:
                    setattr(result.rooms[slot], metric, getattr(result.rooms[slot], metric) + amount)
    result.unsupported = tuple(sorted(unsupported, key=lambda pair: (int(pair[0]), pair[1])))
    if result.unsupported and require_complete:
        raise DomainError('BUILDING_SKILL_RULE_UNAVAILABLE', '当前进驻包含尚未实现的技能规则，不能按零效果结算', 501)
    if trade_quote is not None:
        for slot, amount in trade_quote.speed.items():
            result.rooms[slot].trading_speed += amount
            result.rooms[slot].trading_limit += trade_quote.capacity[slot]
    if group_quote is not None:
        for slot, amount in group_quote.by_room.items():
            control_recovery[slot] = control_recovery.get(slot, Fraction(0)) + amount
        for ident, amount in group_quote.by_provider.items():
            own_control[ident] += amount * hourly_unit
    if support_quote is not None:
        for ident, amount in support_quote.by_worker.items():
            result.ap_rate_delta[ident] += amount * hourly_unit
        for ident, amount in support_quote.by_provider.items():
            own_control[ident] += amount * hourly_unit
        for slot, room in frame['rooms'].items():
            if room['kind'] == 'MEETING':
                result.rooms[slot].meeting_speed += support_quote.meeting_offer
    if lda_quote is not None:
        for ident, amount in lda_quote.by_worker.items():
            result.ap_rate_delta[ident] += amount * hourly_unit
        for ident, amount in lda_quote.by_provider.items():
            own_control[ident] += amount * hourly_unit
    if control_quote is not None:
        if control_quote.manufacture_offer is not None:
            _highest(global_output, 'global_manufacture_speed', control_quote.manufacture_offer)
        for slot, room in frame['rooms'].items():
            if room['kind'] == 'TRAINING' and room['status'] == 'WORKING':
                result.rooms[slot].training_speed = control_quote.training_offer
    if worldly_enabled:
        for slot, amount in worldly_quote.control_recovery.items():
            control_recovery[slot] = control_recovery.get(slot, Fraction(0)) + amount
        for ident, amount in worldly_quote.self_ap_cost.items():
            result.ap_rate_delta[ident] -= amount * hourly_unit
            own_control[ident] -= amount * hourly_unit
        for slot, amount in recovery_quote.dorm_recovery.items():
            _highest(dorm_all, slot, amount)
        for slot, amount in worldly_quote.trading_speed.items():
            result.rooms[slot].trading_speed += amount
    for ident, worker in frame['workers'].items():
        slot = worker['slot_id']
        if not slot:
            continue
        room = frame['rooms'][slot]
        if room['kind'] == 'DORMITORY':
            result.ap_rate_delta[ident] += dorm_all.get(slot, Fraction(0)) * hourly_unit
        elif room['kind'] == 'CONTROL' and room['status'] == 'WORKING':
            result.ap_rate_delta[ident] += control_recovery.get(slot, Fraction(0)) * hourly_unit
        if worldly_enabled and room['status'] == 'WORKING' and room['kind'] in worldly.other_room_kinds:
            result.ap_rate_delta[ident] += recovery_quote.recovery_by_kind[room['kind']] * hourly_unit
    if worldly_enabled:
        for ident in worldly_quote.reset_operators:
            result.ap_rate_delta[ident] -= own_control[ident]
    for slot, room in frame['rooms'].items():
        if room['kind'] == 'MANUFACTURE':
            result.rooms[slot].manufacture_speed += global_output.get('global_manufacture_speed', Fraction(0))
        elif room['kind'] == 'TRADING':
            result.rooms[slot].trading_speed += global_output.get('global_trading_speed', Fraction(0))
    result.dorm_all_recovery = dorm_all
    return result
