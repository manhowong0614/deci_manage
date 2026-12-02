from datetime import date, timedelta
import json
import re

import pytest

from app import create_app
from deyan.accounts import new_learner
from deyan.courses import publish
from deyan.models import BankEntry, Course, VocabularyProgress, utcnow
from deyan.vocab_import import parse_words, vocabulary_pack
from ext import db
from vocab_fixture import BOOK, BOOK_URL, LESSON_URL, textbook_fixture


@pytest.fixture
def learners(monkeypatch):
    app = create_app(dict(TESTING=True, SECRET_KEY='local-vocabulary-test-'*3,
                          SQLALCHEMY_DATABASE_URI='sqlite://', SESSION_COOKIE_SECURE=False))
    monkeypatch.setattr('deyan.vocabulary.today', lambda: date(2026,11,29))
    with app.app_context():
        db.create_all()
        textbook_fixture()
        ids = [new_learner(name,'student',email=f'{name}@vocab.test').id for name in ('a','b')]
        db.session.commit()
    clients = [app.test_client(),app.test_client()]
    for i,client in enumerate(clients):
        with client.session_transaction() as session:
            session.update(learner_id=ids[i], csrf='isolated-vocab-token')
    yield app,*clients
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def act(client, action, id='fixture-entry-1', url=LESSON_URL, **data):
    return client.post(url,json=dict(action=action,id=id,**data),headers={'X-CSRF-Token':'isolated-vocab-token'})


def test_native_catalog_and_spelling_with_due_schedule(learners,monkeypatch):
    app, student, second = learners
    url = '/learn/banks/words?stage='
    assert BOOK_URL in student.get(url+'senior').get_data(as_text=True)
    assert BOOK_URL in student.get(url+'senior&edition=pep').get_data(as_text=True)
    assert BOOK_URL not in student.get(url+'senior&edition=fltrp').get_data(as_text=True)
    assert '该版本暂未上线词汇' in student.get(url+'senior&edition=fltrp').get_data(as_text=True)
    assert BOOK_URL in student.get(url+'senior&q=练习第一册').get_data(as_text=True)
    for suffix in ('junior','cet4','senior&q=unrelated'):
        assert BOOK_URL not in student.get(url+suffix).get_data(as_text=True)
    assert 'School (1)' in student.get(BOOK_URL).get_data(as_text=True)
    assert student.get(LESSON_URL.replace('/u1/','/u2/')).status_code==404
    assert student.post(LESSON_URL,json={'action':'study'}).status_code==400
    html = student.get(LESSON_URL).get_data(as_text=True)
    assert 'fixture-entry-1' in html and 'fixture-entry-3' not in html
    assert act(student,'recall',answer='colour').status_code==409
    assert act(student,'study').json['cards']['fixture-entry-1']['phase']=='copy'
    assert act(student,'copy',answer='color').json['ok'] is False  # Copy the shown spelling.
    assert act(student,'copy',answer='Ｃｏｌｏｕｒ').json['ok'] is True
    assert '"phase": "recall"' in student.get(LESSON_URL).get_data(as_text=True)
    assert act(second,'recall',answer='colour').status_code==409
    assert act(student,'recall',answer='wrong').json['ok'] is False
    assert act(student,'reveal').json['cards']['fixture-entry-1']['phase']=='copy'
    assert act(student,'copy',answer='colour').json['ok']
    first = act(student,'recall',answer='color').json['cards']['fixture-entry-1']
    assert first==dict(phase='done',level=0,due='2026-11-30')
    assert act(student,'study',id='fixture-entry-2').json['cards']['fixture-entry-2']['phase']=='done'
    assert act(student,'review').status_code==409
    assert '2/2' in student.get(BOOK_URL).get_data(as_text=True)
    monkeypatch.setattr('deyan.vocabulary.today', lambda: date(2026,11,30))
    assert '待复习' in student.get(BOOK_URL).get_data(as_text=True)
    assert act(student,'review').json['cards']['fixture-entry-1']['phase']=='recall'
    assert act(student,'recall',answer='colour').json['cards']['fixture-entry-1']['due']=='2026-12-03'
    with app.app_context():
        progress = db.session.scalars(db.select(VocabularyProgress)).one()
        assert progress.scope.startswith('book/')


