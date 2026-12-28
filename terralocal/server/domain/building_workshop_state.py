"""Explicit instant-consumer binding for trajectory v8; legacy skill inputs stay exact."""

import copy

from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = "building-workshop-consumer-inputs-v1"
SELECTED_SCHEMA = "building-workshop-consumer-inputs-v2"
FAMILY_SCHEMA = "building-workshop-consumer-inputs-v3"
ENVIRONMENT_SCHEMA = "building-workshop-consumer-inputs-v4"
OUTCOME_SCHEMA = "building-workshop-consumer-inputs-v5"
ORIGINAL_COST_SCHEMA = "building-workshop-consumer-inputs-v6"
R6_SCHEMA = "building-workshop-consumer-inputs-v7"
TRAJECTORY_SCHEMA = "building-production-morale-v8"
POLICY = {
    "scope": "version-bound-fixed-instant-workshop-consumer",
    "continuous_workshop_ap": "zero",
    "unknown_active_skills": "reject",
    "instant_debit": "separate-source-bound-transaction-required",
    "native_consumption_verified": False,
}
SELECTED_POLICY = {**POLICY, "scope": "version-bound-fixed-and-specified-instant-workshop-consumer"}
FAMILY_POLICY = {**POLICY, "scope": "version-bound-fixed-and-material-probability-with-explicit-optional-cost-selection"}
ENVIRONMENT_POLICY = {**POLICY, "scope": "version-bound-exact-dorm-environment-with-explicit-optional-material-sources"}
OUTCOME_POLICY = {**POLICY, "scope": "version-bound-specified-T3-outcomes-with-explicit-optional-prior-sources"}
ORIGINAL_COST_POLICY = {**POLICY, "scope": "version-bound-original-cost-probability-with-explicit-optional-prior-sources"}
R6_POLICY = {**POLICY, "scope": "version-bound-qualified-R6-cross-room-with-explicit-optional-prior-sources"}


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
        and type(value["workshop_context"].get("schema")) is str
        and (value["workshop_context"].get("schema") == SELECTED_SCHEMA
            or value["workshop_context"].get("schema") in {FAMILY_SCHEMA, ENVIRONMENT_SCHEMA, OUTCOME_SCHEMA, ORIGINAL_COST_SCHEMA, R6_SCHEMA}
            and "selection_catalog_hash" in value["workshop_context"]))


def family_enabled(value):
    return (enabled(value) and type(value["workshop_context"]) is dict
        and type(value["workshop_context"].get("schema")) is str
        and (value["workshop_context"].get("schema") == FAMILY_SCHEMA
            or value["workshop_context"].get("schema") in {ENVIRONMENT_SCHEMA, OUTCOME_SCHEMA, ORIGINAL_COST_SCHEMA, R6_SCHEMA}
            and "family_catalog_hash" in value["workshop_context"]))


def environment_enabled(value):
    return (enabled(value) and type(value["workshop_context"]) is dict
        and type(value["workshop_context"].get("schema")) is str
        and (value["workshop_context"].get("schema") == ENVIRONMENT_SCHEMA
            or value["workshop_context"].get("schema") in {OUTCOME_SCHEMA, ORIGINAL_COST_SCHEMA, R6_SCHEMA}
            and "environment_catalog_hash" in value["workshop_context"]))


def outcome_enabled(value):
    return (enabled(value) and type(value["workshop_context"]) is dict
        and type(value["workshop_context"].get("schema")) is str
        and (value["workshop_context"].get("schema") == OUTCOME_SCHEMA
            or value["workshop_context"].get("schema") in {ORIGINAL_COST_SCHEMA, R6_SCHEMA}
            and "outcome_catalog_hash" in value["workshop_context"]))


def original_cost_enabled(value):
    return (enabled(value) and type(value["workshop_context"]) is dict
        and (value["workshop_context"].get("schema") == ORIGINAL_COST_SCHEMA
            or value["workshop_context"].get("schema") == R6_SCHEMA
            and "original_cost_catalog_hash" in value["workshop_context"]))


def r6_enabled(value):
    return (enabled(value) and type(value["workshop_context"]) is dict
        and value["workshop_context"].get("schema") == R6_SCHEMA)


def selection_source(data):
    value = getattr(data, "building_workshop_selection_catalog", None)
    if value is None or value.workshop is not source(data).workshop:
        raise DomainError("BUILDING_WORKSHOP_SELECTION_SOURCE_REQUIRED", "指定材料加工缺少同一版本选择来源", 501)
    return value


