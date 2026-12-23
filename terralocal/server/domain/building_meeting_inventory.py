"""Source-bound, unplaced clue instances and atomic pure stock transitions.

This core neither chooses clues nor grants eligibility or credit. Callers must
persist unique source/claim receipts in their account transaction before using
it in a player route. Board use, deletion and production are separate work.
"""
from dataclasses import InitVar, dataclass, field, replace

from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.building_meeting import MeetingRules

SCHEMA = 'building-meeting-unplaced-stock-v1'
ORIGINS = frozenset({'DAILY', 'SEARCH', 'GIFT'})


def _int(value, low=0, high=2**63 - 1):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('线索来源整数类型或范围不匹配')
    return value


def _text(value, limit=128, *, empty=False):
    if type(value) is not str or not (0 if empty else 1) <= len(value) <= limit or '\x00' in value:
        raise ValueError('线索来源需要明确的有界字符串')
    return value


@dataclass(frozen=True)
class ClueCharacter:
    char_id: str
    level: int
    evolve_phase: int

    def __post_init__(self):
        _text(self.char_id, 96)
        _int(self.level, 1, 2**31 - 1)
        _int(self.evolve_phase, 0, 2**31 - 1)

    def wire(self):
        return {'charId': self.char_id, 'level': self.level, 'evolvePhase': self.evolve_phase}


@dataclass(frozen=True)
class Clue:
    rules: InitVar[MeetingRules]
    source_identity: str
    id: str
    record_id: str
    origin: str
    source_ref: str
    uid: int
    nick_num: str
    name: str
    chars: tuple[ClueCharacter, ...]
    created_at: int
    expires_at: int | None = None
    data_hash: str = field(init=False)
    catalog_hash: str = field(init=False)
    type: str = field(init=False)
    number: int = field(init=False)

    def __post_init__(self, rules):
        if type(rules) is not MeetingRules or type(self.origin) is not str or self.origin not in ORIGINS:
            raise ValueError('线索来源或目录未声明')
        _text(self.source_identity)
        _text(self.id)
        _text(self.source_ref)
        _int(self.uid, 0, 2**31 - 1)  # REA declares int, not the profile's string UID representation.
        _text(self.nick_num, 64, empty=True)
        _text(self.name, 256, empty=True)
        _int(self.created_at)
        if (type(self.chars) not in (list, tuple)
                or len(self.chars) > max(phase.staff for phase in rules.phases)
                or any(type(row) is not ClueCharacter for row in self.chars)
                or len({row.char_id for row in self.chars}) != len(self.chars)):
            raise ValueError('线索生产者快照不是明确的不重复人员列表')
        if self.origin == 'GIFT':
            _int(self.expires_at)
            if self.expires_at <= self.created_at:
                raise ValueError('赠送线索需要来源明确提供的有效期限')
        elif self.expires_at is not None:
            raise ValueError('自有线索不能套用赠送线索期限')
        definition = rules.clue(self.record_id)
        for key, value in {'chars': tuple(self.chars), 'data_hash': rules.data_hash,
                'catalog_hash': rules.hash, 'type': definition.type, 'number': definition.number}.items():
            object.__setattr__(self, key, value)

    def wire(self, *, in_use=False):
        if type(in_use) is not bool:
            raise ValueError('线索占用投影需要明确的布尔状态')
        # A validated board history supplies use state; the stock never loses the instance.
        return {'id': self.id, 'type': self.type, 'number': self.number, 'uid': self.uid,
            'nickNum': self.nick_num, 'name': self.name, 'chars': [row.wire() for row in self.chars],
            'inUse': int(in_use), 'ts': self.created_at}

    def definition(self):
        return {key: getattr(self, key) for key in ('data_hash', 'catalog_hash', 'source_identity',
            'id', 'record_id', 'origin', 'source_ref', 'uid', 'nick_num', 'name', 'created_at', 'expires_at')} | {
                'chars': [row.wire() for row in self.chars]}

    @classmethod
    def restore(cls, rules, source_identity, value):
        keys = {'data_hash', 'catalog_hash', 'source_identity', 'id', 'record_id', 'origin', 'source_ref',
                'uid', 'nick_num', 'name', 'chars', 'created_at', 'expires_at'}
        if (type(value) is not dict or set(value) != keys or value['data_hash'] != rules.data_hash
                or value['catalog_hash'] != rules.hash or value['source_identity'] != source_identity
                or type(value['chars']) is not list):
            raise ValueError('线索保存缺少匹配的版本或来源绑定')
        characters = []
        for row in value['chars']:
            if type(row) is not dict or set(row) != {'charId', 'level', 'evolvePhase'}:
                raise ValueError('线索生产者保存字段不匹配')
            characters.append(ClueCharacter(row['charId'], row['level'], row['evolvePhase']))
        try:
            return cls(rules, source_identity, value['id'], value['record_id'], value['origin'], value['source_ref'],
                value['uid'], value['nick_num'], value['name'], tuple(characters), value['created_at'], value['expires_at'])
        except DomainError as error:
            raise ValueError('线索记录没有匹配的来源定义') from error


