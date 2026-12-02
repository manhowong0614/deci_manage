"""Textbook vocabulary and document-imported lists use the same trainer."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import unicodedata

import click
from flask import Blueprint, abort, g, jsonify, render_template, request, url_for
from flask.cli import with_appcontext
from sqlalchemy import case, func, inspect, or_, text

from deyan.courses import WORD_STAGES, track_label
from deyan.models import Learner, TopicCover, VocabularyProgress
from deyan.routes import authenticated
from deyan.vocab_training import act_on_round, load_round, retry_cards, round_view
from deyan.vocab_writing import WRITING_FORMATS, WRITING_MODES, WRITING_ROUTES, writing_action, writing_view
from ext import db


vocabulary = Blueprint('vocabulary', __name__, url_prefix='/learn/vocabulary')
GROUP_SIZE = 8
INTERVALS = (1, 3, 7, 14, 30)
PRACTICE_ROUTES = {'sentence/':'?mode=sentence','sentence-recall/':'?mode=sentence&task=recall',
                   'sentence-listen/':'?mode=sentence&task=listen','word-listen/':'?task=listen',
                   'word-copy/':'?task=copy','training/':'?mode=training', **WRITING_ROUTES}
PRACTICE_PREFIXES = ('',*PRACTICE_ROUTES)
VOCABULARY_PILOT = ('pep-2019-hs-en-compulsory-1', 'welcome', 'welcome-lesson-01')
TEXTBOOK_VERSIONS = {
    'pep': ('人教','PEP',('人教','人民教育出版社','pep')),
    'fltrp': ('外研','FLTRP',('外研','外语教学与研究','fltrp')),
    'bnup': ('北师大','BNUP',('北师大','北师','北京师范大学','bnup','bnu')),
    'sesh': ('沪教','Shanghai Education',('沪教','上海教育出版社','sesh','sep')),
    'sflep': ('沪外教','SFLEP',('沪外教','上外教','外教社','上海外语教育','sflep')),
    'hebei': ('冀教','Hebei Education',('冀教','河北教育','hebei','hbep','jj')),
    'yilin': ('译林','Yilin',('译林','yilin','yl')),
    'cqup': ('重大','CQUP',('重大','重庆大学','cqup','cqu')),
}


def version_for(edition_code, edition_name):
    code = edition_code.casefold().split('-')[0]
    name = edition_name.casefold()
    for version, (_, _, aliases) in TEXTBOOK_VERSIONS.items():
        if version==code or any(alias in name if not alias.isascii() else alias==code for alias in aliases):
            return version
    return ''


@click.command('init-vocabulary-training')
@with_appcontext
def init_vocabulary_training():
    """Create learner progress storage without changing the imported textbook tables."""
    VocabularyProgress.__table__.create(db.engine, checkfirst=True)
    click.echo('Vocabulary training progress table ready.')


def textbook_stage(book_id):
    # The currently imported edition uses explicit school-level tokens in its keys.
    return next((stage for key, stage in (('hs', 'senior'), ('ms', 'junior'))
                 if key in book_id.split('-')), None)


def textbook_books(stage, term=''):
    if stage not in ('junior', 'senior') or not inspect(db.session.connection()).has_table('deyan_vocab_book'):
        return []
    rows = db.session.execute(text("""
        SELECT b.book_id, b.title_zh, b.course_type, e.edition_name, e.edition_label, e.edition_code,
               COUNT(w.entry_id) AS word_count
        FROM deyan_vocab_book b
        JOIN deyan_vocab_edition e ON e.edition_code=b.edition_code
        JOIN deyan_vocab_entry w ON w.book_id=b.book_id AND w.is_active=1
        GROUP BY b.book_id, b.title_zh, b.course_type, e.edition_name, e.edition_label, e.edition_code, b.volume_no
        ORDER BY b.course_type, b.volume_no, b.book_id
    """)).mappings()
    return [dict(row,version=version_for(row['edition_code'],row['edition_name'])) for row in rows if textbook_stage(row['book_id']) == stage and all(
        part in ' '.join(str(row[key] or '') for key in ('title_zh','edition_name','edition_label')).casefold()
        for part in term.casefold().split())]


def vocabulary_cover(book_id):
    if 'vocabulary_cover_pool' not in g:
        g.vocabulary_cover_pool = db.session.execute(db.select(TopicCover.key,TopicCover.url).where(
            or_(*(TopicCover.key.startswith(f'campus-v2-{family}-',autoescape=True)
                  for family in ('reading','response','writing','matching','story'))))).all()
    assets = g.vocabulary_cover_pool
    if not assets:
        return None
    return max(assets,key=lambda row:sha256(f'vocab:{book_id}:{row.key}'.encode()).digest()).url


def textbook(book_id):
    stage = textbook_stage(book_id)
    book = next((b for b in textbook_books(stage) if b['book_id']==book_id), None)
    if not book:
        abort(404)
    return stage, book


def training_rows(prefix):
    return db.session.execute(db.select(VocabularyProgress.scope,VocabularyProgress.cards,VocabularyProgress.updated_at).where(
        VocabularyProgress.learner_id==g.learner.id,
        or_(*(VocabularyProgress.scope.startswith(mode+prefix,autoescape=True) for mode in PRACTICE_PREFIXES)))
        .order_by(VocabularyProgress.updated_at.desc())).all()


def vocabulary_status(kind, ids):
    if not ids:
        return {}
    result = {}
    for scope,cards,_ in training_rows(f'{kind}/'):
        parts = split_practice_scope(scope)[0].split('/')
        if len(parts)<3 or parts[1] not in ids or not cards:
            continue
        resource = ids[parts[1]]
        if progress_summary(cards)['done']:
            result[resource] = 'done'
        else:
            result.setdefault(resource,'started')
    return result


def vocabulary_activity(kind, ids=None, *, since=None):
    """Count each learner once per book/current list, across lessons and both modes."""
    scope = VocabularyProgress.scope
    prefixes = [f'{mode}{kind}/' for mode in PRACTICE_PREFIXES]
    tests = [scope.startswith(prefix,autoescape=True) for prefix in prefixes]
    tail = case(*((test,func.substr(scope,len(prefix)+1)) for prefix,test in zip(prefixes,tests)),else_='')
    slash = func.instr(tail, '/')
    key = func.substr(tail, 1, slash-1)
    query = db.select(key.label('resource_key'), func.count(func.distinct(VocabularyProgress.learner_id)).label('learner_count')).where(
        or_(*tests),
        slash>1).group_by(key)
    if ids is not None:
        query = query.where(key.in_(list(ids)))
    if since is not None:
        query = query.where(VocabularyProgress.updated_at>=since)
    return query


def vocabulary_counts(kind, ids, *, since=None):
    return dict(db.session.execute(vocabulary_activity(kind, ids, since=since)).all()) if ids else {}


def split_practice_scope(scope):
    for prefix,query in PRACTICE_ROUTES.items():
        if scope.startswith(prefix):
            return scope[len(prefix):], query
    return scope, ''


def today():
    return datetime.now(timezone(timedelta(hours=8))).date()


def progress_summary(cards):
    day = today().isoformat()
    complete = [c for c in cards.values() if c.get('phase')=='done']
    return dict(done=len(complete),due=sum(c.get('due',day)<=day for c in complete))


@vocabulary.get('/books/<book_id>')
@authenticated
def book(book_id):
    stage, info = textbook(book_id)
    prefix = f'book/{book_id}/'
    records = training_rows(prefix)
    progress = {scope:cards for scope,cards,_ in records}
    activity = {}
    for scope,cards,updated in records:
        if cards:
            base,query = split_practice_scope(scope)
            activity.setdefault(base,(updated,query))
    units = {}
    for row in db.session.execute(text("""
        SELECT u.unit_id, u.display_title, u.title_en, u.title_zh, l.lesson_id,
               l.title, l.lesson_no, COUNT(e.entry_id) AS word_count
        FROM deyan_vocab_unit u
        JOIN deyan_vocab_lesson l ON l.book_id=u.book_id AND l.unit_id=u.unit_id
        JOIN deyan_vocab_entry e ON e.book_id=l.book_id AND e.unit_id=l.unit_id
                              AND e.lesson_id=l.lesson_id AND e.is_active=1
        WHERE u.book_id=:book
        GROUP BY u.unit_no, u.unit_id, u.display_title, u.title_en, u.title_zh,
                 l.lesson_id, l.lesson_no, l.title
        ORDER BY u.unit_no, u.unit_id, l.lesson_no, l.lesson_id
    """), {'book':book_id}).mappings():
        unit, lesson = row['unit_id'], row['lesson_id']
        group = units.setdefault(unit,dict(title=row['display_title'] or row['title_en'] or row['title_zh'], lessons=[]))
        scope = f'{prefix}{unit}/{lesson}'
        pilot = (book_id,unit,lesson)==VOCABULARY_PILOT
        pilot_scope = f'training/{scope}'
        pilot_state = progress.get(pilot_scope,{})
        stats = progress_summary({**progress.get(scope, {}), **pilot_state}) if pilot else progress_summary(progress.get(scope, {}))
        sentence_done = progress_summary(progress.get(f'sentence/{scope}',{}))['done']
        latest, query = activity.get(scope,(None,''))
        href = url_for('vocabulary.textbook_lesson',book_id=book_id,unit_id=unit,lesson_id=lesson)
        if pilot:
            href += '?mode=training'
            query = ''
        group['lessons'].append(dict(row, **stats, href=href, latest=latest, sentence_done=sentence_done,
                                     resume_href=href+query,pilot=pilot,training_started=bool(pilot_state)))
    edition_name = info['edition_name']
    related = sorted((b for b in textbook_books(stage) if b['book_id']!=book_id),
                     key=lambda b:b['version']!=info['version'])[:4]
    counts = vocabulary_counts('book',[book_id,*[b['book_id'] for b in related]])
    return directory(stage, f"{edition_name.rstrip('版')}版 · {info['title_zh']}", list(units.values()),
                     version=info['version'], info=info, related=related, book_counts=counts,
                     learner_count=counts.get(book_id,0),
                     share_url=url_for('vocabulary.book',book_id=book_id,_external=True))


def directory(stage, title, groups, version='', info=None, related=(), book_counts=None, learner_count=0, share_url=None):
    lessons = [l for group in groups for l in group['lessons']]
    active = [l for l in lessons if l.get('latest')]
    resume = max(active,key=lambda l:l['latest']) if active else next(iter(lessons),None)
    pilot = next((l for l in lessons if l.get('pilot')),None)
    return render_template('vocabulary/directory.html', active_nav=f'word-{stage}', stage=stage,
                           title=title, groups=groups, info=info, related=related, resume=resume,pilot=pilot,
                           resume_active=bool(active), word_count=sum(l['word_count'] for l in lessons),
                           lesson_total=len(lessons), book_counts=book_counts or {}, learner_count=learner_count, share_url=share_url,
                           vocabulary_cover=vocabulary_cover,
                           book_progress=vocabulary_status('book',{b['book_id']:b['book_id'] for b in related}),
                           catalog=url_for('bank.index',section='words',stage=stage,
                                           edition=version if stage=='senior' and version else None))


def json_value(value, default):
    if isinstance(value,str):
        try:
            value = json.loads(value)
        except ValueError:
            return default
    return value if isinstance(value,type(default)) else default


@dataclass(frozen=True)
class Card:
    id: str
    word: str
    gloss: str
    pos: str = ''
    ipa: str = ''
    example: str = ''
    example_zh: str = ''
    spellings: tuple = ()
    examples: tuple = ()

    def face(self):
        return dict(id=self.id,word=self.word,gloss=self.gloss,pos=self.pos,ipa=self.ipa,
                    example=self.example,example_zh=self.example_zh,typing=bool(self.spellings))


def textbook_cards(book_id, unit_id, lesson_id):
    rows = db.session.execute(text("""
        SELECT e.entry_id, e.headword, e.gloss_zh, e.pos, e.allow_spelling, e.accepted_spellings, e.card
        FROM deyan_vocab_entry e
        JOIN deyan_vocab_lesson l ON l.book_id=e.book_id AND l.unit_id=e.unit_id AND l.lesson_id=e.lesson_id
        WHERE e.book_id=:book AND e.unit_id=:unit AND e.lesson_id=:lesson AND e.is_active=1
        ORDER BY e.lesson_entry_no, e.entry_no, e.entry_id
    """), dict(book=book_id,unit=unit_id,lesson=lesson_id)).mappings()
    result = []
    for row in rows:
        data = json_value(row['card'], {})
        pronunciation = next((v.get('ipa','') for v in data.get('pronunciations',[]) if isinstance(v,dict)), '')
        examples = example_pairs(data.get('examples',[]))
        example, example_zh = examples[0] if examples else ('','')
        spellings = tuple(x for x in json_value(row['accepted_spellings'], []) if isinstance(x,str) and x.strip())
        result.append(Card(row['entry_id'],row['headword'],row['gloss_zh'] or '',row['pos'] or '',
                           pronunciation,example,example_zh,
                           (spellings or (row['headword'],)) if row['allow_spelling'] else (),examples))
    return result


def example_pairs(values):
    pairs = []
    for item in json_value(values,[]):
        if not isinstance(item,dict) or not isinstance(item.get('en'),str):
            continue
        sentence = ' '.join(item['en'].split())
        if 0<len(sentence)<=600:
            zh = item.get('zh')
            pairs.append((sentence,zh.strip() if isinstance(zh,str) else ''))
    return tuple(pairs)


def sentences_for(cards, *, paired=False):
    seen = set()
    for card in cards:
        for en,zh in card.examples:
            if paired and not zh:
                continue
            canonical = spelling(en,case_sensitive=True)
            if canonical not in seen:
                seen.add(canonical)
                key = sha256(en.encode()).hexdigest()[:20]
                yield Card(f'{card.id}:{key}',en,zh,spellings=(en,))


@vocabulary.route('/books/<book_id>/units/<unit_id>/lessons/<lesson_id>', methods=['GET','POST'])
@authenticated
def textbook_lesson(book_id,unit_id,lesson_id):
    stage, info = textbook(book_id)
    lesson = db.session.execute(text("""
        SELECT title FROM deyan_vocab_lesson WHERE book_id=:book AND unit_id=:unit AND lesson_id=:lesson
    """), dict(book=book_id,unit=unit_id,lesson=lesson_id)).scalar_one_or_none()
    if lesson is None:
        abort(404)
    cards = textbook_cards(book_id,unit_id,lesson_id)
    return session_view(stage, lesson, f"{info['edition_name'].rstrip('版')}版 · {info['title_zh']}", cards,
                        f'book/{book_id}/{unit_id}/{lesson_id}', url_for('vocabulary.book',book_id=book_id))


def imported_words(course_id):
    from deyan.banks import accessible
    _, edition = accessible(course_id)
    content = edition.content
    stage = next((key for key,name in WORD_STAGES.items() if name==track_label(content['track'])),None)
    if content['kind']!='词汇' or not content.get('vocabulary') or not stage:
        abort(404)
    return stage, edition, content['vocabulary']


@vocabulary.get('/lists/<int:course_id>')
@authenticated
def word_list(course_id):
    stage, edition, words = imported_words(course_id)
    prefix = f'course/{edition.id}/'
    rows = training_rows(prefix)
    progress = {scope:cards for scope,cards,_ in rows}
    activity = {}
    for scope,cards,updated in rows:
        if cards:
            base,query = split_practice_scope(scope)
            activity.setdefault(base,(updated,query))
    groups = []
    for i,start in enumerate(range(0,len(words),GROUP_SIZE),1):
        key = f'{prefix}{i}'
        stats = progress_summary(progress.get(key, {}))
        latest,query = activity.get(key,(None,''))
        href = url_for('vocabulary.list_lesson',course_id=course_id,group=i)
        groups.append(dict(lesson_no=i, word_count=min(GROUP_SIZE,len(words)-start), **stats,
                           href=href, latest=latest, sentence_done=progress_summary(progress.get(f'sentence/{key}',{}))['done'],
                           resume_href=href+query))
    key = str(edition.id)
    return directory(stage, edition.content['title'], [dict(lessons=groups)],version=edition.content.get('textbook_version',''),
                     learner_count=vocabulary_counts('course',[key]).get(key,0),
                     share_url=url_for('vocabulary.word_list',course_id=course_id,_external=True) if edition.course.bank.is_public else None)


@vocabulary.route('/lists/<int:course_id>/<int:group>', methods=['GET','POST'])
@authenticated
def list_lesson(course_id,group):
    from deyan.public_locale import translate
    stage,edition,words = imported_words(course_id)
    start = (group-1)*GROUP_SIZE
    if start<0 or start>=len(words):
        abort(404)
    cards = []
    for index,row in enumerate(words[start:start+GROUP_SIZE],start):
        examples = example_pairs(row.get('examples',[]))
        example, example_zh = examples[0] if examples else ('','')
        cards.append(Card(str(index),row['word'],'；'.join(row['meanings']),example=example,example_zh=example_zh,
                          spellings=(row['word'],),examples=examples))
    return session_view(stage, translate(f'第 {group} 组',f'Set {group}'), edition.content['title'],cards,
                        f'course/{edition.id}/{group}',url_for('vocabulary.word_list',course_id=course_id))


def spelling(value, *, case_sensitive=False):
    value = unicodedata.normalize('NFKC',value).translate(str.maketrans(
        {'’':"'",'‘':"'",'“':'"','”':'"','‐':'-','‑':'-','–':'-','—':'-'}))
    return ' '.join((value if case_sensitive else value.casefold()).split())


def guided_training(stage,title,book_title,cards,scope,back):
    key = (g.learner.id, 'training/'+scope)
    day = today()
    if request.method=='POST':
        data = request.get_json(silent=True)
        if not isinstance(data,dict):
            return jsonify(error='invalid'),400
        db.session.execute(db.select(Learner.id).where(Learner.id==key[0]).with_for_update()).scalar_one()
        progress = db.session.get(VocabularyProgress,key,with_for_update=True)
        states = load_round(cards,progress.cards if progress else {},day)
        feedback = act_on_round(cards,states,day,data,spelling)
        if feedback is None:
            return jsonify(view=round_view(cards,states,day)),409
        if progress is None:
            db.session.add(VocabularyProgress(learner_id=key[0],scope=key[1],cards=states))
        else:
            progress.cards = states
        db.session.commit()
        return jsonify(view=round_view(cards,states,day),**feedback)
    progress = db.session.get(VocabularyProgress,key)
    states = load_round(cards,progress.cards if progress else {},day)
    return render_template('vocabulary/guided.html', active_nav=f'word-{stage}',title=title,book_title=book_title,
                           back=back,view=round_view(cards,states,day),
                           has_examples=any(c.examples for c in cards))


def vocabulary_game(stage,cards,scope):
    from deyan.public_locale import translate
    game = request.args.get('game','meaning')
    names = {'meaning':('词义快选','Meaning quiz'), 'listen':('听音辨义','Listen and choose'),
             'match':('单词配对','Match pairs'), 'retry':('错词挑战','Missed-word challenge')}
    if game not in names:
        abort(404)
    if request.method!='GET' and request.method!='HEAD':
        abort(405)
    if game=='retry':
        progress = db.session.get(VocabularyProgress,(g.learner.id,'training/'+scope))
        cards = retry_cards(cards,progress.cards if progress else {})
    entries = []
    words, glosses = set(), set()
    for card in cards:
        word, gloss = spelling(card.word), ' '.join(card.gloss.split())
        if word and gloss and (game=='retry' or (word not in words and gloss not in glosses)):
            words.add(word)
            glosses.add(gloss)
            entry = dict(id=card.id,word=card.word,gloss=gloss)
            if game=='retry':
                entry['spellings'] = list(card.spellings)
            entries.append(entry)
    return render_template('vocabulary/game.html',active_nav=f'word-{stage}',title=translate(*names[game]),
                           game=game,games=[(key,translate(*labels)) for key,labels in names.items()],entries=entries)


def writing_practice(stage,title,cards,scope):
    from deyan.public_locale import translate
    mode = request.args.get('exercise','zh-en')
    layout = request.args.get('format','parts')
    if mode not in WRITING_MODES or layout not in WRITING_FORMATS:
        abort(404)
    if layout!='word':
        cards = list(sentences_for(cards,paired=mode!='dictation'))
    elif mode=='en-zh':
        cards = [c for c in cards if c.gloss and c.word]
    else:
        cards = [c for c in cards if c.spellings and (c.gloss or mode=='dictation')]
    key = (g.learner.id, f'writing-{mode}-{layout}/{scope}')
    if request.method=='POST':
        data = request.get_json(silent=True)
        if not isinstance(data,dict):
            return jsonify(error='invalid'),400
        db.session.execute(db.select(Learner.id).where(Learner.id==key[0]).with_for_update()).scalar_one()
        progress = db.session.get(VocabularyProgress,key,with_for_update=True)
        state = dict(progress.cards) if progress else {}
        result = writing_action(cards,state,mode,layout,data,spelling)
        if result is None:
            return jsonify(view=writing_view(cards,state,mode,layout)),409
        if progress is None:
            db.session.add(VocabularyProgress(learner_id=key[0],scope=key[1],cards=state))
        else:
            progress.cards = state
        db.session.commit()
        return jsonify(view=writing_view(cards,state,mode,layout),**result)
    progress = db.session.get(VocabularyProgress,key)
    return render_template('vocabulary/writing.html', active_nav=f'word-{stage}', title=title,
                           mode=mode, layout=layout, training_back=request.path + (
                               '?mode=training' if scope == 'book/' + '/'.join(VOCABULARY_PILOT) else ''),
                           modes=[(k,translate(*v)) for k,v in WRITING_MODES.items()],
                           formats=[(k,translate(*v)) for k,v in WRITING_FORMATS.items()],
                           view=writing_view(cards,progress.cards if progress else {},mode,layout))


def session_view(stage,title,book_title,cards,scope,back):
    if not cards:
        abort(404)
    mode = request.args.get('mode','word')
    if mode=='training':
        return guided_training(stage,title,book_title,cards,scope,back)
    if mode=='game':
        return vocabulary_game(stage,cards,scope)
    if mode=='writing':
        return writing_practice(stage,title,cards,scope)
    if mode not in ('word','sentence'):
        abort(404)
    sentence = mode=='sentence'
    examples = list(sentences_for(cards))
    task = request.args.get('task','copy' if sentence else 'guided')
    if task not in (('copy','recall','listen') if sentence else ('guided','copy','listen')):
        abort(404)
    independent = task in ('recall','listen')
    direct_copy = not sentence and task=='copy'
    typing_only = request.args.get('typing')=='1' and task in ('copy','listen')
    if sentence:
        cards = [c for c in examples if c.gloss] if task=='recall' else examples
        scope = f'sentence-{task}/{scope}' if independent else f'sentence/{scope}'
    elif independent:
        cards, scope = [c for c in cards if c.spellings], f'word-listen/{scope}'
    elif direct_copy:
        cards, scope = [c for c in cards if c.spellings], f'word-copy/{scope}'
    initial_phase = 'recall' if independent else 'copy' if sentence or direct_copy else 'card'
    key = (g.learner.id, scope)
    if request.method=='POST':
        data = request.get_json(silent=True)
        if not isinstance(data,dict):
            return jsonify(error='invalid'),400
        card = next((c for c in cards if c.id==data.get('id')),None)
        if not card:
            return jsonify(error='invalid'),400
        # Lock the learner before creating or changing a first-time progress row.
        db.session.execute(db.select(Learner.id).where(Learner.id==key[0]).with_for_update()).scalar_one()
        progress = db.session.get(VocabularyProgress,key,with_for_update=True)
        state = dict(progress.cards) if progress else {}
        saved = dict(state.get(card.id,{'phase':initial_phase}))
        action, phase = data.get('action'), saved['phase']
        ok = True
        if action=='study' and phase=='card':
            if card.spellings:
                saved['phase'] = 'copy'
            else:
                finish_card(saved)
        elif action in ('copy','recall') and phase==action and card.spellings:
            value = data.get('answer')
            if not isinstance(value,str) or not value.strip() or len(value)>(800 if sentence else 300):
                return jsonify(error='answer'),400
            expected = (card.word,) if action=='copy' else card.spellings
            def canonical(item):
                normalized = spelling(item,case_sensitive=sentence and not independent)
                return normalized.rstrip('.?!') if sentence and independent else normalized

            ok = canonical(value) in {canonical(x) for x in expected}
            if ok and (sentence or independent or direct_copy):
                saved['phase'] = 'done'
            elif ok and action=='copy':
                saved['phase'] = 'recall'
            elif ok:
                finish_card(saved)
            elif action=='recall':
                saved['missed'] = True
        elif action=='reveal' and phase=='recall' and not independent:
            saved.update(phase='copy', missed=True)
        elif action=='review' and not sentence and not independent and phase=='done' and saved['due']<=today().isoformat():
            saved['phase'] = 'recall' if card.spellings else 'card'
        else:
            return jsonify(error='phase', cards=state),409
        state[card.id] = saved
        if progress is None:
            progress = VocabularyProgress(learner_id=key[0],scope=scope,cards=state)
            db.session.add(progress)
        else:
            progress.cards = state
        db.session.commit()
        return jsonify(ok=ok, cards=state)
    progress = db.session.get(VocabularyProgress,key)
    states = progress.cards if progress else {}
    return render_template('vocabulary/train.html',stage=stage,active_nav=f'word-{stage}',title=title,
                           book_title=book_title,back=back,cards=[c.face() for c in cards],
                           states=states,day=today().isoformat(),mode=mode,task=task,initial_phase=initial_phase,
                           typing_only=typing_only,sentence_count=len(examples),recall_count=sum(bool(c.gloss) for c in examples))


def finish_card(state):
    level = 0 if state.get('missed') else min(state.get('level',-1)+1,len(INTERVALS)-1)
    state.update(phase='done', level=level, due=(today()+timedelta(days=INTERVALS[level])).isoformat())
    state.pop('missed',None)
