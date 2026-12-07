"""Remove only empty later entities when constructing historical test saves."""


def remove_retro_tables(connection):
    for name in ("retro_coin_events", "retro_weeks", "retro_blocks", "retro_accounts"):
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone():
            assert connection.execute('SELECT count(*) FROM "' + name + '"').fetchone()[0] == 0
            connection.execute('DROP TABLE "' + name + '"')


def remove_squad_template_state(connection):
    remove_retro_tables(connection)
    if "template_state" in {row[1] for row in connection.execute("PRAGMA table_info(squad_slots)")}:
        assert not connection.execute("SELECT 1 FROM squad_slots WHERE template_state IS NOT NULL").fetchall()
        connection.execute("ALTER TABLE squad_slots DROP COLUMN template_state")


def remove_character_template_state(connection):
    remove_squad_template_state(connection)
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='operator_templates'").fetchone():
        assert connection.execute("SELECT count(*) FROM operator_templates").fetchone()[0] == 0
        connection.execute("DROP TABLE operator_templates")
    if "current_template" in {row[1] for row in connection.execute("PRAGMA table_info(operators)")}:
        assert not connection.execute("SELECT 1 FROM operators WHERE current_template IS NOT NULL").fetchall()
        connection.execute("ALTER TABLE operators DROP COLUMN current_template")


def remove_module_mission_tables(connection):
    remove_character_template_state(connection)
    for name in ("module_mission_events", "module_mission_progress"):
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone():
            assert connection.execute('SELECT count(*) FROM "' + name + '"').fetchone()[0] == 0
            connection.execute('DROP TABLE "' + name + '"')


def remove_crisis_v2_tables(connection):
    remove_module_mission_tables(connection)
    for name in ("crisis_v2_battles", "crisis_v2_maps", "crisis_v2_seasons", "crisis_v2_accounts"):
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone():
            assert connection.execute('SELECT count(*) FROM "' + name + '"').fetchone()[0] == 0
            connection.execute('DROP TABLE "' + name + '"')
