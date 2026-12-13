"""Owned native login reward claims and their independently persisted sources."""

import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_accepted_data import IDENTITY
from test_accepted_data import snapshot as accepted_snapshot
from test_limited_headhunting_transactions import NOW, POOL, build_runtime, clock, login, pull
from test_linkage_headhunting_transactions import PAIR_POOL, TICKET_TEN, linkage_tables

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import GACHA_EXCHANGE_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

LINK, LIMITED, BUNDLE, AVATAR_AGAIN = "qa_login_link", "qa_login_limited", "qa_login_bundle", "qa_login_avatar_again"
LIMITED_TICKET, AVATAR, FURNITURE = "qa_login_limited_ticket", "qa_login_avatar", "qa_login_furniture"
END = NOW+86400


def login_tables(tables,rules):
    linkage_tables(tables,rules)
    items=tables["item_table"]["items"]
    items[LIMITED_TICKET]={"itemId":LIMITED_TICKET,"name":"Owned login ticket","itemType":"LIMITED_TKT_GACHA_10"}
    items[FURNITURE]={"itemId":FURNITURE,"name":"Owned login furniture","itemType":"FURN"}
    tables["gacha_table"]["limitTenGachaItem"]=[{"itemId":LIMITED_TICKET,"endTime":NOW+2*86400}]
    awards={LINK:[{"id":TICKET_TEN,"type":"LINKAGE_TKT_GACHA_10","count":1}],
        LIMITED:[{"id":LIMITED_TICKET,"type":"LIMITED_TKT_GACHA_10","count":1}],
        BUNDLE:[{"id":"4001","type":"GOLD","count":1000},{"id":"4003","type":"DIAMOND_SHD","count":200},
            {"id":"7001","type":"TKT_RECRUIT","count":2},{"id":FURNITURE,"type":"FURN","count":1},
            {"id":AVATAR,"type":"PLAYER_AVATAR","count":1}],
        AVATAR_AGAIN:[{"id":AVATAR,"type":"PLAYER_AVATAR","count":1}]}
    tables["activity_table"]={"activity":{"LOGIN_ONLY":{key:{"description":"Owned QA login reward",
        "apSupplyOutOfDateDict":{},"itemList":value} for key,value in awards.items()}},
        "basicInfo":{key:{"id":key,"type":"LOGIN_ONLY","startTime":NOW,"endTime":END,"rewardEndTime":END} for key in awards}}
    tables["activity_table"]["basicInfo"]["qa_checkin"]={"id":"qa_checkin","type":"CHECKIN_ONLY"}
    tables["display_meta_table"]={"homeBackgroundData":{"defaultBackgroundId":"bg_default",
        "defaultThemeId":"tm_default","homeBgDataList":[{"bgId":"bg_default"}],"themeList":[{"id":"tm_default"}]},
        "playerAvatarData":{"avatarList":[{"avatarId":AVATAR,"avatarStartTs":NOW}]}}


@pytest.fixture
def activity_runtime(tmp_path):
    runtime=build_runtime(tmp_path,change=login_tables)
    yield runtime
    runtime.database.close()


def claim(client,token,activity=LINK,key="claim",**extra):
    return client.post("/activity/loginOnly/getReward",headers={"secret":token,"seqnum":str(key)},
        json={"activityId":activity,**extra})


def state(user,activity):
    return user["activity"]["LOGIN_ONLY"][activity]["reward"]


