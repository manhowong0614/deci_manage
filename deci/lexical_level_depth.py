"""Add verified pairs and concept chains to the actual three-level public pools."""

from collections import Counter, defaultdict
from dataclasses import dataclass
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
from .challenge_materials import option, rotate
from .challenge_release import CATALOG, install_unit, selected_level_inventory
from .challenge_textbooks import gloss_parts, make_form
from .h04_audio import write_json
from .seven_games import anchor, assert_anchors, catalogue, editions_for
from .training_levels import TRAINING_LEVELS

DATA = Path(__file__).parent / "data"
VERSION = "textbook-lexical-depth-1"
BANK = {"R03": "antonyms", "R06": "contrasts", "R09": "hierarchies"}
EDITORIAL = "得词审校题材词表"
LEXEME = re.compile(r"[a-z]+(?:[ '-][a-z]+)*\Z")


@dataclass(frozen=True)
class Lexeme:
    head: str
    senses: str


@dataclass(frozen=True)
class Relation:
    game: str
    entries: tuple[Lexeme, ...]
    topic: str
    frames: tuple[str, ...] = ()
    source: str = EDITORIAL


def read_lexeme(text):
    head, _, senses = text.partition("=")
    require(LEXEME.fullmatch(head) and all(gloss_parts(s) for s in senses.split("|")),
            f"词表的词形或义项无效 {head}")
    return Lexeme(head, senses)


def relation_bank(data=DATA):
    seen = set()
    for game, kind in BANK.items():
        path = data / f"level-lexical-{kind}.tsv"
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if not line or line.startswith("#"):
                continue
            cols = line.split("\t")
            expected = {"R03": 3, "R06": 7, "R09": 4}[game]
            require(len(cols) == expected, f"{path.name} 字段数不匹配")
            terms, topic = (cols[1:], cols[0]) if game == "R09" else (cols[:2], cols[2])
            entries = tuple(read_lexeme(term) for term in terms)
            frames = tuple(cols[3:]) if game == "R06" else ()
            ids = tuple(t.head for t in entries)
            pair = game, tuple(sorted(ids)) if game == "R03" else ids
            require(bool(topic) and len(set(ids)) == len(ids) and pair not in seen, f"{path.name} 关系重复或无效")
            require(all(f.count("___") == 1 and not any(has_term(f, t.head) for t in entries) for f in frames)
                    and len(frames) == len(set(frames)), f"{ids} 缺独立且不泄漏答案的语境")
            seen.add(pair)
            yield Relation(game, entries, topic, frames)


def index_relations(relations):
    index = defaultdict(list)
    for relation in relations:
        for t in relation.entries:
            index[relation.game, t.head].append(relation)
    return index


def official_gloss(word, term):
    return next((g for g in gloss_parts(word["gloss_zh"]) if sense_matches((g,), term.senses)), None)


def opposite_foils(word, relation, pool, opposites, level):
    """Use local vocabulary as distractors, never another documented answer for the target."""
    target = normalize(word["headword"])
    pair = {e.head for e in relation.entries}
    notes = s.digest([word["id"], level])
    unavailable = pair | opposites.get(target, set())
    by_label = {}
    for other in pool:
        head = normalize(other["headword"])
        if head not in unavailable and LEXEME.fullmatch(head) and len(head) <= 30:
            by_label.setdefault(head, other["headword"])
    count = {"low": 1, "medium": 2, "high": 3}[level]
    labels = sorted(by_label, key=lambda h: (
        level != "low" and h[:1] != target[:1], -min(4, abs(len(h) - len(target))) if level == "low" else
        abs(len(h) - len(target)), s.digest([notes, h]),
    ))
    return [by_label[h] for h in labels[:count]] if len(labels) >= count else []


def contextual_word(lemma, unit_heads, topic, source, role):
    if normalize(lemma.head) in unit_heads and sense_matches(unit_heads[lemma.head], lemma.senses):
        return None
    return dict(headword=lemma.head, gloss_zh=lemma.senses.split("|")[0], role=role,
                source=f"{source} · {topic}" if source == EDITORIAL else source)


