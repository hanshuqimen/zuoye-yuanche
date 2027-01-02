"""Reuse an exact zero-time fixed point already calculated by this one replay.

Evidence contains every typed frame/state value, never a digest or version.
It has no lifetime outside the current transition; lookups invalidate it.
The ordinary normal-form calculation remains the fallback for every miss.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from fractions import Fraction

from terralocal.server.domain.validation_memo import _state_key

_ACTIVE = ContextVar('building_zero_normalization_evidence', default=None)


def _key(frame, production):
    return _state_key({'frame': frame, 'production': production}, ignore_aliases=True)


class Evidence:
    def __init__(self, data):
        self.data = data
        self.fixed_point = None
        self._generation = object()

    def invalidate(self):
        self.fixed_point = None
        self._generation = object()

    def reader(self, get):
        if get is None:
            return None
        def checked(*args, **kwargs):
            self.invalidate()
            return get(*args, **kwargs)
        return checked

    def matches(self, data, frame, production):
        if _ACTIVE.get() is not self or data is not self.data or self.fixed_point is None:
            return False
        current = _key(frame, production)
        return current is not None and current == self.fixed_point


@contextmanager
def capture(data):
    parent = _ACTIVE.get()
    if parent is not None:
        parent.invalidate()
    evidence = Evidence(data)
    token = _ACTIVE.set(evidence)
    try:
        yield evidence
    finally:
        evidence.fixed_point = None
        _ACTIVE.reset(token)
        if parent is not None:
            parent.invalidate()


def begin(data, frame, production, seconds):
    evidence = _ACTIVE.get()
    if evidence is None:
        return None
    evidence.invalidate()
    if data is not evidence.data or type(seconds) not in (int, Fraction) or seconds != 0:
        return None
    key = _key(frame, production)
    return (evidence, evidence._generation, key) if key is not None else None


def finish(ticket, result):
    if ticket is not None:
        evidence, generation, before = ticket
        if _ACTIVE.get() is evidence and evidence._generation is generation:
            after = _key(result.frame, result.production)
            evidence.fixed_point = before if after is not None and before == after else None
    return result
