"""Small reviewed context and word-family packs for underrepresented reading games."""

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
from .challenge_extensions import has_term, sense_matches, verify_support, word_senses
from .challenge_inflections import derive_form
from .challenge_materials import option, rotate
from .challenge_release import selected_level_inventory
from .challenge_textbooks import gloss_parts, make_form, source_rows
from .h04_audio import read_json, write_json
from .lexical_level_depth import DATA, contextual_word, publish_packages, read_lexeme
from .seven_games import anchor, catalogue, editions_for
from .training_levels import TRAINING_LEVELS

VERSION = "textbook-reviewed-forms-1"
FAMILY = {
    "adverb": "构成副词，修饰动作或描述方式",
    "adjective": "构成形容词，描述性质或特征",
    "event": "构成名词，表示动作、过程或结果",
    "person": "构成名词，表示从事该活动的人",
    "status": "构成名词，表示性质或身份状态",
    "negative": "给原词增加否定意义",
}


def rows(path, fields):
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line and not line.startswith("#"):
            cols = line.split("\t")
            require(len(cols) == fields and all(cols), f"{path.name} 的审校行不完整")
            yield cols


def matches(word, accepted):
    parts = gloss_parts(word["gloss_zh"])
    for text in accepted.split("|"):
        norm = normalize(text, chinese=True)
        if norm in parts or len(norm) >= 3 and any(norm in p for p in parts):
            return norm
    return None


def affix_fits(base, derived, affix):
    if affix.endswith("-"):
        return derived == affix[:-1] + base
    if not affix.startswith("-"):
        return False
    suffix = affix[1:]
    spellings = {base + suffix}
    if base.endswith(("e", "y")):
        spellings.add(base[:-1] + suffix)
    if suffix == "ly":
        if base.endswith("le"):
            spellings.add(base[:-2] + suffix)
        if base.endswith("y"):
            spellings.add(base[:-1] + "ily")
    if suffix == "ation" and base.endswith("e"):
        spellings.add(base[:-1] + suffix)
    return derived in spellings


def families():
    result = defaultdict(list)
    for base, child, affix, role, bgloss, cgloss in rows(DATA / "level-reviewed-word-families.tsv", 6):
        a, b = read_lexeme(f"{base}={bgloss}"), read_lexeme(f"{child}={cgloss}")
        require(role in FAMILY and affix_fits(base, child, affix), f"词族 {base}/{child} 的词缀需复核")
        result[base].append((a, b, affix, role))
        result[child].append((a, b, affix, role))
    return result


def form_family(word, row, level, in_unit, dictionary_source=None, *, phrase_context=None):
    a, b, affix, role = row
    base, child = a.head, b.head
    count = {"low": 1, "medium": 2, "high": 3}[level]
    options = ("un-", "re-", "dis-", "in-") if affix.endswith("-") else (
        "-ly", "-ally", "-ment", "-ion", "-ation", "-able", "-ness", "-er", "-al", "-ful", "-ous", "-ship")
    if dictionary_source:
        options += ("-ity", "-or", "-ence", "-ance", "-tion", "-ive", "-ic", "-ible")
    if level == "high" and affix.startswith("-"):
        options = tuple(sorted(options, key=lambda x: (x[-2:] != affix[-2:], abs(len(x) - len(affix)), x)))
    roles = [k for k in FAMILY if k != role][:count]
    f = [x for x in options if x != affix][:count]
    clues = {
        "low": f"提示词：{base} 表示「{a.senses.split('|')[0]}」，{child} 表示「{b.senses.split('|')[0]}」。",
        "medium": "观察两个词的构成，选择新增的词缀和它的作用。",
        "high": "区分词尾拼写与派生词缀，同时判断派生新词的词性或含义。",
    }
    focus = ""
    if phrase_context:
        key = normalize(word["headword"])
        require(has_term(phrase_context, key) and sum(has_term(key, entry.head) for entry in (a, b)) == 1,
                f"{key} 必须在原句中，且只含一个需要辨认的词族成分")
        focus = f"教材短语「{word['headword']}」\n{phrase_context}\n辨认这个短语中的词族成分。\n"
    face = dict(prompt=f"{focus}{base} → {child}\n{clues[level]}",
                fields=dict(affix=rotate([option("affix", affix)] + [option(f"a{i}", x) for i, x in enumerate(f)], child),
                            meaning=rotate([option("purpose", FAMILY[role])] +
                                           [option(f"m{i}", FAMILY[x]) for i, x in enumerate(roles)], [base, level])))
    answer = dict(combinations=[dict(affix="affix", meaning="purpose")])
    feedback = f"{base} → {child}。新增词缀 {affix}，{FAMILY[role]}。"
    if dictionary_source:
        feedback += f" 同根词依据：{dictionary_source}。"
    if phrase_context:
        feedback += " 本题只记录教材短语的练习进度；其他词族成员用于对照。"
    difficulty = TRAINING_LEVELS[level][2]
    tag = [face, answer, dictionary_source] if dictionary_source else [face, answer]
    result = make_form(word["id"], "R08", difficulty, VERSION + "-" + s.digest(tag)[:18],
                       face, answer, feedback)
    main = normalize(word["headword"])
    auxiliary = (a, b) if phrase_context else (b if main == a.head else a,)
    support = [entry for item in auxiliary
               if (entry := contextual_word(item, in_unit, "构词", dictionary_source or "得词审校词族表", "context"))]
    if support:
        result["support_words"] = support
    return result


