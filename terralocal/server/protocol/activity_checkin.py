"""Frozen ActivityConfirmCheckinRequest, including the literal `ex` marker."""

from fastapi import APIRouter, Request
from pydantic import Field

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain.activity_checkin import claim
from terralocal.server.domain.ap_supplies import use


class CheckinReward(Command):
    activityId: Identifier
    index: int = Field(ge=0, le=63)
    dynOpt: str | None = Field(default=None, max_length=96)


class UseSupply(Command):
    itemId: Identifier
    instId: int = Field(ge=1, le=2**31-1)
    cnt: int = Field(ge=1, le=2_000_000_000)


def router(runtime):
    api = APIRouter()

    @api.post("/activity/getActivityCheckInReward")
    def receive(payload: CheckinReward, request: Request):
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        kind = "extra" if payload.dynOpt == "ex" else "day"
        operation = f"activity-checkin-{payload.activityId}-{kind}-{payload.index}"
        return runtime.mutate(*credentials(request), key, operation, payload.model_dump(),
            lambda ctx: claim(ctx, payload.activityId, payload.index, payload.dynOpt), account_scoped=True)

    @api.post("/user/useItem")
    def use_supply(payload: UseSupply, request: Request):
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        # Preserve the existing receipt namespace across the new instance dispatcher.
        return runtime.mutate(*credentials(request), key, "use-activity-ap-supply", payload.model_dump(),
            lambda ctx: use(ctx, payload.itemId, payload.instId, payload.cnt), account_scoped=True)

    return api
