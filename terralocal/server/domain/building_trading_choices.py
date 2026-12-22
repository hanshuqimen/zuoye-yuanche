"""Versioned, per-facility game choices using the standard library.

This is a local game policy, not the official server's random algorithm or an
authentication primitive. It stores a bounded structural state, never pickle.
"""
import base64
import binascii
import random
import re
import struct
from dataclasses import dataclass

from terralocal.server.domain.errors import DomainError

SCHEMA = 'stdlib-game-random-v3-randrange100-v1'
MAX_COUNT = 9_223_372_036_854_775_807
MAX_PREVIEW = 10_001
STATE_WORDS = 625
PAYLOAD_BYTES = STATE_WORDS * 4
PAYLOAD_CHARACTERS = 4 * ((PAYLOAD_BYTES + 2) // 3)


def _bad():
    return DomainError('BUILDING_TRADING_CHOICE_STATE', '贸易选择来源、结构或版本不匹配', 503)


@dataclass(frozen=True)
class State:
    payload: str
    draws: int


def _count(value, maximum=MAX_COUNT):
    if type(value) is not int or not 0 <= value <= maximum:
        raise _bad()
    return value


def _encode(rng, count):
    version, words, gaussian = rng.getstate()
    if version != 3 or len(words) != STATE_WORDS or gaussian is not None:
        raise _bad()
    return State(base64.b64encode(struct.pack('<625I', *words)).decode('ascii'), _count(count))


def _decode(state):
    if (type(state) is not State or type(state.payload) is not str
            or len(state.payload) != PAYLOAD_CHARACTERS):
        raise _bad()
    _count(state.draws)
    try:
        raw = base64.b64decode(state.payload, validate=True)
        if len(raw) != PAYLOAD_BYTES or base64.b64encode(raw).decode('ascii') != state.payload:
            raise _bad()
        words = struct.unpack('<625I', raw)
        if words[-1] > 624:
            raise _bad()
        rng = random.Random(0)
        rng.setstate((3, words, None))
        return rng
    except (ValueError, TypeError, OverflowError, struct.error, binascii.Error) as error:
        raise _bad() from error


def create(seed):
    """Caller must bind an explicit local 256-bit seed to an adoption record."""
    if type(seed) is not str or re.fullmatch('[0-9a-f]{64}', seed) is None:
        raise _bad()
    return _encode(random.Random(int(seed, 16)), 0)


def peek(state, count):
    count = _count(count, MAX_PREVIEW)
    rng = _decode(state)
    if state.draws + count > MAX_COUNT:
        raise _bad()
    return tuple(rng.randrange(100) for _ in range(count))


def consume(state, count):
    count = _count(count, MAX_PREVIEW)
    rng = _decode(state)
    if state.draws + count > MAX_COUNT:
        raise _bad()
    if not count:
        return state
    for _ in range(count):
        rng.randrange(100)
    return _encode(rng, state.draws + count)


def pack(state):
    _decode(state)
    return {'schema': SCHEMA, 'payload': state.payload, 'draws': state.draws}


def unpack(raw):
    if type(raw) is not dict or set(raw) != {'schema', 'payload', 'draws'} or raw['schema'] != SCHEMA:
        raise _bad()
    state = State(raw['payload'], raw['draws'])
    _decode(state)
    return state
