"""Versioned clear training data; no room, buff or worker defaults are invented."""
import copy

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint


def _integer(value, minimum=0, maximum=2_000_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("训练目录整数超出支持范围")
    return value


class TrainingCatalog:
    def __init__(self, data):
        table = data.table("building_data")
        room, phases = table["rooms"]["TRAINING"], table["trainingData"]["phases"]
        if (room.get("id") != "TRAINING" or room.get("maxCount") != 1
                or type(phases) is not list or not 1 <= len(phases) <= 3
                or type(room.get("phases")) is not list or len(room["phases"]) != len(phases)):
            raise ValueError("训练室身份、唯一性或阶段定义不匹配")
        self.limits = tuple(_integer(p["specSkillLvlLimit"], 1, 3) for p in phases)
        if list(self.limits) != sorted(set(self.limits)):
            raise ValueError("训练室专精等级上限应逐级增加")
        if any(_integer(p["maxStationedNum"], 1, 12) != 2 for p in room["phases"]):
            raise ValueError("训练室进驻位不是已匹配的学员/协助两位")
        self.slots = {}
        layouts = table.get("layouts")
        if type(layouts) is not dict or "v0" not in layouts:
            raise ValueError("训练室缺少已支持的v0布局")
        for ident, slot in layouts["v0"]["slots"].items():
            if slot.get("category") == room["category"] and slot.get("size") == room["size"]:
                if slot.get("id") != ident:
                    raise ValueError("训练室舱位身份不一致")
                self.slots[ident] = copy.deepcopy(slot)
        if not self.slots:
            raise ValueError("已匹配布局没有训练室类别/尺寸舱位")
        self.data, self.data_hash = data, data.manifest["hash"]
        self.hash = fingerprint({"data_hash": self.data_hash, "room": room, "training": table["trainingData"], "slots": self.slots})

    def room(self, slot_id, level):
        if slot_id not in self.slots or type(level) is not int or not 1 <= level <= len(self.limits):
            raise DomainError("TRAINING_ROOM_INVALID", "训练室舱位或等级不在匹配数据中", 409)
        return {"slot_id": slot_id, "level": level, "specialization_limit": self.limits[level - 1],
                "catalog_hash": self.hash, "data_hash": self.data_hash}

    def skill(self, char_id, skill_index, initial_level):
        character = self.data.character(char_id)
        skills = character["skills"]
        if (type(skill_index) is not int or not 0 <= skill_index < len(skills)
                or type(initial_level) is not int or not 0 <= initial_level < 3):
            raise DomainError("TRAINING_SKILL_INVALID", "训练技能或当前专精等级无效", 409)
        skill = skills[skill_index]
        costs = skill.get("levelUpCostCond") or []
        if initial_level >= len(costs):
            raise DomainError("TRAINING_MAX_MASTERY", "此技能没有下一级专精训练", 409)
        source = copy.deepcopy(costs[initial_level])
        try:
            seconds = _integer(source["lvlUpTime"], 1, 7 * 86400)
            condition = source["unlockCond"]
            phase = condition["phase"]
            if type(phase) is str and phase in {"PHASE_0", "PHASE_1", "PHASE_2"}:
                phase = int(phase[-1])
            phase = _integer(phase, 0, len(character["phases"]) - 1)
            _integer(condition["level"], 1, character["phases"][phase]["maxLevel"])
            items = source["levelUpCost"]
            if type(items) is not list or not items or len(items) > 32:
                raise ValueError("专精材料定义为空或过长")
            seen = set()
            for item in items:
                if (type(item) is not dict or set(item) != {"id", "type", "count"} or type(item["id"]) is not str
                        or item["id"] in seen or item["type"] != self.data.item(item["id"])["itemType"]
                        or item["type"] not in {"MATERIAL", "GOLD"}):
                    raise ValueError("专精材料身份、类型或重复引用无效")
                _integer(item["count"], 1)
                seen.add(item["id"])
        except (ValueError, KeyError, TypeError, DomainError) as error:
            raise DomainError("TRAINING_DEFINITION_INVALID", "当前技能的专精材料或时间无法核实", 503) from error
        return {"char_id": char_id, "skill_id": skill["skillId"], "skill_index": skill_index,
                "initial_level": initial_level, "target_level": initial_level + 1,
                "duration": seconds, "source": source, "data_hash": self.data_hash, "catalog_hash": self.hash}


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    table = data.table("building_data")
    if "trainingData" not in table and "TRAINING" not in table.get("rooms", {}):
        return None
    try:
        return TrainingCatalog(data)
    except (KeyError, TypeError, DomainError) as error:
        raise ValueError("训练室目录缺少匹配字段或引用") from error
