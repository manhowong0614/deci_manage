"""Release missing levels using reviewed bilingual contexts tied to textbook senses."""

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
from .challenge_extensions import has_term, sense_matches, word_senses
from .challenge_materials import option, rotate
from .challenge_release import selected_level_inventory
from .challenge_textbooks import ENGLISH, context_form, gloss_parts, make_form
from .h04_audio import write_json
from .lexical_level_depth import DATA, LEXEME, publish_packages, read_lexeme
from .reviewed_form_depth import FAMILY, affix_fits, form_family, rows
from .seven_games import anchor, catalogue, editions_for
from .training_levels import TRAINING_LEVELS

VERSION = "textbook-reviewed-context-1"


def double_context(word, examples):
    """Require two independent source scenes and grade both sets of original chunks."""
    left, right = (set(ENGLISH.findall(normalize(en))) for en, _ in examples)
    require(len(left - right) >= 3 and len(right - left) >= 3,
            f"{word['headword']} 的高档句块题须使用两个独立场景")
    require(len({normalize(zh, chinese=True) for _, zh in examples}) == 2, "场景不能复用译文")
    parts = [context_form(dict(word, entry_id=word["id"]), en, zh) for en, zh in examples]
    require(all(parts), f"{word['headword']} 的双场景缺少完整主考词或相邻词块")
    face = dict(prompt="阅读两个不同场景的译文，分别还原两个英文词块。",
                scenes=[part["face"]["scenes"][0] for part in parts])
    answer = dict(scenes=[part["answer"]["scenes"][0] for part in parts])
    feedback = "审校编写例句\n" + "\n".join(part["feedback"] for part in parts)
    return make_form(word["id"], "W04", "hard", VERSION + "-" + s.digest([face, answer])[:18],
                     face, answer, feedback)


def reviewed_examples():
    bank = defaultdict(list)
    for head, senses, en1, zh1, en2, zh2 in rows(DATA / "level-double-contexts.tsv", 6):
        require(LEXEME.fullmatch(head) and all(gloss_parts(sense) for sense in senses.split("|")),
                f"{head} 缺少完整的正式词形或教材义项")
        require(not any(note[0] == senses for note in bank[head]), f"{head} 的审校义项重复")
        examples = ((en1, zh1), (en2, zh2))
        double_context(dict(id="preflight", headword=head), examples)
        bank[head].append((senses, examples))
    return bank


def evidence_form(word, level, note):
    sources, meaning, foil_meaning, text, evidence, first, second, zh = note
    if not sense_matches(gloss_parts(word["gloss_zh"]), sources):
        return None
    head = word["headword"]
    clue = " 提示：证据在包含这个词的分句里。" if level == "low" else ""
    face = dict(prompt=f"判断「{head}」在文中的意思，再找出能区分这两个义项的原句片段。{clue}",
                context=text, fields=dict(
                    meaning=rotate([option("correct", meaning), option("foil", foil_meaning)], [head, level]),
                    evidence=rotate([option("proof", evidence), option("side-a", first), option("side-b", second)],
                                    [level, word["id"]])))
    answer = dict(combinations=[dict(meaning="correct", evidence="proof")])
    return make_form(word["id"], "R05", TRAINING_LEVELS[level][2],
                     VERSION + "-" + s.digest([face, answer, zh])[:18], face, answer,
                     f"「{meaning}」的依据是「{evidence}」。\n参考译文（审校编写）：{zh}")


def reviewed_evidence():
    bank = defaultdict(list)
    for head, sources, meaning, alternate, marked, first, second, zh in rows(DATA / "level-context-evidence.tsv", 8):
        require(LEXEME.fullmatch(head) and all(gloss_parts(x) for x in [*sources.split("|"), meaning, alternate, zh]),
                f"{head} 缺少正式词形、双语例句或教材义项")
        require(normalize(meaning, chinese=True) != normalize(alternate, chinese=True),
                f"{head} 的同一义项不能当干扰项")
        span = re.fullmatch(r"([^{}]*)\{([^{}]+)\}([^{}]*)", marked)
        require(span and has_term(span[2], head) and not has_term(f"{span[1]} {span[3]}", head),
                f"{head} 的唯一完整教材词必须出现在证据片段")
        prefix, evidence, suffix = span.groups()
        outside = prefix + "\n" + suffix
        require(first != second and all(
            len(ENGLISH.findall(x)) >= 2 and len(list(re.finditer(r"(?<!\w)" + re.escape(x) + r"(?!\w)", outside))) == 1
            for x in (first, second)), f"{head} 的干扰证据必须是原文中另外两个不同片段")
        bank[head].append((sources, meaning, alternate, prefix + evidence + suffix, evidence, first, second, zh))
    return bank


