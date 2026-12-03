"""Conservative paraphrase exercises built from matched bilingual source material."""

from collections import Counter, defaultdict
from pathlib import Path
import re

import click
from flask.cli import with_appcontext
from sqlalchemy.exc import OperationalError

from ext import db
from . import store as s
from .audio_level_depth import disable_map, merge
from .challenge_bank import normalize, require
from .challenge_extensions import has_term
from .challenge_materials import option, rotate, text_record
from .challenge_release import selected_level_inventory
from .challenge_textbooks import gloss_parts, make_form, related_sentence, source_rows, supplemental
from .h04_audio import write_json
from .lexical_level_depth import DATA, LEXEME, publish_packages
from .seven_games import anchor, catalogue, editions_for
from .training_levels import TRAINING_LEVELS
from .wordnet_lexical import read_glosses

VERSION = "textbook-attested-paraphrase-1"
GAMES = ("R02", "R07", "W06")
NOUN_DEF = re.compile(r"(?P<article>a|an|the) (?P<body>[a-z][a-z ,'’-]{5,95})[.]?\Z", re.I)
PREDICATE = re.compile(
    r"(?:(?:able|unable|ready|willing|unwilling|likely|unlikely|eager) to [a-z][a-z ,'’-]{4,90}"
    r"|(?:having|showing|requiring|causing|containing|lacking|relating to|consisting of) [a-z][a-z ,'’-]{4,90})[.]?\Z",
    re.I,
)
COPULA = r"(?:is|are|was|were|seems?|seemed|remains?|remained|felt|looks?|looked)"
MODAL = r"(?:can|could|will|would|shall|should|must|may|might|to)"
VERB_DEF = re.compile(r"to (?P<body>[a-z][a-z ,'’-]{5,95})[.]?\Z", re.I)
TOO_GENERAL = re.compile(r"^(?:someone|something|a thing|a person or thing|an object)(?:\W|$)", re.I)
STOP = set("the a an of to by and from or was were be as in on with that is for had will it may".split())
FACT_SWAPS = (
    ("in the morning", "in the evening"),
    ("on Monday", "on Friday"),
    ("in summer", "in winter"),
    ("before lunch", "after lunch"),
    ("before dinner", "after dinner"),
    ("twice", "once"),
    ("indoors", "outdoors"),
    ("quietly", "loudly"),
    ("slowly", "quickly"),
    ("on the left", "on the right"),
)


def token_pattern(term):
    return r"(?<![\w'’-])" + re.escape(term) + r"(?![\w'’-])"


def carry_case(new, old):
    return new[:1].upper() + new[1:] if old[:1].isupper() else new


def paraphrase_sentence(head, part, definition, sentence):
    """Replace a real lexical span only in a compatible, bounded syntactic slot."""
    definition = " ".join(definition.strip().split())
    if not definition or has_term(definition, head) or TOO_GENERAL.match(definition):
        return None
    if len(re.findall(token_pattern(head), sentence, flags=re.I)) != 1:
        return None
    if part == "n" and (gloss := NOUN_DEF.fullmatch(definition)):
        # Keep the source determiner and keep the definition as a complete NP.
        old = re.search(r"(?<![\w'’-])(?P<article>the|an?) " + re.escape(head) + r"(?![\w'’-])", sentence, re.I)
        if not old or gloss["article"].lower() == "the" and old["article"].lower() != "the":
            return None
        article = "the" if old["article"].lower() == "the" else gloss["article"].lower()
        new = article + " " + gloss["body"]
    elif part == "a" and PREDICATE.fullmatch(definition):
        # Relative / participial definitions only work in a predicate, not before a noun.
        old = re.search(rf"(?<= )({COPULA}) ({re.escape(head)})(?=[.!?,;]|$)", sentence, re.I)
        if not old:
            return None
        new = old[1] + " " + definition.rstrip(".")
    elif part == "v" and (gloss := VERB_DEF.fullmatch(definition)):
        # Restrict this case to intransitive/end-of-clause slots, so a definition
        # with an object cannot be inserted before a second object.
        old = re.search(rf"(?<= )({MODAL}) ({re.escape(head)})(?=[.!?,;]|$)", sentence, re.I)
        if not old or has_term(gloss["body"], "something") or has_term(gloss["body"], "someone"):
            return None
        new = old[1] + " " + gloss["body"]
    else:
        return None
    result = sentence[:old.start()] + carry_case(new, old.group()) + sentence[old.end():]
    if len(result) <= 220 and not has_term(result, head) and normalize(result) != normalize(sentence):
        return result
    return None


