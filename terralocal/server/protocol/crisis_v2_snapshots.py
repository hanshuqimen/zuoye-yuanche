"""CN 2.7.71 snapshot and SharedCharData wire declarations.

Aliases come from frozen JsonProperty attributes, not CLR member names.
Shared characters describe the accepted default-template, no-module formation;
assists and template/module battle admission remain separate capabilities.
"""

from typing import Annotated, Literal

from pydantic import Field

from terralocal.server.api.schemas import Command
from terralocal.server.protocol.crisis_v2_state import Count, Key, Scores, Timestamp

CAPTURE_VERSION = "cn-2.7.71-crisis-v2-shared-squad-v1"


class GetSnapshot(Command):
    pass


class SharedSkill(Command):
    skillId: Key
    specializeLevel: int = Field(ge=0, le=3)


class SharedChar(Command):
    charId: Key
    potentialRank: Count
    skillIndex: int = Field(ge=-1, le=2)
    skinId: Key
    skills: list[SharedSkill] = Field(max_length=3)
    # Accept the earlier stored capture without rewriting its start hash.
    currentEquip: Literal[""] | None
    equip: dict[Key, dict] = Field(max_length=0)
    mainSkillLvl: int = Field(ge=1, le=7)
    evolvePhase: int = Field(ge=0, le=2)
    level: int = Field(ge=1, le=100)
    favorPoint: Count
    currentTmpl: None
    tmpl: None


class SharedSquadCapture(Command):
    version: Literal[CAPTURE_VERSION]
    squad: list[SharedChar | None] = Field(min_length=12, max_length=12)


class SharedCharWire(SharedChar):
    # BasicDataBuilder checks for null before requesting selected equip info.
    # An empty string is non-null there, but GetSelectEquipInfo returns null
    # for that string, causing a native NullReferenceException.
    currentEquip: None


class SnapshotBase(Command):
    scoreCurrent: Scores
    ts: Timestamp
    CommentOld: list[Key] = Field(max_length=4096)
    CommentNew: list[Key] = Field(max_length=4096)
    rune: list[Key] = Field(max_length=4096)


class SimpleChar(Command):
    charId: Key
    tmplId: None


class SimpleSnapshot(SnapshotBase):
    squad: list[SimpleChar | None] = Field(min_length=12, max_length=12)
    assistSkinId: None


class DetailSnapshot(SnapshotBase):
    leftHp: Count
    scoreRecord: Scores
    squad: list[SharedCharWire | None] = Field(min_length=12, max_length=12)
    assistFriend: None


class SnapshotResponse(Command):
    simple: dict[Key, SimpleSnapshot]
    detail: dict[Key, DetailSnapshot]


LeftHp = Annotated[int, Field(strict=True, ge=0, le=2**31 - 1)]