def family_source(data):
    value = getattr(data, "building_workshop_family_catalog", None)
    if value is None or value.workshop is not source(data).workshop:
        raise DomainError("BUILDING_WORKSHOP_FAMILY_SOURCE_REQUIRED", "材料概率加工缺少同一版本来源", 501)
    return value


def environment_source(data):
    value = getattr(data, "building_workshop_environment_catalog", None)
    catalog = source(data)
    if (value is None or value.workshop is not catalog.workshop or value.staff is not catalog.staff
            or value.morale_rules.hash != data.building_morale_rules.hash):
        raise DomainError("BUILDING_WORKSHOP_ENVIRONMENT_SOURCE_REQUIRED", "宿舍加工条件需要同版完整来源", 501)
    return value


def outcome_source(data):
    value = getattr(data, "building_workshop_outcome_catalog", None)
    catalog = source(data)
    if value is None or value.workshop is not catalog.workshop or value.staff is not catalog.staff:
        raise DomainError("BUILDING_WORKSHOP_OUTCOME_SOURCE_REQUIRED", "指定副产物需要同一版本的来源", 501)
    return value


def original_cost_source(data):
    value = getattr(data, "building_workshop_original_cost_catalog", None)
    catalog = source(data)
    if value is None or value.workshop is not catalog.workshop or value.staff is not catalog.staff:
        raise DomainError("BUILDING_WORKSHOP_ORIGINAL_COST_SOURCE_REQUIRED", "原始心情概率条件需要同一版本来源", 501)
    return value


def r6_source(data):
    from terralocal.server.gamedata.building_r6_conditions import R6Conditions

    value = getattr(data, "building_r6_conditions_catalog", None)
    catalog = source(data)
    if (type(value) is not R6Conditions or value.workshop is not catalog.workshop or value.staff is not catalog.staff
            or value.morale_rules.hash != data.building_morale_rules.hash):
        raise DomainError("BUILDING_R6_SOURCE_REQUIRED", "R6共同条件需要同版完整干员、心情和加工来源", 501)
    return value


def context(data, qualifications, *, selection=False, family=False, environment=False, outcome=False, original_cost=False, r6=False):
    if (type(selection) is not bool or type(family) is not bool or type(environment) is not bool
            or type(outcome) is not bool or type(original_cost) is not bool or type(r6) is not bool):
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
        "schema": R6_SCHEMA if r6 else ORIGINAL_COST_SCHEMA if original_cost else OUTCOME_SCHEMA if outcome else ENVIRONMENT_SCHEMA if environment else FAMILY_SCHEMA if family else SELECTED_SCHEMA if selection else SCHEMA,
        "data_hash": catalog.workshop.data_hash,
        "skill_catalog_hash": catalog.hash,
        "staff_catalog_hash": catalog.staff.hash,
        "policy": dict(R6_POLICY if r6 else ORIGINAL_COST_POLICY if original_cost else OUTCOME_POLICY if outcome else ENVIRONMENT_POLICY if environment else FAMILY_POLICY if family else SELECTED_POLICY if selection else POLICY),
        "qualifications": copy.deepcopy(qualifications),
    }
    if selection:
        result["selection_catalog_hash"] = selection_source(data).hash
    if family:
        result["family_catalog_hash"] = family_source(data).hash
    if environment:
        result["environment_catalog_hash"] = environment_source(data).hash
    if outcome:
        result["outcome_catalog_hash"] = outcome_source(data).hash
    if original_cost:
        result["original_cost_catalog_hash"] = original_cost_source(data).hash
    if r6:
        result["r6_catalog_hash"] = r6_source(data).hash
    return result


def bindings(data, value, qualifications):
    wrapped = {"workshop_context": value}
    expected = context(data, qualifications, selection=selection_enabled(wrapped), family=family_enabled(wrapped),
        environment=environment_enabled(wrapped), outcome=outcome_enabled(wrapped), original_cost=original_cost_enabled(wrapped), r6=r6_enabled(wrapped))
    if not same_json_value(value, expected):
        raise bad()
    return expected


def rebind(data, value, qualifications):
    if type(value) is not dict or "qualifications" not in value:
        raise bad()
    bindings(data, value, value["qualifications"])
    wrapped = {"workshop_context": value}
    return context(data, qualifications, selection=selection_enabled(wrapped), family=family_enabled(wrapped),
        environment=environment_enabled(wrapped), outcome=outcome_enabled(wrapped), original_cost=original_cost_enabled(wrapped), r6=r6_enabled(wrapped))
