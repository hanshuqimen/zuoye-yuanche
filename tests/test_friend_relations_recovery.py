"""Social save restart, additive upgrade, archival identity and refusal safety."""

import copy
import shutil
import sqlite3

import pytest
from test_friend_relations import accept, full, post, send
from test_friend_relations import world as friend_world
from test_friend_relations_boundaries import pair
from test_social_shop import rows

from terralocal.server.domain import accounts
from terralocal.server.domain import friend_facts as facts
from terralocal.server.domain import friend_relations as relations
from terralocal.server.domain.context import Context
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import BUILDING_VISIT_REVISION, REVISION
from terralocal.server.services.runtime import Runtime

world = friend_world


def test_both_full_users_and_friend_projections_survive_cold_and_a_new_local_sql_copy(world, tmp_path):
    pair(world.host, world.guest, 'real')
    assert post(world.host, '/social/setFriendAlias', {'friendId': world.guest.uid, 'alias': 'Saved alias'}, 'alias').status_code == 200
    assert post(world.host, '/social/setStarFriendList', {'idList': [world.guest.uid]}, 'star').status_code == 200
    expected = {key: full(getattr(world, key)) for key in ('host', 'guest')}
    frozen = rows(world.runtime)
    original, accepted = world.runtime, world.runtime._natural_reference
    original.database.close()
    cold = Runtime(original.settings, accepted_snapshot=accepted)
    try:
        for key, user in expected.items():
            assert cold.sync(getattr(world, key).token)['user'] == user
        assert rows(cold) == frozen
        target = tmp_path / 'local-social-copy'
        target.mkdir()
        shutil.copytree(cold.data.directory, target / 'cache' / cold.settings.gamedata_hash)
        cold.database.backup(target / cold.database.path.name)
        copied = AcceptedDataSnapshot(target / 'cache' / cold.settings.gamedata_hash,
            accepted.reference, expected_hash=cold.settings.gamedata_hash)
        local = Runtime(cold.settings.model_copy(update={'data_dir': target}), accepted_snapshot=copied)
        try:
            assert rows(local) == frozen
            for key, user in expected.items():
                assert local.sync(getattr(world, key).token)['user'] == user
            with local.database.transaction(write=False) as session:
                relations.validate(Context(session, local.data, world.host.id))
        finally:
            local.database.close()
    finally:
        cold.database.close()


def make_0081(world):
    runtime = world.runtime
    runtime.database.close()
    with sqlite3.connect(runtime.database.path) as db:
        for name in ('friend_social_changes', 'local_friend_requests'):
            db.execute('DROP TABLE ' + name)
        db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_VISIT_REVISION,))
    return rows(runtime)


def test_0081_upgrade_adds_only_two_empty_tables_and_preserves_all_old_rows(world):
    before = make_0081(world)
    cold = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        after = rows(cold)
        assert set(after) - set(before) == {'friend_social_changes', 'local_friend_requests'}
        assert all(after[key] == value for key, value in before.items() if key != 'alembic_version')
        assert after['alembic_version'] == [(REVISION,)]
    finally:
        cold.database.close()


def test_failed_second_ddl_rolls_back_the_first_added_table_and_old_stamp(world, monkeypatch):
    before = make_0081(world)

    def failed(*args, **kwargs):
        raise RuntimeError('Injected second social DDL failure')

    monkeypatch.setattr(m.LocalFriendRequest.__table__, 'create', failed)
    with pytest.raises(RuntimeError, match='Injected second social DDL failure'):
        Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    assert rows(world.runtime) == before


@pytest.mark.parametrize('damage', ['projection', 'sequence', 'owner', 'actor', 'request-source',
    'request-state', 'request-account', 'request-event', 'request-orphan', 'change-orphan',
    'rule-version', 'missing-table', 'wrong-stamp', 'json-type'])
def test_invalid_social_save_is_rejected_before_any_startup_write(world, damage):
    pair(world.host, world.guest, 'original')
    runtime = world.runtime
    with runtime.database.transaction() as session:
        change = session.query(m.FriendSocialChange).filter_by(uid=world.host.uid, kind='BASELINE').one()
        request = session.query(m.LocalFriendRequest).one()
        if damage == 'projection':
            row = session.get(m.Friend, (world.host.id, world.guest.uid))
            row.profile = {**row.profile, 'aliasName': 'Unrecorded alias'}
        elif damage == 'sequence':
            change.sequence = 99
        elif damage == 'owner':
            change.uid = 'unknown-old-owner'
        elif damage == 'actor':
            change.actor_uid = world.guest.uid
        elif damage == 'request-source':
            value = copy.deepcopy(request.definition)
            value['origin']['afterBattle'] = 999
            request.definition = value
        elif damage == 'request-state':
            request.state = 'REFUSED'
        elif damage == 'request-account':
            request.sender_id = world.guest.id
        elif damage == 'request-event':
            event = session.get(m.DomainEvent, request.event_id)
            event.payload = {'value': 0}
        elif damage == 'request-orphan':
            session.delete(request)
        elif damage == 'change-orphan':
            session.delete(change)
        elif damage == 'rule-version':
            request.rules_hash = 'unmatched-source'
        elif damage == 'json-type':
            change.definition = ['invalid JSON shape']
    runtime.database.close()
    with sqlite3.connect(runtime.database.path) as db:
        if damage == 'missing-table':
            db.execute('DROP TABLE friend_social_changes')
        elif damage == 'wrong-stamp':
            db.execute('UPDATE alembic_version SET version_num=?', (BUILDING_VISIT_REVISION,))
    before = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    assert rows(runtime) == before


