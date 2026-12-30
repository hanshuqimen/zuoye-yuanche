import sqlite3
from contextlib import closing

import pytest
from autochess_training_fixture import rows, setup, start
from sqlalchemy import event

from terralocal.server.domain.autochess_training import preflight
from terralocal.server.persistence import migrations
from terralocal.server.persistence.database import Database

TABLES = {"autochess_training_sessions", "autochess_training_finishes"}


@pytest.mark.parametrize("fail", [False, True])
def test_0087_upgrade_only_adds_empty_training_ledgers_and_failed_upgrade_is_atomic(tmp_path, fail):
    path = tmp_path / "authored.sqlite3"
    db, _data = setup(path)
    db.close()
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("DROP TABLE autochess_training_finishes")
        connection.execute("DROP TABLE autochess_training_sessions")
        connection.execute(
            "UPDATE alembic_version SET version_num=?", (migrations.BUILDING_TRAINING_ASSIST_REVISION,)
        )
        connection.commit()
    before = rows(path)
    preflight(None, path)
    if fail:

        def stop(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().startswith("CREATE TABLE autochess_training_finishes"):
                raise RuntimeError("Authored failure between AutoChess tables")

        event.listen(db.engine, "before_cursor_execute", stop)
        with pytest.raises(RuntimeError, match="between AutoChess"):
            db.initialize()
        event.remove(db.engine, "before_cursor_execute", stop)
        assert rows(path) == before
    db.initialize()
    after = rows(path)
    assert set(after) == set(before) | TABLES
    assert all(after[name] == [] for name in TABLES)
    assert all(after[name] == value for name, value in before.items() if name != "alembic_version")
    assert after["alembic_version"] == [(migrations.AUTOCHESS_TRAINING_REVISION,)]
    preflight(None, path)
    db.close()


@pytest.mark.parametrize("drop", ["autochess_training_sessions", "autochess_training_finishes", "both"])
def test_current_stamp_cannot_hide_deleted_session_or_finish_tables(tmp_path, drop):
    db = Database(tmp_path / "authored.sqlite3")
    db.initialize()
    db.close()
    with closing(sqlite3.connect(db.path)) as connection:
        for name in reversed(sorted(TABLES)) if drop == "both" else [drop]:
            connection.execute("DROP TABLE " + name)
        connection.commit()
    before = rows(db.path)
    with pytest.raises(ValueError, match="缺少版本"):
        preflight(None, db.path)
    assert rows(db.path) == before


def test_surviving_domain_events_refuse_deleted_ledgers_even_if_stamp_is_downgraded(tmp_path):
    db, data = setup(tmp_path / "authored.sqlite3")
    start(db, data)
    db.close()
    with closing(sqlite3.connect(db.path)) as connection:
        connection.execute("DROP TABLE autochess_training_finishes")
        connection.execute("DROP TABLE autochess_training_sessions")
        connection.execute(
            "UPDATE alembic_version SET version_num=?", (migrations.BUILDING_TRAINING_ASSIST_REVISION,)
        )
        connection.commit()
    before = rows(db.path)
    with pytest.raises(ValueError, match="缺少版本"):
        preflight(data, db.path)
    assert rows(db.path) == before
