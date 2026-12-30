"""Authored complete carry rules; no client, file fingerprints or game resources."""

from dataclasses import replace
from fractions import Fraction
from uuid import UUID

from training_skills_fixture import add, groups, instructor, tables
from training_skills_fixture import data as ordinary_data

from terralocal.server.domain.building_training_carry import Lesson, Pair
from terralocal.server.gamedata.building_training_carry import CarryCatalog
from terralocal.server.gamedata.building_training_skills import ALL

TEXT = "进驻训练室单次协助一名干员训练时长达5小时，则该名干员下次训练所需时间-50%（任意一方离开训练室时，效果消失）"


def values():
    source = tables()
    add(source, "carry", TEXT, ALL, 0)
    add(source, "other-carry", TEXT, ALL, 0)
    groups(source, [("universal", 0, 1)], [("carry", 2, 1)])
    groups(source, [("universal", 0, 1)], [("other-carry", 2, 1)], char="caster")
    return source


def data(source=None):
    ordinary = ordinary_data(values() if source is None else source)
    ordinary.carry = CarryCatalog(ordinary.catalog)
    return ordinary


def pair(**changes):
    return replace(Pair("training", "1", "2", "teacher", 2, 1, "carry"), **changes)


def lesson(index=1, *, trainee="2", work=28800):
    return Lesson(str(UUID(int=index)), trainee, Fraction(work))


__all__ = ["TEXT", "data", "instructor", "lesson", "pair", "values"]
