"""Regression coverage for the standalone Deci application lifecycle."""

import pytest
from sqlalchemy import inspect

from app import create_app
from ext import db


@pytest.fixture
def app():
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "standalone-deci-test-secret-key" * 2,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        }
    )


def test_initialization_creates_only_deci_and_account_tables(app):
    client = app.test_client()
    assert client.get("/health/live").json == {"status": "ok", "application": "deci"}
    assert client.get("/health/ready").status_code == 503
    runner = app.test_cli_runner()
    for command in ("init-deci", "init-db", "init-deci"):
        result = runner.invoke(args=[command])
        assert result.exit_code == 0, result.output
    with app.app_context():
        assert set(inspect(db.engine).get_table_names()) == {
            "learners",
            "operators",
            "deci_write_locks",
            "deci_records",
            "deci_mini_identities",
            "deci_mini_program_config",
        }
    assert client.get("/health/ready").status_code == 200


def test_browser_pages_render_without_retired_templates(app):
    from deci import PAGES

    client = app.test_client()
    assert client.get("/").location.endswith("/deci")
    for page in PAGES:
        response = client.get("/deci/" + page, follow_redirects=True)
        assert response.status_code == 200, page
        assert b'data-owner="guest"' in response.data
        assert b"deyan" not in response.data
    assert client.get("/deci/static/app.css").status_code == 200
    for path in ("/login", "/admin/", "/learn/", "/api/workspace"):
        assert client.get(path).status_code == 404


def test_operator_can_be_provisioned_without_retired_admin(app):
    runner = app.test_cli_runner()
    assert runner.invoke(args=["init-deci"]).exit_code == 0
    result = runner.invoke(
        args=["deci-create-operator", "editor@example.com"], input="a-long-test-password\na-long-test-password\n"
    )
    assert result.exit_code == 0, result.output
    duplicate = runner.invoke(
        args=["deci-create-operator", "editor@example.com"], input="a-long-test-password\na-long-test-password\n"
    )
    assert duplicate.exit_code != 0
    token = runner.invoke(args=["deci-staff-token", "editor@example.com", "--role", "editor"])
    assert token.exit_code == 0, token.output
    response = app.test_client().get("/deci/v1/me", headers={"Authorization": "Bearer " + token.output.strip()})
    assert response.status_code == 401


