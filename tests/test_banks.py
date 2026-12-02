import io
import re
from datetime import datetime, timedelta
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pytest
from PIL import Image

from app import create_app
from deyan.accounts import new_learner
from deyan.banks import paper_cover_identity
from deyan.courses import empty_course, publish
from deyan.models import BankEntry, BankFile, BankReview, CatalogSearch, Course, CourseAttempt, CourseDraft, CourseEdition, ExerciseNote, Learner, Operator, TimedExam, TimedExamTotal, TopicCover, WritingAssessment, utcnow
from deyan.exam_rights import scan_docx
from deyan.study import learning_overview
from ext import db


@pytest.fixture
def members():
    app = create_app(dict(TESTING=True, SECRET_KEY='local-question-bank-test-' * 2,
                          SQLALCHEMY_DATABASE_URI='sqlite://', SESSION_COOKIE_SECURE=False))
    with app.app_context():
        db.create_all()
        owner = new_learner('上传同学', 'student', email='owner@bank.test')
        teacher = new_learner('作答老师', 'teacher', email='teacher@bank.test')
        operator = Operator(email='studio@bank.test', password_hash='unused')
        db.session.add(operator)
        db.session.commit()
        ids = (owner.id, teacher.id, operator.id)
    clients = []
    for index, user_id in enumerate(ids):
        client = app.test_client()
        path = '/admin/' if index == 2 else '/'
        with client.session_transaction(path) as session:
            session['operator_id' if index == 2 else 'learner_id'] = user_id
            session['csrf'] = 'test-token'
        clients.append(client)
    yield app, *clients
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def post(client, path, **data):
    return client.post(path, data=dict(csrf_token='test-token', **data))


def test_exam_folder_archive_preserves_original_and_private_status(members, tmp_path):
    app, learner, _, studio = members
    path = tmp_path / '2024年测试卷.pdf'
    Image.new('RGB', (140, 200), 'white').save(path)
    cli = app.test_cli_runner()
    args = ['import-exam-folder', str(tmp_path)]
    for options, expected in (([], 'pdf=1'), (['--apply'], 'pdf=1'), (['--apply'], 'existing=1')):
        result = cli.invoke(args=args + options)
        assert result.exit_code == 0, result.output or result.exception
        assert expected in result.output
    catalog = '/admin/banks?stage=senior&section=papers&draft_q=2024&draft_status=original'
    listing = studio.get(catalog).get_data(as_text=True)
    assert '2024年测试卷' in listing and '原卷归档' in listing
    assert '2024年测试卷' not in studio.get(catalog.replace('original','structured')).get_data(as_text=True)
    preview = re.search(r'href="(/admin/banks/import-exam/\d+)"', listing)[1]
    assert '试卷原稿' in studio.get(preview).get_data(as_text=True)
    content = studio.get(preview + '/files/paper?view=1')
    assert content.data == path.read_bytes() and content.headers['Content-Disposition'].startswith('inline')
    assert learner.get(preview + '/files/paper').status_code == 302
    assert post(studio, preview + '/publish').status_code == 400
    with app.app_context():
        row = db.session.scalars(db.select(Course)).one()
        assert row.latest_number == 0 and row.bank.visibility == 'private'
        course_id = row.id
    learner_link = f'/learn/banks/items/{course_id}'
    assert learner.get(learner_link).status_code == 404
    publish_args = ['publish-exam-archives', str(tmp_path), '--operator-id', '1']
    assert cli.invoke(args=publish_args).exit_code != 0
    result = cli.invoke(args=publish_args + ['--skip-rights-check'])
    assert result.exit_code == 0, result.output or result.exception
    assert 'Published 1 paper-based trainings' in result.output
    assert 'Published 0 paper-based trainings' in cli.invoke(args=publish_args + ['--skip-rights-check']).output
    training = learner.get('/learn/banks/papers?stage=senior&type=exam').get_data(as_text=True)
    assert '2024年测试卷' in training and '真题原卷' not in training
    assert learner.get('/learn/banks/papers?stage=senior&view=originals').location == '/learn/banks/papers?stage=senior'
    resource = learner.get(learner_link)
    assert resource.status_code == 200 and '开始作答' in resource.get_data(as_text=True)
    assert 'id="pack-outline-title">题目大纲' in resource.get_data(as_text=True)
    assert '<h2>答题卡</h2>' not in resource.get_data(as_text=True)
    assert learner.get(learner_link+'/files/paper?view=1').data == path.read_bytes()
    lesson = f'/learn/courses/{course_id}'
    assert '开始计时' in learner.get(lesson).get_data(as_text=True)
    started = post(learner, lesson+'/exam/start')
    assert started.status_code == 302
    page = learner.get(started.location).get_data(as_text=True)
    assert 'data-timed-exam' in page and 'training-paper-frame' in page and '全卷答题' in page
    finished = post(learner, started.location+'/finish',exam_revision='0',answer_0='1. A\n2. B')
    assert finished.status_code == 302
    result_page = learner.get(finished.location).get_data(as_text=True)
    assert '限时答卷已提交' in result_page and '1. A' in result_page and '2. B' in result_page
    with app.app_context():
        entry = db.session.get(BankEntry, course_id)
        assert entry.is_public and entry.rights=='unreviewed'
        assert entry.course.latest_number==1
        assert db.session.scalars(db.select(CourseAttempt)).one().answers == ['1. A\n2. B']


def input_value(page, name):
    assert page.status_code == 200
    return re.search('name="' + name + '" value="([^"]*)"', page.get_data(as_text=True))[1]


def test_monthly_rank_counts_recent_unique_learners_and_public_scope(members):
    app, owner, _, _ = members
    with app.app_context():
        learners = db.session.scalars(db.select(Learner.id).order_by(Learner.id)).all()
        recent = utcnow()-timedelta(days=4)
        old = recent-timedelta(days=35)

        def entry(title, category='special', track='高中英语', visibility='public', blocked=False):
            draft = dict(empty_course(),title=title,track=track,questions=[dict(stem='Choose one.',options=['A','B'],answer=0)])
            course = Course(draft=draft,latest_number=0)
            db.session.add(BankEntry(course=course,category=category,visibility=visibility,blocked=blocked,rights='original',source='测试'))
            return publish(course)

        def answered(edition, learner, time, nonce):
            db.session.add(CourseAttempt(learner_id=learner,edition_id=edition.id,answers=[0],nonce=nonce,created_at=time))

        first = entry('专项高热度')
        answered(first,learners[0],recent,'first-attempt')
        answered(first,learners[0],recent,'first-retry')
        db.session.add(CourseDraft(learner_id=learners[0],course_id=first.course_id,edition_id=first.id,
                                   answers=[0],revision='r1',updated_at=recent))
        db.session.add(CourseDraft(learner_id=learners[1],course_id=first.course_id,edition_id=first.id,
                                   answers=[0],revision='r2',updated_at=recent))
        for i in range(20):
            answered(entry(f'当月专项 {i:02}'),learners[0],recent,f'special-{i}')
        answered(entry('过往专项'),learners[0],old,'old')
        answered(entry('私有专项',visibility='private'),learners[0],recent,'private')
        answered(entry('下架专项',blocked=True),learners[0],recent,'blocked')
        answered(entry('初中专项',track='初中英语'),learners[0],recent,'junior')
        answered(entry('整卷练习',category='mock'),learners[0],recent,'mock')
        db.session.commit()

    specials = '/learn/banks/specials?stage=senior'
    papers = '/learn/banks/papers?stage=senior'
    def board(path):
        result = owner.get(path)
        assert result.status_code==200
        return re.search(r'<section class="catalog-monthly".*?</section>',result.get_data(as_text=True),re.S)[0]

    preview = board('/learn/banks/specials/monthly?stage=senior&fragment=1')
    assert preview.count('class="catalog-monthly-entry"')==10
    assert preview.index('专项高热度') < preview.index('当月专项 19')
    assert re.search(r'专项高热度.*?<strong>2</strong> 人在学',preview,re.S)
    assert all(title not in preview for title in ('过往专项','私有专项','下架专项','初中专项','整卷练习'))
    paper_rank = board('/learn/banks/papers/monthly?stage=senior&fragment=1')
    assert '整卷练习' in paper_rank and '专项高热度' not in paper_rank
    paper_overview = owner.get(papers).get_data(as_text=True)
    assert '<h1>高中真题模拟</h1>' in paper_overview and 'class="pack-back"' not in paper_overview
    assert 'data-catalog-paper-filter' in paper_overview and '共 <strong>1</strong> 份试卷' in paper_overview
    assert 'data-monthly-open' in paper_overview and 'class="catalog-monthly-entry"' not in paper_overview
    topic_overview = owner.get(specials).get_data(as_text=True)
    assert '<h1>高中题型专栏</h1>' in topic_overview and 'class="pack-back"' not in topic_overview
    assert topic_overview.index('featured-title') < topic_overview.index('catalog-topic-groups')
    featured = re.search(r'<section class="catalog-featured".*?</section>',topic_overview,re.S)[0]
    assert featured.count('class="pack-card"')==4
    assert featured.index('专项高热度') < featured.index('当月专项 19')
    assert all(title not in featured for title in ('过往专项','私有专项','下架专项','初中专项','整卷练习'))
    paper_list = owner.get(papers+'&type=mock').get_data(as_text=True)
    assert '<h1>高中真题模拟</h1>' in paper_list and 'catalog-hero' not in paper_list
    assert 'name="type" value="mock" aria-current="true"' in paper_list
    for catalog in (paper_list,paper_overview,owner.get(papers+'&type=exam').get_data(as_text=True)):
        assert '整卷练习' in re.search(r'<section class="catalog-featured".*?</section>',catalog,re.S)[0]
    full = '/learn/banks/specials/monthly?stage=senior'
    assert board(full).count('class="catalog-monthly-entry"')==10
    assert owner.get(full+'&page=2').status_code==404
    assert 'monthly-scope' not in owner.get(full+'&fragment=1').get_data(as_text=True)
    assert 'catalog-monthly-entry' not in owner.get(specials+'&type=阅读').get_data(as_text=True)
    assert 'catalog-monthly-entry' not in owner.get(specials+'&scope=mine').get_data(as_text=True)


def paper(client, prefix='/learn/banks', **values):
    data = dict(track='高中英语', category='exam', rights='personal', title='校内练习卷',
                paper=(io.BytesIO(b'Private source material'), 'paper.txt'), choice_key='AB?')
    if prefix.startswith('/admin/'):
        data.pop('choice_key')
        data.update(rights_reviewed='yes',rights_evidence='隔离环境中的授权凭证 TEST-123')
    return post(client, prefix + '/upload?section=papers', **dict(data, **values))


def set_visibility(client, detail, value, **extra):
    version = input_value(client.get(detail), 'version')
    return post(client, detail + '/visibility', visibility=value, version=version, **extra)


def legacy_member_special(app, studio, owner, data):
    # Existing member-owned specials still support moderation and visibility changes.
    assert post(studio, '/admin/banks/upload?section=specials', **data).status_code == 302
    with owner.session_transaction() as session:
        owner_id = session['learner_id']
    with app.app_context():
        course_id = db.session.scalar(db.select(Course.id).order_by(Course.id.desc()).limit(1))
        db.session.execute(db.update(BankEntry).where(BankEntry.course_id == course_id).values(owner_id=owner_id))
        db.session.commit()
    return f'/learn/banks/items/{course_id}'


