"""Matched workshop pity counters; independent of previously saved fixed skills."""

import copy
import json
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_skill_effects import plain
from terralocal.server.gamedata.building_staff import StaffCatalog
from terralocal.server.gamedata.building_workshop import TYPES, WorkshopCatalog
from terralocal.server.gamedata.repository import fingerprint

SCHEMA = "building-workshop-bonus-counters-v1"
CAUSE = "workshop_formula_bonus1[000]"
KARMA = "workshop_formula_bonus2[000]"
KEYS = ("ws_bonus1_40", "ws_bonus2_80")
TEXT = {
    CAUSE: "进驻加工站时，累积40点因果必定产出一次副产品",
    KARMA: "进驻加工站时，累积80点业报必定产出一次副产品",
}
TERM_TEXT = {
    CAUSE: "每当加工心情消耗4以下的配方未产出副产品时，所消耗的每1点心情转化为1点因果",
    KARMA: "每当加工心情消耗8的配方未产出副产品时，所消耗的每1点心情转化为1点业报",
}
POLICY = {
    "scope": "qualified-positive-fully-paid-cause-and-karma-counter-kernel",
    "gain": "only-when-natural-byproduct-roll-fails",
    "eligibility": "paid-display-AP-one-through-four-inclusive-or-exactly-eight",
    "trigger": "same-failed-processing-step-when-updated-counter-reaches-threshold",
    "remainder": "subtract-threshold-preserve-excess-and-other-counter",
    "natural_success": "preserve-both-counters",
    "unassignment-rest-or-restart": "no-counter-reset",
    "wire_shape": "character-id-to-ordered-list-of-int-from-workshopBonus",
    "budget-outcomes-wallet-and-persistence": "separate-bound-processing-transaction-required",
    "native_consumption_verified": False,
}


def bad():
    return DomainError("BUILDING_WORKSHOP_BONUS_INVALID", "加工累计来源、资格或计数不匹配", 503)


@dataclass(frozen=True)
class BonusRule:
    index: int
    key: str
    threshold: int
    term_id: str
    units: tuple[int, ...]


