"""Version-bound character-pool choices used before ordinary AutoChess games.

This source does not create a match, grant a character or interpret DIY/assist
ownership. It leaves the existing LOCAL-training catalog identity unchanged.
"""

import json
from dataclasses import dataclass
from types import MappingProxyType

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value

POLICY = "cn-2.7.71-autochess-owned-pool-v1"
SCHEMA = "autochess-owned-pool-source-v1"
ROW_KEYS = {"backupCharId", "backupCharPotRank", "backupCharSkillIndex", "backupCharUniEquipId", "backupTmplId",
    "charId", "chessId", "chessLevel", "chessType", "defaultSkillIndex", "defaultUniEquipId", "goldenChessId",
    "isHidden", "shopLevelSortId", "tmplId"}


def _id(value, *, nullable=False):
    if nullable and value is None:
        return None
    if type(value) is not str or not 1 <= len(value) <= 128 or any(char.isspace() for char in value):
        raise ValueError("卫戍棋子池标识为空或含未支持空白")
    return value


def _int(value, low=0, high=2_000_000_000):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("卫戍棋子池整数来源非法")
    return value


def _phase(value):
    if type(value) is not str or not value.startswith("PHASE_") or not value[6:].isdigit():
        raise ValueError("卫戍棋子固定精英阶段非法")
    return _int(int(value[6:]), 0, 32)


def _skills(character, status):
    phase, level = _phase(status["evolvePhase"]), _int(status["charLevel"], 1)
    result = []
    for index, row in enumerate(character["skills"]):
        _id(row["skillId"])
        condition = row["unlockCond"]
        required = (_phase(condition["phase"]), _int(condition["level"], 1))
        if (phase, level) >= required:
            result.append(index)
    return tuple(result)


@dataclass(frozen=True)
class PoolSlot:
    id: str
    kind: str
    char_id: str | None
    template_id: str | None
    golden_id: str
    skills: tuple[int, ...]
    default_skill: int
    default_module: str | None
    hidden: bool


