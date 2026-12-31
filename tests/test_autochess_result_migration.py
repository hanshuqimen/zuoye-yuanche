import sqlite3
from contextlib import closing

import pytest
from autochess_training_fixture import finish, rows, setup, start
from sqlalchemy import event

from terralocal.server.domain import autochess_training as training
from terralocal.server.persistence import migrations


@pytest.mark.parametrize("late_failure", [False, True])
def test_0089_result_column_is_nullable_preserves_history_and_rolls_back_late_failure(tmp_path, late_failure):
    db, data = setup(tmp_path / "old.sqlite3")
    first = start(db, data)
    finish(db, data, first["session_id"])
    start(db, data, key="open", at=140)
    db.close()
    with closing(sqlite3.connect(db.path)) as connection:
        connection.execute("ALTER TABLE autochess_training_finishes DROP COLUMN native_result")
        connection.execute("UPDATE alembic_version SET version_num=?", (migrations.AUTOCHESS_NATIVE_REVISION,))
        connection.commit()
    before = rows(db.path)
    training.preflight(data, db.path)
    if late_failure:
        def stop(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.startswith("UPDATE alembic_version"):
                raise RuntimeError("Authored late result migration failure")

        event.listen(db.engine, "before_cursor_execute", stop)
        with pytest.raises(RuntimeError, match="late result"):
            db.initialize()
        event.remove(db.engine, "before_cursor_execute", stop)
        assert rows(db.path) == before
    db.initialize()
    after = rows(db.path)
    assert all(after[key] == value for key, value in before.items()
               if key not in {"alembic_version", "autochess_training_finishes"})
    assert [row[:-1] for row in after["autochess_training_finishes"]] == before["autochess_training_finishes"]
    assert all(row[-1] is None for row in after["autochess_training_finishes"])
    assert after["alembic_version"] == [(migrations.REVISION,)]
    training.preflight(data, db.path)
    db.close()


def test_current_stamp_does_not_silently_repair_missing_result_column(tmp_path):
    db, data = setup(tmp_path / "current.sqlite3")
    db.close()
    with closing(sqlite3.connect(db.path)) as connection:
        connection.execute("ALTER TABLE autochess_training_finishes DROP COLUMN native_result")
        connection.commit()
    before = rows(db.path)
    with pytest.raises(ValueError, match="卫戍训练保存"):
        training.preflight(data, db.path)
    assert rows(db.path) == before


@pytest.mark.parametrize("late_failure", [False, True])
def test_0088_adds_both_nullable_columns_without_manufacturing_native_sources(tmp_path, late_failure):
    db, data = setup(tmp_path / "older.sqlite3")
    first = start(db, data)
    finish(db, data, first["session_id"])
    db.close()
    with closing(sqlite3.connect(db.path)) as connection:
        connection.execute("ALTER TABLE autochess_training_sessions DROP COLUMN native_context")
        connection.execute("ALTER TABLE autochess_training_finishes DROP COLUMN native_result")
        connection.execute("UPDATE alembic_version SET version_num=?", (migrations.AUTOCHESS_TRAINING_REVISION,))
        connection.commit()
    before = rows(db.path)
    training.preflight(data, db.path)
    if late_failure:
        def stop(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.startswith("UPDATE alembic_version"):
                raise RuntimeError("Authored late two-column failure")

        event.listen(db.engine, "before_cursor_execute", stop)
        with pytest.raises(RuntimeError, match="two-column"):
            db.initialize()
        event.remove(db.engine, "before_cursor_execute", stop)
        assert rows(db.path) == before
    db.initialize()
    after = rows(db.path)
    for table in ("autochess_training_sessions", "autochess_training_finishes"):
        assert [row[:-1] for row in after[table]] == before[table]
        assert all(row[-1] is None for row in after[table])
    assert all(after[key] == value for key, value in before.items() if key not in {
        "alembic_version", "autochess_training_sessions", "autochess_training_finishes"
    })
    training.preflight(data, db.path)
    db.close()
