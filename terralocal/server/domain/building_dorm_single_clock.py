"""Exact dormant recipient locks and atomic per-seat stationing boundaries.

The versioned compatibility policy retains provider arrival order. Historical
public descriptions establish locking/placement effects, not official server
code. No state is inferred anew from the current minimum on every projection.
"""
from dataclasses import dataclass, replace
from fractions import Fraction
from types import MappingProxyType

from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain.errors import DomainError

POLICY = {'scope': 'whole-fixed-single-and-own-dorm-recovery',
    'provider_priority': 'retained-first-arrival-order-not-unconditional-largest-number',
    'new_target': 'lowest-absolute-AP-then-seat-excluding-current-provider-and-full-workers',
    'target_lock': 'retain-until-full-or-position-or-provider-changes',
    'placement': 'ordered-per-seat-replacement-with-retained-seats-kept',
    'compound_own': 'all-qualified-providers-own-component-independent-of-single-slot',
    'adoption': 'current-explicit-balances-no-retroactive-target-or-AP',
    'qualification': 'staff-snapshot-during-placements-then-final-input-qualification',
    'cap_boundary': 'exact-Fraction-no-rounding-no-epsilon-no-banked-idle-time',
    'multiple_priority_and_ties': 'explicit-local-compatibility-policy-native-unverified',
    'native_verified': False}


def bad():
    return DomainError('BUILDING_DORM_SINGLE_STATE', '单人宿舍目标、进驻顺序或资格来源不匹配', 503)


def source(data):
    result = getattr(data, 'building_dorm_single_catalog', None)
    rules = getattr(data, 'building_morale_rules', None)
    fixed = getattr(data, 'building_skill_effects_catalog', None)
    if (result is None or rules is None or fixed is None or result.staff_hash != fixed.staff.hash
            or result.data_hash != rules.data_hash):
        raise DomainError('BUILDING_DORM_SINGLE_SOURCE', '单人宿舍恢复需要完整同版技能及心情来源', 501)
    return result, rules


@dataclass(frozen=True)
class Lane:
    level: int
    positions: tuple
    providers: tuple = ()
    target: str | None = None


@dataclass(frozen=True)
class Board:
    lanes: tuple

    def definition(self):
        return {slot: {'level': lane.level, 'positions': list(lane.positions),
            'providers': list(lane.providers), 'target': lane.target} for slot, lane in self.lanes}


def members(data, frame, qualifications):
    catalog, _ = source(data)
    if type(qualifications) is not dict or set(qualifications) != set(frame['workers']):
        raise bad()
    result = {}
    for ident, worker in frame['workers'].items():
        value = qualifications[ident]
        if type(value) is not dict or set(value) != {'phase', 'level'}:
            raise bad()
        catalog.active(worker['char_id'], **value)
        result[ident] = {'char_id': worker['char_id'], **value}
    return result


def _identity(ident, known):
    if (type(ident) is not str or not ident.isascii() or not ident.isdigit()
            or str(int(ident)) != ident or not 1 <= int(ident) <= 2_147_483_647 or ident not in known):
        raise bad()


def unpack(data, value, known):
    catalog, rules = source(data)
    if type(value) is not dict or type(known) is not dict:
        raise bad()
    if any(type(slot) is not str for slot in value):
        raise bad()
    for ident, qualified in known.items():
        _identity(ident, known)
        if type(qualified) is not dict or set(qualified) != {'char_id', 'phase', 'level'}:
            raise bad()
        catalog.active(qualified['char_id'], phase=qualified['phase'], level=qualified['level'])
    lanes, occupied = [], set()
    for slot, raw in sorted(value.items()):
        if (type(slot) is not str or not slot or len(slot) > 32 or type(raw) is not dict
                or set(raw) != {'level', 'positions', 'providers', 'target'}
                or type(raw['level']) is not int or not 1 <= raw['level'] <= len(rules.capacities['DORMITORY'])
                or type(raw['positions']) is not list or type(raw['providers']) is not list):
            raise bad()
        positions = raw['positions']
        if len(positions) != rules.capacities['DORMITORY'][raw['level'] - 1]:
            raise bad()
        for ident in positions:
            if ident is not None:
                _identity(ident, known)
                if ident in occupied:
                    raise bad()
                occupied.add(ident)
        providers = raw['providers']
        for ident in providers:
            _identity(ident, known)
            if ident not in positions:
                raise bad()
        if len(providers) != len(set(providers)):
            raise bad()
        target = raw['target']
        if target is not None:
            _identity(target, known)
            if not providers or target not in positions or target == providers[0]:
                raise bad()
        lanes.append((slot, Lane(raw['level'], tuple(positions), tuple(providers), target)))
    return Board(tuple(lanes))


