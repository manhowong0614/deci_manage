"""Course editions and declarative checkpoint policies, independent of school stage."""

import json
from flask import has_request_context, request

from . import store as s
from .course_approval import BOOK_STATES, decision_filter
from .course_lab import EDITION
from .course_mysql import MySQLCourseConnection
from .read_cache import public_course
from .course_route_selection import DEFAULT_COUNTS, SKILLS

SELECTION='course_route_book'
BEIJING_GRADE3B='bjpress-en-grade3b-9787200191783'
PRINTED_LESSONS='按教材原有课次设关，复习课保留在原位置。'
COURSE_PLANS={
    EDITION:(28,PRINTED_LESSONS),
    BEIJING_GRADE3B:(28,PRINTED_LESSONS),
    'pep-en-grade9a-25538732':(38,'先按教材 Unit 和 Section 分段，再按词表顺序拆关，每组最多 15 条。'),
    'pep-en-senior-compulsory1-cd1b44e5':(26,'保留 Welcome Unit 和 Unit 1–5，在各单元内按原词表顺序均衡分组，每组最多 15 条。'),
}


def coverage(book, loaded):
    planned, rule=COURSE_PLANS.get(book['id'],(loaded,'按教材单元和教师配置的课次设关。'))
    return dict(loaded=loaded,planned=planned,partial=loaded<planned,rule=rule)


def beijing_route(volume='三年级上册'):
    return dict(title=f'北京版英语{volume}', stage='小学', grade=3, label='课', edition='北京版',
                volume=volume, counts=DEFAULT_COUNTS, pass_percent=80)


def bookshelf(conn):
    return public_course("route-editions", None, lambda: load_bookshelf(conn))


def load_bookshelf(conn, edition=None):
    params = (edition,) if edition is not None else ()
    if isinstance(conn, MySQLCourseConnection):
        scope = ' AND r.edition_id=?' if params else ''
        released = {row[0] for row in conn.execute(f"""SELECT DISTINCT edition_id
            FROM deci_course_review_item r WHERE kind='target' AND state='approved'{scope} AND {decision_filter('r')}""", params)}
    else:
        released = None
    scope = 'e.id=? AND ' if params else ''
    rows=conn.execute(f'''SELECT e.id,e.title,e.manifest_json FROM deci_course_edition e WHERE {scope}EXISTS (
                         SELECT 1 FROM deci_course_unit u JOIN deci_course_lesson l ON l.unit_id=u.id
                         WHERE u.edition_id=e.id) ORDER BY e.id''', params)
    result=[]
    for row in rows:
        if released is not None and row['id'] not in released:
            continue
        manifest=json.loads(row['manifest_json'])
        if 'source_review' in manifest and manifest['source_review'] not in BOOK_STATES:
            continue
        raw=manifest.get('route')
        if row['id']==EDITION and raw is None:
            raw=beijing_route()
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
    # Writes must see the live approval state. Only inspect the requested edition.
    books = load_bookshelf(conn, id_) if has_request_context() and request.method != 'GET' else bookshelf(conn)
    book=next((book for book in books if book['id']==id_),None)
    s.check(book is not None,'NOT_FOUND',404)
    return book


def book_choice(books):
    saved=s.get(SELECTION,'current')
    return saved if any(b['id']==saved for b in books) else books[0]['id'] if books else None


def selected_course(conn):
    books = bookshelf(conn) if conn else []
    selected = book_choice(books)
    return next((book for book in books if book['id'] == selected), None)


def choose(id_):
    s.put(SELECTION,'current',id_)


def public(book):
    return {k:book[k] for k in ('id','title','stage','grade','label','edition','volume','cover_url','unit_labels')}
