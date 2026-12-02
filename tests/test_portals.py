import io
import re
from datetime import timedelta

import pytest
from PIL import Image
from werkzeug.security import generate_password_hash

from app import create_app
from deyan.courses import invite_digest, seed_courses
from deyan.models import Course, CourseAttempt, CourseEdition, Learner, OperatorInvite, utcnow
from deyan.personal import AVATAR_LIMIT
from ext import db


@pytest.fixture
def app():
    application = create_app(dict(TESTING=True, SECRET_KEY='portal-tests-' * 4,
                                  SQLALCHEMY_DATABASE_URI='sqlite://', SESSION_COOKIE_SECURE=False))
    with application.app_context():
        db.create_all()
        db.session.add(OperatorInvite(digest=invite_digest('local-test-invite'), expires_at=utcnow()+timedelta(hours=1)))
        db.session.commit()
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


def field(response, name):
    return re.search(r'name="'+name+r'" value="([^"]*)"', response.get_data(as_text=True)).group(1)


def write(client, url, page, **data):
    return client.post(url, data={**data, 'csrf_token': field(page, 'csrf_token')})


def signup(client, audience='student', email='user@sample.test'):
    return write(client, '/register', client.get('/register'), email=email, nickname=audience,
                 audience=audience, password='learning-test-only')


def activate(client, code='local-test-invite'):
    return write(client, '/admin/activate', client.get('/admin/activate'), code=code,
                 email='studio@sample.test', password='operator-test-only')


def lesson_form(title='Draft title'):
    return dict(title=title, track='初中英语', kind='阅读', material='A small lesson.', question_row='1',
                q_1_stem='Which word is a colour?', q_1_choices='Red\nRound', q_1_answer='1',
                q_1_explanation='Red describes a colour.')


def draft(operator, **updates):
    data = lesson_form()
    data.update(updates)
    response = write(operator, '/admin/courses/new', operator.get('/admin/courses/new'), **data)
    assert response.status_code == 302
    return response.location.removesuffix('/preview')


def change(operator, path, action, **data):
    page = operator.get(path+'/preview')
    if action=='publish':
        data.update(rights='original',source='Test editor original material',confirm='yes')
    return write(operator, path+'/'+action, page, version=field(page, 'version'), **data)


def test_role_boundaries_and_independent_sessions(app):
    client = app.test_client()
    assert signup(client, 'operator').status_code == 400
    assert signup(client, 'teacher').location.endswith('/learn/')
    assert client.get('/admin/').location.endswith('/admin/login')
    assert activate(client, 'invalid').status_code == 400
    assert activate(client).location.endswith('/admin/')
    assert '运营工作台' in client.get('/admin/').get_data(as_text=True)
    assert '老师 · teacher' in client.get('/learn/courses').get_data(as_text=True)
    assert client.post('/admin/logout').status_code == 400
    study = client.get('/learn/profile')
    assert write(client, '/admin/logout', study).status_code == 400
    assert write(client, '/learn/logout', study).status_code == 302
    assert client.get('/api/workspace').status_code == 401
    assert client.get('/admin/').status_code == 200
    assert write(client, '/admin/logout', client.get('/admin/')).status_code == 302
    assert activate(client).status_code == 400
    assert write(client, '/admin/login', client.get('/admin/login'),
                 email='user@sample.test', password='learning-test-only').status_code == 400
    assert write(client, '/admin/login', client.get('/admin/login'),
                 email='studio@sample.test', password='operator-test-only').status_code == 302


