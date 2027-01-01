"""Frozen Worldly Plight dependencies and complete instantaneous directives.

This source does not advance AP, alter a saved trajectory, or grant resource
inventory. A bound clock must consume the reset/highest-recovery directives,
unhandled skills and AP-band boundaries before enabling player use.
"""
import copy
import json
import re
from dataclasses import dataclass, replace
from fractions import Fraction
from types import MappingProxyType

from terralocal.server.domain.building_morale_math import normalise
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_hire import HireRules
from terralocal.server.gamedata.building_morale import MoraleRules
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_staff import STAFF_ROOMS, StaffCatalog
from terralocal.server.gamedata.building_training_skills import ALL, NUMBER, TrainingSkillCatalog, ratio
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value

SCHEMA = "cn-2.7.71-worldly-source-v1"
CONTEXT_SCHEMA = "building-worldly-context-v1"
ROOM_NAMES = {"发电站": "POWER", "制造站": "MANUFACTURE", "贸易站": "TRADING", "人力办公室": "HIRE", "会客室": "MEETING"}
POLICY = {"scope": "complete-instantaneous-worldly-dependencies-not-a-player-consumer",
    "population": "complete-validated-standard-base-placements", "member_AP": "stationed-members-still-count",
    "provider_AP": "above-matched-fatigue-threshold", "tokens": "derived-view-not-spent-inventory",
    "lower_band": "literal-Chinese-yixia-inclusive-at-threshold-pending-native-confirmation",
    "reset": "explicit-directive-requires-independent-bound-AP-consumer",
    "other_recovery": "highest-named-comparison-not-additive-or-all-other-rooms",
    "remaining_effects": "must-be-consumed-separately-never-silently-ignored", "native_verified": False}


def _pattern(text):
    return re.escape(text).replace(r"\#", "(" + NUMBER + ")").replace(r"<\?", "<?")


SPECS = (
    ("LOW_CONTROL", "CONTROL", "进驻控制中枢时，控制中枢内所有干员的心情每小时恢复+#；当自身心情处于#以下时，人间烟火+#", {"cc.bd_b1"}),
    ("HIGH_INFORMATION", "CONTROL", "进驻控制中枢时，自身心情每小时消耗+#；当自身心情大于#时，感知信息+#", {"cc.bd_a1"}),
    ("SWITCH", "CONTROL", "进驻控制中枢时，当自身心情大于#时，人间烟火+#；当自身心情处于#以下时，感知信息+#", {"cc.bd_b1", "cc.bd_a1"}),
    ("RESET", "CONTROL", "进驻控制中枢时，消除当前控制中枢内所有岁干员自身心情消耗的影响", {"cc.g.sui"}),
    ("SUI", "CONTROL", "进驻控制中枢时，自身心情每小时消耗+#；每个岁干员进驻在宿舍和活动室以外的设施则人间烟火+#（最多#名）", {"cc.g.sui", "cc.bd_b1"}),
    ("OTHER_RECOVERY", "CONTROL", "进驻控制中枢时，其他设施内处于工作状态的干员心情每小时恢复+#；同时每有#点人间烟火，则额外+#，（与控制中枢加成有特殊比较规则）", {"cc.c.room2", "cc.bd_b1", "cc.c.sui2_1"}),
    ("DORM_TRADE", "TRADING", "进驻贸易站时，宿舍内每有#名干员则人间烟火+#，同时每有#点人间烟火，则订单获取效率+#%", {"cc.bd_b1"}),
    ("HIRE", "HIRE", "进驻人力办公室时，每个招募位（不包含初始招募位）+#点<?人间烟火", {"cc.bd_b1"}),
    ("TRAIN", "TRAINING", "进驻训练室协助位时，心情每小时消耗+#，每#点人间烟火+#%专精技能训练速度", {"cc.bd_b1"}),
)


@dataclass(frozen=True)
class Rule:
    kind: str
    room: str
    values: tuple[Fraction, ...]

    def definition(self):
        return {"kind": self.kind, "room": self.room, "values": [ratio(value) for value in self.values]}


