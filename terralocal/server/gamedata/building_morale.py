"""Frozen inputs for base morale; worker skill effects are composed separately."""
import copy

from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'base-morale-inputs-v1'


class MoraleRules:
    def __init__(self, table, staff):
        try:
            self.data_hash = staff.data_hash
            self.characters = copy.deepcopy(staff.characters)
            self.capacities = copy.deepcopy(staff.rooms)
            self.display_factor = staff.display_factor
            self.comfort_factor = staff.comfort_factor
            self.control_cost = staff.control_cost
            self.team_cost = copy.deepcopy(staff.team_cost)
            self.dorm_recovery = list(staff.dorm_recovery)
            self.tired_threshold = staff.tired_threshold
            self.room_limits = {kind: table['rooms'][kind]['maxCount'] for kind in self.capacities}
            self.comfort_limits = [row['decorationLimit'] for row in table['dormData']['phases']]
            self.global_comfort_limit = table['comfortLimit']
            if (type(self.global_comfort_limit) is not int or self.global_comfort_limit < 1
                    or len(self.comfort_limits) != len(self.dorm_recovery)
                    or any(type(n) is not int or not 1 <= n <= self.global_comfort_limit for n in self.comfort_limits)
                    or any(type(n) is not int or n == 0 or n < -1 for n in self.room_limits.values())):
                raise ValueError('基础心情房间数量或氛围上限不匹配')
            self.hash = fingerprint({'schema': SCHEMA, 'data_hash': self.data_hash, 'staff_catalog_hash': staff.hash,
                'characters': self.characters, 'capacities': self.capacities, 'room_limits': self.room_limits,
                'display_factor': self.display_factor, 'comfort_factor': self.comfort_factor,
                'control_cost': self.control_cost, 'team_cost': self.team_cost,
                'dorm_recovery': self.dorm_recovery, 'comfort_limits': self.comfort_limits,
                'global_comfort_limit': self.global_comfort_limit, 'tired_threshold': self.tired_threshold,
                'scope': 'base-only', 'fatigue': 'ap-above-data-threshold',
                'wire_rounding_reference': 'nearest-ties-towards-positive-infinity'})
        except (KeyError, TypeError, AttributeError, IndexError) as error:
            raise ValueError('基础心情缺少匹配的房间、干员或显示单位') from error


def catalog(data):
    source = getattr(data, 'building_staff_catalog', None) if data is not None else None
    return MoraleRules(data.table('building_data'), source) if source is not None else None
