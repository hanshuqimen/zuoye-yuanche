"""Validate the pinned simple source-only output log configuration.

M77546 matches sourceId exactly; M77545 uses a nonempty alias first, then
configured selectors. Only the observed source-only rows are admitted here.
Unimplemented selectors fail import rather than receiving guessed keys.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

PREFIX = "OUTPUT_DAMAGE_TOTAL,"
_ACTOR = re.compile(r"(?:char|token)_[A-Za-z0-9_-]{1,154}")
_FIELDS = frozenset({"description", "sourceId", "sourceMode", "enemyId", "enemyApplyWay", "projectileName",
                     "abilityName", "enemyLevelType", "enemyTag", "logAlias"})


@dataclass(frozen=True, init=False)
class OutputDamageLogs:
    keys_by_actor: Mapping[str, str]

    def __init__(self, table, characters, missions=None):
        category = table.get("OUTPUT_DAMAGE_TOTAL") if type(table) is dict else None
        if (type(category) is not dict or set(category) != {"data"} or type(category["data"]) is not list
                or len(category["data"]) > 4096):
            raise ValueError("额外伤害日志目录缺失或非法")
        keys = {}
        for row in category["data"]:
            if type(row) is not dict or set(row) != _FIELDS:
                raise ValueError("额外伤害日志字段未适配")
            actor = row["sourceId"]
            if (type(actor) is not str or _ACTOR.fullmatch(actor) is None or actor not in characters
                    or actor in keys or type(characters[actor]) is not dict):
                raise ValueError("额外伤害日志来源重复或不存在")
            if (row["description"] is not None and (type(row["description"]) is not str or len(row["description"]) > 4096)
                    or any(row[k] is not None for k in _FIELDS - {"sourceId", "description"})):
                raise ValueError("额外伤害日志的别名或其他选择器尚未适配")
            keys[actor] = PREFIX + actor
        if missions is not None:
            for mission in missions.missions.values():
                if mission.template == "EquipmentDamageTotalWithToken" and any(a not in keys for a in mission.values["actors"]):
                    raise ValueError("模组召唤物伤害任务缺少匹配日志来源")
        object.__setattr__(self, "keys_by_actor", MappingProxyType(keys))

    def keys_for(self, actors):
        if (type(actors) is not tuple or not 1 <= len(actors) <= 24
                or any(type(a) is not str for a in actors) or len(set(actors)) != len(actors)
                or any(a not in self.keys_by_actor for a in actors)):
            raise ValueError("额外伤害日志的选择来源不完整")
        return tuple(self.keys_by_actor[a] for a in actors)