def _shape(raw):
    if type(raw["efficiency"]) not in (int, float) or Fraction(str(raw["efficiency"])) != 0:
        return None
    description = raw["description"]
    # The frozen HIRE source contains exactly one extra '<' before this tag.
    # Keep its original bytes in the source definition; accept this precise
    # known typo rather than globally stripping malformed markup.
    if raw["roomType"] == "HIRE" and description.count("<<$cc.bd_b1>") == 1:
        description = description.replace("<<$cc.bd_b1>", "<$cc.bd_b1>", 1)
    for kind, room, pattern, refs in SPECS:
        match = re.fullmatch(_pattern(pattern), plain(description) or "")
        if match is None or raw["roomType"] != room:
            continue
        targets = raw["targets"]
        if (set(re.findall(r"<\$([^<>]+)>", raw["description"])) != refs
                or type(targets) is not list or (targets != [] if kind != "TRAIN" else len(targets) != len(ALL) or set(targets) != set(ALL))):
            return None
        values = tuple(Fraction(value) for value in match.groups())
        if any(value < 0 for value in values):
            return None
        if kind == "SWITCH" and values[0] != values[2]:
            raise ValueError("人间烟火双分支门槛不一致")
        integers = {"LOW_CONTROL": (1, 2), "HIGH_INFORMATION": (1, 2), "SWITCH": (0, 1, 2, 3),
            "SUI": (1, 2), "OTHER_RECOVERY": (1,), "DORM_TRADE": (0, 1, 2), "HIRE": (0,), "TRAIN": (1,)}
        if any(values[index].denominator != 1 or values[index] <= 0 for index in integers.get(kind, ())):
            raise ValueError("人间烟火点数、人数或门槛不为明确正整数")
        if kind == "DORM_TRADE" and values[0] != 1:
            raise ValueError("宿舍人数分组取整尚无匹配来源")
        return Rule(kind, room, values)
    return None


def _term(terms, ident, name):
    row = terms.get(ident)
    if type(row) is not dict or row.get("termId") != ident or row.get("termName") != name or type(row.get("description")) is not str:
        raise ValueError("人间烟火术语身份或完整说明不匹配")
    return copy.deepcopy(row)


def _names(terms, ident, name, prefix, characters, placeable):
    row = _term(terms, ident, name)
    text = plain(row["description"])
    if not text.startswith(prefix) or "\n" in text[len(prefix):]:
        raise ValueError("人间烟火术语不是明确名称枚举")
    labels = text[len(prefix):].split("、")
    resolved = {}
    for label in labels:
        matches = [ident for ident in placeable if characters[ident].get("name") == label
            and characters[ident].get("isNotObtainable") is False]
        if not label or label != label.strip() or label in resolved or len(matches) != 1:
            raise ValueError("人间烟火术语成员重复、重名或缺少可进驻角色")
        resolved[label] = matches[0]
    return row, resolved


@dataclass(frozen=True)
class Quote:
    catalog_hash: str
    fireworks: int
    information_delta: int
    producer_points: object
    control_recovery: object
    self_ap_cost: object
    reset_operators: frozenset[str]
    other_recovery_candidates: tuple
    comparison_names: tuple[str, ...]
    other_room_kinds: frozenset[str]
    trading_speed: object
    unconsumed_buffs: tuple


