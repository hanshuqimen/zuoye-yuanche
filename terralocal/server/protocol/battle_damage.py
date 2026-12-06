"""Select damage vectors from pinned ordinary charList instance records.

Only indices 4 and 6 are consumed. Snapshots, CharInfo, ranges, EP burst counts,
foreign instances and arbitrary statistics are neither inspected nor retained.
List pairs and string-keyed objects are explicitly accepted local wire forms.
"""

from terralocal.server.domain.battle_damage import BattleDamage, DamageRow, number
from terralocal.server.domain.battle_usage import MAX_ROWS
from terralocal.server.domain.errors import DomainError


def decode_damage(stats, operators):
    try:
        if type(stats) is not dict or type(operators) is not tuple:
            raise ValueError()
        selection = tuple(sorted(operators))
        BattleDamage(selection, None)  # Validate even when the pool is unknown.
        if "charList" not in stats or stats["charList"] is None:
            return BattleDamage(selection, None)
        pool = stats["charList"]
        if type(pool) not in (dict, list) or len(pool) > MAX_ROWS:
            raise ValueError()
        wanted = {str(key): key for key in selection}
        rows, seen = [], set()
        pairs = pool.items() if type(pool) is dict else pool
        for pair in pairs:
            if type(pool) is dict:
                key, value = pair
            else:
                if type(pair) is not dict or set(pair) != {"Key", "Value"}:
                    raise ValueError()
                key, value = pair["Key"], pair["Value"]
            if type(key) is not str:
                raise ValueError()
            if key not in wanted:
                continue
            if key in seen or type(value) is not list or len(value) != 7:
                raise ValueError()
            seen.add(key)
            vectors = []
            for index in (4, 6):
                raw = value[index]
                if raw is not None and (type(raw) is not list or len(raw) != 6):
                    raise ValueError()
                vectors.append(None if raw is None else tuple(number(v) for v in raw))
            rows.append(DamageRow(wanted[key], *vectors))
        return BattleDamage(selection, tuple(sorted(rows, key=lambda row: row.operator_id)))
    except (ValueError, TypeError, OverflowError):
        raise DomainError("INVALID_BATTLE_DAMAGE_STATS", "战斗伤害记录无效，尚未提交结算") from None
