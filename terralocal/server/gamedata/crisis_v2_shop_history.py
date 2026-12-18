"""Explicit historical availability without backdating the known base catalog.

This only extends the period in which existing rows can be selected. The
original catalog and all prior purchase bindings remain independently sealed.
"""

from typing import Literal

from pydantic import Field

from terralocal.server.api.schemas import Command
from terralocal.server.gamedata.crisis_v2 import CLIENT_ELF_SHA256
from terralocal.server.gamedata.crisis_v2_shop import Catalog, Hash, HistoricalAvailability
from terralocal.server.gamedata.crisis_v2_shop_sources import read_document
from terralocal.server.protocol.crisis_v2_state import Key


class Source(Command):
    schema_version: Literal[1]
    data_hash: Hash
    data_version: str = Field(min_length=1, max_length=4096)
    client_profile: Key
    client_elf_sha256: Literal[CLIENT_ELF_SHA256]
    base_catalog_hash: Hash
    source: str = Field(min_length=1, max_length=4096)
    catalog_id: Key
    availability: HistoricalAvailability


def compile_catalog(data, client_profile, base, document):
    if (type(base) is not Catalog or type(document) is not dict
            or type(document.get("schema_version")) is not int):
        raise ValueError("原版商店历史供给需要完整来源和明确的原目录")
    value = Source.model_validate(document)
    if (value.data_hash != data.manifest["hash"] or value.data_version != data.manifest["version"]
            or value.client_profile != client_profile or value.base_catalog_hash != base.fingerprint
            or not value.source.strip() or base.historical is not None
            or value.catalog_id in {row.catalog_id for row in [base, *base._predecessors.values()]}):
        raise ValueError("原版商店历史来源与版本、原目录或已记录历史不兼容")
    base.validate_data(data, client_profile)
    result = base.model_dump()
    result.update(catalog_id=value.catalog_id, mode="reconstruction", provenance=value.source,
                  historical=value.availability.model_dump())
    catalog = Catalog.model_validate(result)
    catalog.validate_data(data, client_profile)
    catalog.bind_predecessor(base)
    return catalog


def read_catalog(path, data, client_profile, base):
    return compile_catalog(data, client_profile, base, read_document(path))
