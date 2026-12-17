"""Create the configured MySQL database and initialize Deci tables."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from app import create_app
from config import application_database_url, database_url


def main():
    url = application_database_url(database_url())
    if url.get_backend_name() != "mysql" or not url.database:
        raise SystemExit("This command requires a named MySQL database.")
    try:
        server = create_engine(url._replace(database=None), connect_args={"connect_timeout": 8}, hide_parameters=True)
        try:
            name = server.dialect.identifier_preparer.quote_identifier(url.database)
            with server.connect() as connection:
                connection.exec_driver_sql(
                    f"CREATE DATABASE IF NOT EXISTS {name} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
        finally:
            server.dispose()
        result = create_app().test_cli_runner().invoke(args=["init-deci"])
        if result.exit_code:
            raise result.exception
        print(result.output.strip())
    except SQLAlchemyError as exc:
        original = getattr(exc, "orig", exc)
        code = original.args[0] if original.args and isinstance(original.args[0], int) else "unknown"
        print(f"Could not initialize Deci (MySQL error {code}). Check instance/deci.ini.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
