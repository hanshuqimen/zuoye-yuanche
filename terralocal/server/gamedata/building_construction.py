"""Clear, version-bound construction definitions; queries never authorize a mutation.

Transport slots use a different category from their automatic room definitions.
Missing transport unlock rows are preserved as missing, not fabricated as NONE.
"""
import copy
import re
from collections import Counter

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint

_ID = re.compile(r"[A-Za-z0-9_#.-]{1,128}")
_MARKERS = {"controlSlotId", "initMaxLabor", "laborRecoverTime", "roomUnlockConds"}
_TRANSPORT = {"CORRIDOR", "ELEVATOR"}
# FUNCTIONAL is a room-type aggregate, not the narrower FUNCTION slot category.
# Keep this rule immutable: new room types require a separately evidenced rule.
_FUNCTIONAL_MEMBERS = {"DORMITORY": "CUSTOM", "HIRE": "FUNCTION", "MANUFACTURE": "OUTPUT",
    "MEETING": "FUNCTION", "POWER": "OUTPUT", "TRADING": "OUTPUT", "TRAINING": "FUNCTION",
    "WORKSHOP": "FUNCTION"}
_FUNCTIONAL_EXCLUDED = {"CONTROL": "SPECIAL", "CORRIDOR": "SPECIAL", "ELEVATOR": "SPECIAL",
    "PRIVATE": "CUSTOM_P"}


