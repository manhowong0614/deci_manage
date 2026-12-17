"""Reconcile PDF evidence with MySQL. Dry run by default. No student or lesson writes."""
import argparse
from collections import Counter, defaultdict
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from deci.course_approval import BLOCKED, HELD_CLIPS, RECHECK_HEADWORDS, SAFE_AUDIO, digest
from deci.course_mysql import MySQLCourseConnection
from tools.course_quality import PRIMARY_REFERENCES, corrections, restored_entries, sentence_corrections, translation_corrections, validate
from tools.import_primary_batch import engine_for
from tools.release_course_practice import spoken_text, textbook_utterance
from tools.textbook_evidence import (CJK, INSTRUCTION, TOKEN, exercise_page, clean, contexts, extra_pages, forms, glossary_abbreviation, glossary_senses,
                                     key, matched_sense, ocr_proof, pattern, sentences, source_match,
                                     complete_sentence, glossary_problem, missing_sentence_start, suspect_line_endings, suspect_wrap,
                                     unresolved_parts_of_speech)

AUTO = 'source-check-v1'


def source_only_review(reviewer, reason):
    return (reviewer.strip().casefold()==AUTO
            or '原审 '+AUTO in reason.casefold()
            or reason.strip()=='source_verified')


FIXES = {k:(before,after) for k,(before,after) in corrections().items() if before[:2]!=after[:2]}
SENTENCE_FIXES = sentence_corrections()
TRANSLATION_FIXES = translation_corrections()
READINGS = {}
for line in (ROOT/'tools/course_source_readings.tsv').read_text(encoding='utf8').splitlines():
    ident, page, head, text = line.split('\t')
    READINGS[ident] = int(page),head,text
# A hold belongs to one exact reading, including the source and audio references.
SOURCE_HOLDS = {}
for line in (ROOT/'tools/course_source_holds.tsv').read_text(encoding='utf8').splitlines():
    ident, fingerprint, explanation = line.split('\t')
    if ident in SOURCE_HOLDS or not explanation.strip() or not re.fullmatch('[0-9a-f]{64}',fingerprint):
        raise ValueError(f'Invalid source hold {ident}')
    SOURCE_HOLDS[ident] = fingerprint, explanation


REVIEWED_PASSAGES = {}
for line in (ROOT/'tools/course_reviewed_passages.tsv').read_text(encoding='utf8').splitlines():
    sha,number,english,location = line.split('\t')
    ref = (sha,int(number),english)
    if (ref in REVIEWED_PASSAGES or not re.fullmatch('[0-9a-f]{64}',sha)
            or not english.strip() or not location.strip() or int(number)<1):
        raise ValueError('Check the source, page and passage location')
    REVIEWED_PASSAGES[ref] = location


EXTENSION = (ROOT/'tools/course_extension.tsv').read_bytes()
EXTENSION_PAIRS = set()
for line in EXTENSION.decode('utf8').splitlines():
    if line.strip():
        anchor, *pairs = line.split('\t')
        EXTENSION_PAIRS.update((anchor, en, zh) for en,zh in zip(pairs[::2],pairs[1::2]))


def checksum(path):
    with path.open('rb') as stream:
        return file_digest(stream,'sha256').hexdigest()


def sources(root, pilots):
    result = {}
    for path in root.rglob('capture-checked.json'):
        if 'textbook-batch-' not in str(path) and root == ROOT/'instance':
            continue
        b = json.loads(path.read_bytes())
        if b['edition'] in result:
            raise ValueError(f"Duplicate package for {b['edition']}")
        result[b['edition']] = path
    if pilots:
        for path in pilots.rglob('*.pdf'):
            result[checksum(path)] = path
    return result


def source_pdf(book, files):
    """Resolve a moved PDF by content. A changed file at the saved path must still fail."""
    recorded = Path(book['source']['source'])
    if recorded.is_file():
        return recorded
    return files.get(book['source_sha256'], recorded)


def make_item(ed, package, ident, kind, unit, page, data, reason):
    data = dict(data, package=package)
    if data.get('extension') and not reason:
        reason = 'independent_review_required'
    fingerprint = digest(ed, ident, kind, unit, page, data)
    return dict(id=ident, edition_id=ed, unit_id=unit, kind=kind, file_page=page,
                payload_json=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':')),
                fingerprint=fingerprint, state='pending' if reason else 'approved',
                reason=reason or 'source_verified', reviewer=AUTO)