def exam_docx(*, bad_count=False, notice='', ocr_glitches=False):
    headers = ['第一部分 听力', '第一节（共1小题）', '1. Listen to the first question.',
               'A. Coffee.\tB. Tea.\tC. Milk.', '第二节（共1小题）',
               '听下面一段较长对话，回答以下小题。', '2. Where is the school?',
               'A Near the park.\tB. By the river.\tC. In town.',
               '第二部分阅读', '第一节（共4小题）']
    if notice:
        headers.insert(0,notice)
    for i, label in enumerate('ABCD', 3):
        headers += [label, f'Reading passage {label}.']
        if label == 'A':
            headers.append(None)
        headers += [f'{i}. What does the passage say?', 'A. One.\tB. Two.\tC. Three.\tD. Four.']
    headers += ['第二节（共2小题）' if bad_count else '第二节（共1小题）', 'I enjoyed it. ___7___',
                *[f'{letter}. Choice {letter}.' for letter in 'ABCDEFG'],
                '第三部分 语言运用', '第一节（共1小题）', 'This is ___8___ text.',
                '8 A. an\tB. a\tC. that\tD. these', '第二节（共1小题）', 'I ___9___ (visit) last year.',
                '第四部分 写作', '第一节（15分）', '10. 写一封邮件。', 'Dear Alex,', '_____________',
                '第二节（25分）', '11. 根据所给段落开头语续写。', 'We looked down the road.',
                'Our neighbors had invited us to join them, and we did not yet know what to expect.',
                '注意：', '(1)续写两段。', 'We heard a knock at the door.', '_____________',
                'The following morning, we returned to the village.', '_____________']
    if ocr_glitches:
        headers[headers.index('第二部分阅读')] = '第二都分 阅读'
        headers[headers.index('3. What does the passage say?')] = '3  What does the passage say?'
    rows = []
    for line in headers:
        if line is None:
            rows.append('<w:tbl><w:tblGrid><w:gridCol w:w="2000"/><w:gridCol w:w="2000"/></w:tblGrid>'
                        '<w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr>'
                        '<w:p><w:r><w:drawing><a:blip r:embed="picture"/></w:drawing></w:r></w:p>'
                        '</w:tc></w:tr></w:tbl>')
        else:
            runs = '<w:tab/>'.join(f'<w:t>{escape(piece)}</w:t>' for piece in line.split('\t'))
            if line=='Reading passage A.':
                rows.append(f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:rPr><w:b/></w:rPr>{runs}</w:r></w:p>')
            elif line.startswith('I enjoyed it.'):
                rows.append(f'<w:p><w:pPr><w:ind w:firstLine="420"/></w:pPr><w:r>{runs}</w:r></w:p>')
            else:
                rows.append(f'<w:p><w:r>{runs}</w:r></w:p>')
    rels = '<Relationships><Relationship Id="picture" Target="media/chart.png"/></Relationships>'
    data, chart = io.BytesIO(), io.BytesIO()
    Image.new('RGB', (4, 4), 'white').save(chart, format='PNG')
    with ZipFile(data, 'w') as archive:
        archive.writestr('[Content_Types].xml', '<Types/>')
        archive.writestr('word/_rels/document.xml.rels', rels)
        archive.writestr('word/media/chart.png', chart.getvalue())
        archive.writestr('word/document.xml',
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
                         ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
                         ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><w:body>'
                         + ''.join(rows) + '</w:body></w:document>')
    return data.getvalue()


def test_archived_import_adds_specials_and_preserves_existing_edition(members,tmp_path):
    app, learner, other, studio = members
    sample = exam_docx()
    upload = post(studio,'/admin/banks/import-exam',stage='cet4',category='mock',
                  paper=(io.BytesIO(sample),'大学卷.docx'))
    assert upload.status_code == 302
    course_id = int(upload.location.rsplit('/',1)[1])
    assert '拆分到题型专项库' in studio.get(upload.location).get_data(as_text=True)
    rights = dict(source='测试来源',rights='original',confirm='yes',rights_reviewed='yes',rights_evidence='测试授权凭证 ORIGINAL-19')
    assert post(studio,upload.location+'/publish',publish_target='whole',**rights).location == upload.location
    with app.app_context():
        edition_id = db.session.get(Course,course_id).published_id
    assert post(studio,upload.location+'/publish',publish_target='specials',**rights).status_code == 302
    with app.app_context():
        assert db.session.get(Course,course_id).published_id==edition_id
        recovered = db.session.scalars(db.select(CourseEdition).where(CourseEdition.content['paper_topic'].as_string()=='阅读理解')).one()
        specialist_id = recovered.course_id
        assert recovered.content['track']=='大学英语四级'
        assert recovered.content['exam_source_id']==course_id
        assert not recovered.content['graded_count']
    assert '大学卷' in learner.get('/learn/banks/papers?stage=cet4').get_data(as_text=True)
    detail = learner.get(f'/learn/banks/items/{course_id}').get_data(as_text=True)
    assert '阅读理解 A 篇' in detail and '<h2>答题卡</h2>' not in detail
    download = learner.get(f'/learn/banks/items/{course_id}/files/paper')
    assert '下载原题' in detail and download.data == sample
    assert download.headers['Content-Disposition'].startswith('attachment')
    topics = '/learn/banks/specials'
    assert '大学卷' in learner.get(topics+'?stage=cet4&q=阅读理解').get_data(as_text=True)
    for term in ('阅读理解','阅读理解','unregistered term'):
        assert post(learner,topics+'/search-popularity',stage='cet4',q=term).status_code == 204
    assert post(other,topics+'/search-popularity',stage='senior',q='阅读理解').status_code == 204
    with app.app_context():
        assert [(r.stage,r.keyword) for r in db.session.scalars(db.select(CatalogSearch))] == [('cet4','阅读')]
    lesson = f'/learn/courses/{specialist_id}'
    page = learner.get(lesson)
    assert 'Reading passage A.' in page.get_data(as_text=True)
    answer = post(learner,lesson+'/submit',ticket=input_value(page,'ticket'),draft_revision='',answer_0='3. A')
    assert answer.status_code==302
    mine = learner.get('/learn/my-sheets?stage=cet4').get_data(as_text=True)
    assert '大学卷' in mine and 'my-sheet-card' in mine and 'origin=my-sheets' in mine
    assert '大学卷' not in other.get('/learn/my-sheets').get_data(as_text=True)
    p = tmp_path / '大学卷.docx'
    p.write_bytes(sample)
    report = app.test_cli_runner().invoke(args=['backfill-exam-specials',str(tmp_path),'--apply'])
    assert report.exit_code==0,report.exception
    assert 'papers=1 structured=0 split=1 created=0 unreadable=0' in report.output


def test_legacy_topics_and_timed_exam_share_interactive_choice_controls(members):
    from deyan.archive_exercises import interactive_archive
    from deyan.paper_outline import PrintedGroup

    app, learner, _, _ = members
    def printed(label,topic,kind,lines,first,last):
        return PrintedGroup(label,topic,kind,[(1,line) for line in lines],first,last)

    listening = printed('听力第一节','听力','听力',[
        'Listen and choose.', '1. Where is Rita?', 'A. Home. B. School. C. The station.'],1,1)
    reading = printed('阅读理解 A 篇','阅读理解','阅读',[
        'A', 'This is the relevant material.', '1. Where did he go?', 'A. Home. B. School. C. A shop. D. A park.',
        '2. What is the main idea?', 'A. Art. B. Work. C. Travel. D. Food.'],1,2)
    grammar = printed('语法填空','语法填空','语法',['Fill the gap.','She ___3___ (go) home. and ___4___ (read).'],3,4)
    uncertain = printed('阅读理解 B 篇','阅读理解','阅读',['Only part of the source is available.'],5,7)
    with app.app_context():
        item = dict(empty_course(),title='2022 source',track='高中英语',bank_format=True,graded_count=0)
        whole = interactive_archive(dict(item,kind='综合卷',paper_based=True),[listening,reading,grammar,uncertain])
        assert [(q['number'],q['printed_number']) for q in whole['questions']]==[(1,1),(2,1),(3,2),(4,3),(5,4),(6,5)]
        assert whole['questions'][-1]['archive_group'] and whole['graded_count']==0
        source = Course(draft=whole,latest_number=0)
        db.session.add(BankEntry(course=source,category='exam',visibility='public',rights='original',source='fixture'))
        publish(source)
        special = Course(draft=interactive_archive(dict(item,kind='阅读',paper_topic='阅读理解',exam_source_id=source.id,
                  paper_outline=[g.summary() for g in (reading,uncertain)]),[reading,uncertain]),latest_number=0)
        db.session.add(BankEntry(course=special,category='special',visibility='public',rights='original',source='fixture'))
        publish(special)
        db.session.commit()
        source_id,special_id=source.id,special.id
    lesson=learner.get(f'/learn/courses/{special_id}').get_data(as_text=True)
    timed_url=post(learner,f'/learn/courses/{source_id}/exam/start').location
    exam=learner.get(timed_url).get_data(as_text=True)
    for page in (lesson,exam):
        assert 'data-exam-desk' in page and 'data-paper-answer-sheet' not in page
        assert '1. Where did he go?' in page and 'type="radio"' in page and 'A shop.' in page
        assert 'This is the relevant material.' in page and 'Only part of the source is available.' in page
    assert 'data-timed-exam' not in lesson and 'data-timed-exam' in exam
    assert 'data-inline-answer="word"' in exam and 'data-exam-blank="4">3<' in exam


def test_language_preference_is_shared_by_public_and_learning_views(members):
    app, learner, _, _ = members
    with app.app_context():
        draft = dict(empty_course(),title='2024年高考英语试卷（北京）（机考 无听力）',track='高中英语',
                     kind='综合卷',bank_format=True,graded_count=1,questions=[dict(stem='Choose one.',options=['A','B'],answer=0)])
        course = Course(draft=draft,latest_number=0)
        db.session.add(BankEntry(course=course,category='exam',visibility='public',rights='open',source='fixture'))
        course_id = publish(course).course_id
        db.session.commit()
    english = post(learner,'/language',language='en',next='/login')
    assert english.status_code==303
    url = '/learn/banks/papers?stage=senior&type=mock'
    catalog = learner.get(url).get_data(as_text=True)
    assert '<html lang="en"' in catalog and 'High School Practice Exams' in catalog and 'My answer sheets' in catalog
    assert 'Monthly rankings' in catalog and 'Search by title' in catalog
    catalog = learner.get('/learn/banks/papers?stage=senior').get_data(as_text=True)
    assert '2024 Gaokao English · Beijing Paper · No listening section' in catalog
    assert '2024年高考英语试卷' not in catalog
    assert '2024 Gaokao English · Beijing Paper' in learner.get(f'/learn/banks/items/{course_id}').get_data(as_text=True)
    assert 'No answer sheets yet' in learner.get('/learn/my-sheets').get_data(as_text=True)
    change = post(learner,'/language',language='zh-CN',next=url)
    assert change.status_code==303 and change.location==url
    assert '<h1>高中真题模拟</h1>' in learner.get(url).get_data(as_text=True)
    assert post(learner,'/language',language='en',next='//example.test/learn/').location=='/'


@pytest.mark.parametrize('first,second', [('specials','whole'), ('whole','specials')])
def test_structured_exam_destinations_can_publish_independently(members, first, second):
    app, learner, _, studio = members
    upload = post(studio, '/admin/banks/import-exam', category='exam',
                  paper=(io.BytesIO(exam_docx()),'独立发布测试卷.docx'))
    preview = upload.location
    course_id = int(preview.rsplit('/',1)[1])
    endpoint = preview + '/publish'
    rights = dict(source='隔离测试来源', rights='open', confirm='yes', rights_reviewed='yes',
                  rights_evidence='隔离测试授权凭证 ABC123')
    assert post(studio, endpoint, publish_target=first, key_3='B', **rights).location == preview
    with app.app_context():
        rows = db.session.scalars(db.select(CourseEdition)).all()
        assert {row.course.bank.category for row in rows} == {'special' if first=='specials' else 'exam'}
        assert len(rows) == (7 if first=='specials' else 1)
        assert all('exam_import' not in row.content for row in rows)
    assert learner.get(f'/learn/banks/items/{course_id}').status_code == (200 if first=='whole' else 404)
    assert post(studio, endpoint, publish_target=first).status_code == 409
    assert post(studio, preview+'/discard').status_code == 409
    assert post(studio, endpoint, publish_target=second).status_code == 302
    with app.app_context():
        rows = db.session.scalars(db.select(CourseEdition)).all()
        assert len(rows)==8
        assert all(q['answer']==1 for row in rows for q in row.content['questions'] if q['number']==3)
        assert 'exam_import' not in db.session.get(Course,course_id).draft


def test_exam_import_preview_and_atomic_publish(members):
    app, _, student, studio = members
    start = '/admin/banks/import-exam'
    sample = exam_docx()

    def upload(client):
        return post(client, start, category='exam', paper=(io.BytesIO(sample), '高中测试卷（空白卷）.docx'))

    non_operator = app.test_client()
    with non_operator.session_transaction('/admin/') as session:
        session['learner_id'] = 2
        session['csrf'] = 'test-token'
    assert upload(non_operator).status_code == 403
    imported = upload(studio)
    assert imported.status_code == 302
    preview = imported.location
    course_id = int(preview.rsplit('/', 1)[1])
    assert upload(studio).location == preview
    body = studio.get(preview).get_data(as_text=True)
    assert '发布到题型专项库' in body and '发布整卷到真题模拟库' in body and '高中测试卷</h1>' in body
    assert '识别成功' in body and '共 11 题，已拆出 7 个专项' in body
    noisy = post(studio,start,category='exam',paper=(io.BytesIO(exam_docx(ocr_glitches=True)), '题号修复测试卷.docx'))
    assert noisy.status_code == 302
    fixed_preview = studio.get(noisy.location).get_data(as_text=True)
    assert '题型与题号核对' in fixed_preview and '共 11 题，已拆出 7 个专项' in fixed_preview
    original = studio.get(f'/admin/banks/exam-original/{course_id}').get_data(as_text=True)
    assert original.index('Listen to the first question.') < original.index('Where is the school?') < original.index('Reading passage A.')
    assert '高中测试卷' in studio.get('/admin/banks?stage=senior&section=papers').get_data(as_text=True)
    assert '高中测试卷' not in studio.get('/admin/banks?stage=senior&section=specials').get_data(as_text=True)
    assert studio.get(preview + '/files/fig1').mimetype == 'image/png'
    assert student.get(f'/learn/banks/items/{course_id}').status_code == 404
    assert student.get(f'/learn/banks/items/{course_id}/files/paper').status_code == 404
    license_info = dict(source='仅用于隔离测试', rights='open', confirm='yes',rights_reviewed='yes',
                        rights_evidence='隔离测试授权凭证 ABC123',audio_evidence='隔离测试录音凭证 SOUND-123')
    assert post(studio, preview + '/publish', **dict(license_info, rights='licensed')).status_code == 400
    assert post(studio, preview + '/publish', **dict(license_info, rights_evidence='')).status_code == 400
    assert post(studio, preview + '/publish', key_7='H', **license_info).status_code == 400
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(CourseEdition.id))) == 0
    audio = (io.BytesIO(b'ID3' + b'\0' * 10), 'listening.mp3')
    section_two = (io.BytesIO(b'ID3-section-two'), 'second.mp3')
    result = post(studio, preview + '/publish', key_3='B', key_7='G',
                  key_9='visited | had visited', key_11='Test sample writing.', audio=audio, audio2=section_two, **license_info)
    assert result.status_code == 302 and result.location == '/admin/banks?stage=senior&section=papers'
    assert upload(studio).status_code == 400
    assert post(studio, preview + '/publish', **license_info).status_code == 404
    with app.app_context():
        editions = db.session.scalars(db.select(CourseEdition).order_by(CourseEdition.id)).all()
        whole, listen, reading, gaps, cloze, grammar, letter, continuation = editions
        assert [e.course.bank.category for e in editions] == ['exam'] + ['special'] * 7
        assert len(whole.content['questions']) == 11
        assert whole.content['graded_count'] == 3
        assert reading.content['questions'][0]['answer'] == 1
        assert len(gaps.content['questions'][0]['options']) == 7 and gaps.content['questions'][0]['answer'] == 6
        assert grammar.content['questions'][0]['accepted'] == ['visited', 'had visited']
        assert continuation.content['questions'][0]['reference'] == 'Test sample writing.'
        assert {file.slot for file in whole.course.bank.files} == {'paper', 'audio', 'audio2', 'fig1'}
        assert {file.slot for file in listen.course.bank.files} == {'audio', 'audio2'}
        assert {file.slot for file in reading.course.bank.files} == {'fig1'}
        assert not cloze.course.bank.files
        reading_id,reading_edition_id = reading.course_id,reading.id
        gap_id = gaps.course_id
        grammar_id = grammar.course_id
        writing_id = letter.course_id
        continuation_id = continuation.course_id
        listening_id,listening_edition_id = listen.course_id,listen.id
    audio_admin = f'/admin/banks/{course_id}/listening-audio'
    assert '上传或替换分节听力' in studio.get(f'/admin/banks/{course_id}').get_data(as_text=True)
    assert '到原卷管理分节听力' in studio.get(f'/admin/banks/{listening_id}').get_data(as_text=True)
    assert post(studio,audio_admin,audio1=(io.BytesIO(b'ID3-section-one'),'first.mp3')).status_code==400
    listening_url = f'/learn/courses/{listening_id}'
    page = student.get(listening_url)
    first_html = page.get_data(as_text=True)
    assert 'data-full-audio' in first_html and 'data-listening-player="2"' in first_html
    assert post(student,listening_url+'/draft',ticket=input_value(page,'ticket'),draft_revision='',answer_0='0').status_code==302
    result = post(studio,audio_admin,audio1=(io.BytesIO(b'ID3-section-one'),'first.mp3'),
                  rights_reviewed='yes',audio_evidence='隔离音频测试凭证 S1-123')
    assert result.status_code==302
    updated = student.get(listening_url).get_data(as_text=True)
    assert 'data-full-audio' not in updated and 'value="0" checked' in updated
    for ident in (course_id,listening_id):
        asset = student.get(f'/learn/banks/items/{ident}/files/audio1')
        assert asset.mimetype=='audio/mpeg' and asset.data==b'ID3-section-one'
        assert asset.headers['Content-Disposition'].startswith('inline')
        assert student.get(f'/learn/banks/items/{ident}/files/audio2').data==b'ID3-section-two'
    with app.app_context():
        assert db.session.get(Course,listening_id).published_id==listening_edition_id
        assert db.session.get(Course,course_id).draft['rights_review']['section_audio_evidence']['audio1']=='隔离音频测试凭证 S1-123'
    assert '高中测试卷' in student.get('/learn/banks/papers?stage=senior&type=exam').get_data(as_text=True)
    assert '语法填空' in student.get('/learn/banks/specials?stage=senior&type=语法').get_data(as_text=True)
    grammar_list = student.get('/learn/banks/specials?stage=senior&type=语法填空').get_data(as_text=True)
    assert '语法填空题型专栏' in grammar_list and f'/learn/banks/items/{grammar_id}?' in grammar_list
    listening_list = student.get('/learn/banks/specials?stage=senior&type=听力').get_data(as_text=True)
    assert '进行中' in listening_list
    catalog = '/learn/banks/specials?stage=senior'
    overview = student.get(catalog).get_data(as_text=True)
    assert 'aria-label="查看全部读后续写"' in overview and 'aria-label="查看全部应用文写作"' in overview
    assert 'aria-label="查看全部写作"' not in overview
    for name, course, excluded in (('读后续写',continuation_id,writing_id), ('应用文写作',writing_id,continuation_id)):
        listing = student.get(catalog + '&type=' + name).get_data(as_text=True)
        assert f'<h1>{name}题型专栏</h1>' in listing and 'catalog-hero' not in listing
        assert '选择题型' not in listing and '返回题型总览' in listing
        assert listing.count('class="pack-card"') == 1
        assert f'/learn/banks/items/{course}?' in listing and f'/learn/banks/items/{excluded}?' not in listing
    assert student.get(catalog + '&type=写作').get_data(as_text=True).count('class="pack-card"') == 2
    lesson_url = f'/learn/courses/{reading_id}'
    page = student.get(lesson_url)
    text = page.get_data(as_text=True)
    assert 'data-number="3"' in text and 'data-first="3"' in text and 'Reading passage B.' in text
    assert 'text-align:center;' in text and 'font-weight:700;' in text
    assert 'class="exam-word-table"' in text and 'colspan="2"' in text
    gap_detail = student.get(f'/learn/banks/items/{gap_id}').get_data(as_text=True)
    assert 'I enjoyed it. 〔7〕' in gap_detail and '选择填入此空的最佳句子。' not in gap_detail
    assert f'/learn/banks/items/{course_id}/files/paper' in gap_detail
    gap_url = f'/learn/courses/{gap_id}'
    gap_page = student.get(gap_url)
    gap_html = gap_page.get_data(as_text=True)
    assert all(value in gap_html for value in ('text-indent:21pt;', 'data-inline-answer="letter"', 'data-letters="ABCDEFG"'))
    assert '备选句' not in gap_html and gap_html.count('Choice G.')==1
    assert post(student,gap_url+'/submit',ticket=input_value(gap_page,'ticket'),draft_revision='',answer_0='H').status_code==400
    scored = post(student,gap_url+'/submit',ticket=input_value(gap_page,'ticket'),draft_revision='',answer_0='g')
    assert scored.status_code==302
    with app.app_context():
        gap_attempt = db.session.scalar(db.select(CourseAttempt))
        assert gap_attempt.score==1 and gap_attempt.answers==[6]
    grammar_url = f'/learn/courses/{grammar_id}'
    grammar_page = student.get(grammar_url)
    grammar_html = grammar_page.get_data(as_text=True)
    assert 'data-inline-answer="word"' in grammar_html
    assert re.search(r'<p class="exam-inline-context"><input[^>]+name="answer_0"[^>]+></p>',grammar_html)
    assert 'placeholder="填写答案"' not in grammar_html
    assert post(student,grammar_url+'/draft',ticket=input_value(grammar_page,'ticket'),draft_revision='',
                answer_0='visited').status_code==302
    resumed = student.get(grammar_url).get_data(as_text=True)
    assert 'value="visited"' in resumed and 'data-draft-restored' in resumed
    assert '〔9〕 (visit)' in student.get(f'/learn/banks/items/{grammar_id}').get_data(as_text=True)
    writing = student.get(f'/learn/banks/items/{writing_id}').get_data(as_text=True)
    assert all(value in writing for value in ('写一封邮件。', 'writing-outline', '开始作答'))
    assert '开始应用文作答' not in writing
    assert 'Dear Alex,' not in writing and '第四部分 写作' not in writing
    assert 'Dear Alex,' in student.get(f'/learn/courses/{writing_id}').get_data(as_text=True)
    assert 'data-passage-start="3"' in text and '私人笔记' in text
    figure = student.get(f'/learn/banks/items/{reading_id}/files/fig1')
    assert figure.status_code == 200 and figure.mimetype == 'image/png'
    answer = post(student, lesson_url + '/submit', ticket=input_value(page, 'ticket'), draft_revision='',
                  answer_0='1', answer_1='0', answer_2='0', answer_3='0')
    assert answer.status_code == 302
    with app.app_context():
        assert db.session.scalar(db.select(CourseAttempt.score).where(CourseAttempt.edition_id==reading_edition_id)) == 1


