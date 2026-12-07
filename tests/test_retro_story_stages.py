"""Zero-cost archive story progression using owned synthetic saves."""

import copy
from concurrent.futures import ThreadPoolExecutor

import pytest
import test_retro_wallet as support
from fastapi.testclient import TestClient

from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.story_stages import RETRO_POLICY
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.protocol.delta import apply
from terralocal.server.services.backups import BackupService, recover_backup
from terralocal.server.services.runtime import Runtime

STORY = "owned/archive_intro"
PRELUDE = "owned/ordinary_battle_prelude"


def make_story(tmp_path, monkeypatch, kind, *, diamonds=2, base_story=True, cost=0,
               ticket_cost=0, ticket_item=None):
    data = support.fixture_tables()
    for table in (data["stage_table"]["stages"], data["retro_table"]["stageList"]):
        table["test_1"].update(stageType=kind, isStoryOnly=True, levelId=None, canPractice=False,
            canBattleReplay=False, apCost=0, apFailReturn=0, apProtectTimes=0, etCost=0, etItemId=None,
            goldGain=0, expGain=0, loseGoldGain=0, loseExpGain=0, passFavor=0, completeFavor=0,
            diamondOnceDrop=0, unlockCondition=[], stageDropInfo={"firstPassRewards": []})
        table["test_2"]["unlockCondition"] = [{"stageId": "test_1", "completeState": "COMPLETE"}]
    data["stage_table"]["stages"]["test_1"]["isStoryOnly"] = base_story
    data["retro_table"]["stageList"]["test_1"].update(diamondOnceDrop=diamonds, apCost=cost,
                                                     etCost=ticket_cost, etItemId=ticket_item)
    for key, stage_id in ((STORY, "test_1"), (PRELUDE, "test_2")):
        data["story_table"][key] = {**copy.deepcopy(data["story_table"]["synthetic_intro"]),
            "id": key, "completedRewards": [], "setProgress": -1,
            "trigger": {"type": "BEFORE_BATTLE", "key": stage_id, "useRegex": False}}
    monkeypatch.setattr(support, "fixture_tables", lambda: data)
    return support.create_runtime(tmp_path)


@pytest.fixture(params=["MAIN", "ACTIVITY", "SPECIAL_STORY"])
def plot(tmp_path, monkeypatch, request):
    rt, secret = make_story(tmp_path, monkeypatch, request.param)
    with TestClient(create_game_app(rt)) as client:
        yield rt, secret, client
    rt.database.close()


def finish(client, secret, key, story=STORY):
    return client.post("/story/finishStory", json={"storyId": story},
                       headers={"secret": secret, "seqnum": key})


def diamond(rt):
    return support.user(rt)["status"]["freeDiamond"]


def test_story_requires_owned_block_then_clears_and_rewards_the_selected_definition_once(plot):
    rt, secret, client = plot
    held = support.rows(rt.database.path)
    assert finish(client, secret, "locked").status_code == 400
    assert support.rows(rt.database.path) == held
    support.post(rt, client, secret, support.RETRO_ID, "own")
    before, balance = support.user(rt), diamond(rt)
    first = finish(client, secret, "first")
    assert first.status_code == 200, first.text
    after = support.user(rt)
    assert first.json()["items"] == [{"id": "4002", "type": "DIAMOND", "count": 2}]
    assert diamond(rt) == balance + 2
    assert apply(before, first.json()["playerDataDelta"]) == after
    assert after["dungeon"]["stages"]["test_1"]["state"] == 3
    assert after["dungeon"]["stages"]["test_2"]["state"] == 0
    assert finish(client, secret, "first").json() == first.json()
    assert finish(client, secret, "new-sequence").json()["items"] == []
    assert diamond(rt) == balance + 2
    with rt.database.transaction(write=False) as session:
        row = session.get(m.StageProgress, (1, "test_1"))
        assert (row.stars, row.clear_count, row.start_count, row.first_clear_claimed) == (3, 1, 0, True)
        assert session.query(m.BattleSession).count() == 0
        event = session.query(m.DomainEvent).filter_by(event_type="StoryStageFinished").one()
        assert event.payload["policy"] == RETRO_POLICY and event.payload["stage_source"] == "retro_table"
        assert event.payload["stage_definition_sha256"] == rt.data.retro.stages["test_1"].sha256
        assert session.query(m.DomainEvent).filter_by(event_type="BattleFinished").count() == 0


