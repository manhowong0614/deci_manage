"""Check released teaching evidence and measure gaps without publishing candidates."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from deci.course_approval import approved, links
from deci.course_originals import originals
from deci.course_mysql import mysql_course_database
from deci.course_route_books import bookshelf
from tools.import_primary_batch import engine_for
from tools.review_textbooks import attach_original_pages, has_source_line, load_pages, source_pdf, sources
from tools.textbook_evidence import clean


def priorities(file):
    if not file:
        return None
    labels = {'frequent': set(), 'focus': set()}
    for line in file.read_text(encoding='utf-8-sig').splitlines():
        if line.strip():
            group, ident = line.strip().split('\t')
            labels[group].add(ident)
    if not all(labels.values()):
        raise ValueError('Both frequent and focus need textbook target IDs')
    return labels


def metrics(core, pairs, labels=None, minimum_books=5):
    # The unit of coverage is a specific textbook target. Do not pool homographs
    # across grades or count duplicate page scans as independent examples.
    counts = Counter()
    contexts, senses, editions = defaultdict(set), defaultdict(set), defaultdict(set)
    for item in core.values():
        editions[clean(item['en']).casefold()].add(item['edition'])
    if labels is None:
        common = {key for key, item in core.items()
                  if len(editions[clean(item['en']).casefold()]) >= minimum_books}
        labels = dict(frequent=common, focus=common)
    unknown = (labels['frequent'] | labels['focus']) - core.keys()
    if unknown:
        raise ValueError(f'Unknown textbook priorities: {sorted(unknown)[:5]}')
    for target, number, sentence in pairs:
        if target not in core or not 1 <= number <= len(core[target]['senses']):
            raise ValueError(f'Unknown target or sense: {target}')
        contexts[target].add(clean(sentence).casefold().rstrip('.?!').strip())
        senses[target].add(number)
    gaps = []
    for ident, item in core.items():
        counts['core'] += 1
        n = len(contexts[ident])
        counts['covered'] += int(n > 0)
        focus = ident in labels['focus']
        multi = ident in labels['frequent'] and len(item['senses']) > 1
        missing = sorted(set(range(1, len(item['senses']) + 1)) - senses[ident]) if multi else []
        if multi:
            counts['polysemous'] += 1
            counts['all_senses'] += int(not missing)
            counts['senses'] += len(item['senses'])
            counts['bound_senses'] += len(senses[ident])
        if focus:
            counts['priority'] += 1
            counts['two_examples'] += int(n >= 2)
        if not n or missing or focus and n < 2:
            gaps.append(dict(edition=item['edition'], target=ident, word=item['en'], examples=n,
                             missing_senses=missing, priority=focus))
    gaps.sort(key=lambda g: (not g['priority'], g['examples'], not g['missing_senses'], g['target']))
    return counts, gaps


def traceable(row, pages, source_hash, page_count):
    number = row['page']
    page = pages.get(number)
    return bool(row['unit'] and number and 1 <= number <= page_count and page
                and row['source'] == source_hash == page['source']
                and has_source_line(page, row['unit'], row['en']))


def measure(conn, files, labels=None):
    if conn.execute('SELECT DATABASE()').fetchone()[0] != 'deci':
        raise ValueError('Expected deci')
    core, pairs, problems = {}, [], []
    supplements = []
    totals = Counter(confirmed_failures=0, original_sentences=0, traceable=0)
    targets = {key for key, in conn.execute("""SELECT DISTINCT t.id FROM deci_learning_target t
        JOIN deci_lesson_target l ON t.id=l.target_id AND l.role='core'
        WHERE t.kind IN ('vocabulary','phrase')""")}
    for book in bookshelf(conn):
        ed = book['id']
        [(source_hash,)] = list(conn.execute("""SELECT file_sha256 FROM deci_content_source
            WHERE edition_id=? AND INSTR(id,'/extension-')=0""", (ed,)))
        capture = files.get(ed)
        pdf = source_pdf(json.loads(capture.read_bytes()), files) if capture else files.get(source_hash)
        pages = load_pages(conn, ed, capture.parent if capture else None)
        page_count = attach_original_pages(conn, ed, pages, pdf, source_hash)
        index = approved(conn, ed)
        verified = set()
        for ident, kind in conn.execute("""SELECT id,kind FROM deci_course_review_item
                WHERE edition_id=? AND state='approved'""", (ed,)):
            row = index.get(ident)
            if not row:
                problems.append((ident, 'invalid_approval'))
            if '/extension-' in ident:
                continue
            if kind == 'target' and row and ident in targets:
                core[ident] = dict(row, edition=ed)
            if kind == 'sentence':
                totals['original_sentences'] += 1
                if row and traceable(row, pages, source_hash, page_count):
                    totals['traceable'] += 1
                    verified.add(ident)
                else:
                    problems.append((ident, 'source_mismatch'))
        actual = set()
        textbook = list(links(conn,ed))
        for extra in originals(conn,ed,textbook,problems=problems):
            if extra['target'] in targets:
                supplements.append((extra['target'],extra['sense_no'],extra['en']))
        for target, sentence, _, number in textbook:
            if target in targets and sentence in verified:
                pairs.append((target, number, index[sentence]['en']))
                actual.add((target, sentence))
        for target, sentence in conn.execute("""SELECT l.target_id,l.sentence_id FROM deci_course_example_link l
                JOIN deci_course_review_item t ON t.id=l.target_id WHERE t.edition_id=? AND l.state='approved'""", (ed,)):
            if (target, sentence) not in actual:
                problems.append((target, sentence, 'invalid_link'))
        totals['books'] += 1
    # A withdrawal must never improve reported coverage by shrinking the denominator.
    for target in targets - core.keys():
        core[target] = dict(edition=target.split('/')[0], en=target, senses=[])
        problems.append((target, 'unreleased_core'))
    counts, gaps = metrics(core, pairs, labels)
    totals.update(counts)
    combined, _ = metrics(core,pairs+supplements,labels)
    totals['original_supplements'] = len(supplements)
    for name in ('covered','all_senses','bound_senses','two_examples'):
        totals['combined_'+name] = combined[name]
    totals['links'] = len(pairs)
    totals['confirmed_failures'] = len(problems)
    return totals, gaps, problems


def outcomes(counts):
    def goal(num, den, percent):
        return counts[den] > 0 and counts[num]*100 >= counts[den]*percent
    return dict(confirmed=counts['confirmed_failures']==0,
                sources=goal('traceable','original_sentences',100),
                core=goal('covered','core',90),
                polysemy=goal('all_senses','polysemous',100),
                contexts=goal('two_examples','priority',100))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-config', type=Path, default=ROOT/'instance/deci.ini')
    parser.add_argument('--pilot-pdfs', type=Path, required=True)
    parser.add_argument('--priorities', type=Path)
    parser.add_argument('--gaps', type=int, default=0)
    parser.add_argument('--strict', action='store_true')
    args = parser.parse_args()
    engine = engine_for(args.mysql_config)
    try:
        with mysql_course_database(engine) as conn:
            conn.execute('START TRANSACTION READ ONLY')
            totals, gaps, problems = measure(conn, sources(ROOT/'instance', args.pilot_pdfs), priorities(args.priorities))
        goals = outcomes(totals)
        print(json.dumps(dict(counts=totals, goals=goals, problems=problems[:10]), ensure_ascii=False))
        for row in gaps[:max(0, args.gaps)]:
            print(json.dumps(row, ensure_ascii=False))
        if problems or not goals['sources'] or args.strict and not all(goals.values()):
            raise SystemExit(1)
    finally:
        engine.dispose()
