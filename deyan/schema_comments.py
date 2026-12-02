"""Backfill missing MySQL comments without changing column definitions."""
import re

import click
from flask.cli import with_appcontext
from sqlalchemy import String, inspect

from ext import db


@click.command('schema-comments')
@click.option('--apply', is_flag=True, help='Apply missing comments. The default is a dry run.')
@with_appcontext
def schema_comments(apply):
    with db.engine.begin() as conn:
        if conn.dialect.name != 'mysql' or conn.engine.url.database != 'deyan':
            raise click.ClickException('This command requires the MySQL deyan database.')
        inspector = inspect(conn)
        quote = conn.dialect.identifier_preparer.quote_identifier
        literal = String().dialect_impl(conn.dialect).literal_processor(conn.dialect)
        existing = set(inspector.get_table_names())
        modeled = set(db.metadata.tables)
        if existing != modeled:
            raise click.ClickException(f'Table mismatch: missing {sorted(modeled-existing)}, unmanaged {sorted(existing-modeled)}.')
        plans = []
        for table in db.metadata.sorted_tables:
            name = quote(table.name)
            columns = inspector.get_columns(table.name)
            if set(table.columns.keys()) != {column['name'] for column in columns}:
                raise click.ClickException(f'Column mismatch in {table.name}.')
            missing = [column['name'] for column in columns if not column.get('comment')]
            table_missing = not inspector.get_table_comment(table.name)['text']
            clauses = []
            if missing:
                ddl = conn.exec_driver_sql(f'SHOW CREATE TABLE {name}').one()[1]
                definitions = {match.group(1): match.group(0).strip().removesuffix(',')
                               for match in re.finditer(r'^\s+`([^`]+)` [^\n]+$', ddl, re.M)}
                for column in missing:
                    if column not in definitions or not table.columns[column].comment:
                        raise click.ClickException(f'Cannot determine the definition or comment for {table.name}.{column}.')
                    clauses.append(f'MODIFY COLUMN {definitions[column]} COMMENT {literal(table.columns[column].comment)}')
            if table_missing:
                if not table.comment:
                    raise click.ClickException(f'Missing model comment for {table.name}.')
                clauses.append(f'COMMENT = {literal(table.comment)}')
            if clauses:
                plans.append((name, clauses, len(missing), int(table_missing)))
        for name, clauses, count, table_count in plans:
            if apply:
                conn.exec_driver_sql(f'ALTER TABLE {name} ' + ', '.join(clauses))
            click.echo(f'{name}: {table_count} table comment, {count} column comments')
        click.echo(f'{"Applied" if apply else "Dry run"}: {len(plans)} tables to update out of {len(existing)}.')
