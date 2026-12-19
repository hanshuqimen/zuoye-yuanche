"""Frozen GetSocialGoodList / BuySocialGood direct-sale DTOs."""

import uuid

from fastapi import APIRouter, Request
from pydantic import Field

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain import social_shop


class Purchase(Command):
    goodId: Identifier
    count: int = Field(ge=1, le=2_000_000_000)


def router(runtime):
    api = APIRouter()

    @api.post("/shop/getSocialGoodList")
    def list_goods(payload: Command, request: Request):
        from terralocal.server.main import credentials

        # Opening a view may issue its immutable daily stock. Clients without
        # a sequence header still get the same stock, never a new random roll.
        key = request.headers.get("idempotency-key") or request.headers.get("seqnum") or uuid.uuid4().hex
        return runtime.mutate(*credentials(request), key, "native-social-shop-list", payload.model_dump(),
            social_shop.list_goods, account_scoped=bool(request.headers.get("idempotency-key")))

    @api.post("/shop/buySocialGood")
    def buy(payload: Purchase, request: Request):
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(*credentials(request), key, "native-social-shop-buy", payload.model_dump(),
            lambda ctx: social_shop.buy(ctx, payload.goodId, payload.count),
            account_scoped=bool(request.headers.get("idempotency-key")))

    return api
