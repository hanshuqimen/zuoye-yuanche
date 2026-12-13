"""Collaboration transactions in owned, accepted no-file-checksum runtimes."""

import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from test_accepted_data import IDENTITY
from test_accepted_data import snapshot as accepted_snapshot
from test_limited_headhunting_transactions import END, NOW, build_runtime, clock, login, pull
from test_linkage_headhunting import LOOP, MH, R6

from terralocal.config import Settings
from terralocal.server.domain import accounts, standard_headhunting
from terralocal.server.domain.context import Context
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

R6_POOL, MH_POOL, LOOP_POOL, PAIR_POOL = "LINKAGE_QA_R6", "LINKAGE_QA_MH", "LINKAGE_QA_LOOP", "LINKAGE_QA_PAIR"
TICKET_SINGLE, TICKET_TEN = "qa_linkage_single", "qa_linkage_ten"
TARGET, FIRST, SECOND, OFF_FIVE = ("char_limited_qa_5_0", "char_limited_qa_4_0",
                                  "char_limited_qa_4_1", "char_limited_qa_4_2")


def linkage_tables(tables, rules):
    table=tables["gacha_table"]
    base=deepcopy(next(iter(rules["pools"].values()))["detail"])
    for pool,rule,fives in ((R6_POOL,R6,2),(MH_POOL,MH,1),(LOOP_POOL,LOOP,1),(PAIR_POOL,LOOP,2)):
        detail=deepcopy(base)
        detail["detailInfo"].update(limitedChar=None,weightUpCharInfoList=None,
            upCharInfo={"perCharList":[{"rarityRank":5,"charIdList":[TARGET],"percent":.5,"count":1},
                {"rarityRank":4,"charIdList":[FIRST,SECOND][:fives],"percent":.5/fives,"count":fives}]})
        table["gachaPoolClient"].append({"gachaPoolId":pool,"gachaRuleType":"LINKAGE",
            "guarantee5Count":10,"guarantee5Avail":1,"openTime":NOW-86400,"endTime":END,
            "linkageRuleId":rule,"linkageParam":{"loopTarget6Count":120,"guaranteeTarget6Char":TARGET}
            if rule==LOOP else {"guaranteeTarget6Count":120}})
        rules["pools"][pool]={"rule_type":"LINKAGE","detail":detail}
    for item,kind in ((TICKET_SINGLE,"LINKAGE_TKT_GACHA"),(TICKET_TEN,"LINKAGE_TKT_GACHA_10")):
        tables["item_table"]["items"][item]={"itemId":item,"name":item,"itemType":kind}
    table["linkageGachaItem"]=[{"itemId":item,"endTime":NOW+2*86400,"gachaPoolId":PAIR_POOL,"isTen":ten}
        for item,ten in ((TICKET_SINGLE,False),(TICKET_TEN,True))]


@pytest.fixture
def linkage_runtime(tmp_path):
    runtime=build_runtime(tmp_path,change=linkage_tables)
    with runtime.database.transaction() as session:
        ctx=Context(session,runtime.data,1)
        ctx.change_item(TICKET_SINGLE,3)
        ctx.change_item(TICKET_TEN,2)
    yield runtime
    runtime.database.close()


def controlled(monkeypatch, rarity, up_at=()):
    class DrawRandom:
        def __init__(self,seed):
            self.index=int(str(seed).rsplit(":",1)[-1])+1

        def randrange(self,limit):
            return 0 if self.index in up_at else limit-1

        def choice(self,values):
            return values[0]

    monkeypatch.setattr(standard_headhunting.random,"Random",DrawRandom)
    monkeypatch.setattr(standard_headhunting,"roll_rarity",lambda rng,misses:rarity(rng.index))


def param(user,pool,rule):
    return user["gacha"]["linkage"][pool][rule]


