"""Frozen partial chessPool deployment request, not whole-pool replacement."""

from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import Field

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain.autochess_pool import set_deploy
from terralocal.server.protocol.autochess_training import PREFIX, profile


class Deploy(Command):
    skillIndex: Annotated[int, Field(ge=0, le=100)]
    currentEquip: Annotated[str, Field(max_length=128)] | None


class SetDeployRequest(Command):
    actId: Identifier
    chessPool: dict[Identifier, Deploy]


def router(runtime):
    api = APIRouter()

    @api.post(PREFIX + "/setChessPoolDeploy")
    def deploy(payload: SetDeployRequest, request: Request):
        from terralocal.server.main import credentials

        profile(runtime)
        token, uid = credentials(request)
        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(token, uid, key, "native-autochess-pool-deploy", payload.model_dump(),
            lambda ctx: set_deploy(ctx, payload.actId, {ident: row.model_dump() for ident, row in payload.chessPool.items()}))

    return api