@dataclass(frozen=True, init=False)
class AutoChessPoolCatalog:
    data_hash: str
    training_catalog_hash: str
    hash: str
    seasons: object
    _windows: object
    cultivation: tuple[tuple[int, int, str], ...]
    _definition: str

    def __init__(self, training, activity, characters):
        grouped = activity["activity"]["AUTOCHESS_SEASON"]
        if type(grouped) is not dict or set(grouped) != set(training.seasons):
            raise ValueError("卫戍棋子池与已匹配赛季集合不同")
        common = activity["autoChessData"]
        growth, cultivation = [], []
        for row in common["cultivateEffectList"]:
            key = (_phase(row["evolvePhase"]), _int(row["charLevel"], 1))
            effect = _id(row["effectId"])
            _int(row["cultivateNum"], 1)
            for field in ("atkPer", "defPer", "hpPer"):
                _int(row[field])
            if key in [entry[:2] for entry in growth]:
                raise ValueError("卫戍棋子养成条件重复")
            growth.append((*key, effect))
            cultivation.append(row)
        if not growth:
            raise ValueError("卫戍棋子缺少明确养成来源")
        compiled, sources = {}, {}
        for activity_id, raw in grouped.items():
            season = training.season(activity_id)
            rows = raw["charShopChessDatas"]
            definitions = raw["charChessDataDict"]
            lookup = raw["chessNormalIdLookupDict"]
            if type(rows) is not dict or not rows or type(definitions) is not dict or type(lookup) is not dict:
                raise ValueError("卫戍棋子池需要完整普通/金色棋子来源")
            slots, selected = {}, {}
            for chess_id, row in rows.items():
                _id(chess_id)
                if type(row) is not dict or set(row) != ROW_KEYS or row["chessId"] != chess_id:
                    raise ValueError("卫戍棋子池字段集或主键不同")
                kind = row["chessType"]
                if kind not in {"NORMAL", "PRESET", "DIY"} or type(row["isHidden"]) is not bool:
                    raise ValueError("卫戍棋子池类型或隐藏字段尚未匹配")
                character, template = _id(row["charId"], nullable=True), _id(row["tmplId"], nullable=True)
                backup = _id(row["backupCharId"], nullable=True)
                backup_template = _id(row["backupTmplId"], nullable=True)
                if any(value not in characters for value in (character, template, backup, backup_template) if value is not None):
                    raise ValueError("卫戍棋子池角色或形态引用缺失")
                if kind != "DIY" and (character is None or backup is None):
                    raise ValueError("普通和预置棋子需要明确本体与后备角色")
                if kind == "DIY" and (character is not None or template is not None):
                    raise ValueError("自选棋子不能隐式采用指定本体")
                _int(row["backupCharPotRank"])
                _int(row["backupCharSkillIndex"])
                _id(row["backupCharUniEquipId"], nullable=True)
                _int(row["chessLevel"], 1)
                # The frozen second season uses -1 for an undisplayed row.
                # Preserve that source value; it is not a missing sort index.
                _int(row["shopLevelSortId"], -1)
                default = _int(row["defaultSkillIndex"])
                module = _id(row["defaultUniEquipId"], nullable=True)
                golden = _id(row["goldenChessId"])
                normal, upgraded = definitions.get(chess_id), definitions.get(golden)
                if (type(normal) is not dict or type(upgraded) is not dict
                        or normal["chessId"] != chess_id or upgraded["chessId"] != golden
                        or normal["isGolden"] is not False or upgraded["isGolden"] is not True
                        or normal["upgradeChessId"] != golden or upgraded["upgradeChessId"] is not None
                        or lookup.get(chess_id) != chess_id or lookup.get(golden) != chess_id):
                    raise ValueError("卫戍普通/金色棋子及基础映射不一致")
                _int(normal["upgradeNum"], 1)
                if type(upgraded["upgradeNum"]) is not int or upgraded["upgradeNum"] != 0:
                    raise ValueError("金色棋子不能继续按普通升级来源处理")
                skills = _skills(characters[template or character], normal["status"]) if character is not None else ()
                if character is not None and default not in skills:
                    raise ValueError("默认技能不满足本棋子的固定战斗状态")
                slots[chess_id] = PoolSlot(chess_id, kind, character, template, golden, skills, default, module, row["isHidden"])
                selected[chess_id] = {"shop": row, "normal": normal, "golden": upgraded, "skills": skills}
            compiled[activity_id] = MappingProxyType(slots)
            sources[activity_id] = {"start": season.start, "end": season.end, "slots": selected}
        definition = {"schema": SCHEMA, "policy": POLICY, "data_hash": training.data_hash,
            "training_catalog_hash": training.hash, "cultivation": cultivation, "seasons": sources}
        encoded = json.dumps(definition, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for key, value in {"data_hash": training.data_hash, "training_catalog_hash": training.hash,
            "hash": fingerprint(definition), "seasons": MappingProxyType(compiled),
            "_windows": MappingProxyType({key: (row["start"], row["end"]) for key, row in sources.items()}),
            "cultivation": tuple(sorted(growth, reverse=True)), "_definition": encoded}.items():
            object.__setattr__(self, key, value)

    def definition(self):
        return json.loads(self._definition)

    def slot(self, activity_id, chess_id):
        if type(activity_id) is not str or activity_id not in self.seasons:
            raise DomainError("AUTOCHESS_POOL_SEASON", "棋子池赛季不在当前来源中", 404)
        if type(chess_id) is not str or chess_id not in self.seasons[activity_id]:
            raise DomainError("AUTOCHESS_POOL_CHESS", "棋子不在本季基础棋子池中", 404)
        return self.seasons[activity_id][chess_id]

    def owned_plan(self, activity_id, chess_id, at):
        slot = self.slot(activity_id, chess_id)
        if type(at) is not int or not 0 <= at <= MAX_TIMESTAMP:
            raise DomainError("AUTOCHESS_POOL_TIME", "棋子池操作需要有效的整数时刻", 409)
        start, end = self._windows[activity_id]
        if not start <= at < end:
            raise DomainError("AUTOCHESS_SEASON_CLOSED", "棋子池配置需要在本季游玩窗口内", 409)
        if slot.kind != "NORMAL" or slot.hidden:
            raise DomainError("AUTOCHESS_POOL_VARIANT_UNSUPPORTED", "该预置、自选或隐藏棋子的部署尚需独立消费者", 501)
        return {"schema": SCHEMA, "policy": POLICY, "data_hash": self.data_hash, "source_hash": self.hash,
            "activity_id": activity_id, "chess_id": chess_id, "char_id": slot.char_id,
            "template_id": slot.template_id, "skill_indices": list(slot.skills),
            "default_skill": slot.default_skill, "default_module": slot.default_module,
            "start": start, "end": end}

    def load_owned_plan(self, value):
        try:
            expected = self.owned_plan(value["activity_id"], value["chess_id"], value["start"])
            if not same_json_value(value, expected):
                raise ValueError("棋子池部署来源与完整版本不符")
            return expected
        except (DomainError, KeyError, TypeError, ValueError) as error:
            raise DomainError("AUTOCHESS_POOL_SOURCE", "已保存棋子池部署来源不匹配", 503) from error

    def cultivation_effect(self, phase, level):
        if type(phase) is not int or type(level) is not int or phase < 0 or level < 1:
            raise DomainError("AUTOCHESS_POOL_GROWTH", "永久干员养成状态非法", 503)
        for required_phase, required_level, effect in self.cultivation:
            if (phase, level) >= (required_phase, required_level):
                return effect
        raise DomainError("AUTOCHESS_POOL_GROWTH", "干员养成未匹配任何已知效果", 503)


def validate_available(training, activity, characters):
    if training is None:
        return None
    seasons = activity["activity"]["AUTOCHESS_SEASON"]
    # Old metadata-only sources have no pool consumer. A partly present pool
    # is an invalid source, not a reason to fill missing rows with defaults.
    if ("cultivateEffectList" not in activity["autoChessData"]
            and all("charShopChessDatas" not in row for row in seasons.values())):
        return None
    return AutoChessPoolCatalog(training, activity, characters)


def catalog(data):
    if data is None or data.autochess_catalog is None:
        return None
    return validate_available(data.autochess_catalog, data.table("activity_table"), data.characters)
