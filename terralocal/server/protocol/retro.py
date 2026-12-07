"""Frozen /retro/unlockRetroBlock request with the owned wallet transaction."""

from fastapi import APIRouter, Request
from pydantic import Field

from terralocal.server.api.schemas import Command
from terralocal.server.domain import retro


class UnlockRequest(Command):
    # Exact opaque IDs include apostrophes in the matched table.
    retroId: str = Field(min_length=1, max_length=256)


def router(runtime):
    api = APIRouter()

    @api.post("/retro/unlockRetroBlock")
    def unlock(payload: UnlockRequest, request: Request):
        from terralocal.server.main import credentials

        token, uid = credentials(request)
        explicit = request.headers.get("idempotency-key")
        return runtime.mutate(token, uid, explicit or request.headers.get("seqnum", ""),
                              "retro-unlock", payload.model_dump(),
                              lambda ctx: retro.unlock(ctx, payload.retroId), account_scoped=bool(explicit))

    return api