def test_legacy_read_flags_repair_in_the_unlock_delta_without_backpay(plot):
    rt, secret, client = plot
    with rt.database.transaction() as session:
        profile = session.get(m.PlayerProfile, 1)
        profile.flags = {**profile.flags, "story": {STORY: 1}}
    balance = diamond(rt)
    rt.sync(secret)
    with rt.database.transaction(write=False) as session:
        assert session.get(m.StageProgress, (1, "test_1")) is None
    before = support.user(rt)
    response = support.post(rt, client, secret, support.RETRO_ID, "own")
    after = support.user(rt)
    assert apply(before, response.json()["playerDataDelta"]) == after
    assert after["dungeon"]["stages"]["test_1"]["state"] == 3
    assert diamond(rt) == balance
    assert finish(client, secret, "already-read").json()["items"] == []
    with rt.database.transaction(write=False) as session:
        assert session.get(m.StageProgress, (1, "test_1")).clear_count == 1
        event = session.query(m.DomainEvent).filter_by(event_type="StoryStageFinished").one()
        assert event.payload["legacy_progress_only"] is True


def test_reward_failure_rolls_back_story_stage_flags_missions_and_receipt(plot, monkeypatch):
    rt, secret, client = plot
    support.post(rt, client, secret, support.RETRO_ID, "own")
    held = support.rows(rt.database.path)
    def fail(self, bundles):
        raise DomainError("QA_STORY_REWARD_FAILURE", "owned rollback probe", 409)
    monkeypatch.setattr(Context, "rewards", fail)
    response = finish(client, secret, "fault")
    assert response.status_code == 409
    assert support.rows(rt.database.path) == held


def test_concurrent_story_requests_pay_once(plot):
    rt, secret, client = plot
    support.post(rt, client, secret, support.RETRO_ID, "own")
    balance = diamond(rt)
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda key: finish(client, secret, key), ["one", "two"]))
    assert [r.status_code for r in responses] == [200, 200]
    assert sum(sum(x["count"] for x in r.json()["items"]) for r in responses) == 2
    assert diamond(rt) == balance + 2
    with rt.database.transaction(write=False) as session:
        assert session.query(m.StoryCompletion).filter_by(story_id=STORY).count() == 1
        assert session.get(m.StageProgress, (1, "test_1")).clear_count == 1


def test_completed_story_backup_and_cold_receipt_keep_all_rows(plot, tmp_path):
    rt, secret, client = plot
    support.post(rt, client, secret, support.RETRO_ID, "own")
    original = finish(client, secret, "paid").json()
    expected = support.rows(rt.database.path)
    saved = BackupService(rt).create()
    recovered = tmp_path / "recovered-plot.sqlite3"
    recover_backup(rt.settings, saved["name"], recovered)
    assert support.rows(recovered) == expected and len(expected) == 89
    rt.database.close()
    restarted = Runtime(rt.settings)
    try:
        assert support.rows(restarted.database.path) == expected
        with TestClient(create_game_app(restarted)) as cold:
            assert finish(cold, secret, "paid").json() == original
        assert support.rows(restarted.database.path) == expected
    finally:
        restarted.database.close()


def test_closed_new_story_is_atomic_and_already_completed_story_is_a_noop(plot):
    rt, secret, client = plot
    support.post(rt, client, secret, support.RETRO_ID, "own")
    support.set_time(rt, 25)
    held = support.rows(rt.database.path)
    response = finish(client, secret, "closed")
    assert response.status_code == 409 and "STORY_STAGE_NOT_OPEN" in response.text
    assert support.rows(rt.database.path) == held
    support.set_time(rt, support.AT)
    assert finish(client, secret, "open").status_code == 200
    balance = diamond(rt)
    support.set_time(rt, 25)
    assert finish(client, secret, "completed-closed").json()["items"] == []
    assert diamond(rt) == balance
    with rt.database.transaction(write=False) as session:
        assert session.get(m.StageProgress, (1, "test_1")).clear_count == 1


