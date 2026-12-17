"""Issue a production receipt only after a whole-catalog, read-only acceptance."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app
from config import oss_config_path
from deci.course_mysql import mysql_course_database
from deci.course_oss import CourseOSS
from deci.teaching_release import RECEIPT, catalog_hash, signature
from ext import db
from tools import audit_course_release, audit_textbook_integrity, course_quality_goals
from tools.review_textbooks import source_only_review, sources
from tools.verify_course_assets import inventory, verify


def listening_queue(conn):
    """Keep a separate decision for each usage, even when recordings are shared."""
    explicit, related = audit_textbook_integrity.audio_risks(conn)
    ipa, targets, links = {}, {}, {}
    for sentence, target, form, number, fp in conn.execute("""
            SELECT sentence_id,target_id,matched_form,sense_no,fingerprint FROM deci_course_example_link
            WHERE state='approved' ORDER BY sentence_id,target_id"""):
        links.setdefault(sentence, []).append((target,form,number,fp))

    def binding(target, number):
        word, senses, fp = targets[target]
        if not number or not 1 <= number <= len(senses):
            raise ValueError('Invalid sense binding')
        return dict(target=target, word=word, target_fingerprint=fp, sense=number, meaning=senses[number-1])

    for key, locale, text in conn.execute("""
            SELECT f.target_id,p.locale,p.ipa FROM deci_target_form f
            JOIN deci_form_phonetic p ON p.form_id=f.id WHERE f.kind='head'
            ORDER BY f.target_id,p.locale,p.variant"""):
        ipa.setdefault(key, []).append([locale,text])
    for key, kind, ed, unit, page, fp, payload, asset, checksum, oss_key in conn.execute("""
            SELECT r.id,r.kind,r.edition_id,r.unit_id,r.file_page,r.fingerprint,r.payload_json,a.id,a.sha256,a.oss_key
            FROM deci_course_review_item r LEFT JOIN deci_content_asset a
            ON a.id=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.asset')) AND a.kind='audio'
            WHERE r.state='approved' ORDER BY (r.kind='target') DESC,r.id"""):
        data = json.loads(payload)
        if kind=='target':
            targets[key] = (data['en'],data['senses'],fp)
        matches = [dict(binding(target,number),matched_form=form,link_fingerprint=link_fp)
                   for target,form,number,link_fp in links.pop(key,())]
        yield dict(id=key, kind=kind, edition=ed, unit=unit, source=data['source'], raw=data.get('raw'),
                   bindings=matches, page=page, fingerprint=fp, en=data['en'], zh=data['zh'],
                   sense_pages=data.get('sense_pages'),
                   requires_sense_audio=key in explicit or key in related,
                   senses=data.get('senses'), ipa=ipa.get(key), asset=asset, sha256=checksum, oss_key=oss_key)
    if links:
        raise ValueError('Missing sentence for an approved link')
    for key, target, sense, en, zh, decision, asset, checksum, oss_key in conn.execute("""
            SELECT o.fingerprint,o.target_id,o.sense_no,o.text_en,o.text_zh,o.decision_hash,a.id,a.sha256,a.oss_key
            FROM deci_course_original_example o LEFT JOIN deci_content_asset a
            ON a.id=o.asset_id AND a.kind='audio' WHERE o.state='approved' ORDER BY o.fingerprint"""):
        yield dict(id='original/'+key, kind='original', bindings=[binding(target,sense)],
                   fingerprint=decision, en=en, zh=zh, asset=asset, sha256=checksum, oss_key=oss_key)


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields)!=len(pairs):
        raise ValueError('Duplicate fields in signoff')
    return fields


def _payload(value):
    # Python dict equality accepts True for sense 1 and 1.0 for page 1.
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def verify_decisions(expected, raw):
    indexed = {row['id']:row for row in expected}
    if any(row.get('requires_sense_audio') for row in indexed.values()):
        raise ValueError('Separate pronunciations need sense-specific recordings')
    if not expected or len(indexed)!=len(expected):
        raise ValueError('Empty or duplicate teaching items')
    for line in raw.decode('utf-8-sig').splitlines():
        d = json.loads(line, object_pairs_hook=_unique_fields)
        if not isinstance(d,dict) or not isinstance(d.get('id'),str):
            raise ValueError('Invalid signoff ID')
        reviewed = indexed.pop(d['id'], None)
        actor = d.pop('reviewer', None)
        reason = d.pop('reason', None)
        if (not isinstance(actor,str) or not actor.strip() or not isinstance(reason,str) or not reason.strip()
                or source_only_review(actor, reason) or actor.strip().casefold().startswith('codex-pdf-')
                or any(marker in reason for marker in ('仅复核文本','未听审','未核音','未听音','未试听','待听审'))
                or d.pop('heard', False) is not True or d.pop('text_checked', False) is not True
                or not reviewed or _payload(d)!=_payload(reviewed)
                or not d.get('sha256') or not d.get('asset') or not d.get('fingerprint')):
            raise ValueError('Unconfirmed, duplicate or stale signoff')
    if indexed:
        raise ValueError('Missing signoffs')
    return sha256(raw).hexdigest()


def acceptance(conn, files, decisions):
    counts, problems = audit_textbook_integrity.audit(conn, files, require_signoff=True)
    print(json.dumps(dict(counts,issues=len(problems)), sort_keys=True), flush=True)
    if problems or counts['source_check_only'] or not counts['books']:
        raise ValueError('Textbook verification failed')
    totals, _, issues = course_quality_goals.measure(conn, files)
    goals = course_quality_goals.outcomes(totals)
    if issues or not goals['confirmed'] or not goals['sources']:
        raise ValueError('Unconfirmed or untraceable teaching content')
    games = audit_course_release.audit(conn)['totals']
    if games['books']!=counts['books'] or not games['questions']:
        raise ValueError('Game verification incomplete')
    if not decisions:
        raise ValueError('Listening evidence required')
    items = list(listening_queue(conn))
    evidence = verify_decisions(items, decisions.read_bytes())
    assets = inventory(conn)
    if not {row['asset'] for row in items}.issubset({a[0] for a in assets}):
        raise ValueError('Missing course audio')
    return catalog_hash(conn), evidence, assets


def run(args, app):
    with mysql_course_database(db.engine) as conn:
        conn.execute('START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY')
        if conn.execute('SELECT DATABASE()').fetchone()[0]!='deci':
            raise ValueError('Expected deci')
        if args.queue:
            with args.queue.open('x', encoding='utf-8') as out:
                for row in listening_queue(conn):
                    row.update(reviewer='', reason='', heard=False, text_checked=False)
                    print(json.dumps(row,ensure_ascii=False), file=out)
            return
        import pymupdf
        pymupdf.TOOLS.mupdf_display_errors(False)
        pymupdf.TOOLS.mupdf_display_warnings(False)
        files = sources(args.root,args.pilot_pdfs)
        catalog, evidence, assets = acceptance(conn, files, args.decisions)

    # Avoid keeping a database snapshot open during slow network reads.
    checked, failures = verify(CourseOSS(oss_config_path()), assets)
    if failures or sum(checked.values())!=len(assets):
        raise ValueError('Media verification failed')
    with mysql_course_database(db.engine) as conn:
        conn.execute('START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY')
        if catalog_hash(conn)!=catalog:
            raise ValueError('Catalog changed during verification')
    if args.issue:
        dest = Path(app.instance_path) / RECEIPT
        data = dict(catalog=catalog, evidence=evidence,
                    signature=signature(app.config['SECRET_KEY'],catalog,evidence))
        with NamedTemporaryFile('w',dir=dest.parent,delete=False,encoding='utf-8') as f:
            json.dump(data,f)
        Path(f.name).replace(dest)
    print('教学验收通过' + ('，已签发上线凭证' if args.issue else '，仅预检'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT/'instance')
    parser.add_argument('--pilot-pdfs',type=Path)
    parser.add_argument('--decisions',type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--queue',type=Path,help='Export a new JSONL file for final text and listening signoff')
    mode.add_argument('--issue',action='store_true')
    args = parser.parse_args()
    try:
        app = create_app()
        with app.app_context():
            run(args,app)
        return 0
    except Exception as exc:
        print('未通过教学验收，禁止上线。',type(exc).__name__,
              str(exc)[:160] if type(exc) is ValueError else '', file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