def imported_for_updates(studio):
    draft = post(studio,'/admin/banks/import-exam',category='exam',paper=(io.BytesIO(exam_docx()),'隔离答题卷.docx'))
    assert draft.status_code==302
    assert post(studio,draft.location+'/publish',rights='open',source='隔离测试资料',confirm='yes',
                rights_reviewed='yes',rights_evidence='隔离测试授权凭证 KEY-456').status_code==302
    return int(draft.location.rsplit('/',1)[1])


def linked_course(root, label):
    linked = db.session.scalars(db.select(Course).where(Course.draft['exam_source_id'].as_integer()==root)).all()
    return next(course.id for course in linked if course.id!=root and course.draft['exam_material'][0]['label']==label)


def test_update_published_keys_preserves_drafts_and_history(members):
    app, learner, peer, studio = members
    root = imported_for_updates(studio)
    with app.app_context():
        reading_id = linked_course(root,'阅读理解 A 篇')
    lesson = f'/learn/courses/{reading_id}'
    page = learner.get(lesson)
    old = post(learner,lesson+'/submit',ticket=input_value(page,'ticket'),draft_revision='',
               **{f'answer_{i}':'0' for i in range(4)})
    assert old.status_code==302
    page = peer.get(lesson)
    assert post(peer,lesson+'/draft',ticket=input_value(page,'ticket'),draft_revision='',answer_0='1').status_code==302
    key_url = f'/admin/banks/{root}/answer-key'
    denied = learner.get(key_url)
    assert denied.status_code==302 and denied.location.endswith('/admin/login')
    screen = studio.get(key_url)
    assert '客观题已录 0 / 9 道' in screen.get_data(as_text=True)
    values = {f'key_{number}':'' for number in range(1,12)}
    assert post(studio,key_url,edition_id=input_value(screen,'edition_id'),**dict(values,key_3='Z')).status_code==400
    assert post(studio,key_url,edition_id=input_value(screen,'edition_id'),**dict(values,key_3='B',key_9='visited | had visited')).status_code==302
    assert '客观题已录 2 / 9 道' in studio.get(key_url).get_data(as_text=True)
    assert post(studio,key_url,edition_id=input_value(screen,'edition_id'),**values).status_code==409
    fresh = peer.get(lesson)
    assert 'data-draft-restored' in fresh.get_data(as_text=True) and 'value="1" checked' in fresh.get_data(as_text=True)
    attempt = post(peer,lesson+'/submit',ticket=input_value(fresh,'ticket'),draft_revision=input_value(fresh,'draft_revision'),
                   **dict({f'answer_{i}':'0' for i in range(4)},answer_0='1'))
    assert attempt.status_code==302
    with app.app_context():
        old_attempt,new_attempt = db.session.scalars(db.select(CourseAttempt).order_by(CourseAttempt.id)).all()
        assert old_attempt.score is None and new_attempt.score==1 and old_attempt.edition_id!=new_attempt.edition_id
        assert db.session.scalar(db.select(db.func.count(CourseDraft.course_id)))==0


def test_same_question_notes_share_only_after_opt_in(members):
    app, owner, peer, studio = members
    root = imported_for_updates(studio)
    with app.app_context():
        reading = linked_course(root,'阅读理解 A 篇')
    notes = f'/learn/courses/{root}/notes/3'
    same = f'/learn/courses/{reading}/notes/3'
    current = owner.post(notes,headers={'Accept':'application/json'},data=dict(csrf_token='test-token',revision='',
                         body='<b>Locate the first clue.</b>',body_format='html'))
    assert current.status_code==200 and not current.json['shared']
    assert peer.get(same).json['peers']==[]
    assert owner.get(same).json['html']=='<b>Locate the first clue.</b>'
    public = owner.post(notes,headers={'Accept':'application/json'},data=dict(csrf_token='test-token',
                        revision=current.json['revision'],share='yes',body='<b>Locate the first clue.</b>',body_format='html'))
    assert public.status_code==200 and public.json['shared']
    assert peer.get(same).json['peers']==[{'name':'上传同学','html':'<b>Locate the first clue.</b>'}]
    assert peer.get(f'/learn/courses/{reading}/notes/4').json['peers']==[]
    assert peer.get(f'/learn/courses/{reading}/notes/100').status_code==404
    assert post(owner,f'/learn/courses/{reading}/note',revision='',body='private total',share='yes').status_code==400
    assert post(owner,same,revision=public.json['revision'],body='private again').status_code==302
    assert peer.get(same).json['peers']==[]


