"""Immutable selected module event counters, separate from usage codec v1.

Budgets and accepted collection representations are local admission policies.
Only keys frozen by the owned battle are retained. Missing pools stay unknown.
"""

import re
from dataclasses import dataclass

from terralocal.server.domain.battle_usage import MAX_ROWS, MAX_TOTAL

CODEC = "cn-android-2.7.71-module-events-v1"
CODEC_V2 = "cn-android-2.7.71-module-events-v2"
CODECS = frozenset({CODEC, CODEC_V2})
BIND_SELECTOR = "SIMPLE,*,output_unmovable"
ENTITY_ID = re.compile(r"[A-Za-z0-9_-]{1,160}")


def literal(value):
    if (type(value) is not str or not 1 <= len(value) <= 512
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError("Invalid event key")
    return value


def matches(key, selector, codec):
    if codec != CODEC_V2 or selector != BIND_SELECTOR:
        return key == selector
    parts = key.split(",")
    # Only this pinned table selector has wildcard semantics. A literal '*'
    # or the no-target ',,' writer is not a per-entity bind observation.
    return (len(parts) == 3 and parts[0] == "SIMPLE" and parts[2] == "output_unmovable"
            and ENTITY_ID.fullmatch(parts[1]) is not None)


@dataclass(frozen=True)
class BattleEvents:
    keys: tuple[str, ...]
    values: tuple[tuple[str, int], ...] | None
    codec: str = CODEC

    def __post_init__(self):
        if (type(self.codec) is not str or self.codec not in CODECS
                or type(self.keys) is not tuple or not 1 <= len(self.keys) <= MAX_ROWS
                or any(literal(k) != k for k in self.keys)
                or self.keys != tuple(sorted(set(self.keys)))):
            raise ValueError("Invalid admitted event keys")
        if self.values is None:
            return
        if type(self.values) is not tuple or len(self.values) > MAX_ROWS:
            raise ValueError("Invalid selected event pool")
        seen, total = set(), 0
        for row in self.values:
            if type(row) is not tuple or len(row) != 2:
                raise ValueError("Invalid event fact")
            key, count = row
            literal(key)
            if (not any(matches(key, selected, self.codec) for selected in self.keys)
                    or key in seen or type(count) is not int or not 0 <= count <= MAX_TOTAL):
                raise ValueError("Invalid selected event count")
            total += count
            seen.add(key)
        if total > MAX_TOTAL:
            raise ValueError("Excessive selected event total")
        object.__setattr__(self, "values", tuple(sorted(self.values)))

    def canonical(self):
        return {"codec": self.codec, "keys": list(self.keys),
                "values": None if self.values is None else [list(row) for row in self.values]}


def restore_events(value):
    if (type(value) is not dict or set(value) != {"codec", "keys", "values"}
            or type(value["codec"]) is not str or value["codec"] not in CODECS
            or type(value["keys"]) is not list):
        raise ValueError("Invalid event receipt")
    rows = value["values"]
    if rows is not None and (type(rows) is not list or len(rows) > MAX_ROWS
            or any(type(row) is not list or len(row) != 2 for row in rows)):
        raise ValueError("Invalid saved event pool")
    result = BattleEvents(tuple(value["keys"]), None if rows is None else tuple(tuple(row) for row in rows), value["codec"])
    if result.canonical() != value:
        raise ValueError("Noncanonical event receipt")
    return result
