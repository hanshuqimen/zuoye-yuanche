"""Matched staffing/training DTOs; no aliases for unverified specialization APIs."""
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from terralocal.server.domain import building_staffing as staffing
from terralocal.server.domain import building_training as training

NativeInt = Annotated[StrictInt, Field(ge=-(2**31), le=2**31 - 1)]


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssignChar(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roomSlotId: str = Field(min_length=1, max_length=32)
    charInstIdList: list[NativeInt]


class UpgradeSpecialization(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skillIndex: StrictInt = Field(ge=0, le=2)


def router(runtime):
    api = APIRouter()
    source = getattr(runtime, 'building_staff_catalog', None)
    capacity = max([2, *[value for levels in source.rooms.values() for value in levels]]) if source else 2

    class BoundedAssignChar(AssignChar):
        charInstIdList: list[NativeInt] = Field(max_length=capacity)

    def mutate(request, operation, payload, action):
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(*credentials(request), key, operation, payload, action, account_scoped=True)

    @api.post("/building/assignChar")
    def assign(payload: BoundedAssignChar, request: Request):
        # Preserve the historical receipt namespace and request shape across the dispatcher change.
        return mutate(request, "training-assign", payload.model_dump(),
                      lambda ctx: staffing.assign_native(ctx, payload.roomSlotId, payload.charInstIdList))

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
                from terralocal.server.domain import building_natural
                from terralocal.server.persistence import models as m

                if ctx.session.get(m.NativeTrainingRoom, ctx.account_id) is not None:
                    training._room(ctx)
                else:
                    return building_natural.enter(ctx)
            return {}

        return mutate(request, "training-sync", payload.model_dump(), action)

    return api
