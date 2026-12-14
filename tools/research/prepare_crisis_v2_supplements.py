"""Prepare an additive offline info document without changing frozen data/saves.

Requires an independently selected accepted local reference. No file digest,
network access, download comparison or automatic configuration replacement.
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
from terralocal.server.gamedata.crisis_v2_catalog import CLIENT_ELF_SHA256  # noqa: E402
from terralocal.server.gamedata.crisis_v2_supplements import compile_catalog, read_document  # noqa: E402
from terralocal.server.gamedata.repository import GameData  # noqa: E402


def prepare(base, reference, output, infos, source, *, previous=None):
    base, reference, output = (Path(path).resolve() for path in (base, reference, output))
    if not output.is_relative_to(ROOT) or output.exists() or output.is_symlink():
        raise ValueError("补充信息输出必须为项目内的新文件；旧配置保持")
    accepted = AcceptedDataSnapshot(base, reference, expected_hash=base.name)
    data = GameData(base, expected_hash=base.name, accepted_snapshot=accepted)
    data.verify()
    document = {"schema": 1, "data_hash": data.manifest["hash"], "data_version": data.manifest["version"],
                "client_elf_sha256": CLIENT_ELF_SHA256, "batches": []}
    if previous is not None:
        document = read_document(Path(previous))
        compile_catalog(data, document)
        document = copy.deepcopy(document)
    document["batches"].append({"source": source, "infos": [read_document(Path(path)) for path in infos]})
    catalog = compile_catalog(data, document)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as stream:
        stream.write(json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())
    return {"output": str(output.relative_to(ROOT)), "base_data_unchanged": True,
            "save_modified": False, "activated": False, "catalog": catalog.fingerprint,
            "seasons": sorted(catalog.permanent), "accepted_predecessors": len(catalog.bindings) - 1,
            "file_sha_computed": False, "download_verification_performed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--info", type=Path, action="append", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    try:
        result = prepare(args.base, args.reference, args.output, args.info, args.source, previous=args.previous)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(2, str(exc) + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
