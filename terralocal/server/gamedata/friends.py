"""Version-bound friend limits; numeric wire mappings have separate evidence."""

from dataclasses import dataclass

from terralocal.server.gamedata.repository import fingerprint

POLICY = 'local-friend-lifecycle-v1'
KEYS = ('baseMaxFriendNum', 'requestSameFriendCD', 'maxStarFriendNum', 'friendStarEditTrackTs')


@dataclass(frozen=True)
class Rules:
    data_hash: str
    hash: str
    base_limit: int
    cooldown: int
    star_limit: int
    star_track_ts: int


def rules(data):
    if data is None:
        return None
    values = data.constants
    if any(key not in values for key in KEYS):
        return None
    selected = {key: values[key] for key in KEYS}
    if (any(type(value) is not int or not 0 <= value < 2**63 for value in selected.values())
            or not 1 <= selected['baseMaxFriendNum'] <= 10000
            or not 0 <= selected['maxStarFriendNum'] <= selected['baseMaxFriendNum']):
        raise ValueError('好友容量、冷却或星标规则无效')
    return Rules(data.manifest['hash'], fingerprint({'policy': POLICY, **selected}),
        selected['baseMaxFriendNum'], selected['requestSameFriendCD'],
        selected['maxStarFriendNum'], selected['friendStarEditTrackTs'])
