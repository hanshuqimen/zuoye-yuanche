"""Frozen char_patch_table relationships, separate from player entitlement."""

from copy import deepcopy
from dataclasses import dataclass
from types import MappingProxyType

from terralocal.server.gamedata.conditions import required_stars


def _key(value):
    if type(value) is not str or not 1 <= len(value) <= 96 or value.strip() != value:
        raise ValueError("角色形态标识非法")
    return value


def _integer(value, minimum=0, maximum=2**31 - 1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("角色形态整数规则非法")
    return value


@dataclass(frozen=True)
class PatchGroup:
    owner: str
    templates: tuple[str, ...]
    default: str


@dataclass(frozen=True)
class PatchCondition:
    stage_id: str
    required_stars: int
    unlock_at: int


@dataclass(frozen=True)
class PatchDetail:
    id: str
    sort_id: int
    trans_sort_id: int
    info: str


class CharacterPatchCatalog:
    """Keep every declared rule; unknown or absent requirements are not free."""

    def __init__(self, table, characters, skills, items, stages):
        sections = {"infos", "patchChars", "unlockConds", "patchDetailInfoList"}
        if (not isinstance(table, dict) or set(table) != sections
                or any(not isinstance(table[name], dict) for name in sections)):
            raise ValueError("角色形态目录结构缺失或尚未适配")
        patches = table["patchChars"]
        owners, groups, details, conditions = {}, {}, {}, {}
        for owner, row in table["infos"].items():
            _key(owner)
            if owner not in characters or not owner.startswith("char_"):
                raise ValueError("角色形态缺少主干员")
            if not isinstance(row, dict) or set(row) != {"tmplIds", "default"}:
                raise ValueError("角色形态分组声明不完整")
            members = row["tmplIds"]
            if not isinstance(members, list) or not members or owner not in members:
                raise ValueError("角色形态分组没有主形态")
            for member in members:
                _key(member)
                if (member in owners or not member.startswith("char_")
                        or (member != owner and (member not in patches or member in characters))):
                    raise ValueError("角色形态分组重复、跨组或引用缺失")
                owners[member] = owner
            default = _key(row["default"])
            if default not in members:
                raise ValueError("角色形态默认项不属于此分组")
            groups[owner] = PatchGroup(owner, tuple(members), default)
        if set(patches) != set(owners) - set(groups):
            raise ValueError("角色形态定义存在未索引条目或覆盖主角色")
        if set(table["unlockConds"]) != set(patches):
            raise ValueError("角色形态解锁条件与附加形态不匹配")
        for ident, row in table["unlockConds"].items():
            if (not isinstance(row, dict) or set(row) != {"conds"}
                    or not isinstance(row["conds"], list) or not row["conds"]):
                raise ValueError("角色形态解锁规则缺失或空规则尚未验证")
            parsed = []
            for condition in row["conds"]:
                if not isinstance(condition, dict) or set(condition) != {"stageId", "completeState", "unlockTs"}:
                    raise ValueError("角色形态含未知或缺少的解锁规则")
                stage = _key(condition["stageId"])
                if stage not in stages:
                    raise ValueError("角色形态引用不存在的解锁关卡")
                try:
                    stars = required_stars(condition["completeState"])
                except ValueError as error:
                    raise ValueError("角色形态通关要求尚未适配") from error
                parsed.append(PatchCondition(stage, stars, _integer(condition["unlockTs"], maximum=2**63 - 1)))
            conditions[ident] = tuple(parsed)
        if set(table["patchDetailInfoList"]) != set(owners):
            raise ValueError("角色形态展示索引不完整")
        for ident, row in table["patchDetailInfoList"].items():
            if (not isinstance(row, dict) or set(row) != {"patchId", "sortId", "transSortId", "infoParam"}
                    or row["patchId"] != ident or type(row["infoParam"]) is not str
                    or len(row["infoParam"]) > 1024):
                raise ValueError("角色形态展示条目非法")
            details[ident] = PatchDetail(ident, _integer(row["sortId"]), _integer(row["transSortId"]), row["infoParam"])
        for character in patches.values():
            self._validate_character(character, skills, items)
        self.groups = MappingProxyType(groups)
        self.owners = MappingProxyType(owners)
        self.conditions = MappingProxyType(conditions)
        self.details = MappingProxyType(details)
        # Callers receive copies; a new state cannot mutate a frozen rule source.
        self._definitions = deepcopy({ident: characters[ident] for ident in groups} | patches)

    @staticmethod
    def _validate_character(character, skills, items):
        if (not isinstance(character, dict) or not isinstance(character.get("rarity"), str) or not character["rarity"]
                or not isinstance(character.get("phases"), list) or not character["phases"]
                or not isinstance(character.get("skills"), list)):
            raise ValueError("角色形态成长或技能结构不完整")
        for skill in character["skills"]:
            if not isinstance(skill, dict) or _key(skill.get("skillId")) not in skills:
                raise ValueError("角色形态技能引用不存在")
            requirements = skill.get("levelUpCostCond")
            if requirements is not None:
                if not isinstance(requirements, list):
                    raise ValueError("角色形态专精条件结构非法")
                for requirement in requirements:
                    if not isinstance(requirement, dict):
                        raise ValueError("角色形态专精条件结构非法")
                    CharacterPatchCatalog._costs(requirement.get("levelUpCost"), items)
        if "allSkillLvlup" in character:
            if not isinstance(character["allSkillLvlup"], list):
                raise ValueError("角色形态通用技能成长结构非法")
            for requirement in character["allSkillLvlup"]:
                if not isinstance(requirement, dict):
                    raise ValueError("角色形态通用技能成长结构非法")
                CharacterPatchCatalog._costs(requirement.get("lvlUpCost"), items)
        for phase in character["phases"]:
            if not isinstance(phase, dict):
                raise ValueError("角色形态精英阶段非法")
            _integer(phase.get("maxLevel"), 1, 100)
            CharacterPatchCatalog._costs(phase.get("evolveCost"), items)

    @staticmethod
    def _costs(costs, items):
        # Preserve null in the definition; a consumer must not turn it into free.
        if costs is not None and not isinstance(costs, list):
            raise ValueError("角色形态材料规则非法")
        for cost in costs or []:
            if not isinstance(cost, dict) or _key(cost.get("id")) not in items:
                raise ValueError("角色形态材料引用不存在")
            _integer(cost.get("count"))

    def character(self, owner, template):
        _key(owner)
        _key(template)
        if self.owners.get(template) != owner:
            raise ValueError("角色形态不属于该干员")
        return deepcopy(self._definitions[template])

    def profession(self, owner, template):
        """Read an immutable scalar with the same ownership checks as character."""
        _key(owner)
        _key(template)
        if self.owners.get(template) != owner:
            raise ValueError("角色形态不属于该干员")
        return self._definitions[template]["profession"]
