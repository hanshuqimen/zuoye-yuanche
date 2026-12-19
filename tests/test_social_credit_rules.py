"""No source files or live game objects are needed to check credit constants."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from terralocal.server.gamedata.social_credit import rules

CONSTANTS = {"useAssistSocialPt": 30, "useAssistSocialPtMaxCount": 1,
             "assistBeUsedSocialPt": {"1": 20}, "creditLimit": 300}


def data(constants, kind="SOCIAL_PT"):
    return SimpleNamespace(constants=constants, manifest={"hash": "a" * 64},
                           item=lambda key: {"itemType": kind})


def test_credit_rule_absence_does_not_enable_from_currency_limit_alone():
    assert rules(data({})) is None and rules(data({"creditLimit": 300})) is None
    resolved = rules(data(deepcopy(CONSTANTS)))
    assert {k: resolved[k] for k in ("use", "use_max", "provided", "provided_max", "limit")} == {
        "use": 30, "use_max": 1, "provided": 20, "provided_max": 1, "limit": 300}


@pytest.mark.parametrize("field,value", [("useAssistSocialPt", True), ("useAssistSocialPtMaxCount", 2),
    ("assistBeUsedSocialPt", {"2": 40}), ("creditLimit", 0), ("creditLimit", True)])
def test_incomplete_or_unproved_credit_rules_are_not_defaulted(field, value):
    constants = deepcopy(CONSTANTS)
    constants[field] = value
    with pytest.raises(ValueError):
        rules(data(constants))


def test_missing_credit_limit_or_wrong_currency_is_refused():
    constants = deepcopy(CONSTANTS)
    constants.pop("creditLimit")
    with pytest.raises(ValueError):
        rules(data(constants))
    with pytest.raises(ValueError):
        rules(data(CONSTANTS, "GOLD"))
