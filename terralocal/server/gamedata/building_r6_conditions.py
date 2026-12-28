"""Versioned R6 providers, full team membership and consumers from one qualified morale frame."""

import json
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain import building_morale_math as morale
from terralocal.server.domain.building_control_recovery import POLICY as CONTROL_POLICY
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.gamedata.building_workshop import WorkshopCatalog
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "building-r6-qualified-conditions-v1"
INTELLIGENCE, DRINKS = "control_mp_bd[000]", "control_mp_bd[010]"
R6_RECOVERY, STUDENT_RECOVERY = "control_mp_cost&faction[990]", "control_mp_cost&faction[020]"
FROST, BLITZ, FUZE, IANA = "workshop_formula_frost[000]", "hire_spd_blitz[000]", "manu_prod_bd[000]", "meet_spd_bd[000]"
TEXT = {
    INTELLIGENCE: "进驻控制中枢时，控制中枢内每有1名彩虹小队干员，则情报储备+1",
    DRINKS: "进驻控制中枢时，控制中枢内每有1名乌萨斯学生自治团干员，则乌萨斯特饮+1",
    R6_RECOVERY: "进驻控制中枢时，控制中枢内每个彩虹小队干员可使控制中枢内所有干员的心情每小时恢复+0.05",
    STUDENT_RECOVERY: "进驻控制中枢时，控制中枢内每个乌萨斯学生自治团干员可使控制中枢内所有干员的心情每小时恢复+0.05",
    FROST: "进驻加工站加工任意类材料时，副产品的产出概率提升50%，每1点情报储备额外提升5%；如果乌萨斯特饮达到4瓶，则额外提升15%",
    BLITZ: "进驻人力办公室时，人脉资源的联络速度+20%，每1点情报储备额外+5%联络速度，每1瓶乌萨斯特饮额外+5%联络速度",
    FUZE: "进驻制造站时，生产力+20%，每有1瓶乌萨斯特饮，则仓库容量上限+2",
    IANA: "进驻会客室时，线索搜集速度提升5%，同时每1点情报储备额外提升5%",
}
ROOT_RULES = frozenset({INTELLIGENCE, DRINKS, FROST, BLITZ, FUZE, IANA})
ROOMS = {INTELLIGENCE: "CONTROL", DRINKS: "CONTROL", R6_RECOVERY: "CONTROL", STUDENT_RECOVERY: "CONTROL",
    FROST: "WORKSHOP", BLITZ: "HIRE", FUZE: "MANUFACTURE", IANA: "MEETING"}
WORKSHOP_TYPES = ("F_BUILDING", "F_EVOLVE", "F_SKILL", "F_ASC")
MANUFACTURE_TYPES = ("F_GOLD", "F_EXP", "F_DIAMOND")
TEAM_BINDINGS = {
    "R6": ("rainbow", ("灰烬", "闪击", "霜华", "战车")),
    "ussg": ("student", ("早露", "凛冬", "真理", "古米")),
}
POLICY = {
    "scope": "same-version-full-control-team-population-and-qualified-providers",
    "membership": "exact-teamId-with-complete-named-anchor-agreement-not-nationId-or-groupId",
    "population": "all-assigned-control-team-members-not-just-providers-or-non-tired-members",
    "provider_activation": "matched-active-control-skill-working-room-and-AP-above-existing-tired-threshold",
    "multiple_counter_providers": "reject-unverified-composition",
    "recovery": "each-active-provider-contributes-additively-to-its-control-room",
    "positive_control_clock": CONTROL_POLICY,
    "manufacture": "speed-uses-declared-formula-targets-capacity-is-separate",
    "no_frame_or_qualification": "reject-not-zero-substitution",
    "legacy_catalogs": "unchanged-explicit-r6-consumer-required",
    "native_consumption_verified": False,
}


def bad():
    return DomainError("BUILDING_R6_INPUT_INVALID", "R6条件需要同版完整房间、人员、资格和来源", 503)


def ratio(value):
    value = Fraction(value)
    return {"numerator": value.numerator, "denominator": value.denominator}


@dataclass(frozen=True)
class R6Rule:
    room_type: str


