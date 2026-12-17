"""The production process must fail closed without item-level evidence."""
from contextlib import nullcontext
import json
from types import SimpleNamespace

import pytest

from app import create_app
from deci import teaching_release as gate
from tools import decide_textbook_review as reviews
from tools import verify_teaching_release as cli
from tools.course_quality import secondary_entries, validate
from tools.textbook_evidence import glossary_problem


def make_app(monkeypatch, tmp_path, env='production'):
    monkeypatch.setattr(gate, 'RECEIPT', tmp_path/'receipt.json')
    return create_app(dict(SECRET_KEY='test-release-secret'*3,
                           DECI_ENV=env, DECI_REDIS_URL='', SQLALCHEMY_DATABASE_URI='sqlite:///:memory:'))


@pytest.mark.parametrize('env', ['production', 'unknown', ''])
def test_startup_and_requests_are_blocked_without_receipt(monkeypatch, tmp_path, env):
    app = make_app(monkeypatch, tmp_path, env)
    with pytest.raises(RuntimeError, match='禁止正式启动'):
        gate.check_startup(app)
    client = app.test_client()
    assert client.get('/health/live').status_code == 200
    for path in ('/', '/health/ready', '/deci', '/deci/static/app.css'):
        response = client.get(path)
        assert response.status_code == 503 and response.json['code']=='TEACHING_RELEASE_BLOCKED'


def test_development_is_still_available(monkeypatch, tmp_path):
    app = make_app(monkeypatch, tmp_path, 'development')
    gate.check_startup(app)
    assert app.test_client().get('/').status_code == 302


def test_receipt_bound_to_database_secret_and_evidence(monkeypatch, tmp_path):
    from deci import read_cache
    cache = SimpleNamespace(prefix='source')
    def install(app, url):
        app.extensions['deci_read_cache'] = cache
    monkeypatch.setattr(read_cache, 'init_cache', install)
    app = make_app(monkeypatch, tmp_path)
    path = gate.RECEIPT
    db = SimpleNamespace(execute=lambda sql: None)
    monkeypatch.setattr(gate, 'mysql_course_database', lambda engine: nullcontext(db))
    monkeypatch.setattr(gate, 'catalog_hash', lambda conn: 'current')
    def sign(catalog):
        return dict(catalog=catalog, evidence='confirmed',
                    signature=gate.signature(app.secret_key,catalog,'confirmed'))
    for data in [sign('old'),dict(sign('current'),evidence='other'),{}]:
        path.write_text(json.dumps(data))
        with pytest.raises(RuntimeError):
            gate.check_startup(app)
    path.write_text(json.dumps(sign('current')))
    gate.check_startup(app)
    assert cache.prefix.startswith('source:release:')
    client = app.test_client()
    assert client.get('/').status_code==302
    path.unlink()
    assert client.get('/').status_code==503
    path.write_text(json.dumps(sign('current')))
    monkeypatch.setattr(gate, 'catalog_hash', lambda conn: 1/0)
    assert client.get('/').status_code==503


def test_final_signoff_requires_exact_text_and_audio():
    item = dict(id='w',en='read',zh='读',ipa=[['en','riːd']],asset='audio',sha256='sha',fingerprint='fp')
    record = dict(item,reviewer='reviewer',reason='原页与发音核对一致',text_checked=True,heard=True)
    def verify(*rows):
        return cli.verify_decisions([item], '\n'.join(json.dumps(d) for d in rows).encode())
    assert verify(record)
    for k,v in dict(reviewer=reviews.AUTO,reason=' ',text_checked=False,heard=1,sha256='new',
                    ipa=[],zh='其他',fingerprint='old',asset=None).items():
        with pytest.raises(ValueError):
            verify(dict(record,**{k:v}))
    for group in [(),(record,record)]:
        with pytest.raises(ValueError):
            verify(*group)


def test_no_partial_acceptance(monkeypatch):
    def audit(conn, files, *, require_signoff):
        assert require_signoff
        return dict(books=81,source_check_only=1), []
    monkeypatch.setattr(cli.audit_textbook_integrity,'audit',audit)
    with pytest.raises(ValueError,match='Textbook verification'):
        cli.acceptance(None,{},None)


def test_no_issue_on_oss_error_or_catalog_change(monkeypatch, tmp_path):
    conn = SimpleNamespace(execute=lambda sql: SimpleNamespace(fetchone=lambda: ('deci',)))
    args = SimpleNamespace(root=tmp_path,pilot_pdfs=None,issue=True,queue=None,decisions=None)
    app = SimpleNamespace(instance_path=tmp_path,config=dict(SECRET_KEY='local-only'))
    monkeypatch.setattr(cli,'db',SimpleNamespace(engine=None))
    monkeypatch.setattr(cli,'mysql_course_database',lambda engine: nullcontext(conn))
    monkeypatch.setattr(cli,'acceptance',lambda *a: ('current','proof',[1]))
    monkeypatch.setattr(cli,'CourseOSS',lambda *a: None)
    monkeypatch.setattr(cli,'verify',lambda *a: ({},['silent audio']))
    path = tmp_path / cli.RECEIPT
    with pytest.raises(ValueError, match='Media verification'):
        cli.run(args,app)
    assert not path.exists()
    monkeypatch.setattr(cli,'verify',lambda *a: ({'audio':1},[]))
    monkeypatch.setattr(cli,'catalog_hash',lambda conn: 'new')
    with pytest.raises(ValueError, match='Catalog changed'):
        cli.run(args,app)
    assert not path.exists()
    monkeypatch.setattr(cli,'catalog_hash',lambda conn: 'current')
    cli.run(args,app)
    assert json.loads(path.read_text())['catalog']=='current'


