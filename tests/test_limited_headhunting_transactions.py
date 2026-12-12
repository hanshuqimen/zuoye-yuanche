"""LIMITED transactions against owned accepted fixtures; no file checksums."""

import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from conftest import miniature
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_accepted_data import IDENTITY, snapshot
from test_limited_headhunting import POOL, fixture_data

from terralocal.config import Settings
from terralocal.server.domain import accounts, standard_headhunting
from terralocal.server.domain.context import Context
from terralocal.server.gamedata.repository import ROOTS
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import MAINLINE_CACHE_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

NOW = 1_800_000_000
SECOND = "LIMITED_QA_SECOND"
STANDARD = "DOUBLE_QA"
END = NOW + 3 * 86400
EXPIRY = NOW + 7 * 86400


def tables_and_rules():
    tables = miniature()
    _, gacha, chars, items, detail = fixture_data()
    base = tables["character_table"]["char_synthetic"]
    for ident, definition in chars.items():
        tables["character_table"][ident] = {**deepcopy(base), **definition, "name": ident,
            "profession": "WARRIOR", "position": "MELEE", "tagList": ["Output"]}
        tables["charword_table"]["voiceLangDict"][ident] = {"dict": {"JP": {"voiceLangType": "JP"}}}
        tables["charword_table"]["charDefaultTypeDict"][ident] = "JP"
    for ident, definition in items.items():
        tables["item_table"]["items"][ident] = {**definition, "itemId": ident, "name": ident}
    for ident, kind in {"4004": "HGG_SHD", "4005": "LGG_SHD", "7003": "TKT_GACHA",
            "7004": "TKT_GACHA_10", "7001": "TKT_RECRUIT", "7002": "TKT_INST_FIN",
            "second_coin": "LMTGS_COIN"}.items():
        tables["item_table"]["items"][ident] = {"itemId": ident, "name": ident, "itemType": kind}
    for rarity in range(6):
        ident = f"char_recruit_{rarity}"
        tables["character_table"][ident] = {**deepcopy(base), "name": f"Recruit {rarity}",
            "rarity": f"TIER_{rarity+1}", "profession": "WARRIOR", "position": "MELEE", "tagList": ["Output"]}
        tables["charword_table"]["voiceLangDict"][ident] = {"dict": {"JP": {"voiceLangType": "JP"}}}
        tables["charword_table"]["charDefaultTypeDict"][ident] = "JP"
    tables["gamedata_const"].update(advancedGachaCrystalCost=600, LMTGSToEPGSRatio=6,
                                    initRecruitTagList=[1,2,3,4,5])
    gacha.update(gachaTags=[{"tagId": tag, "tagName": name} for tag, name in {
        1:"Guard",2:"Sniper",3:"Defender",4:"Medic",5:"Supporter",9:"Melee",11:"Top",14:"Senior",19:"Output"}.items()],
        recruitPool={"recruitConstants":{"maxRecruitTime":540,"tagPriceList":{str(i):i*10 for i in range(4)}},
            "recruitTimeTable":[{"timeLength":10,"recruitPrice":5},{"timeLength":540,"recruitPrice":30}]},
        recruitRarityTable={"10":{"rarityStart":0,"rarityEnd":3},"540":{"rarityStart":2,"rarityEnd":4}},
        specialTagRarityTable={"11":[5],"14":[4]},
        recruitDetail="\n-----\n".join("★"*(i+1)+"\\nRecruit "+str(i) for i in range(6)))
    first = gacha["gachaPoolClient"][0]
    first.update(openTime=NOW-86400, endTime=END)
    first["limitParam"]["version"] = 1
    second = deepcopy(first)
    second.update(gachaPoolId=SECOND, LMTGSID="second_coin")
    second["limitParam"].update(version=0, freeCount=0, hasFreeChar=False)
    standard = {"gachaPoolId":STANDARD, "gachaRuleType":"DOUBLE", "guarantee5Count":10,
        "guarantee5Avail":1,"openTime":NOW-86400,"endTime":END}
    gacha["gachaPoolClient"] += [second, standard]
    gacha["freeGacha"] = [{"poolId":key,"openTime":NOW-86400,"endTime":END,"freeCount":quota}
                          for key,quota in [(POOL,1),(SECOND,0)]]
    tables["gacha_table"] = gacha
    tables["shop_client_table"] = {"ls":[{"gachaPoolId":key,"LMTGSId":coin,"startTime":NOW-86400,"endTime":EXPIRY}
        for key,coin in [(POOL,"coin_qa"),(SECOND,"second_coin")]]}
    normal = deepcopy(detail)
    normal["detailInfo"].update(limitedChar=None, weightUpCharInfoList=None,
        upCharInfo={"perCharList":[{"rarityRank":5,"charIdList":[f"char_limited_qa_5_{i}" for i in range(2)],
            "percent":.25,"count":2},{"rarityRank":4,"charIdList":[f"char_limited_qa_4_{i}" for i in range(3)],
            "percent":.5/3,"count":3}]})
    rules = {"schema_version":1,"gamedata_hash":IDENTITY,"source_url":"fixture://owned-limited",
        "source_sha256":"b"*64,"pools":{POOL:{"rule_type":"LIMITED","detail":detail},
            SECOND:{"rule_type":"LIMITED","detail":deepcopy(detail)},STANDARD:{"rule_type":"DOUBLE","detail":normal}}}
    return tables,rules


