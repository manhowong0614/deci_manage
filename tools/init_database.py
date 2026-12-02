"""Create only the deyan database, then initialize its learning tables."""
import sys
import re
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from config import database_url


def main():
    url = make_url(database_url())
    if url.get_backend_name() != 'mysql' or url.database != 'deyan':
        raise SystemExit('This command requires a MySQL URL with database deyan.')
    try:
        # URL.set skips None, so explicitly clear the schema for the first connection.
        server = create_engine(url._replace(database=None), connect_args={'connect_timeout': 8}, hide_parameters=True)
        with server.connect() as conn:
            conn.execute(text('CREATE DATABASE IF NOT EXISTS `deyan` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci'))
        server.dispose()
        from app import create_app
        from deyan.courses import seed_courses
        from ext import db
        with create_app().app_context():
            db.create_all()
            imported = seed_courses()
        print(f'Database deyan and portal tables are ready. Imported {imported} courses.')
    except SQLAlchemyError as exc:
        original = getattr(exc, 'orig', exc)
        code = original.args[0] if original.args and isinstance(original.args[0], int) else 'unknown'
        if code == 1045:
            print('MySQL rejected the login (1045). Check the account, password, and permitted client address.')
        else:
            print(f'Could not initialize deyan (MySQL error {code}).')
        if len(original.args) > 1:
            source = re.search(r"@'([^']+)'", str(original.args[1]))
            if source:
                print('MySQL observed client address:', source.group(1))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