def test_invitations_expire_and_existing_learning_accounts_keep_access(app):
    with app.app_context():
        db.session.add(OperatorInvite(digest=invite_digest('expired'), expires_at=utcnow()-timedelta(hours=1)))
        db.session.add(Learner(email='legacy@sample.test', nickname='原账号', password_hash=generate_password_hash('legacy-student-password')))
        db.session.commit()
    client = app.test_client()
    assert activate(client, 'expired').status_code == 400
    assert write(client, '/login', client.get('/login'), email='legacy@sample.test', password='legacy-student-password').status_code == 302
    assert '学生 · 原账号' in client.get('/learn/courses').get_data(as_text=True)
    assert write(client, '/learn/profile', client.get('/learn/profile'), audience='operator').status_code == 400
    assert write(client, '/learn/profile', client.get('/learn/profile'), audience='teacher').status_code == 302
    assert '老师 · 原账号' in client.get('/learn/courses').get_data(as_text=True)
    assert client.get('/admin/').location.endswith('/admin/login')


def test_edit_personal_profile_and_avatar(app):
    cli = app.test_cli_runner()
    assert all(cli.invoke(args=['init-personal-profiles']).exit_code == 0 for _ in range(2))
    owner, reader, outsider = (app.test_client() for _ in range(3))
    path = '/learn/profile/personal'
    assert outsider.get(path).location.endswith('/login')
    assert signup(owner).status_code == 302
    assert signup(reader, 'teacher', 'another@sample.test').status_code == 302
    page = owner.get(path)
    html = page.get_data(as_text=True)
    assert len(re.findall(r'value="cartoon-\d\d"', html)) == 10
    assert 'default-avatar-icon' in html
    for filename in re.findall(r'src="(/static/deyan/avatars/[^\"]+)"', html):
        assert owner.get(filename).status_code == 200
    assert owner.post(path, data={'nickname':'无权限请求'}).status_code == 400
    assert write(owner, path, page, nickname='小林', username='Reading_lIn', bio='喜欢阅读。',
                 avatar='cartoon-04').status_code == 302
    html = owner.get('/learn/mine').get_data(as_text=True)
    assert '小林' in html and '@reading_lin' in html and '喜欢阅读。' in html and 'cartoon-04.svg' in html
    assert write(reader, path, reader.get(path), nickname='不应保存', username='READING_LIN').status_code == 409
    assert '不应保存' not in reader.get('/learn/mine').get_data(as_text=True)
    assert write(owner, path, page, username='bad-name').status_code == 400
    assert write(owner, path, page, username='linK').status_code == 400
    assert write(owner, path, page, bio='字'*141).status_code == 400
    assert write(owner, path, page, avatar='cartoon-11').status_code == 400
    assert write(owner, path, page, avatar='custom').status_code == 400
    forged = (io.BytesIO(b'<svg xmlns="http://www.w3.org/2000/svg"/>'), 'fake.png', 'image/png')
    assert write(owner, path, page, avatar_file=forged).status_code == 400
    oversized = (io.BytesIO(b'\0'*(AVATAR_LIMIT+1)), 'large.png')
    assert write(owner, path, page, avatar_file=oversized).status_code == 400
    data = io.BytesIO()
    Image.new('RGB',(42, 23),'#b775a8').save(data,'PNG')
    data.seek(0)
    assert write(owner, path, page, avatar_file=(data,'my.png')).status_code == 302
    html = owner.get('/learn/mine').get_data(as_text=True)
    source = re.search(r'src="(/learn/avatars/[^\"]+\.webp)"', html)[1]
    avatar = reader.get(source)
    assert avatar.status_code == 200 and avatar.mimetype == 'image/webp' and avatar.cache_control.no_store
    assert Image.open(io.BytesIO(avatar.data)).size == (256, 256)
    assert outsider.get(source).status_code == 302
    assert write(owner, path, page, nickname='小林', avatar='custom').status_code == 302
    assert write(owner, path, page, avatar='default').status_code == 302
    assert reader.get(source).status_code == 404
    assert '学生' in owner.get('/learn/profile').get_data(as_text=True)