def form_for(word, relation, level, unit_heads, foils=()):
    target = normalize(word["headword"])
    _, tier, difficulty = TRAINING_LEVELS[level]
    require(word["word_tier"] == tier, "教材词汇档与选课档位不符")
    term = next((entry for entry in relation.entries if entry.head == target), None)
    sense = official_gloss(word, term) if term else None
    require(sense, "题面的主考词或义项不属于本单元")
    choices = [option(key, entry.head) for key, entry in zip(("a", "b", "c"), relation.entries)]
    if relation.game == "R03":
        require(len(foils) == {"low": 1, "medium": 2, "high": 3}[level], "反义配对缺少干扰词")
        instructions = {
            "low": f"配对「{target}」和它的反义词。中文提示是「{sense}」。",
            "medium": f"在「{relation.topic}」这一维度，找出与「{target}」相反的词，并连成一对。",
            "high": f"「{target}」在这里指「{sense}」。其余卡片可能也与题材相关，只连接与该词在这一义项上相反的词。",
        }
        cards = choices + [option(f"foil-{i}", f) for i, f in enumerate(foils)]
        dimension = f"{relation.topic} · {target}" if level == "medium" else f"{relation.topic} · {target}（{sense}）"
        face = dict(prompt=instructions[level], cards=rotate(cards, [word["id"], level]), dimension=dimension)
        answer, role = dict(pair=["a", "b"]), "pair"
        feedback = f"在「{relation.topic}」上，{choices[0]['label']} 和 {choices[1]['label']} 意义相反。"
    elif relation.game == "R06":
        slots = relation.frames[-2:] if level == "high" else relation.frames[:2]
        clue = relation.topic + "\n" if level == "low" else ""
        if {entry.head for entry in relation.entries} == {"practice", "practise"}:
            clue = "本题按英式拼写。\n" + clue
        face = dict(prompt=f"{clue}根据语境，把两个词填到最合适的位置。\n① {slots[0]}\n② {slots[1]}",
                    fields=dict(first=rotate(choices, slots[0]), second=rotate(choices, slots[1])))
        answer, role, feedback = dict(combinations=[dict(first="a", second="b")]), "contrast", relation.topic
    else:
        if level == "low":
            prompt = f"在「{relation.topic}」中，参考「{target}」的教材义项「{sense}」，把三个概念从大类到具体类别排列。"
        elif level == "medium":
            prompt = f"在「{relation.topic}」中，找出三个词的上下位关系，从范围最大排到最具体。"
        else:
            prompt = "独立判断三个概念的包含关系，从范围最大到最具体排序。注意不是按词长或词义相近程度排列。"
        face = dict(prompt=prompt, choices=rotate(choices, [word["id"], level]))
        answer, role = dict(orders=[["a", "b", "c"]]), "context"
        terms = relation.entries
        feedback = f"{terms[2].head} 是 {terms[1].head} 的一种，{terms[1].head} 又属于 {terms[0].head}。"
    variant = VERSION + "-" + s.digest([face, answer, feedback, relation.source])[:18]
    form = make_form(word["id"], relation.game, difficulty, variant, face, answer, feedback)
    aids = [contextual_word(e, unit_heads, relation.topic, relation.source, role)
            for e in relation.entries if e.head != target]
    if any(aids):
        form["support_words"] = [a for a in aids if a]
    verify_support(form, target, unit_heads)
    return form


def word_options(edition, index, excluded, opposites):
    levels = selected_level_inventory(edition, excluded)
    metadata = word_senses(edition["words"])
    terms = defaultdict(list)
    for w in edition["words"]:
        terms[w["word_tier"]].append(w)
    for game in BANK:
        for level, (_, tier, _) in TRAINING_LEVELS.items():
            if levels[game][level]:
                continue
            # Keep only the first sound answer per main word. Use up to three actual
            # words so a newly opened level is more than a single repeated item if possible.
            added = 0
            for w in sorted(terms[tier], key=lambda w: (len(w["headword"]), w["id"])):
                for relation in index.get((game, normalize(w["headword"])), ()):
                    if not any(t.head == normalize(w["headword"]) and official_gloss(w, t) for t in relation.entries):
                        continue
                    foils = opposite_foils(w, relation, edition["words"], opposites, level) if game == "R03" else ()
                    if game == "R03" and not foils:
                        continue
                    form = form_for(w, relation, level, metadata, foils)
                    if form["id"] in excluded:
                        continue
                    yield anchor(w), form, level
                    added += 1
                    break
                if added >= 3:
                    break


