"""Build lesson-scoped candidates for the published gameplay catalogue."""
import re
from random import Random

from . import course_difficulty as grading, store as s, textbook_games as games, writing_games as writing
from .course_game_material import course_material, course_words

SKILLS = {
    'recognize': ('认词', ('match', 'maze', 'sorting', 'meaning-switch')),
    'listen': ('听力', ('courier', 'fireworks', 'sound-scout', 'sound-spell', 'listen-order')),
    'spell': ('拼写', ('mine', 'detective', 'word-vault', 'word-rebuild')),
    'speak': ('口语', ('radio', 'relay', 'picture-reporter')),
    'phrase': ('词组', ('claw', 'blocks', 'phrase-spotlight', 'phrase-edit')),
    'sentence': ('句子', ('camera', 'comic', 'sentence-canvas', 'question-order', 'sentence-translate')),
    'write': ('写作', ('word-label', 'phrase-note', 'word-form', 'sentence-gap', 'sentence-repair', 'postcard', 'double-context')),
}
MODES = {mode: skill for skill, (_, modes) in SKILLS.items() for mode in modes}
RETIRED_MODES = {'question-order', 'picture-reporter', 'word-label'}
PUBLISHED_MODES = {mode: skill for mode, skill in MODES.items() if mode not in RETIRED_MODES}
COMPARISONS = {*SKILLS['speak'][1], 'postcard'}
PRIORITY = {
    'primary': ('recognize', 'spell', 'listen', 'phrase', 'sentence', 'write'),
    'junior': ('recognize', 'sentence', 'listen', 'spell', 'phrase', 'write'),
    'senior': ('sentence', 'write', 'listen', 'phrase', 'recognize', 'spell'),
    'university': ('write', 'sentence', 'listen', 'phrase', 'recognize', 'spell'),
}
MIN_ITEMS = 3


def clean_pool(rows, kind, maximum):
    result, seen = [], set()
    for row in rows:
        line, clue = writing.clean(row['line']), writing.clean(row['clue'])
        if not line or not clue or len(clue) > 180 or line.casefold() in seen:
            continue
        if kind == 'word' and not games.ENGLISH.fullmatch(line):
            continue
        if kind == 'sentence' and not writing.full_sentence(line, maximum):
            continue
        if kind == 'phrase' and not 2 <= len(line.split()) <= 8:
            continue
        # Some source glosses include a verified verb/noun tag inline.
        part = (re.match(r"^(n|v|vi|vt|adj|adv|prep|pron|conj)\.", clue) or [None, ''])[1]
        seen.add(line.casefold())
        result.append({**row, 'line': line, 'clue': clue, 'part': row.get('part') or part})
    return result


def item(face, answer, references, stage):
    key = s.digest(sorted(str(row['id']) for row in references))
    source = ' '.join(row['line'] for row in references)
    refs = [{k: row[k] for k in ('id', 'line', 'clue')} for row in references]
    return dict(id=s.uid(), key=key, face=face, answer=answer, references=refs,
                lesson_numbers=sorted({row['lesson_no'] for row in references if isinstance(row.get('lesson_no'), int)}),
                **grading.rate(face, answer, source, stage))


def boards(words, rng, stage, *, limit=None, screen_size=8):
    distinct = list(games.eligible_match_pairs(words))
    distinct = distinct[:limit]
    if len(distinct) < 4:
        return []
    # Balance the screens so a single leftover pair never plays by itself.
    screens = (len(distinct) + screen_size - 1) // screen_size
    size, extra = divmod(len(distinct), screens)
    items = []
    start = 0
    for index in range(screens):
        end = start + size + (index < extra)
        rows = distinct[start:end]
        start = end
        cards, pairs = [], []
        for row in rows:
            en, zh = s.uid(), s.uid()
            cards += [dict(id=en, side='en', label=row['line']), dict(id=zh, side='zh', label=row['meaning'])]
            pairs.append([en, zh])
        rng.shuffle(cards)
        face = games.question('pair', '消除意思相同的一组词卡', cards=cards)
        question = item(face, pairs, rows, stage)
        question['pair_weight'] = question['weight']
        question['weight'] *= len(pairs)
        items.append(question)
    return items


def writing_face(mode, row, maximum):
    head = row['headword']
    if mode == 'phrase-note':
        head = next((word for word in writing.WORD.findall(row['line'].casefold()) if len(word) >= 3), '')
    built = writing.build_item(mode, dict(row, headword=head, gloss_zh=row['clue']), max_words=maximum)
    if not built:
        return None
    return dict(built.public(), kind='typed'), built.answer, [row]


