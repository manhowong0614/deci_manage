"""Build word-form tracking from verified inflections in bilingual source sentences."""

from collections import Counter, defaultdict
import re

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s
from .challenge_bank import normalize, require
from .challenge_mastery_content import add_forms
from .challenge_materials import option, rotate, text_record
from .challenge_release import CATALOG, install_unit, verify
from .challenge_textbooks import ENGLISH, make_form, matching_glosses, related_sentence, source_rows, supplemental
from .training_levels import TRAINING_LEVELS


VERSION = "textbook-r04-attested-1"
VERB = re.compile(r"(?:^|[^a-z])v(?:[ti])?\.?(?=[^a-z]|$)", re.I)
SINGLE = re.compile(r"[a-z]{3,24}\Z")
IRREGULAR = {
    "begin": ("began", "begun", "beginning"), "bleed": ("bled", "bled", "bleeding"),
    "break": ("broke", "broken", "breaking"),
    "bring": ("brought", "brought", "bringing"), "build": ("built", "built", "building"),
    "choose": ("chose", "chosen", "choosing"), "come": ("came", "come", "coming"),
    "drive": ("drove", "driven", "driving"), "fall": ("fell", "fallen", "falling"),
    "find": ("found", "found", "finding"), "forget": ("forgot", "forgotten", "forgetting"),
    "get": ("got", "gotten", "getting"), "give": ("gave", "given", "giving"), "go": ("went", "gone", "going"),
    "grow": ("grew", "grown", "growing"), "keep": ("kept", "kept", "keeping"),
    "know": ("knew", "known", "knowing"), "learn": ("learnt", "learnt", "learning"),
    "leave": ("left", "left", "leaving"), "lose": ("lost", "lost", "losing"),
    "make": ("made", "made", "making"), "meet": ("met", "met", "meeting"),
    "misunderstand": ("misunderstood", "misunderstood", "misunderstanding"),
    "ride": ("rode", "ridden", "riding"), "rise": ("rose", "risen", "rising"),
    "run": ("ran", "run", "running"), "say": ("said", "said", "saying"),
    "see": ("saw", "seen", "seeing"), "send": ("sent", "sent", "sending"),
    "sing": ("sang", "sung", "singing"), "sit": ("sat", "sat", "sitting"),
    "speak": ("spoke", "spoken", "speaking"), "stand": ("stood", "stood", "standing"),
    "take": ("took", "taken", "taking"), "teach": ("taught", "taught", "teaching"),
    "tell": ("told", "told", "telling"), "think": ("thought", "thought", "thinking"),
    "throw": ("threw", "thrown", "throwing"), "wake": ("woke", "woken", "waking"),
    "wear": ("wore", "worn", "wearing"), "win": ("won", "won", "winning"),
    "withdraw": ("withdrew", "withdrawn", "withdrawing"),
    "write": ("wrote", "written", "writing"),
}
DOUBLING = set("admit commit control drop fit grab nod occur permit plan prefer refer regret rub skip stop trap wrap".split())
FORMS = dict(past="过去式或过去分词", third="第三人称单数", ing="-ing 形式")


def is_verb(row):
    return bool(VERB.search(str(row.get("pos") or "")))


def inflections(word):
    consonant_y = word[-1:] == "y" and word[-2:-1] not in "aeiou"
    third = ("has" if word == "have" else word[:-1] + "ies" if consonant_y else
             word + "es" if word.endswith(("o", "s", "x", "z", "ch", "sh")) else word + "s")
    if word in IRREGULAR:
        past, pp, ing = IRREGULAR[word]
    else:
        repeat = word in DOUBLING
        stem = word + word[-1] if repeat else word
        past = pp = (word[:-1] + "ied" if consonant_y else word + "d" if word.endswith("e") else stem + "ed")
        ing = (word[:-2] + "ying" if word.endswith("ie") else
               word[:-1] + "ing" if word.endswith("e") and not word.endswith("ee") else stem + "ing")
    return {key: kind for key, kind in ((third, "third"), (past, "past"), (pp, "past"), (ing, "ing")) if key != word}


