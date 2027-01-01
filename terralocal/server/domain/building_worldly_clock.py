"""Directional AP-band calculation views; probes never become saved balances."""
from fractions import Fraction

from terralocal.server.domain import building_control_recovery as control
from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain.errors import DomainError

POLICY = {"schema": "worldly-exact-band-clock-v1", "clock": "exact-rational-no-time-stepping",
    "band_boundary": "directional-right-limit-at-exact-source-threshold",
    "balance": "physical-frame-only-no-probe-or-epsilon-credit", "native_verified": False}


def thresholds(catalog):
    result = set()
    for rule in catalog.rules.values():
        index = {"LOW_CONTROL": 1, "HIGH_INFORMATION": 1, "SWITCH": 0}.get(rule.kind)
        if index is not None:
            result.add(rule.values[index] * catalog.ordinary.display_factor)
    return tuple(sorted(result))


def view(data, frame, compose, *, training_enabled=False):
    rules = data.building_morale_rules
    calculation, bonuses = control.view(rules, frame, compose, training_enabled=training_enabled)
    rates = morale.base_rates(rules, calculation, training_enabled=training_enabled)
    for ident, delta in bonuses.ap_rate_delta.items():
        rates[ident] += delta
    bands = thresholds(data.building_worldly_catalog)
    updates = {}
    # The older activation helper observes only > fatigue. Keep its probe in
    # the first Worldly band too; unusual authored AP caps must not jump bands.
    for ident, worker in frame['workers'].items():
        if worker['ap'] == rules.tired_threshold and calculation['workers'][ident]['ap'] > worker['ap']:
            maximum = rules.characters[worker['char_id']]['maximum_ap']
            ceiling = min((band for band in bands if band > worker['ap']), default=maximum)
            updates[ident] = (worker['ap'] + min(ceiling, maximum)) / 2
    for ident, worker in frame['workers'].items():
        room = frame['rooms'].get(worker['slot_id'])
        if room is None or room['kind'] != 'CONTROL' or room['status'] != 'WORKING' or worker['ap'] not in bands:
            continue
        value = worker['ap']
        maximum = rules.characters[worker['char_id']]['maximum_ap']
        if rates[ident] > 0 and value < maximum:
            ceiling = min((band for band in bands if band > value), default=maximum)
            updates[ident] = (value + min(ceiling, maximum)) / 2
        elif rates[ident] < 0 and value > rules.tired_threshold:
            floor = max((band for band in bands if band < value), default=rules.tired_threshold)
            updates[ident] = (value + max(floor, rules.tired_threshold)) / 2
    if not updates:
        return calculation, bonuses
    changed = {'rooms': calculation['rooms'], 'workers': {ident: dict(worker) for ident, worker in calculation['workers'].items()}}
    for ident, value in updates.items():
        changed['workers'][ident]['ap'] = Fraction(value)
    after = compose(changed)
    new_rates = morale.base_rates(rules, changed, training_enabled=training_enabled)
    # The frozen bands only change points/information, never CONTROL AP rates.
    # Reject a future source that violates this premise instead of oscillating.
    if any(new_rates[ident] + after.ap_rate_delta[ident] != rates[ident]
            for ident, worker in frame['workers'].items()
            if frame['rooms'].get(worker['slot_id'], {}).get('kind') == 'CONTROL'):
        raise DomainError('BUILDING_WORLDLY_BAND_REGIME_UNVERIFIED', '心情分支改变了控制室方向，尚缺稳定切换合同', 501)
    return changed, after


def cut(data, frame, rates, duration):
    for ident, worker in frame['workers'].items():
        room = frame['rooms'].get(worker['slot_id'])
        if room is None or room['kind'] != 'CONTROL' or room['status'] != 'WORKING':
            continue
        for band in thresholds(data.building_worldly_catalog):
            if band > data.building_morale_rules.characters[worker['char_id']]['maximum_ap']:
                continue
            difference = band - worker['ap']
            if rates[ident] and difference * rates[ident] > 0:
                duration = min(duration, difference / rates[ident])
    return duration
