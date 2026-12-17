"""Build page-bound glossary proposals. Nothing here writes a teaching or release table."""
import argparse
from collections import Counter
import csv
from functools import lru_cache
import json
from pathlib import Path
import re
import sys
from unicodedata import normalize

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.import_primary_batch import engine_for
from tools.intake_textbooks import (
    bundle, check_source, digest, encode, enrich, review_pages, validate_base, verified_ocr,
)

VERSION = 'deci.glossary-preview.v1'
HAN = re.compile('[一-龥]')
ROLE = r'(?:adv|adj|n|pron|num|prep|conj|int|interj|modal|aux|art|vt|vi|v|abbr|pl|det|phr)\.'
POS = re.compile(r'(?<![a-zA-Z])'+ROLE+r'(?:\s*(?:&|/|,|、|和)\s*'+ROLE+r')*')
HEAD = re.compile(r"[A-Za-z]+(?:[’' -][A-Za-z]+){0,6}")
PHONE = re.compile(r'/[^/一-龥]{1,52}/|\[[^\]一-龥]{1,52}\]')
REF = re.compile(r'\s*(?:\((?:[Pp]\.?\s*)?\d{1,3}\)|[Pp]\.?\s*\d{1,3}|\s+\d{1,3})\s*$')


def compact(s):
    return ' '.join(normalize('NFKC',s).split())


def proposal(raw):
    # Keep the full printed tail, including further parts of speech and senses.
    line = compact(raw)
    m = HAN.search(line)
    if not m or len(line)>145:
        return
    left = line[:m.start()].strip(' *△▲☆★◆◇●○•▽')
    left = re.sub(r'(?:\.{2,}|⋯|·{2,}|…|\s)+$','',left)
    phone = PHONE.search(left)
    pos = POS.search(left,phone.end() if phone else 0)
    head = left[:phone.start() if phone else pos.start() if pos else len(left)].strip(' *')
    if (not HEAD.fullmatch(head) or len(head)<2 or len(head)>50 or
            re.match(r'(?i)^(?:unit|module|task|lesson|page|appendix|part|step|revise|vocabulary|words? list)\b',head)):
        return
    tail = left[phone.end() if phone else len(head):].strip(' *')
    if pos:
        if tail!=pos.group():
            return
    elif tail:
        return
    gloss = REF.sub('',line[m.start():])
    if any(len(t)>=18 or re.fullmatch(r'([a-zA-Z]{3,})\1',t) for t in head.split()):
        return
    if not gloss or len(gloss)>58 or re.search(r'[。!?！？]|[a-zA-Z]{3,}',POS.sub('',gloss)):
        return
    risks = []
    if not pos:
        risks.append('check_pos')
    if re.search(r'[;、,]|'+ROLE,gloss) or pos and ('/' in pos.group() or '&' in pos.group()):
        risks.append('check_senses')
    if gloss.endswith((',', ';','、','...','-','(',':')) or gloss.count('(')!=gloss.count(')'):
        risks.append('check_continuation')
    if re.search(r'\d',gloss):
        risks.append('check_reference')
    if phone:
        risks.append('verify_pronunciation')
    if re.search('[\ue000-\uf8ff\U000f0000-\U0010ffff�]',raw):
        risks.append('font_encoding')
    return dict(en=head,pronunciation=phone.group() if phone else '',pos=pos.group() if pos else '',
                gloss=gloss,raw=raw,flags=risks)


def native(text):
    for n,line in enumerate(text.splitlines(),1):
        # Keep offsets in the unmodified PDF text layer, even on multi-column pages.
        for cell in re.finditer(r'\S+(?:[^\S\r\n]\S+)*',line):
            raw = cell.group()
            parts = [raw]
            if not HAN.search(raw) and not re.search(r'[?!。]',raw):
                right = line[cell.end():]
                match = re.match(r'\s+([^\s].*?)(?=\s{2,}|$|\s+$)',right)
                if match and HAN.search(match[1]) and (HAN.match(compact(match[1])) or POS.match(compact(match[1])) or PHONE.match(compact(match[1]))):
                    parts.append(raw+match.group())
            for phrase in parts:
                row = proposal(phrase)
                if row:
                    row.update(layer='text',line=n,start=cell.start(),end=cell.start()+len(phrase))
                    yield row


