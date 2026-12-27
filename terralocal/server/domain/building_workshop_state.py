"""Explicit instant-consumer binding for trajectory v8; legacy skill inputs stay exact."""

import copy

from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = "building-workshop-consumer-inputs-v1"
TRAJECTORY_SCHEMA = "building-production-morale-v8"
POLICY = {
    "scope": "version-bound-fixed-instant-workshop-consumer",
    "continuous_workshop_ap": "zero",
    "unknown_active_skills": "reject",
    "instant_debit": "separate-source-bound-transaction-required",
    "native_consumption_verified": False,
}


def bad():
    return DomainError("BUILDING_WORKSHOP_SOURCE_INVALID", "加工消费者来源或养成绑定不匹配", 503)


def source(data):
    value = getattr(data, "building_workshop_skill_catalog", None)
    if value is None:
        raise DomainError("BUILDING_WORKSHOP_SOURCE_REQUIRED", "当前数据没有独立加工技能来源", 501)
    return value


def enabled(value):
    return type(value) is dict and "workshop_context" in value


def context(data, qualifications):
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
    return {
        "schema": SCHEMA,
        "data_hash": catalog.workshop.data_hash,
        "skill_catalog_hash": catalog.hash,
        "staff_catalog_hash": catalog.staff.hash,
        "policy": dict(POLICY),
        "qualifications": copy.deepcopy(qualifications),
    }


def bindings(data, value, qualifications):
    expected = context(data, qualifications)
    if not same_json_value(value, expected):
        raise bad()
    return expected


def rebind(data, value, qualifications):
    if type(value) is not dict or "qualifications" not in value:
        raise bad()
    bindings(data, value, value["qualifications"])
    return context(data, qualifications)
