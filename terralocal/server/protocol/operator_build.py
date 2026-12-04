"""Frozen operator growth/unlock requests; responses inherit player delta only."""

from fastapi import APIRouter, Request
from pydantic import Field

from terralocal.server.api.schemas import Command, ItemAmount
from terralocal.server.domain import module_equipment, modules, operators
from terralocal.server.domain.errors import DomainError


class UpgradeChar(Command):
    charInstId: int = Field(ge=1)
    expMats: list[ItemAmount] = Field(min_length=1, max_length=20)


class EvolveChar(Command):
    charInstId: int = Field(ge=1)
    destEvolvePhase: int = Field(ge=1, le=2)


class UnlockEquipment(Command):
    charInstId: int = Field(ge=1, le=2**31 - 1)
    templateId: str | None = Field(default=None, max_length=160)
    equipId: str = Field(min_length=1, max_length=160)


class UpgradeEquipment(UnlockEquipment):
    targetLevel: int = Field(ge=1, le=3)


class ChangeCharacterTemplate(Command):
    charInstId: int = Field(ge=1, le=2**31 - 1)
    templateId: str = Field(min_length=1, max_length=96)


def router(runtime):
    api = APIRouter()

    @api.post("/charBuild/changeCharTemplate")
    def change_template(payload: ChangeCharacterTemplate, request: Request):
        from terralocal.server.domain.character_templates import change

        return mutate(request, payload, "native-character-template", lambda ctx: change(
            ctx, payload.charInstId, payload.templateId))

    def mutate(request, payload, operation, action):
        from terralocal.server.main import credentials

        return runtime.mutate(*credentials(request), request.headers.get("seqnum", ""),
                              operation, payload.model_dump(), action)

    @api.post("/charBuild/upgradeChar")
    def upgrade(payload: UpgradeChar, request: Request):
        def action(ctx):
            operators.upgrade(ctx, payload.charInstId, [item.model_dump() for item in payload.expMats])
            return {}

        return mutate(request, payload, "native-operator-upgrade", action)

    @api.post("/charBuild/evolveChar")
    def evolve(payload: EvolveChar, request: Request):
        def action(ctx):
            op = ctx.operator(payload.charInstId)
            if payload.destEvolvePhase == op.evolve_phase:
                return {}  # The requested phase was already achieved; never charge it twice.
            if payload.destEvolvePhase != op.evolve_phase + 1:
                raise DomainError("EVOLVE_PHASE_CONFLICT", "精英化目标与当前阶段不一致", 409)
            operators.evolve(ctx, payload.charInstId)
            return {}

        return mutate(request, payload, "native-operator-evolve", action)

    @api.post("/charBuild/unlockEquipment")
    def unlock_equipment(payload: UnlockEquipment, request: Request):
        return mutate(request, payload, "native-module-unlock", lambda ctx:modules.unlock(
            ctx, payload.charInstId, payload.equipId, payload.templateId))

    @api.post("/charBuild/setEquipment")
    def set_equipment(payload: UnlockEquipment, request: Request):
        return mutate(request, payload, "native-module-selection", lambda ctx:module_equipment.set_default(
            ctx, payload.charInstId, payload.equipId, payload.templateId))

    @api.post("/charBuild/upgradeEquipment")
    def upgrade_equipment(payload: UpgradeEquipment, request: Request):
        return mutate(request, payload, "native-module-upgrade", lambda ctx:modules.upgrade(
            ctx, payload.charInstId, payload.equipId, payload.targetLevel, payload.templateId))

    return api