@pytest.mark.parametrize("pool",[R6_POOL,MH_POOL,LOOP_POOL,PAIR_POOL])
def test_ten_draw_detail_cost_retry_delta_and_first_five_guarantee(linkage_runtime,pool):
    runtime=linkage_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        detail=client.post("/gacha/getPoolDetail",headers={"secret":token},json={"poolId":pool,"gachaObjGroupType":0})
        assert detail.status_code==200,detail.text
        assert detail.json()["detailInfo"]["upCharInfo"]["perCharList"][0]["charIdList"]==[TARGET]
        with ThreadPoolExecutor(max_workers=4) as executor:
            replies=list(executor.map(lambda _:pull(client,token,pool=pool,count=10,mode=9,
                itemList=[{"id":"7003","count":4},{"id":"4003","count":3600}]),range(6)))
        assert all(r.status_code==200 for r in replies),[r.text for r in replies]
        assert all(r.json()==replies[0].json() for r in replies)
    after=runtime.sync(token)["user"]
    assert apply(before,replies[0].json()["playerDataDelta"])==after
    assert after["status"]["diamondShard"]==996400
    assert after["inventory"]["7003"]==46
    assert pool not in after["gacha"]["double"] and pool not in after["gacha"]["limit"]
    assert "coin_qa" not in after["consumable"]
    assert all(all(item["type"]!="LMTGS_COIN" for item in row["itemGet"])
        for row in replies[0].json()["gachaResultList"])
    with runtime.database.transaction(write=False) as session:
        history=list(session.scalars(select(m.GachaHistory).order_by(m.GachaHistory.id)))
        assert len(history)==10 and any(r.rarity>=4 for r in history)
        assert session.query(m.Receipt).count()==1
        assert session.get(m.GachaPity,(1,"LINKAGE_"+pool)).total_pulls==10
        assert session.query(m.LimitedHeadHunting).count()==0


@pytest.mark.parametrize("pool,total",[(R6_POOL,130),(PAIR_POOL,250)])
def test_120_guarantee_and_native_remaining_counters_are_per_period(linkage_runtime,monkeypatch,pool,total):
    runtime=linkage_runtime
    token=login(runtime)
    controlled(monkeypatch,lambda i:5 if i%50==0 else 4 if i in {65,70} else 2,up_at={65})
    with TestClient(create_game_app(runtime)) as client:
        for index in range(total//10):
            reply=pull(client,token,f"ceiling-{index}",pool=pool,count=10)
            assert reply.status_code==200,reply.text
    user=runtime.sync(token)["user"]
    assert user["gacha"]["normal"][pool]=={"cnt":total,"maxCnt":10,"avail":False}
    rule=R6 if pool==R6_POOL else LOOP
    assert param(user,pool,rule)==({"must6":False,"next5":False,"next5Char":""} if rule==R6 else
        {"must6Count":110,"must6Char":TARGET,"next5":False,"next5Char":""})
    assert user["gacha"]["normal"][MH_POOL]["cnt"]==0
    with runtime.database.transaction(write=False) as session:
        history=list(session.scalars(select(m.GachaHistory).where(m.GachaHistory.banner_id==pool).order_by(m.GachaHistory.id)))
        assert history[119].char_id==TARGET and history[119].rarity==5
        assert history[64].char_id==FIRST and history[69].char_id==SECOND
        assert sum(r.char_id==TARGET for r in history)==(1 if rule==R6 else 2)
        if rule==LOOP:
            assert history[239].char_id==TARGET


def test_natural_target_resets_loop_and_other_pool_and_account_stay_independent(linkage_runtime,monkeypatch):
    runtime=linkage_runtime
    token=login(runtime)
    controlled(monkeypatch,lambda i:5 if i==3 else 2,up_at={3})
    with TestClient(create_game_app(runtime)) as client:
        assert pull(client,token,"legacy",pool=R6_POOL,count=10).status_code==200
        assert pull(client,token,"loop",pool=PAIR_POOL,count=10).status_code==200
    first=runtime.sync(token)["user"]
    assert not param(first,R6_POOL,R6)["must6"]
    assert param(first,PAIR_POOL,LOOP)["must6Count"]==113
    assert param(first,LOOP_POOL,LOOP)["must6Count"]==120
    with runtime.database.transaction() as session:
        accounts.create_account(session,runtime.data,"OtherLinkageDoctor")
    other=runtime.sync(login(runtime,"OtherLinkageDoctor"))["user"]
    assert param(other,R6_POOL,R6)["must6"]
    assert param(other,PAIR_POOL,LOOP)["must6Count"]==120
    clock(runtime,NOW+86400)
    assert runtime.sync(token)["user"]["gacha"]==first["gacha"]


def test_linkage_special_single_ten_and_mixed_vouchers_use_existing_provenance(linkage_runtime):
    runtime=linkage_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        replies=[pull(client,token,"ticket-single",pool=PAIR_POOL,mode=4,itemId=TICKET_SINGLE),
            pull(client,token,"ticket-ten",pool=PAIR_POOL,count=10,mode=9,itemList=[{"id":TICKET_TEN,"count":1}]),
            pull(client,token,"ticket-mixed",pool=PAIR_POOL,count=10,mode=9,
                itemList=[{"id":TICKET_SINGLE,"count":2},{"id":"4003","count":4800}])]
    expected=before
    for reply in replies:
        assert reply.status_code==200,reply.text
        expected=apply(expected,reply.json()["playerDataDelta"])
    after=runtime.sync(token)["user"]
    assert expected==after
    assert after["status"]["diamondShard"]==995200
    assert after["consumable"][TICKET_SINGLE]["1"]["count"]==0
    assert after["consumable"][TICKET_TEN]["1"]["count"]==1
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.TimedGachaVoucher,(1,TICKET_SINGLE)).spent==3
        assert session.get(m.TimedGachaVoucher,(1,TICKET_TEN)).spent==1
        assert session.query(m.GachaHistory).count()==21


