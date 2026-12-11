"""Private learner notices and a shared broadcast feed. No external push."""
from flask import request

from . import store as s
from .accounts import day, paginate
from .api import endpoint

PUBLIC = 'inbox:public'


def send(key, kind, title, detail, target='', *, owner=None, stage=None):
    identifier = s.digest([kind, key])
    if not s.get('inbox_message', identifier, owner=owner):
        s.put('inbox_message', identifier, dict(id=identifier, kind=kind, title=title, detail=detail,
              target=target, stage=stage, at=s.now(), revision=1), owner=owner)


def word_added(kind, identifier, word):
    current_day = day()
    key = s.digest([kind, current_day])
    row = s.get('inbox_message', key, dict(id=key, kind=kind, target=kind, at=s.now(), revision=0, entries={}))
    if identifier in row['entries']:
        return
    row['entries'][identifier] = word[:50]
    row['at'] = s.now()
    row['revision'] += 1
    s.put('inbox_message', key, row)


def textbook(book_id, book):
    title = ' '.join(filter(None, (book.get('edition'), book.get('grade'), book.get('volume'))))
    send(book_id, 'textbook', '新教材已上架', title or '有新的教材词表可查看。', 'textbook', owner=PUBLIC, stage=book.get('stage'))


def feed():
    options = s.get('inbox_options', 'me', {})
    muted = options.get('muted', [])
    stage = s.profile()['stage']
    marks = s.get('inbox_marks', 'me', {})
    rows = s.records('inbox_message') + [r for r in s.records('inbox_message', owner=PUBLIC)
                                       if not r.get('stage') or r['stage'] == stage]
    if options.get('daily_reminder', True):
        from . import daily, daily_rules as rules
        date = daily.today()
        player = daily.membership(date)
        grade = rules.grade_on(player, date) if player else None
        pack = rules.pack_record(date, grade) if grade else None
        if daily.pack_available(pack) and not daily.pointer(date):
            rows.append(dict(id=s.digest(['daily_reminder', date.isoformat()]), kind='reminder',
                             title='今日挑战已开放', detail='同年级同一套题，今天还有一次机会。', target='daily',
                             at=rules.midnight(date) // 1000, revision=1))
    items = []
    for row in rows:
        if row['kind'] in muted:
            continue
        fields = {k: row[k] for k in ('id', 'kind', 'at', 'target')}
        if row['kind'] in ('saved', 'wrong', 'training_wrong'):
            entries = list(row['entries'].values())
            title = f'新增 {len(entries)} 个' + ('收藏词' if row['kind'] == 'saved' else '教材错词' if row['kind'] == 'training_wrong' else '错词')
            detail = '、'.join(entries[:4]) + (' 等' if len(entries) > 4 else '')
        else:
            title, detail = row['title'], row['detail']
        items.append(dict(fields, title=title, detail=detail, revision=row['revision'],
                          unread=marks.get(row['id'], 0) < row['revision']))
    return items


@endpoint('GET', '/inbox')
def inbox():
    items = feed()
    options = s.get('inbox_options', 'me', {})
    summary = dict(unread=sum(row['unread'] for row in items), daily_reminder=options.get('daily_reminder', True))
    return summary if request.args.get('summary') == '1' else dict(paginate(items, lambda item: (item['at'], item['id']), reverse=True), **summary)


@endpoint('POST', '/inbox/read')
def inbox_read(body):
    s.check((body.get('all') is True) != bool(body.get('id')))
    items = feed()
    available = [item for item in items if body.get('all') or item['id'] == body.get('id')]
    s.check(body.get('all') or bool(available), 'NOT_FOUND', 404)
    marks = s.get('inbox_marks', 'me', {})
    marks.update((item['id'], item['revision']) for item in available)
    s.put('inbox_marks', 'me', marks)
    return dict(unread=sum(row['unread'] for row in items if row not in available))


@endpoint('POST', '/inbox/reminder')
def inbox_reminder(body):
    options = s.get('inbox_options', 'me', {})
    options['daily_reminder'] = body['enabled']
    s.put('inbox_options', 'me', options)
    return dict(daily_reminder=options['daily_reminder'])
