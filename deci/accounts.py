import base64
from datetime import datetime, timedelta, timezone
import json

from flask import g, request
from ext import db
from .dictionary import flash_word, source_book, source_detail
from . import textbooks
from . import store as s
from .api import endpoint
from .catalog import growth, route_map, published_word, GLOBAL, WORDS
from .identity import Learner
from .learning_activity import CHECKIN_XP, attendance_progress, award_attendance, checkin_coins

DAY = 86400
PROFILE_PREFERENCES = dict(game_sound=True, background_music=True, encouragement=True, voice_style='auto', daily_goal=10)


def day(at=None):
    return datetime.fromtimestamp(s.now() if at is None else at,timezone(timedelta(hours=8))).date().isoformat()


def paginate(rows, key, reverse=False):
    rows = sorted(rows,key=key,reverse=reverse)
    cursor = request.args.get('cursor')
    if cursor:
        try:
            bound = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
            if rows and isinstance(key(rows[0]), tuple):
                bound = tuple(bound)
            rows = [r for r in rows if (key(r)<bound if reverse else key(r)>bound)]
        except (TypeError,ValueError,UnicodeError):
            raise s.Failure('INVALID_CURSOR') from None
    token = base64.urlsafe_b64encode(json.dumps(key(rows[29])).encode()).decode() if len(rows)>30 else None
    return dict(items=rows[:30],next_cursor=token)


@endpoint('GET','/me')
def me():
    from .shop_goods import avatar_view, looks

    p = s.profile()
    learner = db.session.get(Learner, int(g.owner.split(':')[1]))
    source = source_book(p.get('dictionary_slug'))
    book_id = None if source else p['books'].get(p['stage'] or 'primary')
    equipped = looks(p)
    return dict(learner_id=learner.id,source_book=source,unit_id=p.get('units', {}).get(book_id),server_time=s.now(),stage=p['stage'],growth=growth(p['xp']),trial_used=bool(p['member_until']),
                member_until=p['member_until'],preferences=PROFILE_PREFERENCES | p['preferences'],balance=p['balance'],
                nickname=learner.nickname,avatar=p.get('avatar', 'kingfisher'),shop_looks=equipped, **avatar_view(equipped.get('frame')),
                book_id=book_id)


@endpoint('GET', '/me/phonics')
def phonics_progress():
    return dict(learner_id=int(g.owner.split(':')[1]),
                words=s.get('phonics', 'short_vowels', []))


@endpoint('PUT', '/me/phonics')
def practice_phonics(body):
    # The endpoint holds the authenticated owner lock. Merge concurrent devices
    # without changing course progress, rewards, mastery or daily quotas.
    state = phonics_progress()
    s.check(body['learner_id'] == state['learner_id'], 'SESSION_EXPIRED', 401)
    words = sorted(set(state['words']).union(body['words']))
    if words != state['words']:
        s.put('phonics', 'short_vowels', words)
    return dict(learner_id=state['learner_id'], words=words)


@endpoint('PUT','/me/preferences')
def preferences(body):
    s.check(body)
    p = s.profile()
    p['preferences'].update(body)
    s.save_profile(p)
    return p['preferences']


def active_id():
    pointer = s.get('active','round')
    if pointer:
        r = s.get('round',pointer)
        if r and r['status'] in ('active','ready') and r['expires_at']>s.now():
            return pointer


@endpoint('PUT','/me/stage')
def stage(body):
    p = s.profile()
    if p['stage']!=body['stage']:
        active = active_id()
        s.check(not active,'ACTIVE_ROUND',409,round_id=active)
        p['stage'] = body['stage']
        p.pop('dictionary_slug', None)
        s.save_profile(p)
    return route_map()


@endpoint('POST','/me/trial')
def trial(body):
    p = s.profile()
    s.check(not p['member_until'],'ALREADY_USED',409)
    p['member_until'] = s.now()+7*DAY
    s.save_profile(p)
    return dict(member_until=p['member_until'])


@endpoint('POST','/me/member-code')
def redeem_member_code(body):
    from .membership import redeem
    return redeem(body['code'])


def member():
    s.check(s.profile()['member_until']>s.now(),'ENTITLEMENT_REQUIRED',403)


def public_word(w):
    return {k:w[k] for k in ('sense_id','en','zh','saved','wrong','streak','misses')}


def word_state(w):
    return s.get('word',w['sense_id'],dict(word=w,sense_id=w['sense_id'],en=w['en'],zh=w['zh'],
                  saved=False,wrong=False,streak=0,misses=0,seen=0,due=0))


def record_word(w,correct,review=None,*,independent=True):
    row = word_state(w)
    row['spaced_eligible'] = row.get('spaced_eligible', bool(row['seen'])) or independent
    if w['sense_id'].startswith('dictionary.'):
        previously_known = row.get('dictionary_mastered', bool(row['seen'] and not row['misses']))
        row['dictionary_mastered'] = previously_known or bool(correct and independent)
    row['seen'] += 1
    row['seen_on'] = day()
    if not correct:
        if not row['wrong']:
            from .inbox import word_added
            word_added('wrong', w['sense_id'], w['en'])
        row.update(wrong=True,streak=0,misses=row['misses']+1,due=s.now())
    elif review and row['wrong'] and row['due']<=s.now() and row.get('last_round')!=review:
        row['streak'] += 1
        row.update(last_round=review,wrong=row['streak']<2,due=s.now()+DAY)
    s.put('word',w['sense_id'],row)
    if independent:
        from .spaced_cards import note_practice
        note_practice(w, correct, s.now())


