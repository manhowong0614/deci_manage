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