def _integer(value, minimum=0, maximum=2_000_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("建造目录整数越界或类型不符")
    return value


def _identity(value):
    if type(value) is not str or not _ID.fullmatch(value):
        raise ValueError("建造目录标识非法")
    return value


def _object(value):
    if type(value) is not dict:
        raise ValueError("建造目录应为对象")
    return value


def _number_keys(value, start, count):
    if set(_object(value)) != {str(n) for n in range(start, start + count)}:
        raise ValueError("建造目录数量阶梯缺失、超出范围或不是规范整数")


def _size(value, *, minimum=1):
    value = _object(value)
    if set(value) != {"col", "row"}:
        raise ValueError("建造目录尺寸或坐标字段不符")
    return tuple(_integer(value[key], minimum, 1_000_000) for key in ("col", "row"))


def _costs(value, items):
    if type(value) is not list or len(value) > 64:
        raise ValueError("建造材料列表非法")
    seen = set()
    for row in value:
        if type(row) is not dict or set(row) != {"id", "type", "count"}:
            raise ValueError("建造材料字段不符")
        ident = _identity(row["id"])
        if ident in seen or ident not in items or row["type"] != items[ident]["itemType"]:
            raise ValueError("建造材料重复或物品类型引用不符")
        _integer(row["count"], 1)
        seen.add(ident)


class ConstructionCatalog:
    def __init__(self, table, items, *, data_hash, layout_id="v0"):
        try:
            self._load(copy.deepcopy(_object(table)), _object(items), layout_id)
        except (KeyError, TypeError) as error:
            raise ValueError("建造目录缺少必要字段或引用") from error
        if type(data_hash) is not str or not data_hash:
            raise ValueError("建造目录缺少数据版本身份")
        self.data_hash, self.layout_id = data_hash, layout_id
        # Domain definition identity, not a hash of any file or downloaded bytes.
        self.hash = fingerprint({"schema": "construction-definitions-v1", "data_hash": data_hash,
            "layout": self._layout, "rooms": self._rooms, "conditions": self._conditions,
            "control_slot": self.control_slot_id, "initial_capacity": self.initial_capacity,
            "labor_recover_time": self.labor_recover_time})

    def _load(self, table, items, layout_id):
        self._rooms = _object(table["rooms"])
        if not self._rooms or "CONTROL" not in self._rooms:
            raise ValueError("建造目录缺少控制中枢")
        for ident, room in self._rooms.items():
            if _object(room)["id"] != _identity(ident):
                raise ValueError("房间身份不一致")
            _identity(room["category"])
            _size(room["size"])
            limit = _integer(room["maxCount"], -1, 1024)
            if limit == 0 or (limit == -1 and ident not in _TRANSPORT):
                raise ValueError("未知房间无限数量定义")
            if type(room["canLevelDown"]) is not bool:
                raise ValueError("房间降级标志必须为布尔值")
            phases = room["phases"]
            if type(phases) is not list or not 1 <= len(phases) <= 32:
                raise ValueError("房间阶段列表非法")
            for phase in phases:
                cost = _object(_object(phase)["buildCost"])
                _costs(cost["items"], items)
                _integer(cost["labor"])
                _integer(cost["time"])
                _integer(phase["electricity"], -2_000_000_000)
                _integer(phase["maxStationedNum"], 0, 128)
                _identity(phase["unlockCondId"])
        if self._rooms["CONTROL"]["maxCount"] != 1:
            raise ValueError("控制中枢必须唯一")

        self._conditions = _object(table["roomUnlockConds"])
        referenced = set()
        for ident, room in self._rooms.items():
            for phase in room["phases"]:
                key = phase["unlockCondId"]
                if key not in self._conditions:
                    if ident in _TRANSPORT and room["maxCount"] == -1:
                        continue  # Explicitly unavailable for ordinary build authorization.
                    raise ValueError("房间解锁条件引用缺失")
                referenced.add(key)
                condition = _object(self._conditions[key])
                if condition["id"] != key:
                    raise ValueError("房间解锁条件身份不一致")
                numbers = _object(condition["number"])
                if ident in _TRANSPORT:
                    if numbers:
                        raise ValueError("未支持交通房间的实例解锁数量规则")
                else:
                    _number_keys(numbers, 1, room["maxCount"])
                for requirement in numbers.values():
                    self._validate_requirement(requirement)
        if referenced != self._conditions.keys():
            raise ValueError("建造目录存在无房间引用的解锁条件")

        self._layout = _object(table["layouts"])[layout_id]
        if _object(self._layout)["id"] != layout_id:
            raise ValueError("基建布局身份不一致")
        self._slots, self._storeys = _object(self._layout["slots"]), _object(self._layout["storeys"])
        if not self._slots or not self._storeys:
            raise ValueError("基建布局舱位或楼层为空")
        for ident, floor in self._storeys.items():
            if _object(floor)["id"] != _identity(ident) or floor["type"] not in {"UPGROUND", "DOWNGROUND"}:
                raise ValueError("基建楼层身份或类型不符")
            _integer(floor["unlockControlLevel"], 1, len(self._rooms["CONTROL"]["phases"]))
            _integer(floor["yOffset"])
        self.control_slot_id = _identity(table["controlSlotId"])
        self.initial_capacity = _integer(table["initMaxLabor"])
        self.labor_recover_time = _integer(table["laborRecoverTime"], 1)
        families = Counter()
        for ident, slot in self._slots.items():
            if _object(slot)["id"] != _identity(ident):
                raise ValueError("基建舱位身份不一致")
            _identity(slot["category"])
            _size(slot["size"])
            _size(slot["offset"], minimum=0)
            _integer(slot["costLabor"])
            _integer(slot["provideLabor"])
            floor = slot["storeyId"]
            if type(floor) is not str or (floor != "" and floor not in self._storeys):
                raise ValueError("基建舱位楼层引用缺失")
            families[_identity(slot["cleanCostId"])] += 1
            if not any(self._fits(slot, kind) for kind in self._rooms):
                raise ValueError("基建舱位没有类别及尺寸匹配的房间")
        if self.control_slot_id not in self._slots or not self._fits(self._slots[self.control_slot_id], "CONTROL"):
            raise ValueError("控制中枢舱位不匹配")
        if "meetingSlotId" in table and (table["meetingSlotId"] not in self._slots
                or "MEETING" not in self._rooms or not self._fits(self._slots[table["meetingSlotId"]], "MEETING")):
            raise ValueError("会客室舱位不匹配")
        self._clean_costs = _object(self._layout["cleanCosts"])
        if families.keys() != self._clean_costs.keys():
            raise ValueError("舱位清理类型与材料阶梯不匹配")
        for ident, count in families.items():
            row = _object(self._clean_costs[ident])
            if row["id"] != ident:
                raise ValueError("清理费用身份不一致")
            _number_keys(row["number"], 0, count)
            for cost in row["number"].values():
                _costs(_object(cost)["items"], items)

    def _validate_requirement(self, value):
        value = _object(value)
        if set(value) != {"type", "count", "level"}:
            raise ValueError("房间前置条件字段不符")
        kind = value["type"]
        if kind == "NONE":
            if _integer(value["count"]) != 0 or _integer(value["level"]) != 0:
                raise ValueError("NONE前置不能带非零数量或等级")
        elif kind in self._rooms or kind == "FUNCTIONAL":
            maximum = (len(self._rooms[kind]["phases"]) if kind in self._rooms
                       else max(len(room["phases"]) for room in self._rooms.values()))
            _integer(value["count"], 1, 1024)
            _integer(value["level"], 1, maximum)
        else:
            raise ValueError("房间前置引用未知类型")

    def _fits(self, slot, kind):
        room = self._rooms[kind]
        category = kind if kind in _TRANSPORT else room["category"]
        return slot["category"] == category and slot["size"] == room["size"]

    def _slot(self, slot_id):
        if type(slot_id) is not str or slot_id not in self._slots:
            raise DomainError("BUILDING_SLOT_INVALID", "舱位不在当前匹配布局中", 409)
        return self._slots[slot_id]

    def _cleaned(self, slot_ids):
        if type(slot_ids) not in {list, tuple, set, frozenset}:
            raise DomainError("BUILDING_SLOTS_INVALID", "已清理舱位必须为明确标识集合", 409)
        result = set()
        for ident in slot_ids:
            self._slot(ident)
            if ident in result:
                raise DomainError("BUILDING_SLOTS_INVALID", "已清理舱位重复", 409)
            result.add(ident)
        return result

    @property
    def slot_ids(self):
        return tuple(sorted(self._slots))

    @property
    def room_ids(self):
        return tuple(sorted(self._rooms))

    def slot(self, slot_id):
        return copy.deepcopy(self._slot(slot_id))

    def storey(self, slot_id):
        """An explicit empty storey ID remains absent; geometry does not assign one."""
        floor = self._slot(slot_id)["storeyId"]
        return copy.deepcopy(self._storeys[floor]) if floor else None

    def compatible_rooms(self, slot_id):
        slot = self._slot(slot_id)
        return tuple(sorted(kind for kind in self._rooms if self._fits(slot, kind)))

    def clean(self, slot_id, cleaned_slots):
        """Price only: connectivity, unlocks and balance must be checked by the service."""
        slot, cleaned = self._slot(slot_id), self._cleaned(cleaned_slots)
        if slot_id in cleaned:
            raise DomainError("BUILDING_SLOT_ALREADY_CLEAN", "舱位已经清理", 409)
        family = slot["cleanCostId"]
        index = sum(self._slots[ident]["cleanCostId"] == family for ident in cleaned)
        return {"slot_id": slot_id, "clean_cost_id": family, "index": index,
            "items": copy.deepcopy(self._clean_costs[family]["number"][str(index)]["items"]),
            "labor": slot["costLabor"], "capacity_added": slot["provideLabor"],
            "storey_id": slot["storeyId"], "catalog_hash": self.hash, "data_hash": self.data_hash}

    def capacity(self, cleaned_slots):
        """Drone capacity only; does not infer the initial balance or give drones."""
        return self.initial_capacity + sum(self._slots[ident]["provideLabor"] for ident in self._cleaned(cleaned_slots))

    def room(self, slot_id, room_id, level, *, instance_number=1):
        slot = self._slot(slot_id)
        if type(room_id) is not str or room_id not in self._rooms or not self._fits(slot, room_id):
            raise DomainError("BUILDING_ROOM_INVALID", "房间类别或尺寸与舱位不匹配", 409)
        room = self._rooms[room_id]
        if (type(level) is not int or not 1 <= level <= len(room["phases"])
                or type(instance_number) is not int or instance_number < 1
                or (room["maxCount"] != -1 and instance_number > room["maxCount"])):
            raise DomainError("BUILDING_ROOM_INVALID", "房间阶段或实例数量不在匹配数据中", 409)
        phase = room["phases"][level - 1]
        numbers = self._conditions.get(phase["unlockCondId"])
        requirement = numbers["number"][str(instance_number)] if room_id not in _TRANSPORT else None
        return {"slot_id": slot_id, "room_id": room_id, "level": level, "instance_number": instance_number,
            "max_count": room["maxCount"], "can_downgrade": room["canLevelDown"],
            "items": copy.deepcopy(phase["buildCost"]["items"]), "labor": phase["buildCost"]["labor"],
            "duration": phase["buildCost"]["time"], "electricity": phase["electricity"],
            "max_stationed": phase["maxStationedNum"], "unlock_id": phase["unlockCondId"],
            "requirement": copy.deepcopy(requirement),
            "requirement_status": "defined" if requirement is not None else "transport_not_defined",
            "catalog_hash": self.hash, "data_hash": self.data_hash}

    def _placements(self, placements):
        if type(placements) is not dict:
            raise DomainError("BUILDING_ROOMS_INVALID", "已建房间必须按舱位明确给出", 409)
        result, counts = [], Counter()
        for slot_id, room in placements.items():
            if type(room) is not dict or set(room) != {"room_id", "level"}:
                raise DomainError("BUILDING_ROOMS_INVALID", "已建房间身份或等级字段不符", 409)
            definition = self.room(slot_id, room["room_id"], room["level"])
            result.append(definition)
            counts[definition["room_id"]] += 1
        for kind, count in counts.items():
            if self._rooms[kind]["maxCount"] != -1 and count > self._rooms[kind]["maxCount"]:
                raise DomainError("BUILDING_ROOM_LIMIT", "已建房间超过匹配数据的数量上限", 409)
        return result

    def power(self, placements):
        values = [room["electricity"] for room in self._placements(placements)]
        generation, consumption = sum(max(0, n) for n in values), sum(max(0, -n) for n in values)
        return {"generation": generation, "consumption": consumption, "available": generation - consumption}

    def functional_rule(self):
        """An explicit compatibility rule; unknown types are not silently counted."""
        categories = {**_FUNCTIONAL_MEMBERS, **_FUNCTIONAL_EXCLUDED}
        if any(kind not in categories or room["category"] != categories[kind]
               for kind, room in self._rooms.items()):
            raise DomainError("BUILDING_PREREQUISITE_UNVERIFIED", "新增房间或类别尚无匹配的功能设施统计规则", 501)
        return {"schema": "building-functional-rooms-v1", "members": sorted(_FUNCTIONAL_MEMBERS),
            "excluded": sorted(_FUNCTIONAL_EXCLUDED)}

    def requirement_met(self, slot_id, room_id, level, placements, *, instance_number=1):
        definition = self.room(slot_id, room_id, level, instance_number=instance_number)
        rooms = self._placements(placements)
        condition = definition["requirement"]
        if condition is None:
            raise DomainError("BUILDING_PREREQUISITE_UNVERIFIED", "此类建造前置的统计或自动房间规则尚未核实", 501)
        kinds = (set(self.functional_rule()["members"]) if condition["type"] == "FUNCTIONAL"
                 else {condition["type"]})
        return (condition["type"] == "NONE" or sum(room["room_id"] in kinds
            and room["level"] >= condition["level"] for room in rooms) >= condition["count"])


def validate_table(table, items, *, data_hash="construction-validation-only"):
    """Partial tables used by other features do not advertise construction support."""
    if type(table) is not dict:
        raise ValueError("building_data应为对象")
    if not _MARKERS.intersection(table):
        return None
    return ConstructionCatalog(table, items, data_hash=data_hash)


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    return validate_table(data.table("building_data"), data.table("item_table")["items"], data_hash=data.manifest["hash"])
