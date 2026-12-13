"""Read-only writing practice from the imported textbook vocabulary and examples."""

from dataclasses import dataclass
from random import SystemRandom
import re
import unicodedata

from flask import Blueprint, current_app, jsonify, request
from itsdangerous import BadData, URLSafeTimedSerializer

from .course_game_material import course_material, practice_books, practice_database, round_level, round_question_count


writing = Blueprint("writing_games", __name__, url_prefix="/deci/v1/writing")
TEXTBOOK_CATEGORIES = {"primary", "junior", "senior"}
DEFAULT_BOOK = "PEPXiaoXue3_1"
MIN_ROUND_SIZE = 3
SOURCES = {
    "word-label": "word",
    "phrase-note": "phrase",
    "word-form": "sentence",
    "sentence-gap": "sentence",
    "sentence-repair": "sentence",
    "postcard": "sentence",
}
WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
SIMPLE_WORD = re.compile(r"[a-z]{3,16}")
CLEAN_LINE = re.compile(r"[A-Za-z0-9 ,.'!?;:—-]+")
PUNCTUATION = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})
BASIC_WORDS = set("""a an the i you he she it we they me him her us them my your his its our their
    am is are was were be been do does did don't doesn't didn't can could will would shall should
    have has had to of on in at for from with as or and if so not no yes here there this that these those
    some any all many much one two three four five six seven eight nine ten very more most now then
    also up down out by near over about today tomorrow yesterday every after before where what when
    who how why that's it's i'm you're he's she's we're they're likes like see saw go goes went
    come comes came get got say said look looks eat ate take took make made let play new old little
    big good want need know morning afternoon evening day time home school name""".split())


@dataclass(frozen=True)
class Item:
    prompt: str
    clue: str
    hint: str
    answer: str
    reference: str

    def public(self):
        face = dict(prompt=self.prompt, clue=self.clue, hint=self.hint)
        if WORD.fullmatch(self.answer):
            face['answer_length'] = len(self.answer)
        return face


def clean(value):
    normalized = " ".join(unicodedata.normalize("NFKC", value or "").translate(PUNCTUATION).split())
    return re.sub(r"\s+([.,!?;:])", r"\1", normalized)


def full_sentence(line, max_words=11):
    return bool(CLEAN_LINE.fullmatch(line) and line[0].isupper() and line[-1] in ".!?"
                and not re.search(r"[.!?]", line[:-1])
                and 3 <= len(WORD.findall(line)) <= max_words and len(line) <= (100 if max_words == 11 else 180))


def forms(word):
    """Regular forms only. The answer must occur verbatim in the source sentence."""
    if word.endswith(("s", "x", "z", "ch", "sh")):
        plural = word + "es"
    elif len(word) > 2 and word.endswith("y") and word[-2] not in "aeiou":
        plural = word[:-1] + "ies"
    else:
        plural = word + "s"
    past = word + "d" if word.endswith("e") else word + "ed"
    progressive = (word[:-1] if word.endswith("e") and not word.endswith(("ee", "ye")) else word) + "ing"
    return {plural, past, progressive}


def mask(line, accepted):
    matches = [match for match in WORD.finditer(line) if match[0].casefold() in accepted]
    if len(matches) != 1:
        return None
    found = matches[0]
    return line[:found.start()] + "____" + line[found.end():], found[0]


def build_item(mode, record, *, max_words=11):
    clue = clean(record["gloss_zh"])
    line = clean(record["line"])
    word = clean(record["headword"]).casefold()
    if not clue or len(clue) > 120 or not re.search(r"[\u3400-\u9fff]", clue):
        return None
    if not (SIMPLE_WORD.fullmatch(word) if max_words == 11 else re.fullmatch(r'[a-z]{2,24}', word)):
        return None
    if mode == "word-label":
        if len(clue) > 48 or word in WORD.findall(clue.casefold()):
            return None
        return Item("", clue, f"{len(word)} 个字母，首字母 {word[0]}", word, word)
    if mode == "phrase-note":
        if not CLEAN_LINE.fullmatch(line) or not 2 <= len(WORD.findall(line)) <= 6 or len(line) > 52:
            return None
    elif not full_sentence(line, max_words):
        return None
    line_words = {part.casefold() for part in WORD.findall(line)}
    if mode in ("sentence-repair", "postcard") and not line_words.intersection({word, *forms(word)}):
        return None
    if mode in ("phrase-note", "sentence-gap", "word-form"):
        hidden = mask(line, {word, *forms(word)} if mode == "word-form" else {word})
        if hidden:
            prompt, answer = hidden
            if answer.casefold() in WORD.findall(clue.casefold()):
                return None
            hint = f"原形 {word} · {len(answer)} 个字母" if mode == "word-form" else f"{len(answer)} 个字母"
            return Item(prompt, clue, hint, answer, line)
        return None
    if mode == "sentence-repair":
        return Item(line[0].lower() + line[1:-1], clue, "检查句首大写和句末标点", line, line)
    parts = list(WORD.finditer(line))
    start = line[:parts[0 if len(parts) <= 4 else 1].end()]
    return Item("", clue, f"从 {start} 开始", line, line)