def test_timed_exam_uses_server_deadline_and_preserves_only_on_time_answers(members,monkeypatch):
    app, owner, peer, studio = members
    root = imported_for_updates(studio)
    url = f'/learn/courses/{root}'
    now = [1800000000000]
    monkeypatch.setattr('deyan.library.now_ms',lambda:now[0])
    ready = owner.get(url).get_data(as_text=True)
    assert '02:00:00' in ready and '开始计时' in ready
    empty_board = owner.get(url+'/leaderboard?panel=1').get_data(as_text=True)
    assert '暂无排名' in empty_board and '标准答案尚未录齐' not in empty_board and '我的排名</h3>' not in empty_board
    start = post(owner,url+'/exam/start',question='8',listed='yes')
    assert start.status_code==302 and start.location.endswith('#question-8')
    session_url = start.location.split('#',1)[0]
    assert owner.get(url).location==session_url
    assert post(owner,url+'/exam/start').location==session_url
    assert peer.get(session_url).status_code==404
    assert 'data-timed-exam' in owner.get(session_url).get_data(as_text=True)
    def send(action, **data):
        return owner.post(session_url+'/'+action,headers={'Accept':'application/json'},data=dict(csrf_token='test-token',**data))
    now[0] += 30000
    saved = send('save',exam_revision='0',answer_7='2',answer_6='h')
    assert saved.status_code==200 and saved.json=={'remaining_ms':7170000,'revision':1}
    assert send('save',exam_revision='0',answer_7='1').status_code==409
    assert send('expire').json['remaining_ms']==7170000
    resumed = owner.get(session_url).get_data(as_text=True)
    assert re.search(r'name="answer_7" value="2" checked',resumed)
    now[0] += 7170000
    late = send('finish',exam_revision='1',answer_7='0',answer_6='G')
    assert late.status_code==200 and 'result' in late.json
    assert send('save',exam_revision='1',answer_7='0').json==late.json
    assert owner.get(session_url).location==late.json['result']
    assert '时间到，已自动交卷' in owner.get(late.json['result']).get_data(as_text=True)
    with app.app_context():
        sitting = db.session.scalar(db.select(TimedExam))
        attempt = db.session.get(CourseAttempt,sitting.attempt_id)
        assert sitting.timed_out and sitting.elapsed_ms==7200000 and sitting.finished_ms==sitting.deadline_ms
        assert attempt.answers[7]==2 and attempt.answers[6] is None and sitting.score_units is None
        assert db.session.scalar(db.select(db.func.count(CourseAttempt.id)))==1
    assert post(owner,url+'/exam/start').location!=session_url


def test_timed_exam_leaderboard_scopes_deduplicates_and_respects_visibility(members,monkeypatch):
    app, owner, peer, studio = members
    root = imported_for_updates(studio)
    url = f'/learn/courses/{root}'
    key_url = f'/admin/banks/{root}/answer-key'
    keys = {f'key_{n}':'A' if n<9 else 'visited' if n==9 else '' for n in range(1,12)}
    assert post(studio,key_url,edition_id=input_value(studio.get(key_url),'edition_id'),**keys).status_code==302
    now = [1800000000000]
    monkeypatch.setattr('deyan.library.now_ms',lambda:now[0])
    def finish(client,listed,elapsed,**answer):
        active = post(client,url+'/exam/start',listed=listed).location
        now[0] += elapsed
        result = post(client,active+'/finish',exam_revision='0',**answer)
        assert result.status_code==302
        return result.location
    owner_result = finish(owner,'yes',64000,answer_0='0')
    peer_result = finish(peer,'no',55000,answer_2='0')
    assert '暂无排名' in peer.get(url+'/leaderboard').get_data(as_text=True)
    assert '作答老师' not in owner.get(url+'/leaderboard').get_data(as_text=True)
    assert post(owner,peer_result+'/leaderboard',listed='yes').status_code==404
    assert post(peer,peer_result+'/leaderboard',listed='yes').status_code==302
    owner_html = owner.get(url+'/leaderboard').get_data(as_text=True)
    assert '第 1 名' in owner_html and '第 2 名' not in owner_html and '01:04' in owner_html and '00:55' in owner_html
    assert owner_html.count('第 1 名皇冠')==2
    assert '作答老师' in owner_html and '上传同学（我）' in owner_html
    lower = finish(owner,'yes',3000,answer_0='1')
    assert owner.get(url+'/leaderboard').get_data(as_text=True).count('上传同学（我）')==1
    active = post(peer,url+'/exam/start',listed='yes').location
    assert post(peer,active+'/save',exam_revision='0',answer_0='0',answer_1='0').status_code==302
    now[0] += app.config['TIMED_EXAM_SECONDS']*1000+100
    assert '第 2 名' in owner.get(url+'/leaderboard').get_data(as_text=True)
    assert '/records/' in peer.get(active).location
    with app.app_context():
        timed = db.session.scalars(db.select(TimedExam).where(TimedExam.timed_out.is_(True))).one()
        assert timed.score_units==20 and timed.elapsed_ms==7200000
        edition_id = timed.edition_id
    assert post(owner,owner_result+'/leaderboard',listed='no').status_code==302
    assert '第 2 名' in owner.get(url+'/leaderboard').get_data(as_text=True)
    assert post(owner,lower+'/leaderboard',listed='no').status_code==302
    assert '暂无排名' in owner.get(url+'/leaderboard').get_data(as_text=True)
    revised = dict(keys,key_1='B')
    assert post(studio,key_url,edition_id=input_value(studio.get(key_url),'edition_id'),**revised).status_code==302
    assert '暂无排名' in owner.get(url+'/leaderboard').get_data(as_text=True)
    assert '作答老师' in owner.get(url+f'/leaderboard?edition={edition_id}').get_data(as_text=True)
    assert owner.get(url+'/leaderboard?edition=2').status_code==404


def test_timed_total_combines_writing_score_and_objective_points(members,monkeypatch):
    app, owner, peer, studio = members
    root = imported_for_updates(studio)
    url = f'/learn/courses/{root}'
    key_url = f'/admin/banks/{root}/answer-key'
    keys = {f'key_{n}':'A' if n<9 else 'visited' if n==9 else '' for n in range(1,12)}
    assert post(studio,key_url,edition_id=input_value(studio.get(key_url),'edition_id'),**keys).status_code==302
    peer_exam = post(peer,url+'/exam/start',listed='yes').location
    assert post(peer,peer_exam+'/finish',exam_revision='0',answer_0='0',answer_1='0',answer_2='0').status_code==302
    own = post(owner,url+'/exam/start',listed='yes').location
    finished = post(owner,own+'/finish',exam_revision='0',answer_0='0',answer_9='This is my application letter.').location
    waiting = owner.get(url+'/leaderboard?panel=1').get_data(as_text=True)
    assert '暂无排名' in waiting and 'data-exam-board-panel' in waiting and '<html' not in waiting
    assert '上传同学' not in peer.get(url+'/leaderboard?panel=1').get_data(as_text=True)
    app.config.update(WRITING_AI_URL='https://assessment.test/v1/chat/completions',WRITING_AI_KEY='test',WRITING_AI_MODEL='test')
    def assessment(settings,tasks):
        assert [(task['number'],task['maximum']) for task in tasks]==[(10,15)]
        return [dict(number=10,label='应用文',maximum=15,score=12,strengths=['要点齐全'],suggestions=['注意称呼'])]
    monkeypatch.setattr('deyan.library.assess',assessment)
    assert post(owner,finished+'/writing-assessment',consent='yes').status_code==302
    assert '最终得分 13 / 49 分' in owner.get(finished).get_data(as_text=True)
    board = owner.get(url+'/leaderboard?panel=1').get_data(as_text=True)
    assert '第 1 名皇冠' in board and '第 2 名皇冠' in board
    assert board.index('上传同学（我）') < board.index('作答老师')
    assert '第 1 名' in board and '最终分' in board
    with app.app_context():
        actual = db.session.get(CourseAttempt,int(finished.rsplit('/',1)[1]))
        sitting = db.session.scalar(db.select(TimedExam).where(TimedExam.attempt_id==actual.id))
        db.session.delete(db.session.get(TimedExamTotal,sitting.id))
        for i in range(10):
            learner = new_learner(f'分页测试{i}', 'student', email=f'rank-{i}@bank.test')
            db.session.flush()
            nonce = f'{i+1:032x}'
            sample = CourseAttempt(learner_id=learner.id,edition_id=actual.edition_id,nonce=nonce,answers=[None]*11,score=0)
            db.session.add(sample)
            db.session.flush()
            db.session.add(TimedExam(id=nonce,learner_id=learner.id,course_id=root,edition_id=actual.edition_id,
                                    started_ms=1800000000000,deadline_ms=1800000060000,finished_ms=1800000012000,
                                    elapsed_ms=12000,attempt_id=sample.id,listed=True,score_units=0))
            db.session.flush()
        db.session.commit()
    assert app.test_cli_runner().invoke(args=['init-study']).exit_code==0
    assert '最终得分 13 / 49 分' in owner.get(finished).get_data(as_text=True)
    first = owner.get(url+'/leaderboard?panel=1')
    second = owner.get(url+'/leaderboard?panel=1&page=2')
    assert 'data-next-page' in first.get_data(as_text=True) and '第 3 名皇冠' in first.get_data(as_text=True)
    assert '第 2 页' in second.get_data(as_text=True) and '上一页' in second.get_data(as_text=True)
    assert '分页测试9' in second.get_data(as_text=True) and 'data-next-page' not in second.get_data(as_text=True)


def test_continuation_draft_and_optional_ai_feedback(members,monkeypatch):
    app, _, student, studio = members
    root = imported_for_updates(studio)
    with app.app_context():
        course_id = linked_course(root,'读后续写')
    lesson = f'/learn/courses/{course_id}'
    outline = student.get(f'/learn/banks/items/{course_id}').get_data(as_text=True)
    assert 'Our neighbors had invited us' in outline and 'continuation-outline' in outline
    page = student.get(lesson)
    rendered = page.get_data(as_text=True)
    for expected in ('answer_0_p1','answer_0_p2','We heard a knock at the door.','The following morning, we returned'):
        assert expected in rendered
    form = dict(ticket=input_value(page,'ticket'),draft_revision='',answer_0_p1='It was our neighbor.',answer_0_p2='')
    assert post(student,lesson+'/submit',**form).status_code==400
    assert post(student,lesson+'/draft',**form).status_code==302
    resumed = student.get(lesson)
    assert 'It was our neighbor.' in resumed.get_data(as_text=True)
    submitted = post(student,lesson+'/submit',**dict(form,ticket=input_value(resumed,'ticket'),
                     draft_revision=input_value(resumed,'draft_revision'),answer_0_p2='Everyone welcomed us.'))
    assert submitted.status_code==302
    assert 'AI 写作评阅尚未启用' in student.get(submitted.location).get_data(as_text=True)
    assess_url = submitted.location+'/writing-assessment'
    assert post(student,assess_url,consent='yes').status_code==400
    app.config.update(WRITING_AI_URL='https://assessment.test/v1/chat/completions',WRITING_AI_KEY='dummy',WRITING_AI_MODEL='test')
    assert post(student,assess_url).status_code==400
    attempt_id = int(submitted.location.rsplit('/',1)[1])
    with app.app_context():
        db.session.add(WritingAssessment(attempt_id=attempt_id))
        db.session.commit()
    assert post(student,assess_url,consent='yes').status_code==409
    with app.app_context():
        db.session.delete(db.session.get(WritingAssessment,attempt_id))
        db.session.commit()
    called = []
    def fake(settings,tasks):
        called.extend(tasks)
        assert len(tasks)==1 and tasks[0]['maximum']==25
        assert tasks[0]['answer'].startswith('We heard a knock at the door. It was our neighbor.')
        assert '\n\nThe following morning, we returned to the village. Everyone welcomed us.' in tasks[0]['answer']
        return [dict(number=11,label='读后续写',score=19,maximum=25,strengths=['首尾呼应'],suggestions=['补足过渡'])]
    monkeypatch.setattr('deyan.library.assess',fake)
    for _ in range(2):
        assert post(student,assess_url,consent='yes').status_code==302
    assert len(called)==1
    result = student.get(submitted.location).get_data(as_text=True)
    assert '19 / 25 分' in result and '补足过渡' in result
    with app.app_context():
        assert db.session.scalar(db.select(CourseAttempt.score)) is None
        assert db.session.scalar(db.select(db.func.count(WritingAssessment.attempt_id)))==1


def test_exam_import_invalid_structure_and_discard(members):
    app, _, _, studio = members
    start = '/admin/banks/import-exam'
    invalid = post(studio, start, category='mock', paper=(io.BytesIO(exam_docx(bad_count=True)), '格式错误.docx'))
    assert invalid.status_code == 400 and '题量与原卷标题不符' in invalid.get_data(as_text=True)
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(Course.id))) == 0
    imported = post(studio, start, category='mock', paper=(io.BytesIO(exam_docx()), '模拟卷.docx'))
    assert imported.status_code == 302
    assert post(studio, imported.location + '/discard').status_code == 302
    assert studio.get(imported.location).status_code == 404
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(Course.id))) == 0
        assert db.session.scalar(db.select(db.func.count(BankFile.id))) == 0


