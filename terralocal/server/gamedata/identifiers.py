"""Selected frozen identifier grammar, not ownership or unlock qualification."""

import re

_SKILL = re.compile(r"[A-Za-z0-9_-]+(?:\[[0-9]+\])?")


def is_skill_identifier(value):
    # Shared skill variants retain their bracketed suffix in the game tables
    # and runtime counter keys. Never strip it or merge distinct variants.
    return type(value) is str and 1 <= len(value) <= 128 and _SKILL.fullmatch(value) is not None