def test_publication_records_withdrawal_and_retries(app):
    operator, student, teacher = (app.test_client() for _ in range(3))
    activate(operator)
    path = draft(operator)
    course_id = int(path.rsplit('/', 1)[1])
    course = f'/learn/courses/{course_id}'
    assert 'Draft title' not in student.get('/learn/courses').get_data(as_text=True)
    assert student.get(course).location.endswith('/login')
    assert signup(student).location.endswith(course)
    assert student.get(course).status_code == 404
    assert change(operator, path, 'publish').status_code == 302
    old = student.get(course)
    assert old.status_code == 200 and 'Red describes a colour.' not in old.get_data(as_text=True)
    assert student.get(course+'/teaching').status_code == 403
    assert signup(teacher, 'teacher', 'teach@sample.test').status_code == 302
    assert 'Red describes a colour.' in teacher.get(course+'/teaching').get_data(as_text=True)

    edit_page = operator.get(path+'/edit')
    assert write(operator, path+'/edit', edit_page, version=field(edit_page,'version'), **lesson_form('Updated lesson')).status_code == 302
    assert write(operator, path+'/edit', edit_page, version=field(edit_page,'version'), **lesson_form('Stale save')).status_code == 409
    assert 'Updated lesson' not in student.get('/learn/courses').get_data(as_text=True)
    assert change(operator, path, 'publish').status_code == 302
    new = student.get(course)
    assert 'Updated lesson' in new.get_data(as_text=True)
    submission = dict(ticket=field(old, 'ticket'), answer_0='0')
    assert write(teacher, course+'/submit', teacher.get(course), **submission).status_code == 403
    first_result = write(student, course+'/submit', old, **submission)
    assert first_result.status_code == 302
    assert write(student, course+'/submit', old, **submission).location == first_result.location
    assert teacher.get(first_result.location).status_code == 404
    assert write(student, course+'/submit', new, ticket=field(new,'ticket'), answer_0='7').status_code == 400
    assert change(operator, path, 'withdraw').status_code == 302
    assert student.get(course).status_code == 404
    assert write(student, course+'/submit', new, ticket=field(new,'ticket'), answer_0='0').status_code == 410
    assert write(student, course+'/submit', old, **submission).location == first_result.location
    record = student.get(first_result.location).get_data(as_text=True)
    assert 'Draft title' in record and '第 1 版' in record and '1 / 1' in record
    assert 'Draft title' in student.get('/learn/records').get_data(as_text=True)
    with app.app_context():
        assert db.session.query(CourseAttempt).count() == 1
        assert db.session.query(CourseEdition).count() == 2


def test_written_practice_requires_task_and_reference(app):
    operator, student = app.test_client(), app.test_client()
    activate(operator)
    path = draft(operator, title='A letter', kind='写作', question_row=[], reference='')
    assert change(operator, path, 'publish').status_code == 400
    page = operator.get(path+'/edit')
    assert write(operator, path+'/edit', page, version=field(page, 'version'), title='A letter', kind='写作',
                 track='初中英语', material='Write a letter.', reference='Dear Alex,').status_code == 302
    assert change(operator, path, 'publish').status_code == 302
    signup(student)
    course = '/learn/courses/'+path.rsplit('/',1)[1]
    page = student.get(course)
    assert 'Dear Alex,' not in page.get_data(as_text=True)
    assert write(student, course+'/submit', page, ticket=field(page,'ticket'), response=' ').status_code == 400
    result = write(student, course+'/submit', page, ticket=field(page,'ticket'), response='My letter.')
    assert result.status_code == 302
    body = student.get(result.location).get_data(as_text=True)
    assert 'Dear Alex,' in body and 'My letter.' in body and '写译作答已保存' in body


