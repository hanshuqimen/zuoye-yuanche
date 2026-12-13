"""Frozen fieldless list and goodId/count purchase contracts."""

from fastapi import APIRouter, Request
from pydantic import Field

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain import gacha_exchange
from terralocal.server.domain.context import Context
from terralocal.server.domain.sessions import authenticate_session


class Purchase(Command):
    goodId: Identifier
    count: int = Field(ge=1, le=2_000_000_000)


def router(runtime):
    api = APIRouter()

    def add(shop):
        def goods(payload: Command, request: Request):
            from terralocal.server.main import credentials

            with runtime.maintenance, runtime.database.transaction(write=False) as session:
                account, _ = authenticate_session(session, *credentials(request))
                ctx = Context(session, runtime.require_data(), account.id)
                return {"result": 0, **gacha_exchange.list_goods(ctx, shop), "ts": ctx.now,
                        "playerDataDelta": {"modified": {"shop": {shop: gacha_exchange.project(ctx, shop)}},
                                            "deleted": {}}}

        def buy(payload: Purchase, request: Request):
            from terralocal.server.main import credentials

            key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
            return runtime.mutate(*credentials(request), key, "gacha-exchange-" + shop, payload.model_dump(),
                lambda ctx: gacha_exchange.buy(ctx, shop, payload.goodId, payload.count), account_scoped=True)

        api.add_api_route("/shop/get" + shop + "GoodList", goods, methods=["POST"])
        api.add_api_route("/shop/buy" + shop + "Good", buy, methods=["POST"])

    for shop in ("LMTGS", "EPGS"):
        add(shop)
    return api
