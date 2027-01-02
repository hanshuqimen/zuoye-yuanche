"""Bulk dependency reads preserve fields, absence, key semantics and rollback."""
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import JSON, Integer, String, event, update
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from terralocal.server.domain import validation_memo as memo
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database


class AuthoredBase(DeclarativeBase):
    pass


class AuthoredLink(AuthoredBase):
    __tablename__='authored_lookup_links'
    group_id: Mapped[int]=mapped_column(Integer,primary_key=True)
    label: Mapped[str]=mapped_column(String(collation='NOCASE'),primary_key=True)
    payload: Mapped[dict]=mapped_column(JSON)


@pytest.fixture
def database(tmp_path):
    result=Database(tmp_path/'lookup.sqlite3')
    result.initialize()
    AuthoredBase.metadata.create_all(result.engine)
    with result.transaction() as session:
        session.add_all(m.AuditLog(id=index,actor='qa',action='dependency',detail={'flag':True,'index':index},created_at=1)
            for index in range(10,30))
        session.add_all(AuthoredLink(group_id=group,label=label,payload={'value':group})
            for group,label in [(1,'a'),(1,'b'),(2,'a'),(2,'b')])
    try:
        yield result
    finally:
        result.close()


def context(session):
    return SimpleNamespace(session=session,data=object(),account_id=1)


def validator(model,keys):
    calls=[]
    def validate(get):
        calls.append([get(model,key) is not None for key in keys])
        return len(calls)
    return validate,calls


def counted(database,action):
    statements=[]
    def observe(connection,cursor,statement,parameters,context,executemany):
        if statement.lstrip().upper().startswith('SELECT'):
            statements.append(statement)
    event.listen(database.engine,'before_cursor_execute',observe)
    try:
        value=action()
    finally:
        event.remove(database.engine,'before_cursor_execute',observe)
    return value,statements


def test_unloaded_existing_dependencies_use_one_query_and_keep_the_same_validated_value(database):
    with database.transaction() as session:
        ctx=context(session)
        validate,calls=validator(m.AuditLog,list(range(10,26)))
        assert memo.evaluate(ctx,'rows',{},validate)==1
        session.expunge_all()
        result,queries=counted(database,lambda:memo.evaluate(ctx,'rows',{},validate))
        assert result==1 and calls==[[True]*16]
        assert len(queries)==1 and 'audit_log' in queries[0]


@pytest.mark.parametrize('replacement',[1,1.0])
def test_loaded_untracked_JSON_type_change_is_still_revalidated(database,replacement):
    with database.transaction() as session:
        ctx=context(session)
        validate,calls=validator(m.AuditLog,list(range(10,18)))
        assert memo.evaluate(ctx,'json',{},validate)==1
        row=session.get(m.AuditLog,12)
        row.detail['flag']=replacement
        assert row not in session.dirty
        assert memo.evaluate(ctx,'json',{},validate)==2 and len(calls)==2


def test_missing_dependency_appearance_change_and_deletion_each_invalidate_a_large_graph(database):
    with database.transaction() as session:
        ctx=context(session)
        keys=[10,11,12,13,900]
        validate,calls=validator(m.AuditLog,keys)
        assert memo.evaluate(ctx,'missing',{},validate)==1
        assert memo.evaluate(ctx,'missing',{},validate)==1
        row=m.AuditLog(id=900,actor='qa',action='new',detail={},created_at=1)
        session.add(row)
        session.flush()
        assert memo.evaluate(ctx,'missing',{},validate)==2
        row.detail['new']=True
        assert row not in session.dirty
        assert memo.evaluate(ctx,'missing',{},validate)==3
        session.delete(row)
        session.flush()
        assert memo.evaluate(ctx,'missing',{},validate)==4
        assert [values[-1] for values in calls]==[False,True,True,False]


def test_composite_primary_keys_are_matched_independently_and_fields_are_checked(database):
    with database.transaction() as session:
        ctx=context(session)
        keys=[(1,'a'),(1,'b'),(2,'a'),(2,'b')]
        validate,calls=validator(AuthoredLink,keys)
        assert memo.evaluate(ctx,'composite',{},validate)==1
        session.expunge_all()
        value,queries=counted(database,lambda:memo.evaluate(ctx,'composite',{},validate))
        assert value==1 and len(queries)==1
        row=session.get(AuthoredLink,(2,'b'))
        row.payload['value']=False
        assert memo.evaluate(ctx,'composite',{},validate)==2 and len(calls)==2


def test_database_collation_cannot_turn_a_new_reference_into_a_false_bulk_miss(database):
    with database.transaction() as session:
        ctx=context(session)
        keys=[(5,'a'),(5,'b'),(5,'c'),(5,'d')]
        validate,calls=validator(AuthoredLink,keys)
        assert memo.evaluate(ctx,'collation',{},validate)==1
        session.add(AuthoredLink(group_id=5,label='A',payload={'value':1}))
        session.flush()
        session.expunge_all()
        assert memo.evaluate(ctx,'collation',{},validate)==2
        assert calls==[[False]*4,[True,False,False,False]]


