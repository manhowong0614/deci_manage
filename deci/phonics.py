"""Deterministic grapheme alignment. No spelling-only guesses are published."""

from collections import defaultdict
from functools import lru_cache
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re

VERSION = "align-1"
RULES = {
    "short": ("短元音", 1),
    "consonant": ("基础辅音", 1),
    "long": ("长元音", 2),
    "pair": ("元音组合", 2),
    "blend": ("辅音组合", 2),
    "split": ("分离式元音", 2),
    "r": ("R 控制元音", 3),
    "silent": ("不发音字母", 3),
    "weak": ("弱读元音", 3),
    "other": ("特殊拼读", 3),
}
# The keys are also the suffixes of bundled ph-*.mp3 clips.
PHONES = dict(
    zip(
        "ah ae uh aw au ai b ch d dh eh er ei f g h ih ii j k l m n ng ou oi p r s sh t th uu u v w y z zh schwa ar".split(),
        "ɑ æ ʌ ɔ aʊ aɪ b tʃ d ð ɛ ɝ eɪ f ɡ h ɪ i dʒ k l m n ŋ oʊ ɔɪ p ɹ s ʃ t θ ʊ u v w j z ʒ ə ɚ".split(),
        strict=True,
    )
)
TIPS = dict(
    zip(
        PHONES,
        (
            "嘴巴张开，舌头稍向后。",
            "张大嘴，嘴角向两边咧。",
            "下巴放松，短促发音。",
            "嘴唇微圆，舌头后缩。",
            "张开嘴，再滑向圆唇。",
            "从张口滑向微笑。",
            "双唇闭合再打开，声带振动。",
            "舌尖稍后，短促送气。",
            "舌尖抵上齿龈再放开，声带振动。",
            "舌尖轻触上下齿之间，声带振动。",
            "嘴巴微张，舌尖轻抵下齿。",
            "舌头稍向后卷，保持发音。",
            "从半张嘴滑向微笑。",
            "上齿轻触下唇，吹气。",
            "舌后部抬起再放开，声带振动。",
            "张开嘴，轻轻哈气。",
            "嘴唇放松，短促发音。",
            "嘴角向两边拉，舌位高。",
            "舌尖稍后，声带振动。",
            "舌后部抬起再放开，送气。",
            "舌尖抵上齿龈，气流从两侧通过。",
            "闭上嘴唇，让声音从鼻子出来。",
            "舌尖抵上齿龈，用鼻音。",
            "舌后部抬起，用鼻音。",
            "嘴唇逐渐收圆。",
            "从圆唇滑向微笑。",
            "双唇闭合再打开，送气。",
            "舌尖稍后，不碰上颚。",
            "舌尖靠近上齿龈，轻轻吹气。",
            "嘴唇微向前，发嘘声。",
            "舌尖抵上齿龈再放开，送气。",
            "舌尖轻放在上下齿之间，吹气。",
            "嘴唇微圆，放松短读。",
            "双唇收圆向前。",
            "上齿轻触下唇，声带振动。",
            "嘴唇先收圆再打开。",
            "舌前部抬高，向后面的元音滑动。",
            "舌尖靠近上齿龈，声带振动。",
            "嘴唇微向前，声带振动。",
            "口腔放松，轻轻发音。",
            "轻读，舌头稍向后卷。",
        ),
        strict=True,
    )
)
IPA = {value: key for key, value in PHONES.items()}
SHORT = {"a": "ae", "e": "eh", "i": "ih", "o": "ah", "u": "uh"}
LONG = {"a": "ei", "e": "ii", "i": "ai", "o": "ou", "u": "u"}
VOWELS = set("ah ae uh aw au ai eh er ei ih ii ou oi uu u schwa ar".split())
HOLD = set(
    "read lead live close record present minute wind tear bow desert row wound bass object use project refuse produce does resume content contract conduct permit".split()
)


