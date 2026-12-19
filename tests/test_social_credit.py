"""Daily credit uses authored support battles, independent actors and SQL state."""

import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from test_friend_assists import listing, publish, rows
from test_native_battle_assists import ordinary_support as ordinary_support
from test_native_battle_assists import started
from test_native_battle_finish import complete, encoded

from terralocal.server.domain import accounts, battle_assists
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.social_credit import KEY, period
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import ASSIST_OFFER_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

NOW = 1_800_000_000
pytestmark = pytest.mark.parametrize("ordinary_support", ["credit"], indirect=True)


def advance(runtime, at):
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState, 1).fixed_at = at


def claim(client, actor, key="credit-claim", **headers):
    return client.post("/social/receiveSocialPoint", json={},
        headers={"secret": actor["token"], "seqnum": key, **headers})


def clear(ready, *, key="credit-battle", stars=3, practice=False):
    runtime, client, receiver, _, payload = ready
    payload["usePracticeTicket"] = int(practice)
    ident = started(ready, key)["battleId"]
    response = complete(client, receiver["token"], encoded(ident, state=stars or 1), key + "-finish")
    assert response.status_code == 200, response.text
    return ident


def balance(runtime, actor):
    return runtime.sync(actor["token"])["user"]["status"]["socialPoint"]


def test_clear_creates_no_immediate_credit_and_both_roles_claim_next_day(ordinary_support):
    runtime, client, receiver, provider, _ = ordinary_support
    before = {r["id"]: balance(runtime, r) for r in (receiver, provider)}
    clear(ordinary_support)
    assert {r["id"]: balance(runtime, r) for r in (receiver, provider)} == before
    for actor in (receiver, provider):
        saved = rows(runtime)
        response = claim(client, actor, "same-day")
        assert response.status_code == 409 and rows(runtime) == saved
    advance(runtime, NOW + 86400)
    for actor, expected in ((receiver, 30), (provider, 20)):
        before_view = runtime.sync(actor["token"])["user"]
        assert before_view["social"]["yesterdayReward"] == {
            "canReceive": True, "first": 0, "assistAmount": expected, "comfortAmount": 0}
        response = claim(client, actor)
        assert response.status_code == 200, response.text
        assert response.json()["reward"] == [{"id": "SOCIAL_PT", "type": "SOCIAL_PT", "count": expected}]
        assert apply(before_view, response.json()["playerDataDelta"]) == runtime.sync(actor["token"])["user"]
        assert balance(runtime, actor) == before[actor["id"]] + expected
        assert not runtime.sync(actor["token"])["user"]["social"]["yesterdayReward"]["canReceive"]


def test_repeated_battles_and_concurrent_distinct_claims_do_not_multiply_daily_credit(ordinary_support):
    runtime, client, receiver, provider, _ = ordinary_support
    clear(ordinary_support, key="first")
    clear(ordinary_support, key="second", stars=2)
    advance(runtime, NOW + 86400)
    original = {a["id"]: balance(runtime, a) for a in (receiver, provider)}
    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(lambda i: claim(client, receiver, "parallel-" + str(i)), range(4)))
    assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
    assert all(r.json()["reward"][0]["count"] == 30 for r in replies)
    assert balance(runtime, receiver) == original[receiver["id"]] + 30
    assert claim(client, receiver, "parallel-0").json() == replies[0].json()
    assert claim(client, provider).json()["reward"][0]["count"] == 20
    assert balance(runtime, provider) == original[provider["id"]] + 20
    with runtime.database.transaction(write=False) as session:
        assert len(session.query(m.SocialCreditClaim).all()) == 2


@pytest.mark.parametrize("practice,stars", [(True, 3), (False, 0)])
def test_practice_and_failed_attempt_are_separate_from_success_credit(ordinary_support, practice, stars, monkeypatch):
    runtime, client, receiver, provider, _ = ordinary_support
    if practice:
        from terralocal.server.gamedata import battle_rules as profile

        # Only this authored fixture opts into the separately pinned modern mode.
        monkeypatch.setattr(profile, "VERSION", runtime.data.manifest["version"])
        monkeypatch.setattr(profile, "STAGE_HASH", runtime.data.manifest["tables"]["stage_table"])
        monkeypatch.setattr(profile, "CONSTANTS_HASH", runtime.data.manifest["tables"]["gamedata_const"])
    clear(ordinary_support, practice=practice, stars=stars)
    advance(runtime, NOW + 86400)
    for actor in (receiver, provider):
        view = runtime.sync(actor["token"])["user"]
        assert view["social"]["yesterdayReward"]["assistAmount"] == 0
        before = rows(runtime)
        assert claim(client, actor).status_code == 409
        assert rows(runtime) == before