def build_runtime(path, change=None):
    tables,rules = tables_and_rules()
    if change:
        change(tables,rules)
    manifest = {"schema":1,"adapter":"cn-json-v1","version":"owned-limited-qa","hash":IDENTITY,
        "source":"Owned synthetic QA; no identities computed","client_verified":False,
        "tables":{name:f"{i:064x}" for i,name in enumerate(tables,1)},
        "counts":{name:len(table[ROOTS[name]] if name in ROOTS else table) for name,table in tables.items()}}
    directory,reference=path/"data/cache"/IDENTITY,path/"accepted"/IDENTITY
    for folder in (directory,reference):
        folder.mkdir(parents=True)
        for name,value in {"manifest":manifest,**tables}.items():
            (folder/(name+".json")).write_text(json.dumps(value),encoding="utf-8")
    (path/"data/headhunting_rules.json").write_text(json.dumps(rules),encoding="utf-8")
    accepted=snapshot(directory,reference)
    runtime=Runtime(Settings(data_dir=path/"data",gamedata_hash=IDENTITY,tls=False),accepted_snapshot=accepted)
    runtime.qa_accepted=accepted
    with runtime.database.transaction() as session:
        clock=session.get(m.ServerClockState,1)
        clock.mode,clock.fixed_at="fixed",NOW
        accounts.create_account(session,runtime.data,"LimitedDoctor")
        session.get(m.Currency,(1,"4003")).balance=1_000_000
        session.add_all([m.InventoryItem(account_id=1,item_id=key,count=50) for key in ("7003","7004")])
    return runtime


@pytest.fixture
def limited_runtime(tmp_path):
    runtime=build_runtime(tmp_path)
    yield runtime
    runtime.database.close()


def login(runtime,name="LimitedDoctor"):
    with runtime.database.transaction() as session:
        return accounts.login(session,runtime.settings,name=name)["secret"]


def pull(client,token,key="draw",pool=POOL,count=1,mode=0,**fields):
    return client.post("/gacha/advancedGacha" if count==1 else "/gacha/tenAdvancedGacha",
        headers={"secret":token,"seqnum":str(key)},json={"poolId":pool,"useTkt":mode,**fields})


def extra(client,token,key="extra",pool=POOL):
    return client.post("/gacha/getFreeChar",headers={"secret":token,"seqnum":str(key)},json={"poolId":pool})


def clock(runtime,value):
    with runtime.database.transaction() as session:
        session.get(m.ServerClockState,1).fixed_at=value


