"""Permanent batch and independent GUIDE grants, including normal acquisitions."""
import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from types import SimpleNamespace

import pytest
from test_social_shop import NOW, clock, rows
from test_social_shop import runtime as shop_runtime

from terralocal.server.domain import accounts, mission_groups, operators
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.mission_rules import target
from terralocal.server.gamedata.guide_missions import GuideCatalog, rule
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import PERIODIC_REWARD_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.protocol.sync import SyncDataAssembler
from terralocal.server.services.runtime import Runtime

pytestmark = pytest.mark.parametrize("runtime", ["guide"], indirect=True)
runtime = shop_runtime


def request(client, token, route, body, key="claim"):
    return client.post("/mission/" + route, json=body, headers={"secret": token, "seqnum": key})


def batch(client, token, category="GUIDE", key="batch"):
    return request(client, token, "autoConfirmMissions", {"type": category}, key)


def group(client, token, ident="guide_root", key="group"):
    return request(client, token, "confirmMissionGroup", {"missionGroupId": ident}, key)


def seed_root(runtime, token):
    runtime.sync(token)
    # Opening-only synthetic task qualifications; not fake natural gameplay.
    with runtime.database.transaction() as session:
        for row in session.query(m.MissionProgress).filter_by(account_id=1, period="permanent"):
            if row.mission_id.startswith("g_"):
                row.progress = target(runtime.data.table("mission_table")["missions"][row.mission_id])


def complete_root(runtime, client, token):
    seed_root(runtime, token)
    response = batch(client, token)
    assert response.status_code == 200, response.text
    return response


def test_individual_batch_does_not_grant_group_and_group_uses_normal_acquisition(runtime, client, token):
    response = complete_root(runtime, client, token)
    assert response.json()["items"] == [{"id": "4001", "type": "GOLD", "count": 3}] * 6
    before = runtime.sync(token)["user"]
    assert {key: value for key, value in before["mission"]["missionGroups"].items() if key.startswith("guide_")} == {"guide_root": 0, "guide_next": 0}
    assert not any(r["charId"] == "char_guide" for r in before["troop"]["chars"].values())
    response = group(client, token)
    assert response.status_code == 200, response.text
    grant = response.json()["items"][0]
    assert grant["id"] == "char_guide" and grant["charGet"]["isNew"] is True
    assert grant["charGet"]["itemGet"] == [{"id": "4004", "type": "HGG_SHD", "count": 1}]
    after = runtime.sync(token)["user"]
    assert apply(before, response.json()["playerDataDelta"]) == after
    assert {key: value for key, value in after["mission"]["missionGroups"].items() if key.startswith("guide_")} == {"guide_root": 1, "guide_next": 0}
    assert "g_next_clear" not in after["mission"]["missions"]["GUIDE"]
    assert group(client, token).json() == response.json()
    assert group(client, token, key="new-key").json()["items"] == []
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.OperatorAcquisition, (1, "char_guide", "STANDARD")).count == 1
        assert session.query(m.MissionGroupClaim).count() == 1


def test_duplicate_character_group_reward_preserves_potential_and_rewards_token_and_certificate(runtime, client, token):
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        op, _ = ctx.acquire_operator("char_guide")
        assert op.potential == 0
    complete_root(runtime, client, token)
    response = group(client, token)
    assert response.status_code == 200, response.text
    result = response.json()["items"][0]["charGet"]
    assert result["isNew"] is False and result["potent"]["delta"] == 1
    assert result["itemGet"] == [{"id": "token", "count": 1, "type": "MATERIAL"},
                                  {"id": "4004", "count": 5, "type": "HGG_SHD"}]
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.Operator).filter_by(account_id=1, char_id="char_guide").one().potential == 0
        assert session.get(m.OperatorAcquisition, (1, "char_guide", "STANDARD")).count == 2


def test_group_stage_gate_and_future_battle_do_not_allocate_or_count_locked_tasks(runtime, client, token):
    runtime.sync(token)
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        ctx.emit("BattleFinished", stage_id="test_1", stars=3, practice=False)
        assert session.get(m.MissionProgress, (1, "g_next_clear", "permanent")) is None
    complete_root(runtime, client, token)
    assert group(client, token).status_code == 200
    with runtime.database.transaction() as session:
        session.add(m.StageProgress(account_id=1, stage_id="test_2", stars=1))
    view = runtime.sync(token)["user"]["mission"]["missions"]["GUIDE"]
    assert view["g_next_clear"]["progress"][0]["value"] == 0
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        ctx.emit("BattleFinished", stage_id="test_1", stars=3, practice=False)
    assert runtime.sync(token)["user"]["mission"]["missions"]["GUIDE"]["g_next_clear"]["progress"][0]["value"] == 1


