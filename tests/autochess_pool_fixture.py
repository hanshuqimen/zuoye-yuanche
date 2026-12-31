"""Authored pool/roster source with real SQLite, auth and request receipts."""

import copy
from types import SimpleNamespace

from autochess_fixture import tables as training_tables
from autochess_native_fixture import ComponentRuntime

from terralocal.server.gamedata.autochess import AutoChessCatalog
from terralocal.server.gamedata.autochess_pool import AutoChessPoolCatalog
from terralocal.server.persistence import models as m


def tables():
    values = training_tables()
    characters = values["character_table"]
    skins, evolve = {}, {}
    for name in ("alpha", "beta", "missing"):
        char_id = "char_" + name
        characters[char_id] = {"isNotObtainable": False,
            "phases": [{"maxLevel": 50}, {"maxLevel": 55}, {"maxLevel": 90}],
            "skills": [{"skillId": "skill_" + name + str(index),
                "unlockCond": {"phase": "PHASE_" + str(index), "level": 1}} for index in (0, 1)]}
        skin_id = char_id + "#1"
        skins[skin_id] = {"skinId": skin_id, "charId": char_id, "isBuySkin": False,
            "tmplId": None, "displaySkin": {"skinName": None}}
        evolve[char_id] = {"0": skin_id}
    values["skin_table"] = {"charSkins": skins, "buildinEvolveMap": evolve, "buildinPatchMap": {}}
    activity = values["activity_table"]
    activity["autoChessData"]["cultivateEffectList"] = [
        {"evolvePhase": "PHASE_" + str(phase), "charLevel": level, "effectId": effect,
            "cultivateNum": number, "atkPer": bonus, "defPer": bonus, "hpPer": bonus}
        for phase, level, effect, number, bonus in ((2, 60, "effect_elite60", 2060, 10),
            (2, 1, "effect_elite", 2001, 5), (1, 1, "effect_promoted", 1001, 2), (0, 1, "effect_base", 1, 0))]
    for season in activity["activity"]["AUTOCHESS_SEASON"].values():
        season["charShopChessDatas"], season["charChessDataDict"], season["chessNormalIdLookupDict"] = {}, {}, {}
        for name, kind in (("alpha", "NORMAL"), ("beta", "NORMAL"), ("missing", "NORMAL"),
                ("preset", "PRESET"), ("diy", "DIY")):
            chess_id, golden = "piece_" + name, "gold_" + name
            char_id = None if kind == "DIY" else "char_" + (name if kind == "NORMAL" else "alpha")
            season["charShopChessDatas"][chess_id] = {"chessId": chess_id, "chessType": kind,
                "charId": char_id, "backupCharId": char_id, "tmplId": None, "backupTmplId": None,
                "backupCharPotRank": 0, "backupCharSkillIndex": 0, "backupCharUniEquipId": None,
                "chessLevel": 1, "defaultSkillIndex": 0 if kind == "DIY" else 1,
                "defaultUniEquipId": None if kind == "DIY" else "module_" + (name if kind == "NORMAL" else "alpha"),
                "goldenChessId": golden, "isHidden": False, "shopLevelSortId": -1 if kind == "DIY" else 1}
            for ident, is_gold in ((chess_id, False), (golden, True)):
                season["charChessDataDict"][ident] = {"chessId": ident, "isGolden": is_gold,
                    "upgradeChessId": None if is_gold else golden, "upgradeNum": 0 if is_gold else 3,
                    "status": {"evolvePhase": "PHASE_1", "charLevel": 55}}
                season["chessNormalIdLookupDict"][ident] = chess_id
    return values


def source(values=None):
    values = copy.deepcopy(values or tables())
    training = AutoChessCatalog(values["activity_table"], values["character_table"], data_hash="authored-pool-data")
    pool = AutoChessPoolCatalog(training, values["activity_table"], values["character_table"])
    return SimpleNamespace(autochess_catalog=training, autochess_pool_catalog=pool,
        manifest={"hash": "authored-pool-data", "tables": values}, characters=values["character_table"],
        table=values.__getitem__, character=lambda ident: values["character_table"][ident],
        character_template=lambda ident, template: values["character_table"][template or ident])


class PoolRuntime(ComponentRuntime):
    def __init__(self, path):
        super().__init__(path)
        self.data = source()
        with self.database.transaction() as session:
            for index, name in enumerate(("alpha", "beta"), 1):
                session.add(m.Operator(id=index, account_id=1, char_id="char_" + name,
                    skin="char_" + name + "#1", level=1, evolve_phase=0, potential=1, gained_at=100))

    def client(self):
        from terralocal.server.protocol.autochess_pool import router

        client = super().client()
        client.app.include_router(router(self))
        return client


def deployment(*names, skill=1, module=None):
    return {"piece_" + name: {"skillIndex": skill, "currentEquip": module} for name in names}
