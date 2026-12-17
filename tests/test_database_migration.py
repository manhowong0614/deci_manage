"""Synthetic migration cases. No application connection or customer data is used."""

import pytest
from sqlalchemy import create_engine, event

from tools import migrate_deci_database as migration


@pytest.fixture
def schemas():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def add_mysql_functions(conn, _):
        conn.create_function("CONCAT", 2, lambda a, b: f"{a}{b}")
        conn.create_function("SUBSTRING_INDEX", 3, lambda value, sep, n: sep.join(value.split(sep)[:n]))

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def mysql_syntax(conn, cursor, sql, args, context, many):
        return sql.replace(" AS BINARY", " AS BLOB").replace(" <=> ", " IS ").replace("%s", "?"), args

    with engine.connect() as conn:
        for name in ("deyan", "deci"):
            conn.exec_driver_sql(f"ATTACH DATABASE ':memory:' AS {name}")
            conn.exec_driver_sql(f"CREATE TABLE {name}.learners(id INTEGER PRIMARY KEY, nickname TEXT)")
            conn.exec_driver_sql(f"CREATE TABLE {name}.operators(id INTEGER PRIMARY KEY)")
            conn.exec_driver_sql(f"CREATE TABLE {name}.deci_mini_identities(learner_id INTEGER)")
            conn.exec_driver_sql(f"""CREATE TABLE {name}.deci_records(
                owner TEXT, kind TEXT, digest TEXT, value TEXT, PRIMARY KEY(owner, kind, digest))""")
        yield conn
    engine.dispose()


def test_copy_only_associated_accounts(schemas):
    sql = schemas.exec_driver_sql
    sql("INSERT INTO deyan.learners VALUES (1, 'Sam'), (2, NULL), (3, 'Other')")
    sql("INSERT INTO deyan.operators VALUES (1), (2)")
    sql("INSERT INTO deyan.deci_mini_identities VALUES (1)")
    sql("INSERT INTO deyan.deci_records VALUES ('learner:2','a','b','c'), ('staff:1','a','b','c')")
    learners = migration.Table("learners", "", ["id", "nickname"], ["id"])
    operators = migration.Table("operators", "", ["id"], ["id"])
    migration.check_accounts(schemas)
    assert learners.copy(schemas) == 2
    assert operators.copy(schemas) == 1
    assert sql("SELECT id FROM deci.learners ORDER BY id").scalars().all() == [1, 2]
    assert sql("SELECT id FROM deci.operators").scalar_one() == 1
    migration.counts(schemas, [learners, operators], verify=True)
    sql("INSERT INTO deci.learners SELECT * FROM deyan.learners WHERE id=3")
    with pytest.raises(migration.MigrationError, match="extra data"):
        learners.check_rows(schemas)
    sql("INSERT INTO deyan.deci_records VALUES ('learner:404','a','b','c')")
    with pytest.raises(migration.MigrationError, match="Unresolved learner"):
        migration.check_accounts(schemas)


def test_check_after_retirement_never_reads_source_tables(schemas, monkeypatch, capsys):
    schemas.connection.driver_connection.create_function("DATABASE", 0, lambda: "deci")
    schemas.exec_driver_sql("DETACH DATABASE deyan")
    tables = {"learners", "operators", "deci_records", "deci_mini_identities"}
    monkeypatch.setattr(migration, "TABLES", tables)
    monkeypatch.setattr(migration, "definitions", lambda conn, schema: tables if schema == "deci" else set())
    monkeypatch.setattr(migration, "check_foreign_keys", lambda conn: None)
    migration.run(schemas, "check")
    assert "deci: 4 tables, 0 rows" in capsys.readouterr().out
    schemas.exec_driver_sql("INSERT INTO deci.deci_records VALUES ('learner:7','a','b','c')")
    with pytest.raises(migration.MigrationError, match="Unresolved learner"):
        migration.run(schemas, "check")


def test_resume_checks_composite_key_batches_and_rejects_changed_data(schemas, monkeypatch):
    sql = schemas.exec_driver_sql
    monkeypatch.setattr(migration, "BATCH", 1)
    keys = ["owner", "kind", "digest"]
    records = migration.Table("deci_records", "", keys + ["value"], keys)
    sql("""INSERT INTO deyan.deci_records VALUES
        ('catalog','a','1','Already'), ('catalog','a','2','New'), ('catalog','b','1',NULL)""")
    sql("INSERT INTO deci.deci_records SELECT * FROM deyan.deci_records WHERE value='Already'")
    records.check_rows(schemas)
    with pytest.raises(migration.MigrationError, match="expected 3 rows"):
        migration.counts(schemas, [records], verify=True)
    assert records.copy(schemas) == 2
    assert records.copy(schemas) == 0
    migration.counts(schemas, [records], verify=True)
    sql("UPDATE deci.deci_records SET value='new' WHERE digest='2'")
    with pytest.raises(migration.MigrationError, match="different"):
        records.check_rows(schemas)
    assert sql("SELECT value FROM deyan.deci_records WHERE digest='2'").scalar_one() == "New"


def test_ddl_preserves_local_foreign_keys_and_checks_collation():
    ddl = (
        "CREATE TABLE `deci_mini_identities` (\n  `subject` varchar(64) COLLATE utf8mb4_bin,"
        "\n  FOREIGN KEY (`learner_id`) REFERENCES `learners` (`id`)\n) ENGINE=InnoDB"
    )
    table = migration.Table("deci_mini_identities", ddl, ["subject"], ["subject"])
    copied = migration.target_ddl(table.name, ddl)
    assert copied.startswith("CREATE TABLE `deci`.`deci_mini_identities`")
    assert "REFERENCES `deci`.`learners`" in copied
    migration.check_structure([table], {table.name: ddl.replace("COLLATE", "CHARACTER SET utf8mb4 COLLATE")})
    with pytest.raises(migration.MigrationError, match="schema mismatch"):
        migration.check_structure([table], {table.name: ddl.replace("utf8mb4_bin", "utf8mb4_general_ci")})
    with pytest.raises(migration.MigrationError, match="cross-schema"):
        migration.target_ddl(table.name, ddl.replace("REFERENCES ", "REFERENCES `deyan`."))
    with pytest.raises(migration.MigrationError, match="unexpected definition"):
        migration.target_ddl("deyan_vocab_training_progress", ddl)


def test_copy_is_blocked_after_cutover(monkeypatch):
    monkeypatch.setattr(migration, "database_url", lambda: "mysql+pymysql://localhost/deci")
    for flag in ("--copy", "--resume"):
        monkeypatch.setattr(migration.sys, "argv", ["migrate_deci_database.py", flag])
        with pytest.raises(migration.MigrationError, match="before cutover"):
            migration.main()

def test_retired_glossaries_are_not_migration_targets():
    assert not any(name.startswith("deyan_vocab_") for name in migration.TABLES)


def test_mysql_review_resolves_only_pdf_entries(monkeypatch):
    from types import SimpleNamespace
    from deci import textbooks

    # No session is available here. A legacy table lookup would fail this test.
    mysql = SimpleNamespace(engine=SimpleNamespace(dialect=SimpleNamespace(name="mysql")))
    monkeypatch.setattr(textbooks, "db", mysql)
    row = {"entry_id": "book/vocab-001", "en": "sight"}
    monkeypatch.setattr(textbooks, "current_entries", lambda book: [row] if book == "book" else [])
    assert textbooks.find_word("deyan.old-id") is None
    assert textbooks.find_word("deyan.book/vocab-001") == row
    assert textbooks.entry_index(["old-id", "book/vocab-001"]) == {"book/vocab-001": row}
