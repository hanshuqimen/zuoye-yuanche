"""Replay v2 boundaries while leaving the v1 trajectory validator unchanged."""
from fractions import Fraction

from terralocal.server.domain import building_production_state as production
from terralocal.server.json_values import same_json_value


def step(data, previous, previous_frame, row, rooms, staff, diy, *, get=None):
    from terralocal.server.domain import building_morale as morale

    old, value = previous.definition, row.definition
    prior_joint = production.is_joint(old)
    from terralocal.server.domain import building_control_group_state as control_groups
    from terralocal.server.domain import building_control_lda_state as control_lda
    from terralocal.server.domain import building_control_support_state as control_support
    from terralocal.server.domain import building_control_trade_state as control_trade
    from terralocal.server.domain import building_control_training_state as control_training
    from terralocal.server.domain import building_dorm_single_state as dorm
    from terralocal.server.domain import building_training_state as training
    from terralocal.server.domain import building_workshop_state as workshop
    from terralocal.server.domain import building_worldly_state as worldly

    if prior_joint and control_support.enabled(old['production']) and not control_support.enabled(value['production']):
        raise morale._bad()
    if (control_support.enabled(value['production']) and not (prior_joint and control_support.enabled(old['production']))
            and set(value['command']) != {'control_support'}):
        raise morale._bad()
    if prior_joint and control_lda.enabled(old['production']) and not control_lda.enabled(value['production']):
        raise morale._bad()
    if (control_lda.enabled(value['production']) and not (prior_joint and control_lda.enabled(old['production']))
            and set(value['command']) != {'control_lda'}):
        raise morale._bad()
    if prior_joint and dorm.enabled(old['production']) and not dorm.enabled(value['production']):
        raise morale._bad()
    if (dorm.enabled(value['production']) and not (prior_joint and dorm.enabled(old['production']))
            and set(value['command']) != {'dorm_single'}):
        raise morale._bad()
    if prior_joint and control_groups.enabled(old['production']) and not control_groups.enabled(value['production']):
        raise morale._bad()
    if (control_groups.enabled(value['production']) and not (prior_joint and control_groups.enabled(old['production']))
            and set(value['command']) != {'control_groups'} and not (
                set(value['command']) == {'control_trade'} and control_trade.enabled(value['production']))):
        raise morale._bad()
    if prior_joint and control_trade.enabled(old['production']) and not control_trade.enabled(value['production']):
        raise morale._bad()
    if (control_trade.enabled(value['production']) and not (prior_joint and control_trade.enabled(old['production']))
            and set(value['command']) != {'control_trade'}):
        raise morale._bad()
    if prior_joint and control_training.enabled(old['production']) and not control_training.enabled(value['production']):
        raise morale._bad()
    if (control_training.enabled(value['production']) and not (prior_joint and control_training.enabled(old['production']))
            and set(value['command']) != {'control_training'}):
        raise morale._bad()
    if prior_joint and worldly.enabled(old['production']) and not worldly.enabled(value['production']):
        raise morale._bad()
    if (worldly.enabled(value['production']) and not (prior_joint and worldly.enabled(old['production']))
            and set(value['command']) != {'worldly'}):
        raise morale._bad()

    if prior_joint and training.enabled(old['production']) and not training.enabled(value['production']):
        raise morale._bad()
    if prior_joint and training.carry_enabled(old['production']) and not training.carry_enabled(value['production']):
        raise morale._bad()
    if prior_joint and training.worldly_enabled(old['production']) and not training.worldly_enabled(value['production']):
        raise morale._bad()
    if (training.worldly_enabled(value['production']) and not (prior_joint and training.worldly_enabled(old['production']))
            and set(value['command']) != {'training'}):
        raise morale._bad()
    if (training.enabled(value['production']) and not (prior_joint and training.enabled(old['production']))
            and set(value['command']) != {'training'}):
        raise morale._bad()
    if (prior_joint and training.enabled(old['production']) and 'training' not in value['command']
            and not same_json_value(old['bindings']['training'], value['bindings']['training'])):
        raise morale._bad()

    if (prior_joint and workshop.enabled(old['production']) and not workshop.enabled(value['production'])):
        raise morale._bad()
    if (prior_joint and workshop.selection_enabled(old['production'])
            and not workshop.selection_enabled(value['production'])):
        raise morale._bad()
    if (prior_joint and workshop.family_enabled(old['production'])
            and not workshop.family_enabled(value['production'])):
        raise morale._bad()
    if (prior_joint and workshop.environment_enabled(old['production'])
            and not workshop.environment_enabled(value['production'])):
        raise morale._bad()
    if (prior_joint and workshop.outcome_enabled(old['production'])
            and not workshop.outcome_enabled(value['production'])):
        raise morale._bad()
    if (prior_joint and workshop.original_cost_enabled(old['production'])
            and not workshop.original_cost_enabled(value['production'])):
        raise morale._bad()
    if (prior_joint and workshop.r6_enabled(old['production']) and not workshop.r6_enabled(value['production'])):
        raise morale._bad()
    if (prior_joint and workshop.bonus_enabled(old['production']) and not workshop.bonus_enabled(value['production'])):
        raise morale._bad()
    if row.origin == 'OBSERVE':
        if (not prior_joint or row.observed_at <= previous.observed_at or value['command']
                or not same_json_value(value['bindings'], old['bindings'])
                or not same_json_value(value['members'], old['members'])):
            raise morale._bad()
        expected = production.forecast(data, previous_frame, old['production'], row.observed_at - previous.observed_at)
    elif row.origin in {'INPUTS', 'ACTIVITY'}:
        if row.observed_at != previous.observed_at or not set(old['members']) <= set(value['members']):
            raise morale._bad()
        balances = {ident: previous_frame['workers'][ident]['ap'] if ident in previous_frame['workers'] else Fraction(0)
                    for ident in value['members']}
        statuses = {slot: previous_frame['rooms'][slot]['status']
            if slot in previous_frame['rooms'] and current['kind'] == previous_frame['rooms'][slot]['kind']
            else morale._inactive(current['kind']) for slot, current in morale._unpack(data.building_morale_rules, value['frame'])['rooms'].items()}
        command = value['command']
        if row.origin == 'ACTIVITY':
            changes = command.get('states')
            if (not prior_joint or set(command) != {'states'} or type(changes) is not dict or not changes
                    or not set(changes) <= set(statuses) or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            statuses.update(changes)
        frame = morale._frame(data.building_morale_rules, rooms, staff, diy, value['bindings'], statuses,
                              value['members'], balances)
        if row.origin == 'ACTIVITY':
            expected = production.activity(data, frame, old['production'], command['states'])
        elif 'training' in command:
            from terralocal.server.domain.building_training_journal import apply

            expected = apply(data, previous, row, frame, get=get)
        elif 'control_support' in command:
            if (set(command) != {'control_support'}
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            expected = control_support.action(data, frame, old['production'] if prior_joint else None,
                value['members'], command['control_support'])
        elif 'control_lda' in command:
            if (set(command) != {'control_lda'}
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            expected = control_lda.action(data, frame, old['production'] if prior_joint else None,
                value['members'], command['control_lda'])
        elif 'dorm_single' in command:
            if (set(command) != {'dorm_single'}
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            expected = dorm.action(data, frame, old['production'] if prior_joint else None,
                value['members'], command['dorm_single'])
        elif 'control_trade' in command:
            if (set(command) != {'control_trade'}
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            expected = control_trade.action(data, frame, old['production'] if prior_joint else None,
                value['members'], command['control_trade'])
        elif 'control_groups' in command:
            if (set(command) != {'control_groups'}
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            expected = control_groups.action(data, frame, old['production'] if prior_joint else None,
                value['members'], command['control_groups'])
        elif 'control_training' in command:
            if (set(command) != {'control_training'} or not prior_joint
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            expected = control_training.action(data, frame, old['production'], value['members'], command['control_training'])
        elif 'worldly' in command:
            if (set(command) != {'worldly'} or not prior_joint
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            expected = worldly.action(data, frame, old['production'], value['members'], command['worldly'])
        elif 'workshop' in command:
            if (set(command) != {'workshop'} or not prior_joint
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            from terralocal.server.domain.building_skill_state import workshop_action

            if type(command['workshop']) is dict and command['workshop'].get('op') == 'PROCESS':
                from terralocal.server.domain.building_workshop_staffed import apply_command

                expected = apply_command(data, previous, row, frame, rooms, get=get)
            else:
                expected = workshop_action(data, frame, old['production'], value['members'], command['workshop'])
        elif 'meeting_work' in command:
            if (set(command) != {'meeting_work'} or not prior_joint
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            from terralocal.server.domain.building_skill_state import meeting_action

            expected = meeting_action(data, frame, old['production'], command['meeting_work'])
        elif 'hire' in command:
            if (set(command) != {'hire'} or not prior_joint
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            from terralocal.server.domain.building_skill_state import hire_action

            expected = hire_action(data, frame, old['production'], command['hire'],
                get=get, account_id=row.account_id, at=row.observed_at)
        elif 'power' in command:
            if (set(command) != {'power'} or not prior_joint or production.is_power(old['production'])
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            from terralocal.server.domain.building_skill_state import adopt_power

            expected = adopt_power(data, frame, old['production'], value['members'], command['power'])
        elif 'labor' in command:
            if (set(command) != {'labor'} or not prior_joint or not production.is_power(old['production'])
                    or not same_json_value(value['members'], old['members']) or get is None):
                raise morale._bad()
            from terralocal.server.domain.building_skill_state import labor_action

            expected = labor_action(data, frame, old['production'], command['labor'], get=get,
                                    account_id=row.account_id, at=row.observed_at)
        elif 'skills' in command:
            if (set(command) != {'skills'} or not prior_joint or production.is_skilled(old['production'])
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            from terralocal.server.domain.building_skill_state import adopt

            expected = adopt(data, frame, old['production'], value['members'], command['skills'])
        elif 'natural_ap' in command:
            if (not prior_joint or set(command) != {'natural_ap'}
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            from terralocal.server.domain.building_natural import grant_frame

            expected = production.normalize(data, grant_frame(data, previous, frame, command, get), old['production'])
        elif 'manufacture' in command:
            if (set(command) != {'manufacture', 'inventory_delta'}
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            action = command['manufacture']
            if type(action) is not dict or (action.get('op') == 'ADOPT') == prior_joint:
                raise morale._bad()
            expected, delta = production.transition(data, frame, old['production'] if prior_joint else None, action)
            if not same_json_value(command['inventory_delta'], delta):
                raise morale._bad()
            if action.get('op') == 'PLAN':
                recipe = production.source(data).recipe(action['formula_id'])
                history = [{'slot_id': r.slot_id, 'room_id': r.room_id, 'level': r.level}
                           for r in rooms[:value['bindings']['room_cut']]]
                # All matched V077 manufacture recipes have no stage prerequisites.
                # A future staged recipe needs a separately frozen qualification source.
                if recipe.stage_requirements or not production.source(data).unlocked(recipe.formula_id, history, set()):
                    raise morale._bad()
        elif 'trading' in command:
            if (set(command) != {'trading', 'inventory_delta'} or not prior_joint
                    or not same_json_value(value['bindings'], old['bindings'])
                    or not same_json_value(value['members'], old['members'])):
                raise morale._bad()
            from terralocal.server.domain import building_trading_state as trading

            action = command['trading']
            if (type(action) is not dict or (action.get('op') == 'ADOPT') == production.is_trading(old['production'])
                    or value['schema'] != production.descriptor(value['production'])[0]):
                raise morale._bad()
            expected, delta, _ = trading.transition(data, frame, old['production'], action)
            if not same_json_value(command['inventory_delta'], delta):
                raise morale._bad()
        elif command or not prior_joint:
            raise morale._bad()
        else:
            prior = old['production']
            if production.is_skilled(prior):
                from terralocal.server.domain.building_skill_state import with_members

                prior = with_members(data, prior, value['members'])
            if dorm.enabled(prior):
                records = staff[old['bindings']['staff_cut']:value['bindings']['staff_cut']]
                expected = production.normalize(data, frame, prior, staff_steps=dorm.staff_steps(records))
            else:
                expected = production.normalize(data, frame, prior)
        if row.origin == 'INPUTS' and same_json_value(value, old):
            raise morale._bad()
    else:
        raise morale._bad()
    if not same_json_value(expected.production, value['production']):
        raise morale._bad()
    return expected.frame