@pytest.mark.parametrize("kind",["free","wrong-voucher","underpay","closed","expired"])
def test_invalid_payment_or_window_preserves_draw_assets(linkage_runtime,kind):
    runtime=linkage_runtime
    token=login(runtime)
    pool,mode,count,fields=R6_POOL,0,1,{}
    if kind=="free":
        mode=3
    elif kind=="wrong-voucher":
        mode,fields=4,{"itemId":TICKET_SINGLE}
    elif kind=="underpay":
        mode,count,fields=9,10,{"itemList":[{"id":"4003","count":5400}]}
    elif kind=="closed":
        clock(runtime,END+1)
    else:
        pool,mode,fields=PAIR_POOL,4,{"itemId":TICKET_SINGLE}
        clock(runtime,NOW+2*86400+1)
    before=runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        reply=pull(client,token,pool=pool,count=count,mode=mode,**fields)
    assert reply.status_code==(409 if kind in {"closed","expired"} else 400),reply.text
    assert runtime.sync(token)["user"]==before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.GachaHistory).count()==session.query(m.HeadHuntingBanner).count()==0


def test_clock_rewind_rejects_before_payment(linkage_runtime):
    runtime=linkage_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert pull(client,token,"first",pool=R6_POOL).status_code==200
        clock(runtime,NOW-1)
        before=runtime.sync(token)["user"]
        reply=pull(client,token,"rewind",pool=R6_POOL)
        assert reply.status_code==409,reply.text
    assert runtime.sync(token)["user"]==before


def test_receipt_failure_rolls_back_all_linkage_facts_and_rewards(linkage_runtime):
    runtime=linkage_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    def fail(connection,cursor,statement,parameters,context,executemany):
        if statement.startswith("INSERT INTO receipts"):
            raise RuntimeError("Owned linkage receipt fault")
    event.listen(runtime.database.engine,"before_cursor_execute",fail)
    try:
        with TestClient(create_game_app(runtime)) as client,pytest.raises(RuntimeError,match="linkage receipt fault"):
            pull(client,token,pool=PAIR_POOL,count=10,mode=9,itemList=[{"id":TICKET_TEN,"count":1}])
    finally:
        event.remove(runtime.database.engine,"before_cursor_execute",fail)
    assert runtime.sync(token)["user"]==before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.HeadHuntingBanner).count()==session.query(m.GachaPity).count()==0


def test_cold_and_full_sql_runtime_restore_preserve_linkage(linkage_runtime,tmp_path):
    runtime=linkage_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        reply=pull(client,token,pool=PAIR_POOL,count=10,mode=9,itemList=[{"id":TICKET_TEN,"count":1}])
        assert reply.status_code==200,reply.text
    expected=runtime.sync(token)["user"]
    backup=runtime.database.backup(tmp_path/"backup/linkage.sqlite3")
    runtime.database.close()
    cold=Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    try:
        assert cold.sync(token)["user"]==expected
        with sqlite3.connect(cold.settings.database_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0]==REVISION
    finally:
        cold.database.close()
    restore=tmp_path/"restore/data"
    restore.mkdir(parents=True)
    shutil.copytree(runtime.settings.data_dir/"cache",restore/"cache")
    shutil.copyfile(runtime.settings.data_dir/"headhunting_rules.json",restore/"headhunting_rules.json")
    settings=Settings(data_dir=restore,gamedata_hash=IDENTITY,tls=False)
    shutil.copyfile(backup,settings.database_path)
    recovered=Runtime(settings,accepted_snapshot=accepted_snapshot(restore/"cache"/IDENTITY,runtime.qa_accepted.reference))
    try:
        assert recovered.sync(token)["user"]==expected
    finally:
        recovered.database.close()


