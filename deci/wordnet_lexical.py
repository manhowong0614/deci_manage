"""Build a conservative, bilingual bridge to the pinned Open English WordNet release."""

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import gzip
from hashlib import sha256
from itertools import islice, product
import re
from xml.etree import ElementTree as ET

from sqlalchemy import bindparam, inspect, text

from ext import db
from .challenge_bank import normalize, require
from .challenge_textbooks import gloss_parts
from .lexical_level_depth import LEXEME, Lexeme, Relation

ARCHIVE_SHA256 = "9ca6d1dcb75f822fdd66617f7d9da48142ace38dd544d6ad5e2feca1674ad3fe"
ATTRIBUTION = "Open English WordNet 2025 (CC BY 4.0)"
STOP = set("a an the and or but on of in at out by with to for from is are be been being was were as "
           "some any such that which where something anything someone person usually otherwise having "
           "used use one two more most any especially typically rather also different very may can".split())
WORD = re.compile(r"[a-z]{2,}")
PART = re.compile(r"[a-z]+")
POS_MAP = {
    "n": "n", "noun": "n", "v": "v", "verb": "v", "vi": "v", "vt": "v",
    "adj": "a", "a": "a", "adjective": "a", "adv": "r", "adverb": "r", "ad": "r",
}
IGNORE_CHAIN = {"thing", "entity", "whole", "abstraction", "object", "physical object",
                "psychological feature", "living thing", "unit", "concept", "part", "attribute", "quality"}


@dataclass(frozen=True)
class Sense:
    id: str
    head: str
    part: str
    concept: str
    antonyms: tuple[str, ...]


@dataclass(frozen=True)
class Concept:
    definition: str
    parents: tuple[str, ...]


@dataclass(frozen=True)
class Gloss:
    part: str
    chinese: frozenset
    english: str


def coarse_pos(value):
    if not isinstance(value, str):
        return None
    parts = {POS_MAP[label] for label in PART.findall(value.lower()) if label in POS_MAP}
    return next(iter(parts)) if len(parts) == 1 else None


def read_archive(path, heads=None):
    with path.open("rb") as archive:
        from hashlib import file_digest
        require(file_digest(archive, sha256).hexdigest() == ARCHIVE_SHA256,
                "Open English WordNet 2025 数据校验失败")
    senses, concepts = {}, {}
    with gzip.open(path, "rb") as stream:
        for _, el in ET.iterparse(stream, events=("end",)):
            if el.tag == "LexicalEntry":
                lemma = el.find("Lemma")
                raw = lemma.get("writtenForm", "") if lemma is not None else ""
                head = normalize(raw)
                if (heads is None or head in heads) and raw == raw.lower() and LEXEME.fullmatch(head):
                    part = lemma.get("partOfSpeech", "")
                    for member in el.findall("Sense"):
                        ident = member.get("id")
                        senses[ident] = Sense(ident, head, "a" if part == "s" else part, member.get("synset"),
                                              tuple(p.get("target") for p in member.findall("SenseRelation")
                                                    if p.get("relType") == "antonym"))
                el.clear()
            elif el.tag == "Synset":
                concepts[el.get("id")] = Concept(
                    el.findtext("Definition", ""),
                    tuple(r.get("target") for r in el.findall("SynsetRelation") if r.get("relType") == "hypernym"),
                )
                el.clear()
    require(senses and concepts, "词义关系数据为空")
    return senses, concepts


def stem(word):
    if len(word) >= 6 and word.endswith("ies"):
        return word[:-3] + "y"
    for suffix in ("ingly", "ments", "ing", "ed", "es", "s"):
        if len(word) - len(suffix) >= 4 and word.endswith(suffix):
            return word[:-len(suffix)]
    return word


@lru_cache(maxsize=50000)
def signature(string):
    # Skip examples, qualifiers and stop words. Do not apply synonym heuristics to a definition.
    definition = string.split(";")[0]
    return frozenset(stem(w) for w in WORD.findall(definition.casefold()) if w not in STOP)


def read_glosses(heads):
    query = text("""
        SELECT w.headword, t.part_of_speech, t.gloss_zh, t.gloss_en
        FROM deci_vocab_translation t JOIN deci_vocab_word w ON w.word_slug=t.word_slug
        WHERE LOWER(w.headword) IN :heads AND t.gloss_en IS NOT NULL AND t.gloss_en <> ''
    """).bindparams(bindparam("heads", expanding=True))
    result = defaultdict(set)
    ordered = iter(sorted(heads))
    with db.engine.connect() as connection:
        schema = inspect(connection)
        if not all(schema.has_table(table) for table in ('deci_vocab_word', 'deci_vocab_translation')):
            return result
        while batch := tuple(islice(ordered, 600)):
            for head, part, zh, en in connection.execute(query, {"heads": batch}):
                actual_pos = coarse_pos(part)
                chinese = frozenset(gloss_parts(zh))
                if actual_pos and chinese and isinstance(en, str):
                    result[normalize(head)].add(Gloss(actual_pos, chinese, en))
    return result


