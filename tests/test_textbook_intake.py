"""Independent PDF registration, OCR consistency and training isolation."""
import json
from types import SimpleNamespace

import pymupdf
import pytest

from deci.course_book_import import check_new_pdf
from tools import intake_textbooks as intake
from tools.import_primary_batch import primary_grade


@pytest.fixture
def source(tmp_path):
    for stage in intake.STAGES:
        (tmp_path/stage).mkdir()
    path = tmp_path/'小学'/'四年级'/'北京版'/'英语四年级上册.PDF'
    path.parent.mkdir(parents=True)
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((25, 50), 'Word List')
        pdf.new_page().insert_text((25, 50), 'Water is in the blue bottle.')
        pdf.new_page()
        pdf.save(path)
    return path


@pytest.fixture
def captured(tmp_path, source):
    entries, _ = intake.inventory(tmp_path, set())
    return intake.capture((tmp_path/'work', entries[0]))


def test_skip_by_contents_and_respect_only_grade_three_exclusion(tmp_path, source):
    copy = tmp_path/'初中'/'七年级'/'版本'/'不同名字.pdf'
    copy.parent.mkdir(parents=True)
    copy.write_bytes(source.read_bytes())
    excluded = tmp_path/'小学'/'三年级'/'北京版'/'英语下册.pdf'
    excluded.parent.mkdir(parents=True)
    excluded.write_bytes(b'excluded')
    entries, counts = intake.inventory(tmp_path, set())
    assert len(entries) == 1
    assert counts == {'duplicate':1, 'excluded':1}
    entries, counts = intake.inventory(tmp_path, {intake.checksum(source)})
    assert not entries and counts == {'existing':2, 'excluded':1}


def test_source_is_evidence_only(tmp_path, captured):
    book, source, refs, pages = intake.bundle(captured, tmp_path/'work')
    manifest = json.loads(book[4])
    assert manifest['source_review'] == intake.PENDING and 'route' not in manifest
    assert book[0] == 'pdf-'+captured['sha256'] and book[1] == '北京版英语四年级上册'
    assert manifest['grade'] == 4 and manifest['pages'] == 3
    assert [r[2] for r in refs] == [1,2,3]
    assert all(r[1] == source[0] for r in refs)
    assert all(p[2] is None and p[3] == 'original_pdf' for p in pages)
    assert pages[0][4].strip() == 'Word List'
    assert pages[2][5] == 'image_only' and json.loads(refs[2][4])['blank_render']


@pytest.mark.parametrize('changes',[
    ['小学','三年级','北京版','上册.pdf'], ['小学','七年级','文教版','上册.pdf'],
    ['初中','五年级','文教版','下册.pdf'], ['小学','四年级','文教版','1.pdf'],
    ['高中','文教版','必修第一册必修第二册.pdf'],
])
def test_no_guessing_edition(changes):
    with pytest.raises(ValueError):
        intake.identify(dict(relative=changes, publisher=changes[-2], sha256='0'*64))


def test_primary_grade_from_capture():
    book = dict(stage='小学', grade=4, publisher='北京版')
    assert primary_grade(book) == 4
    for grade in (3, 7, None, '4', True):
        with pytest.raises(ValueError):
            primary_grade(dict(book, grade=grade))


def test_a_checked_package_cannot_duplicate_an_inbox_pdf():
    conn = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: ('pdf-abc',)))
    with pytest.raises(ValueError, match='already registered'):
        check_new_pdf(conn,'abc')


def test_changed_evidence_or_source_rejected(tmp_path, captured, source):
    root = tmp_path/'work'
    intake.validate_base(tmp_path, captured)
    source.write_bytes(source.read_bytes()+b' ')
    with pytest.raises(ValueError, match='File changed'):
        intake.validate_base(tmp_path, captured)
    (root/captured['data_dir']/'pages.json').write_text('[]')
    with pytest.raises(ValueError, match='Changed source evidence'):
        intake.bundle(captured,root)