def test_paid_ten_retries_are_atomic_and_contracts_use_consumable(limited_runtime):
    runtime=limited_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=4) as executor:
            responses=list(executor.map(lambda _:pull(client,token,count=10),range(6)))
    assert all(r.status_code==200 for r in responses),[r.text for r in responses]
    assert all(r.json()==responses[0].json() for r in responses)
    result=responses[0].json()
    after=runtime.sync(token)["user"]
    assert apply(before,result["playerDataDelta"])==after
    assert after["status"]["diamondShard"]==994000
    assert after["consumable"]["coin_qa"]=={"1":{"ts":EXPIRY,"count":10}}
    assert "coin_qa" not in after["inventory"]
    assert after["gacha"]["limit"][POOL]=={"leastFree":1,"poolCnt":10,"recruitedFreeChar":False}
    assert all({"id":"coin_qa","type":"LMTGS_COIN","count":1} in r["itemGet"] for r in result["gachaResultList"])
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.GachaHistory).count()==10
        assert session.query(m.Receipt).count()==1
        assert session.get(m.GachaPity,(1,"LIMITED_"+POOL)).total_pulls==10


def test_free_is_once_per_day_no_accumulation_and_rewind_safe(limited_runtime):
    runtime=limited_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=3) as executor:
            responses=list(executor.map(lambda i:pull(client,token,key=i,mode=3),range(3)))
        assert sorted(r.status_code for r in responses)==[200,409,409]
        assert runtime.sync(token)["user"]["status"]["diamondShard"]==1_000_000
        clock(runtime,NOW+2*86400)
        before=runtime.sync(token)["user"]
        assert before["gacha"]["limit"][POOL]["leastFree"]==1
        result=pull(client,token,key="next",mode=3)
        assert result.status_code==200,result.text
        assert apply(before,result.json()["playerDataDelta"])==runtime.sync(token)["user"]
        clock(runtime,NOW+86400)
        assert runtime.sync(token)["user"]["gacha"]["limit"][POOL]["leastFree"]==0
        assert pull(client,token,key="rewind",mode=3).status_code==409
        assert pull(client,token,key="zero-quota",pool=SECOND,mode=3).status_code==409
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.LimitedFreeDraw).count()==2
        assert session.get(m.LimitedHeadHunting,(1,POOL)).free_draw_count==2
        assert session.get(m.Currency,(1,"coin_qa")).balance==2


@pytest.mark.parametrize("mode,count,fields",[(3,10,{}),(3,1,{"itemId":"7003"}),
    (3,10,{"itemList":[]}),(1,1,{"itemId":"7003"}),(8,10,{})])
def test_invalid_payment_preserves_every_row(limited_runtime,mode,count,fields):
    runtime=limited_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        result=pull(client,token,mode=mode,count=count,**fields)
        assert result.status_code in {400,501},result.text
    assert runtime.sync(token)["user"]==before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.LimitedHeadHunting).count()==session.query(m.HeadHuntingBanner).count()==0
        assert session.query(m.LimitedContract).count()==session.query(m.GachaHistory).count()==0


def test_extra_requires_actual_300_and_does_not_touch_history_pity_or_contract(limited_runtime):
    runtime=limited_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert extra(client,token,"early").status_code==409
        for i in range(30):
            result=pull(client,token,key=i,count=10)
            assert result.status_code==200,result.text
        before=runtime.sync(token)["user"]
        with runtime.database.transaction(write=False) as session:
            pity=dict(session.execute(m.GachaPity.__table__.select()).first()._mapping)
        result=extra(client,token)
        assert result.status_code==200,result.text
        assert extra(client,token).json()==result.json()
        assert extra(client,token,"again").status_code==409
        assert extra(client,token,"wrong-pool",pool=SECOND).status_code==409
        after=runtime.sync(token)["user"]
        assert apply(before,result.json()["playerDataDelta"])==after
        assert result.json()["items"][0]["charGet"]["charId"]=="char_limited_qa_5_0"
        assert after["gacha"]["limit"][POOL]["recruitedFreeChar"] is True
        assert after["consumable"]==before["consumable"]
        assert pull(client,token,"after-extra").status_code==200
    with runtime.database.transaction(write=False) as session:
        now=dict(session.execute(m.GachaPity.__table__.select()).first()._mapping)
        assert now["total_pulls"]==pity["total_pulls"]+1
        assert session.query(m.GachaHistory).count()==301
        assert session.get(m.LimitedHeadHunting,(1,POOL)).extra_source_id is not None


