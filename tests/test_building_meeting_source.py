"""Explicit supplemental input never rewrites or overrides the base tables."""
import copy
import json
import shutil
import sqlite3
from dataclasses import FrozenInstanceError

import pytest
from meeting_fixture import tables
from test_building_construction import accepted_authored_snapshot
from test_social_shop import rows

from terralocal.config import Settings
from terralocal.server.gamedata import GameData
from terralocal.server.gamedata import building_meeting_source as sources
from terralocal.server.gamedata.accepted_data import AcceptedDataSnapshot
from terralocal.server.persistence import models as m
from terralocal.server.services.runtime import Runtime


def inputs(tmp_path, *, base_table=False):
    values = tables()
    clue = copy.deepcopy(values['clue_data'])
    if not base_table:
        del values['clue_data']
    settings, accepted = accepted_authored_snapshot(tmp_path, values)
    data = GameData(accepted.directory, expected_hash=settings.gamedata_hash, accepted_snapshot=accepted)
    data.verify()
    document = {'schema': 1, 'data_hash': settings.gamedata_hash, 'data_version': data.manifest['version'],
        'source_id': 'authored-meeting-v1', 'source_revision': '1' * 40, 'clue_data': clue}
    return settings, accepted, data, document


def save(settings, document):
    path = settings.data_dir / 'meeting_source.json'
    path.write_text(json.dumps(document), encoding='utf8')
    return path


def test_compiled_source_preserves_all_bindings_and_is_immutable(tmp_path):
    _, _, data, document = inputs(tmp_path)
    source = sources.compile_source(data, document)
    assert source.data_hash == data.manifest['hash'] and source.data_version == data.manifest['version']
    assert source.id == document['source_id'] and source.revision == document['source_revision']
    expected = source.definition()
    document['source_id'] = 'changed-after-compilation'
    document['clue_data']['clues'][0]['clueName'] = 'Changed after compilation'
    source.definition()['source_id'] = 'changed-return-copy'
    with pytest.raises(FrozenInstanceError):
        source.id = 'cannot-change-binding'
    assert source.definition() == expected and source.rules.clue('AUTH_A1').name != 'Changed after compilation'


def test_source_identity_changes_when_provenance_changes_even_with_equal_rules(tmp_path):
    _, _, data, document = inputs(tmp_path)
    first = sources.compile_source(data, document)
    document['source_revision'] = '2' * 40
    second = sources.compile_source(data, document)
    assert first.rules.hash == second.rules.hash and first.hash != second.hash


@pytest.mark.parametrize('damage', ['schema-bool', 'unknown-field', 'different-base', 'different-version',
    'unsafe-source-id', 'bad-revision', 'missing-revision', 'no-clue-input', 'unknown-clue-type'])
def test_bad_declared_source_is_rejected_before_existing_save_is_opened(tmp_path, damage):
    settings, accepted, _, document = inputs(tmp_path)
    if damage == 'schema-bool':
        document['schema'] = True
    elif damage == 'unknown-field':
        document['override'] = True
    elif damage == 'different-base':
        document['data_hash'] = 'b' * 64
    elif damage == 'different-version':
        document['data_version'] += '-other'
    elif damage == 'unsafe-source-id':
        document['source_id'] = '../other'
    elif damage == 'bad-revision':
        document['source_revision'] = 'not-a-revision'
    elif damage == 'missing-revision':
        del document['source_revision']
    elif damage == 'no-clue-input':
        document['clue_data'] = None
    else:
        document['clue_data']['clues'][0]['clueType'] = 'UNDECLARED'
    save(settings, document)
    sentinel = b'Preserved existing save; invalid source must be refused first'
    settings.database_path.write_bytes(sentinel)
    with pytest.raises(ValueError):
        Runtime(settings, accepted_snapshot=accepted)
    assert settings.database_path.read_bytes() == sentinel


def test_supplement_cannot_override_an_existing_base_clue_table(tmp_path):
    settings, accepted, _, document = inputs(tmp_path, base_table=True)
    save(settings, document)
    sentinel = b'Preserved existing save before conflict'
    settings.database_path.write_bytes(sentinel)
    with pytest.raises(ValueError, match='覆盖'):
        Runtime(settings, accepted_snapshot=accepted)
    assert settings.database_path.read_bytes() == sentinel


