"""Routes and DTO branches recovered from the frozen common support flow."""

from fastapi import APIRouter, Request
from pydantic import Field, field_validator

from terralocal.server.api.schemas import Command
from terralocal.server.domain import friend_assists
from terralocal.server.protocol.squad_slots import NativeSquadSlot


class SetAssistCharList(Command):
    assistCharList: list[NativeSquadSlot | None] = Field(max_length=12)


class GetAssistList(Command):
    profession: str = Field(min_length=1, max_length=32)
    askRefresh: bool
    currSquadId: str = Field(max_length=32)

    @field_validator("askRefresh", mode="before")
    @classmethod
    def native_boolean(cls, value):
        # PlayerDataRequestHandler's serializer registers BoolToIntJsonConverter.
        return bool(value) if type(value) is int and value in {0, 1} else value


def router(runtime):
    api = APIRouter()

    @api.post("/social/setAssistCharList")
    def publish(payload: SetAssistCharList, request: Request):
        from terralocal.server.main import credentials

        command = {"assistCharList": [slot.wire() if slot else None for slot in payload.assistCharList]}
        return runtime.mutate(*credentials(request), request.headers.get("idempotency-key") or request.headers.get("seqnum", ""),
            "native-support-publish", command, lambda ctx: friend_assists.publish(ctx, command["assistCharList"]))

    @api.post("/quest/getAssistList")
    def candidates(payload: GetAssistList, request: Request):
        from terralocal.server.main import credentials

        return runtime.mutate(*credentials(request), request.headers.get("idempotency-key") or request.headers.get("seqnum", ""),
            "native-support-list", payload.model_dump(), lambda ctx: friend_assists.candidates(
                ctx, payload.profession, payload.askRefresh, payload.currSquadId))

    return api