def reviewed_inflections():
    examples = defaultdict(list)
    for base, meaning, en, zh, first, second in rows(DATA / "level-reviewed-inflections.tsv", 6):
        examples[base].append((meaning, en, zh, read_lexeme(first), read_lexeme(second)))
    return examples


def form_inflection(row, word, level, one, source_words, in_unit):
    meaning, en, zh, first, second = one
    if not matches(word, meaning):
        return None
    extra = [dict(entry_id=f"adjunct:{t.head}", headword=t.head, pos="v.") for t in (first, second)
             if t.head not in in_unit]
    difficulty = TRAINING_LEVELS[level][2]
    form = derive_form(row, difficulty, en, zh, [*source_words, *extra], authored=True)
    if not form:
        return None
    displayed = {normalize(x["label"]) for x in form["face"]["fields"]["lemma"]}
    support = [contextual_word(t, in_unit, "动词辨形", "得词审校的同场景辅助词表", "contrast")
               for t in (first, second) if t.head in displayed]
    if any(support):
        form["support_words"] = [x for x in support if x]
    return form


def form_context(word, level):
    if normalize(word["headword"]) != "shadow":
        return None
    meanings = word_senses([word])["shadow"]
    required = {"坏影响", "阴影"}
    if not required <= meanings:
        return None
    situation = "Before the group left, the floodlight cast a long shadow on the wall near the door."
    prompt = "判断 shadow 在句子里的意思，再选出在说明这个意思的片段。"
    if level == "low":
        prompt += " 提示：注意主句里描述的是能看见的东西。"
    face = dict(prompt=prompt, context=situation, fields=dict(
        meaning=rotate([option("shape", "阴影"), option("influence", "坏影响")], level),
        evidence=rotate([option("light", "the floodlight cast a long shadow on the wall"), option("time", "before the group left")],
                        [word["id"], level])))
    answer = dict(combinations=[dict(meaning="shape", evidence="light")])
    return make_form(word["id"], "R05", TRAINING_LEVELS[level][2],
                     VERSION + "-" + s.digest([face, answer])[:18], face, answer,
                     "这里讲的是光照在墙上产生的阴影。参考译文：队伍离开之前，泛光灯在门边的墙上投下一道长长的影子。")


def paraphrase_bank():
    notes = read_json(DATA / "level-reviewed-paraphrases.json")
    notes.extend(paraphrase_scene_notes(DATA / "level-paraphrase-scenes.tsv"))
    notes.extend(paraphrase_counterfact_notes(DATA / "level-paraphrase-counterfacts.tsv"))
    require(len({note["head"] for note in notes}) == len(notes), "改写主考词的审校记录重复")
    for note in notes:
        head = note["head"]
        require(len(note["foils"]) == 2 and len(set(note["foils"] + [note["equivalent"]])) == 3
                and has_term(note["equivalent"], head) and not has_term(note["clue"], head),
                f"{head} 的改写片段缺少可区别的选项")
        require(len(note["drafts"]) == len(note["edits"]) == 2
                and len(set(note["drafts"])) == 2
                and all(group and all(has_term(en, head) for en in group) for group in note["edits"]),
                f"{head} 缺少二处独立改写")
        for field, answers in zip(note["drafts"], note["edits"], strict=True):
            require(all(normalize(r) != normalize(field) for r in answers),
                    f"{head} 的参考改稿不得与原稿相同")
    return {note["head"]: note for note in notes}