def speech_matches(english, metadata, *, target=False):
    """Check the synthesis input. Identical PCM can be shared by homophones."""
    transcript = json.loads(metadata or '{}').get('spoken_text')
    expected = (textbook_utterance if target else spoken_text)(english)
    def tokens(text):
        return re.findall(r"[^\W_]+", clean(text).casefold())
    return bool(transcript and tokens(expected) and tokens(transcript)==tokens(expected))


def get_targets(db, ed):
    rows = db.execute(f"""SELECT t.id,t.display_text,t.kind,e.id AS evidence,e.file_page,e.locator_json,
        s.order_no,s.meaning_zh,f.surface,l.unit_id,src.file_sha256,
        a.id AS audio,a.sha256 AS audio_sha256,r.metadata_json AS recording
        FROM deci_learning_target t
        JOIN deci_content_evidence e ON e.id=t.evidence_id
        JOIN deci_content_source src ON src.id=e.source_id AND src.edition_id=t.edition_id
        LEFT JOIN deci_target_sense s ON s.target_id=t.id
        LEFT JOIN deci_target_form f ON f.target_id=t.id AND f.kind='head'
        LEFT JOIN deci_content_recording r ON r.id=(
            SELECT v.id FROM deci_content_recording v WHERE v.form_id=f.id AND v.pace='natural'
            ORDER BY (v.locale='en-US') DESC,v.id LIMIT 1)
        LEFT JOIN deci_content_asset a ON a.id=r.asset_id AND a.edition_id=t.edition_id
            AND a.kind='audio' AND {SAFE_AUDIO}
        LEFT JOIN deci_lesson_target lt ON lt.target_id=t.id AND lt.role='core'
        LEFT JOIN deci_course_lesson l ON l.id=lt.lesson_id
        WHERE t.edition_id=? ORDER BY t.id,s.order_no""",(ed,))
    targets = {}
    for row in rows:
        data = targets.setdefault(row['id'], dict(row, senses=[]))
        loc = json.loads(row['locator_json'])
        pos = loc.get('sense_pos') or [loc.get('pos','')]
        n = row['order_no'] or 1
        if row['meaning_zh']:
            data['senses'].append(dict(zh=row['meaning_zh'],pos=pos[n-1] if n<=len(pos) else ''))
    return targets


def transcripts(ed):
    for row in (ROOT/'tools/course_page_transcripts.tsv').read_text(encoding='utf8').splitlines():
        edition, checksum, number, line, *unit = row.split('\t')
        if edition==ed:
            yield edition,checksum,number,line,unit


def load_pages(db, ed, folder):
    pages = {}
    for page,unit,section,text,ev,src in db.execute("""SELECT e.file_page,p.unit_id,p.section,p.text_layer,
            e.id,s.file_sha256 FROM deci_course_source_page p JOIN deci_content_evidence e ON e.id=p.evidence_id
            JOIN deci_content_source s ON s.id=e.source_id AND s.edition_id=p.edition_id WHERE p.edition_id=?""",(ed,)):
        if page in pages:
            raise ValueError(f'Duplicate page {ed}/{page}')
        parts = [text or '']
        if folder and unit and section=='unit':
            parts.extend(extra_pages(folder,page))
        pages[page] = dict(unit=unit, section=section, parts=parts, evidence=ev, source=src)
        if folder and section=='unit':
            ocr = folder/f'ocr-{page:03}.json'
            if ocr.is_file():
                pages[page]['suspect_endings'] = tuple(suspect_line_endings(json.loads(ocr.read_bytes())['lines']))
    # Short dialogue on scanned pages is kept separately from the raw OCR.
    for edition,checksum,number,line,unit in transcripts(ed):
        page = pages[int(number)]
        if checksum != page['source'] or not line.endswith(('.', '!', '?')) or len(unit)>1:
            raise ValueError(f'Check transcript against original {edition} p.{number}')
        if unit:
            # Appendix pages can contain notes for two different units.
            if not unit[0].startswith(ed+'/u') or page['unit'] not in (None, unit[0]):
                raise ValueError(f'Check transcript unit {ed} p.{number}')
            page.setdefault('unit_quotes', {}).setdefault(unit[0], []).append(line)
            continue
        if not page['unit']:
            raise ValueError(f'Missing transcript unit {ed} p.{number}')
        page.setdefault('transcripts', []).append(line)
        # A verified transcription wins when spacing errors in OCR yield the same key.
        page['parts'].insert(0,line)
    return pages


