"""Pure full-budget processing plans; wallet/AP-history commits remain separate.

Random tickets are generated internally or replayed from a saved internal plan.
This module is not a player-selectable grant route or an AP source on its own.
"""

import copy
import json
import secrets
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.domain import building_morale as morale
from terralocal.server.domain import building_morale_math as maths
from terralocal.server.domain.errors import DomainError
from terralocal.server.json_values import same_json_value

SCHEMA = "building-workshop-processing-plan-v1"
SELECTED_SCHEMA = "building-workshop-processing-plan-v2"
FAMILY_SCHEMA = "building-workshop-processing-plan-v3"
ENVIRONMENT_SCHEMA = "building-workshop-processing-plan-v4"
OUTCOME_SCHEMA = "building-workshop-processing-plan-v5"
ORIGINAL_COST_SCHEMA = "building-workshop-processing-plan-v6"
R6_SCHEMA = "building-workshop-processing-plan-v7"
BONUS_SCHEMA = "building-workshop-processing-plan-v8"
# Local resource bound for materialized random records, not a retail batch rule.
MAX_STEPS = 10_000
POLICY = {
    "scope": "pure-single-worker-positive-cost-full-budget",
    "rolls": "uniform-integer-rational-success-then-matched-weighted-outcome",
    "trace": "internal-generated-or-exact-replay-not-request-parameters",
    "secondary_order": "per-success-processing-order-not-a-wire-grouping-claim",
    "ownership-wallet-prerequisites-and-history-commit": "separate-required-transaction",
    "native_consumption_verified": False,
}
SELECTED_POLICY = {**POLICY, "scope": "pure-fixed-and-specified-positive-cost-full-budget"}
FAMILY_POLICY = {**POLICY, "scope": "pure-fixed-and-material-probability-with-explicit-optional-cost-selection"}
ENVIRONMENT_POLICY = {**POLICY, "scope": "pure-exact-dorm-environment-with-explicit-optional-material-sources"}
OUTCOME_POLICY = {**POLICY, "scope": "pure-specified-T3-outcomes-with-explicit-optional-prior-sources"}
ORIGINAL_COST_POLICY = {**POLICY, "scope": "pure-original-cost-probability-with-explicit-optional-prior-sources"}
R6_POLICY = {**POLICY, "scope": "pure-qualified-R6-condition-with-explicit-optional-prior-sources"}
BONUS_POLICY = {**POLICY, "scope": "pure-independent-counters-with-explicit-optional-prior-sources",
    "rolls": "all-natural-success-tickets-then-realized-weighted-outcome-tickets"}


def bad():
    return DomainError("BUILDING_WORKSHOP_PROCESSING_INVALID", "加工输入、养成或随机票据不匹配", 503)


def _fraction(value):
    value = Fraction(value)
    return {"numerator": value.numerator, "denominator": value.denominator}


def _ticket(value, upper):
    if type(value) is not int or not 0 <= value < upper:
        raise bad()
    return value


@dataclass(frozen=True)
class ProcessingPlan:
    _definition: str

    def definition(self):
        return json.loads(self._definition)


