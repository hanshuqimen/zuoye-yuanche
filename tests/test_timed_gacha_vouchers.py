"""Owned timed-voucher fixtures; no official gifts or downloadable data."""

import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from test_accepted_data import IDENTITY
from test_accepted_data import snapshot as accepted_snapshot
from test_limited_headhunting_transactions import (
    END,
    NOW,
    POOL,
    SECOND,
    STANDARD,
    build_runtime,
    clock,
    login,
    pull,
)

from terralocal.config import Settings
from terralocal.server.domain import accounts
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.timed_gacha_vouchers import catalog
from terralocal.server.main import create_game_app
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import LIMITED_HEADHUNTING_REVISION, REVISION
from terralocal.server.protocol.delta import apply
from terralocal.server.services.runtime import Runtime

EXPIRY = NOW + 2 * 86400
LIMITED_TEN = "qa_timed_limited_ten"
SINGLE = "qa_timed_exclusive_single"
TEN = "qa_timed_exclusive_ten"
LINK_SINGLE = "qa_timed_linkage_single"
LINK_TEN = "qa_timed_linkage_ten"
LINK_POOL = "LINKAGE_QA"
ITEMS = {LIMITED_TEN:"LIMITED_TKT_GACHA_10", SINGLE:"EXCLUSIVE_TKT_GACHA",TEN:"EXCLUSIVE_TKT_GACHA_10",
         LINK_SINGLE:"LINKAGE_TKT_GACHA",LINK_TEN:"LINKAGE_TKT_GACHA_10"}


def voucher_tables(tables,rules):
    for item,kind in ITEMS.items():
        tables["item_table"]["items"][item]={"itemId":item,"name":item,"itemType":kind}
    table=tables["gacha_table"]
    table["gachaPoolClient"].append({"gachaPoolId":LINK_POOL,"gachaRuleType":"LINKAGE",
        "guarantee5Count":0,"guarantee5Avail":0,"openTime":NOW-86400,"endTime":END})
    table["limitTenGachaItem"]=[{"itemId":LIMITED_TEN,"endTime":EXPIRY}]
    table["normalGachaItem"]=[{"itemId":item,"endTime":EXPIRY,"gachaPoolId":STANDARD,"isTen":ten}
                              for item,ten in [(SINGLE,False),(TEN,True)]]
    table["linkageGachaItem"]=[{"itemId":item,"endTime":EXPIRY,"gachaPoolId":LINK_POOL,"isTen":ten}
                              for item,ten in [(LINK_SINGLE,False),(LINK_TEN,True)]]


@pytest.fixture
def voucher_runtime(tmp_path):
    runtime=build_runtime(tmp_path,change=voucher_tables)
    # Explicit QA grants. This fixture does not invent an event/login producer.
    with runtime.database.transaction() as session:
        ctx=Context(session,runtime.data,1)
        for item in ITEMS:
            ctx.change_item(item,5)
    yield runtime
    runtime.database.close()


def test_combined_limited_ten_is_retry_safe_and_emits_contract(voucher_runtime):
    runtime=voucher_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    assert all(item not in before["inventory"] for item in ITEMS)
    assert before["consumable"][LIMITED_TEN]=={"1":{"ts":EXPIRY,"count":5}}
    with TestClient(create_game_app(runtime)) as client:
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses=list(pool.map(lambda _:pull(client,token,count=10,mode=9,itemList=[{"id":LIMITED_TEN,"count":1}]),range(6)))
        assert all(r.status_code==200 for r in responses),[r.text for r in responses]
        assert all(r.json()==responses[0].json() for r in responses)
    after=runtime.sync(token)["user"]
    assert apply(before,responses[0].json()["playerDataDelta"])==after
    assert after["consumable"][LIMITED_TEN]["1"]["count"]==4
    assert after["consumable"]["coin_qa"]["1"]["count"]==10
    assert after["status"]["diamondShard"]==before["status"]["diamondShard"]
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.TimedGachaVoucher,(1,LIMITED_TEN)).spent==1
        assert session.query(m.GachaHistory).count()==10


@pytest.mark.parametrize("pool",[POOL,SECOND])
def test_limited_voucher_has_type_scope_instead_of_guessed_numeric_pool_suffix(voucher_runtime,pool):
    runtime=voucher_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        response=pull(client,token,pool=pool,count=10,mode=9,itemList=[{"id":LIMITED_TEN,"count":1}])
        assert response.status_code==200,response.text


@pytest.mark.parametrize("count,item,mode,fields",[(1,SINGLE,4,{}),(10,TEN,9,{}),
    (10,SINGLE,9,{"extra_cost":4800})])