def has_source_line(page, unit, line):
    if page.get('unit') not in (None, unit):
        return False
    if page.get('unit') is None and page.get('unit_quotes'):
        assigned = {u for u,group in page['unit_quotes'].items() if any(clean(line)==clean(t) for t in group)}
        if assigned:
            return unit in assigned
    quotes = page.get('unit_quotes', {}).get(unit, ())
    return (any(source_match(line, text) for text in page['parts'])
            or any(clean(line)==clean(text) for text in quotes)
            or any(source_match(line, block) for block in page.get('blocks', ()))
            or source_match(line, page.get('native_text', '')))


def attach_original_pages(db, edition, pages, pdf_path, source_hash, *, extract=False):
    """Only use the file matching the edition, never trust a filename as evidence."""
    import pymupdf
    if not pdf_path or not pdf_path.is_file() or checksum(pdf_path)!=source_hash:
        raise ValueError(f'Supply the original PDF for {edition}')
    with pymupdf.open(pdf_path) as pdf:
        records = db.execute("""SELECT e.file_page,t.text_en FROM deci_course_practice_text t
            JOIN deci_content_evidence e ON e.id=t.evidence_id
            WHERE t.edition_id=? AND t.kind='sentence' AND INSTR(t.id,'/extension-')=0""",(edition,))
        for number, text in records:
            page = pages.get(number)
            if not page or 'native_text' in page or not 1 <= number <= pdf.page_count:
                continue
            if has_source_line(page, page['unit'], text) or any(
                    clean(text)==clean(quote) for group in page.get('unit_quotes', {}).values() for quote in group):
                continue
            page['native_text'] = pdf[number-1].get_text()
        for number,page in pages.items():
            # PEP captures use two columns and PDF baseline coordinates (points).
            # Other layouts can use OCR pixels and must not use these coordinates.
            if extract and edition.startswith('pep-en-senior-') and page['section']=='unit_glossary':
                p = pdf[number-1]
                page['gloss_rows'] = sorted(
                    (x, y, 2 if x>p.rect.width/2-8 else 1, ''.join(CJK.findall(term)))
                    for x,_,_,y,term,*_ in p.get_text('words') if CJK.search(term))
            if ((extract or 'native_text' in page) and page['unit']
                    and page['section'] in ('unit','lesson','lesson_content','textbook',
                    'body','unit_opening','culture') and 1<=number<=pdf.page_count):
                page['blocks'] = [b[4] for b in pdf[number-1].get_text('blocks') if b[6]==0]
        return pdf.page_count


def missing_gloss_span(page, entry, raw):
    """Compare every Chinese span on the same baseline, including detached characters."""
    if not entry or entry.get('y') is None:
        return False
    line = ''.join(word for _,y,column,word in page.get('gloss_rows',())
                   if column==entry.get('column') and abs(y-entry['y'])<4)
    return bool(line and line not in ''.join(CJK.findall(raw)))


