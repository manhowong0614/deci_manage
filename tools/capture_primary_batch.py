"""Extract source-located primary glossary drafts; publication requires reviewed captures."""

import json
from itertools import product
from pathlib import Path
import re
import statistics
import unicodedata

import pymupdf
pymupdf.TOOLS.mupdf_display_errors(False)

ROOT = Path(__file__).resolve().parents[1] / 'instance/textbook-batch-grade3'
RANGES = {
    '011bc241cc8cd9dd': (80,84), '0229690fb2403ec0': (91,93),
    '0ce11014c48a2f72': (94,96), '1c51a6592412c8ef': (92,94),
    '1e67055e1e0b2f6f': (98,100), '1ff52c56c22d1f5b': (88,90),
    '3641977a92d1152d': (91,92), '39a5adbf520ce199': (85,87),
    '415c773bd3ae9ef0': (83,85), '44b53fbc6ff1a9ab': (91,93),
    '4b0e1cb02a99eed7': (81,84), '4df3652b94ad6b12': (73,75),
    '4e497cf02333fa88': (91,92), '5aca94fdfcc680e7': (87,92),
    '6bec61fedb2168aa': (87,92), '75186f78e1160827': (73,75),
    '81a0dd6611bcda8c': (91,97), '84a1d11722d89279': (80,84),
    'a5f798dec06b396e': (91,93), 'bab0d025267da3c6': (92,95),
    'bbf1974e572c8706': (94,96), 'c82b0b372f4b619f': (79,81),
    'd8906c9d92e77170': (79,81), 'f7f30e06bd1161a1': (87,93),
    'fae67ef7d9bf6360': (91,93),
    '404abbfba891ccae': (92,95), 'fd9271b7d6a2b391': (93,95),
    '3c77dd3658e567a7': (82,86), '806f344d0a022de2': (82,86),
}
CJK = re.compile(r'[\u3400-\u9fff]')
OUTLINED_UNITS = {
    '404abbfba891ccae': dict(zip(['hi','this','dog','mouth','bee','nice','orange','number','family','China','shape','gift'],range(1,13))),
    'fd9271b7d6a2b391': dict(zip(['monkey','robot','book','toy','shirt','tail','dining room','cabbage','doctor','school','be made of'],range(1,12))),
}
OCR_RANGES = {
    '0840d2e815f2652a':(80,84), '0974cd2b004cd89e':(106,109),
    '161d691f9ccbe9ee':(89,92), '4cca4b185c53a04d':(89,96),
    '690602d82ea87952':(79,81), '73654052b90d7936':(87,93),
    'b1733de1cbb71859':(80,84), 'b78d852cd37e194a':(92,94),
    'e0c14456b3f4bd64':(81,83), 'e1b54332e2041565':(93,95),
    'e56aebb0036a7e01':(95,97), 'e73564e4e6de6973':(87,90),
    'f42e354e215db979':(104,107),
}
SHIFTED=('3641977a92d1152d','4e497cf02333fa88','81a0dd6611bcda8c','0974cd2b004cd89e','b78d852cd37e194a')


def ocr_lines(folder,number,columns):
    page=json.loads((folder/f'ocr-{number:03}.json').read_text(encoding='utf-8'))
    result=[]
    for col in range(columns):
        groups=[]
        for box,text,confidence in page['lines']:
            x=min(p[0] for p in box);y=sum(p[1] for p in box)/4
            if int(x/(page['width']/columns))!=col:continue
            group=next((g for g in groups if abs(g[0]-y)<11),None)
            if group is None:group=[y,[]];groups.append(group)
            group[1].append((x,text,confidence))
        for y,items in sorted(groups):
            result.append(dict(text=unicodedata.normalize('NFKC',' '.join(x[1] for x in sorted(items))),
                               y=round(y*600/page['width'],2),column=col+1,
                               confidence=round(min(x[2] for x in items),4)))
    return result