def recognized(scan):
    boxes = []
    for i,(quad,text,score) in enumerate(scan.get('lines',[]),1):
        x,y = zip(*quad)
        boxes.append((min(x),max(x),(max(y)+min(y))/2,max(1,max(y)-min(y)),text,score,i))
    used = set()
    for left,right,y,h,raw,score,i in sorted(boxes,key=lambda b:(b[2],b[0])):
        row = proposal(raw)
        refs = [i]
        if not row and not HAN.search(raw) and re.search('[A-Za-z]',raw):
            # Never use the next OCR row merely because it follows in the stream.
            choices = sorted(b for b in boxes if b[6]!=i and b[0]>=right-.2*h
                             and b[0]-right<min(8*h,.20*scan['width']) and abs(b[2]-y)<.42*min(h,b[3]))
            if not choices:
                continue
            x,_,_,_,gloss,certainty,j = choices[0]
            if j in used or not HAN.search(gloss) or proposal(gloss):
                continue
            row = proposal(raw+' '+gloss)
            if row:
                used.add(j)
                refs.append(j)
                row['flags'].append('verify_pair')
                score = min(score,certainty)
        if row:
            row.update(layer='ocr',lines=refs,score=score)
            row['flags'].append('verify_image')
            if score < .94:
                row['flags'].append('low_confidence')
            yield row


def candidates(text,scan,*,definitions=False):
    # Avoid treating an OCR retry as a second occurrence of a printed entry.
    a,b = list(native(text)),list(recognized(scan))
    if definitions:
        # English definitions often wrap to a new line immediately before Chinese.
        # Do not interpret the tail of a definition as a bilingual headword.
        a,b = ([r for r in group if r['pronunciation'] and r['pos']] for group in (a,b))
    selected = b if len(b)>len(a) else a
    if len({row['en'].casefold() for row in selected})<3:
        return []
    for row in selected:
        row['flags'].append('check_full_entry')
    return selected


def rescan_job(job):
    """Read raster glyphs independently when the embedded typeface has no usable map."""
    import numpy as np
    import pypdfium2 as pdfium
    from tools.intake_textbooks import save
    from rapidocr_onnxruntime import RapidOCR
    global _engine
    if _engine is None:
        _engine = RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1)
    book,root,numbers = job
    with pdfium.PdfDocument(book['source']) as doc:
        for n in numbers:
            dest = root/book['data_dir']/f'glossary-ocr-{n:03}.json'
            if dest.exists():
                continue
            page = doc[n-1]
            raster = page.render(scale=1700/page.get_width())
            image = np.ascontiguousarray(raster.to_numpy()[:,:,:3])
            lines,_ = _engine(image)
            save(dest,dict(file_page=n,source=book['sha256'],engine='PDFium-RapidOCR',
                           width=raster.width,height=raster.height,lines=lines or [],review_state='pending'))
            page.close()
    return len(numbers)


_engine = None


def overprinted(text):
    return len(HAN.findall(text))>=12 and len(re.findall(r'\b([a-zA-Z]{3,})\1\b',text))>=7


def rescan(base,root):
    from concurrent.futures import ProcessPoolExecutor
    jobs = []
    for r in json.loads((root/'inventory.json').read_bytes())['books']:
        validate_base(base,r)
        scanned = verified_ocr(root,r)
        wanted = []
        for n,p in enumerate(bundle(r,root)[3],1):
            t = compact(p[4])
            garbled = len(HAN.findall(t))<8 and (len(POS.findall(t))>=6 or t.count('/')>=24)
            if n not in scanned and n>=r['pages']*.62 and (garbled or overprinted(t)):
                wanted.append(n)
        if wanted:
            jobs.extend((r,root,wanted[i:i+4]) for i in range(0,len(wanted),4))
    print('Raster checks',sum(len(j[2]) for j in jobs),flush=True)
    with ProcessPoolExecutor(max_workers=3) as pool:
        print('Checked',sum(pool.map(rescan_job,jobs)))


# These primary glossaries print a right-aligned page reference after each
# entry. The flattened text layer interleaves the left and right columns.
PAGE_NUMBER = re.compile(r'p\.\s*(\d{1,3})')
DIVIDER = re.compile(r'(?:Unit\s*\d+|[·\s]*[A-Z][·\s]*)')
COLUMN_HEAD = re.compile(r"[A-Za-zü][A-Za-zü’' ./()-]{0,66}[A-Za-zü)’.!?]")
COLUMN_PHONE = re.compile(r'(?<!\S)/[^/一-龥]{1,52}/(?:[; ]+/[^/一-龥]{1,52}/)*')


