"""Disposable browser QA server; never uses the configured MySQL database."""
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app
from deyan.courses import empty_course, publish, seed_courses
from deyan.models import BankEntry, Course, CourseAttempt, Learner, Operator
from ext import db
from waitress import serve
from werkzeug.security import generate_password_hash

app = create_app({'TESTING': True, 'SECRET_KEY': 'browser-test-secret-'*3,
                  'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SESSION_COOKIE_SECURE': False})
if seconds := os.environ.get('DEYAN_BROWSER_EXAM_SECONDS'):
    app.config['TIMED_EXAM_SECONDS'] = int(seconds)
with app.app_context():
    db.create_all()
    seed_courses()
    if os.environ.get('DEYAN_BROWSER_VOCAB_FIXTURE') == '1':
        from vocab_fixture import textbook_fixture
        textbook_fixture()
    if os.environ.get('DEYAN_BROWSER_MONTHLY_FIXTURE') == '1':
        learner = Learner(nickname='Ranking fixture')
        db.session.add(learner)
        db.session.flush()
        for year in range(2019,2026):
            content = dict(empty_course(),track='高中英语',kind='综合卷',bank_format=True,graded_count=1,
                           title=f'{year}年高考英语试卷（北京）（机考 无听力）',
                           questions=[dict(stem='Choose one.', options=['Yes','No'], answer=0)])
            course = Course(draft=content,latest_number=0)
            db.session.add(BankEntry(course=course,category='exam',visibility='public',rights='open',source='Browser fixture'))
            edition = publish(course)
            db.session.add(CourseAttempt(learner_id=learner.id,edition_id=edition.id,answers=[0],nonce=f'monthly-{year}'))
    if os.environ.get('DEYAN_BROWSER_PAGED_FIXTURE') == '1':
        for index in range(33):
            content = dict(empty_course(), track='高中英语',kind='阅读',
                           title=f'Pagination fixture {index:02}',material='Example passage.',
                           questions=[dict(stem='Choose one.',options=['Yes','No'],answer=0)])
            course = Course(draft=content,latest_number=0)
            db.session.add(BankEntry(course=course,category='special',visibility='public',
                                     rights='original',source='Isolated browser fixture'))
            publish(course)
    if os.environ.get('DEYAN_BROWSER_LAYOUT_FIXTURE') == '1':
        questions = [dict(number=n,stem=f'Sample question {n}?',options=['First','Second'],answer=0)
                     for n in range(1,7)]
        questions[0].update(stem='Sample question 1? 【答案】B', options=['First 【解析】 Hidden note','Second'])
        groups = [dict(label=f'阅读理解 {letter} 篇',first=first,last=first+2,
                       blocks=[dict(text=t) for t in (letter,'A Walk Through Town',
                           'We spent the morning following the river through this little village',
                           'and recording the names of the birds.')])
                  for letter,first in (('A',1),('B',4))]
        content = dict(empty_course(),track='高中英语',kind='阅读', title='Archive layout fixture',
                       questions=questions,exam_material=groups,archive_interactive=1)
        course = Course(draft=content,latest_number=0)
        db.session.add(BankEntry(course=course,category='special',visibility='public',
                                 rights='original',source='Isolated browser fixture'))
        publish(course)
        listening = dict(label='听力第三节',first=1,last=5,
                         blocks=[dict(text=t) for t in ('Listen to the discussion.', '例: Worked example.',
                                 'A. Sample choice. B. Example option. C. Answer option.', '答案是C.')])
        choice = [dict(number=n,printed_number=n if n<=5 else n-5,stem=f'Exam question {n}?',
                       options=['First','Second','Third'],answer=0) for n in range(1,12)]
        matching = dict(label='七选五',first=6,last=8,blocks=[dict(text='Read and choose a sentence.')])
        reading = dict(label='阅读理解 A 篇',first=9,last=11,blocks=[dict(text='Read this passage before answering.')])
        for q in choice[5:8]:
            q['options'] = [f'Sentence choice {n}' for n in range(1,8)]
        content = dict(empty_course(),track='高中英语',kind='综合卷', title='Timed layout fixture',bank_format=True,
                       questions=choice,graded_count=len(choice),exam_material=[listening,matching,reading],archive_interactive=1)
        course = Course(draft=content,latest_number=0)
        db.session.add(BankEntry(course=course,category='exam',visibility='public',
                                 rights='original',source='Isolated browser fixture'))
        publish(course)
    db.session.add(Operator(email='ops@browser.test', password_hash=generate_password_hash('isolated-browser-test')))
    db.session.commit()

@app.get('/_test/identity')
def identity():
    return {'mode': 'deyan-isolated-browser-test'}

serve(app, host='127.0.0.1', port=int(os.environ.get('DEYAN_BROWSER_PORT','9010')), threads=1)
