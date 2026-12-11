"""Development import for the supplied PEP Senior High compulsory volume 1."""

from collections import Counter, defaultdict
import json
from math import ceil
from pathlib import Path

import click

from .course_lab import encoded
from .course_book_import import import_captured_book


EDITION_ID='pep-en-senior-compulsory1-cd1b44e5'
FILE_SHA='cd1b44e52f16fdcab17481b012ef5d343b2c1a2009b7f46d2884915d665063da'
UNIT_COUNTS=(54,55,69,59,74,51)
BOOK_ROUTE=dict(title='人教版高中英语必修第一册',edition='人教版',stage='高中',grade=10,volume='必修第一册',label='关',
                counts=dict(match=3,spell=3,phrase=1,sentence=1),optional=['phrase','sentence'],pass_percent=80)


def verify_capture(book):
    unit_ids=list(range(1,7))
    if (book.get('edition')!=EDITION_ID or book.get('source_sha256')!=FILE_SHA
            or book.get('stage')!='高中' or book.get('grade')!=10 or book.get('primary')
            or [page.get('file_page') for page in book['pages']]!=list(range(1,139))
            or [u['no'] for u in book['units']]!=unit_ids or [q['unit'] for q in book['samples']]!=unit_ids
            or [u.get('label') for u in book['units']]!=['Welcome Unit',*(f'Unit {n}' for n in range(1,6))]
            or Counter(x['unit'] for x in book['entries'])!=dict(zip(unit_ids,UNIT_COUNTS))
            or book['reconciliation']!=dict(alphabetical_count=362,matched=362,only_alphabetical=[],only_unit=[])):
        raise ValueError('Rejected an incomplete or unreconciled PEP Senior High capture.')
    for item in book['entries']:
        if (not 119<=item['file_page']<=124 or not item['senses']
                or any(0xe000<=ord(s)<=0xf8ff for s in item['phonetic'])):
            raise ValueError('A Senior High glossary entry lacks clean source evidence.')


def checkpoints(book):
    by_unit=defaultdict(list)
    for i,row in enumerate(book['entries'],1):
        by_unit[row['unit']].append((i,row))
    for unit,rows in sorted(by_unit.items()):
        # Word order follows the actual unit glossary. Balance group sizes instead of
        # leaving a final tiny checkpoint that cannot build a valid round.
        groups=ceil(len(rows)/15)
        for i in range(groups):
            yield unit,'vocab',i+1,groups,rows[i*len(rows)//groups:(i+1)*len(rows)//groups]


def import_high1(db_file,capture_file):
    data=Path(capture_file).read_bytes()
    book=json.loads(data)
    verify_capture(book)
    route={**BOOK_ROUTE,'unit_labels':{str(u['no']):u['label'] for u in book['units']}}
    return import_captured_book(db_file,book,data,route,checkpoints(book),sentence_section='vocab',page_offset=7)


@click.command('course-lab-import-pep-high1')
@click.option('--db-file',type=click.Path(exists=True,path_type=Path),required=True)
@click.option('--capture',type=click.Path(exists=True,path_type=Path),required=True)
def import_high1_command(db_file,capture):
    """Import the locally supplied PEP Senior High compulsory volume 1."""
    click.echo(encoded(import_high1(db_file,capture)))


if __name__=='__main__':
    import_high1_command()