@pytest.mark.parametrize("damage",["binding","banner","pity","history","paired-five","timestamp"])
def test_corrupt_linkage_is_rejected_before_save_writes(linkage_runtime,monkeypatch,damage):
    runtime=linkage_runtime
    token=login(runtime)
    controlled(monkeypatch,lambda _:4,up_at={1})
    with TestClient(create_game_app(runtime)) as client:
        reply=pull(client,token,pool=R6_POOL,count=10)
        assert reply.status_code==200,reply.text
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        if damage=="binding":
            db.execute("UPDATE headhunting_banners SET rules_hash='wrong'")
        elif damage=="banner":
            db.execute("DELETE FROM headhunting_banners")
        elif damage=="pity":
            db.execute("DELETE FROM gacha_pity")
        elif damage=="history":
            db.execute("DELETE FROM gacha_history")
        elif damage=="paired-five":
            db.execute("UPDATE gacha_history SET char_id=? WHERE id=(SELECT id FROM gacha_history ORDER BY id LIMIT 1 OFFSET 1)",(FIRST,))
        else:
            db.execute("UPDATE gacha_history SET drawn_at=?",(NOW-100000,))
    with sqlite3.connect(runtime.settings.database_path) as db:
        expected=list(db.iterdump())
    with pytest.raises(ValueError,match="联动"):
        Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    with sqlite3.connect(runtime.settings.database_path) as db:
        assert list(db.iterdump())==expected


def test_removing_played_pool_cannot_silently_clear_its_state(linkage_runtime):
    runtime=linkage_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert pull(client,token,pool=MH_POOL).status_code==200
    runtime.database.close()
    path=runtime.settings.data_dir/"headhunting_rules.json"
    rules=json.loads(path.read_text("utf-8"))
    del rules["pools"][MH_POOL]
    path.write_text(json.dumps(rules),encoding="utf-8")
    with sqlite3.connect(runtime.settings.database_path) as db:
        expected=list(db.iterdump())
    with pytest.raises(ValueError,match="联动"):
        Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    with sqlite3.connect(runtime.settings.database_path) as db:
        assert list(db.iterdump())==expected


def test_existing_single_up_still_consumes_pending_selection_after_draw_150(tmp_path,monkeypatch):
    pool_id="SINGLE_QA_SHARED_PATH"
    def with_single(tables,rules):
        linkage_tables(tables,rules)
        definition={"gachaPoolId":pool_id,"gachaRuleType":"SINGLE","guarantee5Count":10,
            "guarantee5Avail":1,"guaranteeName":"定向选调","openTime":NOW-86400,"endTime":END}
        tables["gacha_table"]["gachaPoolClient"].append(definition)
        detail=deepcopy(rules["pools"][R6_POOL]["detail"])
        rules["pools"][pool_id]={"rule_type":"SINGLE","detail":detail}
    runtime=build_runtime(tmp_path,change=with_single)
    try:
        token=login(runtime)
        controlled(monkeypatch,lambda i:5 if i%50==0 or i==151 else 2)
        with TestClient(create_game_app(runtime)) as client:
            for index in range(15):
                reply=pull(client,token,f"single-pending-{index}",pool=pool_id,count=10)
                assert reply.status_code==200,reply.text
            pending=runtime.sync(token)["user"]["gacha"]["single"][pool_id]
            assert pending["singleEnsureCnt"]==-1 and not pending["singleEnsureUse"]
            reply=pull(client,token,"single-consume",pool=pool_id)
            assert reply.status_code==200,reply.text
            assert reply.json()["charGet"]["charId"]==TARGET
        used=runtime.sync(token)["user"]["gacha"]["single"][pool_id]
        assert used["singleEnsureUse"] and used["singleEnsureCnt"]==0
    finally:
        runtime.database.close()