@dataclass(frozen=True, init=False)
class BonusCatalog:
    workshop: WorkshopCatalog
    staff: StaffCatalog
    data_hash: str
    display_factor: int
    rules: Mapping[str, BonusRule]
    owners: Mapping[str, tuple[str, ...]]
    hash: str
    _definition: str

    def __init__(self, table, constants, workshop, staff, *, data_hash):
        try:
            if workshop.data_hash != data_hash or staff.data_hash != data_hash:
                raise ValueError("加工累计、配方和干员版本不匹配")
            rules = {
                CAUSE: BonusRule(0, KEYS[0], 40, "cc.w.ncdeer1", (1, 2, 3, 4)),
                KARMA: BonusRule(1, KEYS[1], 80, "cc.w.ncdeer2", (8,)),
            }
            sources = {}
            for ident, rule in rules.items():
                raw = table["buffs"][ident]
                term = constants["termDescriptionDict"][rule.term_id]
                if (raw["buffId"] != ident or raw["roomType"] != "WORKSHOP"
                        or type(raw["targets"]) is not list or len(raw["targets"]) != len(TYPES)
                        or set(raw["targets"]) != set(TYPES) or plain(raw["description"]) != TEXT[ident]
                        or term["termId"] != rule.term_id or plain(term["description"]) != TERM_TEXT[ident]):
                    raise ValueError("加工累计完整技能或术语语义发生变化")
                sources[ident] = {"buff": {key: raw[key] for key in ("buffId", "roomType", "targets", "description")},
                    "term": {key: term[key] for key in ("termId", "description")}}
            raw_owners = table["workshopBonus"]
            if type(raw_owners) is not dict or not raw_owners:
                raise ValueError("加工累计缺少明确干员与有序计数键")
            owners = {}
            for char_id, keys in raw_owners.items():
                if type(keys) is not list or keys != list(KEYS):
                    raise ValueError("加工累计键顺序或阈值未绑定")
                character = staff.character(char_id)
                declared = [entry["buff_id"] for group in character["groups"] for entry in group]
                if any(declared.count(ident) != 1 for ident in rules):
                    raise ValueError("加工累计干员缺少唯一技能解锁来源")
                owners[char_id] = tuple(keys)
            declared_owners = {char_id for char_id, character in staff.characters.items()
                if any(entry["buff_id"] in rules for group in character["groups"] for entry in group)}
            if set(owners) != declared_owners:
                raise ValueError("加工累计技能与干员计数映射不一致")
            definition = {"schema": SCHEMA, "data_hash": data_hash, "workshop_catalog_hash": workshop.hash,
                "staff_catalog_hash": staff.hash, "display_factor": staff.display_factor, "sources": sources,
                "owners": {key: list(value) for key, value in owners.items()},
                "rules": {ident: {"index": rule.index, "key": rule.key, "threshold": rule.threshold,
                    "term_id": rule.term_id, "units": list(rule.units)} for ident, rule in rules.items()},
                "policy": dict(POLICY)}
            encoded = json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True)
            for key, value in {"workshop": workshop, "staff": staff, "data_hash": data_hash,
                "display_factor": staff.display_factor, "rules": MappingProxyType(rules),
                "owners": MappingProxyType(owners), "hash": fingerprint(json.loads(encoded)), "_definition": encoded}.items():
                object.__setattr__(self, key, value)
        except (DomainError, KeyError, TypeError, AttributeError, IndexError, OverflowError) as error:
            raise ValueError("加工累计来源不完整") from error

    def definition(self):
        return json.loads(self._definition)

    def initial(self):
        """An explicit adopter may create a new counter bank; reads never call this."""
        return {char_id: [0] * len(keys) for char_id, keys in self.owners.items()}

    def validate(self, value):
        if type(value) is not dict or set(value) != set(self.owners):
            raise bad()
        thresholds = [self.rules[ident].threshold for ident in (CAUSE, KARMA)]
        for counters in value.values():
            if (type(counters) is not list or len(counters) != len(thresholds)
                    or any(type(count) is not int or not 0 <= count < threshold
                        for count, threshold in zip(counters, thresholds, strict=True))):
                raise bad()
        return copy.deepcopy(value)

    def quote(self, char_id, *, phase, level, formula_id, paid_ap_cost):
        recipe = self.workshop.recipe(formula_id)
        if type(paid_ap_cost) not in (int, Fraction):
            raise bad()
        cost = Fraction(paid_ap_cost)
        units = cost / self.display_factor
        if units <= 0 or units.denominator != 1 or units > 2_000_000_000:
            raise bad()
        active = [buff["buffId"] for buff in self.staff.active_buffs(
            char_id, phase=phase, level=level, room_id="WORKSHOP") if buff["buffId"] in self.rules]
        if active and char_id not in self.owners:
            raise bad()
        return {"schema": SCHEMA, "data_hash": self.data_hash, "catalog_hash": self.hash,
            "char_id": char_id, "qualification": {"phase": phase, "level": level},
            "formula_id": recipe.id, "formula_type": recipe.formula_type, "original_ap_cost": recipe.ap_cost,
            "paid_ap_cost": {"numerator": cost.numerator, "denominator": cost.denominator},
            "display_units": int(units), "rules": [{"buff_id": ident, "index": self.rules[ident].index,
                "key": self.rules[ident].key, "threshold": self.rules[ident].threshold,
                "eligible": int(units) in self.rules[ident].units} for ident in active]}


def validate_table(table, constants, characters, items, stages, *, data_hash="workshop-bonus-validation-only"):
    if type(table) is not dict:
        return None
    present = set(table.get("buffs", {})).intersection((CAUSE, KARMA))
    owners = table.get("workshopBonus")
    if not present and not owners:
        return None
    workshop = WorkshopCatalog(table, items, stages, data_hash=data_hash)
    return BonusCatalog(table, constants, workshop, StaffCatalog(table, characters, data_hash=data_hash), data_hash=data_hash)


def catalog(data):
    if data is None or "building_data" not in data.manifest["tables"]:
        return None
    table = data.table("building_data")
    if not set(table.get("buffs", {})).intersection((CAUSE, KARMA)) and not table.get("workshopBonus"):
        return None
    return BonusCatalog(table, data.constants, data.building_workshop_catalog, data.building_staff_catalog,
        data_hash=data.manifest["hash"])