def vocabulary(ed, package, target, entry, proof, pages, pdf, pilot):
    en, ident = target['surface'] or target['display_text'], target['id']
    loc = json.loads(target['locator_json'])
    page,unit = target['file_page'],target['unit_id']
    zh = target['meaning_zh'] or ''
    raw = loc.get('source_text') or proof or loc.get('raw','')
    reading = READINGS.get(ident)
    transcribed = bool(reading and (page,key(en))==(reading[0],key(reading[1])))
    if transcribed:
        raw = reading[1]+' '+reading[2]
    if pilot and page in pages:
        raw = pages[page]['parts'][0]
    reason = None
    if not unit and entry and entry.get('correction') == 'course_restored_entries.tsv':
        # A restored source row has no assigned lesson or recording until re-imported.
        unit = f"{ed}/u{entry['unit']:02}"
        reason = 'awaiting_lesson'
    elif target['kind'] not in ('phrase','vocabulary') or not unit:
        reason = 'not_core_vocabulary'
    elif not pdf or target['file_sha256']!=pdf or page not in pages:
        reason = 'source_unverified'
    elif not target['audio'] or en!=target['surface'] or (not pilot and en!=target['display_text']):
        reason = 'missing_recording_or_form'
    elif target.get('audio_sha256') in HELD_CLIPS or not speech_matches(en,target.get('recording'),target=True):
        reason = 'speech_mismatch'
    elif not raw or not zh or not CJK.search(zh):
        reason = 'missing_gloss'
    elif pilot:
        if not source_match(en,raw) or (key(zh) not in key(raw) and loc.get('review_state')!='sample_cross_checked'):
            reason = 'pilot_glossary_check'
    elif entry:
        base = entry.get('senses') or [dict(zh=entry['zh'])]
        pair = entry['term'],base[0]['zh']
        ref_page = entry['file_page']
        if ident in FIXES and FIXES[ident][0][:2]==pair:
            pair = FIXES[ident][1][:2]
            if pair[0]=='on the desk':
                ref_page = 21
        unvoiced = re.sub(r'/[^/\u4e00-\u9fff]{1,60}/',' ',raw)
        if (pair!=(en,zh) or page!=ref_page or unit!=f"{ed}/u{entry['unit']:02}"
            or entry.get('source_type') not in ('unit_glossary','starter_word_builder','alphabetical_index')
            or (loc.get('raw')!=entry['raw'] and ident not in FIXES)):
            reason = 'capture_mismatch'
        elif entry.get('source_type')=='starter_word_builder' and source_match(en,pages[page]['parts'][0]):
            pass
        elif not (ident in FIXES or ((key(en) in key(raw) or key(en) in key(unvoiced)) and CJK.search(raw))):
            reason = 'check_transcription'
        elif ident not in FIXES and ed.startswith('primary-') and (
            entry.get('continuations') or ''.join(CJK.findall(zh)) not in ''.join(CJK.findall(raw))
        ):
            # Distinguish a genuine wrapped gloss from neighbouring rows or watermarks.
            reason = 'check_gloss_continuation'
    else:
        reason = 'missing_source_row'
    try:
        validate(en,zh,'')
    except ValueError:
        reason = 'malformed'
    native = bool(loc.get('source_text') and ed.startswith('yl-en-senior-'))
    proof = '' if pilot else raw
    if ident in FIXES and FIXES[ident][0][1]!=zh:
        # Strip only a verified inflection note directly before a verb label.
        proof = re.sub(r'(?<=[一-龥])\s*\([a-z]+, [a-z]+(?: /[^/]+/)?(?: or [a-z]+, [a-z]+)?\)\s*(?=v[it]?\.)',
                       ' ', proof)
    abbreviation = glossary_abbreviation(en, proof)
    if abbreviation:
        proof = re.sub(r'\babbr[.．]\s*' + abbreviation + r'\b', '', proof, count=1)
    senses = glossary_senses(target['senses'], proof, native, aligned=native and not reason, transcribed=transcribed)
    if abbreviation:
        senses = [dict(s, pos='') if s['pos']=='abbr.' else s for s in senses]
    if ident in FIXES and FIXES[ident][0][1] != FIXES[ident][1][1]:
        # Keep the reviewed typography when OCR only differs in spaces or parentheses.
        corrected = glossary_senses(target['senses'], '')
        def comparable(rows):
            return [(s['pos'], re.sub(r'\s+', '', s['zh']).replace('(', '（').replace(')', '）'))
                    for s in rows]
        if comparable(corrected) == comparable(senses):
            senses = corrected
    problem = glossary_problem(en,zh,senses,'' if pilot else raw,target['senses'],native=native)
    if missing_gloss_span(pages.get(page,{}),entry,raw):
        problem = 'truncated_gloss'
    if problem and reason not in BLOCKED:
        reason = problem
    elif not pilot and not reason and unresolved_parts_of_speech(raw, senses):
        reason = 'unresolved_pos'
    data = dict(en=en,zh=zh,senses=senses,source=pdf,asset=target['audio'],evidence=target['evidence'],
                raw=raw,reference_page=loc.get('reference_page'), captured=target['senses'],
                display=target['display_text'])
    if abbreviation:
        data['abbreviation'] = abbreviation
    if ident in PRIMARY_REFERENCES:
        term, _, refs = PRIMARY_REFERENCES[ident]
        if en != term or loc.get('reference_page') != refs[0]:
            reason = 'capture_mismatch'
        if len(refs) > 1:
            if len(senses) != len(refs):
                reason = 'missing_sense'
            data['sense_pages'] = list(refs)
    # A matching transcript cannot distinguish a spelled-out interjection or a heteronym.
    # Keep the old evidence for quarantined originals, bind replacement audio to its bytes.
    if en.casefold() in RECHECK_HEADWORDS and target.get('audio_sha256') not in HELD_CLIPS:
        data['review_audio_sha256'] = target.get('audio_sha256')
        reason = reason or 'pronunciation_review'
    return make_item(ed,package,ident,'target',unit,page,data,reason)


