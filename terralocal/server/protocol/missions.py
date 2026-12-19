"""Frozen single/batch mission claims and separate stamp reward exchange."""

from fastapi import APIRouter, Request
from pydantic import Field

from terralocal.server.api.schemas import Command
from terralocal.server.domain import missions


class ConfirmMission(Command):
    missionId: str = Field(min_length=1, max_length=96, pattern=r"^[A-Za-z0-9_.-]+$")


class AutoConfirmMissions(Command):
    type: str = Field(min_length=1, max_length=32, pattern=r"^[A-Z_]+$")


class ExchangeMissionRewards(Command):
    targetRewardsId: str = Field(min_length=1, max_length=96, pattern=r"^[A-Za-z0-9_.-]+$")


class ConfirmMissionGroup(Command):
    missionGroupId: str = Field(min_length=1, max_length=96, pattern=r"^[A-Za-z0-9_.-]+$")


def router(runtime):
    api = APIRouter()

    @api.post("/mission/confirmMission")
    def confirm_mission(payload: ConfirmMission, request: Request):
        from terralocal.server.main import credentials

        source = getattr(runtime.data, "periodic_mission_catalog", None)
        periodic = source is not None and payload.missionId in source.rules
        key = (request.headers.get("idempotency-key") or request.headers.get("seqnum", "")) if periodic else request.headers.get("seqnum", "")
        return runtime.mutate(*credentials(request), key,
                              "mission-confirm", payload.model_dump(),
                              lambda ctx: missions.confirm(ctx, payload.missionId), account_scoped=periodic)

    @api.post("/mission/autoConfirmMissions")
    def auto_confirm(payload: AutoConfirmMissions, request: Request):
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(*credentials(request), key,
            "mission-auto-confirm", payload.model_dump(), lambda ctx: missions.auto_confirm(ctx, payload.type), account_scoped=True)

    @api.post("/mission/confirmMissionGroup")
    def confirm_group(payload: ConfirmMissionGroup, request: Request):
        from terralocal.server.domain.mission_groups import confirm
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(*credentials(request), key,
            "mission-group-confirm", payload.model_dump(), lambda ctx: confirm(ctx, payload.missionGroupId), account_scoped=True)

    @api.post("/mission/exchangeMissionRewards")
    def exchange_rewards(payload: ExchangeMissionRewards, request: Request):
        from terralocal.server.domain.periodic_rewards import exchange
        from terralocal.server.main import credentials

        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        return runtime.mutate(*credentials(request), key,
            "mission-exchange-rewards", payload.model_dump(), lambda ctx: exchange(ctx, payload.targetRewardsId), account_scoped=True)

    return api