def test_seed_filters_media_and_preserves_operator_edits(app):
    with app.app_context():
        count = seed_courses()
        assert count == 29
        course = db.session.scalar(db.select(Course).where(Course.seed_key=='gk-reading'))
        course.draft = dict(course.draft, title='Edited draft')
        course.pending = True
        db.session.commit()
        assert seed_courses() == 0
        assert course.draft['title'] == 'Edited draft'
    client = app.test_client()
    old_filter = client.get('/learn/', query_string={'track':'高考英语','kind':'阅读','q':'花园'})
    assert old_filter.status_code == 302 and old_filter.location.startswith('/learn/courses?')
    body = client.get(old_filter.location).get_data(as_text=True)
    assert '共 1 门课程' in body and '社区花园' in body and 'Edited draft' not in body
    assert '共 0 门课程' in client.get('/learn/courses?q=%25').get_data(as_text=True)
    assert '第 2 /' in client.get('/learn/courses?page=2').get_data(as_text=True)
    sound = client.get('/learn/audio/25.mp3')
    assert sound.status_code == 200 and sound.mimetype=='audio/mpeg' and len(sound.data)>100
    assert client.get('/learn/audio/51.mp3').status_code == 404


def test_school_courses_and_audience_views(app):
    student, parent, teacher = (app.test_client() for _ in range(3))
    with app.app_context():
        seed_courses()
        course = db.session.scalar(db.select(Course).where(Course.seed_key=='junior-7-timetable'))
        path = f'/learn/courses/{course.id}'
    for grade in ('七年级', '八年级', '九年级'):
        result = student.get('/learn/courses', query_string={'track':'初中英语','q':grade})
        assert '共 4 门课程' in result.get_data(as_text=True)
    assert signup(student).status_code == 302
    assert signup(parent, 'parent', 'parent@sample.test').status_code == 302
    assert signup(teacher, 'teacher', 'teacher@sample.test').status_code == 302
    assert '家长 · parent' in parent.get('/learn/courses').get_data(as_text=True)
    assert '一起试一试' in parent.get(path+'/family').get_data(as_text=True)
    assert student.get(path+'/family').status_code == 403
    assert parent.get(path+'/teaching').status_code == 403
    assert '备课讲义' in teacher.get(path+'/teaching').get_data(as_text=True)
    lesson = student.get(path)
    result = write(student, path+'/submit', lesson, ticket=field(lesson,'ticket'), answer_0='0', answer_1='2')
    assert '1 / 2' in student.get(result.location).get_data(as_text=True)
    assert '读懂社团时间表' in student.get('/learn/records?review=1').get_data(as_text=True)
    assert parent.get(result.location).status_code == 404


def test_retired_course_is_closed_but_its_owner_keeps_the_record(app):
    operator, student = app.test_client(), app.test_client()
    activate(operator)
    admin_path = draft(operator, title='历史听力')
    change(operator, admin_path, 'publish')
    signup(student)
    path = '/learn/courses/'+admin_path.rsplit('/',1)[1]
    first, unsubmitted = student.get(path), student.get(path)
    result = write(student, path+'/submit', first, ticket=field(first,'ticket'), answer_0='0')
    # Recreate the shape of a previously published edition and its immutable attempt.
    with app.app_context():
        course = db.session.get(Course, int(path.rsplit('/',1)[1]))
        legacy = dict(course.draft, track='大学英语四级', audio_ids=[0])
        course.draft = legacy
        db.session.get(CourseEdition, course.published_id).content = legacy
        db.session.commit()
    assert '历史听力' not in student.get('/learn/courses').get_data(as_text=True)
    assert student.get(path).status_code == 404
    assert write(student, path+'/submit', unsubmitted, ticket=field(unsubmitted,'ticket'), answer_0='0').status_code == 410
    assert '历史听力' not in operator.get('/admin/courses?stage=junior').get_data(as_text=True)
    assert operator.get(admin_path+'/edit').status_code == 404
    assert student.get('/learn/audio/0.mp3').status_code == 404
    assert student.get(result.location).status_code == 200
    assert student.get(result.location+'/audio/0.mp3').mimetype == 'audio/mpeg'
    other = app.test_client()
    signup(other, 'parent', 'another@sample.test')
    assert other.get(result.location+'/audio/0.mp3').status_code == 404