def paraphrase_scene_pair(marked, substitute, head):
    span = re.fullmatch(r"([^{}]*)\{([^{}]+)\}([^{}]*)", marked)
    require(span and has_term(span[2], head) and not has_term(span[1] + " " + span[3], head)
            and not has_term(substitute, head) and "{" not in substitute and "}" not in substitute,
            f"{head} 的改写需要一个明确的原义替换片段")
    approved = span[1] + span[2] + span[3]
    draft = span[1] + substitute + span[3]
    require(approved.endswith((".", "?", "!")) and draft.endswith((".", "?", "!")) and normalize(approved) != normalize(draft),
            f"{head} 的改写稿必须包含独立完整的原句和等义稿")
    return draft, approved


def paraphrase_scene_notes(path):
    for terms, src_a, alt_a, foil_a, foil_b, src_b, alt_b in rows(path, 7):
        target = read_lexeme(terms)
        first, correct = paraphrase_scene_pair(src_a, alt_a, target.head)
        second, revised = paraphrase_scene_pair(src_b, alt_b, target.head)
        if normalize(first) in {normalize(foil_a), normalize(foil_b)}:
            raise ValueError(f"{target.head} 的选项含另一条等价句")
        yield dict(head=target.head, senses=target.senses, levels=list(TRAINING_LEVELS), review="authored-scene",
                   clue=first, equivalent=correct, foils=[foil_a, foil_b],
                   rationale="教材词可换成同义描述，但原句中的时间、对象、动作和肯否须保持一致。",
                   drafts=[first, second], edits=[[correct], [revised]])


def paraphrase_counterfact_notes(path):
    """Generate two independently changed options from explicitly reviewed facts."""
    mark = re.compile(r"\[([^\[\]|{}]+)\|([^\[\]|{}]+)\]")
    for term, sentence, replacement, second, second_replacement in rows(path, 5):
        target = read_lexeme(term)
        facts = list(mark.finditer(sentence))
        require(len(facts) == 2 and not re.search(r"[\[\]]", mark.sub("", sentence))
                and not re.search(r"[\[\]]", second)
                and all(normalize(m[1]) != normalize(m[2]) and
                        not any(has_term(x, target.head) for x in (m[1], m[2])) for m in facts),
                f"{target.head} 须逐一标注两个不同且不改动主考词的事实")
        base = mark.sub(lambda m: m[1], sentence)
        draft, exact = paraphrase_scene_pair(base, replacement, target.head)
        other, revised = paraphrase_scene_pair(second, second_replacement, target.head)
        require(len({normalize(draft), normalize(exact), normalize(other), normalize(revised)}) == 4,
                f"{target.head} 必须是两条独立语境")
        foils = [mark.sub(lambda m: m[2] if m.start() == fact.start() else m[1], sentence)
                 .replace("{", "").replace("}", "") for fact in facts]
        yield dict(head=target.head, senses=target.senses, levels=list(TRAINING_LEVELS), review="authored-scene",
                   clue=draft, equivalent=exact, foils=foils,
                   rationale="两个干扰项各改动一个关键事实。与线索等义的原文须保留动作、对象和条件。",
                   drafts=[draft, other], edits=[[exact], [revised]])


def form_paraphrase(word, note, level, game):
    if not note or level not in note["levels"]:
        return None
    reviewed_scene = note.get("review") == "authored-scene"
    if not (sense_matches(gloss_parts(word["gloss_zh"]), note["senses"]) if reviewed_scene else
            matches(word, note["senses"])):
        return None
    target = word["headword"]
    if game == "R07":
        order = rotate([("same", note["equivalent"]), *[(f"changed-{i}", x) for i, x in enumerate(note["foils"])]],
                       [word["id"], level])
        lead = "根据改写，找出原意相同的片段。" if level != "high" else "只选完整保留原句人物、角色与关键事实的片段。"
        if reviewed_scene and level == "low":
            lead = f"本题训练「{target}」的教材义项。先找线索中的人物或对象，再找原意相同的片段。"
        face = dict(prompt=lead, clue=note["clue"], choices=[option(k, v) for k, v in order],
                    segments=[dict(choice_id=k, text=v) for k, v in order])
        answer = dict(choices=["same"])
        feedback = f"{note['rationale']} 参考片段：{note['equivalent']}（审校编写）"
    else:
        names = ("first", "second")
        task = f"两处都用教材词「{target}」改写，保留原意、人物和时间。分别提交两个完整英文句子。"
        if reviewed_scene:
            task = {
                "low": f"把两句里的同义描述改成教材词「{target}」，写回两个完整句子。词义提示是「{note['senses'].split('|')[0]}」。",
                "medium": task,
                "high": f"独立找出两句中相应的描述，用「{target}」精简。保留主语、否定、时序及对象，分别提交完整句子。",
            }[level]
        face = dict(prompt=task,
                    fields=dict(zip(names, note["drafts"], strict=True)))
        answer = dict(accepted=dict(zip(names, note["edits"], strict=True)),
                      wrong={k: [v] for k, v in zip(names, note["drafts"], strict=True)})
        feedback = "参考改稿（审校编写）\n" + "\n".join(x[0] for x in note["edits"])
    return make_form(word["id"], game, TRAINING_LEVELS[level][2], VERSION + "-" + s.digest([face, answer])[:18],
                     face, answer, feedback)


