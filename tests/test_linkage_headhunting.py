"""Owned collaboration rule/sequence fixtures; no game files or file checksums."""

from copy import deepcopy

import pytest
from test_limited_headhunting import POOL, fixture_data

from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.linkage_headhunting import LinkageProgress
from terralocal.server.gamedata.headhunting_rules import HeadHuntingRules
from tools.research.import_headhunting_rules import freeze_loaded

R6, MH, LOOP = "LINKAGE_R6_01", "LINKAGE_MH_01", "LINKAGE_LOOP6_NEW5"


def fixture_rule(rule_id=R6, five_count=2):
    data, table, _, _, detail = fixture_data()
    target, fives = "char_limited_qa_5_0", [f"char_limited_qa_4_{i}" for i in range(five_count)]
    definition = table["gachaPoolClient"][0]
    definition.update(gachaRuleType="LINKAGE", LMTGSID=None, limitParam=None,
        linkageRuleId=rule_id, linkageParam={"loopTarget6Count":120,"guaranteeTarget6Char":target}
        if rule_id == LOOP else {"guaranteeTarget6Count":120})
    info = detail["detailInfo"]
    info.update(limitedChar=None, weightUpCharInfoList=None,
        upCharInfo={"perCharList":[{"rarityRank":5,"charIdList":[target],"percent":.5,"count":1},
            {"rarityRank":4,"charIdList":fives,"percent":.5/five_count,"count":five_count}]})
    rules = {"schema_version":1,"gamedata_hash":data.manifest["hash"],"source_url":"fixture://owned-linkage",
        "source_sha256":"b"*64,"pools":{POOL:{"rule_type":"LINKAGE","detail":detail}}}
    return data, definition, detail, rules


def compile_rule(rule_id=R6, five_count=2):
    data, _, _, rules = fixture_rule(rule_id, five_count)
    return HeadHuntingRules.model_validate(rules).validate_data(data)[POOL]


@pytest.mark.parametrize("rule_id,five_count",[(R6,2),(MH,1),(LOOP,1),(LOOP,2)])
def test_exact_rule_parameters_and_independent_pool_group(rule_id,five_count):
    data, definition, detail, rules = fixture_rule(rule_id,five_count)
    model = HeadHuntingRules.model_validate(rules)
    bound = model.validate_data(data)[POOL]
    assert bound["group"] == "LINKAGE_"+POOL
    assert bound["first_guarantee"] == 10
    assert bound["up_rates"] == {5:5000,4:5000}
    assert bound["linkage"] == {"rule_id":rule_id,"ceiling":120,"loop":rule_id==LOOP,
        "target":"char_limited_qa_5_0","featured_five":[f"char_limited_qa_4_{i}" for i in range(five_count)],
        "paired_five":five_count==2,"first_five_after":50 if rule_id==LOOP else None}
    loaded=freeze_loaded([{"gachaPoolId":POOL,"gachaPoolDetail":detail}],data,[POOL],
        source_identity="b"*64,source_url="fixture://owned-linkage")
    assert loaded.model_dump()==model.model_dump()
    other=deepcopy(definition)
    other["gachaPoolId"]="LINKAGE_QA_OTHER"
    data.table("gacha_table")["gachaPoolClient"].append(other)
    rules["pools"][other["gachaPoolId"]]=deepcopy(rules["pools"][POOL])
    both=HeadHuntingRules.model_validate(rules).validate_data(data)
    assert both[POOL]["group"]!=both[other["gachaPoolId"]]["group"]


@pytest.mark.parametrize("damage",["unknown-rule","missing-param","extra-param","bool-count","wrong-count",
    "wrong-target","other-mode","wrong-five-count","extra-up","limited-flag","weight-up","groups"])
def test_incomplete_or_conflicting_metadata_is_rejected(damage):
    data, definition, detail, rules=fixture_rule(LOOP,2)
    if damage=="unknown-rule":
        definition["linkageRuleId"]="LINKAGE_UNKNOWN"
    elif damage=="missing-param":
        definition["linkageParam"]=None
    elif damage=="extra-param":
        definition["linkageParam"]["unobserved"]=1
    elif damage=="bool-count":
        definition["linkageParam"]["loopTarget6Count"]=True
    elif damage=="wrong-count":
        definition["linkageParam"]["loopTarget6Count"]=119
    elif damage=="wrong-target":
        definition["linkageParam"]["guaranteeTarget6Char"]="char_limited_qa_5_1"
    elif damage=="other-mode":
        definition["limitParam"]={"freeCount":300}
    elif damage=="wrong-five-count":
        definition.update(linkageRuleId=MH,linkageParam={"guaranteeTarget6Count":120})
    elif damage=="extra-up":
        detail["detailInfo"]["upCharInfo"]["perCharList"].append(
            {"rarityRank":3,"charIdList":["char_limited_qa_3_0"],"percent":.2,"count":1})
    elif damage=="limited-flag":
        detail["detailInfo"]["limitedChar"]=["char_limited_qa_5_0"]
    elif damage=="weight-up":
        detail["detailInfo"]["weightUpCharInfoList"]=[{"rarityRank":5,"charId":"char_limited_qa_5_1","weight":500}]
    else:
        detail["detailInfo"]["gachaObjGroups"]=[{"groupType":0,"startIndex":0,"endIndex":1}]
    with pytest.raises(ValueError):
        HeadHuntingRules.model_validate(rules).validate_data(data)