def test_exam_copyright_candidates_and_restrictions(members):
    app, _, _, studio = members
    assert scan_docx(exam_docx(notice='https://creativecommons.org.example.test/licenses/by/4.0/'))['state']=='unverified'
    signal = scan_docx(exam_docx(notice='https://creativecommons.org/licenses/by/4.0/'))
    assert signal['state']=='candidate' and signal['licenses']==['CC BY 4.0']
    assert scan_docx(exam_docx(notice='https://creativecommons.org/licenses/by-nd/4.0/'))['state']=='restricted'
    signed = post(studio,'/admin/banks/import-exam',category='exam',
                  paper=(io.BytesIO(exam_docx(notice='仅供个人学习，禁止转载。')),'restricted.docx'))
    assert signed.status_code==302
    preview = signed.location
    page = studio.get(preview).get_data(as_text=True)
    assert '检出使用限制' in page and re.search(r'<button[^>]+name="publish_target"[^>]+disabled',page)
    denied = post(studio,preview+'/publish',rights='open',source='UI 绕过测试',confirm='yes',
                  rights_reviewed='yes',rights_evidence='隔离测试授权凭证 ABC123')
    assert denied.status_code==400 and '当前文件不能发布' in denied.get_data(as_text=True)
    manual = paper(studio,'/admin/banks',rights='open',source='隔离环境测试',confirm='yes',
                   paper=(io.BytesIO('未经许可不得转载。'.encode()),'restricted.txt'))
    assert manual.status_code==400 and '当前文件不能发布' in manual.get_data(as_text=True)
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(CourseEdition.id)))==0


def test_course_notes_are_private_versioned_and_independent(members):
    app, owner, student, studio = members
    details = paper(owner,visibility='public',rights='licensed',source='已授权资料',confirm='yes').location
    course_id = int(details.rsplit('/',1)[1])
    lesson = f'/learn/courses/{course_id}'
    url = lesson+'/note'
    assert student.post(url,data={'body':'笔记'}).status_code==400
    saved = student.post(url,headers={'Accept':'application/json'},
                         data={'csrf_token':'test-token','body':'题目定位依据','revision':''})
    assert saved.status_code==200 and saved.json['revision']
    assert '题目定位依据' in student.get(lesson).get_data(as_text=True)
    assert '题目定位依据' not in owner.get(lesson).get_data(as_text=True)
    assert post(student,url,revision='',body='旧页面修改').status_code==409
    page = student.get(lesson)
    result = post(student,lesson+'/submit',ticket=input_value(page,'ticket'),draft_revision='',
                  answer_0='0',answer_1='1',answer_2='2',share='yes')
    assert result.status_code==302
    assert '题目定位依据' not in student.get(result.location).get_data(as_text=True)
    assert '题目定位依据' in student.get(lesson).get_data(as_text=True)
    assert post(student,url,revision=saved.json['revision'],body='').status_code==302
    with app.app_context():
        assert db.session.scalar(db.select(ExerciseNote.body))==''


def test_course_note_rich_text_and_legacy_plain_text(members):
    app, owner, student, _ = members
    detail = paper(owner,visibility='public',rights='licensed',source='已授权资料',confirm='yes').location
    lesson = '/learn/courses/'+detail.rsplit('/',1)[1]
    url = lesson+'/note'
    html = dict(headers={'Accept':'application/json'})
    old = student.post(url,**html,data=dict(csrf_token='test-token',revision='',body='旧笔记 <b>纯文字</b>\n第二行'))
    assert old.status_code==200
    rendered = student.get(lesson).get_data(as_text=True)
    assert '旧笔记 &lt;b&gt;纯文字&lt;/b&gt;\n第二行' in rendered
    saved = student.post(url,**html,data=dict(csrf_token='test-token',revision=old.json['revision'],body_format='html',
                         body='<strong title="remove-me">关键词</strong><ul><li><em>第一个思路</em></li></ul>'
                              '<img alt="remove-image"><u>下划线</u>'
                              '<font face="Arial" size="4" color="#155ab6">格式化</font>'
                              '<span style="font-size:700px;color:rgb(2, 3, 4);position:absolute">限制样式</span>'))
    assert saved.status_code==200
    with app.app_context():
        body = db.session.scalar(db.select(ExerciseNote.body))
        assert '<strong>关键词</strong><ul><li><em>第一个思路</em></li></ul><u>下划线</u>' in body
        assert 'remove-me' not in body and 'remove-image' not in body
        assert 'font-family:&#x27;Arial&#x27;;font-size:18px;color:#155ab6' in body
        assert 'color:#020304' in body and 'position' not in body and '700px' not in body
    rendered = student.get(lesson).get_data(as_text=True)
    assert '<strong>关键词</strong>' in rendered and '<li><em>第一个思路</em></li>' in rendered
    assert 'font-family:&#x27;Arial&#x27;;font-size:18px;color:#155ab6' in rendered
    assert '第一个思路' not in owner.get(lesson).get_data(as_text=True)
    assert post(student,url,revision=saved.json['revision'],body_format='html',body='<b>'+ 'a'*12001+'</b>').status_code==400
    assert post(student,url,revision=saved.json['revision'],body_format='html',body='<div><br></div>').status_code==302
    with app.app_context():
        assert db.session.scalar(db.select(ExerciseNote.body))==''


def test_learning_hub_activity_filters_and_private_notebook(members):
    _, owner, other, _ = members
    submitted = paper(owner, title='已交卷动态测试').location
    unfinished = paper(owner, title='未完成动态测试').location
    first, second = ('/learn/courses/'+url.rsplit('/',1)[1] for url in (submitted, unfinished))
    assert post(owner, first+'/submit', ticket=input_value(owner.get(first),'ticket'),
                draft_revision='', answer_0='0', answer_1='1', answer_2='2').status_code == 302
    assert post(owner, second+'/draft', ticket=input_value(owner.get(second),'ticket'),
                draft_revision='', answer_0='0').status_code == 302
    assert post(owner, first+'/note', revision='', body_format='html', body='<b>总复盘标记</b>').status_code == 302
    assert post(owner, first+'/notes/1', revision='', body='单题复盘标记').status_code == 302

    for path in ('/learn/', '/learn/mine'):
        html = owner.get(path).get_data(as_text=True)
        assert '<h1>得 · 成长</h1>' in html
        assert all(label in html for label in ('得 · 词汇','得 · 应试', '得 · 复盘', '已交卷动态测试', '未完成动态测试'))
    for kind, visible, hidden in (('draft', '未完成动态测试', '已交卷动态测试'),
                                   ('attempt', '已交卷动态测试', '未完成动态测试')):
        html = owner.get('/learn/?activity='+kind).get_data(as_text=True)
        feed = re.search(r'<section class="learning-activity.*?</section>', html, re.S)[0]
        assert visible in feed and hidden not in feed
    assert '未完成动态测试' not in other.get('/learn/').get_data(as_text=True)
    html = owner.get('/learn/notes').get_data(as_text=True)
    assert '<b>总复盘标记</b>' in html and '单题复盘标记' in html and '已交卷动态测试' in html
    html = other.get('/learn/notes').get_data(as_text=True)
    assert '总复盘标记' not in html and '单题复盘标记' not in html


def test_learning_radar_aggregates_local_dates_and_batches_records(members):
    app, owner, other, _ = members
    detail = paper(owner, title='学习雷达试卷').location
    unfinished = paper(owner, title='学习雷达草稿').location
    course_id, draft_id = (int(path.rsplit('/',1)[1]) for path in (detail, unfinished))
    with owner.session_transaction() as session:
        owner_id = session['learner_id']
    now = datetime(2026,11,28,16,5)  # Already November 29 in Beijing.
    with app.app_context():
        edition = db.session.get(Course,course_id).published_id
        draft_edition = db.session.get(Course,draft_id).published_id
        offsets = [0,1,2,3,7,16,29,30,31,45,48,50,59,65,364,365,370]
        db.session.add_all([CourseAttempt(learner_id=owner_id,edition_id=edition,nonce=f'radar-{ago}',answers=[],
                                          created_at=now-timedelta(days=ago,minutes=2)) for ago in offsets])
        db.session.add(CourseDraft(learner_id=owner_id,course_id=draft_id,edition_id=draft_edition,
                                   revision='radar-draft',answers=[],updated_at=now-timedelta(days=4)))
        db.session.commit()
        stats = learning_overview(owner_id,now)
        assert (stats['total'],stats['submitted'],stats['drafts']) == (18,17,1)
        assert (stats['recent_days'],stats['previous_days'],stats['recent_attempts'],stats['previous_attempts']) == (8,6,7,6)
        assert stats['calendar_total']==16 and stats['latest']=='2026/11/29 00:03' and stats['since']==2
        cells = [day for week in stats['weeks'] for day in week if day]
        assert len(cells)==365
        assert cells[-1]['kind']=='attempt' and cells[-1]['today'] and '2026/11/29' in cells[-1]['title']
        assert cells[-5]['kind']=='draft'

    keys = []
    for index, expected in enumerate((6,10,2),1):
        page = owner.get(f'/learn/activity?activity_page={index}')
        html = page.get_data(as_text=True)
        assert page.status_code==200 and page.headers['Cache-Control']=='no-store'
        batch = re.findall(r'data-event-key="([^"]+)"',html)
        assert len(batch)==expected
        assert ('data-activity-more' in html)==(index<3)
        keys.extend(batch)
    assert len(set(keys))==18
    assert not re.search(r'data-event-key=',other.get('/learn/activity').get_data(as_text=True))
    assert app.test_client().get('/learn/activity').status_code==302


def test_exam_import_ajax_and_legacy_layout_refresh(members):
    app, _, student, studio = members
    endpoint = '/admin/banks/import-exam'
    ajax = {'Accept':'application/json'}
    invalid = studio.post(endpoint,headers=ajax,data={'csrf_token':'test-token','category':'exam',
                          'paper':(io.BytesIO(exam_docx(bad_count=True)),'nonstandard.docx')})
    assert invalid.status_code==400 and '题量与原卷标题不符' in invalid.json['error']
    uploaded = studio.post(endpoint,headers=ajax,data={'csrf_token':'test-token','category':'exam',
                          'paper':(io.BytesIO(exam_docx()),'sample.docx')})
    assert uploaded.status_code==201 and uploaded.json['preview'].startswith(endpoint+'/')
    assert post(studio,uploaded.json['preview']+'/publish',rights='open',source='隔离测试',confirm='yes',key_7='G',
                rights_reviewed='yes',rights_evidence='隔离测试授权凭证 ABC123').status_code==302
    with app.app_context():
        editions = db.session.scalars(db.select(CourseEdition).order_by(CourseEdition.id)).all()
        ids = [record.id for record in editions]
        gap_course_id = editions[3].course_id
        for record in editions:
            old = {k:v for k,v in record.content.items() if k not in ('exam_layout_version','exam_source_id')}
            old['questions'] = [{k:v for k,v in q.items() if k not in ('outline','word_stem','word_options')} for q in old['questions']]
            old['exam_material'] = [{**g,'blocks':[{k:v for k,v in row.items() if k in ('text','figure')}
                                                  for row in g['blocks']]} for g in old['exam_material']]
            record.content = record.course.draft = old
        db.session.commit()
    lesson = f'/learn/courses/{gap_course_id}'
    page = student.get(lesson)
    assert post(student,lesson+'/draft',ticket=input_value(page,'ticket'),draft_revision='',answer_0='6').status_code==302
    cli = app.test_cli_runner()
    assert 'Layout changes ready: 8' in cli.invoke(args=['refresh-exam-layouts']).output
    mismatch = cli.invoke(args=['refresh-exam-layouts','--apply','--expect','9'])
    assert mismatch.exit_code==1
    applied = cli.invoke(args=['refresh-exam-layouts','--apply','--expect','8'])
    assert applied.exit_code==0, applied.output
    assert 'Layout changes ready: 0' in cli.invoke(args=['refresh-exam-layouts']).output
    updated = student.get(lesson).get_data(as_text=True)
    assert 'data-exam-blank="7"' in updated and 'value="G"' in updated
    with app.app_context():
        editions = db.session.scalars(db.select(CourseEdition).order_by(CourseEdition.id)).all()
        assert [record.id for record in editions]==ids and editions[3].content['questions'][0]['answer']==6

