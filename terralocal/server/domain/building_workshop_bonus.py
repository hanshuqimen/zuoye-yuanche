"""Pure counter transitions; no player grants, random rolls, AP or save writes."""

import json
from dataclasses import dataclass
from fractions import Fraction

from terralocal.server.gamedata.building_workshop_bonus import BonusCatalog, bad
from terralocal.server.json_values import same_json_value

SCHEMA = "building-workshop-bonus-plan-v1"
MAX_STEPS = 10_000
POLICY = {
    "scope": "explicit-positive-fully-paid-counter-transitions-only",
    "natural_successes": "internal-bound-processing-rolls-not-player-request-fields",
    "guaranteed": "one-byproduct-on-the-same-failed-eligible-processing-step",
    "budget-outcomes-wallet-persistence-and-authenticity": "separate-required-transaction",
    "native_consumption_verified": False,
}


@dataclass(frozen=True)
class BonusPlan:
    _definition: str

    def definition(self):
        return json.loads(self._definition)


def plan(catalog, char_id, *, phase, level, formula_id, paid_ap_cost, before, natural_successes):
    """Describe a full known batch; never default missing counters or reroll outcomes."""
    try:
        if (type(catalog) is not BonusCatalog or type(natural_successes) not in (list, tuple)
                or not 1 <= len(natural_successes) <= MAX_STEPS
                or any(type(value) is not bool for value in natural_successes)):
            raise bad()
        quote = catalog.quote(char_id, phase=phase, level=level, formula_id=formula_id, paid_ap_cost=paid_ap_cost)
        original = catalog.validate(before)
        current, steps = catalog.validate(original), []
        for index, success in enumerate(natural_successes):
            changes, guaranteed = [], False
            for rule in quote["rules"]:
                prior = current[char_id][rule["index"]]
                gain = quote["display_units"] if not success and rule["eligible"] else 0
                updated = prior + gain
                triggered = updated >= rule["threshold"]
                if triggered:
                    updated -= rule["threshold"]
                    if guaranteed:
                        raise bad()
                    guaranteed = True
                current[char_id][rule["index"]] = updated
                changes.append({"buff_id": rule["buff_id"], "before": prior, "gain": gain,
                    "after": updated, "guaranteed": triggered})
            catalog.validate(current)
            steps.append({"index": index, "natural_success": success, "guaranteed": guaranteed,
                "produces_secondary": success or guaranteed, "changes": changes})
        definition = {"schema": SCHEMA, "policy": dict(POLICY), "catalog_hash": catalog.hash,
            "data_hash": catalog.data_hash, "quote": quote, "before": original, "after": current,
            "natural_successes": list(natural_successes), "steps": steps}
        return BonusPlan(json.dumps(definition, ensure_ascii=False, allow_nan=False, sort_keys=True))
    except (KeyError, TypeError, AttributeError, ValueError, IndexError, OverflowError, ZeroDivisionError) as error:
        raise bad() from error


def replay(catalog, definition):
    """Internal consistency only; a future player transaction must bind both ends."""
    try:
        if type(definition) is not dict:
            raise bad()
        quote = definition["quote"]
        cost = quote["paid_ap_cost"]
        rebuilt = plan(catalog, quote["char_id"], **quote["qualification"], formula_id=quote["formula_id"],
            paid_ap_cost=Fraction(cost["numerator"], cost["denominator"]), before=definition["before"],
            natural_successes=definition["natural_successes"])
        if not same_json_value(rebuilt.definition(), definition):
            raise bad()
        return rebuilt
    except (KeyError, TypeError, AttributeError, ValueError, IndexError, OverflowError, ZeroDivisionError) as error:
        raise bad() from error