def test_retired_schema_rejected_before_app_or_import_connects(tmp_path, monkeypatch):
    from tools.import_primary_batch import engine_for
    from tools.init_database import main as initialize_database

    monkeypatch.setenv("DECI_DATABASE_URL", "mysql+pymysql://localhost/deyan")
    with pytest.raises(RuntimeError, match="旧库 deyan"):
        create_app({"SECRET_KEY": "integration-test-secret" * 2})
    with pytest.raises(RuntimeError, match="旧库 deyan"):
        initialize_database()
    source = tmp_path / "legacy.ini"
    source.write_text("[MYSQL]\nuser=test\npassword=\nhost=localhost\ndatabase=DEYAN\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="旧库 deyan"):
        engine_for(source)


def test_configuration_uses_only_deci_settings(tmp_path, monkeypatch):
    from config import database_url
    from sqlalchemy.engine import make_url

    configuration = tmp_path / "deci.ini"
    configuration.write_text("[MYSQL]\nuser=tester\ndatabase=existing_textbooks\n", encoding="utf-8")
    monkeypatch.delenv("DECI_DATABASE_URL", raising=False)
    monkeypatch.setenv("DECI_MYSQL_CONFIG", str(configuration))
    monkeypatch.setenv("DEYAN_DATABASE_URL", "sqlite:///retired.db")
    url = make_url(database_url())
    assert (url.database, url.username) == ("existing_textbooks", "tester")
    monkeypatch.setenv("DECI_DATABASE_URL", "sqlite:///:memory:")
    assert database_url() == "sqlite:///:memory:"


def test_explicit_missing_configuration_does_not_use_default_database(tmp_path, monkeypatch):
    from config import database_url

    monkeypatch.delenv("DECI_DATABASE_URL", raising=False)
    monkeypatch.setenv("DECI_MYSQL_CONFIG", str(tmp_path / "missing.ini"))
    with pytest.raises(RuntimeError, match="DECI_MYSQL_CONFIG"):
        database_url()


def test_single_ini_settings_and_environment_precedence(tmp_path, monkeypatch):
    import config
    from redis import Redis

    for key in ("DECI_MYSQL_CONFIG", "DECI_DATABASE_URL", "DECI_REDIS_URL", "DECI_CACHE_NAMESPACE",
                "DECI_SECRET_KEY", "DECI_ENV", "DECI_COURSE_OSS_CONFIG"):
        monkeypatch.delenv(key, raising=False)
    local = tmp_path / "deci.ini"
    monkeypatch.setattr(config, "DEFAULT_INI", local)
    local.write_text("""
[MYSQL]
database = course_fixture
password = a%b
[REDIS]
host = 127.0.0.1
port = 12345
db = 6
username = fixture
password = demo:%@/+#
namespace = independent
[OSS]
bucket = fixture
[MAIN]
env = development
debug = 0
sql_echo = 0
secret_key = test-only-standalone-configuration-secret
""", encoding="utf-8-sig")
    app = create_app()
    with app.app_context():
        assert db.engine.url.database == "course_fixture"
        assert db.engine.url.password == "a%b"
    assert app.secret_key == "test-only-standalone-configuration-secret"
    assert not app.config["SESSION_COOKIE_SECURE"] and not app.debug
    assert app.config["DECI_COURSE_OSS_CONFIG"] == str(local)
    assert app.config["DECI_CACHE_NAMESPACE"] == "independent"
    options = Redis.from_url(app.config["DECI_REDIS_URL"]).connection_pool.connection_kwargs
    assert (options["host"], options["port"], options["db"]) == ("127.0.0.1", 12345, 6)
    assert (options["username"], options["password"]) == ("fixture", "demo:%@/+#")
    assert not options.get("decode_responses")
    assert "deci_read_cache" not in create_app({"TESTING": True}).extensions

    monkeypatch.setenv("DECI_ENV", "production")
    monkeypatch.setenv("DECI_REDIS_URL", "")
    monkeypatch.setenv("DECI_SECRET_KEY", "another-test-only-secret-in-environment")
    monkeypatch.setenv("DECI_COURSE_OSS_CONFIG", str(tmp_path / "media.ini"))
    app = create_app()
    assert app.config["SESSION_COOKIE_SECURE"] and "deci_read_cache" not in app.extensions
    assert app.secret_key == "another-test-only-secret-in-environment"
    assert app.config["DECI_COURSE_OSS_CONFIG"] == str(tmp_path / "media.ini")


def test_incorrect_mysql_key_does_not_select_a_default_database(tmp_path, monkeypatch):
    import config

    local = tmp_path / "wrong.ini"
    local.write_text("[MYSQL]\nother_db = unrelated\n", encoding="utf-8")
    monkeypatch.delenv("DECI_DATABASE_URL", raising=False)
    monkeypatch.setenv("DECI_MYSQL_CONFIG", str(local))
    with pytest.raises(RuntimeError, match="database"):
        config.database_url()


def test_local_setup_preserves_existing_secrets_and_redis_settings(tmp_path, monkeypatch):
    import config
    from tools import setup_local

    monkeypatch.setattr(setup_local, "ROOT", tmp_path)
    (tmp_path / "config.example.ini").write_text("[MYSQL]\ndatabase=example\n[REDIS]\nport=12345\n", encoding="utf-8")
    setup_local.main()
    ini = tmp_path / "instance" / "deci.ini"
    original = ini.read_bytes()
    setup_local.main()
    assert original == ini.read_bytes()
    assert len(config.read_ini(ini)["MAIN"]["secret_key"]) >= 32
    assert config.read_ini(ini)["REDIS"]["port"] == "12345"
    assert not (tmp_path / ".env").exists()
