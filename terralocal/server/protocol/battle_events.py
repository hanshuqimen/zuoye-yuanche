"""Decode only the owned battle's selected extraBattleInfo literal keys.

The frozen snapshot field is extraBattleInfo; extraBattleInfoStats is runtime
storage and is never a wire fallback. ListDict and object shapes are explicit
local codec policies, not a claim that a native packet was captured.
"""

from terralocal.server.domain.battle_events import CODEC, BattleEvents, literal, matches
from terralocal.server.domain.battle_usage import MAX_ROWS
from terralocal.server.domain.errors import DomainError


def decode_events(stats, keys, *, codec=CODEC):
    try:
        if type(stats) is not dict:
            raise ValueError("Invalid battle statistics")
        source = stats.get("extraBattleInfo")
        if source is None:
            return BattleEvents(keys, None, codec)
        if type(source) is dict:
            rows = list(source.items())
        elif type(source) is list:
            rows = []
            for row in source:
                if type(row) is not dict or set(row) != {"Key", "Value"}:
                    raise ValueError("Invalid event row")
                rows.append((row["Key"], row["Value"]))
        else:
            raise ValueError("Invalid event pool")
        if len(rows) > MAX_ROWS:
            raise ValueError("Excessive event rows")
        seen, selected = set(), []
        for key, count in rows:
            literal(key)
            if key in seen or type(count) is not int or not -(2**31) <= count < 2**31:
                raise ValueError("Duplicate or invalid event counter")
            seen.add(key)
            if any(matches(key, selector, codec) for selector in keys):
                selected.append((key, count))
        return BattleEvents(keys, tuple(selected), codec)
    except (ValueError, TypeError, KeyError):
        raise DomainError("INVALID_BATTLE_EVENT_STATS", "战斗事件计数无效，尚未提交结算") from None
