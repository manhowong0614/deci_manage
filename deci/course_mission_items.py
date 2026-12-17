"""Build lesson-scoped candidates for the published gameplay catalogue."""
import re
from random import Random

from . import course_difficulty as grading, store as s, textbook_games as games, writing_games as writing
from .course_game_material import course_material, course_words

SKILLS = {
    'recognize': ('识词', ('match', 'maze', 'sorting', 'meaning-switch')),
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
MIN_ITEMS = 3
MATCH_SPLIT_PAIRS = 8
MATCH_SECONDS_PER_PAIR = 6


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


def boards(words, rng, stage, *, limit=None, screen_size=None):
    distinct = list(games.eligible_match_pairs(words))
    distinct = distinct[:limit]
    if len(distinct) < 4:
        return []
    single_board = screen_size is None and len(distinct) <= games.MATCH_SINGLE_BOARD_PAIRS
    pairs_per_screen = len(distinct) if single_board else (screen_size or MATCH_SPLIT_PAIRS)
    # Balance the screens so a single leftover pair never plays by itself.
    screens = (len(distinct) + pairs_per_screen - 1) // pairs_per_screen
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
        if single_board and len(pairs) > MATCH_SPLIT_PAIRS:
            question['seconds'] = max(question['seconds'], len(pairs) * MATCH_SECONDS_PER_PAIR)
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


def source_kind(mode):
    if mode == 'match':
        return 'word'
    return writing.SOURCES.get(mode) or (
        'word' if mode in games.WORD_GAMES else 'phrase' if mode in games.PHRASE_GAMES else 'sentence')


def candidates(db, book, lesson, *, salt, modes=PUBLISHED_MODES, lesson_scope=None, match_size=None,
               extension=False, sources=None):
    if extension and (lesson is not None or lesson_scope is not None):
        raise ValueError('原创拓展仅用于全册巩固')
    stage = grading.stage_key(book['stage'])
    maximum = {'primary': 11, 'junior': 15, 'senior': 20, 'university': 24}[stage]
    # Short lessons include explicitly assigned review words. Keep the whole-book list core-only.
    if sources is None:
        sources = {}
    include_review = lesson is not None or lesson_scope is not None
    word_key = ('vocabulary', book['id'], include_review)
    if word_key not in sources:
        sources[word_key] = course_words(db, book['id'], include_review=include_review)
    all_words = sources[word_key]
    earlier = set()
    if lesson and is_review_lesson(lesson):
        earlier = {row['id'] for row in db.execute('SELECT id FROM deci_course_unit WHERE edition_id=? AND unit_no<?',
                                                  (book['id'], lesson['unit_no']))}
    # Sentence builders also use phrase distractors. Word-only rounds need neither text query.
    kinds = {source_kind(mode) for mode in modes}
    if 'sentence' in kinds:
        kinds.add('phrase')
    pools = {}
    for kind in ('word', 'phrase', 'sentence'):
        if kind not in kinds:
            continue
        key = (kind, book['id'], lesson and (lesson.get('id'), lesson['unit_id'], lesson['lesson_no']), extension,
               None if lesson_scope is None else frozenset(lesson_scope))
        if key not in sources:
            rows = course_material(db, kind, book['id'], lesson=lesson, vocabulary=all_words,
                                   earlier_units=earlier, lesson_scope=lesson_scope, extension=extension)
            sources[key] = clean_pool(rows, kind, maximum)
        pools[kind] = list(sources[key])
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
            kind = source_kind(mode)
            pool = pools[kind]
            if mode == 'double-context' and lesson is None and lesson_scope is None:
                pool = games.context_pool(pool)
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
    if lesson is None and lesson_scope is None and not extension:
        missing = [m for m in modes if m not in result and m not in games.WORD_GAMES]
        if missing:
            extra = candidates(db, book, None, salt=salt, modes=missing, extension=True, sources=sources)
            for mode, items in extra.items():
                for q in items:
                    q['extension'] = True
                result[mode] = items
    return result


def graded_skills(pool):
    """Inventory of available graded skills, not a list of prerequisites."""
    return {PUBLISHED_MODES[game] for game, items in pool.items()
            if items and game in PUBLISHED_MODES and game not in COMPARISONS}
