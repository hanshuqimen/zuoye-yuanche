"""Frozen season/mode references and complete LOCAL training source bindings.

This catalog grants no account unlock, rewards or battle completion. Ordinary
solo/multi modes retain their uncompiled prerequisite text and need consumers.
"""

import json
from dataclasses import dataclass
from types import MappingProxyType

from terralocal.server.domain.clock import MAX_TIMESTAMP
from terralocal.server.domain.errors import DomainError
from terralocal.server.gamedata.repository import fingerprint
from terralocal.server.json_values import same_json_value

SCHEMA = "autochess-season-source-v1"
PLAN_SCHEMA = "autochess-local-training-source-v1"
POLICY = {
    "scope": "frozen-season-metadata-and-local-training-source-only",
    "training_rewards": "none",
    "training_band_unlock": False,
    "account_eligibility": "external",
    "completion": "external-paid-or-free-session-provenance-required",
    "other_modes": "no-unlock-count-or-prerequisite-operator-inferred",
    "source_window": "shared-activity-start-inclusive-end-exclusive",
    "version_identity": "dictionary-key-preserved-null-value-not-replaced",
    "native_routes_verified": False,
}
TRAINING_EFFECTS = ("·仅可使用预置的调配干员", "·无奖励", "·无法用于解锁策略")


def _id(value, limit=128):
    if (
        type(value) is not str
        or not 1 <= len(value) <= limit
        or value.strip() != value
        or any(c.isspace() for c in value)
    ):
        raise ValueError("卫戍来源标识为空或包含未支持空白")
    return value


def _int(value, low=0, high=MAX_TIMESTAMP):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("卫戍来源整数或时刻超出范围")
    return value


def _mapping(value):
    if type(value) is not dict or not value:
        raise ValueError("卫戍来源需要非空对象")
    return value


@dataclass(frozen=True)
class Mode:
    id: str
    kind: str
    difficulty: str
    start: int
    prerequisite_keys: tuple[str, ...]
    prerequisite_source: str | None
    unlock_text: str | None


@dataclass(frozen=True)
class Template:
    level_id: str
    boss_id: str | None
    special_prepare: bool

    def definition(self):
        return {"levelId": self.level_id, "bossId": self.boss_id, "isSpPrepare": self.special_prepare}


@dataclass(frozen=True)
class Npc:
    id: str
    char_id: str
    band_id: str
    medal_count: int
    card_skin_id: str

    def definition(self):
        return {
            "npcId": self.id,
            "charId": self.char_id,
            "bandId": self.band_id,
            "medalCount": self.medal_count,
            "nameCardSkinId": self.card_skin_id,
        }


@dataclass(frozen=True)
class Training:
    mode_id: str
    stage_id: str
    band_id: str
    boss_id: str
    initial_hp: int
    deck_limit: int
    battle_limit: int
    rounds: tuple[tuple[int, tuple[Template, ...]], ...]
    npcs: tuple[Npc, ...]

    def definition(self):
        return {
            "mode_id": self.mode_id,
            "stage_id": self.stage_id,
            "band_id": self.band_id,
            "boss_id": self.boss_id,
            "initial_hp": self.initial_hp,
            "deck_limit": self.deck_limit,
            "battle_limit": self.battle_limit,
            "rounds": [
                {"round": number, "templates": [row.definition() for row in templates]}
                for number, templates in self.rounds
            ],
            "npcs": [row.definition() for row in self.npcs],
            "currency_rewards": False,
            "band_unlock": False,
        }


@dataclass(frozen=True)
class Season:
    id: str
    start: int
    end: int
    reward_end: int
    modes: object
    training: Training
    versions: tuple[str, ...]


