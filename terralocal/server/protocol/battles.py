"""Verified ordinary battle start contract of the frozen Android client."""

from fastapi import APIRouter, Request
from pydantic import Field, field_validator

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain import (
    battle,
    mainline_record_missions,
    module_damage,
    module_event_battles,
    module_event_missions,
    module_event_totals,
    replays,
)
from terralocal.server.domain.context import Context
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.sessions import authenticate_session
from terralocal.server.protocol.battle_codec import FinishRequest, decode_finish, signature_battle_id
from terralocal.server.protocol.battle_damage import decode_damage
from terralocal.server.protocol.battle_events import decode_events
from terralocal.server.protocol.battle_output_damage import decode_output_damage
from terralocal.server.protocol.battle_usage import decode_usage
from terralocal.server.protocol.mainline_record_missions import decode_exit_facts
from terralocal.server.protocol.replay_codec import MAX_WIRE, decode_replay
from terralocal.server.protocol.squad_slots import NativeSquadSlot


class BattleSquad(Command):
    squadId: str = Field(min_length=1, max_length=16)
    name: str | None = Field(max_length=64)
    slots: list[NativeSquadSlot | None] = Field(max_length=12)

    def wire(self):
        return {**self.model_dump(exclude={"slots"}), "slots": [slot.wire() if slot else None for slot in self.slots]}


class StartRequest(Command):
    stageId: Identifier
    squad: BattleSquad | None
    usePracticeTicket: bool
    assistFriend: dict | None
    isReplay: bool
    startTs: int = Field(ge=0, le=2**63 - 1)
    isRetro: bool
    pry: int = Field(ge=0)
    battleType: int = Field(ge=0, le=2)
    multiple: dict | None
    extra: dict | None

    @field_validator("usePracticeTicket", "isReplay", "isRetro", mode="before")
    @classmethod
    def wire_boolean(cls, value):
        return bool(value) if type(value) is int and value in {0, 1} else value


class SaveReplayRequest(Command):
    battleId: str = Field(min_length=36, max_length=36, pattern=r"^[0-9a-f-]+$")
    battleReplay: str = Field(min_length=1, max_length=MAX_WIRE)


class LoadReplayRequest(Command):
    stageId: Identifier


def router(runtime) -> APIRouter:
    api = APIRouter()

    @api.post("/quest/getBattleReplay")
    def load_replay(payload: LoadReplayRequest, request: Request):
        from terralocal.server.main import credentials

        with runtime.maintenance, runtime.database.transaction(write=False) as session:
            account, local_session = authenticate_session(session, *credentials(request))
            ctx = Context(session, runtime.require_data(), account.id, local_session=local_session)
            return {"result": 0, **replays.load_native(ctx, payload.stageId), "ts": ctx.now,
                    "playerDataDelta": {"modified": {}, "deleted": {}}}

    @api.post("/quest/battleStart")
    def start(payload: StartRequest, request: Request):
        from terralocal.server.main import credentials

        token, uid = credentials(request)
        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")
        command = {**payload.model_dump(exclude={"squad"}), "squad": payload.squad.wire() if payload.squad else None}

        def begin(ctx):
            # Enum constants are frozen metadata: Common=0, Continuous=1,
            # MULTIPLE=2. None of the additional modes is silently discarded.
            if (payload.battleType != 0
                    or payload.multiple is not None
                    or payload.extra is not None):
                raise DomainError("BATTLE_MODE_UNSUPPORTED", "此战斗模式尚未实现", 501)
            # The frozen proxy UI sends name:null and an independent squad.
            # Display labels/startTs do not change formation or server time.
            return battle.native_start(ctx, payload.stageId, payload.squad.squadId if payload.squad else None,
                                       [slot.wire() if slot else None
                                        for slot in payload.squad.slots] if payload.squad else None,
                                       drop_rules=runtime.drop_rules, replay=payload.isReplay,
                                       practice=payload.usePracticeTicket, retro=payload.isRetro, pry=payload.pry,
                                       assist_friend=payload.assistFriend)

        return runtime.mutate(token, uid, key, "native-battle-start", command, begin)

    @api.post("/quest/battleFinish")
    def finish(payload: FinishRequest, request: Request):
        from terralocal.server.main import credentials

        token, uid = credentials(request)
        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")

        def settle(ctx):
            battle_id = signature_battle_id(payload.battleData.isCheat)
            context = battle.native_context(ctx, battle_id)  # Includes ownership check.
            data = decode_finish(payload, [context["login_time"],
                                          ctx.profile.flags.get("loginTime", ctx.profile.last_online_at)])
            source = battle.get_session(ctx, battle_id)
            keys = module_event_missions.counter_keys(ctx, source)
            total_keys = module_event_totals.counter_keys(ctx, source)
            threshold_keys = module_event_battles.counter_keys(ctx, source)
            damage_operators, output_keys = module_damage.counter_selections(ctx, source)
            mission = mainline_record_missions.rule_for_counters(ctx, source)
            return battle.native_finish(
                ctx, data.battleId, data.stageId, complete_state=data.completeState,
                interrupted=data.interrupt, give_up=data.giveUp, percent=data.percent,
                kills=data.killCnt, valid_kills=data.validKillCnt,
                duration=data.battleData.completeTime, drop_rules=runtime.drop_rules,
                usage=decode_usage(data.battleData.stats),
                event_counters=decode_events(data.battleData.stats, keys,
                    codec=module_event_missions.counter_codec(source)) if keys else None,
                total_events=decode_events(data.battleData.stats, total_keys) if total_keys else None,
                threshold_events=decode_events(data.battleData.stats, threshold_keys) if threshold_keys else None,
                damage=decode_damage(data.battleData.stats, damage_operators) if damage_operators else None,
                output_damage=decode_output_damage(data.battleData.stats, output_keys) if output_keys else None,
                mainline_exits=decode_exit_facts(data.battleData.stats, mission) if mission else None)

        return runtime.mutate(token, uid, key, "native-battle-finish", payload.model_dump(), settle)

    @api.post("/quest/saveBattleReplay")
    def save_replay(payload: SaveReplayRequest, request: Request):
        from terralocal.server.main import credentials

        token, uid = credentials(request)
        key = request.headers.get("idempotency-key") or request.headers.get("seqnum", "")

        def save(ctx):
            # Authenticate and check ownership before decompressing client data.
            source = battle.get_session(ctx, payload.battleId)
            battle.require_non_crisis(ctx, source)
            record = decode_replay(payload.battleReplay)
            if ctx.data.stage(source.stage_id).get("stageType") == "CAMPAIGN":
                from terralocal.server.domain.campaign_battle import save_journal

                return save_journal(ctx, payload.battleId, record)
            return replays.save_native(ctx, payload.battleId, record)

        return runtime.mutate(token, uid, key, "native-replay-save", payload.model_dump(), save)

    return api
