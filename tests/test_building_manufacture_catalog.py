"""Manufacturing admission runs before opening an existing save."""
import copy

import pytest
from construction_fixture import tables as construction_tables
from test_building_construction import accepted_authored_snapshot
from test_building_manufacture_math import inputs

from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


def tables():
    values = construction_tables()
    manufacturing, items, _ = inputs()
    for key, value in manufacturing.items():
        if key != 'rooms':
            values['building_data'][key] = copy.deepcopy(value)
    for number, phase in enumerate(values['building_data']['rooms']['MANUFACTURE']['phases'], 1):
        phase['maxStationedNum'] = number
    for recipe in values['building_data']['manufactFormulas'].values():
        recipe['requireStages'] = []
    values['item_table']['items'].update(items)
    return values


def test_runtime_loads_manufacturing_catalog_without_creating_base_or_inventory(tmp_path):
    settings, accepted = accepted_authored_snapshot(tmp_path, tables())
    runtime = Runtime(settings, accepted_snapshot=accepted)
    try:
        assert runtime.building_manufacture_catalog is runtime.data.building_manufacture_catalog
        assert runtime.building_manufacture_catalog.recipe('costed').output.count == 2
        with runtime.database.transaction(write=False) as session:
            assert session.query(m.NativeBuildingAccount).count() == 0
            assert session.query(m.InventoryItem).count() == 0
    finally:
        runtime.database.close()


def test_old_data_without_recipe_definitions_remains_unavailable_without_initializing(tmp_path):
    settings, accepted = accepted_authored_snapshot(tmp_path, construction_tables())
    runtime = Runtime(settings, accepted_snapshot=accepted)
    try:
        assert runtime.building_manufacture_catalog is None
        with runtime.database.transaction(write=False) as session:
            assert session.query(m.NativeBuildingAccount).count() == 0
    finally:
        runtime.database.close()


def test_mismatched_manufacturing_reference_is_rejected_before_save_is_opened(tmp_path):
    values = tables()
    values['building_data']['manufactFormulas']['costed']['costs'][0]['id'] = 'unknown-ingredient'
    settings, accepted = accepted_authored_snapshot(tmp_path, values)
    sentinel = b'Existing save sentinel, manufacturing admission must not open it.'
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    settings.database_path.write_bytes(sentinel)
    with pytest.raises(ValueError, match='制造'):
        Runtime(settings, accepted_snapshot=accepted)
    assert settings.database_path.read_bytes() == sentinel