def sentence_tokens(sentence, head):
    return set(re.findall("[a-z]{2,}", normalize(sentence))) - set(head.split()) - STOP


def distinct_scenes(first, second, head):
    a, b = sentence_tokens(first, head), sentence_tokens(second, head)
    return len(a - b) >= 2 and len(b - a) >= 2


def factual_foils(sentence, head):
    """Use reversible changes to explicitly asserted features, not arbitrary word swaps."""
    result = []
    for a, b in FACT_SWAPS:
        for before, after in ((a, b), (b, a)):
            if has_term(head, normalize(before)) or has_term(sentence, normalize(after)):
                continue
            changes = list(re.finditer(token_pattern(before), sentence, re.I))
            if len(changes) != 1:
                continue
            match = changes[0]
            if re.search(r"(?:not|least|most|only)\s*$", sentence[:match.start()], re.I):
                continue
            replaced = sentence[:match.start()] + carry_case(after, match.group()) + sentence[match.end():]
            if has_term(replaced, head):
                result.append(replaced)
    return list(dict.fromkeys(result))


def attested_notes(head, row, reference, source_examples, definitions):
    formal = set(gloss_parts(row["gloss_zh"]))
    for record in sorted(definitions, key=lambda r: (r.part, len(r.english), r.english, tuple(sorted(r.chinese)))):
        glosses = tuple(sorted(formal & record.chinese))
        if not glosses:
            continue
        result = []
        for slug, senses in sorted(reference.items()):
            confirmed = set(glosses) & senses
            if not confirmed:
                continue
            for en, zh in source_examples.get(slug, ()):
                cleaned = text_record(en, zh, 5, 22)
                if not cleaned or not related_sentence(cleaned[1], confirmed):
                    continue
                en, zh = cleaned
                if any(normalize(x["original"]) == normalize(en) for x in result):
                    continue
                # Discard examples when their translation also contains another known
                # textbook sense for a different bilingual definition.
                if related_sentence(zh, formal - record.chinese):
                    continue
                if draft := paraphrase_sentence(head, record.part, record.english, en):
                    result.append(dict(original=en, translation=zh, draft=draft, glosses=glosses))
        if result:
            yield result


def cue_form(word, level, game, scenes):
    _, _, difficulty = TRAINING_LEVELS[level]
    head = normalize(word["headword"])
    for scene in scenes:
        original, draft = scene["original"], scene["draft"]
        if game == "R02":
            face = dict(prompt=f"结合词典例句，写出「{word['headword']}」在这里的教材义项。\n{original}")
            answer = dict(accepted=list(scene["glosses"]))
            feedback = f"词典例句译文：{scene['translation']}。"
        elif game == "R07":
            swaps = factual_foils(original, head)
            # Higher difficulty must retain the original scene and alter an actual
            # detail in one option, not just offer two unrelated example sentences.
            if level == "high" and not swaps:
                continue
            contextual = [other["original"] for other in scenes
                          if other != scene and distinct_scenes(original, other["original"], head)]
            foils = list(dict.fromkeys(swaps + contextual))[:2]
            if len(foils) != 2:
                continue
            options = zip(("correct", "context-a", "context-b"), (original, *foils))
            choices = rotate([option(key, label) for key, label in options], [word["id"], level])
            prompt = ("找出与线索意思相同的原句。注意句中描述的是同一个教材词。" if level == "low"
                      else "找出与改写线索意思相同的原句，人物、动作和条件都不能改变。")
            face = dict(prompt=prompt, clue=draft, choices=choices,
                        segments=[dict(choice_id=c["id"], text=c["label"]) for c in choices])
            answer = dict(choices=["correct"])
            feedback = f"原句：{original}\n词典例句译文：{scene['translation']}"
        else:
            second = next((other for other in scenes
                           if other != scene and distinct_scenes(original, other["original"], head)), None)
            if not second:
                continue
            prompt = (f"用教材词「{word['headword']}」替换两句里相应的冗长释义，每处提交完整句。"
                      if level == "low" else
                      f"在两个场景中，用教材词「{word['headword']}」精简冗长描述。"
                      "不要改变人物、时间、动作或肯否，每处提交完整句。")
            face = dict(prompt=prompt, fields=dict(first=draft, second=second["draft"]))
            answer = dict(accepted=dict(first=[original], second=[second["original"]]),
                          wrong=dict(first=[draft], second=[second["draft"]]))
            feedback = (f"参考改稿取自两条实录词典例句。\n{original}\n{scene['translation']}"
                        f"\n{second['original']}\n{second['translation']}")
        return make_form(word["id"], game, difficulty, VERSION + "-" + s.digest([face, answer])[:18],
                         face, answer, feedback)
    return None