def is_review_lesson(lesson):
    return bool(re.search(r'\brevision\b|\breview\b|复习', lesson['unit_title']+' '+lesson['title'], re.I))


def question_scope(book, lesson, full_book):
    if full_book:
        return '全册题目'
    number = lesson['unit_no']
    unit = book['unit_labels'].get(str(number)) or f'Unit {number}'
    end = lesson['lesson_no']
    label = book['label']
    if is_review_lesson(lesson):
        return f'{unit} · 截至本{label}（含前序单元）'
    if end == 1:
        return f'{unit} · 第 1 {label}'
    return f'{unit} · 第 1–{end} {label}'


def candidates(db, book, lesson, *, salt, modes=PUBLISHED_MODES, lesson_scope=None, match_size=8):
    stage = grading.stage_key(book['stage'])
    maximum = {'primary': 11, 'junior': 15, 'senior': 20, 'university': 24}[stage]
    all_words = course_words(db, book['id'])
    earlier = set()
    if lesson and is_review_lesson(lesson):
        earlier = {row['id'] for row in db.execute('SELECT id FROM deci_course_unit WHERE edition_id=? AND unit_no<?',
                                                  (book['id'], lesson['unit_no']))}
    pools = {kind: clean_pool(course_material(db, kind, book['id'], lesson=lesson, vocabulary=all_words,
                                             earlier_units=earlier, lesson_scope=lesson_scope), kind, maximum)
             for kind in ('word', 'phrase', 'sentence')}
    rng = Random(salt)
    for rows in pools.values():
        rng.shuffle(rows)
        if lesson:
            rows.sort(key=lambda row: row.get('lesson_no') != lesson['lesson_no'])
    if lesson_scope is not None:
        for kind, rows in pools.items():
            by_lesson = {}
            for row in rows:
                by_lesson.setdefault(row['lesson_no'], []).append(row)
            # Mix lessons before each game's candidate limit is applied.
            pools[kind] = [batch[index] for index in range(max(map(len, by_lesson.values()), default=0))
                           for batch in by_lesson.values() if index < len(batch)]
    size = 3 if stage == 'primary' else 4
    result = {}
    for mode in modes:
        if mode == 'match':
            base = {'primary': 6, 'junior': 8, 'senior': 10, 'university': 12}[stage]
            limit = min(20, base + 2*(lesson['lesson_no']-1)) if lesson else None
            items = boards(pools['word'], rng, stage, limit=limit, screen_size=match_size)
        else:
            kind = writing.SOURCES.get(mode) or (
                'word' if mode in games.WORD_GAMES else 'phrase' if mode in games.PHRASE_GAMES else 'sentence')
            pool = pools[kind]
            items, seen = [], set()
            for row in pool:
                if mode in writing.SOURCES:
                    outcome = writing_face(mode, row, maximum)
                elif kind == 'word':
                    outcome = games.word_item(mode, row, pool, rng, size, max_letters=24)
                elif kind == 'phrase':
                    outcome = games.phrase_item(mode, row, pool, rng, size)
                else:
                    outcome = games.sentence_item(mode, row, pool, pools['phrase'], rng, size)
                if not outcome:
                    continue
                face, answer, refs = outcome
                if face['kind'] == 'typed' and games.ENGLISH.fullmatch(answer):
                    face['answer_length'] = len(answer)
                q = item(face, answer, refs, stage)
                if q['key'] not in seen:
                    items.append(q)
                    seen.add(q['key'])
                if len(items) >= 24:
                    break
        # Availability is independent of question count when looking at a specific
        # rendered answer; the minimum here ensures an assessment has enough evidence.
        minimum = 1 if mode in COMPARISONS or mode == 'match' else MIN_ITEMS
        if len(items) >= minimum:
            result[mode] = items
    return result


def required_skills(stage, available, lesson):
    eligible = {PUBLISHED_MODES[mode] for mode in available if mode in PUBLISHED_MODES and mode not in COMPARISONS}
    order = [skill for skill in PRIORITY[stage] if skill in eligible]
    if len(order) <= 2:
        return order
    anchor = order.pop((lesson['unit_no'] - 1) % min(3, len(order)))
    companion = order[(lesson['unit_no'] + lesson['lesson_no'] - 2) % len(order)]
    return [anchor, companion]
