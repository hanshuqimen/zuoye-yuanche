"""Selected usage counters retain uncertainty and reject ambiguous receipts."""

from dataclasses import FrozenInstanceError

import pytest

from terralocal.server.domain.battle_usage import CODEC, MAX_ROWS, MAX_TOTAL, BattleUsage, restore_usage
from terralocal.server.domain.errors import DomainError
from terralocal.server.protocol.battle_usage import decode_usage


def skill(actor="char_authored", name="skill_authored", count=2):
    return {"Key": {"charId": actor, "skillId": name}, "Value": count}


def test_unknown_pools_and_known_empty_pools_remain_distinct():
    unknown = decode_usage({})
    assert unknown == decode_usage({"charStats": None, "skillTrigStats": None})
    empty = decode_usage({"charStats": [], "skillTrigStats": []})
    assert empty != unknown
    for facts in (unknown, empty):
        assert restore_usage(facts.canonical()) == facts


def test_actor_and_skill_identity_are_preserved_sorted_without_merging():
    facts = decode_usage({"skillTrigStats": [skill("actor_b", count=0), skill("actor_a"),
                                            skill("actor_a", "other_skill", 4)]})
    assert facts.skills == (("actor_a", "other_skill", 4), ("actor_a", "skill_authored", 2),
                            ("actor_b", "skill_authored", 0))
    assert facts.characters is None


def test_bracketed_shared_skill_identifier_is_preserved():
    facts = decode_usage({"skillTrigStats": [skill(name="skill_authored[2]")]})
    assert facts.skills == (("char_authored", "skill_authored[2]", 2),)


@pytest.mark.parametrize("name", ["skill[]", "skill[-1]", "skill[2]suffix", "skill[1][2]"])
def test_malformed_skill_suffixes_are_not_accepted_as_shared_skills(name):
    with pytest.raises(DomainError):
        decode_usage({"skillTrigStats": [skill(name=name)]})


def test_decoding_is_immutable_and_discards_unselected_telemetry():
    source = {"skillTrigStats": [skill()], "access": "authored-unused", "clientAntiCheatLog": ["unused"]}
    facts = decode_usage(source)
    source["skillTrigStats"][0]["Value"] = 999
    view = facts.canonical()
    view["skills"][0][2] = 999
    assert facts.skills == (("char_authored", "skill_authored", 2),)
    assert "unused" not in repr(facts)
    with pytest.raises(FrozenInstanceError):
        facts.skills = None


@pytest.mark.parametrize("source", [
    None, [], {"skillTrigStats": {}}, {"skillTrigStats": [None]},
    {"skillTrigStats": [{"Key": {"charId": "actor"}, "Value": 1}]},
    {"skillTrigStats": [{"Key": {"charId": "actor", "skillId": "skill", "extra": 1}, "Value": 1}]},
    {"skillTrigStats": [{**skill(), "extra": 1}]},
    {"skillTrigStats": [skill(), skill()]},
    {"skillTrigStats": [skill(count=True)]}, {"skillTrigStats": [skill(count=1.0)]},
    {"skillTrigStats": [skill(count=-1)]}, {"skillTrigStats": [skill(count=MAX_TOTAL + 1)]},
    {"skillTrigStats": [skill("actor_a", count=MAX_TOTAL), skill("actor_b", count=1)]},
    {"skillTrigStats": [skill(None)]}, {"skillTrigStats": [skill("actor\x00") ]},
    {"skillTrigStats": [skill("a" * 129)]}, {"skillTrigStats": [skill(name="")]},
    {"skillTrigStats": [skill(name=True)]},
    {"charStats": [{"Key": {"charId": "actor", "counterType": 0}, "Value": 1}]},
])
def test_malformed_wire_counters_fail_without_partial_facts(source):
    with pytest.raises(DomainError) as error:
        decode_usage(source)
    assert error.value.code == "INVALID_BATTLE_USAGE_STATS"


def test_pool_and_total_budgets_are_independent_for_each_pool():
    rows = [skill("actor_" + str(i), count=0) for i in range(MAX_ROWS)]
    assert len(decode_usage({"skillTrigStats": rows}).skills) == MAX_ROWS
    with pytest.raises(DomainError):
        decode_usage({"skillTrigStats": rows + [skill("one_more", count=0)]})
    facts = decode_usage({"charStats": [{"Key": {"charId": "actor", "counterType": "SPAWN"},
                                        "Value": MAX_TOTAL}], "skillTrigStats": [skill(count=MAX_TOTAL)]})
    assert facts.characters[0][2] == facts.skills[0][2] == MAX_TOTAL


@pytest.mark.parametrize("value", [
    {}, {"codec": "unknown", "characters": None, "skills": None},
    {"codec": CODEC, "characters": None, "skills": None, "access": "unused"},
    {"codec": CODEC, "characters": (), "skills": None},
    {"codec": CODEC, "characters": None, "skills": [["actor", "skill", False]]},
    {"codec": CODEC, "characters": [["actor", "INVALID", 1]], "skills": None},
    {"codec": CODEC, "characters": None, "skills": [["z", "skill", 1], ["a", "skill", 1]]},
])
def test_saved_receipt_has_exact_version_shape_order_and_values(value):
    with pytest.raises(ValueError):
        restore_usage(value)


def test_domain_construction_also_rejects_mutable_and_duplicate_rows():
    with pytest.raises(ValueError):
        BattleUsage(None, [["actor", "skill", 1]])
    with pytest.raises(ValueError):
        BattleUsage(None, (("actor", "skill", 1), ("actor", "skill", 2)))
