"""Copy the Deci subset of deyan to an independent deci schema on the same MySQL server.

Default: read-only inventory of the configured schema. --copy needs an empty target. --resume only adds
missing rows after validating every existing row. No source writes or URL edits.
"""

import argparse
from dataclasses import dataclass
from graphlib import TopologicalSorter
from pathlib import Path
import re
import sys

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config import database_url
from deci.course_mysql import SCHEMA


SOURCE = "deyan"
TARGET = "deci"
COURSE_TABLES = set(re.findall(r"CREATE TABLE IF NOT EXISTS `(\w+)`", SCHEMA.read_text(encoding="utf-8")))
CORE = {"deci_records", "deci_mini_identities", "deci_write_locks", "deci_mini_program_config"}
TABLES = COURSE_TABLES | CORE | {"learners", "operators"}
# The source also owns non-Deci accounts. Preserve IDs only for Deci participants.
SCOPE = {
    "learners": """(EXISTS (SELECT 1 FROM deyan.deci_mini_identities i WHERE i.learner_id=s.id)
        OR EXISTS (SELECT 1 FROM deyan.deci_records r WHERE r.owner=CONCAT('learner:',s.id)))""",
    "operators": "EXISTS (SELECT 1 FROM deyan.deci_records r WHERE r.owner=CONCAT('staff:',s.id))",
}
BATCH = 48


class MigrationError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise MigrationError(message)


def ident(name):
    require(re.fullmatch(r"[a-zA-Z0-9_]+", name), "Unsupported SQL identifier")
    return f"`{name}`"


@dataclass
class Table:
    name: str
    ddl: str
    columns: list
    primary: list

    @property
    def scope(self):
        return SCOPE.get(self.name, "1")

    @property
    def join(self):
        return " AND ".join(f"s.{ident(key)}=d.{ident(key)}" for key in self.primary)

    def check_rows(self, conn):
        # Null-safe binary comparisons also catch case-only changes under a CI collation.
        different = " OR ".join(
            f"NOT (CAST(d.{ident(col)} AS BINARY) <=> CAST(s.{ident(col)} AS BINARY))" for col in self.columns
        )
        sql = f"""SELECT 1 FROM deci.{ident(self.name)} d
                  LEFT JOIN deyan.{ident(self.name)} s ON {self.join}
                  WHERE s.{ident(self.primary[0])} IS NULL OR NOT ({self.scope}) OR {different} LIMIT 1"""
        require(conn.exec_driver_sql(sql).first() is None, f"{self.name}: target contains different or extra data")

    def copy(self, conn):
        src = f"deyan.{ident(self.name)}"
        dst = f"deci.{ident(self.name)}"
        columns = ",".join(map(ident, self.columns))
        values = ",".join("s." + ident(col) for col in self.columns)
        insert = f"INSERT INTO {dst} ({columns}) SELECT {values} FROM {src} s"
        missing = f"LEFT JOIN {dst} d ON {self.join} WHERE d.{ident(self.primary[0])} IS NULL AND {self.scope}"
        if self.name != "deci_records":
            added = conn.exec_driver_sql(f"{insert} {missing}").rowcount
            conn.commit()
            return added

        # Keep multi-GB JSON on the server. Only composite primary keys cross the wire.
        keys = ",".join("s." + ident(k) for k in self.primary)
        todo = conn.exec_driver_sql(f"SELECT {keys} FROM {src} s {missing} ORDER BY {keys}").all()
        placeholder = "(" + ",".join(["%s"] * len(self.primary)) + ")"
        for i in range(0, len(todo), BATCH):
            batch = todo[i : i + BATCH]
            args = tuple(v for key in batch for v in key)
            markers = ",".join([placeholder] * len(batch))
            added = conn.exec_driver_sql(f"{insert} WHERE ({keys}) IN ({markers})", args).rowcount
            require(added == len(batch), "Source keys changed during copy")
            conn.commit()
            if i % (BATCH * 20) == 0:
                print(f"deci_records: {i + added}/{len(todo)}", flush=True)
        return len(todo)


def target_ddl(name, definition):
    require(
        name in TABLES and definition.startswith("CREATE TABLE " + ident(name) + " ("), f"{name}: unexpected definition"
    )
    require("ENGINE=InnoDB" in definition, f"{name}: requires InnoDB")
    require(not re.search(r"REFERENCES\s+`[^`]+`\.", definition), f"{name}: cross-schema reference")
    sql = definition.replace("CREATE TABLE ", "CREATE TABLE `deci`.", 1)
    return sql.replace("REFERENCES `", "REFERENCES `deci`.`")


