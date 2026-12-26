"""Gift source persistence, additive upgrade, archival facts and refusal safety."""
import copy
import shutil
import sqlite3
import uuid

import pytest
from natural_building_fixture import command
from test_building_clue_gifts import credit, send_clue, setup, state
from test_friend_clue_projection import gift, own
from test_friend_relations import full, post
from test_friend_relations import world as friend_world
from test_social_shop import rows

from terralocal.server.domain import building_clue_gifts as gifts
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.persistence import models as m
from terralocal.server.persistence.migrations import FRIEND_LIFECYCLE_REVISION, REVISION
from terralocal.server.services.runtime import Runtime

world = friend_world


def paid_delivery(world):
    setup(world)
    item = own(world, world.host, 'persistent-source')
    assert send_clue(world.host, world.guest, item.id, 'send').status_code == 200
    ident = state(world.guest).stock.waiting[0].id
    assert post(world.guest, '/building/receiveClueToStock', {'clues': [ident]}, 'receive').status_code == 200


def test_both_full_users_and_gift_receipts_survive_cold_and_a_new_local_sql_copy(world, tmp_path):
    paid_delivery(world)
    expected = full(world.host), full(world.guest)
    frozen = rows(world.runtime)
    runtime, accepted = world.runtime, world.runtime._natural_reference
    runtime.database.close()
    cold = Runtime(runtime.settings, accepted_snapshot=accepted)
    try:
        assert (cold.sync(world.host.token)['user'], cold.sync(world.guest.token)['user']) == expected
        assert rows(cold) == frozen
        target = tmp_path / 'local-gift-copy'
        target.mkdir()
        shutil.copytree(cold.data.directory, target / 'cache' / cold.settings.gamedata_hash)
        cold.database.backup(target / cold.database.path.name)
        local_data = AcceptedDataSnapshot(target / 'cache' / cold.settings.gamedata_hash,
            accepted.reference, expected_hash=cold.settings.gamedata_hash)
        local = Runtime(cold.settings.model_copy(update={'data_dir': target}), accepted_snapshot=local_data)
        try:
            assert rows(local) == frozen
            assert (local.sync(world.host.token)['user'], local.sync(world.guest.token)['user']) == expected
            assert command(local, meeting.history, world.host.id).stock.own == ()
        finally:
            local.database.close()
    finally:
        cold.database.close()


@pytest.mark.parametrize('damage', ['catalog', 'claim-cut', 'board-cut', 'friend-cut', 'delivery-event',
    'original-definition', 'credit-amount', 'credit-link', 'orphan-reward', 'orphan-event', 'missing-table', 'wrong-stamp'])
def test_invalid_gift_save_is_rejected_before_any_startup_write(world, damage):
    paid_delivery(world)
    runtime = world.runtime
    with runtime.database.transaction() as session:
        transfer = session.query(m.BuildingClueTransfer).one()
        reward = session.query(m.BuildingClueReceiveReward).one()
        if damage == 'catalog':
            value = copy.deepcopy(transfer.definition)
            value['catalog_hash'] = 'unverified-source'
            transfer.definition = value
        elif damage == 'claim-cut':
            transfer.claim_cut += 1
        elif damage == 'board-cut':
            transfer.board_cut += 1
        elif damage == 'friend-cut':
            value = copy.deepcopy(transfer.definition)
            value['friend_cuts'][world.host.uid] = []
            transfer.definition = value
        elif damage == 'delivery-event':
            session.get(m.DomainEvent, transfer.delivery_event_id).payload = {'value': 0}
        elif damage == 'original-definition':
            value = copy.deepcopy(transfer.definition)
            value['original']['record_id'] = 'AUTH_B1'
            transfer.definition = value
        elif damage == 'credit-amount':
            reward.amount += 1
        elif damage == 'credit-link':
            value = copy.deepcopy(reward.definition)
            value['claim_event_id'] = str(uuid.uuid4())
            reward.definition = value
        elif damage == 'orphan-reward':
            session.delete(reward)
        elif damage == 'orphan-event':
            session.add(m.DomainEvent(id=str(uuid.uuid4()), account_id=world.guest.id,
                event_type=gifts.REWARDED, occurred_at=reward.claimed_at, payload={'value': 1}))
    runtime.database.close()
    with sqlite3.connect(runtime.database.path) as db:
        if damage == 'missing-table':
            db.execute('DROP TABLE building_clue_receive_rewards')
        elif damage == 'wrong-stamp':
            db.execute('UPDATE alembic_version SET version_num=?', (FRIEND_LIFECYCLE_REVISION,))
    frozen = rows(runtime)
    with pytest.raises(ValueError):
        Runtime(runtime.settings, accepted_snapshot=runtime._natural_reference)
    assert rows(runtime) == frozen


