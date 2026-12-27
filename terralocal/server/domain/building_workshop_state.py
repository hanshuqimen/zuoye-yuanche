"""Explicit instant-consumer binding for trajectory v8; legacy skill inputs stay exact."""

import copy

from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = "building-workshop-consumer-inputs-v1"
SELECTED_SCHEMA = "building-workshop-consumer-inputs-v2"
TRAJECTORY_SCHEMA = "building-production-morale-v8"
POLICY = {
    "scope": "version-bound-fixed-instant-workshop-consumer",
    "continuous_workshop_ap": "zero",
    "unknown_active_skills": "reject",
    "instant_debit": "separate-source-bound-transaction-required",
    "native_consumption_verified": False,
}
SELECTED_POLICY = {**POLICY, "scope": "version-bound-fixed-and-specified-instant-workshop-consumer"}


def bad():
    return DomainError("BUILDING_WORKSHOP_SOURCE_INVALID", "加工消费者来源或养成绑定不匹配", 503)


def source(data):
    value = getattr(data, "building_workshop_skill_catalog", None)
    if value is None:
        raise DomainError("BUILDING_WORKSHOP_SOURCE_REQUIRED", "当前数据没有独立加工技能来源", 501)
    return value


def enabled(value):
    return type(value) is dict and "workshop_context" in value


def selection_enabled(value):
    return (enabled(value) and type(value["workshop_context"]) is dict
        and value["workshop_context"].get("schema") == SELECTED_SCHEMA)


def selection_source(data):
    value = getattr(data, "building_workshop_selection_catalog", None)
    if value is None or value.workshop is not source(data).workshop:
        raise DomainError("BUILDING_WORKSHOP_SELECTION_SOURCE_REQUIRED", "指定材料加工缺少同一版本选择来源", 501)
    return value


def context(data, qualifications, *, selection=False):
    if type(selection) is not bool:
        raise bad()
    catalog = source(data)
    if type(qualifications) is not dict:
        raise bad()
    for ident, qualified in qualifications.items():
        if (
            type(ident) is not str
            or not ident.isascii()
            or not ident.isdigit()
            or str(int(ident)) != ident
            or not 1 <= int(ident) <= 2_147_483_647
            or type(qualified) is not dict
            or set(qualified) != {"char_id", "phase", "level"}
        ):
            raise bad()
        catalog.staff.validate_qualification(
            qualified["char_id"], phase=qualified["phase"], level=qualified["level"]
        )
    result = {
        "schema": SELECTED_SCHEMA if selection else SCHEMA,
        "data_hash": catalog.workshop.data_hash,
        "skill_catalog_hash": catalog.hash,
        "staff_catalog_hash": catalog.staff.hash,
        "policy": dict(SELECTED_POLICY if selection else POLICY),
        "qualifications": copy.deepcopy(qualifications),
    }
    if selection:
        result["selection_catalog_hash"] = selection_source(data).hash
    return result


def bindings(data, value, qualifications):
    selected = type(value) is dict and value.get("schema") == SELECTED_SCHEMA
    expected = context(data, qualifications, selection=selected)
    if not same_json_value(value, expected):
        raise bad()
    return expected


def rebind(data, value, qualifications):
    if type(value) is not dict or "qualifications" not in value:
        raise bad()
    bindings(data, value, value["qualifications"])
    return context(data, qualifications, selection=value.get("schema") == SELECTED_SCHEMA)