def publish_packages(books, grouped, version):
    for book, packages in sorted(grouped.items()):
        for attempt in range(3):
            try:
                s.lock(CATALOG)
                for unit, rows in packages:
                    key = [book, unit]
                    content = s.get("game_edition", key, owner=CATALOG)
                    assert_anchors(content, [w for w, _, _ in rows])
                    excluded = set(s.get("game_disabled", key, [], owner=CATALOG))
                    pairs = [(w["id"], f) for w, f, _ in rows if f["id"] not in excluded]
                    if merge(content, pairs, excluded, version):
                        expected = [(w["id"], w["headword"], w["gloss_zh"]) for w in content["words"]]
                        install_unit(content, books[book]["stage"], expected)
                db.session.commit()
                break
            except OperationalError as exc:
                db.session.invalidate()
                code = (getattr(exc.orig, "args", ()) or (None,))[0]
                if attempt == 2 or code not in (1205, 1213, 2006, 2013):
                    raise


@click.command("deci-release-lexical-levels")
@click.argument("report", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--wordnet", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="可选的官方 WordNet 归档，只采用与教材及双语词典义项均吻合的关系。")
@click.option("--expand-wordnet-material", is_flag=True,
              help="在确切教材义项之外，使用有双语出处的 WordNet 直接辅助词。")
@click.option("--publish", is_flag=True, help="将已通过预检的新增题面写入联调 MySQL。")
@with_appcontext
def release_lexical_levels(report, wordnet, expand_wordnet_material, publish):
    """Validate and append missing R03, R06 and R09 levels, leaving old rounds frozen."""
    try:
        books, keys = catalogue()
        editions, disabled = editions_for(keys), disable_map()
        db.session.remove()
        relations = list(relation_bank())
        if expand_wordnet_material and not wordnet:
            raise ValueError("扩展辅助词须提供已校验的 WordNet 归档")
        if wordnet:
            if expand_wordnet_material:
                from .wordnet_depth import expanded_relations
                relations.extend(expanded_relations(wordnet, editions))
            else:
                from .wordnet_lexical import additional_relations
                relations.extend(additional_relations(wordnet, editions))
        indexed = index_relations(relations)
        opposites = defaultdict(set)
        for r in relations:
            if r.game == "R03":
                a, b = r.entries
                opposites[a.head].add(b.head)
                opposites[b.head].add(a.head)
        grouped, preview = defaultdict(list), []
        opened, forms = Counter(), Counter()
        for (book, unit), content in sorted(editions.items()):
            excluded = set(disabled.get(s.digest([book, unit]), ()))
            rows = list(word_options(content, indexed, excluded, opposites))
            if not rows:
                continue
            merged = merge(content, [(w["id"], f) for w, f, _ in rows], excluded, VERSION)
            if not merged:
                continue
            grouped[book].append((unit, rows))
            opened.update(set((f["game"], level) for _, f, level in rows))
            forms.update(f["game"] for _, f, _ in rows)
            preview.append(dict(book_id=book, unit_id=unit, rows=[
                dict(game=f["game"], level=level, word=w, form=f) for w, f, level in rows]))
        report.parent.mkdir(parents=True, exist_ok=True)
        write_json(report, dict(format=VERSION, units=preview))
        if publish:
            publish_packages(books, grouped, VERSION)
    except OperationalError as exc:
        db.session.invalidate()
        raise click.ClickException("MySQL 连接未完成提交。以正式覆盖审计为准，重跑可补齐未提交册次。") from exc
    except (KeyError, TypeError, ValueError, OSError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '预检通过'} {sum(opened.values())} 个档位、{sum(forms.values())} 道题。"
               f"{dict(forms)}；分档 {dict(opened)}")