def make_0082(world):
    runtime = world.runtime
    runtime.database.close()
    with sqlite3.connect(runtime.database.path) as db:
        for entity in reversed(gifts.ENTITIES):
            db.execute('DROP TABLE ' + entity.__tablename__)
        db.execute('DELETE FROM domain_events WHERE event_type IN (?,?,?)', tuple(gifts.EVENTS))
        db.execute('UPDATE alembic_version SET version_num=?', (FRIEND_LIFECYCLE_REVISION,))
    return rows(runtime)


def test_0082_upgrade_adds_three_empty_tables_and_preserves_old_rows(world):
    frozen = make_0082(world)
    cold = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        after = rows(cold)
        assert set(after) - set(frozen) == {entity.__tablename__ for entity in gifts.ENTITIES}
        assert all(after[name] == value for name, value in frozen.items() if name != 'alembic_version')
        assert after['alembic_version'] == [(REVISION,)]
    finally:
        cold.database.close()


def test_failed_third_gift_ddl_rolls_back_new_tables_and_old_stamp(world, monkeypatch):
    frozen = make_0082(world)

    def fail(*args, **kwargs):
        raise RuntimeError('Injected third gift DDL failure')

    monkeypatch.setattr(m.BuildingClueReceiveReward.__table__, 'create', fail)
    with pytest.raises(RuntimeError, match='Injected third gift DDL failure'):
        Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    assert rows(world.runtime) == frozen


def test_old_received_claims_seed_today_rank_but_never_receive_retroactive_credit(world):
    setup(world)
    old = gift(world, world.guest, world.host, 'old-received')
    pending = gift(world, world.guest, world.host, 'old-pending')
    assert post(world.guest, '/building/receiveClueToStock', {'clues': [old.id]}, 'old-claim').status_code == 200
    command(world.runtime, lambda ctx: ctx.change_item('SOCIAL_PT', -ctx.balance('SOCIAL_PT')), world.guest.id)
    frozen = make_0082(world)
    cold = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        before = rows(cold)
        assert all(before[name] == value for name, value in frozen.items() if name != 'alembic_version')
        assert command(cold, lambda ctx: ctx.balance('SOCIAL_PT'), world.guest.id) == 0
        command(cold, lambda ctx: meeting.claim_gifts(ctx, [pending.id]), world.guest.id)
        current = command(cold, meeting.history, world.guest.id)
        assert current.gifts.baseline.claim_cut == 1
        assert len(current.gifts.rewards) == 1 and current.gifts.rewards[0].rank == 2
        assert current.gifts.rewards[0].amount == 3
        assert command(cold, lambda ctx: ctx.balance('SOCIAL_PT'), world.guest.id) == 3
    finally:
        cold.database.close()


@pytest.mark.parametrize('deleted', ['sender', 'recipient'])
def test_account_deletion_keeps_independent_transfer_credit_facts_and_live_peer_valid(world, deleted):
    paid_delivery(world)
    victim = world.host if deleted == 'sender' else world.guest
    survivor = world.guest if deleted == 'sender' else world.host
    permanent = {'building_visits', 'friend_social_changes', 'local_friend_requests',
        *(entity.__tablename__ for entity in gifts.ENTITIES)}
    with world.runtime.database.transaction() as session:
        for table in reversed(m.Base.metadata.sorted_tables):
            if table.name not in permanent and 'account_id' in table.c:
                session.execute(table.delete().where(table.c.account_id == victim.id))
        session.delete(session.get(m.Account, victim.id))
    expected, frozen_credit = full(survivor), credit(survivor)
    frozen = rows(world.runtime)
    world.runtime.database.close()
    cold = Runtime(world.runtime.settings, accepted_snapshot=world.runtime._natural_reference)
    try:
        assert cold.sync(survivor.token)['user'] == expected and rows(cold) == frozen
        assert command(cold, lambda ctx: ctx.balance('SOCIAL_PT'), survivor.id) == frozen_credit
        with cold.database.transaction(write=False) as session:
            transfer = session.query(m.BuildingClueTransfer).one()
            assert transfer.sender_uid == world.host.uid and transfer.recipient_uid == world.guest.uid
            assert (transfer.sender_id is None) == (deleted == 'sender')
            assert (transfer.recipient_id is None) == (deleted == 'recipient')
            assert session.query(m.BuildingClueReceiveBaseline).count() == session.query(m.BuildingClueReceiveReward).count() == 1
    finally:
        cold.database.close()
