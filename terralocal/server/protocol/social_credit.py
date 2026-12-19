"""M165673 uses fieldless ReceiveSocialPointRequest and response.reward."""

from fastapi import APIRouter, Request

from terralocal.server.api.schemas import Command
from terralocal.server.domain.social_credit import receive


def router(runtime):
    api = APIRouter()

    @api.post("/social/receiveSocialPoint")
    def claim(payload: Command, request: Request):
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(*credentials(request), key, "native-social-credit", payload.model_dump(), receive,
                              account_scoped=bool(request.headers.get("idempotency-key")))

    return api
