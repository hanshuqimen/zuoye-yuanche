"""Explicit right-limit control recovery, without changing stored AP balances.

The clear-table group recovery can make working control AP increase. At the
fatigue threshold the next positive interval may activate a worker's effects.
Only a stable strictly positive right limit is admitted; a conflicting on/off
regime is rejected rather than rounded or given an artificial AP increment.
"""

from fractions import Fraction

from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain.errors import DomainError

POLICY = {
    'schema': 'r6-positive-control-ap-clock-v1',
    'room': 'CONTROL-only-existing-non-control-positive-work-rejection-unchanged',
    'maximum_stationed_control_workers': 5,
    'activation': 'stable-positive-right-limit-at-exact-tired-threshold',
    'calculation_view': 'strict-predicate-probe-only-never-written-or-added-to-balances',
    'ambiguous_on_off_regime': 'reject-no-epsilon-no-free-AP-no-zero-rate-substitution',
    'upper_bound': 'exact-existing-AP-cap-no-banked-overflow',
    'native_algorithm_verified': False,
}


def view(rules, frame, compose, *, training_enabled=False):
    """Return the interval's calculation view and effects; frame is untouched."""
    members = {ident for ident, worker in frame['workers'].items()
        if (room := frame['rooms'].get(worker['slot_id'])) is not None and room['kind'] == 'CONTROL'}
    if len(members) > POLICY['maximum_stationed_control_workers']:
        raise DomainError('BUILDING_R6_CONTROL_CAPACITY_UNVERIFIED', '当前控制室人数超出已绑定恢复范围', 501)
    working = {ident for ident in members if frame['rooms'][frame['workers'][ident]['slot_id']]['status'] == 'WORKING'}
    calculation, promoted = frame, set()
    for _ in range(len(working) + 1):
        bonuses = compose(calculation)
        rates = morale.base_rates(rules, calculation, training_enabled=training_enabled)
        for ident, delta in bonuses.ap_rate_delta.items():
            rates[ident] += delta
        additional = {ident for ident in working - promoted
            if frame['workers'][ident]['ap'] == rules.tired_threshold and rates[ident] > 0
            and rules.characters[frame['workers'][ident]['char_id']]['maximum_ap'] > rules.tired_threshold}
        if not additional:
            if any(rates[ident] <= 0 for ident in promoted):
                raise DomainError('BUILDING_R6_CONTROL_BOUNDARY_UNVERIFIED', '疲劳边界的激活与恢复相互冲突，不能猜测切换或补充心情', 501)
            return calculation, bonuses
        promoted.update(additional)
        calculation = {'rooms': frame['rooms'], 'workers': {ident: dict(worker) for ident, worker in frame['workers'].items()}}
        for ident in promoted:
            maximum = rules.characters[calculation['workers'][ident]['char_id']]['maximum_ap']
            # Only > threshold is observed by the effects/base-rate predicates.
            # No consumer integrates or saves this probe's balance.
            calculation['workers'][ident]['ap'] = Fraction(rules.tired_threshold + maximum, 2)
    raise DomainError('BUILDING_R6_CONTROL_BOUNDARY_UNVERIFIED', '控制室恢复边界未取得有限激活进展', 501)
