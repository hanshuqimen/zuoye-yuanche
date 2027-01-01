"""Independent complete recovery competitors for the frozen Worldly source.

These are ordinary clear business descriptions and explicit term enumerations.
They neither change the older nine-rule source nor infer battle affiliations.
"""
import json
import re
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from terralocal.server.gamedata.building_skill_effects import compile_buff, plain
from terralocal.server.gamedata.building_training_skills import NUMBER, ratio
from terralocal.server.gamedata.building_worldly import ROOM_NAMES, WorldlyCatalog, _term
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "cn-2.7.71-worldly-recovery-source-v1"
POLICY = {"comparison": "highest-per-working-recipient-facility-not-sum",
    "reset": "remove-target-own-skill-originated-positive-and-negative-AP-only",
    "reset_preserves": "base-rate-and-other-providers-incoming-recovery",
    "dorm_population": "stationed-Sui-including-dorm-excluding-unassigned-vice-activity",
    "king_condition": "stationed-in-provider-control-room-regardless-of-AP",
    "control_provider": "working-and-above-fatigue-threshold",
    "native_verified": False}
SPECS = (
    ("BANNER", "CONTROL", "进驻控制中枢时，其他设施内处于工作状态的干员心情每小时恢复+#，当魔王进驻中枢时额外+#（与控制中枢加成有特殊比较规则）", {"cc.c.room2", "cc.c.sui2_1"}),
    ("LONELY", "CONTROL", "进驻控制中枢时，部分设施内处于工作状态的干员心情每小时恢复+#；同时控制中枢内部分技能可以为其他设施内处于工作状态的干员额外提供心情恢复", {"cc.c.room1", "cc.c.skill", "cc.c.room2"}),
    ("DORM_SUI", "DORMITORY", "进驻宿舍时，基建内（不包含副手及活动室使用者）每名岁干员为该宿舍内所有干员心情每小时恢复速度+#（最多生效#名，且同种效果取最高）", {"cc.g.sui"}),
)


def _shape(raw):
    for kind, room, text, refs in SPECS:
        match = re.fullmatch(re.escape(text).replace(r"\#", "(" + NUMBER + ")"), plain(raw["description"]) or "")
        if match is None or raw["roomType"] != room:
            continue
        if (raw["targets"] != [] or Fraction(str(raw["efficiency"])) != 0
                or set(re.findall(r"<\$([^<>]+)>", raw["description"])) != refs):
            return None
        values = tuple(Fraction(value) for value in match.groups())
        if any(value <= 0 for value in values) or kind == "DORM_SUI" and values[1].denominator != 1:
            raise ValueError("完整恢复规则需要正数及整数人数上限")
        return kind, room, values
    return None


@dataclass(frozen=True)
class RecoveryQuote:
    recovery_by_kind: object
    candidates_by_kind: object
    dorm_recovery: object


