"""Clear charging inputs; facility count does not multiply the global base rate."""
from fractions import Fraction

from terralocal.server.gamedata.repository import fingerprint

SCHEMA = 'building-power-charging-inputs-v1'
SOURCE = 'https://prts.wiki/w/%E5%8F%91%E7%94%B5%E7%AB%99'
POLICY = {'base': 'one-global-charging-rate', 'ordinary_modifiers': 'additive',
          'worker_bonus': 'working-and-above-matched-tired-threshold',
          'capacity': 'discard-whole-overflow-preserve-fractional-phase',
          'native_consumption_verified': False}


class PowerRules:
    def __init__(self, table, *, data_hash):
        try:
            power = table['powerData']
            seconds = table['laborRecoverTime']
            rooms = table['rooms']['POWER']['phases']
            if (type(data_hash) is not str or not data_hash or type(power) is not dict
                    or set(power) != {'basicSpeedBuff', 'phases'} or power['phases'] is not None
                    or type(seconds) is not int or not 1 <= seconds <= 2_000_000_000
                    or type(rooms) is not list or not 1 <= len(rooms) <= 32):
                raise ValueError('无人机充能输入缺少匹配的基础周期或房间阶段')
            raw = power['basicSpeedBuff']
            if type(raw) not in (int, float):
                raise ValueError('发电站基础进驻加成必须为数据数值')
            speed = Fraction(str(raw))
            capacities = tuple(row['maxStationedNum'] for row in rooms)
            if (not 0 <= speed <= 1000 or any(type(n) is not int or not 1 <= n <= 128 for n in capacities)):
                raise ValueError('发电站基础加成或进驻容量越界')
            self.data_hash, self.recovery_seconds = data_hash, seconds
            self.worker_speed, self.capacities = speed, capacities
            self.hash = fingerprint(self.definition())
        except (KeyError, TypeError, AttributeError, ZeroDivisionError, OverflowError) as error:
            raise ValueError('发电站充能缺少匹配的明文输入') from error

    def definition(self):
        return {'schema': SCHEMA, 'data_hash': self.data_hash, 'recovery_seconds': self.recovery_seconds,
                'worker_speed': {'numerator': self.worker_speed.numerator, 'denominator': self.worker_speed.denominator},
                'capacities': list(self.capacities), 'policy': dict(POLICY), 'source': SOURCE}


def validate_table(table, *, data_hash='validation-only'):
    if type(table) is not dict or 'powerData' not in table:
        return None
    return PowerRules(table, data_hash=data_hash)


def catalog(data):
    if data is None or getattr(data, 'construction_catalog', None) is None:
        return None
    return validate_table(data.table('building_data'), data_hash=data.manifest['hash'])