def practice(db, ed, package, pdf, pages, pairs, samples, pilot):
    rows = db.execute(f"""SELECT t.id,t.kind,t.text_en,t.text_zh,a.id,e.id,e.file_page,e.locator_json,s.file_sha256,a.metadata_json,a.sha256
        FROM deci_course_practice_text t JOIN deci_content_evidence e ON e.id=t.evidence_id
        JOIN deci_content_source s ON s.id=e.source_id AND s.edition_id=t.edition_id
        LEFT JOIN deci_content_asset a ON a.id=t.asset_id AND a.edition_id=t.edition_id AND a.kind='audio' AND {SAFE_AUDIO}
        WHERE t.edition_id=?""",(ed,))
    for ident,kind,en,zh,asset,ev,page,locator,source,meta,audio_sha in rows:
        loc = json.loads(locator)
        place = pages.get(page,{})
        unit = f"{ed}/u{loc['unit_no']:02}" if loc.get('unit_no') else place.get('unit')
        ext = '/extension-' in ident
        if ext:
            unit = None
        reason = None
        if not asset or not CJK.search(zh) or not en.strip():
            reason = 'missing_audio_or_translation'
        elif audio_sha in HELD_CLIPS or not speech_matches(en,meta):
            reason = 'speech_mismatch'
        elif kind=='sentence' and not complete_sentence(en,zh):
            reason = 'incomplete_sentence'
        elif ext:
            if source!=sha256(EXTENSION).hexdigest() or (loc.get('anchor'),en,zh) not in EXTENSION_PAIRS:
                reason = 'extension_mismatch'
            else:
                reason = 'independent_review_required'
        elif not pdf or pdf!=source or not place or not unit or place.get('unit') not in (None,unit):
            reason = 'unverified_source_unit'
        elif kind=='sentence' and suspect_wrap(place,en):
            reason = 'incomplete_sentence'
        elif ident in SENTENCE_FIXES and (
                (source,page,en)!=(SENTENCE_FIXES[ident][0],SENTENCE_FIXES[ident][1],SENTENCE_FIXES[ident][3])
                or en not in (*place.get('transcripts',()), *place.get('unit_quotes',{}).get(unit,()))):
            reason = 'page_text_mismatch'
        elif ident in TRANSLATION_FIXES and (source,page,en,zh) != (
                *TRANSLATION_FIXES[ident][:3],TRANSLATION_FIXES[ident][4]):
            reason = 'page_text_mismatch'
        elif loc.get('adapted'):
            reason = 'adapted_text'
        elif kind=='phrase' and len(en.split())<2:
            reason = 'not_a_phrase'
        elif kind=='phrase' and (unit,en,zh) in pairs:
            pass
        elif INSTRUCTION.search(en):
            reason = 'not_original_sentence'
        elif not has_source_line(place,unit,en):
            reason = 'page_text_mismatch'
        elif not pilot and (unit,page,en,zh) not in samples:
            reason = 'translation_review'
        data = dict(en=en,zh=zh,evidence=ev,source=source,asset=asset,extension=ext)
        # The same recording may be used by both a word card and a phrase.
        if en.casefold() in RECHECK_HEADWORDS and audio_sha not in HELD_CLIPS:
            data['review_audio_sha256'] = audio_sha
            reason = reason or 'pronunciation_review'
        if kind=='phrase' and loc.get('source_sentence'):
            data.update(source_sentence=loc['source_sentence'], sentence_fingerprint=loc['sentence_fingerprint'])
        yield make_item(ed,package,ident,kind,unit,page,data,reason)