def test_admin_catalog_matches_learner_stage_section_and_status(members):
    app, _, student, studio = members
    origin = '/admin/banks'
    scope = '?stage=senior&section=papers'
    form = dict(track='高中英语', category='mock', rights='original', source='测试原创', rights_reviewed='yes',
                rights_evidence='隔离测试授权凭证 DOC-123', confirm='yes', title='独立的高中模拟卷')
    def document():
        return dict(paper=(io.BytesIO(b'Read this test paper.'), 'test-paper.txt'))
    assert post(studio, origin + '/upload' + scope, **form).status_code == 400
    assert post(studio, origin + '/upload' + scope, **form, **document(), choice_key='A').status_code == 400
    assert post(studio, origin + '/upload' + scope, **dict(form, track='初中英语'), **document()).status_code == 400
    assert 'name="material"' not in studio.get(origin + '/upload' + scope).get_data(as_text=True)
    uploaded = post(studio, origin + '/upload' + scope, **form, **document())
    assert uploaded.location == origin + scope
    special = dict(form, category='special', track='初中英语', kind='阅读', title='独立的初中专项')
    assert post(studio, origin + '/upload?stage=junior&section=specials', **special, **document()).status_code == 302
    home = studio.get('/admin/').get_data(as_text=True)
    for stage in ('senior','junior'):
        for section in ('papers','specials'):
            assert f'/admin/banks?stage={stage}&amp;section={section}' in home
    senior_papers = studio.get(origin + scope).get_data(as_text=True)
    assert '独立的高中模拟卷' in senior_papers and '独立的初中专项' not in senior_papers
    assert '/learn/banks/papers?stage=senior' in senior_papers
    assert '/admin/banks/import-exam' in senior_papers
    assert '/admin/banks/import-exam?stage=junior' in studio.get(origin + '?stage=junior&section=papers').get_data(as_text=True)
    assert '独立的高中模拟卷' not in studio.get(origin + '?stage=senior&section=specials').get_data(as_text=True)
    assert '独立的初中专项' in studio.get(origin + '?stage=junior&section=specials').get_data(as_text=True)
    with app.app_context():
        entry_id = db.session.scalar(db.select(BankEntry.course_id).where(BankEntry.category=='mock'))
    action = origin + f'/{entry_id}/availability'
    result = post(studio, action, action='withdraw', version=1, state='published', type='mock')
    assert result.location == origin + scope + '&state=published&type=mock'
    assert '独立的高中模拟卷' not in studio.get(origin + scope).get_data(as_text=True)
    assert '独立的高中模拟卷' not in student.get('/learn/banks/papers?stage=senior').get_data(as_text=True)
    assert '独立的高中模拟卷' in studio.get(origin + scope + '&state=withdrawn').get_data(as_text=True)
    assert post(studio, action, action='restore', version=2, state='withdrawn').status_code == 302
    assert '独立的高中模拟卷' in student.get('/learn/banks/papers?stage=senior').get_data(as_text=True)


def test_admin_vocabulary_import_by_stage(members):
    app, _, student, studio = members
    proof = dict(rights='original',source='隔离测试自编词表',confirm='yes',rights_reviewed='yes',
                 rights_evidence='隔离测试授权凭证 VOC-123')
    base = '/admin/banks/import-vocabulary'
    assert '导入词汇' in studio.get('/admin/banks?stage=junior&section=specials').get_data(as_text=True)
    assert post(studio,base+'?stage=junior',paper=(io.BytesIO(b'not an entry'),'malformed.txt')).status_code == 400
    restricted = post(studio,base+'?stage=junior',paper=(io.BytesIO('Copyright 2025. All rights reserved.\na — 一个'.encode()),'restricted.txt'))
    assert restricted.status_code == 302
    assert '检出使用限制' in studio.get(restricted.location).get_data(as_text=True)
    assert post(studio,restricted.location+'/publish',**proof).status_code == 400
    words = ('abandon — 放弃\nAbandon — 抛弃\ncopyright — 版权\n' + '\n'.join(f'word{i}\t词义{i}' for i in range(79))).encode()
    draft = post(studio,base+'?stage=junior',paper=(io.BytesIO(words),'初中自测词汇.txt'))
    assert draft.status_code == 302
    preview = draft.location
    junior_id = int(preview.rsplit('/',1)[1])
    assert student.get(f'/learn/banks/items/{junior_id}').status_code == 404
    text = studio.get(preview).get_data(as_text=True)
    assert '81 个词条' in text and '2 个词汇包' in text and '抛弃' in text
    assert post(studio,preview+'/publish',**dict(proof,rights_evidence='')).status_code == 400
    assert post(studio,preview+'/publish',**proof).status_code == 302
    assert post(studio,base+'?stage=junior',paper=(io.BytesIO(words),'再次上传.txt')).status_code == 400
    table = ''.join('<w:tr>' + ''.join('<w:tc><w:p><w:r><w:t>'+escape(cell)+'</w:t></w:r></w:p></w:tc>'
                                      for cell in row) + '</w:tr>'
                    for row in [('序号','英文单词','音标','中文释义'),('1','adapt','/əˈdæpt/','适应')])
    word_file = io.BytesIO()
    with ZipFile(word_file,'w') as archive:
        archive.writestr('[Content_Types].xml','<Types/>')
        archive.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         '<w:body><w:p><w:r><w:t>高中英语词汇表</w:t></w:r></w:p><w:tbl>'+table+'</w:tbl></w:body></w:document>')
    word_file.seek(0)
    draft = post(studio,base+'?stage=senior',paper=(word_file,'高中测试词汇.docx'))
    assert draft.status_code == 302
    assert 'adapt' in studio.get(draft.location).get_data(as_text=True)
    assert post(studio,draft.location+'/publish',**proof).status_code == 302
    senior_id = int(draft.location.rsplit('/',1)[1])
    assert student.get('/learn/banks/specials?stage=junior&type=词汇').location == '/learn/banks/words?stage=junior'
    assert student.get('/learn/banks/specials?stage=senior&type=翻译').location == '/learn/banks/specials?stage=senior'
    junior = student.get('/learn/banks/words?stage=junior').get_data(as_text=True)
    senior = student.get('/learn/banks/words?stage=senior').get_data(as_text=True)
    assert '初中自测词汇 · 第 1 组' in junior and '初中自测词汇 · 第 2 组' in junior
    assert '高中测试词汇' not in junior and '高中测试词汇' in senior and '初中自测词汇' not in senior
    assert '高中测试词汇' not in student.get('/learn/banks/specials?stage=senior').get_data(as_text=True)
    detail = student.get(f'/learn/banks/items/{senior_id}').get_data(as_text=True)
    assert all(value in detail for value in ('词汇表','开始自测','adapt','适应'))
    lesson = f'/learn/courses/{senior_id}'
    page = student.get(lesson)
    text = page.get_data(as_text=True)
    assert '写出 adapt 的释义。' in text and '适应' not in text and '/files/paper' not in text
    assert post(student,lesson+'/submit',ticket=input_value(page,'ticket'),draft_revision='',answer_0='适应').status_code == 302
    with app.app_context():
        assert db.session.scalar(db.select(CourseAttempt.score)) == 1


def test_catalog_counts_learners_once_per_course(members):
    _, owner, student, _ = members
    license_info = dict(visibility='public', rights='licensed', source='校方授权', confirm='yes')
    detail = paper(owner, title='人数测试卷', **license_info).location
    paper(owner, title='另一份试卷', **license_info)
    lesson = '/learn/courses/' + detail.rsplit('/', 1)[1]
    catalog = '/learn/banks/papers?stage=senior&q='

    def count(title):
        html = owner.get(catalog + title).get_data(as_text=True)
        return int(re.search(r'class="pack-learners">(\d+) 人在学', html)[1])

    assert count('人数测试卷') == 0
    for member in (owner, student):
        ticket = input_value(member.get(lesson), 'ticket')
        assert post(member, lesson + '/draft', ticket=ticket, draft_revision='', answer_0='0').status_code == 302
    assert count('人数测试卷') == 2
    for _ in range(2):
        page = owner.get(lesson)
        assert post(owner, lesson + '/submit', ticket=input_value(page, 'ticket'),
                    draft_revision=input_value(page, 'draft_revision'), answer_0='0', answer_1='1', answer_2='2').status_code == 302
    page = owner.get(lesson)
    assert post(owner, lesson + '/draft', ticket=input_value(page, 'ticket'), draft_revision='', answer_0='1').status_code == 302
    assert count('人数测试卷') == 2
    assert count('另一份试卷') == 0


def test_course_detail_reviews_and_visibility(members):
    _, owner, student, _ = members
    rights = dict(visibility='public', rights='licensed', source='校方授权', confirm='yes')
    detail = paper(owner, title='校园周刊', **rights).location
    related_id = paper(owner, title='相关试卷', **rights).location.rsplit('/',1)[1]
    lesson = f'/learn/courses/{related_id}'
    assert post(student,lesson+'/draft',ticket=input_value(student.get(lesson),'ticket'),draft_revision='',answer_0='0').status_code==302
    paper(owner, title='其他卷型', category='mock', **rights)
    paper(owner, title='其他学段', track='初中英语', **rights)
    paper(owner, title='私藏试卷')
    page = student.get(detail).get_data(as_text=True)
    assert '题目大纲' in page and '#question-2' in page and '相关试卷' in page and '私藏试卷' not in page
    assert '来源与使用权限' not in page
    assert '<h2 id="pack-reviews-title">评论区</h2>' in page
    assert 'aria-label="评论分类"' in page and '全部 <span>0</span>' in page
    assert '其他卷型' not in page and '其他学段' not in page
    for client, stars in [(owner,5), (student,4)]:
        assert post(client, detail+'/review', stars=stars, difficulty='难度适中', text='适合周末练习').status_code == 302
    assert post(student, detail+'/review', stars=1, text='不应替换原评论').status_code == 409
    page = student.get(detail).get_data(as_text=True)
    assert '★</span> 4.5' in page and '2 条评论' in page and '难度适中 <span>2</span>' in page
    assert '不应替换原评论' not in page and '修改我的评论' not in page and 'data-remove-review' in page
    qr = student.get(detail+'/share-qr.svg')
    assert qr.status_code == 200 and qr.mimetype == 'image/svg+xml'
    assert b'<svg' in qr.data and b'<path' in qr.data
    assert student.get(detail+'/share-qr.svg?download=1').headers['Content-Disposition'].startswith('attachment')
    assert post(student, detail+'/review', stars=6, text='无效分值').status_code == 400
    assert set_visibility(owner, detail, 'private').status_code == 302
    assert '评论区' not in owner.get(detail).get_data(as_text=True)
    assert 'data-pack-share' not in owner.get(detail).get_data(as_text=True)
    assert owner.get(detail+'/share-qr.svg').status_code == 404
    assert student.get(detail+'/share-qr.svg').status_code == 404
    assert post(student, detail+'/review', stars=3,text='私有').status_code == 404


def test_review_tags_match_topic_and_keep_legacy_filters(members):
    app, owner, learner, _ = members
    assert app.test_cli_runner().invoke(args=['init-banks']).exit_code == 0
    with app.app_context():
        ids = dict(db.session.execute(db.select(Course.seed_key, Course.id).where(
            Course.seed_key.in_(('senior-quiet-hour', 'senior-repair-invite', 'senior-missing-label')))).all())
    detail = f"/learn/banks/items/{ids['senior-quiet-hour']}"
    form = owner.get(detail).get_data(as_text=True)
    assert all(f'value="{tag}"' in form for tag in ('定位原文','推断题','解析清晰','题量适中'))
    assert 'value="范文有用"' not in form and 'value="语速适中"' not in form
    assert re.findall(r'aria-label="评论分类">(.*?)</nav>', form, re.S)[0].count('<a ') == 1
    for key, present, absent in [('senior-repair-invite','格式清楚','情节衔接'),
                                 ('senior-missing-label','情节衔接','格式清楚')]:
        form = owner.get(f'/learn/banks/items/{ids[key]}').get_data(as_text=True)
        assert f'value="{present}"' in form and 'value="范文有用"' in form and f'value="{absent}"' not in form
    for values in (dict(difficulty=['题目偏易','题目偏难']), dict(difficulty='未知难度'),
                   dict(tag=['解析清晰','定位原文','推断题']), dict(tag=['语速适中']), dict(tag=['适合入门'])):
        assert post(owner, detail+'/review', stars=5, text='不应保存。', **values).status_code == 400
    assert post(owner, detail+'/review', stars=4, difficulty='难度适中', tag=['定位原文','解析清晰'],
                text='阅读评论。').status_code == 302
    with learner.session_transaction() as session:
        learner_id = session['learner_id']
    with app.app_context():
        db.session.add(BankReview(course_id=ids['senior-quiet-hour'], learner_id=learner_id, stars=5,
                                  tag='难度适中|适合入门|跟读/模仿', text='旧版评论。'))
        db.session.commit()
    for tag, text in [('定位原文','阅读评论。'), ('跟读/模仿','旧版评论。')]:
        filtered = owner.get(detail, query_string={'tag':tag}).get_data(as_text=True)
        assert f'aria-current="true">{tag} <span>1</span>' in filtered and text in filtered
        assert '难度适中 <span>2</span>' in filtered and '推断题 <span>0</span>' not in filtered
    stale = owner.get(detail, query_string={'tag':'推断题'}).get_data(as_text=True)
    assert 'aria-current="true">全部 <span>2</span>' in stale and '不应保存。' not in stale


