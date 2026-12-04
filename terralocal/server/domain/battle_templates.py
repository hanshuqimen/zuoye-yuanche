"""Explicit owned character forms and immutable versioned battle evidence.

The role-page selector is never the authority for a saved squad or replay.
Historic form snapshots keep their original growth, skin and specialization;
new playback resolves today's growth for the recorded, still-owned form.
"""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from types import SimpleNamespace

from sqlalchemy import select

from terralocal.server.domain import character_templates
from terralocal.server.domain.errors import DomainError
from terralocal.server.domain.operators import check_condition
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.persistence import models as m

POLICY = "owned-character-template-battle-v1"
KEY = "character_template_snapshot"
FIELDS = {"tmplId", "templateSnapshot"}


@dataclass(frozen=True)
class Skill:
    id: str
    unlocked: bool
    mastery: int

    def snapshot(self):
        return {"skillId": self.id, "specializeLevel": self.mastery}


@dataclass(frozen=True)
class CharacterForm:
    template_id: str | None
    skin_id: str
    default_skill: int
    skills: tuple[Skill, ...]

    def require_skill(self, index):
        if (type(index) is not int or (index not in range(len(self.skills)) if self.skills else index not in {-1, 0})
                or self.skills and not self.skills[index].unlocked):
            raise DomainError("SKILL_LOCKED", "所选形态技能尚未解锁", 409)


def _skin(data, owner, template_id, skin_id, phase):
    from terralocal.server.domain.skins import definition

    skin = definition(data, skin_id, char_id=owner)
    if template_id == owner:
        if skin["builtinPatchId"] is not None or skin["tmplId"] not in (None, owner):
            raise ValueError("主形态外观属于其它形态")
        if skin["builtinPhases"] and not any(p <= phase for p in skin["builtinPhases"]):
            raise ValueError("主形态外观尚未满足精英阶段")
    elif skin["builtinPatchId"] != template_id and skin["tmplId"] != template_id:
        raise ValueError("替换形态外观不匹配")
    return skin


def form(ctx, op, template_id=None):
    if op.account_id != ctx.account_id:
        raise DomainError("UNKNOWN_OPERATOR", "此账号不拥有该干员", 404)
    row = None
    if template_id is not None:
        if not character_templates.available(ctx.data):
            raise DomainError("CHARACTER_TEMPLATE_DATA_MISSING", "当前数据没有角色形态规则", 503)
        group = ctx.data.character_patches.groups.get(op.char_id)
        if group is None or template_id not in group.templates:
            raise DomainError("UNKNOWN_CHARACTER_TEMPLATE", "所选形态不属于该干员", 404)
        if template_id != op.char_id:
            row = ctx.session.get(m.OperatorTemplate, (op.id, template_id))
            if row is None:
                raise DomainError("CHARACTER_TEMPLATE_LOCKED", "尚未拥有记录所需的角色形态", 409)
            character_templates._validate(ctx.data, op, row, lambda ident: ctx.session.get(
                m.OwnedSkin, (ctx.account_id, ident)) is not None)
    skin_id, default = (row.skin_id, row.default_skill) if row else (op.skin, op.default_skill)
    if template_id is not None:
        try:
            skin = _skin(ctx.data, op.char_id, template_id, skin_id, op.evolve_phase)
            if not (skin["builtinPhases"] or skin["builtinPatchId"] or ctx.session.get(m.OwnedSkin, (ctx.account_id, skin_id))):
                raise ValueError("尚未拥有所选外观")
        except (DomainError, ValueError, KeyError, TypeError) as error:
            raise DomainError("INVALID_CHARACTER_TEMPLATE_STATE", "所选形态的外观保存无效，请保留存档", 503) from error
    progress = {row.skill_id: row for row in ctx.session.scalars(select(m.OperatorSkill).where(m.OperatorSkill.operator_id == op.id))}
    definition = ctx.data.character_template(op.char_id, template_id)
    skills = tuple(Skill(skill["skillId"], bool(check_condition(op, skill["unlockCond"])),
                         progress[skill["skillId"]].mastery if skill["skillId"] in progress else 0)
                   for skill in definition["skills"])
    return CharacterForm(template_id, skin_id, default, skills)


def snapshot(ctx, op, template_id, skill_index):
    resolved = form(ctx, op, template_id)
    resolved.require_skill(skill_index)
    return {"tmplId": template_id, "templateSnapshot": {
        "data_hash": ctx.data.manifest["hash"], "skinId": resolved.skin_id,
        "mainSkillLvl": op.skill_level, "potentialRank": op.potential, "favorPoint": op.trust,
        "skills": [skill.snapshot() for skill in resolved.skills]}}


def equipment_view(ctx, op, template_id=None):
    from terralocal.server.domain.modules import _validate

    scope = None if template_id in (None, op.char_id) else template_id
    equipment = {}
    for row in ctx.session.scalars(select(m.OperatorModule).where(m.OperatorModule.operator_id == op.id)):
        _validate(ctx.data, row, op)
        if ctx.data.modules.modules[row.module_id].template_id == scope:
            equipment[row.module_id] = {"locked": not row.unlocked, "level": row.level}
    return equipment


def verify_member(data, row):
    try:
        source = SimpleNamespace(squad_snapshot=[row], native_context=None)
        bind(source)
        validate(data, source)
    except (DomainError, ValueError, KeyError, TypeError) as error:
        raise DomainError("INVALID_TEMPLATE_BATTLE_STATE", "形态开战资料无法验证，未扣除资源", 503) from error