def test_04_boundary_missed_days_and_clock_rewind_do_not_backfill(ordinary_support):
    runtime, client, receiver, _, _ = ordinary_support
    clear(ordinary_support)
    # UTC 20:00 is CN 04:00; this arithmetic is independent of ServerClock.period.
    boundary = ((NOW + 4 * 3600) // 86400 + 1) * 86400 - 4 * 3600
    advance(runtime, boundary - 1)
    assert not runtime.sync(receiver["token"])["user"]["social"]["yesterdayReward"]["canReceive"]
    advance(runtime, boundary)
    assert runtime.sync(receiver["token"])["user"]["social"]["yesterdayReward"]["canReceive"]
    advance(runtime, boundary + 86400)
    assert not runtime.sync(receiver["token"])["user"]["social"]["yesterdayReward"]["canReceive"]
    assert claim(client, receiver, "missed").status_code == 409
    advance(runtime, boundary)
    before = rows(runtime)
    assert claim(client, receiver, "rewound").status_code == 409 and rows(runtime) == before


def test_provider_deletion_and_numeric_id_reuse_cannot_transfer_credit(ordinary_support):
    runtime, client, receiver, provider, _ = ordinary_support
    clear(ordinary_support)
    with runtime.database.transaction() as session:
        session.delete(session.get(m.Account, provider["id"]))
    with runtime.database.transaction() as session:
        substitute = accounts.create_account(session, runtime.data, "ReplacementDoctor")
        assert substitute.id == provider["id"] and substitute.uid != provider["uid"]
        replacement = {"id": substitute.id, "uid": substitute.uid,
            "token": accounts.login(session, runtime.settings, name=substitute.name)["secret"]}
    advance(runtime, NOW + 86400)
    assert runtime.sync(replacement["token"])["user"]["social"]["yesterdayReward"]["assistAmount"] == 0
    assert claim(client, replacement).status_code == 409
    assert claim(client, receiver).json()["reward"][0]["count"] == 30


def test_independent_credit_source_survives_borrower_deletion_and_cold_open(ordinary_support):
    runtime, client, receiver, provider, _ = ordinary_support
    clear(ordinary_support)
    advance(runtime, NOW + 86400)
    assert claim(client, provider).status_code == 200
    with runtime.database.transaction() as session:
        session.delete(session.get(m.Account, receiver["id"]))
    before = rows(runtime)
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert rows(cold) == before
        with TestClient(create_game_app(cold)) as viewer:
            response = claim(viewer, provider, "cold-new-key")
            assert response.status_code == 200 and response.json()["reward"][0]["count"] == 20
    finally:
        cold.database.close()


def test_reward_error_rolls_back_claim_calendar_wallet_and_receipt(ordinary_support, monkeypatch):
    runtime, client, receiver, _, _ = ordinary_support
    clear(ordinary_support)
    advance(runtime, NOW + 86400)
    original = Context.rewards

    def fail_after_award(ctx, entries, multiplier=1):
        result = original(ctx, entries, multiplier)
        if any(r["id"] == "SOCIAL_PT" for r in result):
            raise DomainError("AUTHORED_CREDIT_FAULT", "Authored fault after credit award", 503)
        return result

    before = rows(runtime)
    with monkeypatch.context() as patch:
        patch.setattr(Context, "rewards", fail_after_award)
        response = claim(client, receiver, "fault-and-retry")
    assert response.status_code == 503 and rows(runtime) == before
    assert claim(client, receiver, "fault-and-retry").status_code == 200


@pytest.mark.parametrize("days", [1, 3])
def test_first_overflow_is_retained_once_and_later_days_cap_without_double_spending(ordinary_support, days):
    runtime, _, receiver, _, _ = ordinary_support
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, receiver["id"])
        ctx.change_item("SOCIAL_PT", 450 - ctx.balance("SOCIAL_PT"))
    advance(runtime, NOW + days * 86400)
    assert balance(runtime, receiver) == (450 if days == 1 else 300)
    advance(runtime, NOW + (days + 1) * 86400)
    assert balance(runtime, receiver) == 300
    settled = rows(runtime)
    advance(runtime, NOW + days * 86400)
    assert balance(runtime, receiver) == 300
    # Clock is authored separately; ordinary rows and rollover ledgers do not change.
    after = rows(runtime)
    assert {k: v for k, v in settled.items() if k != "server_clock"} == {
        k: v for k, v in after.items() if k != "server_clock"}