def reviewed_ids():
    """Approval follows the exact published question, not its word or source alone."""
    filename = DATA / "reviewed-attested-paraphrase-ids.txt"
    entries = [row.strip() for row in filename.read_text(encoding="utf-8-sig").splitlines()
               if row.strip() and not row.startswith("#")]
    require(all(re.fullmatch(r"(?:r02|r07|w06)-[a-f0-9]{24}", key) for key in entries)
            and len(set(entries)) == len(entries), "改写审校清单无效")
    return set(entries)


def plan(editions, original, disabled, refer, examples, definitions, inventory, approved=None):
    grouped, preview, tally = defaultdict(list), [], Counter()
    for (book, unit), edition in sorted(editions.items()):
        cell = inventory.get((book, unit), {})
        if not cell:
            continue
        source = {row["entry_id"]: row for row in original[book, unit]}
        blocked = set(disabled.get(s.digest([book, unit]), ()))
        pending = []
        notes = {}
        for level, (_, tier, _) in TRAINING_LEVELS.items():
            for game in cell.get(level, ()):
                chosen = set()
                for word in edition["words"]:
                    head = normalize(word["headword"])
                    if word["word_tier"] != tier or head in chosen or not LEXEME.fullmatch(head):
                        continue
                    if word["id"] not in notes:
                        notes[word["id"]] = list(attested_notes(head, source[word["id"]], refer.get(head, {}),
                                                                examples, definitions.get(head, ())))
                    for scene_set in notes[word["id"]]:
                        form = cue_form(word, level, game, scene_set)
                        if (form and form["id"] not in blocked
                                and (approved is None or form["id"] in approved)):
                            pending.append((anchor(word), form, level))
                            chosen.add(head)
                            break
                    if len(chosen) == 2:
                        break
        if pending and merge(edition, [(w["id"], f) for w, f, _ in pending], blocked, VERSION):
            grouped[book].append((unit, pending))
            tally.update({(f["game"], level) for _, f, level in pending})
            preview.append(dict(book_id=book, unit_id=unit, rows=[
                dict(game=f["game"], level=level, word=w, form=f) for w, f, level in pending]))
    return grouped, preview, tally


@click.command("deci-release-attested-paraphrases")
@click.argument("report", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--publish", is_flag=True)
@with_appcontext
def release_attested_paraphrases(report, publish):
    """Add evidence-backed R02/R07/W06 without opening an unavailable level artificially."""
    try:
        books, keys = catalogue()
        editions, disabled = editions_for(keys), disable_map()
        _, source = source_rows()
        inventory, selected = {}, {}
        for key, edition in editions.items():
            blocked = disabled.get(s.digest(list(key)), ())
            coverage = selected_level_inventory(edition, blocked)
            needed = {level: [game for game in GAMES if not coverage[game][level] and
                              (level == "high" or game != "R02")] for level in TRAINING_LEVELS}
            tiers = {TRAINING_LEVELS[level][1] for level, games in needed.items() if games}
            if tiers:
                anchor_ids = {w["id"] for w in edition["words"] if w["word_tier"] in tiers}
                inventory[key] = needed
                selected[key] = [row for row in source[key] if row["entry_id"] in anchor_ids]
        refer, examples = supplemental(selected)
        definitions = read_glosses({normalize(row["headword"]) for rows_ in selected.values() for row in rows_})
        db.session.remove()
        approval = reviewed_ids() if publish else None
        grouped, preview, counts = plan(editions, selected, disabled, refer, examples, definitions, inventory, approval)
        write_json(report, dict(format=VERSION, units=preview))
        if publish:
            publish_packages(books, grouped, VERSION)
    except OperationalError as exc:
        db.session.invalidate()
        raise click.ClickException("MySQL 未完成全部提交，先复核覆盖再重跑。") from exc
    except (KeyError, OSError, TypeError, ValueError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '预检通过'} {sum(counts.values())} 个档位 "
               f"{sum(len(u['rows']) for u in preview)} 道题 {dict(counts)}")
