"""Authored term groups on the existing exact joint training clock."""
from training_clock_fixture import attach, data, frame, station
from training_skills_fixture import ALL

from terralocal.server.domain import building_training_clock as training
from terralocal.server.gamedata.building_training_carry import CarryCatalog
from terralocal.server.gamedata.building_training_groups import TrainingGroupCatalog

TEXT = ("进驻训练室协助位时，基建内（不包含副手及活动室使用者）每名"
    "<$authored.group><@cc.kw>同伴</></>干员为当前干员的专精技能训练速度+10%（最多生效2名）")


def prepared(*, extra_cost=False, first=260, carry=False):
    from training_carry_fixture import TEXT as CARRY_TEXT

    subject = data(text=TEXT.replace("时，", "时，心情每小时消耗+1，", 1) if extra_cost else TEXT,
        efficiency=0, other_skills=[("TRAINING", CARRY_TEXT, list(ALL))] if carry else ())
    for ident, row in subject.characters.items():
        row.update(name={"char_synthetic": "导师", "char_other": "学员", "char_staff_third": "同伴"}.get(ident, "Authored " + ident),
            isNotObtainable=False)
        for skill in row["skills"]:
            skill["levelUpCostCond"][0]["lvlUpTime"] = first
    attach(subject, subject.raw_tables)
    subject.building_training_group_catalog = TrainingGroupCatalog(subject.building_training_skill_catalog,
        {"authored.group": {"termId": "authored.group", "termName": "同伴", "description": "包含以下干员\n导师、同伴"}},
        subject.characters)
    if carry:
        subject.building_training_carry_catalog = CarryCatalog(subject.building_training_skill_catalog)
    current = frame(ap=(86400, 123, 86400))
    current["rooms"]["rest"] = {"kind": "DORMITORY", "level": 1, "status": "REST", "comfort": 0}
    members = {ident: {"char_id": worker["char_id"], **subject.qualifications[ident]}
        for ident, worker in current["workers"].items()}
    plan = training.enable_groups(subject, station(remaining=first))
    return subject, current, members, plan