@lru_cache(maxsize=1)
def dictionary():
    with gzip.open(Path(__file__).with_name("phonics_cmu.json.gz"), "rt", encoding="utf8") as f:
        return json.load(f)


def normalized(value):
    return (
        value.replace("g", "ɡ")
        .replace("r", "ɹ")
        .replace("ɒ", "ɑ")
        .replace("əʊ", "oʊ")
        .replace("ɜɹ", "ɝ")
        .replace("əɹ", "ɚ")
    )


def parse_ipa(raw):
    clean = normalized(re.sub(r"[ˈˌ.ː/]", "", raw.strip()))
    sounds = []
    while clean:
        token = clean[:2] if clean[:2] in IPA else clean[0]
        if token not in IPA:
            return ()
        sounds.append(IPA[token])
        clean = clean[len(token) :]
    return tuple(sounds)


def source_key(word, ipa="", locale="", variant=""):
    signature = json.dumps([word.lower(), ipa or "", locale or "", variant or ""], ensure_ascii=False)
    return sha256(signature.encode()).hexdigest()[:40]


def reading(word, raw, locale):
    # Use en-US for US audio, allow equivalent textbook transcription conventions.
    stated = parse_ipa(raw) if raw else ()
    if raw and not stated:
        return (), "textbook", "unsupported_ipa"
    if word in HOLD or (word in dictionary() and not dictionary()[word]):
        if not (stated and locale == "en-US"):
            return stated, "textbook" if raw else "cmudict", "ambiguous"
    us = tuple(IPA[normalized(v)] for v in dictionary().get(word) or [])
    if stated and us and stated != us:
        return stated, "textbook", "pronunciation_conflict"
    if stated:
        return stated, "textbook", ""
    return (us, "cmudict", "") if us else ((), "none", "missing_ipa")


OPTIONS = defaultdict(list)


def add(pattern, phones, category):
    for letters in pattern.split():
        for value in phones.split():
            OPTIONS[letters[0]].append((letters, tuple(value.split("+")), category))


for letter, key in SHORT.items():
    add(letter, key, "short")
for letter, key in LONG.items():
    add(letter, key, "long")
add("u", "y+u", "long")
add("a e i o u", "schwa", "weak")
add("y", "ii ih ai", "long")
add("a", "ah aw", "other")
add("o", "aw uh u uu", "other")
add("e", "ih", "other")
add("i", "ii", "other")
add("u", "uu", "other")
for letter in "bcdfghjklmnprstvwxyz":
    for key in {"c": "k s", "g": "g j", "s": "s z", "x": "k+s g+z z"}.get(letter, letter).split():
        add(letter, key, "consonant")
        if letter in "bdfgklmnprstz":
            add(letter * 2, key, "blend")
for spell, sound in [
    ("sh", "sh"),
    ("th", "th dh"),
    ("ch", "ch k sh"),
    ("ph", "f"),
    ("ck", "k"),
    ("ng", "ng"),
    ("nk", "ng+k"),
    ("qu", "k+w k"),
    ("wh", "w h"),
    ("tch", "ch"),
    ("dge", "j"),
    ("gh", "f g"),
    ("sc", "s"),
    ("n", "ng"),
    ("ti ci si", "sh"),
    ("si", "zh"),
    ("ed", "d t"),
]:
    add(spell, sound, "blend")
for spell, sound in [
    ("ee ea ie ei ey", "ii"),
    ("ea", "eh ei"),
    ("ai ay ei ey", "ei"),
    ("oa ow oe", "ou"),
    ("oo", "uu u uh"),
    ("oy oi", "oi"),
    ("ou ow", "au"),
    ("ou", "uh u"),
    ("aw au al", "aw"),
    ("igh ie", "ai"),
    ("ew ue ui", "u y+u"),
    ("ei", "ai"),
    ("ough", "ou"),
    ("au", "ah"),
]:
    add(spell, sound, "pair")
