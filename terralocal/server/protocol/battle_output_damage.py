"""Only admitted signed output-damage keys from the snapshot extraBattleInfo."""

from terralocal.server.domain.battle_output_damage import BattleOutputDamage
from terralocal.server.domain.battle_usage import MAX_ROWS
from terralocal.server.domain.errors import DomainError


def decode_output_damage(stats, keys):
    try:
        if type(stats) is not dict or type(keys) is not tuple:
            raise ValueError()
        selection = tuple(sorted(keys))
        BattleOutputDamage(selection, None)
        if "extraBattleInfo" not in stats or stats["extraBattleInfo"] is None:
            return BattleOutputDamage(selection, None)
        pool = stats["extraBattleInfo"]
        if type(pool) not in (dict, list) or len(pool) > MAX_ROWS:
            raise ValueError()
        result = {}
        for pair in pool.items() if type(pool) is dict else pool:
            if type(pool) is dict:
                key, value = pair
            else:
                if type(pair) is not dict or set(pair) != {"Key", "Value"}:
                    raise ValueError()
                key, value = pair["Key"], pair["Value"]
            if type(key) is not str:
                raise ValueError()
            if key not in selection:
                continue
            if key in result:
                raise ValueError()
            result[key] = value
        return BattleOutputDamage(selection, tuple(sorted(result.items())))
    except (ValueError, TypeError, OverflowError):
        raise DomainError("INVALID_OUTPUT_DAMAGE_STATS", "额外伤害日志无效，尚未提交结算") from None
