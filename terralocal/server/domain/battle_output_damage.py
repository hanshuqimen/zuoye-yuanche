"""Selected OUTPUT_DAMAGE_TOTAL logs, separate from unsigned event counters.

M66438 rounds each source's signed output total to Int32, then M66439 adds
it to its configured task key. This type preserves that transmitted fact.
Ownership, matching log configuration and mission credit belong to admission.
"""

import re
from dataclasses import dataclass

CODEC = "cn-android-2.7.71-selected-output-damage-logs-v1"
PREFIX = "OUTPUT_DAMAGE_TOTAL,"
MAX_KEYS = 24
_KEY = re.compile(r"OUTPUT_DAMAGE_TOTAL,(?:char|token)_[A-Za-z0-9_-]{1,154}")


@dataclass(frozen=True)
class BattleOutputDamage:
    keys: tuple[str, ...]
    values: tuple[tuple[str, int], ...] | None

    def __post_init__(self):
        if (type(self.keys) is not tuple or not 1 <= len(self.keys) <= MAX_KEYS
                or any(type(k) is not str or _KEY.fullmatch(k) is None for k in self.keys)
                or self.keys != tuple(sorted(set(self.keys)))):
            raise ValueError("Invalid output damage log selection")
        if self.values is None:
            return
        if type(self.values) is not tuple or len(self.values) > len(self.keys):
            raise ValueError("Invalid output damage log rows")
        seen = []
        for row in self.values:
            if (type(row) is not tuple or len(row) != 2 or type(row[0]) is not str or row[0] not in self.keys
                    or type(row[1]) is not int or not -(2**31) <= row[1] < 2**31):
                raise ValueError("Invalid signed output damage log")
            seen.append(row[0])
        if tuple(seen) != tuple(sorted(set(seen))):
            raise ValueError("Duplicate or unsorted output damage logs")

    def canonical(self):
        return {"codec": CODEC, "keys": list(self.keys),
                "values": None if self.values is None else [list(row) for row in self.values]}


def restore_output_damage(value):
    if (type(value) is not dict or set(value) != {"codec", "keys", "values"} or value["codec"] != CODEC
            or type(value["keys"]) is not list or value["values"] is not None and type(value["values"]) is not list):
        raise ValueError("Invalid output damage receipt")
    rows = value["values"]
    if rows is not None and (len(rows) > MAX_KEYS or any(type(row) is not list or len(row) != 2 for row in rows)):
        raise ValueError("Invalid saved output damage rows")
    result = BattleOutputDamage(tuple(value["keys"]), None if rows is None else tuple(tuple(row) for row in rows))
    if result.canonical() != value:
        raise ValueError("Noncanonical output damage receipt")
    return result