def reviewed_phrase_families():
    bank = defaultdict(list)
    for term, base, child, affix, role, sentence in rows(DATA / "level-phrase-families.tsv", 6):
        target, base, child = (read_lexeme(x) for x in (term, base, child))
        require(" " in target.head and affix_fits(base.head, child.head, affix) and role in FAMILY,
                f"{target.head} 的词缀或派生作用需要复核")
        require(has_term(sentence, target.head) and sum(has_term(target.head, x.head) for x in (base, child)) == 1
                and not any(note[0] == target.senses for note in bank[target.head]),
                f"{target.head} 必须保留完整教材短语，并明确其中一个词族成分")
        bank[target.head].append((target.senses, (base, child, affix, role), sentence))
    return bank


def reviewed_meanings():
    bank = defaultdict(list)
    for lexical, en, zh in rows(DATA / "level-context-meanings.tsv", 3):
        entry = read_lexeme(lexical)
        require(has_term(en, entry.head) and 5 <= len(ENGLISH.findall(en)) <= 22 and gloss_parts(zh),
                f"{entry.head} 的教材语境或译文不完整")
        bank[entry.head].append((entry.senses, en, zh))
    return bank


def contextual_meaning(word, note):
    senses, en, zh = note
    accepted = [part for part in gloss_parts(word["gloss_zh"]) if sense_matches((part,), senses)]
    if not accepted:
        return None
    face = dict(prompt=f"根据例句，写出「{word['headword']}」在这里的教材义项。\n{en}")
    answer = dict(accepted=accepted)
    return make_form(word["id"], "R02", "hard", VERSION + "-" + s.digest([face, answer, zh])[:18],
                     face, answer, f"审校编写例句译文：{zh}\n可接受义项：{'；'.join(accepted)}")


def context_options(edition, disabled, bank, evidence, families, meanings):
    inventory = selected_level_inventory(edition, disabled)
    in_unit = word_senses(edition["words"])
    for level, (_, tier, _) in TRAINING_LEVELS.items():
        for game in ("W04", "R05", "R08", "R02"):
            if inventory[game][level] or game in ("W04", "R02") and level != "high":
                continue
            for word in edition["words"]:
                if word["word_tier"] != tier:
                    continue
                head = normalize(word["headword"])
                if game == "W04":
                    forms = (double_context(word, examples) for senses, examples in bank.get(head, ())
                             if sense_matches(gloss_parts(word["gloss_zh"]), senses))
                elif game == "R05":
                    forms = (evidence_form(word, level, note) for note in evidence.get(head, ()))
                elif game == "R02":
                    forms = (contextual_meaning(word, note) for note in meanings.get(head, ()))
                else:
                    forms = (form_family(word, pair, level, in_unit, "得词审校短语词族表", phrase_context=sentence)
                             for senses, pair, sentence in families.get(head, ())
                             if sense_matches(gloss_parts(word["gloss_zh"]), senses))
                for form in forms:
                    if form and form["id"] not in disabled:
                        yield anchor(word), form, level
                        break


@click.command("deci-release-reviewed-contexts")
@click.argument("report", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--publish", is_flag=True)
@with_appcontext
def release_reviewed_contexts(report, publish):
    """Validate and append reviewed context scenes, preserving existing editions."""
    try:
        bank, evidence, families = reviewed_examples(), reviewed_evidence(), reviewed_phrase_families()
        meanings = reviewed_meanings()
        books, keys = catalogue()
        editions, disabled = editions_for(keys), disable_map()
        db.session.remove()
        grouped, preview, counts = defaultdict(list), [], Counter()
        for (book, unit), edition in sorted(editions.items()):
            excluded = set(disabled.get(s.digest([book, unit]), ()))
            draft = list(context_options(edition, excluded, bank, evidence, families, meanings))
            if draft and merge(edition, [(word["id"], form) for word, form, _ in draft], excluded, VERSION):
                grouped[book].append((unit, draft))
                counts.update({(form["game"], level) for _, form, level in draft})
                preview.append(dict(book_id=book, unit_id=unit, rows=[
                    dict(game=form["game"], level=level, word=word, form=form) for word, form, level in draft]))
        write_json(report, dict(format=VERSION, units=preview))
        if publish:
            publish_packages(books, grouped, VERSION)
    except OperationalError as exc:
        db.session.invalidate()
        raise click.ClickException("MySQL 尚未完成全部提交，请复核覆盖后重跑。") from exc
    except (KeyError, TypeError, ValueError, OSError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '预检通过'} {sum(counts.values())} 个档位，"
               f"{sum(len(unit['rows']) for unit in preview)} 道题 {dict(counts)}")
