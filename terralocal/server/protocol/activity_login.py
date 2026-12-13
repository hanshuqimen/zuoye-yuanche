"""Lua LoginOnlyDlg's activityId request and singular reward list response."""

from fastapi import APIRouter, Request

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain.activity_login import claim


class LoginReward(Command):
    activityId: Identifier


def router(runtime):
    api = APIRouter()

    @api.post("/activity/loginOnly/getReward")
    def receive(payload: LoginReward, request: Request):
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(*credentials(request), key, "activity-login-" + payload.activityId, payload.model_dump(),
            lambda ctx: claim(ctx, payload.activityId), account_scoped=True)

    return api
