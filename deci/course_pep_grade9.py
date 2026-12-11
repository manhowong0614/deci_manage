"""Source-traced local import of the supplied PEP Grade 9A textbook."""

from collections import defaultdict
from math import ceil
import json
from pathlib import Path

import click

from .course_lab import encoded
from .course_book_import import import_captured_book

FILE_SHA='25538732ec8a26780cfad5984fea5bccd7c755aa3a78686e8b10c1f8e2863de0'
EDITION_ID='pep-en-grade9a-25538732'
BOOK_ROUTE=dict(title='人教版英语九年级上册',stage='初中',grade=9,label='关',counts=dict(match=3,spell=3,phrase=1,sentence=1),
                optional=['phrase','sentence'],pass_percent=80)


def sections(book):
    rows=defaultdict(list)
    # Small groups within the textbook's Sections. No cross-unit reshuffling.
    for i,row in enumerate(book['entries']+book['primary'],1):
        group='A' if (row['reference_page']-1)%10<5 else 'B'
        rows[(row['unit'],group)].append((i,row))
    for (unit,section),items in sorted(rows.items()):
        items=sorted(items,key=lambda item:(item[1]['reference_page'],item[0]))
        k=ceil(len(items)/15)
        for idx in range(k):
            yield unit,section,idx+1,k,items[idx*len(items)//k:(idx+1)*len(items)//k]


def verify_capture(book):
    if (book.get('edition')!=EDITION_ID or book.get('source_sha256')!=FILE_SHA
            or len(book['entries'])!=484 or len(book['primary'])!=6 or len(book['pages'])!=142
            or [u['no'] for u in book['units']]!=list(range(1,9))
            or [q['unit'] for q in book['samples']]!=list(range(1,9))
            or book['reconciliation']['matched']!=432 or book['reconciliation']['only_alphabetical']):
        raise ValueError('Rejected incomplete or unreconciled textbook capture.')


def import_grade9(db_file,capture_file):
    data=Path(capture_file).read_bytes()
    book=json.loads(data)
    verify_capture(book)
    return import_captured_book(db_file,book,data,BOOK_ROUTE,sections(book),sentence_section='B',page_offset=9)


@click.command('course-lab-import-pep-grade9a')
@click.option('--db-file',type=click.Path(exists=True,path_type=Path),required=True)
@click.option('--capture',type=click.Path(exists=True,path_type=Path),required=True)
def import_grade9_command(db_file,capture):
    """Import the locally supplied PEP Grade 9A source. No external publication."""
    click.echo(encoded(import_grade9(db_file,capture)))
