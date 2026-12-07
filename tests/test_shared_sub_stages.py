"""Paid shared SUB identity, empirical policies and ordinary battle contracts."""

import pytest
from test_native_battle_finish import complete, encoded
from test_native_battle_start import begin, body
from test_retro_wallet import rows
from test_shared_predefined_stages import fixed as fixed

from terralocal.server.gamedata import battle_rules as profile
from terralocal.server.gamedata.drops import write_catalog
from terralocal.server.gamedata.penguin import compile_penguin
from terralocal.server.gamedata.repository import canonical
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply

SUB = {"stageType": "SUB", "appearanceStyle": "SUB", "isPredefined": False, "mainStageId": "test_1",
       "apCost": 18, "apFailReturn": 18, "canPractice": True, "canBattleReplay": True, "canMultipleBattle": True,
       "stageDropInfo": {"firstPassRewards": [], "firstCompleteRewards": [], "displayDetailRewards": [
           {"id": "material", "type": "MATERIAL", "dropType": "NORMAL", "occPercent": "SOMETIMES"},
           {"id": "4002", "type": "DIAMOND", "dropType": "COMPLETE", "occPercent": "ALWAYS"}]}}


def policy(rt):
    # The inherited zero-cost fixture starts below this paid stage's cost.
    # Fund only these two owned QA saves; production sanity rules stay intact.
    with rt.database.transaction() as session:
        session.get(m.SanityState, 1).current = 50
    pattern = {"pattern_matrix": [{"stageId": "shared", "start": 1, "end": None, "times": 2, "quantity": 2,
                                   "pattern": {"drops": [{"itemId": "material", "quantity": 1}]}}]}
    public = [{"stageId": "shared", "stageType": "SUB", "apCost": 18, "existence": {"CN": {"exist": True}},
               "dropInfos": [{"itemId": "material", "bounds": {"lower": 1, "upper": 1}}]}]
    paths = rt.settings.data_dir / "patterns.json", rt.settings.data_dir / "public-stages.json"
    for path, value in zip(paths, (pattern, public), strict=True):
        path.write_bytes(canonical(value))
    with pytest.raises(ValueError, match="没有与 GameData 匹配"):
        compile_penguin(*paths, rt.data)  # Legacy v1 compiler remains unchanged.
    result, _ = compile_penguin(*paths, rt.data, at=1_800_000_000)
    assert result.stage_sources == {"shared": "stage_table"}
    write_catalog(result, rt.settings.data_dir)
    rt.drop_rules = result.rules(rt.data)


@pytest.mark.parametrize("fixed", [SUB], indirect=True)
def test_paid_sub_all_keeps_own_progress_and_awards_matched_patterns(fixed):
    rt, secret, client = fixed
    policy(rt)
    before = rt.sync(secret)["user"]
    command = {**body(), "stageId": "shared"}
    started = begin(client, secret, command)
    assert started.status_code == 200, started.text
    assert rt.sync(secret)["user"]["status"]["ap"] == before["status"]["ap"] - 18
    held = rt.sync(secret)["user"]
    result = complete(client, secret, encoded(started.json()["battleId"], state=3, changes={"stageId": "shared"}))
    assert result.status_code == 200, result.text
    after = rt.sync(secret)["user"]
    assert apply(held, result.json()["playerDataDelta"]) == after
    assert after["inventory"].get("material", 0) == before["inventory"].get("material", 0) + 1
    assert after["dungeon"]["stages"]["shared"]["state"] == 3
    assert after["dungeon"]["stages"]["test_1"] == before["dungeon"]["stages"]["test_1"]
    assert after["status"]["freeDiamond"] == before["status"]["freeDiamond"] + 1


@pytest.mark.parametrize("fixed", [SUB], indirect=True)
def test_shared_sub_practice_has_no_catalog_dependency_or_awards(fixed):
    rt, secret, client = fixed
    before = rt.sync(secret)["user"]
    started = begin(client, secret, {**body(), "stageId": "shared", "usePracticeTicket": True})
    assert started.status_code == 200, started.text
    result = complete(client, secret, encoded(started.json()["battleId"], state=3, changes={"stageId": "shared"}))
    assert result.status_code == 200 and result.json()["rewards"] == result.json()["firstRewards"] == []
    after = rt.sync(secret)["user"]
    assert after["status"] == before["status"] and after["inventory"] == before["inventory"]
    assert after["dungeon"]["stages"]["shared"]["state"] == 0
    assert after["dungeon"]["stages"]["shared"]["practiceTimes"] == 1


@pytest.mark.parametrize("fixed", [SUB], indirect=True)
def test_shared_sub_requires_profile_and_drop_catalog_before_cost(fixed, monkeypatch):
    rt, secret, client = fixed
    command = {**body(), "stageId": "shared"}
    held = rows(rt.database.path)
    assert begin(client, secret, command, "missing").status_code == 503
    assert rows(rt.database.path) == held
    monkeypatch.setattr(profile, "STAGE_HASH", "unrecognized")
    assert begin(client, secret, command, "unknown").status_code == 501
    assert rows(rt.database.path) == held


@pytest.mark.parametrize("fixed", [SUB], indirect=True)
def test_shared_sub_failure_refunds_paid_cost_once(fixed):
    rt, secret, client = fixed
    policy(rt)
    ap = rt.sync(secret)["user"]["status"]["ap"]
    started = begin(client, secret, {**body(), "stageId": "shared"})
    assert started.status_code == 200, started.text
    wire = encoded(started.json()["battleId"], changes={"stageId": "shared", "giveUp": 1})
    assert complete(client, secret, wire).json()["apFailReturn"] == 18
    assert complete(client, secret, wire, "new-seq").json()["apFailReturn"] == 18
    assert rt.sync(secret)["user"]["status"]["ap"] == ap