def test_zero_diamond_story_never_invents_a_reward(tmp_path, monkeypatch):
    rt, secret = make_story(tmp_path, monkeypatch, "SPECIAL_STORY", diamonds=0)
    try:
        with TestClient(create_game_app(rt)) as client:
            support.post(rt, client, secret, support.RETRO_ID, "own")
            balance = diamond(rt)
            response = finish(client, secret, "free")
            assert response.status_code == 200 and response.json()["items"] == []
            assert diamond(rt) == balance
            assert support.user(rt)["dungeon"]["stages"]["test_1"]["state"] == 3
    finally:
        rt.database.close()


def test_selected_story_flag_is_used_even_when_expired_base_was_not_story_only(tmp_path, monkeypatch):
    rt, secret = make_story(tmp_path, monkeypatch, "ACTIVITY", base_story=False)
    try:
        with TestClient(create_game_app(rt)) as client:
            support.post(rt, client, secret, support.RETRO_ID, "own")
            response = finish(client, secret, "selected")
            assert response.status_code == 200 and response.json()["items"][0]["count"] == 2
            assert support.user(rt)["dungeon"]["stages"]["test_1"]["state"] == 3
    finally:
        rt.database.close()


def test_nonzero_story_cost_is_rejected_without_mutation(tmp_path, monkeypatch):
    rt, secret = make_story(tmp_path, monkeypatch, "ACTIVITY", cost=1)
    try:
        with TestClient(create_game_app(rt)) as client:
            support.post(rt, client, secret, support.RETRO_ID, "own")
            held = support.rows(rt.database.path)
            response = finish(client, secret, "unsupported")
            assert response.status_code == 501
            assert support.rows(rt.database.path) == held
    finally:
        rt.database.close()


def test_ordinary_battle_prelude_only_records_reading(tmp_path, monkeypatch):
    rt, secret = make_story(tmp_path, monkeypatch, "ACTIVITY")
    try:
        with TestClient(create_game_app(rt)) as client:
            support.post(rt, client, secret, support.RETRO_ID, "own")
            balance = diamond(rt)
            assert finish(client, secret, "prelude", PRELUDE).status_code == 200
            assert diamond(rt) == balance
            with rt.database.transaction(write=False) as session:
                assert session.get(m.StageProgress, (1, "test_2")) is None
                assert session.get(m.StoryCompletion, (1, PRELUDE)) is not None
    finally:
        rt.database.close()


def test_event_ticket_cost_cannot_become_a_free_story_clear(tmp_path, monkeypatch):
    rt, secret = make_story(tmp_path, monkeypatch, "ACTIVITY", ticket_cost=1, ticket_item="4001")
    try:
        with TestClient(create_game_app(rt)) as client:
            support.post(rt, client, secret, support.RETRO_ID, "own")
            held = support.rows(rt.database.path)
            response = finish(client, secret, "ticket")
            assert response.status_code == 501
            assert support.rows(rt.database.path) == held
    finally:
        rt.database.close()


@pytest.mark.parametrize(("ticket_cost", "ticket_item"), [(-1, None), (7, "")])
def test_inactive_ticket_fields_do_not_block_a_zero_cost_story(tmp_path, monkeypatch, ticket_cost, ticket_item):
    rt, secret = make_story(tmp_path, monkeypatch, "MAIN", ticket_cost=ticket_cost, ticket_item=ticket_item)
    try:
        with TestClient(create_game_app(rt)) as client:
            support.post(rt, client, secret, support.RETRO_ID, "own")
            balance = diamond(rt)
            response = finish(client, secret, "inactive-ticket")
            assert response.status_code == 200 and response.json()["items"][0]["count"] == 2
            assert diamond(rt) == balance + 2
    finally:
        rt.database.close()