@dataclass(frozen=True)
class Context:
    catalog: object
    _json: str

    def definition(self):
        return json.loads(self._json)

    def inputs(self):
        raw = self.definition()
        frame = raw["frame"]
        for row in frame["workers"].values():
            row["ap"] = Fraction(**row["ap"])
        return frame, raw["qualifications"]

    def quote(self):
        return self.catalog._quote(*self.inputs())

    @property
    def display_factor(self):
        return self.catalog.ordinary.display_factor

    @property
    def tired_threshold(self):
        return self.catalog.ordinary.tired_threshold

    def quote_training(self, instructor, *, trainee_char_id, target_level, running):
        ordinary = self.catalog.ordinary
        profession, branch = ordinary._quote_inputs(instructor, trainee_char_id, target_level, running)
        active = () if instructor is None else ordinary._selected_buffs(instructor["char_id"], phase=instructor["phase"], level=instructor["level"])
        if any(ident not in ordinary.rules and (ident not in self.catalog.rules or self.catalog.rules[ident].kind != "TRAIN") for ident in active):
            raise DomainError("BUILDING_WORLDLY_TRAINING_UNSUPPORTED", "训练助手还有未绑定的完整效果", 501)
        frame, qualified = self.inputs()
        training_rooms = {slot for slot, room in frame["rooms"].items() if room["kind"] == "TRAINING"}
        helpers = [row for row in frame["workers"].values() if row["slot_id"] in training_rooms and row["index"] == 0]
        learners = [row for row in frame["workers"].values() if row["slot_id"] in training_rooms and row["index"] == 1]
        if (len(training_rooms) != 1 or len(learners) != 1 or learners[0]["char_id"] != trainee_char_id
                or (instructor is None) != (len(helpers) == 0)):
            raise DomainError("BUILDING_WORLDLY_CONTEXT", "训练报价必须匹配当前完整双方位置", 409)
        if instructor is not None and not any(row["char_id"] == instructor["char_id"] and row["slot_id"]
                and frame["rooms"][row["slot_id"]]["kind"] == "TRAINING" and row["index"] == 0
                and row["ap"] == instructor["ap"] and qualified[ident] == {key: instructor[key] for key in ("phase", "level")}
                for ident, row in frame["workers"].items()):
            raise DomainError("BUILDING_WORLDLY_CONTEXT", "训练报价没有绑定当前助手位置、心情及资格", 409)
        base = ordinary._quote_rules(instructor, profession, branch, target_level, running, tuple(ident for ident in active if ident in ordinary.rules))
        speed, cost = Fraction(0), Fraction(0)
        if base.effective:
            amount = self.quote().fireworks
            for ident in active:
                if ident in self.catalog.rules:
                    extra, per_points, percent = self.catalog.rules[ident].values
                    speed += (amount // per_points) * percent / 100
                    cost += extra
        return replace(base, catalog_hash=self.catalog.hash, active_buffs=active,
            skill_speed=base.skill_speed + speed, additional_ap_per_hour=base.additional_ap_per_hour + cost)


@dataclass(frozen=True, init=False)
class WorldlyCatalog:
    ordinary: object
    data_hash: str
    hash: str
    rules: object
    sui: frozenset[str]
    providers: frozenset[str]
    other_room_kinds: frozenset[str]
    comparison_names: tuple[str, ...]
    slot_levels: object
    _definition: str
    _assignments: object
    _limits: object
    _morale: object

    def __init__(self, staff, ordinary, morale, hire, terms, characters):
        if (type(staff) is not StaffCatalog or type(ordinary) is not TrainingSkillCatalog
                or type(morale) is not MoraleRules or type(hire) is not HireRules
                or type(terms) is not dict or type(characters) is not dict):
            raise ValueError("人间烟火来源对象缺失或类型不匹配")
        if (ordinary.staff_catalog_hash != staff.hash or morale.data_hash != staff.data_hash
                or ordinary.data_hash != staff.data_hash or hire.data_hash != staff.data_hash
                or morale.display_factor != ordinary.display_factor or morale.tired_threshold != ordinary.tired_threshold
                or set(hire.slot_levels) != {2, 3}):
            raise ValueError("人间烟火需要同版进驻、普通训练、心情和完整公招开槽来源")
        sui_term, sui = _names(terms, "cc.g.sui", "岁", "包含以下干员\n", characters, staff.characters)
        provider_term, providers = _names(terms, "cc.bd_b1", "人间烟火", "可影响巫术结晶相关技能\n由以下干员的基建技能提供\n", characters, staff.characters)
        information = _term(terms, "cc.bd_a1", "感知信息")
        rooms = _term(terms, "cc.c.room2", "其他设施")
        labels = plain(rooms["description"]).removeprefix("包含以下设施\n").split("、")
        if len(labels) != len(set(labels)) or set(labels) != set(ROOM_NAMES):
            raise ValueError("其他设施术语没有匹配的五类明确设施")
        comparison = _term(terms, "cc.c.sui2_1", "特殊比较规则")
        match = re.fullmatch(r"在([^\n]+)提供的其他设施每小时心情恢复值中取最高生效", plain(comparison["description"]))
        if match is None:
            raise ValueError("人间烟火其他设施恢复不是明确的取最高规则")
        names = match[1].split("，")
        if len(names) != len(set(names)) or any(not name for name in names):
            raise ValueError("其他设施恢复比较名称缺失或重复")
        rules = {ident: rule for ident, raw in staff.buffs.items() if (rule := _shape(raw)) is not None}
        if {rule.kind for rule in rules.values()} != {row[0] for row in SPECS}:
            raise ValueError("人间烟火完整提供者、副作用或训练来源缺失")
        assignments = {char: tuple(tuple((row["phase"], row["level"], row["buff_id"], staff.buffs[row["buff_id"]]["roomType"])
            for row in group) for group in source["groups"]) for char, source in staff.characters.items()}
        for char, groups in assignments.items():
            for group in groups:
                for _, _, ident, _ in group:
                    if ident in rules and rules[ident].kind != "TRAIN" and char not in providers.values():
                        raise ValueError("人间烟火提供者没有术语名单依据")
        definition = {"schema": SCHEMA, "data_hash": staff.data_hash, "staff_hash": staff.hash,
            "ordinary_hash": ordinary.hash, "morale_hash": morale.hash, "hire_hash": hire.hash, "policy": POLICY,
            "terms": {"sui": sui_term, "providers": provider_term, "information": information, "rooms": rooms, "comparison": comparison},
            "resolved_sui": sui, "resolved_providers": providers, "comparison_names": names,
            "assignments": assignments, "qualification_limits": staff.level_limits,
            "sources": {ident: staff.buffs[ident] for ident in rules}, "rules": {ident: rule.definition() for ident, rule in rules.items()}}
        raw = json.dumps(definition, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
        for key, value in {"ordinary": ordinary, "data_hash": staff.data_hash, "hash": fingerprint(json.loads(raw)),
                "rules": MappingProxyType(rules), "sui": frozenset(sui.values()), "providers": frozenset(providers.values()),
                "other_room_kinds": frozenset(ROOM_NAMES.values()), "comparison_names": tuple(names),
                "slot_levels": MappingProxyType(dict(hire.slot_levels)), "_definition": raw,
                "_assignments": MappingProxyType(assignments), "_limits": MappingProxyType({key: tuple(value) for key, value in staff.level_limits.items()}),
                "_morale": copy.deepcopy(morale)}.items():
            object.__setattr__(self, key, value)

    def definition(self):
        return json.loads(self._definition)

    def handles_training(self, char_id, *, phase, level):
        return any(ident in self.rules and self.rules[ident].kind == 'TRAIN'
            for ident in self.ordinary._selected_buffs(char_id, phase=phase, level=level))

    def active_buffs(self, char_id, *, phase, level):
        active = self.ordinary._selected_buffs(char_id, phase=phase, level=level)
        if any(ident not in self.ordinary.rules and (ident not in self.rules or self.rules[ident].kind != 'TRAIN') for ident in active):
            raise DomainError('BUILDING_WORLDLY_TRAINING_UNSUPPORTED', '训练助手还有未绑定的完整效果', 501)
        return active

    def active(self, char, phase, level, room=None):
        if type(char) is not str:
            raise DomainError("BUILDING_WORLDLY_QUALIFICATION", "角色标识必须为明确字符串", 409)
        limits = self._limits.get(char)
        if (limits is None or type(phase) is not int or not 0 <= phase < len(limits)
                or type(level) is not int or not 1 <= level <= limits[phase]):
            raise DomainError("BUILDING_WORLDLY_QUALIFICATION", "群体资源资格没有匹配的进驻来源", 409)
        result = []
        for group in self._assignments[char]:
            eligible = [entry for entry in group if entry[:2] <= (phase, level)]
            if eligible and (room is None or eligible[-1][3] == room):
                result.append(eligible[-1][2])
        return tuple(result)

    def bind(self, frame, qualifications):
        frame = normalise(self._morale, frame)
        if type(qualifications) is not dict or set(qualifications) != set(frame["workers"]):
            raise DomainError("BUILDING_WORLDLY_CONTEXT", "资源上下文需要完整基建角色资格", 409)
        if any(row["kind"] not in STAFF_ROOMS for row in frame["rooms"].values()):
            raise DomainError("BUILDING_WORLDLY_ROOM_UNVERIFIED", "新设施类别尚无烟火计数合同", 501)
        stationed = []
        for ident, worker in frame["workers"].items():
            qualified = qualifications[ident]
            if type(qualified) is not dict or set(qualified) != {"phase", "level"}:
                raise DomainError("BUILDING_WORLDLY_CONTEXT", "资源资格必须有明确阶段和等级", 409)
            self.active(worker["char_id"], **qualified)
            if worker["slot_id"]:
                stationed.append(worker["char_id"])
            worker["ap"] = ratio(worker["ap"])
        if len(stationed) != len(set(stationed)):
            raise DomainError("BUILDING_WORLDLY_CONTEXT", "同一角色不能重复计算基建人数", 409)
        raw = {"schema": CONTEXT_SCHEMA, "data_hash": self.data_hash, "catalog_hash": self.hash,
            "frame": frame, "qualifications": qualifications}
        return Context(self, json.dumps(raw, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")))

    def load_context(self, value):
        try:
            if type(value) is not dict or set(value) != {"schema", "data_hash", "catalog_hash", "frame", "qualifications"}:
                raise ValueError("人间烟火上下文字段不匹配")
            frame = copy.deepcopy(value["frame"])
            if type(frame) is not dict or type(frame.get("workers")) is not dict:
                raise ValueError("人间烟火上下文缺少完整位置对象")
            for row in frame["workers"].values():
                raw = row["ap"]
                if type(raw) is not dict or set(raw) != {"numerator", "denominator"} or any(type(value) is not int for value in raw.values()):
                    raise ValueError("心情必须是规范分数")
                row["ap"] = Fraction(**raw)
            context = self.bind(frame, value["qualifications"])
            if not same_json_value(context.definition(), value):
                raise ValueError("人间烟火上下文来源或规范化状态不匹配")
            return context
        except (DomainError, ValueError, KeyError, TypeError, ZeroDivisionError) as error:
            raise DomainError("BUILDING_WORLDLY_CONTEXT_SOURCE", "人间烟火上下文来源或完整帧不匹配", 503) from error

    def _quote(self, frame, qualifications):
        workers, rooms = frame["workers"], frame["rooms"]
        sui_count = sum(row["char_id"] in self.sui and bool(row["slot_id"]) and rooms[row["slot_id"]]["kind"] != "DORMITORY" for row in workers.values())
        dorm_count = sum(bool(row["slot_id"]) and rooms[row["slot_id"]]["kind"] == "DORMITORY" for row in workers.values())
        points, active, unconsumed = {}, [], []
        costs, control, reset = {}, {}, set()
        information = 0
        for ident, worker in workers.items():
            slot = worker["slot_id"]
            if not slot:
                continue
            room = rooms[slot]["kind"]
            for buff in self.active(worker["char_id"], **qualifications[ident], room=room):
                rule = self.rules.get(buff)
                if rule is None:
                    unconsumed.append((ident, buff))
                    continue
                if worker["ap"] <= self.ordinary.tired_threshold:
                    continue
                active.append((ident, buff, slot, rule))
                values, produced = rule.values, 0
                if rule.kind == "LOW_CONTROL":
                    recovery, threshold, amount = values
                    control[slot] = control.get(slot, Fraction(0)) + recovery
                    produced = int(amount) if worker["ap"] <= threshold * self.ordinary.display_factor else 0
                elif rule.kind == "HIGH_INFORMATION":
                    cost, threshold, amount = values
                    costs[ident] = costs.get(ident, Fraction(0)) + cost
                    information += int(amount) if worker["ap"] > threshold * self.ordinary.display_factor else 0
                elif rule.kind == "SWITCH":
                    threshold, amount, _, info = values
                    produced = int(amount) if worker["ap"] > threshold * self.ordinary.display_factor else 0
                    information += int(info) if not produced else 0
                elif rule.kind == "RESET":
                    reset.update(key for key, row in workers.items() if row["slot_id"] == slot and row["char_id"] in self.sui)
                elif rule.kind == "SUI":
                    cost, each, cap = values
                    costs[ident] = costs.get(ident, Fraction(0)) + cost
                    produced = int(each) * min(sui_count, int(cap))
                elif rule.kind == "DORM_TRADE":
                    produced = dorm_count * int(values[1])
                elif rule.kind == "HIRE":
                    produced = int(values[0]) * sum(level <= rooms[slot]["level"] for level in self.slot_levels.values())
                if produced:
                    points[(ident, buff)] = produced
        amount = sum(points.values())
        trade, other = {}, []
        for ident, buff, slot, rule in active:
            if rule.kind == "DORM_TRADE":
                _, _, per, percent = rule.values
                trade[slot] = trade.get(slot, Fraction(0)) + (amount // per) * percent / 100
            elif rule.kind == "OTHER_RECOVERY":
                base, per, extra = rule.values
                other.append((ident, buff, base + (amount // per) * extra))
        return Quote(self.hash, amount, information, MappingProxyType(points), MappingProxyType(control),
            MappingProxyType(costs), frozenset(reset), tuple(other), self.comparison_names, self.other_room_kinds,
            MappingProxyType(trade), tuple(unconsumed))


def catalog(data):
    staff = getattr(data, "building_staff_catalog", None) if data is not None else None
    if staff is None or not any((rule := _shape(raw)) is not None and rule.kind == "TRAIN" for raw in staff.buffs.values()):
        return None
    return WorldlyCatalog(staff, data.building_training_skill_catalog, data.building_morale_rules,
        data.building_hire_rules, data.constants["termDescriptionDict"], data.characters)
