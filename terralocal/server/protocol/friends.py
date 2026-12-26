"""Frozen clear friend DTOs and explicitly documented numeric compatibility."""

from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import AfterValidator, Field, StrictStr, field_validator

from terralocal.server.api.schemas import Command
from terralocal.server.domain import friend_cards, friend_relations
from terralocal.server.domain.context import Context
from terralocal.server.domain.sessions import authenticate_session


def native_uid(value):
    if value.strip() != value or '\x00' in value:
        raise ValueError('好友UID包含空白或空字符')
    return value


UID = Annotated[StrictStr, Field(min_length=1, max_length=32), AfterValidator(native_uid)]


class IDs(Command):
    idList: list[UID] = Field(max_length=1000)

    @field_validator('idList')
    @classmethod
    def unique(cls, value):
        if len(set(value)) != len(value):
            raise ValueError('重复的好友UID')
        return value


class SortList(Command):
    type: int = Field(ge=0, le=2**31 - 1)
    sortKeyList: list[Annotated[StrictStr, Field(min_length=1, max_length=32)]] = Field(max_length=8)
    param: dict[Annotated[StrictStr, Field(min_length=1, max_length=32)], Annotated[StrictStr, Field(max_length=128)]]


class FriendId(Command):
    friendId: UID


class SendFriend(FriendId):
    afterBattle: int = Field(default=0, ge=-(2**31), le=2**31 - 1)
    originType: int = Field(default=0, ge=-(2**31), le=2**31 - 1)
    battleOrigin: str | None = Field(default=None, max_length=128)

    @field_validator('battleOrigin')
    @classmethod
    def origin_text(cls, value):
        if value is not None and '\x00' in value:
            raise ValueError('好友申请来源包含空字符')
        return value


class ProcessFriend(FriendId):
    action: int = Field(ge=0, le=2**31 - 1)


class Alias(FriendId):
    alias: str = Field(max_length=64)


def router(runtime):
    api = APIRouter()

    def read(request, action, *, delta=True):
        from terralocal.server.main import credentials

        with runtime.maintenance, runtime.database.transaction(write=False) as session:
            account, _ = authenticate_session(session, *credentials(request))
            result = action(Context(session, runtime.require_data(), account.id))
            return {**result, **({'playerDataDelta': {'modified': {}, 'deleted': {}}} if delta else {})}

    def change(request, payload, operation, action):
        from terralocal.server.main import credentials

        explicit = request.headers.get('idempotency-key')
        return runtime.mutate(*credentials(request), explicit or request.headers.get('seqnum', ''), operation,
            payload.model_dump(), action, account_scoped=bool(explicit))

    @api.post('/social/getSortListInfo')
    def sort_list(payload: SortList, request: Request):
        return read(request, lambda ctx: friend_cards.sort_list(ctx, payload.type, payload.sortKeyList, payload.param))

    @api.post('/social/searchPlayer')
    def search(payload: IDs, request: Request):
        return read(request, lambda ctx: friend_cards.batch(ctx, payload.idList, 'search'), delta=False)

    @api.post('/social/getFriendList')
    def friends(payload: IDs, request: Request):
        return read(request, lambda ctx: friend_cards.batch(ctx, payload.idList, 'friends'))

    @api.post('/social/getFriendRequestList')
    def requests(payload: IDs, request: Request):
        return read(request, lambda ctx: friend_cards.batch(ctx, payload.idList, 'requests'))

    @api.post('/social/getFriendAndRequestSendList')
    def related(payload: Command, request: Request):
        return read(request, friend_cards.related, delta=False)

    @api.post('/social/sendFriendRequest')
    def send(payload: SendFriend, request: Request):
        origin = payload.model_dump(exclude={'friendId'})
        return change(request, payload, 'friend-request-send', lambda ctx: friend_relations.send(ctx, payload.friendId, origin))

    @api.post('/social/processFriendRequest')
    def process(payload: ProcessFriend, request: Request):
        return change(request, payload, 'friend-request-process', lambda ctx: friend_relations.process(ctx, payload.friendId, payload.action))

    @api.post('/social/deleteFriend')
    def remove(payload: FriendId, request: Request):
        return change(request, payload, 'friend-delete', lambda ctx: friend_relations.remove(ctx, payload.friendId))

    @api.post('/social/setFriendAlias')
    def alias(payload: Alias, request: Request):
        return change(request, payload, 'friend-alias', lambda ctx: friend_relations.alias(ctx, payload.friendId, payload.alias))

    @api.post('/social/setStarFriendList')
    def stars(payload: IDs, request: Request):
        return change(request, payload, 'friend-stars', lambda ctx: friend_relations.stars(ctx, payload.idList))

    @api.post('/building/getFriendSortListInfo')
    def building_friends(payload: Command, request: Request):
        return read(request, lambda ctx: friend_cards.sort_list(ctx, 1, [], {}))

    return api