def test_imported_vocabulary_uses_same_trainer(learners):
    app, student, _ = learners
    with app.app_context():
        rows = [dict(word=f'word{i}',meanings=['释义']) for i in range(9)]
        course = Course(draft=vocabulary_pack('文档词包','junior',rows),latest_number=0)
        db.session.add(BankEntry(course=course,category='special',visibility='public',rights='original',source='test'))
        publish(course)
        db.session.commit()
        course_id = course.id
    url = f'/learn/vocabulary/lists/{course_id}'
    assert url in student.get(f'/learn/banks/items/{course_id}').get_data(as_text=True)
    assert url+'/2' in student.get(url).get_data(as_text=True)
    assert student.get(url+'/3').status_code==404
    assert act(student,'study',id='0',url=url+'/2').status_code==400
    assert act(student,'study',id='8',url=url+'/2').status_code==200
    assert act(student,'copy',id='8',url=url+'/2',answer='word8').json['ok']
    assert act(student,'recall',id='8',url=url+'/2',answer='word8').json['ok']
    assert '1/1' in student.get(url).get_data(as_text=True)
    assert '1 人正在学习' in student.get(url).get_data(as_text=True)
    assert '文档词包' in student.get('/learn/banks/words/monthly?stage=junior&fragment=1').get_data(as_text=True)
    assert student.get('/learn/banks/words?stage=junior&sort=popular').status_code==200
    assert '本课暂无例句' in student.get(url+'/2?mode=sentence').get_data(as_text=True)


def test_sentence_typing_validates_case_and_stores_separate_progress(learners):
    app, student, _ = learners
    url = LESSON_URL+'?mode=sentence'
    html = student.get(url).get_data(as_text=True)
    data = json.loads(re.search(r'data-vocab-data>(.*?)</script>',html,re.S)[1])
    assert len(data['cards'])==1
    card, = data['cards']
    assert card['word']=='Choose a colour.'
    assert not act(student,'copy',card['id'],url,answer='choose a colour.').json['ok']
    assert not act(student,'copy',card['id'],url,answer='Choose a colour').json['ok']
    assert act(student,'copy',card['id'],url,answer='Choose a colour.').json['ok']
    assert '"phase": "done"' in student.get(url).get_data(as_text=True)
    assert '"phase": "done"' not in student.get(LESSON_URL).get_data(as_text=True)
    with app.app_context():
        assert db.session.scalar(db.select(VocabularyProgress.scope)).startswith('sentence/book/')


def test_translation_and_dictation_have_independent_progress(learners):
    from deyan.vocabulary import vocabulary_counts
    app, student, _ = learners
    recall_url = LESSON_URL+'?mode=sentence&task=recall'
    listen_url = LESSON_URL+'?mode=sentence&task=listen'
    word_url = LESSON_URL+'?task=listen'

    def cards(url):
        html = student.get(url).get_data(as_text=True)
        return json.loads(re.search(r'data-vocab-data>(.*?)</script>',html,re.S)[1])['cards']

    card, = cards(recall_url)
    assert card['word']=='Choose a colour.'
    bad = act(student,'recall',card['id'],recall_url,answer='a wrong guess').json
    assert not bad['ok'] and bad['cards'][card['id']]['phase']=='recall'
    assert act(student,'recall',card['id'],recall_url,answer='choose a colour').json['ok']
    assert '"phase": "done"' not in student.get(listen_url).get_data(as_text=True)
    assert '"phase": "done"' not in student.get(LESSON_URL+'?mode=sentence').get_data(as_text=True)
    assert cards(listen_url)[0]['word']==card['word']
    assert act(student,'recall',card['id'],listen_url,answer='choose a colour').json['ok']
    assert [item['id'] for item in cards(word_url)]==['fixture-entry-1']
    assert act(student,'recall',url=word_url,answer='color').json['ok']
    with app.app_context():
        scopes = db.session.scalars(db.select(VocabularyProgress.scope)).all()
        assert {scope.partition('/')[0] for scope in scopes} == {'sentence-recall','sentence-listen','word-listen'}
        assert vocabulary_counts('book',[BOOK]) == {BOOK:1}