def test_native_concurrent_claim_and_relogin_retry_grant_exactly_one_ticket(activity_runtime):
    runtime=activity_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    assert state(before,LINK)==1
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=4) as executor:
            replies=list(executor.map(lambda _:claim(client,token),range(6)))
        assert all(r.status_code==200 for r in replies),[r.text for r in replies]
        assert all(r.json()==replies[0].json() for r in replies)
        assert replies[0].json()["reward"]==[{"id":TICKET_TEN,"type":"LINKAGE_TKT_GACHA_10","count":1}]
        other_token=login(runtime)
        retry=claim(client,other_token)
        assert retry.status_code==200 and retry.json()==replies[0].json()
        duplicate=claim(client,other_token,key="other-seq")
        assert duplicate.status_code==409,duplicate.text
    after=runtime.sync(other_token)["user"]
    assert apply(before,replies[0].json()["playerDataDelta"])==after
    assert state(after,LINK)==0 and state(after,LIMITED)==1
    assert TICKET_TEN not in after["inventory"]
    assert after["consumable"][TICKET_TEN]["1"]["count"]==1
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ActivityRewardClaim).count()==session.query(m.Receipt).count()==1
        assert session.get(m.TimedGachaVoucher,(1,TICKET_TEN)).credited==1


@pytest.mark.parametrize("activity,pool,ticket",[(LINK,PAIR_POOL,TICKET_TEN),(LIMITED,POOL,LIMITED_TICKET)])
def test_natural_claimed_voucher_reaches_real_draw_transaction(activity_runtime,activity,pool,ticket):
    runtime=activity_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        received=claim(client,token,activity)
        assert received.status_code==200,received.text
        before=runtime.sync(token)["user"]
        reply=pull(client,token,"natural-ticket-draw",pool=pool,count=10,mode=9,itemList=[{"id":ticket,"count":1}])
        assert reply.status_code==200,reply.text
    after=runtime.sync(token)["user"]
    assert apply(before,reply.json()["playerDataDelta"])==after
    assert after["consumable"][ticket]["1"]["count"]==0
    assert after["status"]["diamondShard"]==1_000_000
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ActivityRewardClaim).count()==1
        assert session.query(m.GachaHistory).count()==10
        lot=session.get(m.TimedGachaVoucher,(1,ticket))
        assert lot.credited==lot.spent==1


def test_bundle_preserves_native_avatar_and_furniture_ownership(activity_runtime):
    runtime=activity_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        received=claim(client,token,BUNDLE)
        assert received.status_code==200,received.text
    after=runtime.sync(token)["user"]
    assert apply(before,received.json()["playerDataDelta"])==after
    assert after["status"]["gold"]==before["status"]["gold"]+1000
    assert after["status"]["diamondShard"]==1_000_200
    assert after["avatar"]["avatar_icon"][AVATAR]=={"ts":NOW,"src":""}
    assert AVATAR not in after["inventory"] and FURNITURE not in after["inventory"]
    assert after["building"]["furniture"][FURNITURE]=={"count":1,"inUse":0}
    with TestClient(create_game_app(runtime)) as client:
        second=claim(client,token,AVATAR_AGAIN,key="same-native-seq")
        assert second.status_code==200,second.text
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ActivityRewardClaim).count()==2
        assert session.query(m.ActivityRewardAvatar).count()==1


@pytest.mark.parametrize("at,status",[(NOW-1,409),(NOW,200),(END-1,200),(END,409)])
def test_open_window_matches_frozen_consumer_including_excluded_end(activity_runtime,at,status):
    runtime=activity_runtime
    token=login(runtime)
    clock(runtime,at)
    before=runtime.sync(token)["user"]
    assert (LINK in before["activity"]["LOGIN_ONLY"])==(status==200)
    with TestClient(create_game_app(runtime)) as client:
        reply=claim(client,token)
        assert reply.status_code==status,reply.text
    if status!=200:
        assert runtime.sync(token)["user"]==before


@pytest.mark.parametrize("activity,status",[("unknown_activity",404),("qa_checkin",501)])
def test_unknown_or_different_family_is_not_a_universal_success(activity_runtime,activity,status):
    runtime=activity_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        reply=claim(client,token,activity)
        assert reply.status_code==status,reply.text
    assert runtime.sync(token)["user"]==before


