"""CN 2.7.71 snapshot and SharedCharData wire declarations.

Aliases come from frozen JsonProperty attributes, not CLR member names.
Shared characters describe owned default-template formations. Assists and
template/special-mode equipment admission remain separate capabilities.
"""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from terralocal.server.api.schemas import Command
from terralocal.server.protocol.crisis_v2_state import Count, Key, Scores, Timestamp

CAPTURE_VERSION = "cn-2.7.71-crisis-v2-shared-squad-v1"
EQUIPMENT_CAPTURE_VERSION = "cn-2.7.71-crisis-v2-shared-squad-equipment-v2"
TEMPLATE_CAPTURE_VERSION = "cn-2.7.71-crisis-v2-shared-squad-template-v3"


class GetSnapshot(Command):
    pass


class SharedSkill(Command):
    skillId: Key
    specializeLevel: int = Field(ge=0, le=3)


class SharedEquipment(Command):
    locked: bool
    level: int = Field(ge=0, le=3)


class SharedTemplate(Command):
    skillIndex: int = Field(ge=-1, le=2)
    skinId: Key
    skills: list[SharedSkill] = Field(max_length=3)
    # Accept the earlier stored capture without rewriting its start hash.
    currentEquip: Key | Literal[""] | None
    equip: dict[Key, SharedEquipment] = Field(max_length=32)

    @model_validator(mode="after")
    def selected_equipment(self):
        if self.currentEquip:
            selected = self.equip.get(self.currentEquip)
            if selected is None or selected.locked or selected.level == 0:
                raise ValueError("已选模组必须有已解锁的等级记录")
        return self


class SharedChar(SharedTemplate):
    charId: Key
    potentialRank: Count
    mainSkillLvl: int = Field(ge=1, le=7)
    evolvePhase: int = Field(ge=0, le=2)
    level: int = Field(ge=1, le=100)
    favorPoint: Count
    currentTmpl: Key | None
    tmpl: dict[Key, SharedTemplate] | None = Field(max_length=32)

    @model_validator(mode="after")
    def selected_template(self):
        if (self.currentTmpl is None) != (self.tmpl is None) or self.tmpl is not None and self.currentTmpl not in self.tmpl:
            raise ValueError("共享角色形态必须有匹配的独立记录")
        return self


class SharedSquadCapture(Command):
    version: Literal[CAPTURE_VERSION, EQUIPMENT_CAPTURE_VERSION, TEMPLATE_CAPTURE_VERSION]
    squad: list[SharedChar | None] = Field(min_length=12, max_length=12)

    @model_validator(mode="after")
    def equipment_version(self):
        templates = any(char and char.currentTmpl is not None for char in self.squad)
        if (self.version == TEMPLATE_CAPTURE_VERSION) != templates:
            raise ValueError("共享形态队伍必须使用独立快照版本")
        if self.version == TEMPLATE_CAPTURE_VERSION and any(char and (
                char.currentEquip == "" or any(entry.currentEquip == "" for entry in (char.tmpl or {}).values())) for char in self.squad):
            raise ValueError("新形态快照必须使用空模组的规范null表示")
        if self.version == CAPTURE_VERSION:
            if any(char and (char.currentEquip or char.equip) for char in self.squad):
                raise ValueError("旧快照版本不能混入模组")
        elif self.version == EQUIPMENT_CAPTURE_VERSION and not any(char and char.currentEquip for char in self.squad):
            raise ValueError("模组快照版本必须包含已选模组")
        return self


class SharedTemplateWire(SharedTemplate):
    currentEquip: Key | None


class SharedCharWire(SharedChar):
    # BasicDataBuilder checks for null before requesting selected equip info.
    # An empty string is non-null there, but GetSelectEquipInfo returns null
    # for that string, causing a native NullReferenceException.
    currentEquip: Key | None
    tmpl: dict[Key, SharedTemplateWire] | None = Field(max_length=32)


class SnapshotBase(Command):
    scoreCurrent: Scores
    ts: Timestamp
    CommentOld: list[Key] = Field(max_length=4096)
    CommentNew: list[Key] = Field(max_length=4096)
    rune: list[Key] = Field(max_length=4096)


class SimpleChar(Command):
    charId: Key
    tmplId: Key | None


class SimpleSnapshot(SnapshotBase):
    squad: list[SimpleChar | None] = Field(min_length=12, max_length=12)
    assistSkinId: Key | None


class DetailSnapshot(SnapshotBase):
    leftHp: Count
    scoreRecord: Scores
    squad: list[SharedCharWire | None] = Field(min_length=12, max_length=12)
    assistFriend: SharedCharWire | None


class SnapshotResponse(Command):
    simple: dict[Key, SimpleSnapshot]
    detail: dict[Key, DetailSnapshot]


LeftHp = Annotated[int, Field(strict=True, ge=0, le=2**31 - 1)]
