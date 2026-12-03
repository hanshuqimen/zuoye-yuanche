"""Minimal immutable usage facts; decoding and storage grant no mission progress.

Actor identifiers are the client's character/template identifiers, not owned
operator IDs. A future mission evaluator must bind them to the saved formation,
mode and GameData before using them. Unknown pools remain distinct from zero.
"""

import re
from dataclasses import dataclass

from terralocal.server.gamedata.identifiers import is_skill_identifier

CODEC = "cn-android-2.7.71-usage-counters-v1"
MAX_ROWS, MAX_TOTAL = 4096, 100_000  # Local admission budgets, per pool.
CHARACTER_KINDS = frozenset({"SPAWN", "DEAD", "WITHDRAW"})
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _rows(value, *, characters):
    if value is None:
        return None
    if type(value) is not tuple or len(value) > MAX_ROWS:
        raise ValueError("Invalid usage counter pool")
    seen, total = set(), 0
    for row in value:
        if type(row) is not tuple or len(row) != 3:
            raise ValueError("Invalid usage counter row")
        actor, kind, count = row
        if (type(actor) is not str or IDENTIFIER.fullmatch(actor) is None
                or type(kind) is not str
                or (kind not in CHARACTER_KINDS if characters else not is_skill_identifier(kind))
                or type(count) is not int or not 0 <= count <= MAX_TOTAL):
            raise ValueError("Invalid usage counter values")
        key = (actor, kind)
        total += count
        if key in seen or total > MAX_TOTAL:
            raise ValueError("Duplicate or excessive usage counters")
        seen.add(key)
    return tuple(sorted(value))


@dataclass(frozen=True)
class BattleUsage:
    characters: tuple[tuple[str, str, int], ...] | None
    skills: tuple[tuple[str, str, int], ...] | None

    def __post_init__(self):
        object.__setattr__(self, "characters", _rows(self.characters, characters=True))
        object.__setattr__(self, "skills", _rows(self.skills, characters=False))

    def canonical(self):
        return {"codec": CODEC,
                "characters": None if self.characters is None else [list(row) for row in self.characters],
                "skills": None if self.skills is None else [list(row) for row in self.skills]}


def restore_usage(value) -> BattleUsage:
    """Validate the complete versioned receipt, without admitting raw telemetry."""
    if type(value) is not dict or set(value) != {"codec", "characters", "skills"} or value["codec"] != CODEC:
        raise ValueError("Invalid usage receipt version or fields")
    pools = []
    for name in ("characters", "skills"):
        rows = value[name]
        if rows is None:
            pools.append(None)
        else:
            if (type(rows) is not list or len(rows) > MAX_ROWS
                    or any(type(row) is not list or len(row) != 3 for row in rows)):
                raise ValueError("Invalid usage receipt pool")
            pools.append(tuple(tuple(row) for row in rows))
    result = BattleUsage(*pools)
    if result.canonical() != value:
        raise ValueError("Usage receipt is not canonical")
    return result
