import sqlite3
from contextlib import closing

import pytest
from autochess_training_fixture import finish, rows, setup, start
from sqlalchemy import event

from terralocal.server.domain.autochess_training import preflight
from terralocal.server.persistence import migrations


@pytest.mark.parametrize("fail", [False, True])
def test_0088_nullable_context_upgrade_keeps_old_events_and_rolls_back_late_failure(tmp_path, fail):
    db, data = setup(tmp_path / "legacy.sqlite3")
    item = start(db, data)
    finish(db, data, item["session_id"])
    start(db, data, key="pending", at=140)
    db.close()
    with closing(sqlite3.connect(db.path)) as connection:
        connection.execute("ALTER TABLE autochess_training_sessions DROP COLUMN native_context")
        connection.execute(
            "UPDATE alembic_version SET version_num=?", (migrations.AUTOCHESS_TRAINING_REVISION,)
        )
        connection.commit()
    before = rows(db.path)
    preflight(data, db.path)
    if fail:

        def stop(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.startswith("UPDATE alembic_version"):
                raise RuntimeError("Authored late migration failure")

        event.listen(db.engine, "before_cursor_execute", stop)
        with pytest.raises(RuntimeError, match="late migration"):
            db.initialize()
        event.remove(db.engine, "before_cursor_execute", stop)
        assert rows(db.path) == before
    db.initialize()
    after = rows(db.path)
    assert set(after) == set(before)
    assert all(
        after[key] == value
        for key, value in before.items()
        if key not in {"alembic_version", "autochess_training_sessions"}
    )
    assert [row[:-1] for row in after["autochess_training_sessions"]] == before["autochess_training_sessions"]
    assert all(row[-1] is None for row in after["autochess_training_sessions"])
    assert after["alembic_version"] == [(migrations.REVISION,)]
    preflight(data, db.path)
    db.close()


def test_current_stamp_refuses_missing_native_context_column_without_repairing_it(tmp_path):
    db, data = setup(tmp_path / "current.sqlite3")
    db.close()
    with closing(sqlite3.connect(db.path)) as connection:
        connection.execute("ALTER TABLE autochess_training_sessions DROP COLUMN native_context")
        connection.commit()
    before = rows(db.path)
    with pytest.raises(ValueError, match="卫戍训练保存"):
        preflight(data, db.path)
    assert rows(db.path) == before