def native_lines(page, columns=2):
    result=[]
    for col in range(columns):
        rect=pymupdf.Rect(col*page.rect.width/columns,0,(col+1)*page.rect.width/columns,page.rect.height)
        groups=[]
        for block in page.get_text('dict',clip=rect)['blocks']:
            for line in block.get('lines',[]):
                for span in line['spans']:
                    x,y=span['origin'];text=span['text']
                    # PyMuPDF may include a clipped digit from the preceding column.
                    if col and x < rect.x0 and text.strip().isdigit():
                        continue
                    # Stars, apostrophes and IPA can have different baselines.
                    group=next((g for g in groups if abs(g[0]-y)<3.5),None)
                    if group is None:
                        group=[y,[]];groups.append(group)
                    if not any(abs(x-s[0])<1 and text==s[1] for s in group[1]):
                        group[1].append((x,text))
        for y,spans in sorted(groups):
            line=' '.join(s[1] for s in sorted(spans))
            result.append(dict(text=unicodedata.normalize('NFKC',line).strip(), y=round(y,2),column=col+1))
    return result


# Only consider slashes outside the printed English alternatives as IPA.
# In particular the second salutation in Goodbye!/Bye-bye!/Bye! is text.
PHONETIC = re.compile(
    r"/(?!\s*is\s*/\s*are\b)(?!\s*[A-Za-z'-]+\s+/[^/\u3400-\u9fff]+/)"
    r"([^/!?\u3400-\u9fff]+)/"
)


def primary_forms(term):
    """Return tentative readings. The complete source still needs a paired gloss review."""
    term = re.sub(r"\s*/\s*", "/", term)
    if term == "What colour is it/are they?":
        return ["What colour is it?", "What colour are they?"]
    if re.fullmatch(r"(?:[A-Za-z'-]+!/)+[A-Za-z'-]+!", term):
        return term.split("/")
    alternatives = list(re.finditer(r"[A-Za-z]+(?:'[A-Za-z]+)?(?:/[A-Za-z]+(?:'[A-Za-z]+)?)+", term))
    forms = []
    for choices in product(*(match[0].split('/') for match in alternatives)):
        value = term
        for match, choice in reversed(list(zip(alternatives, choices))):
            value = value[:match.start()] + choice + value[match.end():]
        forms.append(value)
    return forms


def primary_entry(term, zh):
    # The glossary has an English lemma before the first Chinese character.
    if (term, zh.strip()) in (('these this', '的复数形式'), ('those that', '的复数形式')):
        term, singular = term.split()
        zh = singular + ' 的复数形式'
    return primary_forms(term), zh.strip()


def printed_reference(line):
    # A leading "(1)" can be a sense number. Only a trailing "(50)" is a page.
    return (re.search(r'[Pp]\.\s*(\d{1,3})\b',line)
            or re.search(r'[（(](\d{1,3})[)）]\s*$',line))


def record_reference(row, number):
    if row.get('reference_page') not in (None, number):
        row.setdefault('additional_references', []).append(number)
    else:
        row['reference_page'] = number


# Verified wraparound lines on the same PDF page. Never join columns by proximity.
COLUMN_ENDINGS = {
    ('bab0d025267da3c6', 92, 'Mr'): ('(用于男子的姓氏或', '姓名前)先生 p. 8', 8),
    ('bab0d025267da3c6', 93, 'mum'): ('(〈英〉非正式用语;', '〈美〉 mom )妈妈 p. 28', 28),
}


def finish_column(ident, page, row, loc):
    if not row or row['file_page'] != page or loc['column'] != row['column'] + 1:
        return False
    continuation = COLUMN_ENDINGS.get((ident, page, row['term']))
    if not continuation:
        return False
    start, end, reference = continuation
    if row['zh'] != start or loc['text'] != end:
        return False
    row['zh'] += end[:end.index(' p.')]
    record_reference(row, reference)
    row.setdefault('continuations', []).append(dict(
        file_page=page, column=loc['column'], y=loc['y'], raw=end))
    return True


