"""The original DIY save URL over persistent physical-furniture layouts."""
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator

from terralocal.server.domain import building_diy


class Coordinate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    x: StrictInt = Field(ge=0, le=10000)
    y: StrictInt = Field(ge=0, le=10000)
    dir: StrictInt = Field(ge=0, le=3)


class FurniturePosition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: StrictStr = Field(min_length=1, max_length=128)
    coordinate: Coordinate


class Solution(BaseModel):
    model_config = ConfigDict(extra='forbid')
    wallPaper: StrictStr | None = Field(default=None, max_length=128)
    floor: StrictStr | None = Field(default=None, max_length=128)
    carpet: list[FurniturePosition] = Field(default_factory=list, max_length=1024)
    other: list[FurniturePosition] = Field(default_factory=list, max_length=1024)

    @field_validator('carpet', 'other', mode='before')
    @classmethod
    def empty_lists(cls, value):
        return [] if value is None else value


class ChangeSolution(BaseModel):
    model_config = ConfigDict(extra='forbid')
    roomSlotId: StrictStr = Field(min_length=1, max_length=128)
    solution: Solution


def router(runtime):
    api = APIRouter()

    @api.post('/building/changeDiySolution')
    def change(payload: ChangeSolution, request: Request):
        from terralocal.server.main import credentials

        body = payload.model_dump()
        key = request.headers.get('idempotency-key') or request.headers.get('seqnum', '')
        return runtime.mutate(*credentials(request), key, 'building-diy-save', body,
            lambda ctx: building_diy.change(ctx, payload.roomSlotId, body['solution']), account_scoped=True)

    return api
