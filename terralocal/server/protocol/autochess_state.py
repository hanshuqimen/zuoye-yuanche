"""Frozen 2.7.71 player-state shapes; no newer permanent-season/team fields."""

from typing import Annotated

from pydantic import Field

from terralocal.server.api.schemas import Command, Identifier
from terralocal.server.domain.clock import MAX_TIMESTAMP

Count = Annotated[int, Field(ge=0, le=2_000_000_000)]
Time = Annotated[int, Field(ge=0, le=MAX_TIMESTAMP)]


class Mode(Command):
    unlock: bool
    completeCnt: Count


class DailyMission(Command):
    process: Count
    state: Annotated[int, Field(ge=0, le=1)]


class Progress(Command):
    value: Count
    target: Count


class Band(Command):
    state: Annotated[int, Field(ge=0, le=1)]
    progress: Progress
    passCnt: Count


class Milestone(Command):
    point: Count
    got: list[Identifier]


class Match(Command):
    bannedUntilTs: Time


class Scene(Command):
    lastMate: list[Identifier]


class OwnedPoolSlot(Command):
    chessId: Identifier
    charId: Identifier
    tmplId: Identifier | None
    diyBackupChessId: None
    cultivateEffect: Identifier
    currentEquip: Identifier | None
    skin: Annotated[str, Field(min_length=1, max_length=128)]
    type: Annotated[int, Field(ge=0, le=0)]
    potentialRank: Annotated[int, Field(ge=0, le=5)]
    skillIndex: Annotated[int, Field(ge=0, le=100)]
    assistInfo: None


class SeasonInitialState(Command):
    mode: dict[Identifier, Mode]
    dailyMission: DailyMission
    band: dict[Identifier, Band]
    protectTs: Time
    trophyNum: Count
    milestone: Milestone
    match: Match | None
    scene: Scene
    globalBan: bool
    # LOCAL presets remain client-local. Ordinary slots require independent
    # ownership/configuration provenance; other source kinds are not filled.
    chessSquad: dict[Identifier, OwnedPoolSlot]


class PermanentInitialState(Command):
    band: dict[Identifier, Count]
    trainingModeFin: dict[Identifier, Count]