def test_original_get_key_coercion_is_preserved_for_integer_primary_keys(database):
    with database.transaction() as session:
        ctx=context(session)
        validate,calls=validator(m.ServerClockState,['31','32','33','34'])
        assert memo.evaluate(ctx,'coercion',{},validate)==1
        session.add(m.ServerClockState(id=31,mode='fixed',offset=2,fixed_at=1))
        session.flush()
        assert memo.evaluate(ctx,'coercion',{},validate)==2
        assert calls==[[False]*4,[True,False,False,False]]


def test_pending_unrelated_write_keeps_original_get_autoflush_timing(database):
    with database.transaction() as session:
        ctx=context(session)
        held=[session.get(m.AuditLog,index) for index in range(10,14)]
        validate,calls=validator(m.AuditLog,[row.id for row in held])
        assert memo.evaluate(ctx,'pending',{},validate)==1
        invalid=m.AuditLog(actor=None,action='not-ready',detail={},created_at=1)
        session.add(invalid)
        assert memo.evaluate(ctx,'pending',{},validate)==1
        assert invalid in session.new and len(calls)==1
        session.expunge(invalid)


def test_custom_getter_remains_the_authority_instead_of_being_bypassed(database,monkeypatch):
    with database.transaction() as session:
        ctx=context(session)
        held=[session.get(m.AuditLog,index) for index in range(10,14)]
        validate,calls=validator(m.AuditLog,[row.id for row in held])
        assert memo.evaluate(ctx,'custom',{},validate)==1
        original=session.get
        inspected=[]
        def get(*args,**kwargs):
            inspected.append(args)
            return original(*args,**kwargs)
        monkeypatch.setattr(session,'get',get)
        assert memo.evaluate(ctx,'custom',{},validate)==1
        assert len(inspected)==4 and len(calls)==1


def test_expired_rows_reload_database_field_changes_before_comparison(database):
    with database.transaction() as session:
        ctx=context(session)
        validate,calls=validator(m.AuditLog,list(range(10,18)))
        assert memo.evaluate(ctx,'expired',{},validate)==1
        session.execute(update(m.AuditLog).where(m.AuditLog.id==11).values(detail={'flag':False}),
            execution_options={'synchronize_session':False})
        session.expire_all()
        assert memo.evaluate(ctx,'expired',{},validate)==2 and len(calls)==2


def test_savepoint_rollback_rechecks_a_reference_that_just_disappeared(database):
    with database.transaction() as session:
        ctx=context(session)
        validate,calls=validator(m.AuditLog,[10,11,12,13,901])
        assert memo.evaluate(ctx,'rollback',{},validate)==1
        nested=session.begin_nested()
        session.add(m.AuditLog(id=901,actor='qa',action='transient',detail={},created_at=1))
        session.flush()
        assert memo.evaluate(ctx,'rollback',{},validate)==2
        nested.rollback()
        assert memo.evaluate(ctx,'rollback',{},validate)==3
        assert [values[-1] for values in calls]==[False,True,False]


@pytest.mark.parametrize('composite',[False,True])
def test_large_batches_stay_bounded_and_preserve_every_reference(database,composite):
    count=1100 if not composite else 600
    model=AuthoredLink if composite else m.AuditLog
    keys=[(8,str(index)) for index in range(count)] if composite else list(range(1000,1000+count))
    with database.transaction() as session:
        if composite:
            session.add_all(AuthoredLink(group_id=group,label=label,payload={}) for group,label in keys)
        else:
            session.add_all(m.AuditLog(id=ident,actor='qa',action='chunk',detail={},created_at=1) for ident in keys)
    with database.transaction() as session:
        ctx=context(session)
        validate,calls=validator(model,keys)
        assert memo.evaluate(ctx,'chunks',{},validate)==1
        session.expunge_all()
        value,queries=counted(database,lambda:memo.evaluate(ctx,'chunks',{},validate))
        assert value==1 and calls==[[True]*count]
        assert len(queries)==3


def test_same_session_unloaded_direct_SQL_JSON_change_is_not_hidden(database):
    with database.transaction() as session:
        ctx=context(session)
        validate,calls=validator(m.AuditLog,list(range(10,18)))
        assert memo.evaluate(ctx,'SQL',{},validate)==1
        session.expunge_all()
        session.connection().exec_driver_sql('UPDATE audit_log SET detail=? WHERE id=?',
            (json.dumps({'flag':False}),12))
        assert memo.evaluate(ctx,'SQL',{},validate)==2 and len(calls)==2