def test_conversion_is_exact_once_including_clock_rewind(limited_runtime):
    runtime=limited_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert pull(client,token,count=10).status_code==200
    clock(runtime,EXPIRY)
    assert runtime.sync(token)["user"]["consumable"]["coin_qa"]["1"]["count"]==10
    clock(runtime,EXPIRY+1)
    after=runtime.sync(token)["user"]
    assert after["inventory"]["EPGS_COIN"]==60
    assert after["consumable"]["coin_qa"]["1"]["count"]==0
    clock(runtime,NOW)
    assert runtime.sync(token)["user"]["inventory"]["EPGS_COIN"]==60
    with TestClient(create_game_app(runtime)) as client:
        response=pull(client,token,key="after-rewind")
        assert response.status_code==409,response.text
    clock(runtime,EXPIRY+2)
    assert runtime.sync(token)["user"]["inventory"]["EPGS_COIN"]==60
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.LimitedContract,(1,"coin_qa")).converted==10


def test_receipt_failure_rolls_back_payment_operator_free_source_and_contract(limited_runtime):
    runtime=limited_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    def reject(connection,cursor,statement,parameters,context,executemany):
        if statement.startswith("INSERT INTO receipts"):
            raise RuntimeError("Owned injected receipt failure")
    event.listen(runtime.database.engine,"before_cursor_execute",reject)
    try:
        with TestClient(create_game_app(runtime)) as client,pytest.raises(RuntimeError,match="receipt failure"):
            pull(client,token,mode=3)
    finally:
        event.remove(runtime.database.engine,"before_cursor_execute",reject)
    assert runtime.sync(token)["user"]==before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.LimitedFreeDraw).count()==session.query(m.LimitedContract).count()==0
        assert session.query(m.LimitedHeadHunting).count()==session.query(m.GachaHistory).count()==0


def test_restart_restore_and_independent_pity(limited_runtime,tmp_path):
    runtime=limited_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        for pool,count in [(POOL,10),(SECOND,1),(STANDARD,10)]:
            response=pull(client,token,key=pool,pool=pool,count=count)
            assert response.status_code==200,response.text
    expected=runtime.sync(token)["user"]
    with runtime.database.transaction(write=False) as session:
        assert {r.group_id:r.total_pulls for r in session.query(m.GachaPity)}=={
            "LIMITED_"+POOL:10,"LIMITED_"+SECOND:1,"STANDARD":10}
    backup=runtime.database.backup(tmp_path/"backups/limited.sqlite3")
    runtime.database.close()
    cold=Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    try:
        assert cold.sync(token)["user"]==expected
        with sqlite3.connect(backup) as db:
            assert db.execute("PRAGMA foreign_key_check").fetchall()==[]
    finally:
        cold.database.close()
    restore=tmp_path/"restored/data"
    restore.mkdir(parents=True)
    shutil.copytree(runtime.settings.data_dir/"cache",restore/"cache")
    shutil.copyfile(runtime.settings.data_dir/"headhunting_rules.json",restore/"headhunting_rules.json")
    settings=Settings(data_dir=restore,gamedata_hash=IDENTITY,tls=False)
    shutil.copyfile(backup,settings.database_path)
    restored=Runtime(settings,accepted_snapshot=snapshot(restore/"cache"/IDENTITY,runtime.qa_accepted.reference))
    try:
        assert restored.sync(token)["user"]==expected
    finally:
        restored.database.close()


@pytest.mark.parametrize("mode,count,cost,fields",[(1,1,0,{}),(2,10,0,{}),(5,10,0,{}),
    (9,10,4800,{"itemList":[{"id":"7003","count":2},{"id":"4003","count":4800}]})])