def test_vocabulary_activity_counts_distinct_learners_and_applies_window(learners):
    from deyan.vocabulary import vocabulary_counts
    app, student, second = learners
    assert act(student,'study').status_code==200
    assert act(second,'study').status_code==200
    with app.app_context():
        scopes = db.session.scalars(db.select(VocabularyProgress).order_by(VocabularyProgress.learner_id)).all()
        db.session.add(VocabularyProgress(learner_id=scopes[0].learner_id,
                                          scope='sentence/'+scopes[0].scope,cards=scopes[0].cards))
        scopes[1].updated_at = utcnow()-timedelta(days=31)
        db.session.commit()
        assert vocabulary_counts('book',[BOOK]) == {BOOK:2}
        assert vocabulary_counts('book',[BOOK],since=utcnow()-timedelta(days=30)) == {BOOK:1}
    assert '2 人在学' in student.get('/learn/banks/words?stage=senior').get_data(as_text=True)
    assert '2 人正在学习' in student.get(BOOK_URL).get_data(as_text=True)


def test_vocab_document_can_include_paired_example():
    words = parse_words('heritage\t遗产\tWe protect our heritage.\t我们保护自己的遗产。\nheritage — 传承'.encode(),'词汇.txt')
    assert words == [dict(word='heritage',meanings=['遗产','传承'],
                          examples=[dict(en='We protect our heritage.',zh='我们保护自己的遗产。')])]


def test_guided_training_pilot_resume_retrieval_and_follow_up(learners, monkeypatch):
    app, student, _ = learners
    monkeypatch.setattr('deyan.vocabulary.VOCABULARY_PILOT',(BOOK,'u1','l1'))
    url = LESSON_URL+'?mode=training'
    book = student.get(BOOK_URL).get_data(as_text=True)
    assert url in book and '开始训练' in book

    def read():
        html = student.get(url).get_data(as_text=True)
        return json.loads(re.search(r'data-guide="data">(.*?)</script>',html,re.S)[1])['view']

    def move(view,action,**data):
        return act(student,action,view.get('id'),url,revision=view['revision'],**data)

    first = read()
    assert first['word']=='colour' and first['phase']=='learn'
    copy = move(first,'study').json['view']
    assert copy['phase']=='copy'
    assert move(first,'quick').status_code==409
    second = move(copy,'answer',answer='colour').json['view']
    assert second['word']=='a few' and read()==second
    recall = move(second,'study').json['view']
    assert recall['phase']=='recall' and 'word' not in recall and 'example' not in recall
    wrong = move(recall,'answer',answer='coluor').json
    assert wrong['wrongAt']==4
    hint = move(wrong['view'],'hint').json['view']
    assert hint['hint'].startswith('c ') and 'colour' not in str(hint)
    context = move(hint,'answer',answer='color').json['view']
    assert context['phase']=='context' and context['before']=='Choose a ' and context['after']=='.'
    assert 'word' not in context and 'example' not in context
    assert move(context,'answer',answer='wrong').json['wrongAt']==1
    end = move(read(),'answer',answer='color').json['view']
    assert end['independent']==0 and end['practise']==1 and end['reviewed']==1
    assert end['phase']=='done' and end['nextDue']=='2026-11-30' and read()==end
    assert '继续训练' in student.get(BOOK_URL).get_data(as_text=True)
    assert '"phase": "done"' not in student.get(LESSON_URL).get_data(as_text=True)
    monkeypatch.setattr('deyan.vocabulary.today',lambda:date(2026,11,30))
    assert '开始复习' in student.get(BOOK_URL).get_data(as_text=True)
    due = read()
    assert due['phase']=='recall' and due['id']=='fixture-entry-1'
    second = move(due,'answer',answer='colour').json['view']
    assert second['id']=='fixture-entry-2'
    context = move(second,'study').json['view']
    end = move(context,'answer',answer='colour').json['view']
    assert end['independent']==1 and end['practise']==0 and not end['ready']
    with app.app_context():
        states = db.session.scalar(db.select(VocabularyProgress.cards))
        assert states['fixture-entry-1']['due']=='2026-12-03'


def test_copy_only_mode_does_not_complete_the_backed_vocabulary_round(learners):
    _, student, _ = learners
    copy = LESSON_URL+'?task=copy'
    assert act(student,'copy',url=copy,answer='colour').json['cards']['fixture-entry-1']['phase']=='done'
    html = student.get(LESSON_URL+'?mode=training').get_data(as_text=True)
    assert '"phase": "learn"' in html and '"complete": 0' in html


