"""MySQL connection for the course catalog and anonymous course rounds."""

from contextlib import contextmanager
from pathlib import Path

import click
from flask.cli import with_appcontext
from sqlalchemy.exc import DBAPIError

SCHEMA = Path(__file__).resolve().parents[1] / "migrations" / "20261212_deci_course_mysql.sql"


class CourseSchemaMissing(Exception):
    """The MySQL course migration has not been installed."""


class CourseRow:
    """Keep both named and positional access for the shared course queries."""

    def __init__(self, row):
        self.row = row

    def keys(self):
        return self.row._mapping.keys()

    def __getitem__(self, key):
        return self.row._mapping[key] if isinstance(key, str) else self.row[key]

    def __iter__(self):
        return iter(self.row)


class CourseResult:
    def __init__(self, result):
        self.result = result

    def fetchone(self):
        row = self.result.fetchone()
        return CourseRow(row) if row is not None else None

    def fetchall(self):
        return list(self)

    def __iter__(self):
        return (CourseRow(row) for row in self.result)


class MySQLCourseConnection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, statement, parameters=()):
        # Course statements are fixed SQL with ? bind markers. Passing values
        # separately keeps question marks and percent signs in data intact.
        if parameters:
            statement = statement.replace("%", "%%").replace("?", "%s")
        result = self.connection.exec_driver_sql(statement, tuple(parameters))
        return CourseResult(result)

    def insert_many(self, statement, parameters):
        statement = statement.replace("%", "%%").replace("?", "%s")
        for offset in range(0,len(parameters),200):
            self.connection.exec_driver_sql(statement, parameters[offset:offset+200])

    def has_table(self, name):
        return self.execute(
            "SELECT 1 FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=?", (name,)
        ).fetchone() is not None


@contextmanager
def mysql_course_database(engine, write=False):
    """Use the configured application schema, with no runtime schema changes."""
    try:
        with (engine.begin() if write else engine.connect()) as connection:
            store = MySQLCourseConnection(connection)
            if write:
                # Preserve the legacy BEGIN IMMEDIATE serialization for preview
                # requests, including a retry using the same opening/action key.
                lock = store.execute("SELECT id FROM deci_course_write_lock WHERE id=1 FOR UPDATE").fetchone()
                if lock is None:
                    raise CourseSchemaMissing
            yield store
    except DBAPIError as error:
        if getattr(error.orig, "args", ())[:1] == (1146,):
            raise CourseSchemaMissing from error
        raise


@click.command("course-mysql-init")
@with_appcontext
def init_mysql_command():
    """Create the course tables in the configured MySQL schema."""
    from ext import db

    if db.engine.dialect.name != "mysql":
        raise click.ClickException("This command requires the application MySQL database.")
    source = SCHEMA.read_text(encoding="utf-8")
    sql = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("--"))
    with db.engine.begin() as connection:
        for statement in sql.split(";"):
            if statement.strip():
                connection.exec_driver_sql(statement.strip())
        from .phonics_store import install
        install(MySQLCourseConnection(connection))
    click.echo("MySQL course schema ready.")