def definitions(conn, schema):
    rows = conn.exec_driver_sql(
        "SELECT table_name,engine FROM information_schema.tables WHERE table_schema=%s", (schema,)
    ).all()
    names = {name for name, _ in rows}
    unexpected = names - TABLES if schema == TARGET else {t for t in names - TABLES if t.startswith("deci_")}
    require(not unexpected, f"{schema}: unexpected tables {sorted(unexpected)}")
    if schema == SOURCE:
        require(TABLES <= names, f"Missing source tables: {sorted(TABLES - names)}")
    triggers = conn.exec_driver_sql(
        "SELECT event_object_table FROM information_schema.triggers WHERE trigger_schema=%s", (schema,)
    ).scalars()
    require(not TABLES.intersection(triggers), f"{schema}: review triggers before migration")
    return {
        t: conn.exec_driver_sql(f"SHOW CREATE TABLE {ident(schema)}.{ident(t)}").one()[1]
        for t in sorted(names & TABLES)
    }


def plan(conn):
    ddl = definitions(conn, SOURCE)
    columns = {t: [] for t in ddl}
    keys = {t: [] for t in ddl}
    parents = {t: set() for t in ddl}
    for name, column, extra in conn.exec_driver_sql("""SELECT table_name,column_name,extra
            FROM information_schema.columns WHERE table_schema='deyan' ORDER BY ordinal_position"""):
        if name in ddl:
            require(
                not re.search(r"VIRTUAL GENERATED|STORED GENERATED|INVISIBLE", extra), f"{name}: unsupported column"
            )
            columns[name].append(column)
    for name, key, col, schema, parent in conn.exec_driver_sql("""SELECT table_name,constraint_name,column_name,
            referenced_table_schema,referenced_table_name FROM information_schema.key_column_usage
            WHERE table_schema='deyan' ORDER BY ordinal_position"""):
        if name not in ddl:
            continue
        if key == "PRIMARY":
            keys[name].append(col)
        if parent:
            require(schema == SOURCE and parent in ddl, f"{name}: unexpected FK dependency {parent}")
            parents[name].add(parent)
    tables = []
    for name in TopologicalSorter(parents).static_order():
        require(keys[name] and columns[name], f"{name}: missing primary key or columns")
        target_ddl(name, ddl[name])
        tables.append(Table(name, ddl[name], columns[name], keys[name]))
    return tables


def check_structure(tables, existing):
    def normalize(ddl):
        # Replaying SHOW CREATE may spell out the charset already specified by COLLATE.
        ddl = ddl.replace(" CHARACTER SET utf8mb4 COLLATE utf8mb4_", " COLLATE utf8mb4_")
        return re.sub(r" AUTO_INCREMENT=\d+\b", "", ddl)

    for t in tables:
        if t.name in existing:
            require(normalize(t.ddl) == normalize(existing[t.name]), f"{t.name}: schema mismatch")
    require(set(existing) <= {t.name for t in tables}, "Unexpected target table")


def check_foreign_keys(conn):
    external = conn.exec_driver_sql("""SELECT count(*) FROM information_schema.key_column_usage
        WHERE table_schema='deci' AND referenced_table_schema <> 'deci'""").scalar_one()
    require(not external, "Cross-schema foreign key in target")


def check_accounts(conn, schema=SOURCE):
    db = ident(schema)
    for role, table in (("staff", "operators"), ("learner", "learners")):
        missing = conn.exec_driver_sql(f"""SELECT 1 FROM {db}.deci_records r
            WHERE SUBSTRING_INDEX(owner,':',1)='{role}'
              AND NOT EXISTS (SELECT 1 FROM {db}.{table} s WHERE r.owner=CONCAT('{role}:',s.id)) LIMIT 1""")
        require(missing.first() is None, f"Unresolved {role} references in deci_records")


def counts(conn, tables, verify=False):
    total = 0
    for t in tables:
        n = conn.exec_driver_sql(f"SELECT COUNT(*) FROM deyan.{ident(t.name)} s WHERE {t.scope}").scalar_one()
        if verify:
            copied = conn.exec_driver_sql(f"SELECT COUNT(*) FROM deci.{ident(t.name)}").scalar_one()
            require(n == copied, f"{t.name}: expected {n} rows, found {copied}")
            t.check_rows(conn)
        total += n
        print(f"{t.name}: {n}", flush=True)
    print(f"{len(tables)} tables, {total} rows", flush=True)