def definition_match(gloss, candidates, concepts):
    atoms = signature(gloss.english)
    if len(atoms) < 2:
        return None
    ranked = {}
    for sense in candidates:
        if sense.part != gloss.part or sense.concept not in concepts:
            continue
        key = sense.concept
        definition = signature(concepts[key].definition)
        common = len(atoms & definition)
        if not definition or common < 2:
            continue
        similarity = 2 * common / (len(atoms) + len(definition))
        if key not in ranked or ranked[key][0] < similarity:
            ranked[key] = similarity, sense
    values = sorted(ranked.values(), key=lambda row: (-row[0], row[1].id))
    if not values:
        return None
    score, sense = values[0]
    if score < 0.76 or len(values) > 1 and score - values[1][0] < 0.14:
        return None
    return sense


def project_senses(senses, concepts, bilingual):
    by_head = defaultdict(list)
    for sense in senses.values():
        by_head[sense.head].append(sense)
    mapped = defaultdict(set)
    for head, translations in bilingual.items():
        candidates = by_head.get(head, ())
        for record in translations:
            if sense := definition_match(record, candidates, concepts):
                mapped[sense.id].update(record.chinese)
    # A Chinese definition must not point to two different concepts of the same word/POS.
    consensus = defaultdict(set)
    for sid, meanings in mapped.items():
        sense = senses[sid]
        for zh in meanings:
            consensus[sense.head, sense.part, zh].add(sense.concept)
    return {
        sid: tuple(sorted(zh for zh in words if len(consensus[senses[sid].head, senses[sid].part, zh]) == 1))
        for sid, words in mapped.items()
    }


def tuples_for_chain(concepts, by_concept, allowed):
    """Only two explicitly recorded hypernym edges make a sortable noun chain."""
    for specific in sorted(allowed):
        for middle in concepts[specific].parents:
            if middle not in allowed:
                continue
            for broad in concepts[middle].parents:
                if broad not in allowed or len({specific, middle, broad}) != 3:
                    continue
                groups = [sorted(by_concept[c], key=lambda t: (len(t.head), t.head, t.id))[:4]
                          for c in (broad, middle, specific)]
                for chain in islice((p for p in product(*groups) if len({t.head for t in p}) == 3), 12):
                    yield chain


def additional_relations(path, editions):
    official = defaultdict(set)
    for content in editions.values():
        for w in content["words"]:
            if LEXEME.fullmatch(head := normalize(w["headword"])):
                official[head].update(gloss_parts(w["gloss_zh"]))
    senses, concepts = read_archive(path, official)
    projected = project_senses(senses, concepts, read_glosses(official))
    confirmed = {sid: meanings for sid, meanings in projected.items()
                 if meanings and set(meanings) & official[senses[sid].head]}
    lexemes = {sid: Lexeme(senses[sid].head, "|".join(meaning for meaning in meanings if
                       meaning in official[senses[sid].head] and "|" not in meaning))
               for sid, meanings in confirmed.items()}
    lexemes = {sid: e for sid, e in lexemes.items() if e.senses}
    by_concept = defaultdict(list)
    for sid, e in lexemes.items():
        sense = senses[sid]
        if sense.part == "n" and sense.concept in concepts and e.head not in IGNORE_CHAIN:
            by_concept[sense.concept].append(sense)
    emitted = set()
    for sid in sorted(lexemes):
        sense = senses[sid]
        for partner in sense.antonyms:
            if partner not in lexemes or sense.part != senses[partner].part:
                continue
            pair = lexemes[sid], lexemes[partner]
            key = "R03", *sorted(((p.head, p.senses) for p in pair))
            if pair[0].head != pair[1].head and key not in emitted:
                emitted.add(key)
                source = f"{ATTRIBUTION} · {sense.concept}, {senses[partner].concept}"
                yield Relation("R03", pair, "对应教材义项的相反关系", source=source)
    for chain in tuples_for_chain(concepts, by_concept, set(by_concept)):
        terms = tuple(lexemes[t.id] for t in chain)
        key = "R09", *((t.head, t.senses) for t in terms)
        if key not in emitted:
            emitted.add(key)
            source = f"{ATTRIBUTION} · " + ", ".join(s.concept for s in chain)
            yield Relation("R09", terms, "词义类别", source=source)
