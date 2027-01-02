"""Full history reads retain mutation, membership and transaction semantics."""
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import event, select, update

from terralocal.server.domain.context import Context
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database


def version(ident, sequence, *, account_id=1):
    return m.BuildingMoraleVersion(id=ident,account_id=account_id,uid=str(account_id),data_hash='authored',
        catalog_hash='authored',sequence=sequence,previous_id=None,origin='PREPARE',observed_at=1,
        event_id='event-'+ident,definition={'flag':True,'nested':[{'value':sequence}]},definition_hash='authored')


@pytest.fixture
def database(tmp_path):
    database=Database(tmp_path/'history.sqlite3')
    database.initialize()
    with database.transaction() as session:
        session.add_all(m.Account(id=index,uid=str(index),name='authored-'+str(index),password_hash=None,
            preset='standard',created_at=1) for index in (1,2))
        session.flush()
        session.add_all([version('one',1),version('two',2),version('other',1,account_id=2)])
    try:
        yield database
    finally:
        database.close()


def context(session):
    return SimpleNamespace(session=session,account_id=1)


def read(ctx):
    return Context.rows(ctx,m.BuildingMoraleVersion)


def ordinary(ctx):
    return ctx.session.scalars(select(m.BuildingMoraleVersion).where(
        m.BuildingMoraleVersion.account_id==ctx.account_id)).all()


def test_unchanged_read_queries_all_columns_but_decodes_no_history_JSON(database,monkeypatch):
    calls=[]
    original=json.loads
    def loads(value):
        calls.append(value)
        return original(value)
    # Install before compilation and retain the same observer for both reads;
    # SQLAlchemy caches its JSON result processor on the dialect.
    monkeypatch.setattr(json,'loads',loads)
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        assert len(calls)==2
        calls.clear()
        statements=[]
        def observe(connection,cursor,statement,parameters,context,executemany):
            if statement.lstrip().upper().startswith('SELECT'):
                statements.append(statement)
        event.listen(database.engine,'before_cursor_execute',observe)
        try:
            second=read(ctx)
        finally:
            event.remove(database.engine,'before_cursor_execute',observe)
        assert second==first and second is not first and not calls
        assert len(statements)==1
        assert all(attr.columns[0].name in statements[0] for attr in m.BuildingMoraleVersion.__mapper__.column_attrs)
        second.clear()
        assert read(ctx)==first


@pytest.mark.parametrize('value',[1,1.0,False])
def test_untracked_nested_JSON_keeps_live_types_and_is_not_overwritten(database,value):
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        first[0].definition['flag']=value
        assert first[0] not in session.dirty
        again=read(ctx)
        assert again[0] is first[0] and type(again[0].definition['flag']) is type(value)
        assert again[0].definition['flag']==value and again==ordinary(ctx)


def test_pending_insert_update_delete_flush_and_membership_match_ordinary_reads(database):
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        first[0].definition={'changed':True}
        session.delete(first[1])
        session.add(version('three',3))
        again=read(ctx)
        assert [row.id for row in again]==['one','three']
        assert again[0].definition=={'changed':True} and again==ordinary(ctx)
        assert not session.new and not session.deleted


def test_no_autoflush_keeps_pending_rows_unflushed_and_existing_live_fields(database):
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        with session.no_autoflush:
            first[0].observed_at=3
            pending=version('three',3)
            session.add(pending)
            assert read(ctx)==ordinary(ctx)==first
            assert first[0].observed_at==3 and pending in session.new
        assert [row.id for row in read(ctx)]==['one','two','three']


@pytest.mark.parametrize('column,replacement',[('uid','changed'),('definition_hash','changed'),('observed_at',3),
    ('definition',{'flag':False,'nested':[{'value':7}]})])
def test_expired_rows_and_direct_SQL_changes_use_current_values(database,column,replacement):
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        session.execute(update(m.BuildingMoraleVersion).where(m.BuildingMoraleVersion.id=='one')
            .values(**{column:replacement}),execution_options={'synchronize_session':False})
        session.expire_all()
        assert getattr(read(ctx)[0],column)==replacement
        assert read(ctx)==ordinary(ctx) and read(ctx)[0] is first[0]