@dataclass(frozen=True, init=False)
class AutoChessCatalog:
    data_hash: str
    hash: str
    seasons: object
    unsupported_activities: frozenset[str]
    _definition: str

    def __init__(self, activity, characters, *, data_hash):
        _id(data_hash)
        basic = _mapping(activity["basicInfo"])
        rows = _mapping(activity["activity"]["AUTOCHESS_SEASON"])
        versions = _mapping(activity["autoChessData"]["versionInfoDict"])
        grouped = {ident: [] for ident in rows}
        for key, row in versions.items():
            _id(key)
            if type(row) is not dict or row.get("activityId") not in rows or row.get("versionId") is not None:
                raise ValueError("卫戍版本键、赛季引用或非空版本值尚未匹配")
            grouped[row["activityId"]].append((_int(row["startTime"]), key))
        compiled, sources = {}, {}
        for ident, raw in rows.items():
            _id(ident)
            info = basic.get(ident)
            if type(info) is not dict or info.get("id") != ident or info.get("type") != "AUTOCHESS_SEASON":
                raise ValueError("卫戍赛季身份或活动类型不同")
            start, end, reward_end = (_int(info[key]) for key in ("startTime", "endTime", "rewardEndTime"))
            if not start < end <= reward_end:
                raise ValueError("卫戍活动与奖励窗口不一致")
            modes_raw, modes = _mapping(raw["modeDataDict"]), {}
            for key, row in modes_raw.items():
                _id(key)
                if row.get("modeId") != key or row.get("modeType") not in {"LOCAL", "SINGLE", "MULTI"}:
                    raise ValueError("卫戍模式主键或类型不同")
                at = _int(row["startTime"])
                if not start <= at < end:
                    raise ValueError("卫戍模式开放时间不在本季")
                prerequisite = row["preposedMode"]
                if prerequisite is not None and type(prerequisite) is not str:
                    raise ValueError("卫戍前置模式必须保留明确字符串或null")
                keys = tuple(_id(key) for key in prerequisite.split(";")) if prerequisite is not None else ()
                if any(value not in modes_raw or value == key for value in keys):
                    raise ValueError("卫戍模式前置引用缺失或自引用")
                text = row["unlockText"]
                if text is not None and type(text) is not str:
                    raise ValueError("卫戍解锁文本格式不同")
                modes[key] = Mode(
                    key, row["modeType"], _id(row["modeDifficulty"]), at, keys, prerequisite, text
                )
            const = _mapping(raw["constData"])
            mode_id, stage_id = _id(const["trainingModeId"]), _id(const["trStageId"])
            mode = modes.get(mode_id)
            selected = modes_raw.get(mode_id)
            if (
                mode is None
                or mode.kind != "LOCAL"
                or mode.difficulty != "TRAINING"
                or mode.prerequisite_source is not None
                or mode.unlock_text is not None
                or selected.get("effectDescList") != list(TRAINING_EFFECTS)
                or sum(row.kind == "LOCAL" for row in modes.values()) != 1
            ):
                raise ValueError("LOCAL入门训练仍有未支持的完整条件")
            terrain = raw["stageDatasDict"][stage_id]
            if (
                type(terrain) is not dict
                or terrain.get("stageId") != stage_id
                or type(terrain.get("mode")) is not list
                or mode_id not in terrain["mode"]
                or any(value not in modes_raw for value in terrain["mode"])
            ):
                raise ValueError("卫戍训练地形与模式引用不同")
            _int(terrain["weight"], 1, 2_000_000_000)
            band_id, boss_id = _id(const["trstageBandId"]), _id(const["trstageBossId"])
            band = raw["bandDataListDict"][band_id]
            boss = raw["bossInfoDict"][boss_id]
            if (
                band.get("bandId") != band_id
                or type(band.get("modeTypeList")) is not list
                or "LOCAL" not in band["modeTypeList"]
                or boss.get("bossId") != boss_id
                or band.get("effectId") not in raw["effectInfoDataDict"]
            ):
                raise ValueError("卫戍固定策略、效果或领袖来源缺失")
            initial_hp = _int(band["totalHp"], 1, 2_000_000_000)
            deck, battle = _int(const["maxDeckChessCnt"], 1, 100), _int(const["maxBattleChessCnt"], 1, 100)
            if battle > deck:
                raise ValueError("卫戍战场上限超过已匹配备战区")
            schedule = _mapping(raw["battleDataDict"][mode_id])
            numbers = []
            for key in schedule:
                if type(key) is not str or not key.isascii() or not key.isdigit() or str(int(key)) != key:
                    raise ValueError("卫戍轮次主键不是规范正整数")
                numbers.append(_int(int(key), 1, 64))
            if sorted(numbers) != list(range(1, len(numbers) + 1)):
                raise ValueError("卫戍训练轮次不连续")
            rounds = []
            for number in sorted(numbers):
                choices = schedule[str(number)]
                if type(choices) is not list or not choices or len(choices) > 128:
                    raise ValueError("卫戍训练波次候选为空或过长")
                templates = []
                for row in choices:
                    if type(row) is not dict or set(row) != {"levelId", "bossId", "isSpPrepare"}:
                        raise ValueError("卫戍训练波次包含未知完整条件")
                    level = _id(row["levelId"], 512)
                    if (
                        not level.startswith("Activities/")
                        or "\\" in level
                        or any(part in {"", ".", ".."} for part in level.split("/"))
                    ):
                        raise ValueError("卫戍训练关卡资源引用不是已支持相对路径")
                    if (
                        row["bossId"] is not None
                        and row["bossId"] not in raw["bossInfoDict"]
                        or type(row["isSpPrepare"]) is not bool
                    ):
                        raise ValueError("卫戍训练领袖或特殊准备字段不同")
                    templates.append(Template(level, row["bossId"], row["isSpPrepare"]))
                rounds.append((number, tuple(templates)))
            if not any(value.boss_id == boss_id for _, choices in rounds for value in choices):
                raise ValueError("卫戍固定领袖没有训练轮次来源")
            npc_rows = raw["trainingNpcList"]
            if type(npc_rows) is not list or not npc_rows or len(npc_rows) > 16:
                raise ValueError("卫戍训练NPC目录为空或过长")
            npcs = []
            for row in npc_rows:
                if type(row) is not dict or set(row) != {
                    "npcId",
                    "bandId",
                    "charId",
                    "medalCount",
                    "nameCardSkinId",
                }:
                    raise ValueError("卫戍NPC还有未知完整条件")
                if row["charId"] not in characters or row["bandId"] not in raw["bandDataListDict"]:
                    raise ValueError("卫戍NPC角色或策略引用缺失")
                npcs.append(
                    Npc(
                        _id(row["npcId"]),
                        _id(row["charId"]),
                        _id(row["bandId"]),
                        _int(row["medalCount"], 0, 2_000_000_000),
                        _id(row["nameCardSkinId"]),
                    )
                )
            if len({row.id for row in npcs}) != len(npcs):
                raise ValueError("卫戍NPC身份重复")
            entries = sorted(grouped[ident])
            if (
                not entries
                or any(not start <= at < end for at, _ in entries)
                or len({at for at, _ in entries}) != len(entries)
            ):
                raise ValueError("卫戍版本窗口缺失、重复或跨赛季")
            training = Training(
                mode_id, stage_id, band_id, boss_id, initial_hp, deck, battle, tuple(rounds), tuple(npcs)
            )
            compiled[ident] = Season(
                ident,
                start,
                end,
                reward_end,
                MappingProxyType(modes),
                training,
                tuple(key for _, key in entries),
            )
            sources[ident] = {
                "basic": info,
                "modes": modes_raw,
                "const": const,
                "terrain": terrain,
                "band": band,
                "boss": boss,
                "rounds": schedule,
                "npcs": npc_rows,
            }
        definition = {
            "schema": SCHEMA,
            "data_hash": data_hash,
            "sources": sources,
            "versions": versions,
            "policy": POLICY,
        }
        encoded = json.dumps(definition, ensure_ascii=False, sort_keys=True, allow_nan=False)
        unsupported = frozenset(
            key
            for key, value in basic.items()
            if type(value) is dict
            and type(value.get("type")) is str
            and value["type"].startswith("AUTOCHESS")
            and key not in compiled
        )
        for key, value in {
            "data_hash": data_hash,
            "hash": fingerprint(json.loads(encoded)),
            "seasons": MappingProxyType(compiled),
            "unsupported_activities": unsupported,
            "_definition": encoded,
        }.items():
            object.__setattr__(self, key, value)

    def definition(self):
        return json.loads(self._definition)

    def season(self, activity_id):
        if type(activity_id) is not str or activity_id not in self.seasons:
            if type(activity_id) is str and activity_id in self.unsupported_activities:
                raise DomainError("AUTOCHESS_VARIANT_UNSUPPORTED", "该卫戍变体缺少独立来源与消费者", 501)
            raise DomainError("AUTOCHESS_SEASON_UNKNOWN", "卫戍赛季不在匹配来源中", 404)
        return self.seasons[activity_id]

    def training_plan(self, activity_id, stage_id):
        season = self.season(activity_id)
        if type(stage_id) is not str or stage_id != season.training.stage_id:
            raise DomainError("AUTOCHESS_TRAINING_STAGE", "入门协议需要本赛季明确的训练地形", 409)
        return {
            "schema": PLAN_SCHEMA,
            "data_hash": self.data_hash,
            "catalog_hash": self.hash,
            "activity_id": activity_id,
            "start": season.modes[season.training.mode_id].start,
            "end": season.end,
            **season.training.definition(),
        }

    def training_at(self, activity_id, stage_id, at):
        if type(at) is not int or not 0 <= at <= MAX_TIMESTAMP:
            raise DomainError("AUTOCHESS_SOURCE_TIME", "卫戍准入需要明确的有效整数时刻", 409)
        plan = self.training_plan(activity_id, stage_id)
        if not plan["start"] <= at < plan["end"]:
            raise DomainError(
                "AUTOCHESS_SEASON_CLOSED", "卫戍赛季未开放或已结束，奖励窗口不能代替游玩窗口", 409
            )
        return plan

    def load_training_plan(self, value):
        try:
            if type(value) is not dict:
                raise ValueError("训练来源不是对象")
            expected = self.training_plan(value["activity_id"], value["stage_id"])
            if not same_json_value(value, expected):
                raise ValueError("训练来源与完整匹配目录不一致")
            return expected
        except (DomainError, KeyError, TypeError, ValueError, AttributeError) as error:
            raise DomainError("AUTOCHESS_TRAINING_SOURCE", "卫戍训练来源或版本不匹配", 503) from error


def validate_table(activity, characters):
    if type(activity) is not dict or type(activity.get("activity", {})) is not dict:
        raise ValueError("卫戍活动表或分组不是对象")
    if "AUTOCHESS_SEASON" not in activity.get("activity", {}):
        return None
    try:
        return AutoChessCatalog(activity, characters, data_hash="autochess-structural-preflight")
    except (DomainError, KeyError, TypeError, AttributeError) as error:
        raise ValueError("卫戍赛季或LOCAL训练缺少匹配字段/引用") from error


def catalog(data):
    if data is None or "activity_table" not in data.manifest["tables"]:
        return None
    activity = data.table("activity_table")
    if type(activity.get("activity", {})) is dict and "AUTOCHESS_SEASON" not in activity.get("activity", {}):
        return None
    try:
        return AutoChessCatalog(activity, data.characters, data_hash=data.manifest["hash"])
    except (DomainError, KeyError, TypeError, AttributeError) as error:
        raise ValueError("卫戍赛季或LOCAL训练缺少匹配字段/引用") from error
