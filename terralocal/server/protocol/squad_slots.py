"""Frozen RequestSquadSlot branches, separate from independent mode slots."""

from pydantic import Field, model_validator

from terralocal.server.api.schemas import Command, Identifier


class TemplateSkill(Command):
    skillIndex: int = Field(ge=-1, le=2)
    currentEquip: str | None = Field(default=None, max_length=160)


class NativeSquadSlot(Command):
    charInstId: int = Field(ge=1, le=2**31 - 1)
    skillIndex: int = Field(default=0, ge=-1, le=2)
    currentEquip: str | None = Field(default=None, max_length=160)
    currentTmpl: Identifier | None = None
    tmpl: dict[Identifier, TemplateSkill] | None = Field(default=None, min_length=1, max_length=32)

    @model_validator(mode="after")
    def serialized_branch(self):
        if self.currentTmpl is None:
            if self.tmpl is not None:
                raise ValueError("普通编队槽位不能包含形态字典")
        elif (self.tmpl is None or self.currentTmpl not in self.tmpl
              or self.model_fields_set & {"skillIndex", "currentEquip"}):
            raise ValueError("形态槽位必须只使用当前形态及其独立技能和装备")
        return self

    def wire(self):
        if self.currentTmpl is None:
            return {"charInstId": self.charInstId, "skillIndex": self.skillIndex, "currentEquip": self.currentEquip}
        return {"charInstId": self.charInstId, "currentTmpl": self.currentTmpl,
                "tmpl": {key: value.model_dump() for key, value in self.tmpl.items()}}
