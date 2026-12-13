from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import ProgrammingError

from app import create_app
from deci import course_lab, course_mysql
from ext import db


@pytest.fixture
def app():
    return create_app(dict(TESTING=True, SECRET_KEY="mysql-course-test-secret-not-for-production",
                           SQLALCHEMY_DATABASE_URI="sqlite://"))


def test_course_mysql_rows_and_bound_parameters():
    engine = create_engine("sqlite://")
    with engine.connect() as sqlite:
        row_source = sqlite.exec_driver_sql("SELECT 1 AS number, '你好' AS label")

        class Connection:
            def exec_driver_sql(self, statement, parameters):
                assert statement == "SELECT %s AS number, '%%ready' AS label"
                assert parameters == ("a?%b",)
                return row_source

        result = course_mysql.MySQLCourseConnection(Connection()).execute(
            "SELECT ? AS number, '%ready' AS label", ("a?%b",)
        )
        row = result.fetchone()
        assert tuple(row) == (1, "你好")
        assert row["number"] == row[0] == 1
        assert dict(row) == {"number": 1, "label": "你好"}
        assert result.fetchone() is None
    engine.dispose()


def test_mysql_ignores_the_sqlite_course_setting(app, monkeypatch):
    app.config["DECI_COURSE_LAB_DB"] = "/never-open/deci-course-lab.sqlite3"
    mysql = SimpleNamespace(dialect=SimpleNamespace(name="mysql"))
    marker = object()

    @contextmanager
    def course_connection(engine, write=False):
        assert (engine, write) == (mysql, True)
        yield marker

    monkeypatch.setattr(course_mysql, "mysql_course_database", course_connection)
    with app.app_context():
        monkeypatch.setitem(db.engines, None, mysql)
        with course_lab.database(write=True) as connection:
            assert connection is marker


def test_missing_mysql_table_does_not_fall_back_to_sqlite(app, monkeypatch):
    class MissingTable:
        @contextmanager
        def connect(self):
            raise ProgrammingError("SELECT 1", (), RuntimeError(1146, "not installed"))
            yield

        dialect = SimpleNamespace(name="mysql")

    app.config["DECI_COURSE_LAB_DB"] = "/never-open/deci-course-lab.sqlite3"
    with app.app_context():
        monkeypatch.setitem(db.engines, None, MissingTable())
        with pytest.raises(course_lab.PilotError) as err:
            with course_lab.database():
                pass
        assert (err.value.code, err.value.status) == ("COURSE_NOT_OPEN", 404)