def test_exclusive_single_ten_and_mixed_payments_use_the_bound_pool(voucher_runtime,count,item,mode,fields):
    runtime=voucher_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    if mode==4:
        kwargs={"itemId":item}
        spent=1
    else:
        spent=2 if "extra_cost" in fields else 1
        kwargs={"itemList":[{"id":item,"count":spent}]}
        if "extra_cost" in fields:
            kwargs["itemList"].append({"id":"4003","count":fields["extra_cost"]})
    with TestClient(create_game_app(runtime)) as client:
        response=pull(client,token,pool=STANDARD,count=count,mode=mode,**kwargs)
        assert response.status_code==200,response.text
    after=runtime.sync(token)["user"]
    assert apply(before,response.json()["playerDataDelta"])==after
    assert after["consumable"][item]["1"]["count"]==5-spent
    assert after["status"]["diamondShard"]==1_000_000-fields.get("extra_cost",0)


@pytest.mark.parametrize("pool,count,mode,fields",[(STANDARD,10,9,{"itemList":[{"id":LIMITED_TEN,"count":1}]}),
    (POOL,1,4,{"itemId":SINGLE}),(POOL,1,4,{"itemId":LIMITED_TEN}),
    (STANDARD,1,4,{"itemId":LINK_SINGLE}), (STANDARD,10,9,{"itemList":[{"id":LINK_TEN,"count":1}]}),
    (STANDARD,1,1,{"itemId":SINGLE}),(STANDARD,1,4,{"itemId":""}),
    (STANDARD,10,9,{"itemList":[{"id":TEN,"count":1},{"id":SINGLE,"count":1}]}),
    (STANDARD,10,9,{"itemList":[{"id":SINGLE,"count":2},{"id":SINGLE,"count":8}]}),
    (STANDARD,10,9,{"itemList":[{"id":SINGLE,"count":9}]})])
def test_invalid_pool_count_or_payment_preserves_every_asset(voucher_runtime,pool,count,mode,fields):
    runtime=voucher_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    with TestClient(create_game_app(runtime)) as client:
        response=pull(client,token,pool=pool,count=count,mode=mode,**fields)
        assert response.status_code==400,response.text
    assert runtime.sync(token)["user"]==before
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.GachaHistory).count()==0
        assert session.query(m.Receipt).count()==0
        assert all(row.spent==0 for row in session.query(m.TimedGachaVoucher))


def test_expiry_boundary_is_consumable_only_and_cannot_revive_on_rewind(voucher_runtime):
    runtime=voucher_runtime
    token=login(runtime)
    clock(runtime,EXPIRY)
    with TestClient(create_game_app(runtime)) as client:
        response=pull(client,token,pool=STANDARD,mode=4,itemId=SINGLE)
        assert response.status_code==200,response.text
        clock(runtime,EXPIRY+1)
        expired=runtime.sync(token)["user"]
        assert all(expired["consumable"][item]["1"]["count"]==0 for item in ITEMS)
        assert "EPGS_COIN" not in expired["inventory"]
        assert pull(client,token,"expired",pool=STANDARD,mode=4,itemId=SINGLE).status_code==409
        clock(runtime,NOW)
        assert pull(client,token,"rewound",pool=STANDARD,mode=4,itemId=SINGLE).status_code==409
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.TimedGachaVoucher,(1,SINGLE)).expired==4
        assert session.query(m.GachaHistory).count()==1


def test_receipt_failure_rolls_back_voucher_pity_history_and_character(voucher_runtime):
    runtime=voucher_runtime
    token=login(runtime)
    before=runtime.sync(token)["user"]
    def fail(connection,cursor,statement,parameters,context,executemany):
        if statement.startswith("INSERT INTO receipts"):
            raise RuntimeError("Owned receipt fault")
    event.listen(runtime.database.engine,"before_cursor_execute",fail)
    try:
        with TestClient(create_game_app(runtime)) as client,pytest.raises(RuntimeError,match="receipt fault"):
            pull(client,token,count=10,mode=9,itemList=[{"id":LIMITED_TEN,"count":1}])
    finally:
        event.remove(runtime.database.engine,"before_cursor_execute",fail)
    assert runtime.sync(token)["user"]==before