def has_form(row):
    return isinstance(row, dict) and bool(FIELDS & row.keys())


def bind(source):
    rows = [row for row in source.squad_snapshot if has_form(row)]
    if rows:
        hashes = {row["templateSnapshot"]["data_hash"] for row in rows}
        if len(hashes) != 1:
            raise ValueError("形态战斗的来源不唯一")
        source.native_context = {**(source.native_context or {}), KEY: {
            "policy": POLICY, "data_hash": hashes.pop(), "hash": fingerprint(source.squad_snapshot)}}


def validate(data, source):
    context, squad = source.native_context, source.squad_snapshot
    marker = context.get(KEY) if isinstance(context, dict) else None
    rows = [row for row in squad if has_form(row)] if isinstance(squad, list) else []
    if marker is None and not rows:
        return
    if (not character_templates.available(data) or not rows or not 1 <= len(squad) <= 12
            or any(type(row) is not dict or type(row.get("charInstId")) is not int or row["charInstId"] < 1 for row in squad)
            or len({row["charInstId"] for row in squad}) != len(squad)
            or marker != {"policy": POLICY, "data_hash": data.manifest["hash"], "hash": fingerprint(squad)}):
        raise ValueError("形态战斗快照缺少匹配的版本或完整编队绑定")
    for row in rows:
        if not FIELDS <= row.keys():
            raise ValueError("形态战斗快照字段缺失")
        owner, template = row["charId"], row["tmplId"]
        group = data.character_patches.groups.get(owner)
        if group is None or type(template) is not str or template not in group.templates:
            raise ValueError("形态战斗角色身份不匹配")
        definition = data.character_template(owner, template)
        phase, level = row["evolvePhase"], row["level"]
        if (type(row["charInstId"]) is not int or row["charInstId"] < 1
                or type(phase) is not int or phase not in range(len(definition["phases"]))
                or type(level) is not int or not 1 <= level <= definition["phases"][phase]["maxLevel"]):
            raise ValueError("形态战斗成长记录无效")
        value = row["templateSnapshot"]
        if (type(value) is not dict or set(value) != {"data_hash", "skinId", "mainSkillLvl", "potentialRank", "favorPoint", "skills"}
                or value["data_hash"] != data.manifest["hash"]
                or any(type(value[key]) is not int for key in ("mainSkillLvl", "potentialRank", "favorPoint"))
                or not 1 <= value["mainSkillLvl"] <= len(definition["allSkillLvlup"]) + 1
                or not 0 <= value["potentialRank"] <= definition["maxPotentialLevel"]
                or not 0 <= value["favorPoint"] < 2**31 or type(value["skills"]) is not list
                or len(value["skills"]) != len(definition["skills"])):
            raise ValueError("形态战斗共用成长或技能记录无效")
        _skin(data, owner, template, value["skinId"], phase)
        for skill, original in zip(value["skills"], definition["skills"], strict=True):
            if (type(skill) is not dict or set(skill) != {"skillId", "specializeLevel"}
                    or skill["skillId"] != original["skillId"] or type(skill["specializeLevel"]) is not int
                    or skill["specializeLevel"] not in range(4)):
                raise ValueError("形态战斗技能或专精来源无效")
        index, skills = row["skillIndex"], definition["skills"]
        if (type(index) is not int or (index not in range(len(skills)) if skills else index not in {-1, 0})
                or skills and not check_condition(SimpleNamespace(evolve_phase=phase, level=level), skills[index]["unlockCond"])):
            raise ValueError("形态战斗选择了未解锁技能")


def preflight(data, path):
    if not path.exists():
        return
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "battle_sessions" not in names:
                return
            columns = {row[1] for row in db.execute("PRAGMA table_info(battle_sessions)")}
            predicate = "squad_snapshot LIKE '%\"tmplId\"%' OR squad_snapshot LIKE '%\"templateSnapshot\"%'"
            if "native_context" not in columns:
                if db.execute("SELECT 1 FROM battle_sessions WHERE " + predicate).fetchone():
                    raise ValueError("形态战斗缺少开战上下文列")
                return
            for row in db.execute("SELECT * FROM battle_sessions WHERE " + predicate + " OR native_context LIKE '%\"" + KEY + "\"%'"):
                source = SimpleNamespace(squad_snapshot=json.loads(row["squad_snapshot"]), native_context=json.loads(row["native_context"]) if row["native_context"] else None)
                validate(data, source)
                for member in source.squad_snapshot:
                    if not has_form(member):
                        continue
                    op = db.execute("SELECT account_id,char_id FROM operators WHERE id=?", (member["charInstId"],)).fetchone()
                    if (op is None or op["account_id"] != row["account_id"] or op["char_id"] != member["charId"]
                            or db.execute("SELECT 1 FROM accounts WHERE id=?", (row["account_id"],)).fetchone() is None):
                        raise ValueError("形态战斗实例不属于当前账号")
                    if member["tmplId"] != op["char_id"] and db.execute(
                            "SELECT 1 FROM operator_templates WHERE operator_id=? AND template_id=? AND gamedata_hash=?",
                            (member["charInstId"], member["tmplId"], data.manifest["hash"])).fetchone() is None:
                        raise ValueError("形态战斗缺少所需已拥有形态")
    except (DomainError, sqlite3.DatabaseError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError("形态战斗存档无法验证；已保留原存档") from error