def erase_account(world, account_id):
    # FK enforcement remains enabled. Retain independent cross-account facts.
    with world.runtime.database.transaction() as session:
        for table in reversed(m.Base.metadata.sorted_tables):
            if table.name not in {'building_visits', 'friend_social_changes', 'local_friend_requests'} and 'account_id' in table.c:
                session.execute(table.delete().where(table.c.account_id == account_id))
        session.delete(session.get(m.Account, account_id))


@pytest.mark.parametrize('accepted', [False, True])
def test_deleting_the_sender_archives_facts_and_never_fabricates_a_live_inbox(world, accepted):
    assert send(world.host, world.guest).status_code == 200
    if accepted:
        assert accept(world.guest, world.host).status_code == 200
    erase_account(world, world.host.id)
    with world.runtime.database.transaction(write=False) as session:
        request = session.query(m.LocalFriendRequest).one()
        assert request.sender_id is None and request.sender_uid == world.host.uid
        assert all(row.account_id is None for row in session.query(m.FriendSocialChange).filter_by(uid=world.host.uid))
        relations.validate(Context(session, world.runtime.data, world.guest.id))
    assert full(world.guest)['pushFlags']['hasFriendRequest'] is False
    expected = full(world.guest)
    before = rows(world.runtime)
    world.runtime.database.close()
    cold = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        assert cold.sync(world.guest.token)['user'] == expected
        assert rows(cold) == before
    finally:
        cold.database.close()


def test_uid_allocation_keeps_the_archived_request_identity_reserved(world, monkeypatch):
    assert send(world.host, world.guest).status_code == 200
    old_uid = world.host.uid
    erase_account(world, world.host.id)
    fresh = next(str(value) for value in range(10000001, 10000100) if str(value) not in {old_uid, world.guest.uid})
    candidates = iter([int(old_uid) - 10000000, int(fresh) - 10000000])
    monkeypatch.setattr(accounts.secrets, 'randbelow', lambda maximum: next(candidates))
    with world.runtime.database.transaction() as session:
        created = accounts.create_account(session, world.runtime.data, 'New after archive')
        assert created.uid == fresh and created.uid != old_uid


def test_an_empty_inbox_with_an_orphan_send_event_fails_instead_of_silently_clearing_the_notification(world):
    assert send(world.host, world.guest).status_code == 200
    with world.runtime.database.transaction() as session:
        session.delete(session.query(m.LocalFriendRequest).one())
    before = rows(world.runtime)
    response = post(world.guest, '/account/syncStatus', {'modules': 2})
    assert response.status_code == 503
    assert rows(world.runtime) == before


def test_corrupt_json_on_a_live_relation_returns_an_explicit_domain_failure_without_writes(world):
    pair(world.host, world.guest, 'valid')
    with world.runtime.database.transaction() as session:
        change = session.query(m.FriendSocialChange).filter_by(uid=world.host.uid, kind='ACCEPT').one()
        body = copy.deepcopy(change.definition)
        body['participants'] = [{'invalid': 'unhashable JSON'}]
        change.definition = body
    before = rows(world.runtime)
    response = post(world.host, '/social/getSortListInfo', {'type': 1, 'sortKeyList': [], 'param': {}})
    assert response.status_code == 503
    assert rows(world.runtime) == before


def test_unrecorded_star_flag_with_a_matching_forged_event_is_still_rejected_by_replay(world):
    pair(world.host, world.guest, 'valid')
    assert post(world.host, '/social/setStarFriendList', {'idList': [world.guest.uid]}, 'star').status_code == 200
    with world.runtime.database.transaction() as session:
        change = session.query(m.FriendSocialChange).filter_by(uid=world.host.uid, kind='STARS').one()
        body = copy.deepcopy(change.definition)
        body['patches'][0]['before']['profile']['aliasName'] = 'Never saved'
        change.definition = body
        session.get(m.DomainEvent, change.event_id).payload = facts.change_payload(change)
    before = rows(world.runtime)
    with pytest.raises(ValueError):
        relations.preflight(world.runtime.data, world.runtime.database.path)
    assert rows(world.runtime) == before


def test_a_live_corrupt_star_hint_fact_rejects_full_sync_instead_of_returning_a_server_error(world):
    pair(world.host, world.guest, 'valid')
    assert post(world.host, '/social/setStarFriendList', {'idList': []}, 'ack').status_code == 200
    with world.runtime.database.transaction() as session:
        change = session.query(m.FriendSocialChange).filter_by(uid=world.host.uid, kind='STARS').one()
        change.definition = {'patches': [{'after': None}]}
    before = rows(world.runtime)
    response = post(world.host, '/account/syncStatus', {'modules': 2})
    assert response.status_code == 503
    assert rows(world.runtime) == before
