"""Prepare explicit shop additions without replacing a configuration or save.

Inputs are independently selected local data, an accepted local reference, an
already version-bound base catalog and authored source batches. SKU identifiers
and presentation choices must be explicit in those batches, never inferred by
this tool. No network access, file digest or automatic activation is performed.
"""

import argparse
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot  # noqa: E402
from terralocal.server.gamedata.crisis_v2 import CLIENT_ELF_SHA256  # noqa: E402
from terralocal.server.gamedata.crisis_v2_shop import read_catalog as read_base  # noqa: E402
from terralocal.server.gamedata.crisis_v2_shop_sources import compile_catalog, read_document  # noqa: E402
from terralocal.server.gamedata.repository import GameData  # noqa: E402


def prepare(data_directory, reference, base_file, profile, output, batches, *, information=None, previous=None):
    directory, reference, output = (Path(path).resolve() for path in (data_directory, reference, output))
    if not output.is_relative_to(ROOT) or output.exists() or output.is_symlink() or output.is_junction():
        raise ValueError("商店补充输出必须为项目内的新文件；旧配置保持")
    if not batches:
        raise ValueError("商店准备至少需要一份明确的追加批次")
    snapshot = AcceptedDataSnapshot(directory, reference, expected_hash=directory.name)
    data = GameData(directory, expected_hash=directory.name, accepted_snapshot=snapshot)
    data.verify()
    if information is not None:
        from terralocal.server.gamedata.crisis_v2_supplements import read_catalog

        data.crisis_v2 = read_catalog(Path(information), data)
    base = read_base(Path(base_file), data, profile)
    document = {
        "schema_version": 1, "data_hash": data.manifest["hash"], "data_version": data.manifest["version"],
        "client_profile": profile, "client_elf_sha256": CLIENT_ELF_SHA256,
        "base_catalog_hash": base.fingerprint, "batches": [],
    }
    if previous is not None:
        document = read_document(Path(previous))
        compile_catalog(data, profile, base, document)
        document = copy.deepcopy(document)
    document["batches"].extend(read_document(Path(path)) for path in batches)
    catalog = compile_catalog(data, profile, base, document)
    payload = json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf8")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as stream:
        stream.write(payload)
    return {
        "output": str(output.relative_to(ROOT)), "catalog": catalog.fingerprint,
        "base_catalog": base.fingerprint, "accepted_predecessors": len(catalog._predecessors),
        "permanent_goods": len(catalog.permanent),
        "season_goods": {key: len(value.goods) for key, value in catalog.seasons.items()},
        "earliest_supported_ts": catalog.valid_from,
        "seasons_before_known_base": [key for key, supply in catalog.seasons.items()
                                      if supply.start_ts < catalog.valid_from],
        "save_modified": False, "activated": False, "native_verified": False,
        "file_sha_computed": False, "download_verification_performed": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--base-catalog", type=Path, required=True)
    parser.add_argument("--client-profile", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--batch", type=Path, action="append", required=True)
    parser.add_argument("--information", type=Path, help="明确的追加赛季信息，不修改基础表")
    parser.add_argument("--previous", type=Path, help="保持旧批次，追加到新文件")
    args = parser.parse_args()
    try:
        result = prepare(args.data, args.reference, args.base_catalog, args.client_profile,
                         args.output, args.batch, information=args.information, previous=args.previous)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(2, str(exc) + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