def test_natural_upgrade_skill_name_formation_and_player_state_sources(runtime, client, token):
    runtime.sync(token)
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, 1)
        ctx.change_item("2001", 1)
        ctx.change_item("book", 1)
        ctx.acquire_operator("char_medic")
    def grow(ctx):
        operators.upgrade(ctx, 1, [{"id": "2001", "count": 1}])
        operators.skill_level(ctx, 1)
        ctx.change_item("5001", 100)
        medic = next(op.id for op in ctx.rows(m.Operator) if op.char_id == "char_medic")
        return operators.formation(ctx, "0", [{"charInstId": 1, "skillIndex": 0},
                                               {"charInstId": medic, "skillIndex": 0}], "Authored name")
    before = runtime.sync(token)["user"]
    response = runtime.mutate(token, None, "natural", "authored-source-check", {}, grow)
    after = runtime.sync(token)["user"]
    assert apply(before, response["playerDataDelta"]) == after
    values = after["mission"]["missions"]["GUIDE"]
    for ident in ("g_upgrade", "g_skill", "g_name", "g_formation"):
        assert values[ident]["progress"][0]["value"] == 1
    assert values["g_player"]["progress"][0]["value"] == 2
    assert values["g_recruit"]["progress"][0]["value"] == 0
    runtime.mutate(token, None, "same-name", "authored-source-check", {},
                   lambda ctx: operators.formation(ctx, "0", [], "Authored name"))
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.MissionProgress, (1, "g_name", "permanent")).progress == 1


def test_main_batch_follows_saved_clear_successors_and_sub_individual_dependency(runtime, client, token):
    with runtime.database.transaction() as session:
        session.add_all([m.StageProgress(account_id=1, stage_id="test_1", stars=3),
            m.StageProgress(account_id=1, stage_id="test_2", stars=3),
            m.MissionProgress(account_id=1, mission_id="main_first", period="permanent", progress=1, claimed=False),
            m.MissionProgress(account_id=1, mission_id="sub_after_main", period="permanent", progress=1, claimed=False)])
    before = runtime.sync(token)["user"]
    assert batch(client, token, "SUB").json()["items"] == []
    response = batch(client, token, "MAIN", "main-batch")
    assert response.status_code == 200 and len(response.json()["items"]) == 2
    assert runtime.sync(token)["user"]["mission"]["missionGroups"]["main_next"] == 1
    response = batch(client, token, "SUB", "sub-unlocked")
    assert response.status_code == 200 and len(response.json()["items"]) == 1
    assert runtime.sync(token)["user"]["status"]["gold"] == before["status"]["gold"] + 9


def test_parallel_group_replay_across_login_and_cold_restart(runtime, client, token):
    complete_root(runtime, client, token)
    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(lambda _: group(client, token), range(6)))
    assert all(r.status_code == 200 and r.json() == replies[0].json() for r in replies)
    with runtime.database.transaction() as session:
        other = accounts.login(session, runtime.settings, name="Doctor")["secret"]
    assert group(client, other).json() == replies[0].json()
    after = runtime.sync(other)["user"]
    runtime.database.close()
    restarted = Runtime(runtime.settings)
    try:
        assert restarted.sync(other)["user"] == after
        assert restarted.mutate(other, None, "group", "mission-group-confirm", {"missionGroupId": "guide_root"},
                                lambda ctx: pytest.fail("Must replay saved result"), account_scoped=True) == replies[0].json()
    finally:
        restarted.database.close()


@pytest.mark.parametrize("fault", ["batch", "group", "assemble"])
def test_post_reward_failures_roll_back_every_table(runtime, client, token, monkeypatch, fault):
    if fault == "batch":
        seed_root(runtime, token)
    else:
        complete_root(runtime, client, token)
    original = Context.rewards
    calls = 0
    def fail(ctx, entries, multiplier=1):
        nonlocal calls
        result = original(ctx, entries, multiplier)
        calls += 1
        if fault == "group" or calls == 2:
            raise DomainError("QA_AFTER_REWARD", "Authored transactional fault", 503)
        return result
    if fault == "assemble":
        original_assemble = SyncDataAssembler.assemble
        def fail_after(self):
            if self.ctx.rows(m.MissionGroupClaim):
                raise DomainError("QA_RESPONSE_FAULT", "Authored response fault", 503)
            return original_assemble(self)
        monkeypatch.setattr(SyncDataAssembler, "assemble", fail_after)
    else:
        monkeypatch.setattr(Context, "rewards", fail)
    before = rows(runtime)
    response = batch(client, token) if fault == "batch" else group(client, token)
    assert response.status_code == 503, response.text
    assert rows(runtime) == before


