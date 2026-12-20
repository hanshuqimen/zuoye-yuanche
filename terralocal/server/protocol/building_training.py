"""Matched training DTOs; no aliases for unverified charBuild specialization APIs."""
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from terralocal.server.domain import building_training as training


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssignChar(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roomSlotId: str = Field(min_length=1, max_length=32)
    charInstIdList: list[StrictInt] = Field(max_length=2)


class UpgradeSpecialization(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skillIndex: StrictInt = Field(ge=0, le=2)


def router(runtime):
    api = APIRouter()

    def mutate(request, operation, payload, action):
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(*credentials(request), key, operation, payload, action, account_scoped=True)

    @api.post("/building/assignChar")
    def assign(payload: AssignChar, request: Request):
        return mutate(request, "training-assign", payload.model_dump(),
                      lambda ctx: training.assign(ctx, payload.roomSlotId, payload.charInstIdList))

    @api.post("/building/upgradeSpecialization")
    def start(payload: UpgradeSpecialization, request: Request):
        return mutate(request, "training-start", payload.model_dump(), lambda ctx: training.start(ctx, payload.skillIndex))

    @api.post("/building/completeUpgradeSpecialization")
    def complete(payload: EmptyRequest, request: Request):
        return mutate(request, "training-complete", payload.model_dump(), training.complete)

    @api.post("/building/sync")
    def sync(payload: EmptyRequest, request: Request):
        def action(ctx):
            from terralocal.server.domain.building_construction import history

            state, _, _, _ = history(ctx)
            if state is None:
                training._room(ctx)
            return {}

        return mutate(request, "training-sync", payload.model_dump(), action)

    return api
