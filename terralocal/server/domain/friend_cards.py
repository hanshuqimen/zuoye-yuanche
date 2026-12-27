"""Whitelisted local cards and batched friend discovery.

Optional name-card presentation fields remain explicitly incomplete. Meeting
board/type flags come from real clue facts, never character faction names.
"""

import copy
from collections import Counter

from sqlalchemy import select

from terralocal.server.domain import friend_assists, friend_facts
from terralocal.server.domain import friend_relations as relations
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError, NotImplementedFeature
from terralocal.server.persistence import models as m

SORT_KEYS = frozenset({'level', 'infoShare', 'lastOnlineTime', 'activity'})
BOARD_FLAG_POLICY = 'visible-unconsumed-claimed-clue-types-v2'
GIFT_FLAG_POLICY = 'saved-cn-day-transfer-types-with-visible-prepared-fallback-v2'
GIFT_COUNT_POLICY = 'visible-waiting-and-unconsumed-received-count-v1-native-window-unverified'


def _self(ctx):
    return ctx.session.get(m.Account, ctx.account_id).uid


def _owners(ctx):
    return {row.uid: row for row in ctx.session.scalars(select(m.Account))}


def _friends(ctx):
    result = {}
    for row in ctx.rows(m.Friend):
        friend_facts.uid(row.friend_uid)
        friend_facts.relation({'synthetic': row.synthetic, 'profile': row.profile})
        result[row.friend_uid] = row
    return result


def _meeting(ctx):
    from terralocal.server.domain import building_meeting as meeting

    exists = any(ctx.session.scalar(select(entity.account_id).where(entity.account_id == ctx.account_id).limit(1))
        for entity in (m.BuildingClueGrant, m.BuildingClueClaim, m.BuildingClueBoardChange,
            m.BuildingMeetingExchange, m.BuildingClueRecycle))
    return meeting.history(ctx) if exists else None


def _visits(ctx, other_uid):
    from terralocal.server.domain import building_visits as visits

    values = visits.history(ctx)
    return [row for row in values if row['source']['host']['uid'] == other_uid]


def sort_card(viewer, owner):
    current = _meeting(owner)
    latest = current.exchange.records[-1] if current is not None and current.exchange.records else None
    paid = latest is not None and latest.id in current.exchange.rewards
    outbound = _visits(viewer, _self(owner))
    at = max([viewer.now, *(value['visited_at'] for value in outbound)])
    return {'uid': _self(owner), 'level': owner.profile.level,
        'infoShare': latest.ends_at if latest is not None and not paid else 0,
        'infoShareVisited': int(latest is not None and any(row['rewarded_exchange_id'] == latest.id for row in outbound)),
        'recentVisited': any(0 <= at - row['visited_at'] < 86400 for row in outbound),
        'lastOnlineTime': owner.profile.last_online_at, 'activity': {}}


def _collection(owner):
    operators = owner.rows(m.Operator)
    teams = Counter()
    for row in operators:
        definition = owner.data.character(row.char_id)
        for key in {definition.get('nationId'), definition.get('groupId'), definition.get('teamId')} - {None, ''}:
            teams[key] += 1
    return operators, dict(sorted(teams.items()))


def _clue_flags(current, at):
    if current is None:
        return []
    from terralocal.server.domain.building_meeting import held_types

    kinds = held_types(current, at)
    return sorted(kinds, key=lambda kind: current.stock.rules.types[kind])


def _gifts_from(current, sender_uid, at):
    if current is None:
        return []
    observed = max(at, current.at)
    return [item for item in (*current.stock.waiting, *current.stock.received)
        if str(item.uid) == sender_uid and item.created_at <= observed
        and (item.expires_at is None or observed < item.expires_at)]