@pytest.mark.parametrize("body,status", [({"missionGroupId": "missing"}, 404),
    ({"missionGroupId": "guide_root"}, 409), ({"missionGroupId": "guide_next"}, 409),
    ({"missionGroupId": "main_first"}, 501), ({"missionId": "guide_root"}, 422),
    ({"missionGroupId": "guide_root", "count": 2}, 422)])
def test_incomplete_unknown_and_wrong_group_contracts_preserve_all_rows(runtime, client, token, body, status):
    runtime.sync(token)
    before = rows(runtime)
    response = request(client, token, "confirmMissionGroup", body)
    assert response.status_code == status, response.text
    assert rows(runtime) == before


@pytest.mark.parametrize("damage", ["definition", "uid", "member", "event", "table"])
def test_cold_preflight_refuses_corrupt_or_missing_sources_without_repair(runtime, client, token, damage):
    complete_root(runtime, client, token)
    assert group(client, token).status_code == 200
    path = runtime.database.path
    runtime.database.close()
    with closing(sqlite3.connect(path)) as db:
        statement = {"definition": "UPDATE mission_group_claims SET definition_hash='corrupt'",
            "uid": "UPDATE mission_group_claims SET uid='foreign'", "member": "UPDATE mission_progress SET claimed=0 WHERE mission_id='g_skill'",
            "event": "DELETE FROM domain_events WHERE event_type='MissionGroupClaimed'", "table": "DROP TABLE mission_group_claims"}[damage]
        db.execute(statement)
        db.commit()
    before = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert rows(runtime) == before


def test_additive_0063_migration_keeps_old_rows(runtime, client, token):
    runtime.sync(token)
    path = runtime.database.path
    runtime.database.close()
    with closing(sqlite3.connect(path)) as db:
        db.execute("DROP TABLE mission_group_claims")
        db.execute("UPDATE alembic_version SET version_num=?", (PERIODIC_REWARD_REVISION,))
        db.commit()
    before = rows(runtime)
    restarted = Runtime(runtime.settings)
    try:
        after = rows(restarted)
        assert after["alembic_version"] == [(REVISION,)] and after["mission_group_claims"] == []
        assert all(after[name] == value for name, value in before.items() if name != "alembic_version")
    finally:
        restarted.database.close()


@pytest.mark.parametrize("template,params,expected", [("UpgradeChar", ["1", "3", "0", "20"], 3),
    ("UpgradePlayer", ["0", "10"], 10), ("HasRoom", ["0", "2", "3", "DORMITORY"], 2),
    ("ManufactureItem", ["0", "5", "material"], 5), ("NormalGacha", ["0", "-1", "4"], 4),
    ("CharIntimacy", ["0", "3", "100"], 3), ("DiyComfort", ["0", "2", "4000"], 2)])
def test_explicit_target_layout_uses_count_or_threshold_without_last_argument_guess(runtime, template, params, expected):
    assert rule({"template": template, "param": params})["target"] == expected


@pytest.mark.parametrize("damage", ["cycle", "stage", "reward", "sort", "parameter"])
def test_bad_catalog_references_and_unknown_targets_are_rejected(runtime, damage):
    table = copy.deepcopy(runtime.data.table("mission_table"))
    if damage == "cycle":
        table["missionGroups"]["guide_root"]["preMissionGroup"] = "guide_next"
    elif damage == "stage":
        table["missions"]["g_next_clear"]["param"][1] = "missing"
    elif damage == "reward":
        table["missionGroups"]["guide_root"]["rewards"][0]["count"] = 2
    elif damage == "sort":
        table["guideMissionGroupInfo"]["guide_next"]["sortId"] = 1
    else:
        table["missions"]["g_skill"]["param"] = ["0", "unknown"]
    data = SimpleNamespace(manifest=runtime.data.manifest, stages=runtime.data.stages,
        table=lambda _: table, item=runtime.data.item)
    with pytest.raises((ValueError, DomainError)):
        GuideCatalog(data)


