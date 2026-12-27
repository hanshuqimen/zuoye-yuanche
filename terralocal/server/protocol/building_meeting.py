"""REA-declared clue box, daily claim and received-stock requests."""
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import Field, StrictStr

from terralocal.server.api.schemas import Command
from terralocal.server.domain import building_clue_gifts as gifts
from terralocal.server.domain import building_clue_recycle as recycle
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain import building_meeting_board as board
from terralocal.server.domain import building_meeting_exchange as exchange
from terralocal.server.domain import building_meeting_shortcuts as shortcuts
from terralocal.server.domain import building_visits as visits
from terralocal.server.domain.context import Context
from terralocal.server.domain.sessions import authenticate_session


class ReceiveClues(Command):
    # Request-size protection, not an asserted game inventory capacity.
    clues: list[Annotated[StrictStr, Field(min_length=1, max_length=128)]] = Field(min_length=1, max_length=4096)


class PutClue(Command):
    clueId: StrictStr = Field(min_length=1, max_length=128)


class TakeClue(Command):
    type: StrictStr = Field(min_length=1, max_length=96)


class SendClue(Command):
    friendId: StrictStr = Field(min_length=1, max_length=32)
    clueId: StrictStr = Field(min_length=1, max_length=128)


class VisitBuilding(Command):
    friendId: StrictStr = Field(min_length=1, max_length=32)


def router(runtime):
    api = APIRouter()

    def mutate(request, operation, payload, action):
        from terralocal.server.main import credentials

        explicit = request.headers.get('idempotency-key')
        key = explicit or request.headers.get('seqnum', '')
        # Native sequence counters may restart on login. Explicit keys remain
        # account-scoped; a sequence number only identifies its own session.
        return runtime.mutate(*credentials(request), key, operation, payload.model_dump(), action,
            account_scoped=bool(explicit))

    @api.post('/building/getClueBox')
    def box(payload: Command, request: Request):
        from terralocal.server.main import credentials

        with runtime.maintenance, runtime.database.transaction(write=False) as session:
            account, _ = authenticate_session(session, *credentials(request))
            ctx = Context(session, runtime.require_data(), account.id)
            return {'box': meeting.box(ctx), 'playerDataDelta': {'modified': {}, 'deleted': {}}}

    @api.post('/building/getDailyClue')
    def daily(payload: Command, request: Request):
        return mutate(request, 'building-clue-daily', payload, lambda ctx: meeting.claim_self(ctx, 'daily'))

    @api.post('/building/receiveClueToStock')
    def receive(payload: ReceiveClues, request: Request):
        return mutate(request, 'building-clue-receive', payload, lambda ctx: meeting.claim_gifts(ctx, payload.clues))

    @api.post('/building/sendClue')
    def send(payload: SendClue, request: Request):
        return mutate(request, 'building-clue-send', payload, lambda ctx: gifts.send(ctx, payload.friendId, payload.clueId))

    @api.post('/building/deleteOwnClue')
    def recycle_own(payload: PutClue, request: Request):
        return mutate(request, 'building-clue-recycle-own', payload, lambda ctx: recycle.own(ctx, payload.clueId))

    @api.post('/building/sendClueAuto')
    def send_auto(payload: Command, request: Request):
        return mutate(request, 'building-clue-auto-send', payload, shortcuts.send_duplicates)

    @api.post('/building/putClueToTheBoardAuto')
    def equip_auto(payload: Command, request: Request):
        return mutate(request, 'building-clue-auto-equip', payload, shortcuts.equip)

    @api.post('/building/putClueToTheBoard')
    def put(payload: PutClue, request: Request):
        return mutate(request, 'building-clue-put', payload, lambda ctx: board.put(ctx, payload.clueId))

    @api.post('/building/takeClueFromBoard')
    def take(payload: TakeClue, request: Request):
        return mutate(request, 'building-clue-take', payload, lambda ctx: board.take(ctx, payload.type))

    @api.post('/building/startInfoShare')
    def start_exchange(payload: Command, request: Request):
        return mutate(request, 'building-exchange-start', payload, exchange.start)

    @api.post('/building/getInfoShareReward')
    def exchange_reward(payload: Command, request: Request):
        return mutate(request, 'building-exchange-reward', payload, exchange.claim)

    @api.post('/building/getInfoShareVisitorsNum')
    def exchange_visitors(payload: Command, request: Request):
        from terralocal.server.main import credentials

        with runtime.maintenance, runtime.database.transaction(write=False) as session:
            account, _ = authenticate_session(session, *credentials(request))
            ctx = Context(session, runtime.require_data(), account.id)
            return {'num': len(exchange.visitors(ctx))}

    @api.post('/building/visitBuilding')
    def visit(payload: VisitBuilding, request: Request):
        return mutate(request, 'building-visit', payload, lambda ctx: visits.visit(ctx, payload.friendId))

    @api.post('/building/getRecentVisitors')
    def recent_visitors(payload: Command, request: Request):
        from terralocal.server.main import credentials

        with runtime.maintenance, runtime.database.transaction(write=False) as session:
            account, _ = authenticate_session(session, *credentials(request))
            return {'visitors': visits.cards(Context(session, runtime.require_data(), account.id), recent=True)}

    return api