def plan(data, frame, qualifications, slot_id, formula_id, times, *, trace=None, randbelow=None, selection=False,
        family=False, environment=False, outcome=False, original_cost=False, r6=False, bonus=False, bonus_state=None):
    if (type(selection) is not bool or type(family) is not bool or type(environment) is not bool
            or type(outcome) is not bool or type(original_cost) is not bool or type(r6) is not bool or type(bonus) is not bool
            or not bonus and bonus_state is not None):
        raise bad()
    skills = getattr(data, "building_workshop_skill_catalog", None)
    rules = getattr(data, "building_morale_rules", None)
    if skills is None or rules is None:
        raise DomainError(
            "BUILDING_WORKSHOP_PROCESSING_SOURCE_REQUIRED", "进驻加工需要独立技能与心情来源", 501
        )
    if skills.workshop.data_hash != rules.data_hash:
        raise bad()
    try:
        original = maths.normalise(rules, frame)
        if type(times) is not int or not 1 <= times <= 2_147_483_647:
            raise bad()
        if times > MAX_STEPS:
            raise DomainError("BUILDING_WORKSHOP_BATCH_LIMIT", "单次随机处理记录超过本地服务容量限制", 400)
        room = original["rooms"].get(slot_id)
        if room is None or room["kind"] != "WORKSHOP":
            raise bad()
        if room["status"] != "INSTANT":
            raise DomainError("BUILDING_WORKSHOP_ACTIVITY_UNVERIFIED", "该加工活动状态尚未绑定瞬时处理", 501)
        workers = [
            (ident, value) for ident, value in original["workers"].items() if value["slot_id"] == slot_id
        ]
        if (
            len(workers) != 1
            or type(qualifications) is not dict
            or set(qualifications) != set(original["workers"])
        ):
            raise bad()
        for ident, worker in original["workers"].items():
            qualified = qualifications[ident]
            if type(qualified) is not dict or set(qualified) != {"phase", "level"}:
                raise bad()
            skills.staff.validate_qualification(worker["char_id"], **qualified)
        ident, worker = workers[0]
        recipe = skills.workshop.recipe(formula_id)
        selected = None
        if selection:
            from terralocal.server.domain.building_workshop_state import selection_source

            selected = selection_source(data)
        family_source = None
        if family:
            from terralocal.server.domain.building_workshop_state import family_source as material_source

            family_source = material_source(data)
        environment_source = None
        if environment:
            from terralocal.server.domain.building_workshop_state import environment_source as dorm_source

            environment_source = dorm_source(data)
        outcome_source = None
        if outcome:
            from terralocal.server.domain.building_workshop_state import outcome_source as specified_source

            outcome_source = specified_source(data)
        original_cost_catalog = None
        if original_cost:
            from terralocal.server.domain.building_workshop_state import original_cost_source

            original_cost_catalog = original_cost_source(data)
        r6_catalog = None
        if r6:
            from terralocal.server.domain.building_workshop_state import r6_source

            r6_catalog = r6_source(data)
        bonus_catalog = None
        if bonus:
            from terralocal.server.domain.building_workshop_state import bonus_source

            bonus_catalog = bonus_source(data)
        terms = skills.terms(worker["char_id"], **qualifications[ident], recipe=recipe, selection=selected, family=family_source,
            environment=environment_source, frame=original if environment or r6 else None, outcome=outcome_source,
            original_cost=original_cost_catalog, r6=r6_catalog, qualifications=qualifications if r6 else None,
            bonus=bonus_catalog)
        outcome_buffs = [buff for buff in terms.active_buff_ids if outcome_source is not None and buff in outcome_source.rules]
        outcome_configuration = outcome_source.configuration(outcome_buffs, recipe.id) if outcome else None
        if (
            terms.ap_cost <= 0
            or worker["ap"] <= rules.tired_threshold
            or worker["ap"] < terms.ap_cost * times
            or worker["ap"] - terms.ap_cost * (times - 1) <= rules.tired_threshold
        ):
            raise DomainError(
                "BUILDING_WORKSHOP_BUDGET_RULE_UNVERIFIED", "零成本、涣散或不足心情的加工规则尚未绑定", 501
            )
        if trace is not None and (
            type(trace) not in (list, tuple) or len(trace) != times or randbelow is not None
        ):
            raise bad()
        generator = secrets.randbelow if randbelow is None else randbelow
        if not callable(generator):
            raise bad()
        primary = {
            "id": recipe.output.item_id,
            "type": recipe.output.item_type,
            "count": recipe.output.count * times,
        }
        debits = [
            {"id": value.item_id, "type": value.item_type, "count": value.count * times}
            for value in recipe.costs
        ]
        if terms.gold_cost:
            debits.append({"id": "4001", "type": "GOLD", "count": terms.gold_cost * times})
        if any(value["count"] > 2_000_000_000 for value in [primary, *debits]):
            raise bad()
        probability = terms.probability
        total_weight = sum(weight for _, _, weight in recipe.secondary)
        if probability and total_weight < 1:
            raise bad()
        natural_rolls, bonus_plan, bonus_before, bonus_after = None, None, None, None
        if bonus:
            from terralocal.server.domain import building_workshop_bonus as counters

            bonus_before = bonus_catalog.validate(bonus_state)
            bonus_after = bonus_catalog.validate(bonus_before)
            active_bonus = any(buff in bonus_catalog.rules for buff in terms.active_buff_ids)
            if active_bonus:
                quote = bonus_catalog.quote(worker["char_id"], **qualifications[ident], formula_id=recipe.id,
                    paid_ap_cost=terms.ap_cost)
                if any(rule["eligible"] for rule in quote["rules"]) and total_weight < 1:
                    raise DomainError("BUILDING_WORKSHOP_BONUS_OUTCOME_REQUIRED", "累计保底需要明确的同版副产物池", 501)
            natural_rolls = []
            for index in range(times):
                given = trace[index] if trace is not None else None
                if trace is not None and (type(given) is not dict or set(given) != {"success", "outcome"}):
                    raise bad()
                natural_rolls.append(_ticket(given["success"] if given is not None else generator(probability.denominator),
                    probability.denominator))
            if active_bonus:
                bonus_plan = counters.plan(bonus_catalog, worker["char_id"], **qualifications[ident], formula_id=recipe.id,
                    paid_ap_cost=terms.ap_cost, before=bonus_before,
                    natural_successes=[roll < probability.numerator for roll in natural_rolls]).definition()
                bonus_after = bonus_plan["after"]
        tickets, secondary, outcome_quotes = [], [], []
        for index in range(times):
            given = trace[index] if trace is not None else None
            if given is not None and (type(given) is not dict or set(given) != {"success", "outcome"}):
                raise bad()
            if trace is not None and given is None:
                raise bad()
            roll = natural_rolls[index] if bonus else _ticket(
                given["success"] if given is not None else generator(probability.denominator),
                probability.denominator,
            )
            outcome_ticket = None
            produces_secondary = bonus_plan["steps"][index]["produces_secondary"] if bonus_plan is not None else roll < probability.numerator
            if produces_secondary:
                outcome_ticket = _ticket(
                    given["outcome"] if given is not None else generator(total_weight), total_weight
                )
                cursor = 0
                for item_id, count, weight in recipe.secondary:
                    cursor += weight
                    if outcome_ticket < cursor:
                        result = {"id": item_id, "type": "MATERIAL", "count": count}
                        if outcome:
                            quote = outcome_source.quote(outcome_buffs, recipe.id, item_id=item_id, count=count)
                            outcome_quotes.append({"index": index, **quote})
                            result = quote["result"]
                        secondary.append(result)
                        break
            elif given is not None and given["outcome"] is not None:
                raise bad()
            tickets.append({"success": roll, "outcome": outcome_ticket})
        after = copy.deepcopy(original)
        after["workers"][ident]["ap"] -= terms.ap_cost * times
        delta = Counter({value["id"]: -value["count"] for value in debits})
        delta[primary["id"]] += primary["count"]
        for value in secondary:
            delta[value["id"]] += value["count"]
        if any(abs(value) > 2_000_000_000 for value in delta.values()):
            raise bad()
        definition = {
            "schema": BONUS_SCHEMA if bonus else R6_SCHEMA if r6 else ORIGINAL_COST_SCHEMA if original_cost else OUTCOME_SCHEMA if outcome else ENVIRONMENT_SCHEMA if environment else FAMILY_SCHEMA if family else SELECTED_SCHEMA if selection else SCHEMA,
            "policy": dict(BONUS_POLICY if bonus else R6_POLICY if r6 else ORIGINAL_COST_POLICY if original_cost else OUTCOME_POLICY if outcome else ENVIRONMENT_POLICY if environment else FAMILY_POLICY if family else SELECTED_POLICY if selection else POLICY),
            "data_hash": skills.workshop.data_hash,
            "workshop_catalog_hash": skills.workshop.hash,
            "skill_catalog_hash": skills.hash,
            "slot_id": slot_id,
            "worker_id": ident,
            "formula_id": formula_id,
            "times": times,
            "qualifications": copy.deepcopy(qualifications),
            "active_buff_ids": list(terms.active_buff_ids),
            "probability": _fraction(probability),
            "unit_ap_cost": _fraction(terms.ap_cost),
            "ap_debit": _fraction(terms.ap_cost * times),
            "gross_debits": debits,
            "primary": primary,
            "secondary": secondary,
            "inventory_delta": dict(sorted(delta.items())),
            "trace": tickets,
            "frame_before": morale._pack(original),
            "frame_after": morale._pack(after),
        }
        if selection:
            definition["selection_catalog_hash"] = selected.hash
        if family:
            definition["family_catalog_hash"] = family_source.hash
        if environment:
            definition["environment_catalog_hash"] = environment_source.hash
            definition["environment_quotes"] = {ident: environment_source.quote(ident, recipe.id, original)
                for ident in terms.active_buff_ids if ident in environment_source.rules}
        if outcome:
            definition["outcome_catalog_hash"] = outcome_source.hash
            definition["outcome_configuration"] = outcome_configuration
            definition["outcome_quotes"] = outcome_quotes
        if original_cost:
            definition["original_cost_catalog_hash"] = original_cost_catalog.hash
            definition["original_cost_quotes"] = {buff: original_cost_catalog.quote(buff, recipe.id)
                for buff in terms.active_buff_ids if buff in original_cost_catalog.rules}
        if r6:
            definition["r6_catalog_hash"] = r6_catalog.hash
            definition["r6_quotes"] = {buff: r6_catalog.workshop_quote(buff, recipe.id, original, qualifications)
                for buff in terms.active_buff_ids if buff in r6_catalog.rules}
        if bonus:
            definition.update(bonus_catalog_hash=bonus_catalog.hash, bonus_before=bonus_before,
                bonus_after=bonus_after, bonus_plan=bonus_plan)
        return ProcessingPlan(json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True))
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        ZeroDivisionError,
        OverflowError,
    ) as error:
        raise bad() from error