@dataclass(frozen=True)
class Stock:
    rules: MeetingRules
    source_identity: str
    own: tuple[Clue, ...] = ()
    received: tuple[Clue, ...] = ()
    waiting: tuple[Clue, ...] = ()
    daily: Clue | None = None
    search: Clue | None = None

    def __post_init__(self):
        if type(self.rules) is not MeetingRules:
            raise ValueError('线索库存需要匹配目录')
        _text(self.source_identity)
        groups = [(self.own, {'DAILY', 'SEARCH'}), (self.received, {'GIFT'}), (self.waiting, {'GIFT'}),
            (() if self.daily is None else (self.daily,), {'DAILY'}),
            (() if self.search is None else (self.search,), {'SEARCH'})]
        identifiers, sources = set(), set()
        for group, origins in groups:
            if type(group) is not tuple:
                raise ValueError('线索库存需要不可变列表')
            for clue in group:
                if (type(clue) is not Clue or clue.data_hash != self.rules.data_hash
                        or clue.catalog_hash != self.rules.hash or clue.source_identity != self.source_identity
                        or clue.origin not in origins or clue.id in identifiers
                        or (clue.origin, clue.source_ref) in sources):
                    raise ValueError('线索库存有跨来源、混库或重复实例/领取来源')
                identifiers.add(clue.id)
                sources.add((clue.origin, clue.source_ref))
        if len(self.own) > self.rules.inventory_limit:
            raise ValueError('自有线索库存超过匹配目录容量')

    def definition(self):
        return {'schema': SCHEMA, 'data_hash': self.rules.data_hash, 'catalog_hash': self.rules.hash,
            'source_identity': self.source_identity,
            **{key: [clue.definition() for clue in getattr(self, key)] for key in ('own', 'received', 'waiting')},
            **{key: None if getattr(self, key) is None else getattr(self, key).definition() for key in ('daily', 'search')}}

    @classmethod
    def restore(cls, rules, source_identity, value):
        if (type(value) is not dict or set(value) != {'schema', 'data_hash', 'catalog_hash', 'source_identity',
                'own', 'received', 'waiting', 'daily', 'search'} or value['schema'] != SCHEMA
                or value['data_hash'] != rules.data_hash or value['catalog_hash'] != rules.hash
                or value['source_identity'] != source_identity
                or any(type(value[key]) is not list for key in ('own', 'received', 'waiting'))):
            raise ValueError('线索库存保存结构或版本绑定不匹配')
        groups = {key: tuple(Clue.restore(rules, source_identity, row) for row in value[key])
                  for key in ('own', 'received', 'waiting')}
        pending = {key: None if value[key] is None else Clue.restore(rules, source_identity, value[key])
                   for key in ('daily', 'search')}
        return cls(rules, source_identity, **groups, **pending)

    def offer(self, clue):
        if type(clue) is not Clue:
            raise ValueError('待领取内容需要明确线索实例')
        if clue.origin == 'GIFT':
            return replace(self, waiting=(*self.waiting, clue))
        target = 'daily' if clue.origin == 'DAILY' else 'search'
        if getattr(self, target) is not None:
            raise DomainError('BUILDING_MEETING_PENDING_CLUE', '已有待领取线索不能被新来源覆盖', 409)
        return replace(self, **{target: clue})

    @staticmethod
    def _available(clue, at):
        _int(at)
        if clue.created_at > at:
            raise DomainError('BUILDING_MEETING_CLUE_NOT_READY', '线索来源时间尚未到达', 409)
        if clue.expires_at is not None and at >= clue.expires_at:
            raise DomainError('BUILDING_MEETING_CLUE_EXPIRED', '赠送线索已经过期', 409)

    def _claim_self(self, target, at):
        _int(at)
        clue = getattr(self, target)
        if clue is None:
            raise DomainError('BUILDING_MEETING_CLUE_NOT_READY', '没有对应来源的待领取线索', 409)
        self._available(clue, at)
        if len(self.own) >= self.rules.inventory_limit:
            raise DomainError('BUILDING_MEETING_STOCK_FULL', '自有线索库存已满，待领内容保持', 409)
        return replace(self, own=(*self.own, clue), **{target: None})

    def claim_daily(self, at):
        return self._claim_self('daily', at)

    def claim_search(self, at):
        return self._claim_self('search', at)

    def claim_gifts(self, identifiers, at):
        _int(at)
        if (type(identifiers) is not list or not identifiers
                or any(type(ident) is not str or not ident for ident in identifiers)
                or len(set(identifiers)) != len(identifiers)):
            raise DomainError('BUILDING_MEETING_INVALID_CLUES', '接收线索需要明确的不重复实例列表', 400)
        waiting = {clue.id: clue for clue in self.waiting}
        if any(ident not in waiting for ident in identifiers):
            raise DomainError('BUILDING_MEETING_CLUE_NOT_WAITING', '所选线索不在当前待领取箱中', 409)
        selected = set(identifiers)
        for ident in selected:
            self._available(waiting[ident], at)
        # Preserve source order, and change neither pool if any selected source fails.
        return replace(self, received=(*self.received, *(clue for clue in self.waiting if clue.id in selected)),
            waiting=tuple(clue for clue in self.waiting if clue.id not in selected))
