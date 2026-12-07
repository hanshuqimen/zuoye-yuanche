"""Pinned gameplay rules announced for CN on 2025-08-02.

The profile is bound to the inspected v077 tables, not the mutable server
clock. Unrecognized resources retain their prior conservative admission.
Official source: https://ak.hypergryph.com/news/6277, section nine.
"""

VERSION = "Stream://torappu-data/v077/rel77.0\nChange:123576 on 2026/09/17\nVersionControl:77.6.0"
STAGE_HASH = "2f1b469b009f6b773386221ac92b921a9057fe72b7552f8bc5d98a74c47196df"
CONSTANTS_HASH = "7a095a77b722c877bdd29ef78b314177bbd5b638cde94f7e9c24515c7b9c70ae"
POLICY = "cn-v077-full-refund-unlimited-practice-v1"


def available(data):
    return (data is not None and data.manifest.get("version") == VERSION
            and data.manifest["tables"].get("stage_table") == STAGE_HASH
            and data.manifest["tables"].get("gamedata_const") == CONSTANTS_HASH)
