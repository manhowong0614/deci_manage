"""Prepare offline translation proposals and PDF checks, never student content."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.import_primary_batch import engine_for
from tools.review_textbooks import checksum, sources
from tools.textbook_evidence import clean, CJK, INSTRUCTION, translation_issue

TASK = re.compile(r'^(?:task|lesson|step|unit|activity|listen|read|match|circle|tick|underline|'
                  r'role.play|work in|complete|write down|fill|choose|answer the|act out|repeat|'
                  r'self[- ](?:assessment|check)|warming-up|fun time|integrated skills|i can name)\b'
                  r'|\b(?:dialogue|partner|pictures?|paragraph|column|worksheet|word bank|title|'
                  r'letters?|textbook|statements?|questions? below|passage|according to the)\b',re.I)


_ABBREVIATION = re.compile(r'\b(?:(?:Mr|Mrs|Ms|Dr|Prof|St|No)\.|[A-Z]\.(?:\s*[A-Z]\.)+)$')
# A PDF block may end halfway through a sentence or a proper name.
_UNFINISHED = re.compile(r"(?:\b(?:the|a|an|of|for|and|in|to|with|from|on|by|at)|[A-Za-z,] [A-Za-z]+)$", re.I)


def page_check(en, blocks):
    line = clean(en)
    matched = [i for i, block in enumerate(blocks) if line in block]
    if not matched:
        return 'verify_image'
    index = matched[0]
    if len(matched)>1 or blocks[index].count(line)>1:
        return 'repeated'
    before,after = blocks[index].split(line)
    if not before.strip() and index:
        previous = blocks[index-1].rstrip()
        if _ABBREVIATION.search(previous) or _UNFINISHED.search(previous):
            return 'check_start'
    if _ABBREVIATION.search(before.rstrip()):
        return 'check_start'
    if _ABBREVIATION.search(line):
        return 'check_end'
    if before and before.rstrip()[-1:] not in '.!?"“”‘’\'':
        return 'check_start'
    if after and after[:1].isalpha():
        return 'check_end'
    return 'single_block'


def normalize(zh):
    zh = zh.replace('▁','').strip().replace('?', '？').replace('!', '！')
    zh = re.sub(r'(?<!\d),|,(?!\d)', '，', zh)
    zh = re.sub(r'\.$','。',zh)
    return re.sub(r'([？！])。$', r'\1', zh)


def flags(en, zh, layout):
    result = []
    if layout!='single_block':
        result.append('verify_layout')
    if TASK.search(en) or INSTRUCTION.search(en):
        result.append('instruction')
    if re.search(r"(?i:\b([a-z']+(?: [a-z']+){0,4}) +\1\b)|,,| [.!?]$"
                 r"|\b[B-H]\s+[A-Z]|(?<![\w’'])[b-hj-z]\b(?![’'])|[a-z][A-Z]|[�_]"
                 r"|\b(?:we|they|you|a) re\b|\b(?:did|do|is|ca|was|were) n['’]t\b"
                 r"|\b(?:th e|th is|wh at|an d|wi th|thethe|thereare|withthe|inthe)\b", en):
        result.append('ocr')
    if re.search(r'\b(?:plus|minus|equals|times|hundred|thousand|years old|o.clock|million)\b',en,re.I):
        result.append('numbers')
    if re.search(r"\b(?:not|no|never|neither|nor|without)\b|n't",en,re.I) and not re.search('[不没未别无非从莫休]',zh):
        result.append('negation')
    if (not CJK.search(zh) or re.search(r'[\uFFFD<>_]|(.)\1{3,}|(.{2,8})\2\2|[A-Za-z]{3,}',zh)
            or len(CJK.findall(zh))<len(en.split())*.6 or len(zh)>len(en)*1.5
            or (en.endswith('?') != zh.endswith('？'))):
        result.append('translation')
    issue = translation_issue(en,zh)
    if issue:
        result.append(issue)
    return result


def translate(lines, model_dir):
    import ctranslate2
    import sentencepiece
    tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(model_dir/'sentencepiece.model'))
    engine = ctranslate2.Translator(str(model_dir/'model'),device='cpu',compute_type='int8',
                                    inter_threads=3,intra_threads=3)
    unique = sorted(set(lines),key=lambda line:(len(line),line))
    translations = {}
    for n in range(0,len(unique),144):
        batch = unique[n:n+144]
        result = engine.translate_batch(tokenizer.encode(batch,out_type=str),max_batch_size=24,
                                        beam_size=3,max_decoding_length=95,repetition_penalty=1.03)
        for en,res in zip(batch,result,strict=True):
            translations[en] = tokenizer.decode(res.hypotheses[0])
    return translations


def inventory(engine, files, editions=None):
    import pymupdf
    groups = defaultdict(list)
    with engine.connect() as db:
        if db.exec_driver_sql('SELECT DATABASE()').scalar()!='deci':
            raise ValueError('Expected deci')
        for ed,ident,fp,p,raw in db.exec_driver_sql("""SELECT r.edition_id,r.id,r.fingerprint,r.file_page,r.payload_json
                FROM deci_course_review_item r
                LEFT JOIN deci_course_translation_draft d ON d.item_id=r.id AND d.fingerprint=r.fingerprint
                WHERE r.state='pending' AND r.kind='excerpt' AND r.reason<>'source_withdrawn'
                AND d.item_id IS NULL ORDER BY r.edition_id,r.file_page,r.id"""):
            if not editions or ed in editions:
                groups[ed].append((ident,fp,p,json.loads(raw)))
    for ed,rows in groups.items():
        source = rows[0][3]['source']
        path = files[source] if ed.startswith('bjpress-') else Path(json.loads(files[ed].read_bytes())['source']['source'])
        if checksum(path)!=source:
            raise ValueError(f'Changed source for {ed}')
        with pymupdf.open(path) as doc:
            last = None
            for ident,fp,p,data in rows:
                if data['source']!=source or not 1<=p<=len(doc):
                    raise ValueError(f'Wrong source page for {ident}')
                if p!=last:
                    blocks = [clean(b[4]) for b in doc[p-1].get_text('blocks') if b[6]==0]
                    last = p
                yield ident,fp,data['en'],page_check(data['en'],blocks)


def pending_drafts(batch, current):
    """A rerun must never overwrite a revised translation of this exact source."""
    result = []
    for row in batch:
        ident,fp = row[:2]
        if ident not in current or current[ident][0]!=fp:
            raise ValueError('Text or review state changed. Refresh the pending list.')
        if current[ident][1]!=fp:
            result.append(row)
    return result


def save(engine, rows, translations, model, apply=False):
    checks,alerts,values = Counter(),Counter(),[]
    for ident,fp,en,layout in rows:
        zh = normalize(translations[en])
        issues = flags(en,zh,layout)
        checks[layout]+=1
        alerts.update(issues or ['awaiting_review'])
        values.append((ident,fp,model,zh,layout,json.dumps(issues)))
    if apply and values:
        with engine.begin() as db:
            if db.exec_driver_sql('SELECT DATABASE()').scalar()!='deci':
                raise ValueError('Expected deci')
            for n in range(0,len(values),250):
                batch = values[n:n+250]
                ids = tuple(row[0] for row in batch)
                slots = ','.join('%s' for _ in ids)
                current = {key:(fp,old) for key,fp,old in db.exec_driver_sql(f"""
                    SELECT r.id,r.fingerprint,d.fingerprint FROM deci_course_review_item r
                    LEFT JOIN deci_course_translation_draft d ON d.item_id=r.id
                    WHERE r.id IN ({slots}) AND r.state='pending' AND r.kind='excerpt'
                      AND r.reason<>'source_withdrawn' FOR UPDATE""",ids)}
                needed = pending_drafts(batch,current)
                if not needed:
                    continue
                db.exec_driver_sql("""INSERT INTO deci_course_translation_draft
                    (item_id,fingerprint,model,draft_zh,page_check,flags_json)
                    VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE
                    fingerprint=VALUES(fingerprint),model=VALUES(model),draft_zh=VALUES(draft_zh),
                    page_check=VALUES(page_check),flags_json=VALUES(flags_json)""",needed)
    return dict(count=len(values),layout=dict(checks),flags=dict(alerts))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-config',type=Path,default=ROOT/'instance/deci.ini')
    parser.add_argument('--root',type=Path,default=ROOT/'instance')
    parser.add_argument('--pilot-pdfs',type=Path)
    parser.add_argument('--edition',action='append')
    parser.add_argument('--model-dir',type=Path,required=True)
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args()
    engine = engine_for(args.mysql_config)
    try:
        rows = list(inventory(engine,sources(args.root,args.pilot_pdfs),args.edition))
        mt = translate((x[2] for x in rows),args.model_dir) if rows else {}
        print(save(engine,rows,mt,args.model_dir.name,args.apply))
    finally:
        engine.dispose()