def test_expunge_reloads_entities_instead_of_returning_detached_history(database):
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        session.expunge_all()
        session.connection().exec_driver_sql('UPDATE building_morale_versions SET definition=? WHERE id=?',
            (json.dumps({'new':True}),'one'))
        again=read(ctx)
        assert again[0] is not first[0] and again[0].definition=={'new':True}
        assert again==ordinary(ctx)


def test_nested_rollback_removes_transient_history_and_restores_changed_JSON(database):
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        nested=session.begin_nested()
        first[0].definition={'temporary':True}
        session.add(version('three',3))
        assert [row.id for row in read(ctx)]==['one','two','three']
        nested.rollback()
        again=read(ctx)
        assert [row.id for row in again]==['one','two']
        assert again[0].definition=={'flag':True,'nested':[{'value':1}]}


def test_account_and_transaction_changes_discard_previous_objects(database):
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        ctx.account_id=2
        assert [row.id for row in read(ctx)]==['other']
        ctx.account_id=1
        assert read(ctx)==first
    with database.transaction() as session:
        ctx.session=session
        again=read(ctx)
        assert again==ordinary(ctx) and again[0] is not first[0]


def test_custom_session_query_and_ORM_hooks_keep_the_original_path(database,monkeypatch):
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        original=session.scalars
        seen=[]
        def scalars(*args,**kwargs):
            seen.append(args)
            return original(*args,**kwargs)
        monkeypatch.setattr(session,'scalars',scalars)
        assert read(ctx)==first and len(seen)==1
        monkeypatch.undo()
        statements=[]
        def observe(state):
            statements.append(state.statement)
        event.listen(session,'do_orm_execute',observe)
        try:
            assert read(ctx)==first
        finally:
            event.remove(session,'do_orm_execute',observe)
        assert len(statements)==1


def test_empty_history_observes_later_insertion(database):
    with database.transaction() as session:
        ctx=context(session)
        ctx.account_id=3
        assert read(ctx)==read(ctx)==[]
        ctx.account_id=2
        session.delete(read(ctx)[0])
        assert read(ctx)==[]
        session.add(version('new-other',2,account_id=2))
        assert [row.id for row in read(ctx)]==['new-other']


@pytest.mark.parametrize('column,replacement',[
    ('definition','{ "flag": true, "nested": [{"value": 1}] }'),
    ('uid','different'),('definition_hash','different'),('observed_at',1.5)])
def test_every_raw_field_change_uses_standard_query_even_for_loaded_objects(database,column,replacement):
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        session.connection().exec_driver_sql(
            f'UPDATE building_morale_versions SET {column}=? WHERE id=?',(replacement,'one'))
        statements=[]
        def observe(connection,cursor,statement,parameters,context,executemany):
            if statement.lstrip().upper().startswith('SELECT'):
                statements.append(statement)
        event.listen(database.engine,'before_cursor_execute',observe)
        try:
            again=read(ctx)
        finally:
            event.remove(database.engine,'before_cursor_execute',observe)
        assert again==first==ordinary(ctx)
        assert len(statements)==3 and 'CAST(' not in statements[1]


def test_direct_SQL_deletion_excludes_a_still_loaded_entity(database):
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        session.connection().exec_driver_sql('DELETE FROM building_morale_versions WHERE id=?',('two',))
        again=read(ctx)
        assert [row.id for row in again]==['one'] and again==ordinary(ctx)
        assert again[0] is first[0]


def test_a_new_context_does_not_inherit_another_requests_JSON_read_witness(database):
    with database.transaction() as session:
        first=read(context(session))
        ctx=context(session)
        statements=[]
        def observe(connection,cursor,statement,parameters,context,executemany):
            if statement.lstrip().upper().startswith('SELECT'):
                statements.append(statement)
        event.listen(database.engine,'before_cursor_execute',observe)
        try:
            assert read(ctx)==first
        finally:
            event.remove(database.engine,'before_cursor_execute',observe)
        assert len(statements)==2 and 'CAST(' not in statements[0]


def test_custom_JSON_decoder_keeps_each_standard_decode(database):
    calls=[]
    def loads(value):
        calls.append(value)
        return json.loads(value)
    database.engine.dialect._json_deserializer=loads
    with database.transaction() as session:
        ctx=context(session)
        first=read(ctx)
        assert len(calls)==2
        assert read(ctx)==first and len(calls)==4
