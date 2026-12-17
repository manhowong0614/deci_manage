"""Read-only reconciliation of the current MySQL release against the original PDF packages."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from deci.course_approval import approved, links
from deci.course_mysql import mysql_course_database
from deci.course_originals import originals
from tools.import_primary_batch import engine_for
from tools.textbook_evidence import sense_audio_risks
from tools.review_textbooks import BLOCKED, compile_edition, source_only_review, source_pdf, sources, speech_matches


def reconcile(generated, persisted, active, counts, problems, *, require_signoff=False):
    """Check both directions. Ignore only historical rows explicitly withdrawn from use."""
    for key in persisted.keys() | generated.keys():
        prior, fresh = persisted.get(key), generated.get(key)
        if not prior:
            problems.append((key, 'unstaged'))
            continue
        fp, state, reason, reviewer = prior
        if not fresh:
            if state=='pending' and reason=='source_withdrawn':
                counts['withdrawn'] += 1
            else:
                problems.append((key, 'missing_source'))
            continue
        name = fresh.get('kind','link')
        counts[state+'_'+name] += 1
        if reason=='source_withdrawn' or fresh['fingerprint'] != fp:
            problems.append((key, 'stale_fingerprint'))
        if fresh['reason']=='awaiting_lesson':
            counts['awaiting_lesson'] += 1
            if require_signoff:
                problems.append((key, 'awaiting_lesson'))
        if state!='approved':
            if state=='pending' and (reason=='source_review_required' or '/extension-' in key):
                check = 'pending_extension_review' if '/extension-' in key else 'pending_source_dispute'
                counts[check] += 1
                if require_signoff:
                    problems.append((key, check))
            # A new rule can block unchanged evidence. A pending row with an
            # old reason could otherwise be accepted by the decision command.
            if state=='pending' and fresh['reason'] in BLOCKED and reason not in BLOCKED:
                problems.append((key, 'unstaged_block', fresh['reason']))
            if key in active:
                problems.append((key, 'unapproved_but_visible'))
            continue
        if name=='excerpt' or fresh['reason'] in BLOCKED or reason in BLOCKED:
            problems.append((key, 'blocked', fresh['reason']))
        if key not in active:
            problems.append((key, 'invalid_release'))
        if not (reviewer or '').strip() or not (reason or '').strip():
            problems.append((key, 'missing_decision'))
        elif source_only_review(reviewer, reason):
            counts['source_check_only'] += 1
            if require_signoff:
                problems.append((key, 'requires_signoff'))
    for key in active - persisted.keys():
        problems.append((key, 'untracked_release'))


def inspect_pdf(path, ed, index, counts):
    """Report parser warnings by physical page. An intact hash alone cannot detect lost glyphs."""
    import pymupdf
    pymupdf.TOOLS.mupdf_warnings()
    references = Counter(r['page'] for r in index.values() if not r.get('extension'))
    with pymupdf.open(path) as pdf:
        for page in pdf:
            page.get_text('blocks')
            messages = pymupdf.TOOLS.mupdf_warnings().splitlines()
            if messages:
                number = page.number+1
                counts['pdf_warning_pages'] += 1
                counts['pdf_warning_references'] += references[number]
                print(json.dumps(dict(edition=ed,page=number,active=references[number],
                                      warning=messages[0]),ensure_ascii=False))


def audio_risks(conn):
    # Held readings remain evidence for new books that reuse the recording.
    # Only live uses may appear in the final listening queue.
    rows = conn.execute("""SELECT r.id,r.payload_json,a.sha256,r.state
        FROM deci_course_review_item r LEFT JOIN deci_content_asset a
          ON a.id=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.asset'))
          AND a.edition_id=r.edition_id AND a.kind='audio'
        WHERE r.kind='target' AND (r.state='approved'
          OR (r.state='pending' AND r.reason='source_review_required'))""")
    active = set()
    def targets():
        for ident,payload,sha,state in rows:
            if state=='approved':
                active.add(ident)
            yield ident,dict(json.loads(payload),audio_sha256=sha)
    explicit, related = sense_audio_risks(targets())
    return explicit & active, related & active


def audit(conn, files, editions=None, *, require_signoff=False, inspect=False):
    if conn.execute('SELECT DATABASE()').fetchone()[0] != 'deci':
        raise ValueError('Expected deci')
    books, pending = {}, {}
    for ed, package, manifest in conn.execute('SELECT id,package_sha256,manifest_json FROM deci_course_edition'):
        books[ed] = package
        meta = json.loads(manifest)
        if meta.get('source_review') == 'pdf_review_pending':
            pending[ed] = meta
    selected = set(editions or books)
    if not selected or not selected <= books.keys():
        raise ValueError('Check edition list: '+str(selected-books.keys()))
    counts, problems = Counter(), []
    explicit, related = audio_risks(conn)
    for ed in sorted(selected):
        if ed in pending:
            # Raw PDFs have no reviewed teaching package yet. Never certify a partial catalogue.
            counts['pending_pdf_books'] += 1
            counts['pending_pdf_pages'] += pending[ed]['pages']
            problems.append((ed,'pending_textbook_review'))
            continue
        items, candidates = compile_edition(conn,ed,books[ed],files)
        pairs = {(r['target_id'],r['sentence_id']):r for r in candidates}
        if len(pairs)!=len(candidates):
            problems.append((ed,'duplicate_link'))
        rows = {k:(fp,state,reason,reviewer) for k,fp,state,reason,reviewer in conn.execute("""
            SELECT id,fingerprint,state,reason,reviewer FROM deci_course_review_item WHERE edition_id=?""",(ed,))}
        bindings = {(k,s):(fp,state,reason,reviewer) for k,s,fp,state,reason,reviewer in conn.execute("""
            SELECT l.target_id,l.sentence_id,l.fingerprint,l.state,l.reason,l.reviewer
            FROM deci_course_example_link l JOIN deci_course_review_item r ON l.target_id=r.id
            WHERE r.edition_id=?""",(ed,))}
        index = approved(conn,ed)
        if inspect:
            if ed in files:
                pdf = source_pdf(json.loads(files[ed].read_bytes()),files)
            else:
                source = conn.execute("""SELECT file_sha256 FROM deci_content_source
                    WHERE edition_id=? AND INSTR(id,'/extension-')=0""",(ed,)).fetchone()[0]
                pdf = files[source]
            inspect_pdf(pdf,ed,index,counts)
        core = {key for key, in conn.execute("""SELECT DISTINCT t.id FROM deci_learning_target t
                JOIN deci_lesson_target l ON t.id=l.target_id AND l.role='core'
                WHERE t.edition_id=? AND t.kind IN ('vocabulary','phrase')""",(ed,))}
        if not core:
            problems.append((ed,'no_core_targets'))
        for key in core-index.keys():
            problems.append((key,'unreleased_core'))
        page_count = conn.execute("""SELECT COUNT(*) FROM deci_course_source_page
                WHERE edition_id=?""",(ed,)).fetchone()[0]
        images = {key:json.loads(data).get('file_page') for key,data in conn.execute("""
                SELECT id,metadata_json FROM deci_content_asset WHERE edition_id=? AND kind='image'""",(ed,))}
        if ed+'/book-cover' not in images:
            problems.append((ed,'missing_cover'))
        for number in range(1,page_count+1):
            key = f'{ed}/book-page-{number:03}'
            if images.get(key)!=number:
                problems.append((key,'missing_or_misplaced_page'))
        counts['pages'] += page_count
        counts['senses'] += sum(len(row['senses']) for row in index.values() if row['kind']=='target')
        # The current training payload exposes just one headword asset. A single
        # listening signature cannot attest distinct pronunciations by sense.
        for key in index:
            if key in explicit or key in related:
                counts['cross_book_audio' if key in related else 'printed_audio_variants'] += 1
                counts['requires_sense_audio'] += 1
                if require_signoff:
                    problems.append((key,'requires_sense_audio'))
        visible = list(links(conn,ed))
        reconcile(items,rows,set(index),counts,problems,require_signoff=require_signoff)
        reconcile(pairs,bindings,{(k,s) for k,s,_,_ in visible},counts,problems,require_signoff=require_signoff)
        originals(conn,ed,visible,problems=problems)
        for key,line,meta in conn.execute("""SELECT o.fingerprint,o.text_en,a.metadata_json
                FROM deci_course_original_example o JOIN deci_course_review_item r ON r.id=o.target_id
                LEFT JOIN deci_content_asset a ON a.id=o.asset_id
                WHERE o.state='approved' AND r.edition_id=?""",(ed,)):
            counts['approved_original'] += 1
            if not speech_matches(line,meta):
                problems.append((key,'original_speech_mismatch'))
        counts['books'] += 1
        if counts['books']%10==0:
            print(f"{counts['books']}/{len(selected)} checked, issues={len(problems)}", flush=True)
    return counts,problems


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mysql-config',type=Path,default=ROOT/'instance/deci.ini')
    p.add_argument('--root',type=Path,default=ROOT/'instance')
    p.add_argument('--pilot-pdfs',type=Path)
    p.add_argument('--edition',action='append')
    p.add_argument('--require-signoff',action='store_true',help='Also fail legacy source-only approvals')
    p.add_argument('--inspect-pdf',action='store_true',help='Report PDF parser warnings and affected releases by page')
    args = p.parse_args()
    if args.inspect_pdf:
        import pymupdf
        pymupdf.TOOLS.mupdf_display_errors(False)
        pymupdf.TOOLS.mupdf_display_warnings(False)
    files = sources(args.root,args.pilot_pdfs)
    engine = engine_for(args.mysql_config)
    try:
        with mysql_course_database(engine) as conn:
            conn.execute('START TRANSACTION READ ONLY')
            counts,problems = audit(conn,files,args.edition,require_signoff=args.require_signoff,inspect=args.inspect_pdf)
        print(json.dumps(dict(counts,issues=len(problems)), sort_keys=True))
        for issue in sorted(problems,key=str):
            print(json.dumps(issue,ensure_ascii=False))
        return int(bool(problems))
    finally:
        engine.dispose()


if __name__=='__main__':
    raise SystemExit(main())
