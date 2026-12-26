"""Transactional shortcuts over real claimed stock and saved friend deliveries.

Published priority rules do not specify ties. Ties use saved timestamps/IDs and
friend UID order; these deterministic choices are a local compatibility policy.
"""
from collections import Counter, defaultdict

from sqlalchemy import select

from terralocal.server.domain import building_clue_gifts as gifts
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain import building_meeting_board as board
from terralocal.server.domain import friend_relations as friends
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m

POLICY = 'earliest-expiry-equip-unboarded-duplicates-daily-type-delivery-v1'
TIE_POLICY = 'created-time-instance-id-and-per-request-peer-use-count-then-uid'


def equip(ctx):
    rules, _, room = meeting._room(ctx)
    current = meeting.history(ctx)
    if current is None:
        return {'count': 0}
    if ctx.now < current.at:
        raise DomainError('BUILDING_MEETING_CLOCK_REWOUND', '快捷上板时间早于已保存线索来源', 409)
    occupied = board.visible(current.board.values, current.board.entries, ctx.now)
    candidates = defaultdict(list)
    for item in (*current.stock.own, *current.stock.received):
        if item.type not in occupied and meeting._visible(item, ctx.now):
            candidates[item.type].append(item)
    selected = []
    for kind in sorted(candidates, key=lambda value: rules.types[value]):
        # Self-owned clues have no expiry; finite received deadlines go first.
        selected.append(min(candidates[kind], key=lambda item: (
            item.expires_at is None, item.expires_at or 0, item.created_at, item.id)))
    for item in selected:
        board._append(ctx, room, current, 'PUT', item)
        current = meeting.history(ctx)
    return {'count': len(selected)}


def send_duplicates(ctx):
    rules, _, _ = meeting._room(ctx)
    current = meeting.history(ctx)
    if current is None:
        return {'count': 0, 'soptAdd': 0}
    if ctx.now < current.at:
        raise DomainError('BUILDING_MEETING_CLOCK_REWOUND', '快捷传递时间早于已保存线索来源', 409)
    friends.validate(ctx)
    on_board = set(board.visible(current.board.values, current.board.entries, ctx.now).values())
    groups = defaultdict(list)
    for item in current.stock.own:
        if item.id not in on_board and meeting._visible(item, ctx.now):
            groups[item.type].append(item)
    duplicates = []
    for kind in sorted(groups, key=lambda value: rules.types[value]):
        values = sorted(groups[kind], key=lambda item: (item.created_at, item.id))
        duplicates.extend(values[1:])
    if not duplicates:
        return {'count': 0, 'soptAdd': 0}
    peers = []
    actor_uid = friends._uid(ctx)
    for relation in sorted(ctx.rows(m.Friend), key=lambda row: row.friend_uid):
        if relation.synthetic:
            continue
        owner = ctx.session.scalar(select(m.Account).where(m.Account.uid == relation.friend_uid))
        if owner is None:
            continue  # A deleted peer is not a deliverable recipient.
        reciprocal = ctx.session.get(m.Friend, (owner.id, actor_uid))
        if reciprocal is None or reciprocal.synthetic:
            continue
        other = Context(ctx.session, ctx.data, owner.id)
        other.now = ctx.now
        try:
            _, _, room = meeting._room(other)
        except DomainError as error:
            if error.code == 'BUILDING_MEETING_ROOM_REQUIRED':
                continue
            raise
        saved = meeting.history(other)
        if ctx.now < max(room.completed_at, saved.at if saved else 0):
            raise DomainError('BUILDING_MEETING_CLOCK_REWOUND', '好友线索来源已有更晚时间', 409)
        peers.append({'uid': owner.uid, 'held': meeting.held_types(saved, ctx.now),
            'sent': gifts.sent_types(current, owner.uid, ctx.now)})
    used, count = Counter(), 0
    for item in duplicates:
        eligible = [peer for peer in peers if item.type not in peer['held'] and item.type not in peer['sent']]
        if not eligible:
            continue
        target = min(eligible, key=lambda peer: (used[peer['uid']], peer['uid']))
        gifts.send(ctx, target['uid'], item.id)
        target['sent'].add(item.type)
        used[target['uid']] += 1
        count += 1
    return {'count': count, 'soptAdd': count * rules.constants['transferBonus']}