def context_meaning(word, note):
    if not note or not has_term(note["equivalent"], normalize(word["headword"])):
        return None
    senses = [g for g in gloss_parts(word["gloss_zh"]) if sense_matches((g,), note["senses"])]
    if not senses:
        return None
    sentence = note["equivalent"]
    face = dict(prompt=f"阅读例句，写出「{word['headword']}」在这句里的教材义项。\n{sentence}")
    answer = dict(accepted=senses)
    return make_form(word["id"], "R02", "hard", "context-meaning-" + s.digest([face, answer])[:18],
                     face, answer, f"结合本句，教材义项为「{'；'.join(senses)}」。例句为审校编写。")


def options(content, source, disabled, family, inflected, paraphrases, include_meaning=False):
    coverage = selected_level_inventory(content, disabled)
    original = {r["entry_id"]: r for r in source}
    in_unit = word_senses(content["words"])
    output = []
    for level, (_, tier, _) in TRAINING_LEVELS.items():
        games = ("R04", "R05", "R07", "R08", "W06")
        if include_meaning and level == "high":
            games += ("R02",)
        for game in games:
            if coverage[game][level]:
                continue
            words = [w for w in content["words"] if w["word_tier"] == tier]
            count = 0
            for word in words:
                head = normalize(word["headword"])
                if game == "R05":
                    form = form_context(word, level)
                elif game == "R02":
                    form = context_meaning(word, paraphrases.get(head))
                elif game in ("R07", "W06"):
                    form = form_paraphrase(word, paraphrases.get(head), level, game)
                elif game == "R04":
                    form = next((f for one in inflected.get(head, ()) if
                                 (f := form_inflection(original[word["id"]], word, level, one, source, in_unit))), None)
                else:
                    form = next((form_family(word, one, level, in_unit) for one in family.get(head, ())
                                 if any(t.head == head and matches(word, t.senses) for t in one[:2])), None)
                if not form or form["id"] in disabled:
                    continue
                verify_support(form, head, in_unit)
                output.append((anchor(word), form, level))
                count += 1
                if count == 2:
                    break
    return output


@click.command("deci-release-reviewed-reading")
@click.argument("report", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--include-meaning", is_flag=True, help="追加有独立例句和唯一教材义项的高档 R02。")
@click.option("--publish", is_flag=True)
@with_appcontext
def release_reviewed_reading(report, include_meaning, publish):
    """Fill reading and targeted editing gaps with explicit editorial sources."""
    try:
        books, keys = catalogue()
        editions, disabled = editions_for(keys), disable_map()
        _, source = source_rows()
        db.session.remove()
        family, inflected, paraphrases = families(), reviewed_inflections(), paraphrase_bank()
        grouped, preview, games = defaultdict(list), [], Counter()
        n = 0
        for (book, unit), content in sorted(editions.items()):
            blocked = set(disabled.get(s.digest([book, unit]), ()))
            proposed = options(content, source[book, unit], blocked, family, inflected, paraphrases, include_meaning)
            if not proposed or not merge(content, [(w["id"], f) for w, f, _ in proposed], blocked, VERSION):
                continue
            grouped[book].append((unit, proposed))
            preview.append(dict(book_id=book, unit_id=unit, rows=[dict(game=f["game"], level=level, word=w, form=f)
                                                                for w, f, level in proposed]))
            cells = {(f["game"], level) for _, f, level in proposed}
            games.update(g for g, _ in cells)
            n += len(cells)
        report.parent.mkdir(parents=True, exist_ok=True)
        write_json(report, dict(format=VERSION, units=preview))
        if publish:
            publish_packages(books, grouped, VERSION)
    except OperationalError as exc:
        db.session.invalidate()
        raise click.ClickException("MySQL 连接未完成提交，请核对覆盖报告后重跑。") from exc
    except (KeyError, TypeError, ValueError, OSError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '预检通过'} {n} 个档位 {dict(games)}")
