"""REA-declared clue box, daily claim and received-stock requests."""
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import Field, StrictStr

from terralocal.server.api.schemas import Command
from terralocal.server.domain import building_meeting as meeting
from terralocal.server.domain.context import Context
from terralocal.server.domain.sessions import authenticate_session


class ReceiveClues(Command):
    # Request-size protection, not an asserted game inventory capacity.
    clues: list[Annotated[StrictStr, Field(min_length=1, max_length=128)]] = Field(min_length=1, max_length=4096)


def router(runtime):
    api = APIRouter()

    def mutate(request, operation, payload, action):
        from terralocal.server.main import credentials

        key = request.headers.get('idempotency-key') or request.headers.get('seqnum', '')
        return runtime.mutate(*credentials(request), key, operation, payload.model_dump(), action, account_scoped=True)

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

    return api