def test_account_isolation_and_missing_voucher_balance(voucher_runtime):
    runtime=voucher_runtime
    with runtime.database.transaction() as session:
        accounts.create_account(session,runtime.data,"NoVoucherDoctor")
    other=login(runtime,"NoVoucherDoctor")
    with TestClient(create_game_app(runtime)) as client:
        response=pull(client,other,pool=STANDARD,mode=4,itemId=SINGLE)
        assert response.status_code==400,response.text
    with runtime.database.transaction(write=False) as session:
        assert session.query(m.TimedGachaVoucher).filter_by(account_id=2).count()==0
        assert session.get(m.TimedGachaVoucher,(1,SINGLE)).spent==0


def test_cold_and_full_sql_runtime_restore_preserve_spend_and_expiry(voucher_runtime,tmp_path):
    runtime=voucher_runtime
    token=login(runtime)
    with TestClient(create_game_app(runtime)) as client:
        assert pull(client,token,pool=STANDARD,mode=4,itemId=SINGLE).status_code==200
    clock(runtime,EXPIRY+1)
    expected=runtime.sync(token)["user"]
    backup=runtime.database.backup(tmp_path/"backup/vouchers.sqlite3")
    runtime.database.close()
    cold=Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    try:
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
        assert restored.sync(token)["user"]==expected
    finally:
        restored.database.close()


@pytest.mark.parametrize("damage",["missing-source","missing-table","wrong-stock","wrong-version","text-counter"])
def test_corrupt_source_is_rejected_read_only(voucher_runtime,damage):
    runtime=voucher_runtime
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute({"missing-source":"DELETE FROM timed_gacha_vouchers", "missing-table":"DROP TABLE timed_gacha_vouchers",
            "wrong-stock":"UPDATE inventory_items SET count=count+1 WHERE item_id='qa_timed_exclusive_single'",
            "wrong-version":"UPDATE timed_gacha_vouchers SET rules_hash='wrong'",
            "text-counter":"UPDATE timed_gacha_vouchers SET credited='broken'"}[damage])
        expected=list(db.iterdump())
    with pytest.raises(ValueError,match="寻访券"):
        Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    with sqlite3.connect(runtime.settings.database_path) as db:
        assert list(db.iterdump())==expected


def test_additive_0047_migration_does_not_create_automatic_gifts(tmp_path):
    runtime=build_runtime(tmp_path,change=voucher_tables)
    runtime.database.close()
    with sqlite3.connect(runtime.settings.database_path) as db:
        db.execute("DROP TABLE timed_gacha_vouchers")
        db.execute("UPDATE alembic_version SET version_num=?",(LIMITED_HEADHUNTING_REVISION,))
        before={name:list(db.execute("SELECT * FROM "+name)) for name in ("accounts","inventory_items","currencies")}
    cold=Runtime(runtime.settings,accepted_snapshot=runtime.qa_accepted)
    try:
        with sqlite3.connect(runtime.settings.database_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0]==REVISION
            assert db.execute("SELECT count(*) FROM timed_gacha_vouchers").fetchone()[0]==0
            assert {name:list(db.execute("SELECT * FROM "+name)) for name in before}==before
    finally:
        cold.database.close()


@pytest.mark.parametrize("damage",["bool-expiry","late-expiry","duplicate","wrong-kind","wrong-pool","bool-ten"])
def test_catalog_rejects_unbound_or_ambiguous_rows(tmp_path,damage):
    runtime=build_runtime(tmp_path,change=voucher_tables)
    try:
        from types import SimpleNamespace

        table=json.loads(json.dumps(runtime.data.table("gacha_table")))
        items=json.loads(json.dumps(runtime.data.table("item_table")["items"]))
        row=table["normalGachaItem"][0]
        if damage=="bool-expiry":
            row["endTime"]=True
        elif damage=="late-expiry":
            row["endTime"]=END+1
        elif damage=="duplicate":
            table["normalGachaItem"].append(dict(row))
        elif damage=="wrong-kind":
            items[SINGLE]["itemType"]="TKT_GACHA"
        elif damage=="wrong-pool":
            row["gachaPoolId"]=LINK_POOL
        else:
            row["isTen"]=1
        data=SimpleNamespace(manifest={"tables":{"gacha_table":1}},table=lambda name:table,item=items.__getitem__)
        with pytest.raises(ValueError):
            catalog(data)
    finally:
        runtime.database.close()


def test_credit_overflow_does_not_change_the_accepted_lot(voucher_runtime):
    runtime=voucher_runtime
    with pytest.raises(DomainError,match="数量"):
        with runtime.database.transaction() as session:
            Context(session,runtime.data,1).change_item(SINGLE,2_000_000_000)
    with runtime.database.transaction(write=False) as session:
        assert session.get(m.TimedGachaVoucher,(1,SINGLE)).credited==5