def check_independent_database(conn):
    """Audit the live schema without requiring access to the old application."""
    tables = set(definitions(conn, TARGET))
    require(tables == TABLES, f"Missing target tables: {sorted(TABLES - tables)}")
    check_foreign_keys(conn)
    check_accounts(conn, TARGET)
    total = sum(conn.exec_driver_sql(f"SELECT COUNT(*) FROM deci.{ident(t)}").scalar_one() for t in sorted(tables))
    print(f"deci: {len(tables)} tables, {total} rows. Account references and foreign key scope checked.")


def run(conn, action):
    if action == "check" and conn.exec_driver_sql("SELECT DATABASE()").scalar_one() == TARGET:
        check_independent_database(conn)
        return
    schemas = dict(
        conn.exec_driver_sql("""SELECT schema_name, default_collation_name
        FROM information_schema.schemata WHERE schema_name IN ('deyan','deci')""").all()
    )
    require(SOURCE in schemas, "The configured account cannot read deyan")
    tables = plan(conn)
    check_accounts(conn)
    if action == "check":
        counts(conn, tables)
        if TARGET not in schemas:
            print("Target deci is missing or not accessible")
            return
    require(TARGET in schemas, "Create an empty deci database and grant access before copying")
    require(schemas[SOURCE] == schemas[TARGET], "Schema collations differ")
    existing = definitions(conn, TARGET)
    check_structure(tables, existing)
    check_foreign_keys(conn)
    if action == "check":
        print(f"Target: {len(existing)} existing tables. Read-only checks complete.")
        return
    if action in ("copy", "resume"):
        require(
            conn.exec_driver_sql("SELECT @@SESSION.foreign_key_checks AND @@SESSION.unique_checks").scalar_one(),
            "Foreign keys and unique constraints must be enabled",
        )
        require(action == "resume" or not existing, "Target is not empty. Use --verify or review before --resume")
        for t in tables:
            if t.name in existing:
                t.check_rows(conn)
        for t in tables:
            if t.name not in existing:
                conn.exec_driver_sql(target_ddl(t.name, t.ddl).replace("%", "%%"))
        created = definitions(conn, TARGET)
        require(set(created) == TABLES, "Incomplete target schema")
        check_structure(tables, created)
        check_foreign_keys(conn)
        for t in tables:
            print(f"Copied {t.name}: {t.copy(conn)}", flush=True)
    conn.commit()
    conn.exec_driver_sql("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
    latest = plan(conn)
    check_accounts(conn)
    final = definitions(conn, TARGET)
    require(set(final) == TABLES, f"Target missing tables: {sorted(TABLES - set(final))}")
    check_structure(latest, final)
    check_foreign_keys(conn)
    counts(conn, latest, verify=True)
    print("Verified structure, keys, scoped accounts, counts and every column. Application settings unchanged.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    for flag in ("check", "copy", "resume", "verify"):
        modes.add_argument("--" + flag, action="store_const", const=flag, dest="action")
    args = parser.parse_args()
    action = args.action or "check"
    url = make_url(database_url())
    require(url.get_backend_name() == "mysql" and url.database in (SOURCE, TARGET), "Expected deyan or deci MySQL")
    require(action in ("check", "verify") or url.database == SOURCE, "Copy must run before cutover from deyan")
    engine = create_engine(
        url,
        hide_parameters=True,
        isolation_level="REPEATABLE READ",
        connect_args={"connect_timeout": 8, "read_timeout": 600},
    )
    try:
        with engine.connect() as conn:
            if action in ("copy", "resume"):
                require(
                    conn.exec_driver_sql("SELECT GET_LOCK('deci.schema.copy.v1',0)").scalar_one() == 1,
                    "Another copy is running",
                )
                conn.exec_driver_sql("SET SESSION innodb_lock_wait_timeout = 10")
            run(conn, action)
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except MigrationError as exc:
        sys.exit(str(exc))
    except SQLAlchemyError as exc:
        code = getattr(getattr(exc, "orig", None), "args", ["unknown"])[0]
        sys.exit(
            f"MySQL migration stopped (code {code if isinstance(code, int) else 'unknown'}). No cutover performed."
        )