def test_practice_games_use_current_lesson_and_retry_uses_the_current_learner(learners):
    _, student, other = learners
    guide = LESSON_URL+'?mode=training'

    def read_game(client,name):
        response = client.get(LESSON_URL+'?mode=game&game='+name)
        assert response.status_code==200
        return json.loads(re.search(r'data-game="data">(.*?)</script>',response.get_data(as_text=True),re.S)[1])

    for name in ('meaning','listen','match'):
        data = read_game(student,name)
        assert data['game']==name
        assert [entry['word'] for entry in data['items']]==['colour','a few']
    assert read_game(student,'retry')['items']==[]
    assert student.get(LESSON_URL+'?mode=game&game=unknown').status_code==404

    def move(view,action,**data):
        return act(student,action,id=view['id'],url=guide,revision=view['revision'],**data).json['view']

    html = student.get(guide).get_data(as_text=True)
    view = json.loads(re.search(r'data-guide="data">(.*?)</script>',html,re.S)[1])['view']
    view = move(move(view,'quick'),'study')
    assert view['phase']=='recall'
    view = move(view,'answer',answer='wrong')
    assert [entry['word'] for entry in read_game(student,'retry')['items']]==['colour']
    assert read_game(other,'retry')['items']==[]
    assert act(student,'answer',url=LESSON_URL+'?mode=game&game=retry',answer='colour').status_code==405
    assert move(view,'answer',answer='colour')['phase']=='context'


def test_writing_modes_formats_and_saved_progress(learners):
    _, student, other = learners

    def path(mode, layout):
        return LESSON_URL+f'?mode=writing&exercise={mode}&format={layout}'

    def read(mode, layout, client=student):
        response = client.get(path(mode,layout))
        assert response.status_code==200
        return json.loads(re.search(r'data-writing="data">(.*?)</script>',response.get_data(as_text=True),re.S)[1])['view']

    def write(mode, layout, action, view, **data):
        return act(student,action,view.get('id'),path(mode,layout),**data)

    assert '更多玩法' in student.get(LESSON_URL).get_data(as_text=True)
    assert 'exercise=zh-en' in student.get(LESSON_URL+'?mode=training').get_data(as_text=True)
    for mode in ('zh-en','en-zh','dictation'):
        for layout in ('word','parts','sentence'):
            start = read(mode,layout)
            assert start['total']==(2 if mode=='en-zh' and layout=='word' else 1)
            assert 'reference' not in start
            assert ('widths' in start)==(layout=='parts')
            assert ('prompt' in start)==(mode!='dictation')

    parts = read('zh-en','parts')
    assert parts['prompt']=='选择一种颜色。' and parts['widths']==[6,3,7]
    assert write('zh-en','parts','check',parts,answer='pick a color').json['mismatch']
    compare = write('zh-en','parts','reference',parts,answer='Pick a color.').json['view']
    assert compare['reference']=='Choose a colour.' and read('zh-en','parts')==compare
    assert write('zh-en','parts','check',parts,answer='choose a colour').status_code==409
    assert write('zh-en','parts','accept',compare).json['view']['checked']==1
    assert read('zh-en','parts',other)['complete']==0
    assert read('zh-en','sentence')['complete']==0

    chinese = read('en-zh','sentence')
    assert chinese['prompt']=='Choose a colour.'
    comparison = write('en-zh','sentence','check',chinese,answer='挑选一个颜色。').json['view']
    assert comparison['response']=='挑选一个颜色。' and comparison['reference']=='选择一种颜色。'
    edit = write('en-zh','sentence','edit',comparison).json
    assert edit['restore']=='挑选一个颜色。' and edit['view']['phase']=='answer'
    assert 'reference' not in edit['view']

    dictation = read('dictation','sentence')
    assert dictation['audio']=='Choose a colour.'
    assert write('dictation','sentence','check',dictation,answer=' choose a colour ').json['correct']
    assert write('dictation','word','check',read('dictation','word'),answer='COLOR').json['correct']
    dictation = read('dictation','parts')
    revealed = write('dictation','parts','reference',dictation).json['view']
    result = write('dictation','parts','again',revealed).json['view']
    assert result['checked']==0 and result['again']==1
    assert write('dictation','parts','restart',result).json['view']==dictation