def test_request_contract_and_authentication_are_strict(activity_runtime):
    runtime=activity_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client,"invalid").status_code==401
        assert claim(client,token,extra="unobserved").status_code==422
        assert client.post("/activity/loginOnly/getReward",headers={"secret":token},json={"actId":LINK}).status_code==422


def test_two_accounts_have_independent_eligibility(activity_runtime):
    runtime=activity_runtime
    first=login(runtime)
    with runtime.database.transaction() as session:
        accounts.create_account(session,runtime.data,"OtherLoginDoctor")
    second=login(runtime,"OtherLoginDoctor")
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client,first).status_code==200
        assert state(runtime.sync(second)["user"],LINK)==1
        assert claim(client,second).status_code==200
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ActivityRewardClaim).count()==2


def test_expired_voucher_and_rewound_time_do_not_restore_claim_eligibility(activity_runtime):
    runtime=activity_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client,token).status_code==200
        clock(runtime,NOW+2*86400+1)
        assert runtime.sync(token)["user"]["consumable"][TICKET_TEN]["1"]["count"]==0
        clock(runtime,NOW)
        assert state(runtime.sync(token)["user"],LINK)==0
        assert claim(client,token,key="rewind-new-seq").status_code==409


def test_receipt_failure_rolls_back_claim_avatar_items_and_event(activity_runtime):
    runtime=activity_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    def fail(connection,cursor,statement,parameters,context,executemany):
        if statement.startswith("INSERT INTO receipts"):
            raise RuntimeError("Owned login reward receipt fault")
    event.listen(runtime.database.engine,"before_cursor_execute",fail)
    try:
        with TestClient(create_game_app(runtime)) as client,pytest.raises(RuntimeError,match="login reward receipt fault"):
            claim(client,token,BUNDLE)
    finally:
        event.remove(runtime.database.engine,"before_cursor_execute",fail)
    assert runtime.sync(token)["user"]==before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.ActivityRewardClaim).count()==session.query(m.ActivityRewardAvatar).count()==0
        assert session.query(m.DomainEvent).filter_by(event_type="ActivityLoginRewardClaimed").count()==0


def test_late_inventory_overflow_rolls_back_the_whole_bundle(activity_runtime):
    runtime=activity_runtime
    token=login(runtime)
    with runtime.database.transaction() as session:
        session.get(m.Currency,(1,"4001")).balance=2_000_000_000
    before=runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        reply=claim(client,token,BUNDLE)
        assert reply.status_code==400,reply.text
    assert runtime.sync(token)["user"]==before


def read_rows(path):
    with sqlite3.connect(path) as db:
        names=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='sqlite_sequence'")]
        return {name:list(db.execute('SELECT * FROM "'+name+'" ORDER BY rowid')) for name in names}


def test_cold_and_complete_sql_runtime_restore_keep_claims_and_avatars(activity_runtime,tmp_path):
    runtime=activity_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client,token,LINK).status_code==200
        assert claim(client,token,BUNDLE).status_code==200
    expected=runtime.sync(token)["user"]
    backup=runtime.database.backup(tmp_path/"backup/activities.sqlite3")
    rows=read_rows(backup)
    runtime.database.close()
    cold=Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    try:
        assert read_rows(cold.settings.database_path)==rows
        assert cold.sync(token)["user"]==expected
    finally:
        cold.database.close()
    restore=tmp_path/"restore/data"
    restore.mkdir(parents=True)
    shutil.copytree(runtime.settings.data_dir/"cache",restore/"cache")
    shutil.copyfile(runtime.settings.data_dir/"headhunting_rules.json",restore/"headhunting_rules.json")
    settings=Settings(data_dir=restore,gamedata_hash=IDENTITY,tls=False)
    shutil.copyfile(backup,settings.database_path)
    restored=Runtime(settings,accepted_snapshot=accepted_snapshot(restore/"cache"/IDENTITY,runtime.qa_accepted.reference))
    try:
        assert read_rows(settings.database_path)==rows
        assert restored.sync(token)["user"]==expected
    finally:
        restored.database.close()


