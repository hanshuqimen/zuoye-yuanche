"""Authored initial OWN/BACK_UP/PRESET source; no client data or file digests."""

from autochess_pool_fixture import PoolRuntime, source
from autochess_pool_fixture import tables as pool_tables

from terralocal.server.gamedata.autochess_initial_pool import AutoChessInitialPoolCatalog


def tables():
    values = pool_tables()
    values["character_table"]["char_backup"] = {"isNotObtainable": True,
        "phases": [{"maxLevel": 50}, {"maxLevel": 55}, {"maxLevel": 90}],
        "skills": [{"skillId": "authored_npc_skill", "unlockCond": {"phase": "PHASE_0", "level": 1}}]}
    skins = values["skin_table"]
    skins["charSkins"]["char_backup#1"] = {"skinId": "char_backup#1", "charId": "char_backup",
        "isBuySkin": False, "tmplId": None, "displaySkin": {"skinName": None}}
    skins["buildinEvolveMap"]["char_backup"] = {"0": "char_backup#1"}
    values["uniequip_table"] = {"equipDict": {"module_" + name: {"uniEquipId": "module_" + name,
        "charId": "char_" + name, "tmplId": None} for name in ("alpha", "beta", "missing", "backup")}}
    for season in values["activity_table"]["activity"]["AUTOCHESS_SEASON"].values():
        for row in season["charShopChessDatas"].values():
            if row["chessType"] == "NORMAL":
                row["backupCharId"], row["backupCharUniEquipId"] = "char_backup", "module_backup"
            elif row["chessType"] == "PRESET":
                row["backupCharPotRank"], row["backupCharUniEquipId"] = 2, "module_alpha"
    return values


def initial(values=None):
    values = values or tables()
    data = source(values)
    data.autochess_initial_pool_catalog = AutoChessInitialPoolCatalog(data.autochess_pool_catalog,
        data.characters, data.table("skin_table"), data.table("uniequip_table"))
    return data


class InitialRuntime(PoolRuntime):
    def __init__(self, path):
        super().__init__(path)
        self.data = initial()
