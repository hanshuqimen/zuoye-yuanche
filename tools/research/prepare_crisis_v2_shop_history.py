"""Prepare sourced historical availability over an unchanged known shop.

Only writes a new project-local document. No automatic activation, save writes,
network access, file digest or download verification.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot  # noqa: E402
from terralocal.server.gamedata.crisis_v2 import CLIENT_ELF_SHA256  # noqa: E402
from terralocal.server.gamedata.crisis_v2_shop import read_catalog as read_base  # noqa: E402
from terralocal.server.gamedata.crisis_v2_shop_history import compile_catalog  # noqa: E402
from terralocal.server.gamedata.crisis_v2_shop_sources import read_document  # noqa: E402
from terralocal.server.gamedata.repository import GameData  # noqa: E402


def prepare(directory, reference, base_file, profile, output, availability, source, catalog_id, *,
            information=None, shop_sources=None):
    directory, reference, output = (Path(path).resolve() for path in (directory, reference, output))
    if not output.is_relative_to(ROOT) or output.exists() or output.is_symlink() or output.is_junction():
        raise ValueError("历史商店输出必须为项目内的新文件；旧配置保持")
    accepted = AcceptedDataSnapshot(directory, reference, expected_hash=directory.name)
    data = GameData(directory, expected_hash=directory.name, accepted_snapshot=accepted)
    data.verify()
    if information is not None:
        from terralocal.server.gamedata.crisis_v2_supplements import read_catalog

        data.crisis_v2 = read_catalog(Path(information), data)
    base = read_base(Path(base_file), data, profile)
    if shop_sources is not None:
        from terralocal.server.gamedata.crisis_v2_shop_sources import read_catalog

        base = read_catalog(Path(shop_sources), data, profile, base)
    document = {
        "schema_version": 1, "data_hash": data.manifest["hash"], "data_version": data.manifest["version"],
        "client_profile": profile, "client_elf_sha256": CLIENT_ELF_SHA256,
        "base_catalog_hash": base.fingerprint, "source": source, "catalog_id": catalog_id,
        "availability": read_document(Path(availability)),
    }
    catalog = compile_catalog(data, profile, base, document)
    payload = json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf8")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as stream:
        stream.write(payload)
    return {
        "output": str(output.relative_to(ROOT)), "catalog": catalog.fingerprint,
        "base_catalog": base.fingerprint, "known_base_from": catalog.valid_from,
        "historical_from": catalog.supported_from, "permanent_goods": len(catalog.permanent),
        "seasons": sorted(catalog.seasons), "accepted_predecessors": len(catalog._predecessors),
        "save_modified": False, "activated": False, "native_verified": False,
        "file_sha_computed": False, "download_verification_performed": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--base-catalog", required=True, type=Path)
    parser.add_argument("--client-profile", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--availability", required=True, type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--catalog-id", required=True)
    parser.add_argument("--information", type=Path)
    parser.add_argument("--shop-sources", type=Path)
    args = parser.parse_args()
    try:
        result = prepare(args.data, args.reference, args.base_catalog, args.client_profile, args.output,
                         args.availability, args.source, args.catalog_id,
                         information=args.information, shop_sources=args.shop_sources)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(2, str(exc) + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
