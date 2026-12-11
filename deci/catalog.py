from copy import deepcopy
import json
import math
import re

from flask import g, request
from .api import ROOT, endpoint
from . import store as s
from . import textbooks


def data(name):
    return json.loads((ROOT/'data'/f'{name}.json').read_text(encoding="utf-8"))


STAGES = ['primary','junior','senior']
CONTENT = data('content')
CHAPTERS = {ch['id']:ch for ch in CONTENT['chapters']}
WORDS = {w['sense_id']:w for ch in CHAPTERS.values() for w in ch['words']}
RULES = data('rules')
STORIES = {v['id']:v for v in data('stories')}
GLOBAL = 'catalog'


def growth(xp):
    ranks = [('picker','得词旅人'),('tracker','词迹侦探'),('navigator','语境领航员'),
             ('weaver','故事织匠'),('cartographer','词境制图师')]
    rank, name = ranks[min(4, xp//300)]
    return dict(xp=xp, level=1+xp//100, rank_id=rank, rank_name=name, to_next_level=100-xp%100)


@endpoint('GET','/rules/current')
def rules():
    return s.get('rules','current',RULES,GLOBAL)


def chapter_info(stage, index, release):
    rule = release['chapters'].get(f'{STAGES.index(stage)}-{index}')
    s.check(rule is not None, 'NOT_FOUND', 404)
    chapter = f'{stage}-{index+1}'
    base = CHAPTERS.get(chapter) or CHAPTERS[f'{stage}-{rule["pool"][0]+1}']
    progress = s.get('progress',chapter,{})
    previous = s.get('progress',f'{stage}-{index}',{})
    return dict(id=chapter, title=rule['name'], unlocked=index==0 or previous.get('passed',False)
                or bool(progress.get('best_stars')), best_stars=progress.get('best_stars',0),
                boss_required=rule.get('boss',index==3) and not progress.get('passed',False),
                question=base['mystery']['prompt']), rule, base


def chapter_access(chapter):
    stage = s.profile()['stage'] or 'primary'
    match = re.fullmatch(re.escape(stage)+r'-([1-9][0-9]{0,5})',chapter)
    s.check(match,'CHAPTER_LOCKED',403)
    release = rules()
    info, rule, base = chapter_info(stage,int(match[1])-1,release)
    s.check(info['unlocked'],'CHAPTER_LOCKED',403)
    pool = {}
    for idx in rule['pool']:
        for w in CHAPTERS[f'{stage}-{idx+1}']['words']:
            pool[w['sense_id']] = w
    return info, rule, base, list(pool.values()), release['version']


@endpoint('GET','/map')
def route_map():
    p = s.profile()
    stage = p['stage'] or 'primary'
    release = rules()
    count = sum(k.startswith(str(STAGES.index(stage))+'-') for k in release['chapters'])
    return dict(stage=stage, guest=p['stage'] is None, growth=growth(p['xp']),
                chapters=[chapter_info(stage,i,release)[0] for i in range(count)])


def preview(words, count, version):
    rows = [dict(sense_id=w['sense_id'], en=w['en'], zh=w['zh'],
                 audio_url=w.get('audio_url') or ('/deci/static/'+w['audio'] if w.get('audio') else None))
            for w in sorted(words,key=lambda w:(w['en'],w['zh']))]
    return dict(words=rows, draw_count=count, rule_version=version)


@endpoint('GET','/chapters/{chapter}/preview')
def chapter_preview(chapter):
    _, rule, _, words, version = chapter_access(chapter)
    return preview(words,rule['count'],version)


@endpoint('POST','/admin/rules/{chapter}/publish')
def publish_rule(body, chapter):
    release = rules()
    s.check(body['expected_version']==release['version'],'STALE_REVISION',409,current_revision=release['version'])
    match = re.fullmatch(r'([012])-(0|[1-9][0-9]{0,4})',chapter)
    s.check(match)
    stage, index = map(int,match.groups())
    rule = body['rule']
    tiers = rule['tiers']
    pool = rule['pool']
    s.check(index == 0 or f'{stage}-{index-1}' in release['chapters'])
    s.check(rule['name'].strip() and pool and all(i < 4 for i in pool) and (index>=4 or index in pool))
    capacity = len({w['sense_id'] for i in pool for w in CHAPTERS[f'{STAGES[stage]}-{i+1}']['words']})
    s.check((4 if rule.get('boss',index==3) else 1) <= rule['count'] <= capacity)
    s.check(tiers and tiers[0]['min']==tiers[0]['xp']==tiers[0]['coins']==0
            and tiers[-1]['min']<=rule['count'] and tiers[-1]['stars']>=rule['passStars'])
    for a,b in zip(tiers,tiers[1:]):
        s.check(a['min'] < b['min'] and all(a[k]<=b[k] for k in ('stars','xp','coins')))
    release['version'] += 1
    release['chapters'][chapter] = rule
    s.put('rules_version', release['version'], dict(release=release,publisher=g.owner,at=s.now()), GLOBAL)
    return s.put('rules','current',release,GLOBAL)


def meta(book):
    return {**book, 'units':[dict(id=u['id'],name=u['name'],word_count=len(u['words']),
                                 groups=math.ceil(len(u['words'])/8)) for u in book['units']]}


def published_word(book_id, unit_id, word):
    sense_id = 'book.' + s.digest([book_id, unit_id, word['en'], word['zh']])
    return dict(sense_id=sense_id, entry_id=sense_id, book_id=book_id, unit_id=unit_id,
                en=word['en'], zh=word['zh'])


def catalog_book(book_id):
    official = textbooks.book(book_id)
    if official:
        return official
    published = s.get('book', book_id, owner=GLOBAL)
    return meta(published) if published else None


@endpoint('GET','/books')
def books():
    stage = None if request.args.get('scope') == 'all' else s.profile()['stage']
    stages = [stage] if stage else STAGES
    official = textbooks.all_books(stages)
    official_ids = {b['id'] for b in official}
    published = [meta(b) for b in s.records('book',GLOBAL) if b['stage'] in stages and b['id'] not in official_ids]
    return dict(items=official + published)


@endpoint('PUT','/me/book')
def select_book(body):
    p = s.profile()
    stage = p['stage'] or 'primary'
    book_id, unit_id, slug = body['book_id'], body.get('unit_id'), body.get('dictionary_slug')
    if slug:
        from .dictionary import source_book
        s.check(book_id is None and not unit_id)
        source = source_book(slug)
        s.check(source, 'NOT_FOUND', 404)
        s.check(source['word_count'] > 0, 'EMPTY_BOOK', 409)
    else:
        s.check(not unit_id or book_id)
        if book_id:
            book = catalog_book(book_id)
            s.check(book and book['stage'] == stage, 'NOT_FOUND', 404)
            units = book['units']
            s.check(any(u['word_count'] > 0 for u in units), 'EMPTY_BOOK', 409)
            if unit_id:
                unit = next((u for u in units if u['id'] == unit_id), None)
                s.check(unit, 'NOT_FOUND', 404)
                s.check(unit['word_count'] > 0, 'EMPTY_UNIT', 409)
        p['books'][stage] = book_id
        if book_id:
            p.setdefault('units', {})[book_id] = unit_id
    p['dictionary_slug'] = slug
    s.save_profile(p)
    return body


@endpoint('PUT','/admin/books/{id}/draft')
def draft(body,id):
    s.check(re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',id))
    previous = s.get('draft',id,{},GLOBAL)
    rev = previous.get('revision',0)
    s.check(rev==body['expected_revision'],'STALE_REVISION',409,current_revision=rev)
    units = body['units']
    s.check(units and len({u['id'] for u in units})==len(units))
    s.check(all(body[k].strip() for k in ('grade','volume','edition')))
    for u in units:
        s.check(u['id'].strip() and u['name'].strip() and u['words']
                and all(w['en'].strip() and w['zh'].strip() for w in u['words'])
                and len({(w['en'],w['zh']) for w in u['words']})==len(u['words']))
    book = {k:v for k,v in body.items() if k!='expected_revision'}
    s.put('draft',id,dict(revision=rev+1,book=dict(book,id=id),editor=g.owner),GLOBAL)
    return dict(revision=rev+1)


@endpoint('POST','/admin/books/{id}/publish')
def publish_book(body,id):
    draft = s.get('draft',id,owner=GLOBAL)
    s.check(draft,'NOT_FOUND',404)
    s.check(body['expected_revision']==draft['revision'],'STALE_REVISION',409,current_revision=draft['revision'])
    if draft.get('published') != draft['revision']:
        book = deepcopy(draft['book'])
        s.check(not textbooks.book(id, fresh=True),'TEXTBOOK_ID_RESERVED',409)
        book['version'] = s.get('book',id,{},GLOBAL).get('version',0)+1
        s.put('book',id,book,GLOBAL)
        s.put('book_release',[id,book['version']],dict(book=book,publisher=g.owner,at=s.now()),GLOBAL)
        if book['version'] == 1:
            from .inbox import textbook
            textbook(id, book)
        s.log_event('book_published',book_id=id,version=book['version'])
        draft['published'] = draft['revision']
        s.put('draft',id,draft,GLOBAL)
    return meta(s.get('book',id,owner=GLOBAL))