def test_comment_likes_tags_replies_and_visibility(members):
    app, owner, learner, _ = members
    cli = app.test_cli_runner()
    assert all(cli.invoke(args=['init-review-interactions']).exit_code == 0 for _ in range(2))
    detail = paper(owner, title='评论测试卷', visibility='public', rights='licensed', source='校方授权', confirm='yes').location
    assert post(owner, detail+'/review', stars=5, difficulty='难度适中', tag='解析清晰', text='可先读题干。').status_code == 302
    assert post(learner, detail+'/review', stars=3, tag=['题型覆盖全','时间分配'],
                text='时间有点紧。').status_code == 302
    filtered = owner.get(detail, query_string={'tag':'难度适中'}).get_data(as_text=True)
    assert '可先读题干。' in filtered and '时间有点紧。' not in filtered and '解析清晰 <span>1</span>' in filtered
    for tag in ('题型覆盖全', '时间分配'):
        filtered = owner.get(detail, query_string={'tag':tag}).get_data(as_text=True)
        assert f'aria-current="true">{tag} <span>1</span>' in filtered
        assert '时间有点紧。' in filtered and '可先读题干。' not in filtered
    with owner.session_transaction() as session:
        author = session['learner_id']
    review_url = f'{detail}/review/{author}'
    json_headers = {'Accept':'application/json'}

    def like(client, state):
        return client.post(review_url+'/like', data={'csrf_token':'test-token','liked':state}, headers=json_headers)

    assert like(learner, '1').json == {'liked':True,'count':1}
    assert like(learner, '1').json == {'liked':True,'count':1}
    assert like(owner, '1').json == {'liked':True,'count':2}
    assert like(learner, '0').json == {'liked':False,'count':1}
    assert 'aria-pressed="true"' in owner.get(detail).get_data(as_text=True)
    reply = post(learner, review_url+'/reply', text='这个方法适合找原文依据。')
    assert reply.status_code == 302 and f'thread={author}' in reply.location
    opened = owner.get(reply.location).get_data(as_text=True)
    assert '这个方法适合找原文依据。' in opened and '撤回回复' not in opened
    timestamps = re.findall(r'<time datetime="(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)\+08:00">\1 \2</time>', opened)
    assert len(timestamps) == 3
    reply_id = re.search(r'id="reply-record-(\d+)"', opened)[1]
    assert post(owner, f'{review_url}/reply/{reply_id}/remove').status_code == 404
    assert post(learner, f'{review_url}/reply/{reply_id}/remove').status_code == 302
    assert '这个方法适合找原文依据。' not in owner.get(reply.location).get_data(as_text=True)
    assert post(learner, review_url+'/reply', text='留下的回复随评论删除。').status_code == 302
    assert post(learner, review_url+'/remove').status_code == 404
    removed = post(owner, review_url+'/remove')
    assert removed.status_code == 302 and removed.location.endswith('#reviews')
    page = owner.get(removed.location).get_data(as_text=True)
    assert '可先读题干。' not in page and '时间有点紧。' in page and '留下的回复随评论删除。' not in page
    assert like(learner, '1').status_code == 404
    assert post(owner, detail+'/review', stars=4, text='删除后可以重新评论。').status_code == 302
    assert like(learner, '1').json == {'liked':True,'count':1}
    assert '留下的回复随评论删除。' not in owner.get(reply.location).get_data(as_text=True)
    assert set_visibility(owner, detail, 'private').status_code == 302
    assert like(learner, '1').status_code == 404
    assert post(learner, review_url+'/reply', text='不可见').status_code == 404


def test_related_writing_subtypes(members):
    app, _, learner, _ = members
    assert app.test_cli_runner().invoke(args=['init-banks']).exit_code == 0
    with app.app_context():
        course_id = db.session.scalar(db.select(Course.id).where(Course.seed_key=='senior-repair-invite'))
        learner_id = db.session.scalar(db.select(Learner.id).order_by(Learner.id))
        editions = db.session.scalars(db.select(CourseEdition).join(Course, Course.published_id == CourseEdition.id)).all()
        for e in editions:
            if e.course_id != course_id and e.content['kind']=='写作':
                db.session.add(CourseAttempt(learner_id=learner_id,edition_id=e.id,answers=['draft'],nonce=f'related-{e.id}'))
        db.session.commit()
    html = learner.get(f'/learn/banks/items/{course_id}').get_data(as_text=True)
    related = html.split('id="related"', 1)[1].split('</section>', 1)[0]
    assert '给校园阅读角提建议' in related
    assert 'related-topic' not in related and '高中英语 ·' not in related
    assert '展品上少了一张标签' not in related and '走到人群前面' not in related


def test_related_exams_top_ten_by_recent_practice(members):
    app, learner, _, _ = members
    with app.app_context():
        learners = db.session.scalars(db.select(Learner.id).order_by(Learner.id)).all()
        now = utcnow()

        def exam(title, category='exam', visibility='public'):
            content = dict(empty_course(),title=title,track='高中英语',kind='综合卷',bank_format=True,
                           graded_count=0,questions=[dict(type='written',stem='全卷答题')])
            course = Course(draft=content,latest_number=0)
            db.session.add(BankEntry(course=course,category=category,visibility=visibility,rights='original',source='测试'))
            return publish(course)

        def attempt(e, user, at, suffix):
            db.session.add(CourseAttempt(learner_id=user,edition_id=e.id,answers=[0],created_at=at,nonce=f'{e.id}-{suffix}'))

        current = exam('当前卷')
        top = exam('热度第一卷')
        for user in learners:
            attempt(top,user,now,user)
        for i in range(12):
            e = exam(f'近月卷 {i:02}')
            attempt(e,learners[0],now,'a')
            attempt(e,learners[0],now,'b')
        attempt(exam('上月卷'),learners[0],now-timedelta(days=31),'a')
        attempt(exam('私有卷',visibility='private'),learners[0],now,'a')
        attempt(exam('其他类型卷',category='mock'),learners[0],now,'a')
        exam('没有练习卷')
        url = f'/learn/banks/items/{current.course_id}'
        db.session.commit()
    html = learner.get(url+'?related_page=2').get_data(as_text=True)
    related = html.split('id="related"',1)[1].split('</section>',1)[0]
    assert related.count('class="related-card"')==10 and '相关课程分页' not in related
    assert related.index('热度第一卷') < related.index('近月卷 11') < related.index('近月卷 03')
    assert all(name not in related for name in ('当前卷','近月卷 02','上月卷','私有卷','其他类型卷','没有练习卷'))


def test_related_uses_same_topic_unrated_items_to_complete_first_row(members):
    app, learner, _, _ = members
    with app.app_context():
        user = db.session.scalar(db.select(Learner.id))
        def add(title,topic='阅读理解',visibility='public'):
            content = dict(empty_course(), title=f'{topic} · {title}' if topic=='阅读表达' else title,
                           track='高中英语',kind='阅读',bank_format=True,graded_count=0,questions=[dict(type='written',stem='Question')])
            course = Course(draft=content,latest_number=0)
            db.session.add(BankEntry(course=course,category='special',visibility=visibility,rights='original',source='fixture'))
            return publish(course)
        active=add('当前专栏')
        popular=add('同题型最近最热')
        for i in range(3):
            add(f'同题型刚上架 {i}')
        response=add('不能混入的题型',topic='阅读表达')
        add('不能显示的私人题',visibility='private')
        for e in (response,popular):
            db.session.add(CourseAttempt(learner_id=user,edition_id=e.id,answers=['test'],nonce=f'first-row-{e.id}'))
        db.session.commit()
        detail_id=active.course_id
    response=learner.get(f'/learn/banks/items/{detail_id}')
    related=response.get_data(as_text=True).split('id="related"',1)[1].split('</section>',1)[0]
    assert related.count('class="related-card"')==4
    assert related.index('同题型最近最热')<related.index('同题型刚上架')
    assert '不能混入的题型' not in related and '不能显示的私人题' not in related


def test_campus_cover_prefers_matching_topic_and_does_not_repeat_in_a_row(members):
    from types import SimpleNamespace
    from deyan.topic_covers import cover_asset, CAMPUS_COLLECTION

    app, *_ = members
    urls = [f'https://example.test/campus-reading-{i}.webp' for i in range(5)]
    with app.app_context():
        db.session.add_all([TopicCover(key=f'campus-v2-reading-{i:02}',object_key=url.split('/')[-1],url=url)
                            for i,url in enumerate(urls)])
        db.session.add(TopicCover(key='campus-v2-response-01',object_key='else.webp',url='https://example.test/else.webp'))
        db.session.commit()
    assert sum(map(len,CAMPUS_COLLECTION.values()))==100
    items = [SimpleNamespace(course_id=i,content=dict(empty_course(),kind='阅读')) for i in range(6)]
    with app.test_request_context('/learn/banks/specials'):
        first = [cover_asset(e)[1] for e in items]
        assert set(first[:5])==set(urls) and first[5]=='https://example.test/else.webp'
        assert cover_asset(items[0])[1]==first[0]


def test_cover_identity_uses_year_and_distinct_paper_labels():
    first = paper_cover_identity('2025年高考英语试卷（新课标Ⅰ卷）','exam')
    second = paper_cover_identity('2025年高考英语试卷（新课标Ⅱ卷）','exam')
    assert first[:2]==('2025','新课标Ⅰ卷') and second[:2]==('2025','新课标Ⅱ卷') and first[2]!=second[2]
    assert paper_cover_identity('2024年英语试卷（全国甲卷）','exam')[:2]==('2024','全国甲卷')
    assert paper_cover_identity('2022年英语试卷（上海）（秋考）','exam')[:2]==('2022','上海 · 秋考')
    assert paper_cover_identity('2025高考北京卷英语（原卷版）','exam')[:2]==('2025','北京卷')
    assert paper_cover_identity('英语阶段测试','mock')[:2]==('','英语阶段测试')


def test_catalog_sorting_filters_before_pagination(members):
    app, owner, student, _ = members
    catalog = '/learn/banks/papers?stage=senior&scope=members&type=exam&q=周练'
    titles = [f'周练 {i:02d}' for i in range(16)]
    license_info = dict(visibility='public', rights='licensed', source='校方授权', confirm='yes')
    for title in titles:
        assert paper(owner, title=title, **license_info).status_code == 302
    assert paper(owner, title='周练自用').status_code == 302
    assert paper(owner, title='月考', **license_info).status_code == 302
    with app.app_context():
        editions = db.session.scalars(db.select(CourseEdition).order_by(CourseEdition.id)).all()
        first = editions[0].course_id
        editions[1].published_at = datetime(2100, 1, 1)
        db.session.commit()
    lesson = f'/learn/courses/{first}'
    assert post(student, lesson + '/draft', ticket=input_value(student.get(lesson), 'ticket'),
                draft_revision='', answer_0='0').status_code == 302

    def list_titles(params):
        page = student.get(catalog + params)
        assert page.status_code == 200
        return re.findall(r'<h3 id="pack-title-\d+">([^<]+)</h3>', page.get_data(as_text=True))

    assert list_titles('') == titles[:0:-1]
    popular = list_titles('&sort=popular')
    assert popular[:2] == titles[:2]
    assert sorted(popular + list_titles('&sort=popular&page=2')) == titles
    latest = list_titles('&sort=latest')
    assert latest[0] == titles[1]
    assert sorted(latest + list_titles('&sort=latest&page=2')) == titles


def test_private_to_public_attempts_comments_and_withdrawal(members):
    app, owner, teacher, studio = members
    created = paper(owner, item_row=['1', '2'], item_1_type='blank', item_1_stem='Past tense of repair?',
                    item_1_key='repaired', item_2_type='written', item_2_stem='Write one sentence.')
    assert created.status_code == 302
    detail = created.location
    course_id = detail.split('/')[-1]
    lesson = '/learn/courses/' + course_id
    file = detail + '/files/paper'
    browse = '/learn/banks/papers?stage=senior'
    assert owner.get(file).data == b'Private source material'
    assert owner.get(file + '?view=1').headers['Content-Disposition'].startswith('inline')
    assert '校内练习卷' in owner.get(browse + '&scope=mine').get_data(as_text=True)
    assert '校内练习卷' not in owner.get(browse).get_data(as_text=True)
    assert '大家的作答情况' not in owner.get(detail).get_data(as_text=True)
    assert app.test_client().get(detail).location.endswith('/login')
    for url in (detail, file, lesson, lesson + '/teaching'):
        assert teacher.get(url).status_code == 404
    for url in ('/admin/banks/' + course_id, '/admin/banks/' + course_id + '/files/paper',
                '/admin/courses/' + course_id + '/preview'):
        assert studio.get(url).status_code == 404
    assert post(teacher, detail + '/comments', text='暂存').status_code == 404
    answers = dict(answer_0='0', answer_1='0', answer_2='3', answer_3=' REPAIRED ', answer_4='My own text.')
    private_record = post(owner, lesson + '/submit', ticket=input_value(owner.get(lesson), 'ticket'),
                          share='yes', **answers)
    assert private_record.status_code == 302
    assert set_visibility(owner, detail, 'public', rights='personal', confirm='yes').status_code == 400
    license_info = dict(rights='licensed', source='命题人已许可得言内公开分享', confirm='yes')
    assert set_visibility(owner, detail, 'public', **license_info).status_code == 302
    public_page = teacher.get(detail).get_data(as_text=True)
    assert '大家的作答情况' not in public_page and '已分享的答卷' not in public_page
    assert teacher.get(file).data == b'Private source material'
    assert '校内练习卷' in teacher.get(browse + '&scope=members&type=exam').get_data(as_text=True)
    assert '校内练习卷' not in teacher.get(browse + '&scope=platform').get_data(as_text=True)
    assert 'Past tense of repair?' in teacher.get(lesson + '/teaching').get_data(as_text=True)
    assert post(teacher, detail + '/visibility', version='2', visibility='private').status_code == 403
    ticket = input_value(teacher.get(lesson), 'ticket')
    result = post(teacher, lesson + '/submit', ticket=ticket, **answers)
    assert result.status_code == 302
    assert post(teacher, lesson + '/submit', ticket=ticket, **answers).location == result.location
    assert '2 / 3' in teacher.get(result.location).get_data(as_text=True)
    attempt = result.location.split('/')[-1]
    shared = detail + '/answers/' + attempt
    switch = '/learn/banks/answers/' + attempt + '/sharing'
    summary = owner.get(detail).get_data(as_text=True)
    assert '大家的作答情况' not in summary and '已分享的答卷' not in summary
    assert '作答老师的答卷' not in summary
    assert owner.get(shared).status_code == 404
    assert post(owner, switch, shared='yes').status_code == 404
    assert post(teacher, switch, shared='yes').status_code == 302
    sheet = owner.get(shared).get_data(as_text=True)
    assert 'My own text.' in sheet and '作答老师' in sheet and 'teacher@bank.test' not in sheet
    assert post(teacher, detail + '/comments', text='我从上下文判断时态。').status_code == 302
    discussion = owner.get(detail).get_data(as_text=True)
    assert '我从上下文判断时态。' not in discussion and '作答老师的答卷' in discussion
    assert post(owner, detail + '/comments/1/remove').status_code == 404
    assert post(teacher, detail + '/comments/1/remove').status_code == 302
    assert '我从上下文判断时态。' not in owner.get(detail).get_data(as_text=True)
    outstanding = input_value(teacher.get(lesson), 'ticket')
    assert set_visibility(owner, detail, 'private').status_code == 302
    for url in (shared, detail, file, lesson, lesson + '/teaching'):
        assert teacher.get(url).status_code == 404
    assert post(teacher, lesson + '/submit', ticket=outstanding, **answers).status_code == 404
    retained = teacher.get(result.location).get_data(as_text=True)
    assert 'My own text.' in retained and '校内练习卷' not in retained and 'Past tense' not in retained
    assert '已停止共享的题目' in teacher.get('/learn/records').get_data(as_text=True)
    assert set_visibility(owner, detail, 'public', **license_info).status_code == 302
    assert owner.get(shared).status_code == 404
    private_attempt = private_record.location.split('/')[-1]
    assert post(owner, '/learn/banks/answers/' + private_attempt + '/sharing', shared='yes').status_code == 404
    with app.app_context():
        assert db.session.query(CourseAttempt).count() == 2


