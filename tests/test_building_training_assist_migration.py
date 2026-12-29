"""The additive assistant ledgers preserve 0086 rows and roll back as a unit."""

import json
import sqlite3
from contextlib import closing

import pytest
from sqlalchemy import event

from terralocal.server.domain.building_training_journal import preflight
from terralocal.server.persistence import migrations
from terralocal.server.persistence.database import Database

TABLES = {"training_assist_versions", "training_assist_jobs"}


def rows(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {name: db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() for name in names}


def old_save(path):
    db = Database(path)
    db.initialize()
    db.close()
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("DROP TABLE training_assist_jobs")
        connection.execute("DROP TABLE training_assist_versions")
        connection.execute("UPDATE alembic_version SET version_num=?", (migrations.BUILDING_WORKSHOP_REVISION,))
        connection.commit()
    return db


@pytest.mark.parametrize("fail", [False, True])
def test_0086_adoption_only_adds_two_empty_ledgers_or_rolls_back_every_change(tmp_path, fail):
    path = tmp_path / "authored.sqlite3"
    db = old_save(path)
    before = rows(path)
    preflight(None, path)  # No trained account is adopted merely by startup.
    if fail:
        def stop(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().startswith("CREATE TABLE training_assist_jobs"):
                raise RuntimeError("Authored failure between the two new ledgers")
        event.listen(db.engine, "before_cursor_execute", stop)
        with pytest.raises(RuntimeError, match="between the two"):
            db.initialize()
        event.remove(db.engine, "before_cursor_execute", stop)
        assert rows(path) == before
    db.initialize()
    after = rows(path)
    assert set(after) == set(before) | TABLES
    assert all(after[name] == [] for name in TABLES)
    assert {key: value for key, value in after.items() if key in before and key != "alembic_version"} == {
        key: value for key, value in before.items() if key != "alembic_version"}
    assert after["alembic_version"] == [(migrations.BUILDING_TRAINING_ASSIST_REVISION,)]
    preflight(None, path)
    db.close()


@pytest.mark.parametrize("drop", ["training_assist_jobs", "training_assist_versions", "both"])
def test_current_revision_cannot_hide_removed_assistant_ledgers(tmp_path, drop):
    path = tmp_path / "authored.sqlite3"
    db = Database(path)
    db.initialize()
    db.close()
    with closing(sqlite3.connect(path)) as connection:
        if drop in {"training_assist_jobs", "both"}:
            connection.execute("DROP TABLE training_assist_jobs")
        if drop in {"training_assist_versions", "both"}:
            connection.execute("DROP TABLE training_assist_versions")
        connection.commit()
    before = rows(path)
    with pytest.raises(ValueError, match="缺少版本"):
        preflight(None, path)
    assert rows(path) == before


@pytest.mark.parametrize("marker", ["consumer", "placement"])
def test_downgraded_stamp_and_deleted_tables_still_refuse_surviving_v9_references(tmp_path, marker):
    path = tmp_path / "authored.sqlite3"
    old_save(path)
    value = {"bindings": {"training": None}, "production": {}}
    if marker == "consumer":
        value["production"]["training_context"] = {}
    else:
        value["bindings"]["training"] = {"schema": "building-training-placement-v1"}
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("INSERT INTO building_morale_versions "
            "(id,account_id,uid,data_hash,catalog_hash,sequence,origin,observed_at,event_id,definition,definition_hash) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("authored-orphan", 1, "1", "authored", "authored", 1, "INPUTS", 0, "missing", json.dumps(value), "authored"))
        connection.commit()
    before = rows(path)
    with pytest.raises(ValueError, match="缺少版本"):
        preflight(None, path)
    assert rows(path) == before