@pytest.mark.parametrize("rule_id,five_count",[(R6,2),(MH,1),(LOOP,1),(LOOP,2)])
def test_120th_draw_forces_target_and_loop_is_distinct_from_once(rule_id,five_count):
    progress=LinkageProgress(compile_rule(rule_id,five_count)["linkage"])
    target=progress.rule["target"]
    for index in range(1,120):
        assert not progress.force_target
        progress.record(5 if index==99 else 2,"off_six" if index==99 else "three")
    assert progress.force_target
    with pytest.raises(DomainError,match="联动"):
        deepcopy(progress).record(5,"off_six")
    progress.record(5,target)
    assert progress.target_misses==0
    for index in range(1,120):
        progress.record(5 if index==99 else 2,"off_six" if index==99 else "three")
    assert progress.force_target==(rule_id==LOOP)


def test_natural_target_restarts_every_loop_but_disables_legacy_ceiling():
    for rule_id in (R6,LOOP):
        progress=LinkageProgress(compile_rule(rule_id,2)["linkage"])
        progress.record(5,progress.rule["target"])
        assert not progress.force_target
        assert progress.player_param()==({"must6":False,"next5":True,"next5Char":""} if rule_id==R6 else
            {"must6Count":120,"must6Char":progress.rule["target"],"next5":False,"next5Char":""})
        for index in range(1,120):
            progress.record(5 if index==99 else 2,"off_six" if index==99 else "three")
        assert progress.force_target==(rule_id==LOOP)


@pytest.mark.parametrize("rule_id",[R6,LOOP])
def test_first_featured_five_guarantees_other_on_next_five_only_once(rule_id):
    progress=LinkageProgress(compile_rule(rule_id,2)["linkage"])
    first,second=progress.rule["featured_five"]
    progress.record(4,"off_five")
    progress.record(4,first)
    progress.record(5,"off_six")
    progress.record(2,"three")
    assert progress.next_five==[second]
    with pytest.raises(DomainError):
        deepcopy(progress).record(4,first)
    progress.record(4,second)
    assert progress.pair_used and not progress.next_five
    progress.record(4,first)
    progress.record(4,"off_five")
    assert not progress.next_five


@pytest.mark.parametrize("five_count",[1,2])
def test_first_50_rule_waits_for_a_five_star_instead_of_forcing_rarity(five_count):
    progress=LinkageProgress(compile_rule(LOOP,five_count)["linkage"])
    for index in range(50):
        progress.record(4 if index==9 else 2,"off_five" if index==9 else "three")
    assert progress.next_five==progress.rule["featured_five"]
    assert progress.player_param()["next5Char"]==",".join(progress.rule["featured_five"])
    progress.record(2,"three")
    progress.record(5,progress.rule["target"])
    assert progress.next_five==progress.rule["featured_five"]
    with pytest.raises(DomainError):
        deepcopy(progress).record(4,"off_five")
    progress.record(4,progress.rule["featured_five"][0])
    assert progress.next_five==(progress.rule["featured_five"][1:] if five_count==2 else [])


def test_early_featured_five_consumes_50_rule_and_hard_six_pity_is_checked():
    progress=LinkageProgress(compile_rule(LOOP,1)["linkage"])
    progress.record(4,progress.rule["featured_five"][0])
    for _ in range(50):
        progress.record(2,"three")
    assert not progress.next_five
    progress.record(4,"off_five")
    for _ in range(46):
        progress.record(2,"three")
    with pytest.raises(DomainError):
        progress.record(2,"three")


@pytest.mark.parametrize("damage",["disabled","other-count"])
def test_unobserved_first_ten_guarantee_is_not_inferred(damage):
    data, definition, _, rules=fixture_rule()
    if damage=="disabled":
        definition["guarantee5Avail"]=0
    else:
        definition["guarantee5Count"]=11
    with pytest.raises(ValueError):
        HeadHuntingRules.model_validate(rules).validate_data(data)
