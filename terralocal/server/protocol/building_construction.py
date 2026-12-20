"""Clear matched build/upgrade/complete DTOs over atomic construction services."""
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from terralocal.server.domain import building_construction as building
from terralocal.server.domain.building_clearing import clear


class BuildRoom(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roomSlotId: str = Field(min_length=1, max_length=128)
    roomId: str = Field(min_length=1, max_length=128)


class UpgradeRoom(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roomSlotId: str = Field(min_length=1, max_length=128)
    targetLevel: StrictInt = Field(ge=1, le=32)


class CleanRoomSlot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roomSlotId: str = Field(min_length=1, max_length=128)


def router(runtime):
    api = APIRouter()

    def mutate(request, operation, payload, action):
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(*credentials(request), key, operation, payload, action, account_scoped=True)

    @api.post("/building/buildRoom")
    def build(payload: BuildRoom, request: Request):
        def action(ctx):
            building.construct(ctx, payload.roomSlotId, payload.roomId)
            return {"alert": []}

        return mutate(request, "building-build", payload.model_dump(), action)

    @api.post("/building/cleanRoomSlot")
    def clean(payload: CleanRoomSlot, request: Request):
        return mutate(request, "building-clear", payload.model_dump(), lambda ctx: clear(ctx, payload.roomSlotId))

    @api.post("/building/upgradeRoom")
    def upgrade(payload: UpgradeRoom, request: Request):
        def action(ctx):
            building.upgrade(ctx, payload.roomSlotId, payload.targetLevel)
            return {}

        return mutate(request, "building-upgrade", payload.model_dump(), action)

    @api.post("/building/completeUpgradeRoom")
    def complete(payload: UpgradeRoom, request: Request):
        def action(ctx):
            building.complete(ctx, payload.roomSlotId, payload.targetLevel)
            return {"alert": []}

        return mutate(request, "building-complete", payload.model_dump(), action)

    return api