def card(viewer, owner, *, detailed=True):
    from terralocal.server.domain.activity_cosmetics import namecard_snapshot
    from terralocal.server.domain.building_visits import public
    from terralocal.server.domain.progress import main_stage_progress

    result = public(owner)
    values = sort_card(viewer, owner)
    result.update(serverName='TerraLocal', lastOnlineTime=values['lastOnlineTime'],
        recentVisited=values['recentVisited'], infoShare=values['infoShare'], infoShareVisited=values['infoShareVisited'])
    shared = friend_assists.snapshot(owner)
    slots = owner.rows(m.SupportUnit)
    units = [None] * len(shared['assistCharList']) if shared is not None else []
    for slot in slots:
        units[slot.slot] = friend_assists.shared(owner, slot)
    own_meeting, other_meeting = _meeting(viewer), _meeting(owner)
    result.update(assistCharList=units, board=_clue_flags(other_meeting, viewer.now))
    style = namecard_snapshot(owner).get('nameCardStyle')
    result['skin'] = copy.deepcopy(style['skin']) if style is not None else None
    owner_uid, viewer_uid = _self(owner), _self(viewer)
    # Source-backed deliveries and explicitly prepared QA gifts remain distinct
    # in their own records; neither invents natural daily/search production.
    sent_to_viewer = _gifts_from(own_meeting, owner_uid, viewer.now)
    sent_to_owner = _gifts_from(other_meeting, viewer_uid, viewer.now)
    from terralocal.server.domain.building_clue_gifts import sent_types

    delivered = {row.gift_clue_id for row in other_meeting.gifts.incoming} if other_meeting else set()
    kinds = sent_types(own_meeting, owner_uid, viewer.now)
    kinds.update(item.type for item in sent_to_owner if item.id not in delivered)
    result.update(clueSendToMe=len(sent_to_viewer), clueReceiveFromMe=sorted(kinds,
        key=lambda kind: other_meeting.stock.rules.types[kind]) if other_meeting else [])
    if detailed:
        operators, teams = _collection(owner)
        progress = {row.stage_id: row for row in owner.rows(m.StageProgress)}
        if owner.profile.flags.get('medals'):
            raise NotImplementedFeature('已有蚀刻章的好友名片投影')
        result.update(registerTs=owner.profile.registered_at, birthday=None,
            mainStageProgress=main_stage_progress(owner, progress), charCnt=len(operators),
            skinCnt=len(owner.rows(m.OwnedSkin)), furnCnt=len(owner.rows(m.OwnedFurniture)),
            resume=owner.profile.resume, team={}, teamV2=teams,
            medalBoard={'type': 'EMPTY', 'custom': None, 'template': None},
            nameCardStyle=copy.deepcopy(style), equipStatus=None, magazineBoard=[])
    return result


def sort_list(ctx, service_type, sort_keys, parameters):
    friend_facts.configured(ctx.data)
    relations.validate(ctx)
    if set(sort_keys) - SORT_KEYS:
        raise NotImplementedFeature('此好友排序字段')
    owners, friends = _owners(ctx), _friends(ctx)
    if service_type == 0:
        if set(parameters) - {'nickName', 'nickNumber'} or not parameters.get('nickName', '').strip():
            raise DomainError('FRIEND_SEARCH_INVALID', '搜索需要昵称或本地UID')
        query = parameters['nickName'].strip()
        number = parameters.get('nickNumber', '')
        if '#' in query:
            query, number = query.rsplit('#', 1)
        candidates = []
        for value in owners.values():
            if value.id == ctx.account_id:
                continue
            person = Context(ctx.session, ctx.data, value.id)
            if (not number or number == '0001') and (query == value.uid or query.casefold() in person.profile.nickname.casefold()):
                candidates.append(value.uid)
        if len(candidates) > 1000:
            raise DomainError('FRIEND_SEARCH_TOO_BROAD', '搜索命中过多本地玩家，请使用更具体的昵称或UID', 409)
    elif service_type == 1:
        candidates = [value for value in friends if value in owners]
    elif service_type == 2:
        candidates = [row.sender_uid for row in relations.pending(ctx)]
    else:
        raise NotImplementedFeature('此好友列表类型')
    result = [sort_card(ctx, Context(ctx.session, ctx.data, owners[value].id)) for value in sorted(candidates)]
    stars = [value for value in candidates if value in friends and friends[value].profile.get('isStarFriend', False)] if service_type == 1 else []
    return {'result': result, 'starFriendList': sorted(stars)}


def batch(ctx, id_list, kind):
    friend_facts.configured(ctx.data)
    relations.validate(ctx)
    owners, friends = _owners(ctx), _friends(ctx)
    pending_in = {row.sender_uid for row in relations.pending(ctx)}
    pending_out = {row.recipient_uid for row in relations.pending(ctx, outgoing=True)}
    if kind == 'friends' and not set(id_list) <= set(friends):
        raise DomainError('FRIEND_LIST_SCOPE', '好友详情请求包含非好友', 403)
    if kind == 'requests' and not set(id_list) <= pending_in:
        raise DomainError('FRIEND_REQUEST_SCOPE', '只能查看发给自己的待处理申请', 403)
    selected = [value for value in id_list if value in owners and value != _self(ctx)]
    if any(value in friends and friends[value].synthetic for value in selected):
        raise NotImplementedFeature('虚拟好友名片')
    cards = [card(ctx, Context(ctx.session, ctx.data, owners[value].id), detailed=kind != 'requests') for value in selected]
    if kind == 'search':
        return {'players': cards, 'friendStatusList': [2 if value in friends else 1 if value in pending_out else 0 for value in selected],
            'resultIdList': selected}
    if kind == 'friends':
        return {'friends': cards, 'friendAlias': [friends[value].profile.get('aliasName', '') for value in selected], 'resultIdList': selected}
    return {'requestList': cards, 'resultIdList': selected}


def related(ctx):
    friend_facts.configured(ctx.data)
    relations.validate(ctx)
    owners = _owners(ctx)
    return {'friendsList': [{'uid': key, 'friendAlias': row.profile.get('aliasName', '')}
        for key, row in sorted(_friends(ctx).items()) if key in owners],
        'requestSendIdList': [row.recipient_uid for row in relations.pending(ctx, outgoing=True)]}