@dataclass(frozen=True, init=False)
class R6Conditions:
    staff: StaffCatalog
    workshop: WorkshopCatalog
    morale_rules: object
    rules: Mapping[str, R6Rule]
    members: Mapping[str, frozenset[str]]
    data_hash: str
    hash: str
    _definition: str

    def __init__(self, table, characters, staff, workshop, morale_rules, *, data_hash):
        try:
            if any(source.data_hash != data_hash for source in (staff, workshop, morale_rules)):
                raise ValueError("R6条件、角色、心情和配方版本不匹配")
            present = sorted(TEXT.keys() & table["buffs"].keys())
            if not ROOT_RULES.intersection(present):
                raise ValueError("没有已声明的R6来源或共同消费者")
            dependent = {key for key, row in table["buffs"].items()
                if any(token in row["description"] for token in ("$cc.bd_ash", "$cc.bd_tachanka"))}
            if dependent - TEXT.keys():
                raise ValueError("R6条件存在尚未绑定的提供者或消费者")
            rules, sources = {}, {}
            for ident in present:
                raw = table["buffs"][ident]
                targets = list(WORKSHOP_TYPES if ident == FROST else MANUFACTURE_TYPES if ident == FUZE else ())
                if (raw["buffId"] != ident or raw["roomType"] != ROOMS[ident] or raw["targets"] != targets
                        or plain(raw["description"]) != TEXT[ident]):
                    raise ValueError("R6技能的完整语义、房间或目标发生变化")
                rules[ident] = R6Rule(ROOMS[ident])
                sources[ident] = {key: raw[key] for key in ("buffId", "roomType", "targets", "description")}
            groups, bindings = {}, {}
            for group, (team, names) in TEAM_BINDINGS.items():
                anchors = []
                for name in names:
                    found = [(ident, row) for ident, row in characters.items()
                        if ident in staff.characters and row.get("name") == name]
                    if len(found) != 1 or found[0][1].get("teamId") != team:
                        raise ValueError("R6语义队伍锚点缺失、不唯一或队伍标记变化")
                    anchors.append(found[0][0])
                members = sorted(ident for ident, row in characters.items()
                    if ident in staff.characters and row.get("teamId") == team)
                groups[group] = frozenset(members)
                bindings[group] = {"field": "teamId", "value": team, "anchor_names": list(names), "anchor_ids": anchors,
                    "members": [{"id": ident, "name": characters[ident]["name"], "teamId": team} for ident in members]}
            definition = {"schema": SCHEMA, "data_hash": data_hash, "staff_catalog_hash": staff.hash,
                "workshop_catalog_hash": workshop.hash, "morale_catalog_hash": morale_rules.hash,
                "sources": sources, "team_bindings": bindings, "policy": dict(POLICY)}
            encoded = json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True)
            for key, value in {"staff": staff, "workshop": workshop, "morale_rules": morale_rules,
                "rules": MappingProxyType(rules), "members": MappingProxyType(groups), "data_hash": data_hash,
                "hash": fingerprint(json.loads(encoded)), "_definition": encoded}.items():
                object.__setattr__(self, key, value)
        except (DomainError, KeyError, TypeError, AttributeError, IndexError) as error:
            raise ValueError("R6完整条件来源不匹配") from error

    def definition(self):
        return json.loads(self._definition)

    def state(self, frame, qualifications):
        try:
            frame = morale.normalise(self.morale_rules, frame)
            if type(qualifications) is not dict or set(qualifications) != set(frame["workers"]):
                raise bad()
            seen = set()
            for ident, worker in frame["workers"].items():
                qualified = qualifications[ident]
                if (type(qualified) is not dict or set(qualified) != {"phase", "level"}
                        or worker["char_id"] in seen):
                    raise bad()
                self.staff.validate_qualification(worker["char_id"], **qualified)
                seen.add(worker["char_id"])
            controls = [slot for slot, room in frame["rooms"].items() if room["kind"] == "CONTROL"]
            if len(controls) > 1:
                raise bad()
            slot = controls[0] if controls else None
            operating = slot is not None and frame["rooms"][slot]["status"] == "WORKING"
            population = sorted((ident for ident, worker in frame["workers"].items()
                if slot is not None and worker["slot_id"] == slot), key=int)
            groups = {key: [ident for ident in population if frame["workers"][ident]["char_id"] in values]
                for key, values in self.members.items()}
            providers = {"intelligence": [], "drinks": []}
            for ident in population:
                worker = frame["workers"][ident]
                if not operating or worker["ap"] <= self.morale_rules.tired_threshold:
                    continue
                active = {row["buffId"] for row in self.staff.active_buffs(worker["char_id"],
                    **qualifications[ident], room_id="CONTROL")}
                for name, buff in (("intelligence", INTELLIGENCE), ("drinks", DRINKS)):
                    if buff in active and buff in self.rules:
                        providers[name].append(ident)
            if any(len(values) > 1 for values in providers.values()):
                raise DomainError("BUILDING_R6_PROVIDER_COMPOSITION_UNVERIFIED", "多个同类R6数值提供者的组合尚未绑定", 501)
            return {"schema": SCHEMA, "data_hash": self.data_hash, "catalog_hash": self.hash,
                "control_slot_id": slot, "control_working": operating, "control_worker_ids": population,
                "rainbow_worker_ids": groups["R6"], "student_worker_ids": groups["ussg"],
                "intelligence_provider_ids": providers["intelligence"], "drink_provider_ids": providers["drinks"],
                "intelligence": len(groups["R6"]) if providers["intelligence"] else 0,
                "drinks": len(groups["ussg"]) if providers["drinks"] else 0}
        except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
            raise bad() from error

    def quote(self, buff_id, frame, qualifications):
        if type(buff_id) is not str or buff_id not in self.rules:
            raise bad()
        return self._quote(buff_id, self.state(frame, qualifications))

    def quotes(self, frame, qualifications):
        state = self.state(frame, qualifications)
        return {buff_id: self._quote(buff_id, state) for buff_id in self.rules}

    def _quote(self, buff_id, state):
        intelligence, drinks = state["intelligence"], state["drinks"]
        result = {"schema": SCHEMA, "data_hash": self.data_hash, "catalog_hash": self.hash,
            "buff_id": buff_id, "room_type": self.rules[buff_id].room_type, "state": state}
        if buff_id == FROST:
            result.update(probability_bonus=ratio(Fraction(1, 2) + Fraction(intelligence, 20)
                + (Fraction(3, 20) if drinks >= 4 else 0)), formula_types=list(WORKSHOP_TYPES))
        elif buff_id == BLITZ:
            result["hire_speed"] = ratio(Fraction(1, 5) + Fraction(intelligence + drinks, 20))
        elif buff_id == FUZE:
            result.update(manufacture_speed=ratio(Fraction(1, 5)), manufacture_capacity=2 * drinks,
                formula_types=list(MANUFACTURE_TYPES))
        elif buff_id == IANA:
            result["meeting_speed"] = ratio(Fraction(1 + intelligence, 20))
        elif buff_id in {R6_RECOVERY, STUDENT_RECOVERY}:
            members = state["rainbow_worker_ids"] if buff_id == R6_RECOVERY else state["student_worker_ids"]
            result["control_room_recovery"] = ratio(Fraction(len(members), 20))
        return result

    def workshop_quote(self, buff_id, formula_id, frame, qualifications):
        if buff_id != FROST:
            raise bad()
        recipe = self.workshop.recipe(formula_id)
        quote = self.quote(buff_id, frame, qualifications)
        return {**quote, "formula_id": recipe.id, "formula_type": recipe.formula_type}


def validate_table(table, characters, items, stages, *, data_hash="r6-condition-validation-only"):
    if type(table) is not dict or not ROOT_RULES.intersection(table.get("buffs", {})):
        return None
    from terralocal.server.gamedata.building_morale import MoraleRules

    staff = StaffCatalog(table, characters, data_hash=data_hash)
    workshop = WorkshopCatalog(table, items, stages, data_hash=data_hash)
    return R6Conditions(table, characters, staff, workshop, MoraleRules(table, staff), data_hash=data_hash)


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    table = data.table("building_data")
    if not ROOT_RULES.intersection(table.get("buffs", {})):
        return None
    return R6Conditions(table, data.characters, data.building_staff_catalog, data.building_workshop_catalog,
        data.building_morale_rules, data_hash=data.manifest["hash"])