add("ir er ur or ear", "er ar", "r")
add("ar", "ar ah+r", "r")
add("or", "aw+r", "r")
add("air are", "eh+r", "r")
add("ear eer", "ih+r", "r")
add("le", "schwa+l", "weak")
for letters, key in [("kn gn", "n"), ("wr", "r"), ("mb", "m"), ("rh", "r"), ("lk", "k")]:
    add(letters, key, "silent")


def segment(word, pos, sounds, rule):
    text = "".join(("_" if n and i != pos[n - 1] + 1 else "") + word[i] for n, i in enumerate(pos))
    return dict(letter=text, positions=list(pos), phones=list(sounds), rule=rule)


def align(word, phones):
    """Match both sequences completely. Prefer the shortest unambiguous grouping."""

    @lru_cache(None)
    def solve(i, j):
        if i == len(word):
            return ((),) if j == len(phones) else ()
        paths = []
        for letters, keys, rule in OPTIONS[word[i]]:
            end = i + len(letters)
            if word.startswith(letters, i) and phones[j : j + len(keys)] == keys:
                first = segment(word, range(i, end), keys, rule)
                paths.extend((first, *rest) for rest in solve(end, j + len(keys)))
        # Silent final e is part of the vowel spelling in cake, like, cube.
        if i + 3 == len(word) and word.endswith("e") and word[i] in LONG and word[i + 1] not in "aeiouy":
            for seq in [(LONG[word[i]],), ("y", "u") if word[i] == "u" else ()]:
                if seq and phones[j : j + len(seq)] == seq:
                    for letters, keys, rule in OPTIONS[word[i + 1]]:
                        if letters == word[i + 1] and phones[j + len(seq) :] == keys:
                            paths.append((segment(word, [i, i + 2], seq, "split"), segment(word, [i + 1], keys, rule)))
        if i == len(word) - 1 and word[i] == "e" and i and j == len(phones):
            paths.append((segment(word, [i], (), "silent"),))
        if not paths:
            return ()
        length = min(map(len, paths))
        unique = []
        for p in paths:
            if len(p) == length and p not in unique:
                unique.append(p)
        return tuple(unique[:2])

    result = solve(0, 0)
    return list(result[0]) if len(result) == 1 else []


def validate(word, phones, parts):
    if not parts or not phones or not re.fullmatch("[a-z]{2,16}", word):
        return False
    positions, actual = [], []
    last = -1
    for part in parts:
        pos, keys, rule = part["positions"], part["phones"], part["rule"]
        if (
            not pos
            or rule not in RULES
            or pos[0] <= last
            or sorted(pos) != pos
            or any(type(n) != int or not 0 <= n < len(word) for n in pos)
            or any(k not in PHONES for k in keys)
            or (not keys and rule != "silent")
            or segment(word, pos, keys, rule)["letter"] != part["letter"]
        ):
            return False
        last = pos[0]
        positions.extend(pos)
        actual.extend(keys)
    return sorted(positions) == list(range(len(word))) and tuple(actual) == tuple(phones)


def generate(word, raw="", locale="", variant=""):
    word = word.lower()
    row = dict(
        id=source_key(word, raw, locale, variant),
        word=word,
        locale=locale or "en-US",
        variant=variant or "default",
        source_ipa=raw,
        source_name="none",
        ipa="",
        status="review",
        reason="",
        version=VERSION,
        reviewer="",
        parts=[],
    )
    if not re.fullmatch("[a-z]{2,16}", word):
        row["reason"] = "unsupported_word"
        return row
    phones, source, reason = reading(word, raw, locale)
    parts = align(word, phones) if phones and not reason else []
    row.update(ipa="".join(PHONES[p] for p in phones), source_name=source)
    if reason or not validate(word, phones, parts):
        row["reason"] = reason or "alignment"
    else:
        row.update(status="verified", parts=parts)
    return row