def catalogue():
    with practice_database() as conn:
        return practice_books(conn)


def materials(mode, book, material_id=None):
    source = SOURCES[mode]
    with practice_database() as conn:
        rows = course_material(conn, source, book)
    result = []
    for row in rows:
        if material_id is not None and row['id'] != material_id:
            continue
        if source == 'phrase':
            head = next((word for word in WORD.findall(row['line'].casefold()) if SIMPLE_WORD.fullmatch(word)), '')
        else:
            head = row['headword']
        result.append(dict(row, headword=head, gloss_zh=row['clue']))
    return result


def signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="deci-writing-practice-v1")


def writing_error(code, message, status=400):
    return jsonify(code=code, message=message), status


def ranked_pool(mode, book, level):
    candidates = [(row, item) for row in materials(mode, book["id"]) if (item := build_item(mode, row))]
    random = SystemRandom()
    random.shuffle(candidates)
    unique = {}
    for row, item in candidates:
        unique.setdefault(item.reference.casefold(), (row, item))
    candidates = list(unique.values())
    candidates.sort(key=lambda row: len(row[1].reference)//8, reverse=level>=4)
    return candidates


@writing.get("/books")
def books():
    fields = ('id', 'title', 'stage', 'level', 'edition', 'volume', 'cover_url')
    items = [{key: book[key] for key in fields} for book in catalogue()]
    default = items[0]['id'] if items else None
    return jsonify(items=items, default=default)


@writing.get("/round")
def round_items():
    mode, book = request.args.get("mode"), request.args.get("book")
    if mode not in SOURCES or not book or len(book) > 100:
        return writing_error("WRITING_INPUT", "请选择教材和写作玩法。")
    selected = next((item for item in catalogue() if item["id"] == book), None)
    if not selected:
        return writing_error("WRITING_BOOK", "请选择可用的教材。", 404)
    level = round_level(request.args.get('level'))
    pool = ranked_pool(mode, selected, level)
    if len(pool) < MIN_ROUND_SIZE:
        return writing_error("WRITING_EMPTY", "这本教材的题量暂时不足，请在本页切换教材。", 404)
    levels = min(6, max(1,len(pool)-4))
    level = min(level,levels)
    tickets = signer()
    result = [dict(**item.public(), ticket=tickets.dumps([mode, book, row["id"]]))
              for row, item in pool[:round_question_count(level)]]
    return jsonify(items=result, level=level, total_levels=levels)


@writing.post("/check")
def check_answer():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("ticket"), str) or len(data["ticket"]) > 512:
        return writing_error("WRITING_INPUT", "请重新打开这一轮。")
    answer = data.get("answer")
    if not isinstance(answer, str) or len(answer) > 180 or not clean(answer):
        return writing_error("WRITING_INPUT", "请先写下你的答案。")
    try:
        mode, book, material_id = signer().loads(data["ticket"], max_age=3600)
    except BadData:
        return writing_error("WRITING_EXPIRED", "这一轮已过期，请再开一轮。", 410)
    source = materials(mode, book, material_id)
    item = build_item(mode, source[0]) if source else None
    if not item:
        return writing_error("WRITING_EXPIRED", "这道题已更新，请再开一轮。", 410)
    typed = clean(answer)
    correct = typed == item.answer if mode == "sentence-repair" else typed.casefold() == item.answer.casefold()
    verdict = "compare" if mode == "postcard" else "correct" if correct else "review"
    return jsonify(verdict=verdict, answer=item.answer, reference=item.reference, clue=item.clue)