@pytest.mark.parametrize("change", ["source", "marker", "source-row", "claim", "grace", "closed-state"])
def test_bad_credit_history_is_refused_before_writable_startup(ordinary_support, change):
    runtime, client, receiver, _, _ = ordinary_support
    ident = clear(ordinary_support)
    advance(runtime, NOW + 86400)
    assert claim(client, receiver).status_code == 200
    with runtime.database.transaction() as session:
        if change == "source":
            row = session.get(m.SocialCreditBattle, ident)
            value = copy.deepcopy(row.source)
            value["battle"]["native_context"]["assist_capture"]["selected"]["level"] += 1
            row.source = value
        elif change == "marker":
            row = session.get(m.BattleSession, ident)
            row.native_context = {k: v for k, v in row.native_context.items() if k != KEY}
        elif change == "source-row":
            session.delete(session.get(m.SocialCreditBattle, ident))
        elif change == "claim":
            session.get(m.SocialCreditClaim, (receiver["id"], period(NOW + 86400))).amount += 1
        elif change == "closed-state":
            row = session.get(m.SocialCreditBattle, ident)
            row.closed_at, row.closed_period, row.stars, row.settlement = None, None, 0, None
        else:
            session.get(m.SocialCreditAccount, receiver["id"]).first_overflow_used = True
    runtime.database.close()
    before = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings)
    assert rows(runtime) == before


def test_0059_upgrade_adds_only_empty_credit_tables_and_keeps_old_rows(ordinary_support):
    runtime, _, _, _, _ = ordinary_support
    runtime.database.close()
    names = ("social_credit_claims", "social_credit_rollovers", "social_credit_battles", "social_credit_accounts")
    with sqlite3.connect(runtime.settings.database_path) as db:
        for table in names:
            db.execute('DROP TABLE "' + table + '"')
        db.execute("UPDATE alembic_version SET version_num=?", (ASSIST_OFFER_REVISION,))
    before = rows(runtime)
    cold = Runtime(runtime.settings)
    try:
        after = rows(cold)
        assert after["alembic_version"] == [(REVISION,)]
        assert all(not after[name] for name in names)
        assert {k: v for k, v in before.items() if k != "alembic_version"} == {
            k: v for k, v in after.items() if k not in {*names, "alembic_version"}}
    finally:
        cold.database.close()


def test_claim_auth_and_empty_native_body_cannot_select_another_account(ordinary_support):
    runtime, client, receiver, provider, _ = ordinary_support
    clear(ordinary_support)
    advance(runtime, NOW + 86400)
    runtime.sync(receiver["token"])
    before = rows(runtime)
    response = claim(client, receiver, "forged-uid", uid=provider["uid"])
    assert response.status_code in {401, 403} and rows(runtime) == before
    response = client.post("/social/receiveSocialPoint", json={"uid": provider["uid"], "count": 999},
                          headers={"secret": receiver["token"], "seqnum": "extra"})
    assert response.status_code == 422 and rows(runtime) == before


def test_one_actor_can_earn_both_independent_roles_for_fifty_credit(ordinary_support):
    from test_native_battle_start import begin

    runtime, client, receiver, provider, payload = ordinary_support
    clear(ordinary_support)
    with runtime.database.transaction() as session:
        session.add(m.StageProgress(account_id=provider["id"], stage_id="tr_05", stars=1, unlocked=True))
    assert publish(client, receiver, [{"charInstId": 1, "skillIndex": 0, "currentEquip": None}], "receiver-publish").status_code == 200
    listed = listing(client, provider, "reverse-list")
    assert listed.status_code == 200, listed.text
    card, = [r for r in listed.json()["assistList"] if r["uid"] == receiver["uid"]]
    choice = {key: card[key] for key in battle_assists.PublicProfile.model_fields}
    choice.update(assistSlotIndex=card["assistSlotIndex"], assistChar=card["assistCharList"][card["assistSlotIndex"]])
    reverse = copy.deepcopy(payload)
    reverse["squad"]["slots"][0]["charInstId"] = provider["operator"]
    reverse["assistFriend"] = choice
    saved = client.post("/quest/squadFormation", json={"squadId": "0", "slots": reverse["squad"]["slots"], "changeSkill": 1},
        headers={"secret": provider["token"], "seqnum": "reverse-formation"})
    assert saved.status_code == 200, saved.text
    result = begin(client, provider["token"], reverse, "reverse-start")
    assert result.status_code == 200, result.text
    assert complete(client, provider["token"], encoded(result.json()["battleId"], state=3), "reverse-clear").status_code == 200
    advance(runtime, NOW + 86400)
    for actor in (receiver, provider):
        assert claim(client, actor).json()["reward"][0]["count"] == 50


