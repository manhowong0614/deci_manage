from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import SQLAlchemyError
from deci_mysql_connection import mysql_url
try:
    eng = create_engine(mysql_url(),connect_args={'connect_timeout':5,'read_timeout':15},hide_parameters=True)
    with eng.connect() as conn:
        assert conn.scalar(text('SELECT DATABASE()'))=='deyan'
        print('Database: deyan (MySQL)')
        print('Active entries and books:',tuple(conn.execute(text('SELECT count(*),count(distinct book_id) FROM deyan_vocab_entry WHERE is_active=1')).one()))
        expected=['learners','deci_records','deci_write_locks','deci_mini_identities']
        print('Missing tables:',[t for t in expected if not inspect(conn).has_table(t)])
except SQLAlchemyError as exc:
    orig=getattr(exc,'orig',exc)
    print('Database check failed; driver code:',orig.args[0])
    raise SystemExit(1)