def test_history_recheck_never_changes_visibility(monkeypatch):
    row = dict(kind='target',source='hash',unit='u01',en='open',zh='打开',raw='open 打开',page=6,
               fingerprint='fp',senses=[dict(pos='v.',zh='打开')])
    decision = dict(row,edition='book',id='word',state='approved',reason='复核词义及词性')
    class Connection:
        def execute(self, sql, args=()):
            if 'DATABASE()' in sql:
                return SimpleNamespace(fetchone=lambda: ('deci',))
            if 'FOR UPDATE' in sql:
                return [('word','fp',reviews.AUTO,'source_verified')]
            assert sql.strip().startswith('UPDATE deci_course_review_item')
            assert "state='approved'" in sql and 'state=' not in sql.split('WHERE')[0]
            return SimpleNamespace(result=SimpleNamespace(rowcount=1))
    monkeypatch.setattr(reviews, 'mysql_course_database', lambda *a,**kw: nullcontext(Connection()))
    monkeypatch.setattr(reviews, 'approved', lambda *a: {'word':row})
    def apply(*ds):
        reviews.review_history(None,ds,'text reviewer',True)
    apply(decision)
    for k,v in dict(id='other',fingerprint='stale',en='opened',page=7,source='new',senses=[],
                    state='pending',reason='source_verified').items():
        with pytest.raises(ValueError):
            apply(dict(decision,**{k:v}))
    with pytest.raises(ValueError):
        apply(decision,decision)
    row.update(raw='open 打开；开办')
    with pytest.raises(ValueError,match='differing source gloss'):
        apply(decision)
    with pytest.raises(ValueError,match='differing source gloss'):
        apply(dict(decision,raw_confirmed=True))
    apply(dict(decision,raw_confirmed=True,raw=row['raw']))
    row.update(raw='open v. 打开 adj. 开着的',zh='打开；开着的',sense_pages=[7,12],
               senses=[dict(pos='v.',zh='打开'),dict(pos='adj.',zh='开着的')])
    assert reviews.history_flags(row)==['check_senses','check_sense_pos']
    multiple = dict(decision,**row)
    for numbers in (None, [1], [2,1], [1,1], [True,2], [1,2,3]):
        with pytest.raises(ValueError,match='every sense'):
            apply(dict(multiple,confirmed_senses=numbers))
    verified = dict(multiple,confirmed_senses=[1,2])
    for patch in (dict(raw='open'), dict(sense_pages=[12,7]), dict(sense_pages=None)):
        with pytest.raises(ValueError,match='every sense'):
            apply(dict(verified,**patch))
    apply(verified)
    row.update(extension=True)
    with pytest.raises(ValueError):
        apply(verified)


def test_native_phrase_must_keep_all_glosses_without_pos():
    base = [dict(pos='',zh='能够出席；准时到达')]
    raw = 'make it 能够出席；准时到达；获得成功 (30)'
    assert glossary_problem('make it',base[0]['zh'],base,raw,base,native=True)=='gloss_conflict'
    full = base+[dict(pos='',zh='获得成功')]
    assert not glossary_problem('make it',base[0]['zh'],full,raw,base,native=True)


def test_inflections_not_part_of_noun_or_headword_ipa(monkeypatch):
    for ipa in ('ˈkraɪsɪs / -siːz','ˈdaɪnəsti; NAmE ˈdaɪ-', 'liːn / leaned, leant'):
        with pytest.raises(ValueError):
            validate('test','测试',ipa)
    validate('record','记录','ˈrekɔːd / rɪˈkɔːd')
    gloss = '打赌;赌注 (bet, bet)'
    entry = dict(term='bet',phonetic='bet',zh=gloss,raw='bet n. 打赌;赌注 (bet, bet) vi. & vt. 下赌注',
                 senses=[dict(pos='n.',zh=gloss),dict(pos='vt.',zh='下赌注')])
    from tools import course_quality
    edits = (('bet',gloss,'bet'),('bet','打赌;赌注','bet'))
    book = dict(edition='sample',entries=[entry])
    monkeypatch.setattr(course_quality,'corrections',lambda: {'sample/vocab-001':edits})
    fixed = list(secondary_entries(book))[0]
    assert fixed['raw']==entry['raw'] and fixed['senses'][0]['zh']=='打赌;赌注'
    assert fixed['senses'][1]==entry['senses'][1]


