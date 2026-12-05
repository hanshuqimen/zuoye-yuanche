"""Immutable selected module event counters, separate from usage codec v1.

Budgets and accepted collection representations are local admission policies.
Only keys frozen by the owned battle are retained. Missing pools stay unknown.
"""

from dataclasses import dataclass

from terralocal.server.domain.battle_usage import MAX_ROWS, MAX_TOTAL

CODEC = "cn-android-2.7.71-module-events-v1"


def literal(value):
    if (type(value) is not str or not 1 <= len(value) <= 512
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError("Invalid event key")
    return value


@dataclass(frozen=True)
class BattleEvents:
    keys: tuple[str, ...]
    values: tuple[tuple[str, int], ...] | None

    def __post_init__(self):
        if (type(self.keys) is not tuple or not 1 <= len(self.keys) <= MAX_ROWS
                or any(literal(k) != k for k in self.keys)
                or self.keys != tuple(sorted(set(self.keys)))):
            raise ValueError("Invalid admitted event keys")
        if self.values is None:
            return
        if type(self.values) is not tuple or len(self.values) > len(self.keys):
            raise ValueError("Invalid selected event pool")
        seen, total = set(), 0
        for row in self.values:
            if type(row) is not tuple or len(row) != 2:
                raise ValueError("Invalid event fact")
            key, count = row
            if key not in self.keys or key in seen or type(count) is not int or not 0 <= count <= MAX_TOTAL:
                raise ValueError("Invalid selected event count")
            total += count
            seen.add(key)
        if total > MAX_TOTAL:
            raise ValueError("Excessive selected event total")
        object.__setattr__(self, "values", tuple(sorted(self.values)))

    def canonical(self):
        return {"codec": CODEC, "keys": list(self.keys),
                "values": None if self.values is None else [list(row) for row in self.values]}


def restore_events(value):
    if (type(value) is not dict or set(value) != {"codec", "keys", "values"} or value["codec"] != CODEC
            or type(value["keys"]) is not list):
        raise ValueError("Invalid event receipt")
    rows = value["values"]
    if rows is not None and (type(rows) is not list or len(rows) > MAX_ROWS
            or any(type(row) is not list or len(row) != 2 for row in rows)):
        raise ValueError("Invalid saved event pool")
    result = BattleEvents(tuple(value["keys"]), None if rows is None else tuple(tuple(row) for row in rows))
    if result.canonical() != value:
        raise ValueError("Noncanonical event receipt")
    return result