def derive_form(row, difficulty, en, zh, official, *, authored=False):
    head = normalize(row["headword"])
    if not is_verb(row) or not SINGLE.fullmatch(head):
        return
    pair = text_record(en, zh, 5, 22)
    if not pair:
        return
    en, zh = pair
    by_form = inflections(head)
    tokens = list(ENGLISH.finditer(en))
    variants = [token for token in tokens if normalize(token.group()) in by_form]
    if len(variants) != 1:
        return
    match = variants[0]
    actual = normalize(match.group())
    if any(normalize(token.group()) == head for token in tokens):
        return
    if actual in {normalize(other["headword"]) for other in official if other["entry_id"] != row["entry_id"]}:
        # A separately taught homograph is not an unambiguous way to test this lemma.
        return
    sentence_words = {normalize(t.group()) for t in tokens}
    lemma_foils = {}
    for other in official:
        lab = other["headword"]
        lemma = normalize(lab)
        if (SINGLE.fullmatch(lemma) and lemma not in {head, actual} and is_verb(other)
                and not sentence_words.intersection({lemma, *inflections(lemma)})):
            lemma_foils.setdefault(lemma, lab)
    foil_labels = list(lemma_foils.values())[:2]
    distractor_terms = list({normalize(t.group()): t.group() for t in tokens
                             if normalize(t.group()) not in {head, actual} and len(t.group()) > 2}.values())[:2]
    if len(distractor_terms) != 2 or len(foil_labels) != 2:
        return
    opts = dict(position=rotate([option("target", match.group())]
                                + [option(f"position-{i}", token) for i, token in enumerate(distractor_terms)], en),
                lemma=rotate([option("lemma", row["headword"])]
                             + [option(f"lemma-{i}", token) for i, token in enumerate(foil_labels)], [head, en]))
    answer = dict(position="target", lemma="lemma")
    kind = by_form[actual]
    if difficulty == "hard":
        opts["form"] = rotate([option(k, v) for k, v in FORMS.items()], [en, difficulty])
        answer["form"] = kind
    context = (
        en[:match.start()] + "【" + match.group() + "】" + en[match.end():]
        if difficulty == "easy" else en
    )
    instruction = {
        "easy": "找到标出的动词，再选它的教材原形。",
        "normal": f"读{'例句' if authored else '原句'}，找出发生词形变化的教材动词，再选原形。",
        "hard": "找出教材动词的变形，选择原形与变化类型。",
    }[difficulty]
    source = "审校编写例句" if authored else "原句"
    kind_key = "editorial-" if authored else "attested-"
    return make_form(row["entry_id"], "R04", difficulty, kind_key + s.digest([en, actual])[:20],
                     dict(prompt=instruction, context=context, fields=opts),
                     dict(combinations=[answer]),
                     f"{match.group()} 是 {row['headword']} 的{FORMS[kind]}。\n{source}：{en}\n译文：{zh}")


def expand_inflections(edition, original, refs, examples):
    by_id = {row["entry_id"]: row for row in original}
    difficulty_by_tier = {tier: difficulty for _, tier, difficulty in TRAINING_LEVELS.values()}
    count = Counter()
    forms = []
    for word in edition["words"]:
        row = by_id[word["id"]]
        tier = word["word_tier"]
        if count[tier] >= 2 or not is_verb(row):
            continue
        sources = refs.get(normalize(word["headword"]), {})
        reference_glosses = set().union(*sources.values()) if sources else set()
        meanings = matching_glosses(row, reference_glosses)
        if not meanings:
            continue
        for slug, attestations in sources.items():
            if not (attestations & set(meanings)):
                continue
            real = next((f for en, zh in examples.get(slug, ()) if related_sentence(zh, meanings)
                         and (f := derive_form(row, difficulty_by_tier[tier], en, zh, original))), None)
            if real:
                count[tier] += 1
                forms.append((word["id"], real))
                break
    return count, forms


@click.command("deci-r04-release")
@click.option("--publish", is_flag=True, help="仅增补已通过教材词义和真实语境验证的题面。")
@with_appcontext
def release_inflections(publish):
    """Validate and optionally publish ready R04 forms without inventing examples."""
    try:
        books, source = source_rows()
        source = {key: rows for key, rows in source.items() if books[key[0]]["stage"] == "senior"}
        refs, examples = supplemental(source)
        current = {key: e for e in s.records("game_edition", owner=CATALOG)
                  if (key := (e["book_id"], e["unit_id"])) in source}
        by_unit, coverage, added = {}, {}, 0
        for key, edition in current.items():
            tier_counts, forms = expand_inflections(edition, source[key], refs, examples)
            coverage[key] = tier_counts
            words = {w["id"]: w for w in edition["words"]}
            n = sum(add_forms(words[wid], [f]) for wid, f in forms)
            if n:
                edition["version"] = VERSION + "-" + s.digest(edition["words"])[:16]
                verify(edition)
                by_unit[key] = forms
                added += n
        if publish:
            db.session.rollback()
            grouped = defaultdict(list)
            for (book, unit), forms in by_unit.items():
                grouped[book].append((unit, forms))
            difficulty_by_tier = {tier: difficulty for _, tier, difficulty in TRAINING_LEVELS.values()}
            committed = actual_added = 0
            for book, entries in sorted(grouped.items()):
                s.lock(CATALOG)
                for unit, forms in entries:
                    edition = s.get("game_edition", [book, unit], owner=CATALOG)
                    words = {w["id"]: w for w in edition["words"]}
                    require(all(wid in words and difficulty_by_tier.get(words[wid]["word_tier"]) == f["difficulty"]
                                for wid, f in forms), "当前教材主考词或档位已变更")
                    n = sum(add_forms(words[wid], [f]) for wid, f in forms)
                    if n:
                        edition["version"] = VERSION + "-" + s.digest(edition["words"])[:16]
                        verify(edition)
                        official = [(r["entry_id"], r["headword"], r["gloss_zh"]) for r in source[book, unit]]
                        install_unit(edition, books[book]["stage"], official)
                        committed += 1
                        actual_added += n
                db.session.commit()
            added = actual_added
        else:
            committed = len(by_unit)
    except (KeyError, TypeError, ValueError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    active = sum(bool(counts) for counts in coverage.values())
    complete = sum(len(counts) == 3 for counts in coverage.values())
    click.echo(f"{'已发布' if publish else '通过预检'} {committed} 个单元的 {added} 道 R04；真实素材可开局 {active} 个单元，三档覆盖 {complete} 个")

