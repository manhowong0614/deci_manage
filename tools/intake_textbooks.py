"""Ingest supplied textbook PDFs into the deci source tables, without publishing training data."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import file_digest, sha256
from base64 import b64encode
from time import sleep
import json
from pathlib import Path
import re
import sys

import pymupdf
import pypdfium2 as pdfium

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

STAGES = ('小学', '初中', '高中')
PENDING = 'pdf_review_pending'
SCHEMA = 'deci.pdf-intake.v1'


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def digest(value):
    return sha256(encode(value).encode()).hexdigest()


def checksum(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def save(path, value):
    temp = path.with_suffix('.json.part')
    temp.write_bytes(encode(value).encode())
    temp.replace(path)


def inventory(base, existing):
    records, skipped, seen = [], Counter(), set()
    for stage in STAGES:
        parent = base / stage
        if not parent.is_dir():
            raise ValueError(f'Missing stage folder {parent}')
        for path in sorted(parent.rglob('*')):
            if not path.is_file() or path.suffix.lower() != '.pdf':
                continue
            path.resolve().relative_to(parent.resolve())
            parts = path.relative_to(base).parts
            sha = checksum(path)
            if sha in existing:
                skipped['existing'] += 1
            elif parts[:3] == ('小学', '三年级', '北京版'):
                skipped['excluded'] += 1
            elif sha in seen:
                skipped['duplicate'] += 1
            else:
                records.append(dict(source=str(path), relative=list(parts), sha256=sha,
                                    data_dir=sha[:16], bytes=path.stat().st_size))
            seen.add(sha)
    if len(set(r['data_dir'] for r in records)) != len(records):
        raise ValueError('PDF prefix collision')
    return records, skipped


def capture(job):
    root, record = job
    source = Path(record['source'])
    folder = root / record['data_dir']
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / 'capture-checked.json').exists():
        raise ValueError('Do not change checked capture folders')
    cached = folder / 'source.json'
    if cached.is_file():
        previous = json.loads(cached.read_bytes())
        if (all(previous.get(k) == v for k, v in record.items()) and previous.get('schema') == SCHEMA
                and previous.get('pages_sha256') == checksum(folder / 'pages.json')
                and previous.get('cover_sha256') == checksum(folder / 'cover.png')):
            return previous
        raise ValueError(f'Changed capture {folder.name}. Use a fresh output directory')
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    pymupdf.TOOLS.mupdf_warnings(reset=True)
    rows = []
    with pymupdf.open(source) as book, pdfium.PdfDocument(source) as reference:
        if not book.is_pdf or book.needs_pass or not len(book) or len(book) != len(reference):
            raise ValueError(f'Unreadable document or page count mismatch {folder.name}')
        repaired = book.is_repaired
        for page in book:
            number = page.number + 1
            size = [round(page.rect.width, 2), round(page.rect.height, 2)]
            other = reference.get_page_size(page.number)
            if min(size) <= 0 or any(abs(a-b) > 1 for a,b in zip(size, other)):
                raise ValueError(f'Page size mismatch {folder.name} / {number}')
            text = page.get_text(sort=True)
            if number == 1:
                page.get_pixmap(matrix=pymupdf.Matrix(680/size[0],680/size[0])).save(folder / 'cover.png')
            proof = page.get_pixmap(matrix=pymupdf.Matrix(128/size[0],128/size[0]),
                                    colorspace=pymupdf.csGRAY, alpha=False)
            warnings = pymupdf.TOOLS.mupdf_warnings(reset=True)
            pixels = proof.samples
            rows.append(dict(file_page=number, text=text, size_pt=size,
                             has_english=bool(re.search('[A-Za-z]{2}', text)),
                             has_chinese=bool(re.search('[\u3400-\u9fff]', text)),
                             suspicious_text=bool(re.search(r'[\x00\ufffd\ue000-\uf8ff]', text)),
                             blank_render=min(pixels) >= 250 or max(pixels)-min(pixels) < 3,
                             render_sha256=sha256(pixels).hexdigest(),
                             warning=warnings[:500]))
    if checksum(source) != record['sha256'] or source.stat().st_size != record['bytes']:
        raise ValueError(f'PDF changed during capture {folder.name}')
    save(folder / 'pages.json', rows)
    candidates = [p['file_page'] for p in rows if re.search(
        r'word\s*(?:list|bank)|vocabulary|词汇表|单词表|词语表|词汇与|词汇索引', p['text'], re.I)]
    result = dict(record, schema=SCHEMA, publisher=source.parent.name, pages=len(rows),
                  review_state=PENDING, repaired=repaired, glossary_candidates=candidates,
                  pages_sha256=checksum(folder / 'pages.json'), cover_sha256=checksum(folder / 'cover.png'),
                  text_pages=sum(p['has_english'] for p in rows),
                  bilingual_pages=sum(p['has_english'] and p['has_chinese'] for p in rows),
                  warnings=sum(bool(p['warning']) for p in rows),
                  blanks=sum(p['blank_render'] for p in rows))
    save(cached, result)
    return result


def prepare(engine, base, root, workers):
    with engine.connect() as db:
        if db.exec_driver_sql('SELECT DATABASE()').scalar() != 'deci':
            raise ValueError('Expected deci')
        existing = set(db.exec_driver_sql('SELECT file_sha256 FROM deci_content_source').scalars())
    records, skipped = inventory(base, existing)
    manifest = root / 'inventory.json'
    if records and manifest.exists():
        prior = json.loads(manifest.read_bytes())
        if ([r['sha256'] for r in prior['books']] != [r['sha256'] for r in records]
                or Path(prior['source']) != base):
            raise ValueError('Use a new batch folder for a changed PDF selection')
    print('New PDFs',len(records),'skipped',dict(skipped),flush=True)
    if not records:
        return
    results = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        tasks = [pool.submit(capture,(root,r)) for r in records]
        errors = []
        for i, task in enumerate(tasks,1):
            try:
                results.append(task.result())
            except Exception as error:
                errors.append((records[i-1]['data_dir'], str(error)[:120]))
            if i % 10 == 0 or i == len(records):
                print('Captured',i,'of',len(records),'errors',len(errors),flush=True)
    if errors:
        raise ValueError(errors[:12])
    summary = dict(books=len(results), pages=sum(v['pages'] for v in results))
    save(root / 'inventory.json',dict(source=str(base),books=results, skipped=dict(skipped), counts=summary))
    print(summary)


def pdf_key(sha):
    return f'deci/course-sources/v1/{sha}.pdf'


def missing_object(error):
    cause = error.unwrap() if hasattr(error, 'unwrap') else error
    return getattr(cause, 'code', '') == 'NoSuchKey' or getattr(cause, 'status_code', 0) == 404


def private_copy(store, path, sha, size):
    """A public-read bucket must never determine the permissions of original PDFs."""
    oss, client = store.oss, store.client
    params = dict(bucket=store.bucket, key=pdf_key(sha))
    try:
        head = client.head_object(oss.HeadObjectRequest(**params))
    except Exception as exc:
        if not missing_object(exc):
            raise
        with path.open('rb') as stream:
            expected = b64encode(file_digest(stream, 'md5').digest()).decode()
            stream.seek(0)
            client.put_object(oss.PutObjectRequest(**params, body=stream,
                              content_length=size, content_md5=expected, content_type='application/pdf',
                              cache_control='no-store', object_acl='private', forbid_overwrite=True))
        head = client.head_object(oss.HeadObjectRequest(**params))
    acl = client.get_object_acl(oss.GetObjectAclRequest(**params)).acl
    if acl != 'private' or head.content_length != size:
        raise ValueError('Invalid PDF permissions or object size')
    data = client.get_object(oss.GetObjectRequest(**params))
    h = sha256()
    with data.body as stream:
        for chunk in stream.iter_bytes():
            h.update(chunk)
    if h.hexdigest() != sha:
        raise ValueError('OSS PDF content hash mismatch')
    return dict(sha256=sha, bytes=size, oss_key=params['key'], acl=acl, etag=head.etag)


def archive_one(store, folder):
    record = json.loads((folder/'source.json').read_bytes())
    path = Path(record['source'])
    sha = record['sha256']
    if checksum(path) != sha or path.stat().st_size != record['bytes']:
        raise ValueError(f'PDF changed {folder.name}')
    for attempt in range(4):
        try:
            result = private_copy(store, path, sha, record['bytes'])
            save(folder/'original.json', result)
            return result
        except ValueError:
            raise
        except Exception as error:
            if attempt == 3:
                raise RuntimeError(f'{folder.name} {type(error).__name__}') from None
            sleep(2**attempt)


# These files have opaque names. The volume was checked on each front cover.
COVER_VOLUMES = {
    '8cabda647bd3767c93521673ee9c8401f41574125ba83720d3910084ee69effb': '下册',  # 人教大同版四年级
    '8c3559961858d6a23594a4e682c9e1d391c96bb424f791fe7923b8cc42d9437a': '下册',
    '2ef1bc1eef948929e5473b5ac13a1255716eb8dcbbbdf34cb6c76eb61530cff7': '下册',
}


def identify(r):
    parts = r['relative']
    stage, filename = parts[0], parts[-1]
    if stage not in STAGES or len(parts) != (3 if stage == '高中' else 4):
        raise ValueError(f'Unrecognised source path {parts}')
    grade = None
    if stage != '高中':
        if not re.fullmatch('[一二三四五六七八九]年级', parts[1]):
            raise ValueError('Unknown grade')
        grade = '一二三四五六七八九'.index(parts[1][0])+1
        if (grade <= 6) != (stage == '小学'):
            raise ValueError('Check grade against stage')
        if grade == 3 and parts[2]=='北京版':
            raise ValueError('Excluded edition')
    pattern = '(?:选择性)?必修第[一二三四]册' if grade is None else '[上下全](?:一)?册'
    matches = re.findall(pattern, filename)
    volume = COVER_VOLUMES.get(r['sha256']) or (matches[0] if len(matches)==1 else '')
    if not volume or r['publisher'] != parts[-2]:
        raise ValueError(f'Check publisher and volume {filename}')
    title = r['publisher'] + ('高中英语' if grade is None else '英语'+parts[1]) + volume
    return title, dict(stage=stage, grade=grade, publisher=r['publisher'], volume=volume)


def evidence(r, root):
    folder = root / r['data_dir']
    if not re.fullmatch('[a-f0-9]{64}',r['sha256']) or r['data_dir'] != r['sha256'][:16]:
        raise ValueError('Invalid source identity')
    if (r['schema'] != SCHEMA or r['review_state'] != PENDING
            or json.loads((folder/'source.json').read_bytes()) != r
            or checksum(folder/'pages.json') != r['pages_sha256']
            or checksum(folder/'cover.png') != r['cover_sha256']):
        raise ValueError('Changed source evidence')
    rows = json.loads((folder/'pages.json').read_bytes())
    if not rows or [p['file_page'] for p in rows] != list(range(1, r['pages']+1)):
        raise ValueError('Missing or duplicate PDF pages')
    return rows


def bundle(r, root):
    rows = evidence(r, root)
    title, meta = identify(r)
    ed = 'pdf-'+r['sha256']
    source = ed+'/book'
    manifest = dict(meta, source_review=PENDING, schema=SCHEMA, pages=r['pages'],
                    pdf_sha256=r['sha256'], cover_sha256=r['cover_sha256'],
                    text_pages=r['text_pages'], page_warnings=r['warnings'], blank_candidates=r['blanks'],
                    glossary_candidates=r['glossary_candidates'], repaired=r['repaired'],
                    pages_sha256=r['pages_sha256'])
    info = dict(filename=r['relative'][-1], relative=r['relative'], usage='pdf_review',
                publisher=r['publisher'], bytes=r['bytes'], sha256=r['sha256'])
    package = digest([manifest,info,title])
    refs, pages = [], []
    for p in rows:
        n = p['file_page']
        ref = ed+f'/page-{n:03}'
        locator = {k:v for k,v in p.items() if k!='text'}
        locator['text_sha256'] = sha256(p['text'].encode()).hexdigest()
        refs.append((ref,source,n,None,encode(locator)))
        state = 'layout_review_pending' if p['text'].strip() else 'image_only'
        pages.append((ref,ed,None,'original_pdf',p['text'],state))
    return (ed,title,'',package,encode(manifest)),(source,ed,r['sha256'],encode(info)),refs,pages


def validate_base(base, r):
    path = Path(r['source']).resolve()
    identify(r)
    if (tuple(r['relative']) != path.relative_to(base).parts or path != base.joinpath(*r['relative']).resolve() or not path.is_relative_to(base)
            or path.suffix.lower() != '.pdf' or path.stat().st_size != r['bytes']
            or checksum(path) != r['sha256']):
        raise ValueError(f'File changed {r["data_dir"]}')


def check_source(db, data):
    book, src, refs, pages = data
    ed = book[0]
    actual = db.exec_driver_sql(
        'SELECT id,title,isbn,package_sha256,manifest_json FROM deci_course_edition WHERE id=%s',(ed,)).one()
    if tuple(actual) != book:
        raise ValueError(f'Edition mismatch {ed}')
    result = db.exec_driver_sql(
        'SELECT id,edition_id,file_sha256,metadata_json FROM deci_content_source WHERE file_sha256=%s',
        (src[2],)).one()
    obj = json.loads(result[3])
    attachment = obj.pop('archive',None)
    obj.pop('ocr_digest',None)
    if (tuple(result[:3]) != src[:3] or obj != json.loads(src[3])
            or attachment and (attachment['sha256'] != src[2] or attachment['bytes'] != obj['bytes']
                               or attachment['acl'] != 'private' or attachment['oss_key'] != pdf_key(src[2]))):
        raise ValueError(f'Source mismatch {ed}')
    # Compare both the page text and the complete physical locator by their binary hashes.
    actual = db.exec_driver_sql("""SELECT e.id,e.file_page,e.printed_label,p.unit_id,p.section,p.review_state,
        SHA2(e.locator_json,256),SHA2(p.text_layer,256)
        FROM deci_content_evidence e JOIN deci_course_source_page p ON p.evidence_id=e.id
        WHERE e.source_id=%s AND p.edition_id=%s ORDER BY e.file_page""",(src[0],ed)).all()
    expected = [(e[0],e[2],e[3],p[2],p[3],p[5],sha256(e[4].encode()).hexdigest(),
                 sha256(p[4].encode()).hexdigest()) for e,p in zip(refs,pages,strict=True)]
    if actual != expected:
        raise ValueError(f'Page readback mismatch {ed}')
    checks = db.exec_driver_sql("""SELECT
        (SELECT COUNT(*) FROM deci_course_source_page WHERE edition_id=%s),
        (SELECT COUNT(*) FROM deci_content_evidence WHERE source_id=%s),
        (SELECT COUNT(*) FROM deci_course_unit WHERE edition_id=%s),
        (SELECT COUNT(*) FROM deci_learning_target WHERE edition_id=%s),
        (SELECT COUNT(*) FROM deci_course_review_item WHERE edition_id=%s)""",
        (ed,src[0],ed,ed,ed)).one()
    if tuple(checks) != (len(pages),len(pages),0,0,0):
        raise ValueError('Pending source has unexpected inventory or training data')
    return attachment


def register(db, data, action, ocr=None):
    if action not in ('apply', 'preview', 'verify'):
        raise ValueError('Unknown registration action')
    book, src, refs, pages = data
    if db.exec_driver_sql('SELECT DATABASE()').scalar()!='deci':
        raise ValueError('Expected deci')
    if action != 'verify':
        db.exec_driver_sql('SELECT id FROM deci_course_write_lock WHERE id=1 FOR UPDATE').one()
    prior = db.exec_driver_sql('SELECT edition_id FROM deci_content_source WHERE file_sha256=%s',
                               (src[2],)).scalar_one_or_none()
    if prior:
        if prior != book[0]:
            return 'already_imported'
        meta = json.loads(db.exec_driver_sql('SELECT metadata_json FROM deci_content_source WHERE id=%s',
                                             (src[0],)).scalar_one())
        if 'ocr_digest' in meta:
            if ocr is None or meta['ocr_digest'] != digest(ocr):
                raise ValueError('The stored OCR has changed')
            data = enrich(data,ocr)
        check_source(db,data)
        return 'verified_existing'
    if action == 'verify':
        raise ValueError(f'Missing PDF {book[0]}')
    db.exec_driver_sql('INSERT INTO deci_course_edition (id,title,isbn,package_sha256,manifest_json) VALUES (%s,%s,%s,%s,%s)',book)
    db.exec_driver_sql('INSERT INTO deci_content_source (id,edition_id,file_sha256,metadata_json) VALUES (%s,%s,%s,%s)',src)
    db.exec_driver_sql("""INSERT INTO deci_content_evidence
        (id,source_id,file_page,printed_label,locator_json) VALUES (%s,%s,%s,%s,%s)""",refs)
    db.exec_driver_sql("""INSERT INTO deci_course_source_page
        (evidence_id,edition_id,unit_id,section,text_layer,review_state) VALUES (%s,%s,%s,%s,%s,%s)""",pages)
    check_source(db,data)
    return 'inserted' if action == 'apply' else 'rolled_back'


def run_import(engine, base, root, action, only=None):
    books = json.loads((root/'inventory.json').read_bytes())['books']
    if not books or len({r['sha256'] for r in books}) != len(books):
        raise ValueError('Empty or duplicate batch')
    chosen = [r for r in books if not only or r['data_dir'] in only]
    if not chosen or only and len(chosen) != len(only):
        raise ValueError('Check book selection')
    totals = Counter()
    for i, r in enumerate(chosen,1):
        validate_base(base, r)
        data = bundle(r, root)
        ocr = verified_ocr(root,r)
        with engine.connect() as db:
            transaction = db.begin()
            state = register(db, data, action, ocr)
            if action == 'apply':
                transaction.commit()
            else:
                transaction.rollback()
        totals[state] += 1
        totals['pages'] += r['pages']
        if i % 20 == 0 or i == len(chosen):
            print(i, 'of',len(chosen),dict(totals),flush=True)
    return totals


def needs_ocr(page, record):
    """Ignore running codes, repeated watermarks and isolated grammar labels."""
    if page['blank_render']:
        return False
    words = re.findall(r'(?<![a-zA-Z0-9])[a-zA-Z]{2,}(?![a-zA-Z0-9])',page['text'].lower())
    vocabulary = set(words).difference({'au','adj','adv','prep','conj','vi','vt','pl','pron','unit','lesson','module','page'})
    return (record['text_pages'] < 10 or page['suspicious_text'] or len(vocabulary)<4)


def ocr_pages(pages, record):
    return [p['file_page'] for p in pages if needs_ocr(p, record)]


def verified_ocr(root, record):
    folder = root / record['data_dir']
    path = folder/'ocr-index.json'
    if not path.is_file():
        return {}
    index = json.loads(path.read_bytes())
    pages = evidence(record, root)
    if index['source'] != record['sha256'] or index['pages'] != ocr_pages(pages, record):
        raise ValueError('OCR index mismatch')
    result = {}
    for number in index['pages']:
        data = json.loads((folder/f'ocr-{number:03}.json').read_bytes())
        if (data['source'] != record['sha256'] or data['file_page'] != number
                or not 1 <= number <= record['pages'] or data['review_state'] != 'pending'
                or data.get('engine') != 'RapidOCR' or data['width'] <= 0 or data['height'] <= 0 or not isinstance(data['lines'],list)):
            raise ValueError('OCR source mismatch')
        for box,text,confidence in data['lines']:
            if (len(box)!=4 or not isinstance(text,str) or not 0<=confidence<=1
                    or any(not 0<=x<=data['width'] or not 0<=y<=data['height'] for x,y in box)):
                raise ValueError('Invalid OCR coordinates or confidence')
        result[number] = data
    return result


def enrich(data, ocr):
    book, src, refs, pages = data
    updated = []
    for key,sid,n,label,raw in refs:
        if n in ocr:
            raw = encode(dict(json.loads(raw),ocr=ocr[n]))
        updated.append((key,sid,n,label,raw))
    return book,src,updated,pages


def attachment(store, folder, record):
    receipt = folder/'original.json'
    if not receipt.exists():
        return None
    info = json.loads(receipt.read_bytes())
    key = pdf_key(record['sha256'])
    params = dict(bucket=store.bucket,key=key)
    head = store.client.head_object(store.oss.HeadObjectRequest(**params))
    acl = store.client.get_object_acl(store.oss.GetObjectAclRequest(**params)).acl
    if (head.content_length != record['bytes'] or acl != 'private' or
            info != dict(bytes=record['bytes'],sha256=record['sha256'],oss_key=key,acl=acl,etag=head.etag)):
        raise ValueError('Check OSS receipt against private original')
    return info


def existing_ocr(db, data, ocr, applied):
    """An expanded OCR run may add pages but must reproduce all earlier evidence."""
    if not applied:
        return {}
    if applied == digest(ocr):
        return ocr
    rows = db.exec_driver_sql("""SELECT file_page FROM deci_content_evidence
        WHERE source_id=%s AND JSON_CONTAINS_PATH(locator_json,'one','$.ocr')=1""",
        (data[1][0],)).all()
    prior = {n: ocr[n] for (n,) in rows if n in ocr}
    if len(prior) != len(rows) or digest(prior) != applied:
        raise ValueError('Mismatched OCR evidence')
    return prior


def bind(db, data, ocr, archive, completed, verify):
    if db.exec_driver_sql("SELECT DATABASE()").scalar() != 'deci':
        raise ValueError('Expected deci')
    if not verify:
        db.exec_driver_sql('SELECT id FROM deci_course_write_lock WHERE id=1 FOR UPDATE').one()
    book, src, refs, pages = data
    current = db.exec_driver_sql('SELECT metadata_json FROM deci_content_source WHERE id=%s',
                                 (src[0],)).scalar_one()
    meta = json.loads(current)
    applied = meta.pop('ocr_digest',None)
    previous = meta.pop('archive',None)
    if (meta != json.loads(src[3]) or (previous and previous != archive)
            or (applied and not completed)):
        raise ValueError('Mismatched OCR index or archive')
    stored = existing_ocr(db,data,ocr,applied)
    prior = enrich(data,stored) if applied else data
    if verify and (not completed or not previous or applied != digest(ocr)):
        raise ValueError(f'Incomplete archive or OCR {book[0]}')
    check_source(db,prior)
    if verify:
        return
    if completed and applied != digest(ocr):
        enhanced = enrich(data,ocr)
        changed = [row for row in enhanced[2] if row[2] in ocr and row[2] not in stored]
        for offset in range(0,len(changed),12):
            block = changed[offset:offset+12]
            params = [v for r in block for v in (r[0],r[4])]
            cases = ' '.join('WHEN %s THEN %s' for _ in block)
            marks = ','.join('%s' for _ in block)
            result = db.exec_driver_sql(f"""UPDATE deci_content_evidence SET locator_json=CASE id {cases} END
                WHERE source_id=%s AND id IN ({marks})""",tuple(params+[src[0]]+[r[0] for r in block]))
            if result.rowcount != len(block):
                raise ValueError('Bad OCR update count')
        prior = enhanced
    if archive:
        meta['archive'] = archive
    if completed:
        meta['ocr_digest'] = digest(ocr)
    if encode(meta)!=current:
        result = db.exec_driver_sql('UPDATE deci_content_source SET metadata_json=%s WHERE id=%s AND metadata_json=%s',
                                    (encode(meta),src[0],current))
        if result.rowcount != 1:
            raise ValueError('Unexpected source change')
        if check_source(db, prior) != archive:
            raise ValueError('Source attachment readback failed')


def process_files(engine, config, base, root, action, workers, only):
    from concurrent.futures import ThreadPoolExecutor
    from deci.course_oss import CourseOSS
    store = CourseOSS(config)
    books = json.loads((root/'inventory.json').read_bytes())['books']
    if only:
        books = [r for r in books if r['data_dir'] in only]
        if len(books)!=len(only):
            raise ValueError('Check --only selection')
    if not books or len({r['sha256'] for r in books}) != len(books):
        raise ValueError('Duplicate or empty source catalogue')
    def archive(r):
        folder = root/r['data_dir']
        validate_base(base,r)
        evidence(r,root)
        if action=='archive' and not (folder/'original.json').exists():
            archive_one(store,folder)
        return attachment(store,folder,r)
    summary = Counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i,(r,info) in enumerate(zip(books,pool.map(archive,books),strict=True),1):
            ready = (root/r['data_dir']/'ocr-index.json').is_file()
            if info or ready or action=='audit':
                data = bundle(r,root)
                ocr = verified_ocr(root,r) if ready else {}
                with engine.begin() as db:
                    bind(db,data,ocr,info,ready,action=='audit')
                summary['files'] += bool(info)
                summary['complete_ocr'] += ready
                summary['ocr_pages'] += len(ocr)
                summary['lines'] += sum(len(row['lines']) for row in ocr.values())
                summary['pages'] += len(data[3])
            if i%20==0 or i==len(books):
                print(i,'of',len(books),dict(summary),flush=True)
    return summary



GLOSSARY = re.compile(
    r'word(?:s)?(?:list|bank|andphrases|byunit|inalphabeticalorder)|vocabular[yv]|glossary|'
    r'词汇表|单词表|词语表|词汇与|词汇索引|词汇总表|生词表|单词和短语',re.I)


def review_pages(record, pages, ocr):
    """Index likely glossary pages and extraction risks, without interpreting meanings."""
    for p in pages:
        n = p['file_page']
        scan = ocr.get(n)
        lines = scan['lines'] if scan else []
        uncertain = [i for i,(_,_,score) in enumerate(lines,1) if score < .9]
        risks = [key for key in ('warning','suspicious_text','blank_render') if p[key]]
        if scan and not lines:
            risks.append('empty_ocr')
        if uncertain:
            risks.append('low_confidence')
        text = p['text']+'\n'+'\n'.join(t for _,t,_ in lines)
        compact = re.sub(r'\s+', '', text)
        cues = []
        if GLOSSARY.search(compact):
            cues.append('heading')
        if n >= .6*len(pages):
            if len(re.findall(r'(?:\b(?:adv|adj|vt|vi|n|v|prep|pron|conj)\.|/[^/\n]{1,32}/)',text))>=5:
                cues.append('grammar')
            if (len(re.findall('[一-龥]',text))>=12 and
                    len(set(re.findall('[a-zA-Z]{2,}',text.lower())))>=10):
                cues.append('bilingual')
        yield dict(file_page=n, risks=risks, cues=cues, ocr_lines=len(lines),
                   review_lines=uncertain)


def review_index(base, root):
    catalog = json.loads((root/'inventory.json').read_bytes())['books']
    results = []
    for r in catalog:
        validate_base(base,r)
        pages = evidence(r,root)
        if not (root/r['data_dir']/'ocr-index.json').exists():
            raise ValueError('Complete OCR before assembling the review index')
        ocr = verified_ocr(root,r)
        checks = list(review_pages(r,pages,ocr))
        results.append(dict(edition='pdf-'+r['sha256'],title=identify(r)[0],relative=r['relative'],
                            pages_sha256=r['pages_sha256'],ocr_digest=digest(ocr),
                            state=PENDING, pages=checks))
    if not results or len(set(r['edition'] for r in results))!=len(results):
        raise ValueError('Check review index inventory')
    save(root/'review-index.json',dict(schema='deci.pdf-review.v1',books=results))
    print('Indexed',len(results),'PDFs',sum(len(r['pages']) for r in results),'pages',
          sum(not any(p['cues'] for p in r['pages']) for r in results),'without a glossary hint')


def main():
    from tools.import_primary_batch import engine_for
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base',type=Path)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--mysql-config',type=Path,default=ROOT/'instance/deci.ini')
    parser.add_argument('--action', choices=['prepare','preview','apply','verify','archive','attach','audit','queue'], default='prepare')
    parser.add_argument('--only', nargs='+')
    args = parser.parse_args()
    if args.action == 'queue':
        if args.only:
            parser.error('The review index covers a complete batch')
        review_index(args.base.resolve(),args.root.resolve())
        return
    engine = engine_for(args.mysql_config)
    try:
        if args.action == 'prepare':
            prepare(engine,args.base.resolve(),args.root.resolve(),args.workers)
        elif args.action in ('archive','attach','audit'):
            process_files(engine,args.mysql_config,args.base.resolve(),args.root.resolve(),
                          args.action,args.workers,args.only)
        else:
            run_import(engine,args.base.resolve(),args.root.resolve(),args.action,args.only)
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()