def features(definition):
    """Use one schema/optional-source interpretation for plans, replay and receipts."""
    from terralocal.server.domain import building_workshop_state as source

    schemas = {SCHEMA: source.SCHEMA, SELECTED_SCHEMA: source.SELECTED_SCHEMA, FAMILY_SCHEMA: source.FAMILY_SCHEMA,
        ENVIRONMENT_SCHEMA: source.ENVIRONMENT_SCHEMA, OUTCOME_SCHEMA: source.OUTCOME_SCHEMA,
        ORIGINAL_COST_SCHEMA: source.ORIGINAL_COST_SCHEMA, R6_SCHEMA: source.R6_SCHEMA, BONUS_SCHEMA: source.BONUS_SCHEMA}
    if type(definition) is not dict or type(definition.get("schema")) is not str or definition["schema"] not in schemas:
        raise bad()
    wrapped = {"workshop_context": {**definition, "schema": schemas[definition["schema"]]}}
    return {"selection": source.selection_enabled(wrapped), "family": source.family_enabled(wrapped),
        "environment": source.environment_enabled(wrapped), "outcome": source.outcome_enabled(wrapped),
        "original_cost": source.original_cost_enabled(wrapped), "r6": source.r6_enabled(wrapped),
        "bonus": source.bonus_enabled(wrapped)}


def replay(data, definition):
    """Check complete internal consistency; the owning transaction must bind authenticity."""
    try:
        if type(definition) is not dict:
            raise bad()
        flags = features(definition)
        rebuilt = plan(
            data,
            morale._unpack(data.building_morale_rules, definition["frame_before"]),
            definition["qualifications"],
            definition["slot_id"],
            definition["formula_id"],
            definition["times"],
            trace=definition["trace"],
            bonus_state=definition.get("bonus_before") if flags["bonus"] else None,
            **flags,
        )
        if not same_json_value(rebuilt.definition(), definition):
            raise bad()
        return rebuilt
    except (DomainError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
        raise bad() from error
