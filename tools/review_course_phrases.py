"""Release manually selected spans of approved textbook sentences with their own audio."""
import argparse
from collections import defaultdict
from pathlib import Path
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from deci.course_approval import approved, digest
from deci.course_lab import add, encoded
from deci.course_mysql import mysql_course_database
from deci.course_oss import CourseOSS
from tools.import_primary_batch import engine_for
from tools.release_course_practice import voice_assets, add_voice_assets
from tools.review_textbooks import make_item
from tools.textbook_evidence import CJK, clean


def checked_span(source, fingerprint, en, zh):
    if not (source and source['kind']=='sentence' and not source.get('extension') and source['unit']
            and source['fingerprint']==fingerprint and 2<=len(en.split())<=8 and CJK.search(zh)):
        raise ValueError(f'Invalid or withdrawn source for {en}')
    line = clean(source['en'])
    hits = list(re.finditer(r"(?<![\w'-])"+re.escape(en)+r"(?![\w'-])", line))
    if len(hits)!=1 or len(en.split())>=len(line.split()):
        raise ValueError(f'Not a unique proper span: {en}')
    return hits[0].span()


def prepare(conn, ed, rows):
    release = approved(conn, ed)
    existing = {r[0] for r in conn.execute(
        "SELECT id FROM deci_course_review_item WHERE edition_id=?", (ed,))}
    seen = set()
    for parent, fp, en, zh in rows:
        source = release.get(parent)
        span = checked_span(source, fp, en, zh)
        key = ed+'/span-'+digest(parent,en)
        if key in seen:
            raise ValueError(f'Duplicate phrase {key}')
        seen.add(key)
        if key in existing:
            previous = release.get(key)
            if not previous or previous['zh']!=zh or previous['sentence_fingerprint']!=fp:
                raise ValueError(f'Review previous decision for {key}')
            continue
        yield key, parent, source, span, en, zh


def publish(conn, ed, planned, voices, reviewer):
    add_voice_assets(conn, ed, voices)
    for ident, parent, source, span, en, zh in planned:
        ref = ident+'-ref'
        page, unit = source['page'], source['unit']
        origin, label, raw = conn.execute(
            "SELECT source_id,printed_label,locator_json FROM deci_content_evidence WHERE id=?",
            (source['evidence'],)).fetchone()
        lesson_no = json.loads(raw).get('lesson_no')
        if not lesson_no:
            raise ValueError(f'Missing lesson on {parent}')
        proof = dict(source_sentence=parent, sentence_fingerprint=source['fingerprint'])
        locator = dict(section='reviewed_phrase', unit_no=int(unit.rsplit('/u',1)[1]),
                       lesson_no=lesson_no, source_text=en, span=span, adapted=False, **proof)
        add(conn,'content_evidence',id=ref,source_id=origin,file_page=page,
            printed_label=label,locator_json=encoded(locator))
        asset = voices[en]['id']
        add(conn,'course_practice_text',id=ident,edition_id=ed,evidence_id=ref,kind='phrase',
            text_en=en,text_zh=zh,asset_id=asset)
        payload = dict(en=en,zh=zh,evidence=ref,source=source['source'],asset=asset,extension=False,**proof)
        item = make_item(ed,source['package'],ident,'phrase',unit,page,payload,None)
        item.update(reviewer=reviewer,reason='核对原句中的连续词组与上下文释义')
        add(conn,'course_review_item',**item)


def run(engine, config, path, reviewer, apply):
    if not reviewer.strip() or len(reviewer)>120:
        raise ValueError('Reviewer required')
    groups = defaultdict(list)
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        row = line.split('\t')
        groups[row[0].split('/')[0]].append(row)
    with mysql_course_database(engine) as conn:
        if conn.execute('SELECT DATABASE()').fetchone()[0]!='deci':
            raise ValueError('Expected deci')
        plans = {ed:list(prepare(conn,ed,rows)) for ed,rows in groups.items()}
    print('New reviewed phrases',sum(map(len,plans.values())),flush=True)
    if not apply:
        return
    store = CourseOSS(config)
    for ed, planned in plans.items():
        if not planned:
            continue
        voices = voice_assets(store,ed,[p[-2] for p in planned])
        with mysql_course_database(engine,write=True) as conn:
            if list(prepare(conn,ed,groups[ed]))!=planned:
                raise ValueError('Sentence changed before release')
            publish(conn,ed,planned,voices,reviewer)
        print(ed,len(planned),flush=True)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mysql-config', type=Path, default=ROOT/'instance/deci.ini')
    p.add_argument('--phrases', type=Path, default=Path(__file__).with_name('course_context_phrases.tsv'))
    p.add_argument('--reviewer', required=True)
    p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    engine = engine_for(args.mysql_config)
    try:
        run(engine,args.mysql_config,args.phrases,args.reviewer,args.apply)
    finally:
        engine.dispose()
