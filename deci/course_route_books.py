"""Course editions and declarative checkpoint policies, independent of school stage."""

import json

from . import store as s
from .course_lab import EDITION
from .course_route_selection import DEFAULT_COUNTS, SKILLS

SELECTION='course_route_book'


def bookshelf(conn):
    rows=conn.execute('''SELECT e.id,e.title,e.manifest_json FROM deci_course_edition e WHERE EXISTS (
                         SELECT 1 FROM deci_course_unit u JOIN deci_course_lesson l ON l.unit_id=u.id
                         WHERE u.edition_id=e.id) ORDER BY e.id''')
    result=[]
    for row in rows:
        manifest=json.loads(row['manifest_json'])
        raw=manifest.get('route')
        if row['id']==EDITION and raw is None:
            raw=dict(title='北京版英语三年级上册',stage='小学',grade=3,label='课',edition='北京版',
                     volume='三年级上册',counts=DEFAULT_COUNTS,pass_percent=80)
        if not isinstance(raw,dict):
            continue
        counts=raw.get('counts',{})
        size=raw.get('pass_percent',80)
        optional=raw.get('optional',[])
        s.check(set(counts)==set(SKILLS) and all(type(n) is int and 0<=n<=3 for n in counts.values())
                and 2<=sum(counts.values())<=10 and type(size) is int and 50<=size<=100
                and type(optional) is list and all(k in ('phrase','sentence') for k in optional)
                and sum(counts[k] for k in SKILLS if k not in optional)>=2
                and counts['match']!=1,'COURSE_ROUTE_NOT_READY',409)
        volume=raw.get('volume') or manifest.get('volume') or row['title']
        result.append(dict(id=row['id'],title=raw.get('title') or row['title'],stage=raw.get('stage',''),grade=raw.get('grade'),
                           edition=raw.get('edition') or manifest.get('publisher') or '其他版本',volume=volume,
                           cover_url=raw.get('cover_url') or manifest.get('cover_url'),unit_labels=raw.get('unit_labels') or {},
                           label=raw.get('label','关'),counts=counts,pass_percent=size,optional=optional))
    return sorted(result,key=lambda book:(book.get('grade') or 99,book['id']))


def book_policy(conn,id_):
    book=next((book for book in bookshelf(conn) if book['id']==id_),None)
    s.check(book is not None,'NOT_FOUND',404)
    return book


def book_choice(books):
    saved=s.get(SELECTION,'current')
    return saved if any(b['id']==saved for b in books) else books[0]['id'] if books else None


def choose(id_):
    s.put(SELECTION,'current',id_)


def public(book):
    return {k:book[k] for k in ('id','title','stage','grade','label','edition','volume','cover_url','unit_labels')}