@endpoint('GET','/words')
def words():
    filt = request.args.get('filter','textbook')
    if filt=='textbook':
        book_id = request.args.get('book_id')
        book = s.get('book', book_id, owner=GLOBAL) if book_id else None
        if book:
            unit_id = request.args.get('unit_id')
            term = request.args.get('q', '').strip().casefold()
            rows = [published_word(book_id, u['id'], w) for u in book['units']
                    if not unit_id or u['id'] == unit_id for w in u['words']
                    if term in (w['en'] + ' ' + w['zh']).casefold()]
            page = paginate(rows, lambda w: w['entry_id'])
            items, cursor = page['items'], page['next_cursor']
        else:
            items, cursor = textbooks.word_page(request.args)
        if items:
            digests = [s.digest(w['sense_id']) for w in items]
            query = db.select(s.DeciRecord.value).where(s.DeciRecord.owner==g.owner,
                        s.DeciRecord.kind=='word',s.DeciRecord.digest.in_(digests))
            states = {w['sense_id']:w for w in db.session.scalars(query)}
            for w in items:
                status = states.get(w['sense_id'],{})
                w.update(saved=status.get('saved',False),wrong=status.get('wrong',False),
                         streak=status.get('streak',0),misses=status.get('misses',0))
        return dict(items=items,next_cursor=cursor)
    query = request.args.get('q','').strip().casefold()
    rows = [public_word(w) for w in s.records('word') if w[filt] and query in (w['en']+' '+w['zh']).casefold()]
    return paginate(rows,lambda w:w['sense_id'])


@endpoint('PUT','/words/{sense_id}/bookmark')
def bookmark(body,sense_id):
    row = s.get('word',sense_id)
    if not row:
        if sense_id.startswith('dictionary.'):
            # Create the same record as a dictionary flashcard, even before first practice.
            w = flash_word(source_detail(sense_id.split('.', 1)[1]))
            s.check(w['sense_id'] == sense_id, 'NOT_FOUND', 404)
        else:
            w = textbooks.find_word(sense_id) or WORDS.get(sense_id)
        s.check(w,'NOT_FOUND',404)
        row = word_state(w)
    if body['saved'] and not row['saved']:
        from .inbox import word_added
        word_added('saved', sense_id, row['en'])
    row['saved'] = body['saved']
    return public_word(s.put('word',sense_id,row))


@endpoint('GET','/leaderboard/personal')
def ranking():
    cutoff = s.now()-7*DAY if request.args.get('period','7d')=='7d' else 0
    mode = request.args.get('mode')
    rows = [r for r in s.records('history') if r['settled_at']>=cutoff and r['mode']!='flash'
            and (not mode or r['mode']==mode)]
    return paginate(rows,lambda r:[r['correct']/r['total'],r['correct'],r['settled_at'],r['round_id']],True)


@endpoint('GET','/me/report')
def report():
    member()
    from .weekly_report import weekly_report
    return weekly_report()


@endpoint('GET','/check-in/today')
def checkin():
    at = s.now()
    today = day(at)
    receipt = s.get('attendance',today)
    state = 'claimed' if receipt else 'ready' if s.get('practiced',today) else 'pending'
    coins = receipt.get('coins_awarded', 0) if receipt else checkin_coins(s.profile(), at)
    return dict(day=today,state=state,reward=CHECKIN_XP,coin_reward=coins,attendance=receipt,
                **attendance_progress(today, bool(receipt)))


@endpoint('POST','/check-in/claim')
def claim(body):
    at = s.now()
    today = day(at)
    s.check(body['day']==today,'DAY_CHANGED',409)
    prior = s.get('attendance',today)
    if prior:
        return prior
    s.check(s.get('practiced',today),'NOT_ELIGIBLE',409)
    p = s.profile()
    receipt = award_attendance(p,today,'practice',at)
    s.save_profile(p)
    receipt.pop('new')
    return receipt


def money(p,delta,reason,*,owner=None):
    if delta:
        s.check(p['balance']+delta>=0,'INSUFFICIENT_COINS',409)
        p['balance'] += delta
        key = s.uid()
        s.put('ledger',key,dict(id=key,reason=reason,amount=delta,balance_after=p['balance'],at=s.now()),owner=owner)


@endpoint('GET','/wallet')
def wallet():
    from .exchange import ledger_label, wallet_summary
    p = s.profile()
    entries = s.records('ledger')
    page = paginate(entries,lambda r:[r['at'],r['id']],True)
    return dict(balance=p['balance'],badge=p.get('badge'),entries=[ledger_label(item) for item in page['items']],
                next_cursor=page['next_cursor'],summary=wallet_summary(entries))
