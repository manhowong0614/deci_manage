"""Guard course imports and apply source-checked field corrections without changing lesson IDs."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deci.course_lab import encoded
from deci.course_mysql import mysql_course_database

FOOTER = re.compile(r'白体词|课程标准|词\s*汇\s*表|超纲词汇|粗词为语境|非加粗词|译林生词|ESPH|[pP]\.\s*\d+\s*$|ႇ'
                    r'|教育科$|外研社$|北师$|师大版$|版社$|玩要|1\s*我$')
BAD_IPA = re.compile(r'[\u3400-\u9fff]|US[nəi]|US$|[!?]|(?:^|/)\s*-|NAmE[^/]*-| / [a-z]+,\s*[a-z]+')


def sentence_corrections():
    rows = Path(__file__).with_name('course_sentence_errata.tsv').read_text(encoding='utf8')
    result = {}
    for row in rows.splitlines():
        ident,sha,page,before,after = row.split('\t')
        if ident in result or before==after or not after.strip():
            raise ValueError(ident)
        result[ident] = sha,int(page),before,after
    return result


def translation_corrections():
    """Bind a bilingual revision to the PDF, original translation and corrected sentence."""
    result = {}
    for row in Path(__file__).with_name('course_translation_errata.tsv').read_text(encoding='utf8').splitlines():
        ident, sha, page, english, old, new = row.split('\t')
        if ident in result or not re.fullmatch('[a-f0-9]{64}', sha) or not english or not new or old == new:
            raise ValueError(ident)
        result[ident] = sha, int(page), english, old, new
    return result


def checked_translation(fixes, ident, sha, page, english, translation):
    if ident not in fixes:
        return translation
    checksum, number, line, old, new = fixes[ident]
    if (checksum, number, line) != (sha, page, english) or translation not in (old, new):
        raise ValueError(f'Recheck translation against source {ident}')
    return new


def form_variants():
    result = {}
    for row in Path(__file__).with_name('course_form_variants.tsv').read_text(encoding='utf8').splitlines():
        ident, sha, page, head, *forms = row.split('\t')
        if (not forms or not all(forms) or len({head, *forms}) != len(forms)+1 or ident in result
                or not re.fullmatch('[a-f0-9]{64}', sha)):
            raise ValueError(ident)
        result[ident] = sha, int(page), head, forms
    return result


def checked_forms(fixes, ident, book, row):
    if ident not in fixes:
        return row
    sha, page, head, forms = fixes[ident]
    if ((sha, page, head) != (book['source_sha256'], row['file_page'], row['term'])
            or not set(row.get('variants', ())).issubset(forms)):
        raise ValueError(f'Recheck variants against source {ident}')
    return dict(row, variants=forms)


def corrections():
    rows = Path(__file__).with_name('course_errata.tsv').read_text(encoding='utf8').splitlines()
    fixes = {}
    for line in rows:
        key, *data = line.split('\t')
        if len(data)==5:
            data.append(data[2])  # No IPA change.
        if len(data) != 6 or key in fixes:
            raise ValueError(key)
        if data[5] == '@part':
            # A component IPA cannot describe the whole phrase.
            if not data[2]:
                raise ValueError(key)
            data[5] = ''
        fixes[key] = (tuple(data[:3]), tuple(data[3:]))
    return fixes


_OCR_ERRORS = {
    'continent':'洲州', 'moo':'哗声', 'malaria':'症疾', 'generate':'引引起', 'clench':'捏紧，紧',
}


def _check_ocr(word, meaning):
    # These OCR substitutions were also present in the earlier text capture.
    # A matching capture cannot be used as the sole evidence for either one.
    if re.search(r'\bpl[.．]\s*[-−‐‑][a-z]+(?:or\s*|\s+or)[-−‐‑][a-z]+', meaning, re.I):
        raise ValueError(f'复数形式的连接词粘连，请核对原页 {word!r} {meaning!r}')
    error = _OCR_ERRORS.get(word.casefold())
    if error and error in meaning.replace(',', '，').replace(' ', ''):
        raise ValueError(f'疑似旧版 OCR 误识，需对照教材原页 {word!r} {meaning!r}')


def validate(word, meaning, ipa):
    _check_ocr(word, meaning)
    if not word.strip() or not re.search(r'[\u3400-\u9fff]', meaning) or FOOTER.search(meaning) or meaning.count('“')!=meaning.count('”'):
        raise ValueError(f'请核对词条或页脚 {word!r} {meaning!r}')
    if re.search(r"[一-龥]\s*(?:['’]\s*clock\b|\d+\s+(?:也|还)[;；])", meaning, re.I):
        raise ValueError(f'疑似相邻词条串行 {word!r} {meaning!r}')
    if re.search(r'[一-龥]\s+(?:\([A-Za-z ]+\)\s*)?[a-z]{3,}\s+[a-z]{2,}\s+[一-龥]', meaning):
        raise ValueError(f'疑似混入下一词组 {word!r} {meaning!r}')
    if BAD_IPA.search(ipa or '') or word in {'ch Unit', 'MyHis favourite colour is ...', "What's yourhis"}:
        raise ValueError(f'请核对斜杠表达与音标 {word!r} {ipa!r}')


def restored_entries(book):
    """Append verified missing lines without renumbering any existing learning target."""
    seen = set()
    path = Path(__file__).with_name('course_restored_entries.tsv')
    for line in path.read_text(encoding='utf8').splitlines():
        edition, count, anchor, previous, page, term, zh, *locator = line.split('\t')
        if edition != book['edition']:
            continue
        entries = book['entries']
        if len(entries)!=int(count):
            raise ValueError(f'Recheck restored rows against the new capture for {edition}')
        if not 1 <= int(anchor) <= len(entries):
            raise ValueError(f'Invalid anchor for {edition}')
        row = entries[int(anchor)-1]
        # A right column can start a unit whose first surviving row is on the next page.
        unit_start = any(u['no']==row['unit'] and u['file_page']==int(page)
                         for u in book.get('units', []))
        prior_page = locator and unit_start and row['file_page']==int(page)+1
        if (row['term']!=previous or (row['file_page']!=int(page) and not prior_page)
                or (term,row['unit']) in seen
                or any(r['term']==term and r['unit']==row['unit'] for r in entries)):
            raise ValueError(f'Recheck glossary row near {previous} in {edition}')
        seen.add((term,row['unit']))
        validate(term, zh, '')
        data = dict(term=term, zh=zh, raw=term+' '+zh, unit=row['unit'], file_page=int(page),
                    column=row['column'], y=None, phonetic='', variants=[], source_type='unit_glossary',
                    correction='course_restored_entries.tsv', after=int(anchor)-int(bool(prior_page)))
        if locator:
            column, reference = map(int, locator)
            if column not in (1,2) or reference <= 0:
                raise ValueError(f'Invalid source for {term}')
            data.update(column=column, reference_page=reference)
        if book.get('stage') in ('初中','高中'):
            data.update(senses=[dict(zh=zh,pos='')], proper=False)
        yield data


def secondary_entries(book):
    """Apply confirmed errata without changing source evidence or target numbers."""
    edits = corrections()
    variants = form_variants()
    for i, row in enumerate(book['entries'],1):
        key = f"{book['edition']}/vocab-{i:03}"
        if key in edits:
            old,new = edits[key]
            senses = row['senses']
            value = (row['term'],senses[0]['zh'],row.get('phonetic') or '')
            if value not in (old,new):
                raise ValueError(f'教材源已更改，请先核对 {key}')
            row = dict(row,term=new[0],phonetic=new[2])
            if old[1]!=new[1]:
                short_form = (senses[0].get('pos')=='abbr.' and row['zh']=='(abbr. '+old[1]
                              and re.fullmatch(r'[A-Z]{2,8}\)\s*'+re.escape(new[1]),old[1]))
                conjugation = (len(senses)>1 and senses[1]['pos'] in ('v.','vt.','vi.')
                               and re.fullmatch(re.escape(new[1])+r' \([a-z]+, [a-z]+(?: or [a-z]+, [a-z]+)?\)',old[1]))
                # Only the first block changes for these explicit errata. Require a
                # matching original and keep every following part of speech intact.
                grammar_note = (senses[0].get('pos') == 'vi. & vt.'
                                and old[1] == '（struck, struck/stricken）' + new[1])
                spacing = (senses[0].get('pos') == 'n.'
                           and old[1] == '（NAmE usuallytransportation）交通运输系统'
                           and new[1] == '（NAmE usually transportation）交通运输系统')
                if conjugation or grammar_note or spacing:
                    if not row['zh'].startswith(senses[0]['zh']):
                        raise ValueError(f'请逐义项修订 {key}')
                    row.update(senses=[dict(senses[0],zh=new[1]),*senses[1:]],
                               zh=row['zh'].replace(old[1],new[1],1))
                elif len(senses)!=1 or (senses[0]['zh']!=row['zh'] and not short_form):
                    raise ValueError(f'请逐义项修订 {key}')
                else:
                    updated = dict(senses[0],zh=new[1])
                    if short_form:
                        updated['pos'] = ''
                    row.update(zh=new[1],senses=[updated])
        for sense in row['senses']:
            _check_ocr(row['term'],sense['zh'])
        if BAD_IPA.search(row.get('phonetic') or ''):
            raise ValueError(f'请复核词头音标 {key}')
        if any(s['zh'].count('“')!=s['zh'].count('”') for s in row['senses']):
            raise ValueError(f'词条引号不完整，请核对 {key}')
        yield checked_forms(variants, key, book, row)
    yield from restored_entries(book)


# First printed page for each headword. For numbered meanings keep all references.
PRIMARY_REFERENCES = {
    'primary-en-1ff52c56c22d/vocab-0104': ('nine', 69, (68,)),
    'primary-en-bab0d025267d/vocab-0105': ('tomorrow', 58, (56,)),
    'primary-en-bab0d025267d/vocab-0106': ('make', 60, (58,)),
    'primary-en-1c51a6592412/vocab-0109': ('colour', 70, (66, 70)),
}


def checked_entries(book):
    edits = corrections()
    variants = form_variants()
    for i, row in enumerate(book['entries'], 1):
        key = f"{book['edition']}/vocab-{i:04}"
        value = row['term'], row['zh'], row.get('phonetic') or ''
        if key in edits:
            old, new = edits[key]
            if value[:2] not in (old[:2], new[:2]) or (old[2] != new[2] and value[2] not in (old[2], new[2])):
                raise ValueError(f'教材源已更改，请先核对 {key}')
            value = new if old[2] != new[2] else (*new[:2], value[2])
            row = dict(row, term=new[0], zh=new[1], phonetic=value[2] or None,
                       correction='course_errata.tsv ' + key)
            if new[0] == 'on the desk':
                row['file_page'] = 21
        if key in PRIMARY_REFERENCES:
            term, old_page, pages = PRIMARY_REFERENCES[key]
            if row['term'] != term or row.get('reference_page') not in (old_page, pages[0]):
                raise ValueError(f'请复核词条引用页 {key}')
            extra = row.get('additional_references')
            if extra and (row['reference_page'], *extra) != pages:
                raise ValueError(f'请逐义核对引用页 {key}')
            row = dict(row, reference_page=pages[0])
        if row.get('additional_references') and key not in PRIMARY_REFERENCES:
            raise ValueError(f'同一词条含多个页码，需逐义核对 {key}')
        text = row['zh'].replace('（','(').replace('）',')')
        if text.count('(') != text.count(')'):
            raise ValueError(f'请核对跨栏或截断的释义 {key}')
        validate(*value)
        yield checked_forms(variants, key, book, row)
    yield from restored_entries(book)


def current(c):
    for row in c.execute("""SELECT t.id, t.display_text, s.meaning_zh, f.id, f.surface, s.evidence_id,
        (SELECT p.ipa FROM deci_form_phonetic p WHERE p.form_id=f.id ORDER BY (p.locale='en-US') DESC,p.variant LIMIT 1)
        FROM deci_learning_target t JOIN deci_target_form f ON f.target_id=t.id AND f.kind='head'
        JOIN deci_target_sense s ON s.target_id=t.id AND s.order_no=1 ORDER BY t.id"""):
        key, word, zh, form, surface, evidence, ipa = row
        yield key, (word, zh, ipa or ''), (form, surface, evidence)


# One historical release had normalised the ellipsis but kept the OCR bracket.
_PREVIOUS = {
    'jj-en-senior-selective2-e91a4a74/vocab-341': ('strengthen', '加强，巩固', ''),
    'primary-en-3641977a92d1/vocab-0060': ('Open', '打开', ''),
    'yl-en-senior-compulsory2-f020c9b2/vocab-239': ('in store for sb.', '即将发生（在某人身上），等待着（某人）', ''),
    'primary-en-690602d82ea8/vocab-0017': ('put away', '将.····收起,把.·····放回原处', ''),
    'primary-en-1ff52c56c22d/vocab-0104': ('nine', "九' clock (表示整点)......点钟", 'naɪn'),
    'primary-en-3641977a92d1/vocab-0027': ('uncle', '伯 姑 姨父', 'ˈʌŋkl'),
    'primary-en-3641977a92d1/vocab-0028': ('aunt', '伯 姑 姨母', 'ɑːnt'),
    'primary-en-bab0d025267d/vocab-0104': ('buy', '买6 也;还', ''),
    "primary-en-161d691f9ccb/vocab-0060": ("let's", "(=let us)让我们]……吧", ""),
    "pep-en-senior-compulsory2-52ec9f7b/vocab-235": ("Jan Tchamani","简·夏曼尼","dʒæn / tʃæˈmæni"),
    "pep-en-senior-compulsory3-65a8dff6/vocab-292": ("leap","跳跃;剧增;剧变 (leapt, leapt or leaped, leaped)","liːp"),
}


def plan(c):
    pending = {}
    fixes = corrections()
    for key, old, ids in current(c):
        if key not in fixes:
            continue
        before, after = fixes.pop(key)
        if old not in (before, after, _PREVIOUS.get(key)) or old[0] != ids[1]:
            raise ValueError((key, old))
        validate(*after)
        if old != after:
            pending[key] = old, after, ids
    if fixes:
        raise ValueError(list(fixes))
    return pending


def apply_one(c, key, old, new, ids, assets):
    a, b, phon = old
    word, zh, ipa = new
    form, _, ref = ids
    if phon != ipa:
        if ipa:
            c.execute('UPDATE deci_form_phonetic SET ipa=? WHERE form_id=? AND ipa=?', (ipa, form, phon))
        else:
            c.execute('DELETE FROM deci_form_phonetic WHERE form_id=? AND ipa=?', (form, phon))
    if (a, b) == (word, zh):
        return
    if a != word:
        c.execute('UPDATE deci_learning_target SET display_text=?,kind=? WHERE id=?',
                  (word, 'phrase' if ' ' in word else 'vocabulary', key))
        c.execute('UPDATE deci_target_form SET surface=? WHERE id=?', (word, form))
        asset = assets[word]
        c.execute("""UPDATE deci_content_recording SET asset_id=?,metadata_json=?
            WHERE form_id=? AND locale='en-US' AND pace='natural'""", (asset['id'], asset['metadata_json'], form))
        if word == 'on the desk':
            c.execute("""UPDATE deci_content_evidence SET file_page=21, locator_json=?
                WHERE id=?""", (encoded(dict(source_type='course_sentence', unit=2, raw='The books are on the desk.',
                                             transcription_correction='第94页表头误入词表，改取同单元第21页搭配')), ref))
    c.execute('UPDATE deci_target_sense SET meaning_zh=? WHERE target_id=? AND order_no=1', (zh, key))
    if '/vocab-' in key:
        edition,number = key.rsplit('/vocab-',1)
        phrase = edition+'/practice-phrase-'+number.zfill(4)
        # A glossary-derived phrase has its own evidence row and voice binding.
        if a != word:
            c.execute("""UPDATE deci_course_practice_text SET text_en=?,text_zh=?,asset_id=?
                WHERE id=? AND edition_id=? AND kind='phrase' AND text_en=? AND text_zh=?""",
                (word,zh,asset['id'],phrase,edition,a,b))
            c.execute("""UPDATE deci_content_evidence SET locator_json=JSON_SET(locator_json,'$.source_text',?)
                WHERE id=? AND JSON_UNQUOTE(JSON_EXTRACT(locator_json,'$.source_text'))=?""",
                (word,phrase+'-ref',a))
        else:
            c.execute("""UPDATE deci_course_practice_text SET text_zh=?
                WHERE id=? AND edition_id=? AND kind='phrase' AND text_en=? AND text_zh=?""",
                (zh,phrase,edition,word,b))
    for item, data in c.execute("""SELECT g.id,g.face_json FROM deci_game_item g
            JOIN deci_lesson_target lt ON lt.id=g.lesson_target_id WHERE lt.target_id=? AND g.game_code='R01'""", (key,)):
        face = json.loads(data)
        for card in face['cards']:
            card['label'] = {'en':word, 'zh':zh}[card['id']]
        c.execute('UPDATE deci_game_item SET face_json=? WHERE id=?', (encoded(face), item))
        c.execute('UPDATE deci_game_item_solution SET feedback=? WHERE item_id=?', (f'{word} · {zh}', item))
    for item, evidence, data, solution in c.execute("""SELECT id,evidence_id,face_json,answer_json
            FROM deci_course_activity WHERE evidence_id=? OR (mode='phrase' AND id LIKE ? AND face_json LIKE ?)""",
            (ref, key.split('/')[0]+'/%', '%"'+a+'"%')):
        face, answer = json.loads(data), json.loads(solution)
        if evidence == ref:
            face['clue'] = zh
            if 'expected' in answer:
                answer['expected'] = word
            if 'accepted' in answer:
                answer['accepted'] = [word.lower()]
        for chip in face.get('options', []):
            if chip['label'] == a:
                chip['label'] = word
        c.execute('UPDATE deci_course_activity SET face_json=?,answer_json=? WHERE id=?',
                  (encoded(face), encoded(answer), item))


def run(engine, config, apply):
    from tools.release_course_practice import voice_assets, add_voice_assets, CourseOSS, textbook_utterance
    with mysql_course_database(engine) as c:
        pending = plan(c)
    print('Pending corrections:', len(pending), flush=True)
    if not apply or not pending:
        return
    uploads = defaultdict(list)
    for key, (old, new, ids) in pending.items():
        if old[0] != new[0]:
            uploads[key.split('/')[0]].append(new[0])
    oss = CourseOSS(config)
    assets = {book:voice_assets(oss, book, words, render_text=textbook_utterance) for book, words in uploads.items()}
    with mysql_course_database(engine, write=True) as c:
        if plan(c) != pending:
            raise ValueError('词库已发生变化')
        for book, group in assets.items():
            add_voice_assets(c, book, group)
        for key, change in pending.items():
            apply_one(c, key, *change, assets.get(key.split('/')[0]))
        from deci.phonics_store import sync_edition
        for edition in {key.split('/')[0] for key in pending}:
            sync_edition(c,edition)
        if plan(c):
            raise ValueError('修订未完全写入')
        for key, value, ids in current(c):
            validate(*value)
        for book, group in assets.items():
            for word, asset in group.items():
                if not c.execute("""SELECT 1 FROM deci_content_recording r JOIN deci_target_form f ON r.form_id=f.id
                        WHERE f.surface=? AND r.asset_id=?""", (word, asset['id'])).fetchone():
                    raise ValueError((book, word))
    print('Corrected', len(pending), 'New recordings', sum(map(len, uploads.values())))


if __name__ == '__main__':
    from import_primary_batch import engine_for
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mysql-config', type=Path, required=True)
    p.add_argument('--oss-config', type=Path, required=True)
    p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    run(engine_for(args.mysql_config), args.oss_config, args.apply)