def test_additive_0049_migration_preserves_old_rows_and_does_not_auto_grant(activity_runtime):
    runtime=activity_runtime
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE activity_reward_avatars")
        db.execute("DROP TABLE activity_reward_claims")
        db.execute("UPDATE alembic_version SET version_num=?",(GACHA_EXCHANGE_REVISION,))
    before=read_rows(runtime.settings.database_path)
    upgraded=Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    try:
        after=read_rows(upgraded.settings.database_path)
        assert set(after)-set(before)=={"activity_reward_claims","activity_reward_avatars"}
        assert not after["activity_reward_claims"] and not after["activity_reward_avatars"]
        assert after["alembic_version"]==[(REVISION,)]
        assert all(after[k]==rows for k,rows in before.items() if k!="alembic_version")
    finally:
        upgraded.database.close()


@pytest.mark.parametrize("damage",["binding","definition","reward","timestamp","avatar","table"])
def test_corrupt_claim_or_avatar_is_rejected_read_only(activity_runtime,damage):
    runtime=activity_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client,token,BUNDLE).status_code==200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute({"binding":"UPDATE activity_reward_claims SET rules_hash='wrong'",
            "definition":"UPDATE activity_reward_claims SET definition='{}'",
            "reward":"UPDATE activity_reward_claims SET rewards='[]'",
            "timestamp":"UPDATE activity_reward_claims SET claimed_at=1",
            "avatar":"DELETE FROM activity_reward_avatars",
            "table":"DROP TABLE activity_reward_avatars"}[damage])
    expected=read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError,match="登录活动"):
        Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path)==expected


def test_natural_voucher_credit_requires_its_independent_source(activity_runtime):
    runtime=activity_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert claim(client,token).status_code==200
        assert pull(client,token,"use-natural",pool=PAIR_POOL,count=10,mode=9,itemList=[{"id":TICKET_TEN,"count":1}]).status_code==200
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("UPDATE timed_gacha_vouchers SET credited=0,spent=0")
    expected=read_rows(runtime.settings.database_path)
    with pytest.raises(ValueError,match="登录活动"):
        Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    assert read_rows(runtime.settings.database_path)==expected


def test_login_and_notebook_avatars_keep_both_independent_sources(tmp_path):
    from test_mainline_records import claim as notebook_claim
    from test_mainline_records import eligible, notebook_tables

    def combined(tables,rules):
        notebook_tables(tables)
        old_avatars=deepcopy(tables["display_meta_table"]["playerAvatarData"]["avatarList"])
        words=tables["charword_table"]
        words["voiceLangDict"]["char_extra"]=deepcopy(words["voiceLangDict"]["char_synthetic"])
        words["charDefaultTypeDict"]["char_extra"]="JP"
        login_tables(tables,rules)
        tables["display_meta_table"]["playerAvatarData"]["avatarList"].extend(old_avatars)
    runtime=build_runtime(tmp_path,change=combined)
    try:
        token=login(runtime)
        eligible(runtime)
        with TestClient(create_game_app(runtime)) as client:
            notebook=notebook_claim(client,token)
            assert notebook.status_code==200,notebook.text
            before=runtime.sync(token)["user"]
            assert "avatar_synthetic" in before["avatar"]["avatar_icon"]
            reply=claim(client,token,BUNDLE)
            assert reply.status_code==200,reply.text
        after=runtime.sync(token)["user"]
        assert apply(before,reply.json()["playerDataDelta"])==after
        assert set(after["avatar"]["avatar_icon"])=={AVATAR,"avatar_synthetic"}
        with runtime.database.transaction(write=False) as session:
            assert session.query(m.ActivityRewardAvatar).count()==session.query(m.MainlineRecordAvatar).count()==1
        runtime.database.close()
        cold=Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
        try:
            assert cold.sync(token)["user"]==after
        finally:
            cold.database.close()
    finally:
        runtime.database.close()
