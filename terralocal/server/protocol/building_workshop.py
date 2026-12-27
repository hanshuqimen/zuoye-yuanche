"""REA-declared material synthesis DTO; furniture decomposition is independent."""

from fastapi import APIRouter, Request
from pydantic import Field, StrictInt, StrictStr

from terralocal.server.api.schemas import Command
from terralocal.server.domain import building_workshop as workshop


class Synthesis(Command):
    formulaId: StrictStr = Field(min_length=1, max_length=128)
    times: StrictInt = Field(ge=1, le=2_147_483_647)


def router(runtime):
    api = APIRouter()

    @api.post("/building/workshopSynthesis")
    def synthesize(payload: Synthesis, request: Request):
        from terralocal.server.main import credentials

        explicit = request.headers.get("idempotency-key")
        key = explicit or request.headers.get("seqnum", "")
        return runtime.mutate(
            *credentials(request),
            key,
            "building-workshop-synthesis",
            payload.model_dump(),
            lambda ctx: workshop.synthesize(ctx, payload.formulaId, payload.times),
            account_scoped=bool(explicit),
        )

    return api