def test_normal_group_reward_and_retro_batch_follow_saved_qualifications(runtime, client, token):
    complete_root(runtime, client, token)
    assert group(client, token).status_code == 200
    with runtime.database.transaction() as session:
        session.add(m.StageProgress(account_id=1, stage_id="test_2", stars=3))
        session.get(m.Operator, 1).skill_level = 2
    runtime.sync(token)
    with runtime.database.transaction() as session:
        Context(session, runtime.data, 1).emit("BattleFinished", stage_id="test_1", stars=3, practice=False)
    assert len(batch(client, token, key="next-members").json()["items"]) == 2
    before = runtime.sync(token)["user"]
    response = group(client, token, "guide_next", "next-group")
    assert response.status_code == 200 and response.json()["items"] == [{"id": "book", "type": "MATERIAL", "count": 2}]
    assert apply(before, response.json()["playerDataDelta"]) == runtime.sync(token)["user"]
    response = batch(client, token, "RETRO", "retro-batch")
    assert response.status_code == 200 and response.json()["items"] == [{"id": "4001", "type": "GOLD", "count": 3}]


def test_group_parent_time_blocks_future_unlock_during_explicit_clock_rewind(runtime, client, token):
    complete_root(runtime, client, token)
    assert group(client, token).status_code == 200
    clock(runtime, NOW - 1)
    from terralocal.server.domain.guide_missions import active

    with runtime.database.transaction() as session:
        session.add(m.StageProgress(account_id=1, stage_id="test_2", stars=3))
        assert "guide_next" not in active(Context(session, runtime.data, 1))


def test_sdk_and_foreign_uid_cannot_claim_group_or_batch(runtime, client, token):
    complete_root(runtime, client, token)
    with runtime.database.transaction() as session:
        accounts.create_account(session, runtime.data, "Other")
        uid = session.get(m.Account, 2).uid
        sdk = accounts.login(session, runtime.settings, name="Doctor", kind="sdk")["secret"]
    before = rows(runtime)
    for route, body in (("confirmMissionGroup", {"missionGroupId": "guide_root"}),
                        ("autoConfirmMissions", {"type": "GUIDE"})):
        response = client.post("/mission/" + route, json=body, headers={"secret": token, "uid": uid, "seqnum": route})
        assert response.status_code in {401, 403}
        response = request(client, sdk, route, body)
        assert response.status_code in {401, 403}
    assert rows(runtime) == before


def test_recomputed_snapshot_cannot_hide_wrong_character_rewards(runtime, client, token):
    complete_root(runtime, client, token)
    assert group(client, token).status_code == 200
    with runtime.database.transaction() as session:
        claim = session.get(m.MissionGroupClaim, (1, "guide_root"))
        raw = copy.deepcopy(claim.definition)
        raw["items"][0]["charGet"]["itemGet"][0]["count"] = 99
        claim.definition, claim.definition_hash = raw, fingerprint(raw)
        session.get(m.DomainEvent, claim.event_id).payload = {
            "value": 1, "group_id": claim.group_id, "policy": mission_groups.POLICY, "definition_hash": claim.definition_hash}
    before = rows(runtime)
    response = group(client, token, key="corrupt-source")
    assert response.status_code == 503 and rows(runtime) == before


def test_restore_candidate_validates_group_sources_before_replacing_live_save(runtime, client, token, monkeypatch):
    from terralocal.server.services import backups

    complete_root(runtime, client, token)
    assert group(client, token).status_code == 200
    service = backups.BackupService(runtime)
    path = service.directory / "manual-20261219T000000.000000Z.sqlite3"
    runtime.database.backup(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE mission_group_claims SET uid='foreign'")
        db.commit()
    snapshot = SimpleNamespace(path=path, info=backups._configuration_hashes(runtime))
    monkeypatch.setattr(backups, "_read_snapshot", lambda *args, **kwargs: snapshot)
    monkeypatch.setattr(backups, "_check_copied_database", lambda *args: None)
    monkeypatch.setattr(backups, "_sha256", lambda *args: pytest.fail("File SHA must not run"))
    before = rows(runtime)
    with pytest.raises(ValueError):
        service.restore(path.name)
    assert rows(runtime) == before


def test_group_unlock_derives_saved_candidate_clear_in_the_award_delta(runtime, client, token):
    definition = runtime.data.table("mission_table")["missions"]["g_next_clear"]
    definition.update(template="CompleteAnyStage", param=["0", "test_1", "3"])
    runtime.data.guide_mission_catalog = GuideCatalog(runtime.data)
    with runtime.database.transaction() as session:
        session.add_all([m.StageProgress(account_id=1, stage_id="test_1", stars=3),
                         m.StageProgress(account_id=1, stage_id="test_2", stars=3)])
    complete_root(runtime, client, token)
    before = runtime.sync(token)["user"]
    response = group(client, token)
    assert response.status_code == 200, response.text
    after = runtime.sync(token)["user"]
    assert apply(before, response.json()["playerDataDelta"]) == after
    assert after["mission"]["missions"]["GUIDE"]["g_next_clear"]["progress"][0]["value"] == 1