def split_printed_entry(value):
    """Split the printed forms only. Keep annotations, ellipses and all readings."""
    value = re.sub(r'\s*-\s*', '-', value)
    value = re.sub(r"\s+’\s*", "’", value)
    value = re.sub(r'\(\s+|\s+\)', lambda m: m[0].strip(), value)
    value = value.replace('*', ' ').strip()
    value = re.sub(r'\s+', ' ', value)
    start = re.search(r'[（一-龥…]', value)
    if not start:
        return
    left, gloss = value[:start.start()].strip(), value[start.start():].strip()
    phone = COLUMN_PHONE.search(left)
    head = (left[:phone.start()] if phone else left).strip()
    if (not COLUMN_HEAD.fullmatch(head) or head.count('(') != head.count(')') or
            not HAN.search(gloss) or (phone and left[phone.end():].strip()) or
            gloss.count('（') != gloss.count('）') or
            re.search(r'[A-Za-z]{2,}', re.sub('（[^（）]*）', '', gloss))):
        return
    gloss = re.sub(r'(?<=[一-龥，；、（）…])\s+(?=[一-龥，；、（）…])', '', gloss)
    gloss = re.sub(r'（\s*(\d+)\s*）', r'（\1）', gloss)
    return head, gloss, phone.group() if phone else ''


def column_entries(spans, width, confirmed_pairs=None):
    """Retain the original boxes and reference for every complete printed entry."""
    carry = []
    for column in range(2):
        cells = [s for s in spans if (s['bbox'][0] >= width * .49) == column]
        lines = []
        for cell in sorted(cells, key=lambda s: s['origin'][1]):
            if not lines or cell['origin'][1] - lines[-1][0]['origin'][1] > 3:
                lines.append([])
            lines[-1].append(cell)
        group, previous = [], None
        for line in lines:
            line.sort(key=lambda s: s['bbox'][0])
            text = ' '.join(s['text'].strip() for s in line)
            if DIVIDER.fullmatch(text) or re.search(r'Appendix|Vocabulary|黑体词|义务教育英语|词汇表', text):
                group, previous, carry = [], None, []
                continue
            ref = PAGE_NUMBER.fullmatch(line[-1]['text'].strip())
            group.append(line)
            if not ref:
                continue
            rows, group, prior, previous = group, [], previous, None
            cross, carry = carry, []
            if (len(rows) > 4 or any(PAGE_NUMBER.search(s['text']) for s in line[:-1])
                    or any(after[0]['origin'][1] - before[0]['origin'][1] > 26
                           for before, after in zip(rows, rows[1:]))):
                continue
            pieces = [s for row in rows for s in row]
            fragment = ''.join(s['text'] for s in pieces[:-1])
            if cross and '）' in fragment and not re.search('[A-Za-z]', fragment):
                rows = cross + rows
                pieces = [s for row in rows for s in row]
            else:
                cross = []
            raw = '\n'.join(' '.join(s['text'].strip() for s in row) for row in rows)
            value = ' '.join(s['text'].strip() for s in pieces[:-1])
            carried = re.match(r'（\s*([2-9])\s*）', value)
            if carried:
                if (not prior or int(carried[1]) != prior[0]+1 or
                        not 0 < pieces[0]['origin'][1] - prior[2] < 26):
                    continue
                value = prior[1]['en'] + ' ' + value
            split = split_printed_entry(value)
            if not split:
                continue
            head, gloss, phone = split
            flags = ['check_pos', 'check_full_entry', 'verify_columns', 'check_reference']
            if cross:
                if (head, gloss, int(ref[1])) not in (confirmed_pairs or {}):
                    continue
                flags.append('verify_column_break')
            if re.search('[；，、]|^（[0-9]', gloss):
                flags.append('check_senses')
            if re.search(r'[/()]', head):
                flags.append('check_variants')
            if head.endswith(('.', '!', '?')):
                flags.append('check_expression')
            if phone:
                flags.append('verify_pronunciation')
            if len(rows) > 1:
                flags.append('check_continuation')
            row = dict(layer='pdf_boxes', column=column+1, raw=raw, en=head, pos='', gloss=gloss,
                       pronunciation=phone, printed_reference=int(ref[1]),
                       boxes=[dict(text=s['text'], bbox=list(s['bbox'])) for s in pieces], flags=flags)
            if cross:
                row['column'] = 1
                row['end_column'] = 2
                row['parallel_page'] = confirmed_pairs[head, gloss, int(ref[1])]
            if carried:
                flags.append('verify_headword_above')
                row['headword_boxes'] = prior[1]['boxes']
                previous = (int(carried[1]), prior[1], line[0]['origin'][1])
            elif gloss.startswith('（1）'):
                previous = (1, row, line[0]['origin'][1])
            yield row
        # Never infer across columns from position alone. Require the same
        # headword, complete gloss and printed reference on another page.
        if column == 0:
            tail = [line for line in group if line[0]['origin'][1] < width * 1.33]
            value = ''.join(s['text'] for line in tail for s in line)
            if 0 < len(tail) <= 3 and value.count('（') == value.count('）') + 1:
                carry = tail