def check_exercise_contexts(pages, items):
    """Never infer that an example is true from its presence on a worksheet."""
    risky = {}
    for item in items.values():
        if item['kind'] not in ('sentence','excerpt') or item['reason'] in BLOCKED:
            continue
        data = json.loads(item['payload_json'])
        if data.get('extension'):
            continue
        n = item['file_page']
        p = pages.get(n,{})
        # A stand-alone transcript is not evidence of a sentence boundary.
        sources = [p.get('native_text'), *p.get('blocks',())]
        sources.extend(part for part in p.get('parts',()) if part and clean(part)!=clean(data['en']))
        if missing_sentence_start(data['en'],sources):
            item.update(state='pending',reason='incomplete_sentence')
            continue
        if n not in risky:
            risky[n] = exercise_page([*p.get('parts',()),p.get('native_text'),' '.join(p.get('blocks',()))])
        if not risky[n]:
            continue
        # A separate body passage on a mixed page can be checked line by line.
        # The context note is scoped to the PDF, page and verbatim line. It
        # never promotes a pending item, nor does it approve a translation.
        if (data['source'],n,data['en']) not in REVIEWED_PASSAGES:
            item.update(state='pending',reason='exercise_context_required')


def examples(ed, package, pages, items, maximum):
    """Keep one excerpt per distinct unit sentence and every matching target. No quota."""
    by_unit = defaultdict(lambda:defaultdict(list))
    known = {}
    for item in items.values():
        unit = item['unit_id']
        data = json.loads(item['payload_json'])
        if item['kind']=='target' and unit and item['reason']!='awaiting_lesson':
            for stem in forms(data['en']):
                by_unit[unit][stem].append((item,data))
        if item['kind']=='sentence' and unit:
            known[unit,key(data['en'])] = item
    links = []
    def align(item, line, unit, zh):
        tokens = set(TOKEN.findall(clean(line).lower()))
        seen = set()
        for token in sorted(tokens):
            for word,entry in by_unit[unit].get(token,()):
                if word['id'] in seen:
                    continue
                regex = pattern(entry['en'])
                found = regex and regex.search(clean(line))
                if not found:
                    continue
                seen.add(word['id'])
                form = found[0]
                sense = matched_sense(entry['senses'],zh)
                reason = ('word_pending' if word['state']!='approved' else
                          'sentence_pending' if item['state']!='approved' else
                          'sense_review' if not sense else 'check_suggested_sense')
                links.append(dict(target_id=word['id'],sentence_id=item['id'],matched_form=form,sense_no=sense,
                                  fingerprint=digest(word['fingerprint'],item['fingerprint'],form),
                                  state='pending', reason=reason,reviewer=AUTO))
        return seen
    for item in known.values():
        data = json.loads(item['payload_json'])
        align(item,data['en'],item['unit_id'],data['zh'])
    # First preserve every legacy decision, including rejected readings. Only
    # then admit additional sources, so an earlier PDF hit cannot move a citation.
    def collect(unit, page, p, lines):
        for line in lines:
            if suspect_wrap(p,line):
                continue
            # The old OCR reading may still be present in the immutable text layer.
            if any((sha,n,old)==(p['source'],page,line) for sha,n,old,_ in SENTENCE_FIXES.values()):
                continue
            token = (unit,key(line))
            if token in known:
                continue
            ident = ed+'/excerpt-'+digest(*token)
            data = dict(en=line,zh='',asset=None,source=p['source'],evidence=p['evidence'],extension=False)
            item = make_item(ed,package,ident,'excerpt',unit,page,data,'needs_translation_and_review')
            if align(item,line,unit,''):
                items[ident] = known[token] = item

    for page,p in sorted(pages.items()):
        unit = p['unit']
        if not unit or p['section'] not in ('unit','lesson','lesson_content','textbook','body'):
            continue
        for text in p['parts']:
            lines = [text] if text in p.get('transcripts', ()) else sentences(text,maximum)
            collect(unit,page,p,lines)
    for page,p in sorted(pages.items()):
        for unit,quotes in p.get('unit_quotes',{}).items():
            collect(unit,page,p,quotes)
        if p['unit']:
            for block in p.get('blocks',()):
                collect(p['unit'],page,p,contexts(block,maximum+4))
    return links