def test_ocr_integrity(tmp_path,captured):
    root = tmp_path/'work'
    folder = root/captured['data_dir']
    doc = dict(source=captured['sha256'],pages=[])
    intake.save(folder/'ocr-index.json',doc)
    with pytest.raises(ValueError,match='index'):
        intake.verified_ocr(root,captured)
    intake.save(folder/'ocr-index.json',dict(doc,pages=[1,2]))
    for n in (1,2):
        data = dict(source=captured['sha256'],file_page=n,engine='RapidOCR',width=20,height=20,
                    review_state='pending',lines=[[[[0,0],[1,0],[1,1],[0,1]],'OCR',0.9]])
        intake.save(folder/f'ocr-{n:03}.json',data)
    ocr = intake.verified_ocr(root,captured)
    data_set = intake.bundle(captured,root)
    enriched = intake.enrich(data_set,ocr)
    assert data_set[3] == enriched[3]
    assert json.loads(enriched[2][0][4])['ocr']['review_state']=='pending'
    assert 'ocr' not in json.loads(enriched[2][2][4])
    data['lines'][0][0][1][0] = 30
    intake.save(folder/'ocr-002.json',data)
    with pytest.raises(ValueError,match='coordinates'):
        intake.verified_ocr(root,captured)
    intake.save(folder/'ocr-002.json',dict(data,source='0'*64))
    with pytest.raises(ValueError,match='source'):
        intake.verified_ocr(root,captured)


def test_extra_ocr_only_adds_evidence():
    db = SimpleNamespace(exec_driver_sql=lambda *args: SimpleNamespace(all=lambda:[(1,)]))
    data = None, ('source',), None, None
    proof = intake.digest({1:'one'})
    assert intake.existing_ocr(db, data, {1:'one',2:'two'}, proof)=={1:'one'}
    for bad in ({1:'different',2:'two'}, {2:'two'}):
        with pytest.raises(ValueError,match='Mismatched'):
            intake.existing_ocr(db, data, bad, proof)


def test_watermark_is_not_a_text_layer():
    page = dict(file_page=5, text='5A00012026 AU '*45, blank_render=False,suspicious_text=False)
    book = dict(text_pages=90)
    assert intake.needs_ocr(page,book)
    assert intake.needs_ocr(dict(page,text='adj. vi. vt. n. pron. adv. prep.'),book)
    assert not intake.needs_ocr(dict(page,text='This is a new book about rivers.'),book)
    assert not intake.needs_ocr(dict(page,blank_render=True),book)


def test_archive_needs_private_receipt(tmp_path):
    req = lambda **kw: kw
    sha = 'a'*64
    head = SimpleNamespace(content_length=42,etag='original')
    acl = SimpleNamespace(acl='private')
    store = SimpleNamespace(bucket='test',oss=SimpleNamespace(HeadObjectRequest=req,GetObjectAclRequest=req),
                            client=SimpleNamespace(head_object=lambda _:head,get_object_acl=lambda _:acl))
    receipt = dict(bytes=42,sha256=sha,oss_key=intake.pdf_key(sha),acl='private',etag=head.etag)
    intake.save(tmp_path/'original.json',receipt)
    assert intake.attachment(store,tmp_path,receipt)==receipt
    acl.acl = 'public-read'
    with pytest.raises(ValueError):
        intake.attachment(store,tmp_path,receipt)
    acl.acl = 'private'
    head.etag='changed'
    with pytest.raises(ValueError):
        intake.attachment(store,tmp_path,receipt)


def test_wrong_database_rejected_before_writes():
    db = SimpleNamespace(exec_driver_sql=lambda sql: SimpleNamespace(scalar=lambda:'unrelated'))
    with pytest.raises(ValueError, match='Expected deci'):
        intake.register(db, (None,)*4, 'apply')
    with pytest.raises(ValueError, match='Unknown registration'):
        intake.register(db, (None,)*4, 'other')


def test_review_hints_are_not_approvals():
    scan = dict(lines=[(None, 'Words by Unit', .99), (None, 'needs review', .66)])
    page = dict(file_page=1, warning='font', suspicious_text=False, blank_render=False, text='')
    row, = intake.review_pages({},[page],{1:scan})
    assert row['risks'] == ['warning','low_confidence']
    assert row['review_lines'] == [2] and 'heading' in row['cues']
    assert 'approved' not in row and 'senses' not in row


def test_numeric_qualifier_needs_exact_transcription():
    from tools.textbook_evidence import glossary_senses
    base = [dict(pos='',zh='（0～9 的任何一个）数字')]
    proof = 'digit n. （0～9 的任何一个）数字'
    assert glossary_senses(base,proof)==base
    assert glossary_senses(base,proof.replace('9','8'),transcribed=True)==base
    assert glossary_senses(base,proof,transcribed=True)==[dict(base[0],pos='n.')]