def primary_columns(book, pages):
    if (book['relative'][0] != '小学' or book['publisher'] not in ('人教版（苗兴伟）', '人教大同版')
            or book['relative'][1] not in ('四年级', '五年级', '六年级')):
        return {}
    import pymupdf
    result, parallel = {}, {}
    with pymupdf.open(book['source']) as source:
        for page in pages:
            n = page['file_page']
            if n < len(pages)*.7 or len(PAGE_NUMBER.findall(page['text'])) < 5:
                continue
            pdf_page = source[n-1]
            layout = pdf_page.get_text('dict', flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
            spans = [s for block in layout['blocks'] for line in block.get('lines', [])
                     for s in line['spans'] if s['text'].strip()]
            result[n] = list(column_entries(spans, pdf_page.rect.width, parallel))
            for row in result[n]:
                if 'end_column' not in row:
                    parallel[row['en'], row['gloss'], row['printed_reference']] = n
    return result


@lru_cache(maxsize=1)
def glossary_errata():
    by_source = {}
    with Path(__file__).with_name('course_glossary_errata.tsv').open(encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f, delimiter='\t'):
            pages = by_source.setdefault(row['pdf_sha256'], {})
            corrections = pages.setdefault(int(row['file_page']), {})
            lines = row['ocr_lines']
            if lines in corrections or not all(row.values()):
                raise ValueError('Duplicate or incomplete glossary erratum')
            corrections[lines] = (row['raw'], row['headword'], row['gloss'])
    return by_source


def amend_ocr(rows, corrections):
    """Transcribe reviewed page fragments without changing the original OCR or approving them."""
    remaining = corrections.copy()
    for row in rows:
        if row['layer'] != 'ocr':
            continue
        key = ','.join(map(str, row['lines']))
        if key in remaining:
            raw, headword, gloss = remaining.pop(key)
            if raw != row['raw']:
                raise ValueError('Changed OCR text under glossary correction')
            row.update(en=headword, gloss=gloss)
            row['flags'].append('verify_transcript')
            if re.search('[；，、]', gloss) and 'check_senses' not in row['flags']:
                row['flags'].append('check_senses')
    if remaining:
        raise ValueError('Missing OCR lines for glossary correction')


def prepare(base, root, book):
    validate_base(base,book)
    ocr = verified_ocr(root,book)
    if not (root/book['data_dir']/'ocr-index.json').is_file():
        raise ValueError('OCR evidence incomplete')
    data = enrich(bundle(book,root),ocr)
    pages = [dict(json.loads(e[4]),text=p[4]) for e,p in zip(data[2],data[3],strict=True)]
    columns = primary_columns(book, pages)
    corrections = glossary_errata().get(book['sha256'], {}).copy()
    previews = []
    for page,ref in zip(review_pages(book,pages,ocr),data[2],strict=True):
        n = page['file_page']
        path = root/book['data_dir']/f'glossary-ocr-{n:03}.json'
        duplicate_text = overprinted(compact(pages[n-1]['text']))
        if duplicate_text and n>=book['pages']*.62 and n not in ocr and not path.exists():
            raise ValueError('Repeated text layer. Run --rescan first.')
        if not page['cues'] and not path.exists() and n not in columns:
            continue
        scan = ocr.get(n,{})
        if path.exists():
            scan = json.loads(path.read_bytes())
            if (n in ocr or scan['source']!=book['sha256'] or scan['file_page']!=n
                    or scan['engine']!='PDFium-RapidOCR' or scan['review_state']!='pending'
                    or not scan['width']>0 or not scan['height']>0
                    or any(len(box)!=4 or not text or not 0<=score<=1 for box,text,score in scan['lines'])):
                raise ValueError('Raster evidence mismatch')
            page['risks'].append('glyph_map')
        definitions = book['publisher']=='沪外教版' and book['relative'][0]=='高中'
        rows = candidates(pages[n-1]['text'],scan,definitions=definitions)
        revision = VERSION
        if path.exists() and duplicate_text:
            revision += '.overprint'
            rows = candidates('',scan,definitions=definitions)
        elif n in columns:
            revision += '.columns'
            rows = columns[n]
            page['cues'].append('printed_references')
        elif book['publisher']=='人教大同版' and any(
                row['gloss'] in {'单元核心词句表','单元核心词汇表'} for row in rows):
            revision += '.unit_list'
            rows = [row for row in rows if row['gloss'] not in {'单元核心词句表','单元核心词汇表'}]
        if n in corrections:
            edits = corrections.pop(n)
            amend_ocr(rows, edits)
            revision += '.transcript.' + digest(edits)
        body = dict(schema=revision,state='pending',source=book['sha256'],page=n,locator=digest(ref[4]),
                    risks=page['risks'],cues=page['cues'],candidates=rows)
        if path.exists():
            body['raster'] = scan
        if revision!=VERSION:
            body['supersedes'] = digest([VERSION,ref[0],ref[4]])
        previews.append((ref[0],digest([revision,ref[0],ref[4]]),len(rows),encode(body)))
    if corrections:
        raise ValueError('Unmatched glossary page corrections')
    return data,previews


def persist(db,data,previews,apply,verify):
    check_source(db,data)
    if not previews:
        return
    def current():
        return {tuple(r[:2]):tuple(r) for r in db.exec_driver_sql("""SELECT d.evidence_id,d.fingerprint,
            d.candidate_count,d.candidates_json FROM deci_course_glossary_draft d
            JOIN deci_course_source_page p ON p.evidence_id=d.evidence_id WHERE p.edition_id=%s""",(data[0][0],))}
    before = current()
    missing = [r for r in previews if r[:2] not in before]
    if missing and apply:
        db.exec_driver_sql("""INSERT INTO deci_course_glossary_draft
            (evidence_id,fingerprint,candidate_count,candidates_json) VALUES (%s,%s,%s,%s)""",missing)
    if apply or verify:
        after = current() if apply else before
        if any(after.get(r[:2])!=r for r in previews):
            raise ValueError('Missing or changed draft. Do not overwrite.')


def cell(s):
    s = re.sub(r'[\t\r\n]+',' ',str(s))
    return "'"+s if s.lstrip().startswith(('=', '+', '-', '@')) else s


def run(engine,base,root,apply=False,verify=False):
    books = json.loads((root/'inventory.json').read_bytes())['books']
    if not books or len({b['sha256']for b in books})!=len(books):
        raise ValueError('Invalid PDF inventory')
    stats = Counter()
    output = root/'glossary-review.tsv'
    with output.with_suffix('.tmp').open('w',encoding='utf-8-sig',newline='') as out:
        writer = csv.writer(out,delimiter='\t')
        writer.writerow(['教材','文件页','证据编号','来源','原行定位','原文片段','候选词头','原文词性','原文释义段','待核项','版本指纹'])
        for book in books:
            data,proposals = prepare(base,root,book)
            with engine.begin() as db:
                if db.exec_driver_sql('SELECT DATABASE()').scalar()!='deci':
                    raise ValueError('Expected deci')
                persist(db,data,proposals,apply,verify)
            title = data[0][1]
            stats['books']+=1
            stats['pages']+=book['pages']
            stats['candidate_pages']+=len(proposals)
            if not any(n for _,_,n,_ in proposals):
                stats['without_pairs']+=1
                writer.writerow([cell(title),'',data[0][0],'','','','','','','需人工定位词表',book['sha256']])
            for key,fp,n,raw in proposals:
                obj = json.loads(raw)
                stats['entries']+=n
                stats['with_pairs']+=bool(n)
                for row in obj['candidates']:
                    stats[row['layer']]+=1
                    if row['layer']=='pdf_boxes':
                        position = dict(column=row['column'], reference=row['printed_reference'],
                                        boxes=[[round(x,2) for x in s['bbox']] for s in row['boxes']])
                    else:
                        position = row.get('lines') or [row['line'],row['start'],row['end']]
                    writer.writerow(list(map(cell,(title,obj['page'],key,row['layer'],encode(position),row['raw'],
                        row['en'],row['pos'],row['gloss'],','.join(obj['risks']+row['flags']),fp))))
            if stats['books']%40==0:
                print(stats)
    output.with_suffix('.tmp').replace(output)
    print(stats)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base',type=Path)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--mysql-config',type=Path,default=ROOT/'instance/deci.ini')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply',action='store_true')
    mode.add_argument('--verify',action='store_true')
    mode.add_argument('--rescan',action='store_true')
    args = parser.parse_args()
    if args.rescan:
        rescan(args.base.resolve(),args.root)
        sys.exit(0)
    engine = engine_for(args.mysql_config)
    try:
        run(engine,args.base.resolve(),args.root,args.apply,args.verify)
    finally:
        engine.dispose()
