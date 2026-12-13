"""Frozen business-card edit flags and field names; no alternate invented routes."""

from fastapi import APIRouter, Request
from pydantic import Field

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain.activity_cosmetics import edit


class Misc(Command):
    showDetail: bool = True
    showBirthday: bool = False


class Content(Command):
    skinId: Identifier | None = None
    component: list[Identifier] | None = Field(default=None, max_length=64)
    misc: Misc | None = None
    skinTmpl: int | None = Field(default=None, ge=0, le=63)


class Edit(Command):
    flag: int = Field(ge=1, le=15)
    content: Content


def router(runtime):
    api = APIRouter()

    @api.post("/businessCard/editNameCard")
    def change(payload: Edit, request: Request):
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(*credentials(request), key, "name-card-edit", payload.model_dump(),
            lambda ctx: edit(ctx, payload.flag, payload.content.model_dump()))

    return api