def extract(ident,start,end,ocr=False):
    folder=ROOT/ident
    source=json.loads((folder/'source.json').read_text(encoding='utf-8'))
    rows=[];units={};active=None;last=None;raw=[];pending=None
    alphabetical=ident in ('3c77dd3658e567a7','806f344d0a022de2')
    if alphabetical:active=1
    with pymupdf.open(source['source']) as doc:
        for no in range(start,end+1):
            columns=1 if ident in ('f7f30e06bd1161a1','4cca4b185c53a04d') else 2
            lines=ocr_lines(folder,no,columns) if ocr else native_lines(doc[no-1],columns)
            if ident=='d8906c9d92e77170' and no==81:lines=[line for line in lines if line['y']<160]
            if ident=='690602d82ea87952' and no==81:lines=[line for line in lines if line['y']<250]
            column = None
            for loc in lines:
                if column != loc['column']:
                    column = loc['column']
                    # A continuation across columns needs deliberate transcription.
                    last=None
                    pending=None
                line=re.sub(r'[\x00-\x1f]', '', loc['text']);raw.append(dict(file_page=no,**loc))
                if last is None and rows and finish_column(ident, no, rows[-1], loc):
                    continue
                if alphabetical and last and line.isdigit() and int(line)<90:
                    record_reference(last,int(line))
                    continue
                if last and last['zh'].count('(')>last['zh'].count(')') and ')' in line:
                    tail=re.search(r'(\d{1,2})\s*$',line) if alphabetical else printed_reference(line)
                    if tail:
                        record_reference(last,int(tail[1]))
                        line=line[:tail.start()].strip()
                    last['zh']+=' '+line
                    continue
                compact=re.sub(r'\s+','',line)
                if ident=='e1b54332e2041565' and line.strip().lower()=='numbers':
                    active=9;units.setdefault(9,dict(no=9,title='Numbers',file_page=no));last=None;pending=None;continue
                if line.lower() in ('sentences','entences','sentence','numbers','mbers'):
                    active=None;last=None;pending=None;continue
                unit=re.match(r'^(?:\d+\s+)?(?:Unit\s*)+(\d{1,2})(?:\s|$)',line,re.I)
                if not unit:unit=re.match(r'^(?:Unit)+(\d{1,2})',compact,re.I)
                if re.match(r'^(?:Welcome unit|Starter)',line,re.I) or (ident in SHIFTED and line.strip().lower()=='welcome'):
                    active=1
                    units.setdefault(active,dict(no=active,title=line,file_page=no))
                    last=None;pending=None;continue
                if unit:
                    active=int(unit[1])+(1 if ident in SHIFTED else 0)
                    units.setdefault(active,dict(no=active,title='Unit '+str(unit[1]),file_page=no))
                    last=None;pending=None;continue
                if ident in ('0840d2e815f2652a','b1733de1cbb71859') and line.strip().lower()=='review':
                    active=9;units.setdefault(9,dict(no=9,title='Review',file_page=no));last=None;pending=None;continue
                if pending and CJK.search(line) and not re.match(r'^[A-Za-z]',line):
                    line=pending+' '+line
                    pending=None
                if 'each unit' in line.lower() or re.match(r'^(?:Lesson|Appendix|Vocabulary|Words|Word |Bank|Page|Structures|Unit$|[A-Z][a-z]$)',line,re.I):
                    continue
                if any(k in line for k in ('注:', '黑体词', '仅供', '未经', '二级词', '三级词','年版','标准','词汇表','单元核心','单元词','印刷','二级词汇','页码','出版社','北师大版')):
                    continue
                ref=printed_reference(line)
                ipa=PHONETIC.findall(line)
                cleaned=PHONETIC.sub('',line) if ipa else line
                cleaned=cleaned.replace('*','').strip()
                chinese=CJK.search(cleaned)
                prefix=cleaned[:chinese.start()].strip() if chinese else cleaned
                gloss_start=chinese.start() if chinese else None
                if chinese:
                    for punctuation in ('(', '['):
                        if punctuation in prefix:
                            gloss_start=cleaned.index(punctuation)
                            prefix=cleaned[:gloss_start].strip()
                            break
                prefix=prefix.rstrip(' (（')
                prefix=re.sub(r'\([^)]*\)','',prefix).strip()
                prefix=re.split(r'\s*=\s*',prefix)[0].strip()
                prefix=' '.join(prefix.split())
                if ocr:
                    prefix=prefix.rstrip(' :」)')
                    if '·' in prefix:prefix=prefix.replace('·','').rstrip('.').strip()
                    if chinese and '/' in prefix:
                        number=re.search(r'\s+\d+\s*$',prefix)
                        if number:
                            gloss_start=cleaned.index(prefix)+number.start()+1
                            prefix=prefix[:number.start()].strip()
                if ident in OUTLINED_UNITS and prefix in OUTLINED_UNITS[ident]:
                    active=OUTLINED_UNITS[ident][prefix]
                    units.setdefault(active,dict(no=active,title='Unit '+str(active),file_page=no))
                if chinese and last and prefix.endswith(','):
                    last['zh']+=' '+cleaned
                    continue
                if not chinese and re.fullmatch(r"[A-Za-z][A-Za-z ’'./!,?\-]*",prefix) and (len(prefix)>1 or prefix in ('I','a')) and not re.search(r'^(?:p\.|Unit|Appendix|Challenge|Module|Words|Expressions)',prefix,re.I):
                    pending=cleaned
                    continue
                if chinese and re.fullmatch(r"[A-Za-z][A-Za-z0-9 ’'./!,?\-]*",prefix) and len(prefix)<70 and active:
                    zh=cleaned[gloss_start:]
                    zh=re.sub(r'\s*[（(]?\s*[Pp]\.\s*\d+.*$','',zh)
                    zh=re.sub(r'[（(]\s*\d+(?:[,，]\d+)*\s*[)）]\s*$','',zh)
                    if alphabetical:
                        printed=re.search(r'(\d{1,2})\s*$',zh)
                        if printed:
                            ref=printed
                            zh=zh[:printed.start()].strip()
                    term=' '.join(prefix.split()).replace('’',"'").strip()
                    term=re.sub(r"\s+'", "'",term)
                    term=re.sub(r"'\s+", "'",term)
                    term=re.sub(r'\s*-\s*','-',term)
                    for letter,word in (('T','恤'),('X','光')):
                        if term.endswith(' '+letter) and zh.startswith(word):
                            term=term[:-2];zh=letter+zh
                    if term=='f l ower':term='flower'
                    forms,zh=primary_entry(term,zh)
                    term=forms[0]
                    last=dict(term=term,zh=zh.strip(),unit=active,file_page=no,column=loc['column'],y=loc['y'],
                              reference_page=int(ref[1]) if ref else None,phonetic=ipa[0] if ipa and ident not in OUTLINED_UNITS and not ocr else '',variants=forms[1:],
                              source_type='unit_glossary',raw=line)
                    rows.append(last)
                    pending=None
                elif last and (CJK.search(line) or re.fullmatch(r'[Pp]\.\s*\d+',line)):
                    if ref:
                        record_reference(last,int(ref[1]))
                    if CJK.search(line) and (re.match(r'^[\u3400-\u9fff(*]',line) or not re.search(r'[A-Za-z]{2}',line)):
                        if alphabetical:
                            printed=re.search(r'(\d{1,2})\s*$',line)
                            if printed:
                                record_reference(last,int(printed[1]));line=line[:printed.start()].strip()
                        tail=re.sub(r'\s*[Pp]\.\s*\d+.*$','',line).replace('*','').strip()
                        if tail:
                            last.setdefault('continuations',[]).append(dict(
                                file_page=no,column=loc['column'],y=loc['y'],raw=line))
                            last['zh']+=tail
    if alphabetical:
        for row in rows:
            if row['reference_page'] is None:raise ValueError(f'Missing reference for {row["term"]}')
            row['unit']=(row['reference_page']-1)//12+1
            units.setdefault(row['unit'],dict(no=row['unit'],title='Unit '+str(row['unit']),file_page=row['file_page']))
    units=dict(sorted(units.items()))
    volume='三年级下册' if '下册' in source['source'] else '三年级上册'
    book=dict(edition='primary-en-'+ident[:12],source_sha256=source['sha256'],source_filename=Path(source['source']).name,
              title=source['publisher']+'英语'+volume,stage='小学',grade=3,volume=volume,
              publisher=source['publisher'],isbn='',units=list(units.values()),entries=rows,primary=[],samples=[],pages=[],
              review_state='draft',source=source)
    book['extraction']='ocr' if ocr else 'native'
    (folder/'glossary-lines.json').write_text(json.dumps(raw,ensure_ascii=False,indent=2),encoding='utf-8')
    (folder/'capture-draft.json').write_text(json.dumps(book,ensure_ascii=False,indent=2),encoding='utf-8')
    print(ident,source['publisher'],len(rows),'words',len(units),'units',flush=True)


if __name__=='__main__':
    for ident,(start,end) in RANGES.items():extract(ident,start,end)