def compile_edition(db, ed, package, files):
    sources = [r[0] for r in db.execute("""SELECT file_sha256 FROM deci_content_source
        WHERE edition_id=? AND INSTR(id,'/extension-')=0""",(ed,))]
    if len(sources)!=1:
        raise ValueError(f'Expected one PDF for {ed}')
    pdf = sources[0]
    pilot = ed.startswith('bjpress-')
    file = files.get(pdf if pilot else ed)
    if not file:
        raise ValueError(f'Source package required for {ed}')
    folder = None if pilot else file.parent
    rows, samples = {}, set()
    maximum = 11
    if not pilot:
        if checksum(file)!=package:
            raise ValueError(f'Checked capture changed for {ed}')
        book = json.loads(file.read_bytes())
        if (book['edition']!=ed or book['source_sha256']!=pdf
            or book['review_state'] not in ('ocr_source_checked','source_checked')):
            raise ValueError(f'Unverified source {ed}')
        maximum = {'高中':20,'初中':15,'小学':11}[book['stage']]
        entries = [*book['entries'], *restored_entries(book)]
        proofs = ocr_proof(folder,entries) if book['stage']=='高中' and not ed.startswith('pep-') else ['']*len(entries)
        for j,(entry,proof) in enumerate(zip(entries,proofs,strict=True),1):
            ident = ed+'/vocab-'+str(j).zfill(4 if book['stage']=='小学' else 3)
            rows[ident] = entry,proof
        supplements = folder/'sentence-supplement.json'
        for sample in book['samples']+(json.loads(supplements.read_bytes()) if supplements.exists() else []):
            if not sample.get('adapted') and sample.get('source_en',sample['en'])==sample['en']:
                samples.add((f"{ed}/u{sample['unit']:02}",sample['file_page'],sample['en'],sample['zh']))
    pages = load_pages(db,ed,folder)
    count = attach_original_pages(db,ed,pages,file if pilot else source_pdf(book,files),pdf,extract=True)
    if not count or set(pages)!=set(range(1,count+1)) or any(p['source']!=pdf for p in pages.values()):
        raise ValueError(f'Missing PDF pages {ed}')
    targets = get_targets(db, ed)
    if not pilot and set(rows)!=set(targets):
        raise ValueError(f'Word inventory mismatch {ed}: {len(rows)} vs {len(targets)}')
    items = {}
    pairs = set()
    for ident,target in targets.items():
        entry,proof = rows.get(ident,(None,''))
        item = vocabulary(ed,package,target,entry,proof,pages,pdf,pilot)
        items[ident] = item
        if item['state']=='approved':
            pairs.add((target['unit_id'],target['display_text'],target['meaning_zh']))
    for item in practice(db,ed,package,pdf,pages,pairs,samples,pilot):
        items[item['id']] = item
    for ident,item in items.items():
        hold = SOURCE_HOLDS.get(ident)
        if hold and hold[0]==item['fingerprint']:
            item.update(state='pending', reason='source_review_required')
    links = examples(ed,package,pages,items,maximum)
    check_exercise_contexts(pages,items)
    for phrase in items.values():
        if phrase['kind']!='phrase':
            continue
        parent = json.loads(phrase['payload_json']).get('source_sentence')
        if parent and (parent not in items or items[parent]['reason'] in BLOCKED):
            phrase.update(state='pending',reason='source_review_required')
    return items,links


def stage_capture(conn, file, edition):
    """Stage the complete inventory inside the original import transaction."""
    items, bindings = compile_edition(conn, edition, checksum(file), {edition:file})
    sync(conn.connection, edition, items, bindings)
    return dict(items=len(items), links=len(bindings), state='pending')


def preserve_review(old, row):
    """A resolved block reopens review even when the captured text is identical."""
    if old['fingerprint'] != row['fingerprint'] or old['reason'] == 'source_withdrawn':
        return False
    if row['reason']=='exercise_context_required' and old.get('state')=='rejected':
        return True
    if old['reason'] in BLOCKED or row['reason'] in BLOCKED:
        return old['reason'] == row['reason']
    return True


def suspend_links(connection, edition):
    """An old sense decision must not revive after a word or sentence is held."""
    return connection.exec_driver_sql("""UPDATE deci_course_example_link l
        JOIN deci_course_review_item t ON t.id=l.target_id
        JOIN deci_course_review_item s ON s.id=l.sentence_id
        SET l.state='pending', l.reviewer=%s, l.sense_no=NULL,
            l.reason=CASE WHEN t.state<>'approved' THEN 'word_pending' ELSE 'sentence_pending' END
        WHERE t.edition_id=%s AND l.state='approved'
          AND (t.state<>'approved' OR s.state<>'approved')""",(AUTO,edition)).rowcount