def test_ordinary_ticket_and_mixed_payments(limited_runtime,mode,count,cost,fields):
    runtime=limited_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response=pull(client,token,count=count,mode=mode,**fields)
        assert response.status_code==200,response.text
    user=runtime.sync(token)["user"]
    assert user["status"]["diamondShard"]==1_000_000-cost
    assert user["consumable"]["coin_qa"]["1"]["count"]==count


def test_actual_first_ten_and_99th_pity_boundary(limited_runtime,monkeypatch):
    runtime=limited_runtime
    token=login(runtime)
    original=standard_headhunting.roll_rarity
    monkeypatch.setattr(standard_headhunting,"roll_rarity",lambda rng,pity:2)
    with TestClient(create_game_app(runtime)) as client:
        for i in range(9):
            response=pull(client,token,key=i,count=10)
            assert response.status_code==200,response.text
            if i==0:
                results=response.json()["gachaResultList"]
                assert all(r["charId"].startswith("char_limited_qa_2_") for r in results[:9])
                assert results[9]["charId"].startswith("char_limited_qa_4_")
        for i in range(8):
            assert pull(client,token,key="tail-"+str(i)).status_code==200
        with runtime.database.transaction(write=False) as session:
            assert session.get(m.GachaPity,(1,"LIMITED_"+POOL)).pulls_without_six==98
        monkeypatch.setattr(standard_headhunting,"roll_rarity",original)
        response=pull(client,token,key="guaranteed-six")
        assert response.status_code==200,response.text
        assert response.json()["charGet"]["charId"].startswith("char_limited_qa_5_")


def test_historical_weighted_selection_and_current_up_branch(limited_runtime,monkeypatch):
    runtime=limited_runtime
    token=login(runtime)
    seen=[]
    class Controlled:
        value=7000
        def __init__(self,*args):
            pass
        def randrange(self,upper):
            return self.value
        def choices(self,values,weights,k):
            seen.append((values,weights))
            return [values[0]]
        def choice(self,values):
            return values[0]
    monkeypatch.setattr(standard_headhunting,"roll_rarity",lambda rng,pity:5)
    monkeypatch.setattr(standard_headhunting.random,"Random",Controlled)
    with TestClient(create_game_app(runtime)) as client:
        response=pull(client,token)
        assert response.status_code==200,response.text
        assert response.json()["charGet"]["charId"]=="char_limited_qa_5_2"
        assert seen==[(["char_limited_qa_5_2","char_limited_qa_5_3","char_limited_qa_5_4"],[500,100,100])]
        Controlled.value=0
        response=pull(client,token,key="up")
        assert response.status_code==200,response.text
        assert response.json()["charGet"]["charId"]=="char_limited_qa_5_0"