def test_relocated_pdf_resolves_only_when_the_saved_path_is_missing(tmp_path):
    from tools.review_textbooks import attach_original_pages, checksum, source_pdf

    former = tmp_path/'first.pdf'
    actual = tmp_path/'moved.pdf'
    actual.write_bytes(b'original')
    fingerprint = checksum(actual)
    book = dict(source=dict(source=str(former)), source_sha256=fingerprint)
    assert source_pdf(book,{fingerprint:actual}) == actual
    assert source_pdf(book,{'different':actual}) == former
    former.write_bytes(b'other')
    resolved = source_pdf(book,{fingerprint:actual})
    assert resolved==former
    with pytest.raises(ValueError,match='original PDF'):
        attach_original_pages(None,'book',{},resolved,fingerprint)


@pytest.mark.parametrize('word,old,new', [
    ('continent','大陆；洲州','大陆；洲'), ('moo','(母牛)发出哗声','（母牛）发出哞哞声'),
    ('malaria','症疾','疟疾'), ('generate','产生；引引起','产生；引起'), ('clench','捏紧, 紧','捏紧，攥紧'),
])
def test_repeated_ocr_errors_require_page_correction(word,old,new):
    with pytest.raises(ValueError,match='OCR'):
        validate(word,old,'')
    validate(word,new,'')


def test_signoff_rejects_text_only_claims_and_ambiguous_json():
    item = dict(id='w',asset='a',sha256='hash',fingerprint='fp',bindings=[dict(sense=1)])
    record = dict(item,reviewer='reviewer',reason='已核对义项和录音',heard=True,text_checked=True)
    assert cli.verify_decisions([item],json.dumps(record).encode())
    for change in [dict(reviewer='codex-pdf-text-20261216'),dict(reviewer='codex-pdf-image-20261216m'),dict(reviewer=True),
                   dict(reason='原页词义无误，仅复核文本，未听审。'),dict(reason='待听审'),
                   dict(bindings=[dict(sense=True)]),dict(bindings=[dict(sense=1.0)])]:
        with pytest.raises(ValueError):
            cli.verify_decisions([item],json.dumps(dict(record,**change)).encode())
    for key in ['"heard":false,','"id":"other",']:
        with pytest.raises(ValueError):
            cli.verify_decisions([item],('{'+key+json.dumps(record)[1:]).encode())


def test_shared_recording_conflict_across_single_sense_books():
    from tools.textbook_evidence import sense_audio_risks
    def row(word, gloss, sha, raw='', pos=''):
        return dict(en=word,raw=raw,asset=word+gloss,audio_sha256=sha,senses=[dict(zh=gloss,pos=pos)])
    rows = [row('wind','风','a'),row('wind','蜿蜒','a'),row('wind','风','b'),
            row('Close','接近的','c'),row('close','关上','c'),
            row('content','内容','d',pos='n.'),row('content','满意，满足','d',pos='n.'),
            row('record','记录','e','record /ˈrekɔːd/ n. 记录 /rɪˈkɔːd/ v. 记录'),
            row('record','记录','e',pos='v.'),row('record','记录','f',pos='v.'),
            row('water','水','g'),row('water','浇水','g'),
            row('Polish','波兰的','h'),row('polish','抛光','h')]
    explicit,related = sense_audio_risks(enumerate(rows))
    assert explicit=={7}
    assert related=={0,1,3,4,5,6,8,12,13}


def test_withdrawing_a_recording_does_not_erase_conflict_evidence():
    from tools.audit_textbook_integrity import audio_risks
    def sample(ident,meaning,voice,state):
        payload = dict(en='wind',senses=[dict(pos='',zh=meaning)])
        return ident,json.dumps(payload),voice,state
    data = [sample('held','风','wav1','pending'),sample('import','上发条','wav1','approved'),
            sample('separate','上发条','wav2','approved')]
    assert audio_risks(SimpleNamespace(execute=lambda sql: iter(data)))==(set(),{'import'})


def test_listening_answers_have_distinguishable_recordings():
    from random import Random
    from deci.textbook_games import word_item, sound_key
    from tools.audit_course_release import check_listening_choices
    for a,b in [('Jim','gym'),('sight','site'),('route','root'),('buy','Bye!'),('your','you’re')]:
        assert sound_key(a)==sound_key(b)
    target = dict(line='site',clue='地点',audio='voice')
    peers = [target,dict(line='sight',clue='视力',audio='copy'),
             dict(line='other',clue='其他',audio='voice')]
    for game in ('courier','fireworks','sound-scout'):
        assert word_item(game,target,peers,Random(0)) is None
    assert word_item('sound-spell',target,peers,Random(0))[0]['hint']=='地点'
    rows = [('b','audio','site'),('b','audio','sight'),('c','audio','different')]
    db = SimpleNamespace(execute=lambda sql: rows)
    check_listening_choices(db)
    rows.append(('b','audio','different'))
    with pytest.raises(ValueError,match='ambiguous listening'):
        check_listening_choices(db)