def sync(connection, ed, items, links):
    """Preserve explicit decisions on identical evidence, invalidate changes and withdrawals."""
    lock = connection.exec_driver_sql("SELECT id FROM deci_course_write_lock WHERE id=1 FOR UPDATE").first()
    if not lock:
        raise ValueError('Missing course lock')
    if connection.exec_driver_sql("SELECT package_sha256 FROM deci_course_edition WHERE id=%s",(ed,)).scalar()!=json.loads(next(iter(items.values()))['payload_json'])['package']:
        raise ValueError('Edition changed during review')
    for table, keys, batch in [('deci_course_review_item',('id',),list(items.values())),
                               ('deci_course_example_link',('target_id','sentence_id'),links)]:
        selector = 'edition_id=%s' if len(keys)==1 else 'target_id IN (SELECT id FROM deci_course_review_item WHERE edition_id=%s)'
        current = {tuple(row[k] for k in keys):row for row in connection.exec_driver_sql(
            f"SELECT * FROM {table} WHERE {selector}",(ed,)).mappings()}
        inserts, changes = [],[]
        for row in batch:
            ident = tuple(row[k] for k in keys)
            old = current.pop(ident,None)
            if old is None:
                if row['state']=='approved':
                    row.update(state='pending',reason='awaiting_release')
                inserts.append(row)
            elif preserve_review(old, row):
                # Recompilation must never promote a pending suggestion or undo a decision.
                continue
            else:
                row.update(state='pending',reason=row['reason'] if row['reason'] in BLOCKED else 'evidence_changed')
                changes.append(row)
        if inserts:
            columns = list(inserts[0])
            sql = f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join(['%s']*len(columns))})"
            for start in range(0,len(inserts),250):
                connection.exec_driver_sql(sql,[tuple(r[k] for k in columns) for r in inserts[start:start+250]])
        for row in changes:
            cols = [k for k in row if k not in keys]
            connection.exec_driver_sql(f"UPDATE {table} SET "+','.join(f'{k}=%s' for k in cols)+
                " WHERE "+' AND '.join(f'{k}=%s' for k in keys),tuple(row[k] for k in [*cols,*keys]))
        for ident,old in current.items():
            if old['reason']!='source_withdrawn':
                connection.exec_driver_sql(f"UPDATE {table} SET state='pending',reason='source_withdrawn',reviewer=%s WHERE "+
                    ' AND '.join(f'{k}=%s' for k in keys),(AUTO,*ident))
    suspend_links(connection,ed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-config',type=Path,default=ROOT/'instance/deci.ini')
    parser.add_argument('--root',type=Path,default=ROOT/'instance')
    parser.add_argument('--pilot-pdfs',type=Path)
    parser.add_argument('--edition',action='append')
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args()
    files = sources(args.root,args.pilot_pdfs)
    engine = engine_for(args.mysql_config)
    counts = Counter()
    try:
        with engine.connect() as db:
            if db.exec_driver_sql('SELECT DATABASE()').scalar()!='deci':
                raise ValueError('Expected deci database')
            books = {k:sha for k,sha,meta in db.exec_driver_sql(
                'SELECT id,package_sha256,manifest_json FROM deci_course_edition')
                if json.loads(meta).get('source_review') != 'pdf_review_pending'}
            if args.edition and set(args.edition) - books.keys():
                raise ValueError('Unknown edition or PDF still awaiting a checked teaching package')
        for ed in sorted(set(args.edition or books)):
            with engine.begin() as connection:
                if args.apply:
                    # The same lock protects capture, decisions and recompilation.
                    connection.exec_driver_sql('SELECT id FROM deci_course_write_lock WHERE id=1 FOR UPDATE')
                items,links = compile_edition(MySQLCourseConnection(connection),ed,books[ed],files)
                stats = Counter((i['kind'],i['reason']) for i in items.values())
                stats.update(('link',i['reason']) for i in links)
                if args.apply:
                    sync(connection,ed,items,links)
            counts.update(stats)
            print(ed,len(items),len(links),stats['target','source_verified'],stats['sentence','source_verified'],flush=True)
        print('Source checks (not release counts)',dict(sorted(counts.items())))
        if args.apply:
            with engine.connect() as connection:
                print('Release totals',connection.exec_driver_sql(
                    'SELECT kind,state,count(*) FROM deci_course_review_item GROUP BY kind,state').all())
    finally:
        engine.dispose()


if __name__=='__main__':
    main()