@dataclass(frozen=True, init=False)
class RecoveryCatalog:
    worldly: object
    hash: str
    data_hash: str
    rules: object
    extensions: object
    partial_rooms: frozenset
    king: str
    _definition: str

    def __init__(self, staff, worldly, terms, characters):
        if (type(worldly) is not WorldlyCatalog or staff.hash != worldly.definition()["staff_hash"]
                or staff.data_hash != worldly.data_hash):
            raise ValueError("恢复比较需要同版完整人间烟火来源")
        rules = {ident: rule for ident, raw in staff.buffs.items() if (rule := _shape(raw)) is not None}
        if {rule[0] for rule in rules.values()} != {row[0] for row in SPECS}:
            raise ValueError("恢复比较或岁宿舍完整来源缺失")
        partial = _term(terms, "cc.c.room1", "部分设施")
        labels = (plain(partial["description"]) or "").removeprefix("包含以下设施\n").split("、")
        if len(labels) != len(set(labels)) or set(labels) != {"发电站", "人力办公室", "会客室"}:
            raise ValueError("部分设施需要明确的三设施枚举")
        term = _term(terms, "cc.c.skill", "部分技能")
        text = plain(term["description"]) or ""
        if not text.startswith("包含以下技能\n"):
            raise ValueError("控制室扩展需要明确技能枚举")
        names = text.removeprefix("包含以下技能\n").split("、")
        if not names or len(names) != len(set(names)) or any(not name or name.strip() != name for name in names):
            raise ValueError("控制室扩展技能名称缺失或重复")
        extensions = {}
        for name in names:
            matches = {ident: raw for ident, raw in staff.buffs.items() if raw["buffName"] == name}
            if not matches:
                raise ValueError("具名控制室技能未找到完整来源")
            for ident, raw in matches.items():
                fixed = compile_buff(raw)
                if (raw["roomType"] != "CONTROL" or fixed is None or len(fixed) != 1
                        or fixed[0].metric != "control_room_recovery" or fixed[0].amount <= 0):
                    raise ValueError("具名控制室技能包含未消费的完整效果")
                extensions[ident] = fixed[0].amount
        kings = [ident for ident in staff.characters if characters[ident].get("name") == "魔王"
            and characters[ident].get("isNotObtainable") is False]
        if len(kings) != 1:
            raise ValueError("魔王条件需要唯一可进驻角色")
        comparison = set(worldly.comparison_names)
        selected = {raw["buffName"] for ident, raw in staff.buffs.items() if ident in rules and rules[ident][0] != "DORM_SUI"}
        selected.update(staff.buffs[ident]["buffName"] for ident, rule in worldly.rules.items() if rule.kind == "OTHER_RECOVERY")
        if selected != comparison:
            raise ValueError("三个具名恢复竞争者不匹配同版特殊比较术语")
        definition = {"schema": SCHEMA, "data_hash": worldly.data_hash, "worldly_hash": worldly.hash,
            "policy": POLICY, "partial_term": partial, "extension_term": term, "king": kings[0],
            "sources": {ident: staff.buffs[ident] for ident in rules.keys() | extensions.keys()},
            "rules": {ident: {"kind": kind, "room": room, "values": [ratio(v) for v in values]}
                for ident, (kind, room, values) in rules.items()},
            "extensions": {ident: ratio(value) for ident, value in extensions.items()}}
        raw = json.dumps(definition, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        for key, value in {"worldly": worldly, "data_hash": worldly.data_hash, "hash": fingerprint(json.loads(raw)),
                "rules": MappingProxyType(rules), "extensions": MappingProxyType(extensions),
                "partial_rooms": frozenset(ROOM_NAMES[name] for name in labels), "king": kings[0], "_definition": raw}.items():
            object.__setattr__(self, key, value)

    def definition(self):
        return json.loads(self._definition)

    def quote(self, context):
        if context.catalog is not self.worldly:
            raise ValueError("恢复上下文来源不一致")
        frame, qualified = context.inputs()
        quote = context.quote()
        workers, rooms = frame["workers"], frame["rooms"]
        candidates = {kind: list(quote.other_recovery_candidates) for kind in self.worldly.other_room_kinds}
        dormant = {}
        sui_count = sum(bool(worker["slot_id"]) and worker["char_id"] in self.worldly.sui for worker in workers.values())
        for ident, worker in workers.items():
            room = rooms.get(worker["slot_id"])
            if room is None:
                continue
            for buff in self.worldly.active(worker["char_id"], **qualified[ident], room=room["kind"]):
                rule = self.rules.get(buff)
                if rule is None:
                    continue
                kind, _, values = rule
                if kind == "DORM_SUI":
                    value = min(sui_count, int(values[1])) * values[0]
                    dormant[worker["slot_id"]] = max(dormant.get(worker["slot_id"], Fraction(0)), value)
                    continue
                if worker["ap"] <= self.worldly.ordinary.tired_threshold or room["status"] != "WORKING":
                    continue
                same = [(other, row) for other, row in workers.items() if row["slot_id"] == worker["slot_id"]]
                if kind == "BANNER":
                    value = values[0] + (values[1] if any(row["char_id"] == self.king for _, row in same) else 0)
                    for target in candidates:
                        candidates[target].append((ident, buff, value))
                elif kind == "LONELY":
                    extension = sum((self.extensions.get(active, Fraction(0)) for other, row in same
                        if row["ap"] > self.worldly.ordinary.tired_threshold
                        for active in self.worldly.active(row["char_id"], **qualified[other], room="CONTROL")), Fraction(0))
                    for target in candidates:
                        candidates[target].append((ident, buff, extension + (values[0] if target in self.partial_rooms else 0)))
        return RecoveryQuote(MappingProxyType({kind: max((row[2] for row in rows), default=Fraction(0))
            for kind, rows in candidates.items()}), MappingProxyType({kind: tuple(rows) for kind, rows in candidates.items()}),
            MappingProxyType(dormant))


def catalog(data):
    worldly = getattr(data, "building_worldly_catalog", None) if data is not None else None
    if worldly is None:
        return None
    return RecoveryCatalog(data.building_staff_catalog, worldly, data.constants["termDescriptionDict"], data.characters)