@pytest.mark.parametrize("intermediate_sync",[False,True])
def test_four_am_refresh_delta_works_with_and_without_an_intermediate_sync(limited_runtime,intermediate_sync):
    runtime=limited_runtime
    token=login(runtime)
    boundary=((NOW+14400)//86400+1)*86400-14400
    clock(runtime,boundary-1)
    with TestClient(create_game_app(runtime)) as client:
        assert pull(client,token,mode=3).status_code==200
        prior=runtime.sync(token)["user"]
        assert prior["gacha"]["limit"][POOL]["leastFree"]==0
        clock(runtime,boundary)
        current=runtime.sync(token)["user"] if intermediate_sync else None
        if current:
            assert current["gacha"]["limit"][POOL]["leastFree"]==1
        response=pull(client,token,key="paid-after-refresh",mode=1)
        assert response.status_code==200,response.text
        after=runtime.sync(token)["user"]
        assert apply(prior,response.json()["playerDataDelta"])["gacha"]==after["gacha"]
        # A full sync also updates unrelated sanity timestamps. Its actual
        # recipient uses that newer baseline; the stale gacha view still converges.
        assert apply(current or prior,response.json()["playerDataDelta"])==after


def test_conversion_overflow_preserves_balance_and_source_then_recovers(limited_runtime):
    runtime=limited_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert pull(client,token,count=10).status_code==200
    with runtime.database.transaction() as session:
        session.add(m.InventoryItem(account_id=1,item_id="EPGS_COIN",count=2_000_000_000))
    clock(runtime,EXPIRY+1)
    from terralocal.server.domain.errors import DomainError

    with pytest.raises(DomainError,match="数量"):
        runtime.sync(token)
    with runtime.database.transaction() as session:
        assert session.get(m.Currency,(1,"coin_qa")).balance==10
        assert session.get(m.LimitedContract,(1,"coin_qa")).converted_at is None
        session.get(m.InventoryItem,(1,"EPGS_COIN")).count=0
    assert runtime.sync(token)["user"]["inventory"]["EPGS_COIN"]==60


def test_accounts_cannot_consume_each_others_free_quotas_or_contracts(limited_runtime):
    runtime=limited_runtime
    token=login(runtime)
    with runtime.database.transaction() as session:
        accounts.create_account(session,runtime.data,"OtherLimitedDoctor")
    other=login(runtime,"OtherLimitedDoctor")
    with TestClient(create_game_app(runtime)) as client:
        assert pull(client,token,mode=3).status_code==200
        assert runtime.sync(other)["user"]["gacha"]["limit"][POOL]["poolCnt"]==0
        assert pull(client,other,mode=3).status_code==200
    for secret in (token,other):
        user=runtime.sync(secret)["user"]
        assert user["gacha"]["limit"][POOL]["poolCnt"]==1
        assert user["consumable"]["coin_qa"]["1"]["count"]==1


def test_explicit_contract_spending_keeps_expiry_conversion_exact(limited_runtime):
    runtime=limited_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert pull(client,token,count=10).status_code==200
    with runtime.database.transaction() as session:
        Context(session,runtime.data,1).change_item("coin_qa",-3)
    clock(runtime,EXPIRY+1)
    assert runtime.sync(token)["user"]["inventory"]["EPGS_COIN"]==42


@pytest.mark.parametrize("damage",["missing-state","missing-free","wrong-contract","wrong-source","missing-table",
    "text-contract"])
def test_startup_rejects_corrupt_sources_without_repair(limited_runtime,damage):
    runtime=limited_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response=pull(client,token,mode=3)
        assert response.status_code==200,response.text
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute({"missing-state":"DELETE FROM limited_headhunting", "missing-free":"DELETE FROM limited_free_draws",
            "wrong-contract":"UPDATE currencies SET balance=2 WHERE item_id='coin_qa'",
            "wrong-source":"UPDATE limited_free_draws SET used_at=used_at+1",
            "text-contract":"UPDATE limited_contracts SET credited='broken'",
            "missing-table":"DROP TABLE limited_free_draws"}[damage])
        before=list(db.iterdump())
    with pytest.raises(ValueError,match="限定"):
        Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    with sqlite3.connect(runtime.settings.database_path) as db:
        assert list(db.iterdump())==before


def test_online_corrupt_contract_is_a_domain_error_without_partial_draw(limited_runtime):
    runtime=limited_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert pull(client,token,mode=3).status_code==200
        with runtime.database.transaction() as session:
            session.execute(m.LimitedContract.__table__.update().values(credited="broken"))
        response=pull(client,token,key="corrupt")
        assert response.status_code==503,response.text
        with runtime.database.transaction(write=False) as session:
            assert session.query(m.GachaHistory).count()==1


def test_additive_migration_keeps_old_rows(limited_runtime):
    runtime=limited_runtime
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        for name in ("limited_free_draws","limited_headhunting","limited_contracts"):
            db.execute("DROP TABLE "+name)
        db.execute("UPDATE alembic_version SET version_num=?",(MAINLINE_CACHE_REVISION,))
        old={table:list(db.execute("SELECT * FROM "+table)) for table in ("accounts","currencies","operators")}
    cold=Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    try:
        with sqlite3.connect(runtime.settings.database_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0]==REVISION
            assert {table:list(db.execute("SELECT * FROM "+table)) for table in old}==old
    finally:
        cold.database.close()
