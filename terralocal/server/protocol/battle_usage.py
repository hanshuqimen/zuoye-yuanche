"""Selected frozen BattleStats pools, consumed after owned-battle admission.

M66437 copies charStats/skillTrigStats into the snapshot. M66416 writes the
template-or-character identifier and skill ID to the latter counter key.
The collection shape follows the same ListCounterPool used by charStats.
No access/hash/package, anti-cheat data or arbitrary extra statistics are kept.
"""

from terralocal.server.domain.battle_usage import MAX_ROWS, BattleUsage
from terralocal.server.domain.errors import DomainError
from terralocal.server.protocol.rogue_battle_codec import decode_char_stats


def invalid_usage():
    return DomainError("INVALID_BATTLE_USAGE_STATS", "战斗使用计数无效，尚未提交结算")


def decode_usage(stats) -> BattleUsage:
    if type(stats) is not dict:
        raise invalid_usage()
    try:
        characters = decode_char_stats(stats)
        source = stats.get("skillTrigStats")
        skills = None
        if source is not None:
            if type(source) is not list or len(source) > MAX_ROWS:
                raise ValueError()
            rows = []
            for row in source:
                if type(row) is not dict or set(row) != {"Key", "Value"}:
                    raise ValueError()
                key = row["Key"]
                if type(key) is not dict or set(key) != {"charId", "skillId"}:
                    raise ValueError()
                rows.append((key["charId"], key["skillId"], row["Value"]))
            skills = tuple(rows)
        return BattleUsage(None if characters is None else tuple(
            (row.char_id, row.kind, row.value) for row in characters.rows), skills)
    except (ValueError, TypeError, KeyError, DomainError):
        raise invalid_usage() from None
