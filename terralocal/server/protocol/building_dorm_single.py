"""Frozen single-target DTO fields from the same projected v17 AP trajectory."""
from fractions import Fraction

from terralocal.server.domain import building_dorm_single_clock as clock
from terralocal.server.domain import building_dorm_single_state as dorm
from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_cursor as cursor
from terralocal.server.domain import building_morale_math as maths
from terralocal.server.domain import building_skill_state as skills

WIRE_POLICY = {'target': 'decimal-owned-instance-key-string-native-unverified',
    'value': 'raw-AP-per-second-matching-character-changeScale',
    'rounding': 'existing-nearest-ties-towards-positive-infinity',
    'all': 'whole-room-skill-recovery-excluding-base-comfort-and-personal-terms',
    'native_verified': False}
_UNSET = object()


def snapshot(ctx, *, projected=_UNSET):
    if projected is _UNSET:
        last, root = morale.history(ctx)
        if last is None or not dorm.enabled(last.definition.get('production')):
            return None
        point, frame = cursor.read(ctx, last, root)
        projected = cursor.project(ctx.data, last, frame, max(0, ctx.now - point.observed_at), point.production)
    if projected is None or not dorm.enabled(projected.production):
        return None
    result = projected
    _, binding = skills.unpack(ctx.data, result.production)
    board = dorm.clock_inputs(ctx.data, result.frame, skills._dorm(result.production), binding['qualifications'])
    qualified = {ident: {key: member[key] for key in ('phase', 'level')}
        for ident, member in binding['qualifications'].items()}
    _, single = clock.quote(ctx.data, result.frame, qualified, board)
    bonus = skills.bonuses(ctx.data, result.frame, result.production)
    unit = Fraction(ctx.data.building_morale_rules.display_factor, 3600)
    return {slot: {'buff': {'apCost': {
        'all': maths.wire_rate_compat(bonus.dorm_all_recovery.get(slot, 0) * unit),
        'single': {'target': target, 'value': maths.wire_rate_compat(amount * unit)}}}}
        for slot, (target, amount) in single.items()}