def test_unfinished_source_cold_reopens_and_credit_error_cannot_award_stage_twice(ordinary_support, monkeypatch):
    from terralocal.server.domain import social_credit

    runtime, client, receiver, _, _ = ordinary_support
    ident = started(ordinary_support)["battleId"]
    before = rows(runtime)
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert rows(cold) == before
        cold.drop_rules = copy.deepcopy(runtime.drop_rules)  # The authored fixture configured this only in memory.
        original = social_credit.settle

        def fail_after_settlement(*args, **kwargs):
            original(*args, **kwargs)
            raise DomainError("AUTHORED_CREDIT_SOURCE_FAULT", "Authored source failure", 503)

        with TestClient(create_game_app(cold)) as reopened:
            with monkeypatch.context() as patch:
                patch.setattr(social_credit, "settle", fail_after_settlement)
                result = complete(reopened, receiver["token"], encoded(ident, state=3), "source-fault")
            assert result.status_code == 503 and result.json()["error"]["code"] == "AUTHORED_CREDIT_SOURCE_FAULT"
            assert rows(cold) == before
            result = complete(reopened, receiver["token"], encoded(ident, state=3), "source-fault")
            assert result.status_code == 200, result.text
    finally:
        cold.database.close()


def test_warm_corrupt_credit_source_is_explicit_503_and_no_other_state_changes(ordinary_support):
    runtime, client, receiver, _, _ = ordinary_support
    ident = clear(ordinary_support)
    advance(runtime, NOW + 86400)
    runtime.sync(receiver["token"])
    with runtime.database.transaction() as session:
        row = session.get(m.SocialCreditBattle, ident)
        row.source_hash = "0" * 64
    before = rows(runtime)
    response = claim(client, receiver, "warm-corrupt")
    assert response.status_code == 503 and response.json()["error"]["code"] == "SOCIAL_CREDIT_SOURCE_INVALID"
    assert rows(runtime) == before


def test_rollover_sources_cold_reopen_after_two_offline_boundaries(ordinary_support):
    runtime, _, receiver, _, _ = ordinary_support
    with runtime.database.transaction() as session:
        ctx = Context(session, runtime.data, receiver["id"])
        ctx.change_item("SOCIAL_PT", 450 - ctx.balance("SOCIAL_PT"))
    advance(runtime, NOW + 3 * 86400)
    assert balance(runtime, receiver) == 300
    before = rows(runtime)
    runtime.database.close()
    cold = Runtime(runtime.settings)
    try:
        assert rows(cold) == before
    finally:
        cold.database.close()


def test_first_overflow_on_maximum_supported_calendar_day_does_not_overflow_datetime(ordinary_support):
    from terralocal.server.domain.clock import MAX_TIMESTAMP

    runtime, _, receiver, _, _ = ordinary_support
    advance(runtime, MAX_TIMESTAMP - 86400)
    with runtime.database.transaction() as session:
        state = session.get(m.SocialCreditAccount, receiver["id"])
        state.initialized_at = state.last_at = MAX_TIMESTAMP - 86400
        state.last_period = period(state.last_at)
        ctx = Context(session, runtime.data, receiver["id"])
        ctx.change_item("SOCIAL_PT", 450 - ctx.balance("SOCIAL_PT"))
    advance(runtime, MAX_TIMESTAMP)
    assert balance(runtime, receiver) == 450
    runtime.database.close()
    before = rows(runtime)
    cold = Runtime(runtime.settings)
    try:
        assert rows(cold) == before
    finally:
        cold.database.close()


def test_domain_retry_of_corrupt_claim_is_explicit_503(ordinary_support):
    from terralocal.server.domain.social_credit import receive

    runtime, client, receiver, _, _ = ordinary_support
    clear(ordinary_support)
    advance(runtime, NOW + 86400)
    assert claim(client, receiver).status_code == 200
    with runtime.database.transaction() as session:
        session.get(m.SocialCreditClaim, (receiver["id"], period(NOW + 86400))).amount += 1
    before = rows(runtime)
    with runtime.database.transaction() as session, pytest.raises(DomainError) as error:
        receive(Context(session, runtime.data, receiver["id"]))
    assert error.value.status == 503 and rows(runtime) == before
