"""Owned storage fixtures with no imported client data or wire result codec."""

import sqlite3
from contextlib import closing
from types import SimpleNamespace

from autochess_fixture import catalog
from sqlalchemy import select

from terralocal.server.domain import autochess_training as training
from terralocal.server.persistence import models as m
from terralocal.server.persistence.database import Database


def source():
    return SimpleNamespace(autochess_catalog=catalog())


def setup(path):
    db = Database(path)
    db.initialize()
    with db.transaction() as session:
        for ident in (1, 2):
            session.add(
                m.Account(
                    id=ident,
                    uid=str(ident),
                    name="Authored" + str(ident),
                    password_hash=None,
                    preset="normal",
                    created_at=0,
                )
            )
    return db, source()


def context(session, data, account_id=1, now=110):
    return SimpleNamespace(
        session=session,
        data=data,
        account_id=account_id,
        now=now,
        rows=lambda model: session.scalars(select(model).where(model.account_id == account_id)).all(),
    )


def start(db, data, *, account=1, at=110, season="season_1", stage="terrain", key="first"):
    with db.transaction() as session:
        return training.start(context(session, data, account, at), season, stage, key)


def finish(db, data, ident, outcome="CLEAR", *, account=1, at=130, season="season_1"):
    with db.transaction() as session:
        return training.finish(context(session, data, account, at), ident, season, outcome)


def rows(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        names = [
            r[0]
            for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {name: db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall() for name in names}
