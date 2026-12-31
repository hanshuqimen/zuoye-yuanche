"""Frozen visible NORMAL/PRESET defaults, distinct from permanent ownership.

Fallback skins use the resource's declared phase-zero built-in map and the
minimum declared cultivation effect. These are explicit local initialization
policies; native visual acceptance remains separate from source admission.
"""

import json
from dataclasses import dataclass
from types import MappingProxyType

from terralocal.server.gamedata.autochess_pool import _skills
from terralocal.server.gamedata.repository import fingerprint

POLICY = "cn-2.7.71-visible-autochess-initial-pool-v1"


@dataclass(frozen=True)
class InitialSlot:
    id: str
    kind: str
    char_id: str
    default_skill: int
    default_module: str | None
    builtin: object


@dataclass(frozen=True, init=False)
class AutoChessInitialPoolCatalog:
    data_hash: str
    pool_hash: str
    hash: str
    seasons: object

    def __init__(self, pool, characters, skins, equipment):
        rows = pool.definition()["seasons"]
        result, consumed = {}, {}
        base_effect = pool.cultivation_effect(0, 1)
        for activity_id, slots in pool.seasons.items():
            result[activity_id], consumed[activity_id] = {}, {}
            for chess_id, slot in slots.items():
                if slot.hidden or slot.kind == "DIY":
                    continue
                row = rows[activity_id]["slots"][chess_id]["shop"]
                if row["tmplId"] is not None or row["backupTmplId"] is not None:
                    raise ValueError("初始棋子池形态尚需独立来源消费者")
                if slot.kind == "PRESET" and row["charId"] != row["backupCharId"]:
                    raise ValueError("固定预置本体与后备角色不同，不能猜初始选择")
                backup = row["backupCharId"]
                status = rows[activity_id]["slots"][chess_id]["normal"]["status"]
                if row["backupCharSkillIndex"] not in _skills(characters[backup], status):
                    raise ValueError("后备技能不属于本棋子固定状态")
                skin_id = skins["buildinEvolveMap"][backup]["0"]
                skin = skins["charSkins"][skin_id]
                if (skin["skinId"] != skin_id or skin["charId"] != backup
                        or skin["isBuySkin"] is not False or skin.get("tmplId") not in (None, backup)):
                    raise ValueError("初始后备外观没有同角色默认来源")
                modules = {}
                for char_id, module_id in ((row["charId"], row["defaultUniEquipId"]),
                        (backup, row["backupCharUniEquipId"])):
                    if module_id is None:
                        continue
                    module = equipment["equipDict"][module_id]
                    if (module["uniEquipId"] != module_id or module["charId"] != char_id
                            or module.get("tmplId") not in (None, char_id)):
                        raise ValueError("初始棋子模组与明确来源角色不匹配")
                    modules[module_id] = module
                if type(row["backupCharPotRank"]) is not int or row["backupCharPotRank"] not in range(6):
                    raise ValueError("初始后备潜能非法")
                wire = {"chessId": chess_id, "charId": backup, "tmplId": None,
                    "diyBackupChessId": None, "cultivateEffect": base_effect,
                    "currentEquip": row["backupCharUniEquipId"], "skin": skin_id,
                    "type": 4 if slot.kind == "PRESET" else 1, "potentialRank": row["backupCharPotRank"],
                    "skillIndex": row["backupCharSkillIndex"], "assistInfo": None}
                result[activity_id][chess_id] = InitialSlot(chess_id, slot.kind, slot.char_id,
                    slot.default_skill, slot.default_module, MappingProxyType(wire))
                consumed[activity_id][chess_id] = {"builtin": wire, "skin": skin,
                    "modules": modules, "own_default_skill": slot.default_skill, "own_default_module": slot.default_module}
        # Round-trip freezes mutable input dictionaries before computing the
        # object identity; this is not a file checksum or a download check.
        definition = json.loads(json.dumps({"policy": POLICY, "data_hash": pool.data_hash,
            "pool_hash": pool.hash, "seasons": consumed}, sort_keys=True, ensure_ascii=False))
        object.__setattr__(self, "data_hash", pool.data_hash)
        object.__setattr__(self, "pool_hash", pool.hash)
        object.__setattr__(self, "hash", fingerprint(definition))
        object.__setattr__(self, "seasons", MappingProxyType({key: MappingProxyType(value) for key, value in result.items()}))


def catalog(data):
    pool = getattr(data, "autochess_pool_catalog", None)
    if pool is None:
        return None
    return AutoChessInitialPoolCatalog(pool, data.characters, data.table("skin_table"), data.table("uniequip_table"))