def layout(data, frame):
    _, rules = source(data)
    result = {}
    for slot, room in frame['rooms'].items():
        if room['kind'] == 'DORMITORY':
            result[slot] = Lane(room['level'], (None,) * rules.capacities['DORMITORY'][room['level'] - 1])
    for ident, worker in frame['workers'].items():
        if worker['slot_id'] in result:
            slot = worker['slot_id']
            lane = result[slot]
            positions = list(lane.positions)
            positions[worker['index']] = ident
            result[slot] = replace(lane, positions=tuple(positions))
    return result


def _providers(catalog, lane, known):
    result = {}
    for ident in lane.positions:
        if ident is None:
            continue
        selected = [buff for buff in catalog.active(known[ident]['char_id'],
            phase=known[ident]['phase'], level=known[ident]['level']) if buff in catalog.rules]
        if len(selected) > 1:
            raise DomainError('BUILDING_DORM_SINGLE_GROUP_UNVERIFIED', '同一干员的多组单人恢复尚缺独立优先依据', 501)
        if selected:
            result[ident] = catalog.rules[selected[0]]
    return result


def _refresh(data, lanes, frame, known, *, reentered=frozenset()):
    catalog, rules = source(data)
    result = {}
    for slot, lane in lanes.items():
        candidates = _providers(catalog, lane, known)
        retained = tuple(ident for ident in lane.providers if ident in candidates and ident not in reentered)
        order = retained + tuple(ident for ident in lane.positions if ident in candidates and ident not in retained)
        target = lane.target
        if (not order or not lane.providers or order[0] != lane.providers[0]
                or target in reentered or target not in lane.positions or target == order[0]
                or target is not None and frame['workers'][target]['ap'] >= rules.characters[known[target]['char_id']]['maximum_ap']):
            target = None
        if order and target is None:
            eligible = [(frame['workers'][ident]['ap'], index, ident) for index, ident in enumerate(lane.positions)
                if ident is not None and ident != order[0]
                and frame['workers'][ident]['ap'] < rules.characters[known[ident]['char_id']]['maximum_ap']]
            target = min(eligible)[2] if eligible else None
        result[slot] = replace(lane, providers=order, target=target)
    return result


def initial(data, frame, qualifications):
    _, rules = source(data)
    frame = morale.normalise(rules, frame)
    known = members(data, frame, qualifications)
    return Board(tuple(sorted(_refresh(data, layout(data, frame), frame, known).items())))


def validate(data, frame, qualifications, board):
    catalog, rules = source(data)
    frame = morale.normalise(rules, frame)
    known = members(data, frame, qualifications)
    if type(board) is not Board:
        raise bad()
    checked = unpack(data, board.definition(), known)
    actual, expected = dict(checked.lanes), layout(data, frame)
    if set(actual) != set(expected):
        raise bad()
    for slot, lane in actual.items():
        if (lane.level != expected[slot].level or lane.positions != expected[slot].positions
                or set(lane.providers) != set(_providers(catalog, lane, known))):
            raise bad()
    return checked


def normalize(data, frame, qualifications, board):
    board = validate(data, frame, qualifications, board)
    known = members(data, frame, qualifications)
    return Board(tuple(sorted(_refresh(data, dict(board.lanes), frame, known).items())))


