"""Collaboration guarantees reconstructed from ordered, account-owned draws.

The existing immutable banner binding, draw history and independent pity group
are the durable facts. No inferred state is written into an older save.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from terralocal.server.domain.errors import DomainError
from terralocal.server.persistence import models as m


def invalid():
    raise DomainError("LINKAGE_HEADHUNTING_STATE", "联动寻访规则、保底或历史不一致，请保留存档", 503)


@dataclass
class LinkageProgress:
    rule: dict
    total: int = 0
    target_obtained: bool = False
    target_misses: int = 0
    first_five: str | None = None
    pair_used: bool = False
    last_at: int | None = None
    six_misses: int = 0

    @property
    def force_target(self):
        return ((self.rule["loop"] or not self.target_obtained)
                and self.target_misses + 1 == self.rule["ceiling"])

    @property
    def next_five(self):
        if self.rule["paired_five"] and self.first_five is not None and not self.pair_used:
            return [char for char in self.rule["featured_five"] if char != self.first_five]
        threshold = self.rule["first_five_after"]
        if threshold is not None and self.first_five is None and self.total >= threshold:
            return list(self.rule["featured_five"])
        return []

    def record(self, rarity, char_id):
        if self.force_target and (rarity != 5 or char_id != self.rule["target"]):
            invalid()
        if self.six_misses >= 98 and rarity != 5:
            invalid()
        if rarity == 4:
            candidates = self.next_five
            if candidates and char_id not in candidates:
                invalid()
            if self.first_five is None:
                if char_id in self.rule["featured_five"]:
                    self.first_five = char_id
            elif self.rule["paired_five"] and not self.pair_used:
                self.pair_used = True
        if char_id == self.rule["target"]:
            if rarity != 5:
                invalid()
            self.target_obtained, self.target_misses = True, 0
        else:
            self.target_misses += 1
        self.total += 1
        self.six_misses = 0 if rarity == 5 else self.six_misses + 1

    def player_param(self):
        if self.rule["loop"]:
            # OnRefreshData always shows the loop panel. Its HasMust6 value is
            # not consulted; omit that unused key instead of inventing its
            # server-side meaning. GetBool's absent-key default is false.
            candidates = self.next_five
            return {"must6Count": self.rule["ceiling"] - self.target_misses,
                    "must6Char": self.rule["target"], "next5": bool(candidates),
                    "next5Char": ",".join(candidates)}
        result = {"must6": not self.target_obtained}
        if self.rule["paired_five"]:
            result.update(next5=not self.pair_used, next5Char=",".join(self.next_five))
        return result


def restore(pool, entries):
    progress = LinkageProgress(pool["linkage"])
    for row in entries:
        if (type(row.drawn_at) is not int or not pool["start"] <= row.drawn_at <= pool["end"]
                or progress.last_at is not None and row.drawn_at < progress.last_at):
            invalid()
        progress.record(row.rarity, row.char_id)
        progress.last_at = row.drawn_at
    return progress


def pools(data):
    if data is None or "gacha_table" not in data.manifest["tables"]:
        return {}
    return {key: pool for key, pool in data.headhunting.pools.items() if pool["rule_type"] == "LINKAGE"}


def snapshot(ctx):
    from terralocal.server.domain.standard_headhunting import group_state, validate_banner

    catalog = pools(ctx.data)
    banners = {row.pool_id: row for row in ctx.rows(m.HeadHuntingBanner)}
    entries = {}
    for row in ctx.rows(m.GachaHistory):
        if row.banner_id in catalog or row.banner_id.startswith("LINKAGE_"):
            entries.setdefault(row.banner_id, []).append(row)
    groups = {row.group_id: row for row in ctx.rows(m.GachaPity)}
    known = {key for key in banners if key in catalog or key.startswith("LINKAGE_")} | entries.keys()
    if (known - catalog.keys()
            or any(key.startswith("LINKAGE_") and key not in {catalog[k]["group"] for k in known}
                   for key in groups)):
        invalid()
    result = {}
    for key, pool in catalog.items():
        if key in known:
            if key not in banners or pool["group"] not in groups:
                invalid()
            progress = validate_banner(ctx, key, pool, banners[key])
            group_state(ctx, pool)  # Both durable records exist: read-only admission.
        else:
            progress = LinkageProgress(pool["linkage"])
        result[key] = {pool["linkage"]["rule_id"]: progress.player_param()}
    return result


def preflight(data, path):
    """Reject lost/changed linkage facts before migrations can touch a save."""
    if not path.exists():
        return
    url = path.resolve().as_uri() + "?mode=ro"
    required = {"gacha_history", "gacha_pity", "headhunting_banners"}
    with closing(sqlite3.connect(url, uri=True)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        prior = any(db.execute(query).fetchone() for table, query in (
            ("gacha_history", "SELECT 1 FROM gacha_history WHERE banner_id LIKE 'LINKAGE_%' LIMIT 1"),
            ("gacha_pity", "SELECT 1 FROM gacha_pity WHERE group_id LIKE 'LINKAGE_%' LIMIT 1"),
            ("headhunting_banners", "SELECT 1 FROM headhunting_banners WHERE pool_id LIKE 'LINKAGE_%' LIMIT 1"))
            if table in tables)
        if required - tables:
            if prior:
                raise ValueError("联动寻访存档缺少历史或保底表，不能补空")
            return
        if data is None:
            if prior:
                raise ValueError("联动寻访存档必须提供匹配的 GameData")
            return
    from terralocal.server.domain.context import Context

    engine = create_engine("sqlite+pysqlite://", creator=lambda: sqlite3.connect(url, uri=True))
    try:
        with Session(engine, autoflush=False) as session:
            for account_id in session.scalars(select(m.Account.id)):
                snapshot(Context(session, data, account_id))
    except (DomainError, KeyError, TypeError) as error:
        raise ValueError("联动寻访存档不兼容，请保留原存档") from error
    finally:
        engine.dispose()