@pytest.mark.parametrize('kind', ['duplicate-root', 'duplicate-nested', 'nonfinite', 'invalid-utf8', 'nonobject'])
def test_reader_rejects_ambiguous_or_invalid_json(tmp_path, kind):
    settings, _, data, document = inputs(tmp_path)
    path = save(settings, document)
    raw = path.read_text('utf8')
    if kind == 'duplicate-root':
        raw = raw[:-1] + ', "schema": 1}'
    elif kind == 'duplicate-nested':
        raw = raw.replace('"number": 1', '"number": 1, "number": 2', 1)
    elif kind == 'nonfinite':
        raw = raw.replace('"commuFoldDuration": 2.5', '"commuFoldDuration": NaN')
    elif kind == 'nonobject':
        raw = '[]'
    if kind == 'invalid-utf8':
        path.write_bytes(b'\xff')
    else:
        path.write_text(raw, encoding='utf8')
    with pytest.raises(ValueError):
        sources.read_source(path, data)


def test_reader_enforces_the_byte_boundary_before_compiling(tmp_path, monkeypatch):
    settings, _, data, document = inputs(tmp_path)
    path = save(settings, document)
    size = path.stat().st_size
    monkeypatch.setattr(sources, 'MAX_BYTES', size)
    assert sources.read_source(path, data).rules.inventory_limit == 3
    monkeypatch.setattr(sources, 'MAX_BYTES', size - 1)
    with pytest.raises(ValueError):
        sources.read_source(path, data)


def test_source_directory_is_not_treated_as_missing_optional_configuration(tmp_path):
    settings, accepted, _, _ = inputs(tmp_path)
    (settings.data_dir / 'meeting_source.json').mkdir()
    with pytest.raises(ValueError):
        Runtime(settings, accepted_snapshot=accepted)
    assert not settings.database_path.exists()


def test_declared_source_requires_a_configured_base_gamedata(tmp_path):
    settings, _, _, document = inputs(tmp_path)
    save(settings, document)
    with pytest.raises(ValueError):
        Runtime(settings.model_copy(update={'gamedata_hash': None}))
    assert not settings.database_path.exists()


def test_empty_server_without_a_declared_source_keeps_its_data_preparation_entry(tmp_path):
    runtime = Runtime(Settings(data_dir=tmp_path / 'empty-data', tls=False))
    try:
        assert runtime.data is None and runtime.meeting_source is None and runtime.building_meeting_rules is None
    finally:
        runtime.database.close()


def test_source_is_an_explicit_startup_snapshot_and_preserves_old_database_rows(tmp_path):
    settings, accepted, _, document = inputs(tmp_path)
    old = Runtime(settings, accepted_snapshot=accepted)
    try:
        assert old.meeting_source is None and old.building_meeting_rules is None
        frozen = rows(old)
        save(settings, document)
        assert old.meeting_source is None and old.data.building_meeting_rules is None
        cold = Runtime(settings, accepted_snapshot=accepted)
        try:
            assert cold.meeting_source is cold.data.meeting_source
            assert cold.meeting_source.rules is cold.building_meeting_rules is cold.data.building_meeting_rules
            assert 'clue_data' not in cold.data.manifest['tables']
            assert len(cold.building_meeting_rules.clues) == 4 and rows(cold) == frozen
            with cold.database.transaction(write=False) as session:
                assert session.query(m.NativeBuildingAccount).count() == 0
        finally:
            cold.database.close()
    finally:
        old.database.close()


def test_source_and_rules_survive_a_new_local_sql_copy_without_changing_the_manifest(tmp_path):
    settings, accepted, _, document = inputs(tmp_path)
    save(settings, document)
    runtime = Runtime(settings, accepted_snapshot=accepted)
    try:
        frozen, binding, rule_id = rows(runtime), runtime.meeting_source.definition(), runtime.building_meeting_rules.hash
        target = tmp_path / 'copied-source-data'
        target.mkdir()
        shutil.copytree(runtime.data.directory, target / 'cache' / settings.gamedata_hash)
        shutil.copy2(settings.data_dir / 'meeting_source.json', target / 'meeting_source.json')
        with sqlite3.connect(runtime.database.path.resolve().as_uri() + '?mode=ro', uri=True) as origin:
            with sqlite3.connect(target / runtime.database.path.name) as destination:
                origin.backup(destination)
        snapshot = AcceptedDataSnapshot(target / 'cache' / settings.gamedata_hash, accepted.reference,
                                        expected_hash=settings.gamedata_hash)
        local = Runtime(settings.model_copy(update={'data_dir': target}), accepted_snapshot=snapshot)
        try:
            assert local.meeting_source.definition() == binding and local.building_meeting_rules.hash == rule_id
            assert local.data.manifest == runtime.data.manifest and rows(local) == frozen
        finally:
            local.database.close()
        assert rows(runtime) == frozen
    finally:
        runtime.database.close()
