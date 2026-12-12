"""Frozen notebook claim request: singular stageId containing an array."""

from fastapi import APIRouter, Request
from pydantic import Field

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain import mainline_cache, mainline_records


class RecordClaimRequest(Command):
    stageId: list[Identifier] = Field(min_length=1, max_length=128)


def router(runtime):
    api = APIRouter()

    @api.post("/quest/getMainlineRecordRewards")
    def claim(payload: RecordClaimRequest, request: Request):
        from terralocal.server.main import credentials

        token, uid = credentials(request)
        explicit = request.headers.get("idempotency-key")
        return runtime.mutate(token, uid, explicit or request.headers.get("seqnum", ""),
            "mainline-record-claim", payload.model_dump(),
            lambda ctx: mainline_records.claim(ctx, payload.stageId), account_scoped=bool(explicit))

    @api.post("/quest/getMainlineCache")
    def cache(payload: Command, request: Request):
        from terralocal.server.main import credentials

        token, uid = credentials(request)
        explicit = request.headers.get("idempotency-key")
        return runtime.mutate(token, uid, explicit or request.headers.get("seqnum", ""),
            "mainline-cache-claim", payload.model_dump(), mainline_cache.claim, account_scoped=bool(explicit))

    return api