def _transition(data, lanes, target, destination, frame, known):
    if set(lanes) != set(target):
        raise bad()
    if destination is not None:
        if destination not in target:
            raise bad()
        desired = target[destination].positions
        for index, incoming in enumerate(desired):
            outgoing = lanes[destination].positions[index]
            if outgoing == incoming:
                continue
            reentered = {ident for ident in (outgoing, incoming) if ident is not None}
            for slot, lane in list(lanes.items()):
                positions = tuple(None if ident == incoming and incoming is not None
                    or slot == destination and at == index else ident for at, ident in enumerate(lane.positions))
                lanes[slot] = replace(lane, positions=positions)
            positions = list(lanes[destination].positions)
            positions[index] = incoming
            lanes[destination] = replace(lanes[destination], positions=tuple(positions))
            lanes = _refresh(data, lanes, frame, known, reentered=reentered)
    else:
        # Non-dorm assignments can only remove workers from dormant rooms.
        for slot, lane in list(lanes.items()):
            desired = target[slot].positions
            if any(ident is not None and ident != lane.positions[index] for index, ident in enumerate(desired)):
                raise bad()
            removed = {ident for index, ident in enumerate(lane.positions) if ident is not None and desired[index] != ident}
            lanes[slot] = replace(lane, positions=desired)
            lanes = _refresh(data, lanes, frame, known, reentered=removed)
    if any(lanes[slot].positions != lane.positions for slot, lane in target.items()):
        raise bad()
    return lanes


def rebind(data, frame, qualifications, board, *, steps=()):
    """Replay validated stationing layouts in journal order, then final inputs."""
    _, rules = source(data)
    frame = morale.normalise(rules, frame)
    known = members(data, frame, qualifications)
    board = unpack(data, board.definition(), known)
    target = layout(data, frame)
    previous = dict(board.lanes)
    lanes = {}
    for slot, room in target.items():
        old = previous.get(slot, room)
        if any(ident is not None for ident in old.positions[len(room.positions):]):
            raise bad()
        lanes[slot] = replace(old, level=room.level,
            positions=(old.positions + (None,) * len(room.positions))[:len(room.positions)])
    for step in steps:
        if (type(step) is not dict or set(step) != {'source_slot', 'layout', 'members'}
                or type(step['layout']) is not dict or type(step['source_slot']) is not str):
            raise bad()
        intermediate = {}
        for slot, room in target.items():
            raw = step['layout'].get(slot, [])
            if type(raw) is not list or len(raw) > len(room.positions):
                raise bad()
            ids = []
            for ident in raw:
                if type(ident) is not int or ident != -1 and str(ident) not in known:
                    raise bad()
                ids.append(None if ident == -1 else str(ident))
            intermediate[slot] = replace(room, positions=tuple(ids) + (None,) * (len(room.positions) - len(ids)))
        qualified = dict(known)
        if type(step['members']) is not dict:
            raise bad()
        for ident, value in step['members'].items():
            if ident not in known or type(value) is not dict or value.get('char_id') != known[ident]['char_id']:
                raise bad()
            qualified[ident] = {key: value[key] for key in ('char_id', 'phase', 'level')}
        lanes = _transition(data, lanes, intermediate,
            step['source_slot'] if step['source_slot'] in intermediate else None, frame, qualified)
    destinations = [slot for slot, room in target.items()
        if any(ident is not None and ident != lanes[slot].positions[index] for index, ident in enumerate(room.positions))]
    if len(destinations) > 1:
        raise DomainError('BUILDING_DORM_SINGLE_STAFF_JOURNAL_REQUIRED', '多个宿舍同时变更需要完整有序的进驻来源', 409)
    lanes = _transition(data, lanes, target, destinations[0] if destinations else None, frame, known)
    return Board(tuple(sorted(_refresh(data, lanes, frame, known).items())))


def quote(data, frame, qualifications, board):
    board = validate(data, frame, qualifications, board)
    catalog, rules = source(data)
    known = members(data, frame, qualifications)
    unit, delta, single = Fraction(rules.display_factor, 3600), {}, {}
    for slot, lane in board.lanes:
        offers = _providers(catalog, lane, known)
        for ident, rule in offers.items():
            delta[ident] = delta.get(ident, Fraction(0)) + rule.own * unit
        amount = offers[lane.providers[0]].other if lane.providers and lane.target is not None else Fraction(0)
        if lane.target is not None:
            delta[lane.target] = delta.get(lane.target, Fraction(0)) + amount * unit
        single[slot] = (lane.target, amount)
    return MappingProxyType(delta), MappingProxyType(single)


def cut(data, frame, board, rates, remaining):
    _, rules = source(data)
    for _, lane in board.lanes:
        ident = lane.target
        if ident is not None and rates[ident] > 0:
            maximum = rules.characters[frame['workers'][ident]['char_id']]['maximum_ap']
            if frame['workers'][ident]['ap'] < maximum:
                remaining = min(remaining, (maximum - frame['workers'][ident]['ap']) / rates[ident])
    return remaining
