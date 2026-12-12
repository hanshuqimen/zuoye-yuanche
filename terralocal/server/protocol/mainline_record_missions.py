"""Read the existing EnemyStatKey pool after owned battle/task admission."""

from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.mainline_record_missions import ReachExitFacts
from terralocal.server.protocol.crisis_v2_counters import _enemies


def decode_exit_facts(stats, rule):
    try:
        if type(stats) is not dict:
            raise ValueError("Invalid statistics")
        enemies = _enemies(stats)
        return ReachExitFacts(None if enemies is None else tuple(
            (row.enemy, row.invalid_kill, row.value) for row in enemies
            if row.kind == "REACH_EXIT" and row.enemy in rule.enemies))
    except (DomainError, ValueError, TypeError, KeyError):
        raise DomainError("INVALID_MAINLINE_MISSION_COUNTERS", "主线任务出口事件计数非法，尚未提交结算") from None