def test_platform_rights_seed_filters_and_moderation(members):
    app, owner, teacher, studio = members
    cli = app.test_cli_runner()
    assert 'Imported 29' in cli.invoke(args=['init-banks']).output
    assert 'Imported 0' in cli.invoke(args=['init-banks']).output
    index = '/learn/banks/papers?stage=senior'
    assert '共 <strong>2</strong> 份试卷' in owner.get(index + '&scope=platform&type=mock').get_data(as_text=True)
    assert '共 <strong>0</strong> 份试卷' in owner.get(index + '&type=exam').get_data(as_text=True)
    assert 'data-catalog-tools hidden' in owner.get('/learn/banks/specials?stage=senior').get_data(as_text=True)
    for rights in ('original', 'licensed', 'personal'):
        assert paper(studio, '/admin/banks', rights=rights, source='待核实', confirm='yes').status_code == 400
    assert paper(studio, '/admin/banks', rights='open', source='明确许可', confirm='yes').status_code == 302
    assert '校内练习卷' in teacher.get(index + '&scope=platform&type=exam').get_data(as_text=True)
    assert '共 3 项' in studio.get('/admin/banks?stage=senior&section=papers').get_data(as_text=True)
    special = dict(category='special', track='初中英语', kind='听力', visibility='public', rights='original',
                   source='本人创作', confirm='yes', title='社团报名听力', rights_evidence='隔离测试原稿凭证 DOC-123',
                   rights_reviewed='yes',audio_evidence='隔离测试音频凭证 TEST-123',
                   audio=(io.BytesIO(b'ID3-local-test'), 'announcement.mp3'))
    assert owner.get('/learn/banks/upload?section=specials').status_code == 403
    assert post(owner, '/learn/banks/upload?section=specials', category='special').status_code == 403
    assert post(owner, '/learn/banks/upload?section=papers', category='special').status_code == 400
    assert '导入专项文档' in studio.get('/admin/banks/upload?section=specials').get_data(as_text=True)
    def original():
        return (io.BytesIO(b'An announcement.'), 'original.txt')
    detail = legacy_member_special(app, studio, owner, dict(special,paper=original()))
    course_id = detail.split('/')[-1]
    audio = detail + '/files/audio'
    assert teacher.get(audio).mimetype == 'audio/mpeg'
    assert teacher.get(audio).headers['Cache-Control'] == 'no-store'
    extra = {key: value for key, value in special.items() if key != 'audio'}
    for number in range(4):
        extra['title'] = f'分页练习 {number + 1}'
        assert post(studio, '/admin/banks/upload?section=specials', **extra, paper=original()).status_code == 302
    page = teacher.get('/learn/banks/specials?stage=junior')
    overview = page.get_data(as_text=True)
    assert 'catalog-topic-groups' in overview and 'aria-label="查看全部听力"' in overview
    assert 'data-catalog-tools hidden' in overview and '更多筛选' not in overview and 'data-next-page' not in overview
    listening = teacher.get('/learn/banks/specials?stage=junior&type=听力').get_data(as_text=True)
    assert listening.count('class="pack-card"') == 6 and 'catalog-topic-groups' not in listening
    assert 'data-catalog-tools hidden' not in listening and '更多筛选' in listening
    assert '共 <strong>6</strong> 个课程包' in listening
    assert 'data-next-page' in studio.get('/admin/banks?stage=junior&section=specials').get_data(as_text=True)
    assert '第 2 / 2 页' in teacher.get('/learn/banks/specials?stage=junior&page=2').get_data(as_text=True)
    guest = app.test_client()
    assert 'class="course-card"' not in guest.get('/learn/courses?q=社团报名听力').get_data(as_text=True)
    assert guest.get('/learn/banks/specials?stage=junior&type=听力').location.endswith('/login')
    with guest.session_transaction() as session:
        assert session['library_next'].startswith('/learn/banks/specials?stage=junior&type=')
    moderation = '/admin/banks/' + course_id + '/availability'
    assert post(studio, moderation, version=1, action='withdraw').status_code == 302
    assert teacher.get(detail).status_code == teacher.get(audio).status_code == 404
    assert owner.get(audio).data == b'ID3-local-test'
    assert '大家的作答情况' not in owner.get(detail).get_data(as_text=True)
    assert '社团报名听力' in owner.get('/learn/banks/specials?stage=junior&scope=mine').get_data(as_text=True)
    assert post(owner, detail + '/comments', text='暂停分享').status_code == 404
    assert 'class="course-card"' not in teacher.get('/learn/courses?q=社团报名听力').get_data(as_text=True)
    assert post(studio, moderation, version=1, action='restore').status_code == 409
    assert set_visibility(owner, detail, 'private').status_code == 302
    assert studio.get('/admin/banks/' + course_id).status_code == 404
    assert set_visibility(owner, detail, 'public', rights='original', source='本人创作', confirm='yes').status_code == 302
    assert teacher.get(audio).status_code == 404
    assert post(studio, moderation, version=4, action='restore').status_code == 302
    assert teacher.get(audio).data == b'ID3-local-test'
    assert '社团报名听力' in teacher.get('/learn/banks/specials?stage=junior&scope=members&type=听力').get_data(as_text=True)
    assert '社团报名听力' not in teacher.get('/learn/banks/specials?stage=senior').get_data(as_text=True)


def test_invalid_uploads_do_not_publish_and_free_answer_is_ungraded(members):
    app, owner, teacher, studio = members
    assert owner.post('/learn/banks/upload').status_code == 400
    assert paper(owner, visibility='public', rights='open', source='许可').status_code == 400
    assert paper(owner, paper=(io.BytesIO(b'wrong format'), 'document.pdf')).status_code == 400
    assert paper(owner, choice_key='A' * 161).status_code == 400
    too_large = paper(owner, paper=(io.BytesIO(b'x' * (8 * 1024 * 1024)), 'large.txt'))
    assert too_large.status_code == 413 and '整次上传' in too_large.get_data(as_text=True)
    with app.app_context():
        assert db.session.query(Course).count() == db.session.query(BankEntry).count() == 0
    created = paper(owner, choice_key='')
    assert created.status_code == 302
    lesson = '/learn/courses/' + created.location.split('/')[-1]
    result = post(owner, lesson + '/submit', ticket=input_value(owner.get(lesson), 'ticket'), answer_0='1. B')
    assert '作答已保存' in owner.get(result.location).get_data(as_text=True)
    with app.app_context():
        assert db.session.query(CourseAttempt).one().score is None


def test_stage_draft_resume_and_specific_corrections(members):
    app, learner, other, _ = members
    cli = app.test_cli_runner()
    assert cli.invoke(args=['init-study']).exit_code == 0
    assert cli.invoke(args=['init-banks']).exit_code == 0
    home = '/learn/'
    assert '你想练哪个学段的英语' in learner.get(home).get_data(as_text=True)
    assert post(learner, '/learn/stage', stage='unavailable').status_code == 400
    assert post(learner, '/learn/stage', stage='senior').location == home
    today = learner.get(home).get_data(as_text=True)
    assert '交换书架' in today and '订正上次错题' not in today
    entry = re.search('class="button study-primary radar-next-link" href="([^"]+)"', today)[1]
    course = entry.partition('?')[0]
    first = learner.get(entry)
    assert '返回得 · 成长' in first.get_data(as_text=True)
    ticket = input_value(first, 'ticket')
    assert post(learner, course+'/draft', ticket=ticket, draft_revision='').status_code == 400
    assert post(learner, course+'/draft', ticket=ticket, draft_revision='', answer_0='set').status_code == 302
    assert post(learner, course+'/draft', ticket=ticket, draft_revision='', answer_0='set').status_code == 302
    assert post(learner, course+'/draft', ticket=ticket, draft_revision='', answer_0='old tab').status_code == 409
    assert '继续作答' in learner.get(home).get_data(as_text=True)
    assert '继续作答' not in other.get('/learn/mine').get_data(as_text=True)
    resumed = learner.get(course)
    assert 'value="set"' in resumed.get_data(as_text=True)
    form = dict(ticket=input_value(resumed, 'ticket'), draft_revision=input_value(resumed, 'draft_revision'),
                answer_0='set', answer_1='wrong', answer_2='useful')
    assert post(other, course+'/submit', **form).status_code == 403
    result = post(learner, course+'/submit', **form)
    assert post(learner, course+'/submit', **form).location == result.location
    page = learner.get(result.location).get_data(as_text=True)
    corrected = page.split('id="corrections"')[1].split('<details')[0]
    assert '本次需要订正的 1 道题' in corrected and 'wrong' in corrected and 'bringing' in corrected
    assert 'A shelf for exchanging books was' not in corrected
    assert '订正上次错题' in learner.get(home).get_data(as_text=True)
    assert '继续作答' not in learner.get('/learn/mine').get_data(as_text=True)
    second = learner.get(course)
    form.update(ticket=input_value(second,'ticket'), draft_revision='', answer_1='bringing')
    assert post(learner, course+'/submit', **form).status_code == 302
    assert '订正上次错题' not in learner.get(home).get_data(as_text=True)
    assert '暂时没有需要订正' in learner.get('/learn/records?review=1').get_data(as_text=True)
    post(learner, '/learn/stage', stage='junior')
    assert '读懂社团时间表' in learner.get(home).get_data(as_text=True)
    assert 'class="pack-catalog" data-stage="junior"' in learner.get('/learn/banks/specials').get_data(as_text=True)
    assert '你想练哪个学段的英语' in other.get(home).get_data(as_text=True)


def test_grade_filters_and_draft_after_unsharing(members):
    app, owner, student, _ = members
    with owner.session_transaction() as session:
        owner_id = session['learner_id']
    with app.app_context():
        content = dict(empty_course(),track='初中英语',kind='阅读',grade='八年级',title='校园失物招领',
                       material='A short text.',questions=[dict(stem='Choose one.',options=['Yes','No'],answer=0)])
        exercise = Course(draft=content)
        db.session.add(BankEntry(course=exercise,category='special',owner_id=owner_id,
                                 visibility='public',rights='original',source='本人原创'))
        publish(exercise,db.session.scalar(db.select(Operator.id)))
        db.session.commit()
        detail = f'/learn/banks/items/{exercise.id}'
    course = '/learn/courses/' + detail.rsplit('/',1)[1]
    bank = '/learn/banks/specials?stage=junior&grade='
    assert '校园失物招领' in student.get(bank+'八年级').get_data(as_text=True)
    assert '校园失物招领' not in student.get(bank+'九年级').get_data(as_text=True)
    page = student.get(course)
    assert post(student, course+'/draft', ticket=input_value(page,'ticket'), draft_revision='', answer_0='0').status_code == 302
    assert '校园失物招领' in student.get('/learn/mine').get_data(as_text=True)
    assert set_visibility(owner, detail, 'private').status_code == 302
    assert '校园失物招领' not in student.get('/learn/mine').get_data(as_text=True)
    assert '校园失物招领' not in student.get('/learn/').get_data(as_text=True)
    assert student.get(course).status_code == 404
