"""Use bilingual, explicitly attested WordNet neighbors as teaching aids."""

from collections import defaultdict
from itertools import product

from .challenge_bank import normalize
from .challenge_textbooks import gloss_parts
from .lexical_level_depth import Lexeme, Relation
from .wordnet_lexical import (ATTRIBUTION, IGNORE_CHAIN, definition_match, read_archive, read_glosses, signature)


def aligned_senses(senses, concepts, bilingual):
    """Use the strict aligner, plus exact, unique one-token definitions."""
    grouped = defaultdict(list)
    for sense in senses.values():
        if sense.head in bilingual:
            grouped[sense.head].append(sense)
    exact = defaultdict(set)
    for word, records in bilingual.items():
        candidates = grouped.get(word, ())
        for record in records:
            if not signature(record.english):
                continue
            english = normalize(record.english).rstrip(". ")
            if not english:
                continue
            matches = {s.concept: s for s in candidates if s.part == record.part and s.concept in concepts
                       and normalize(concepts[s.concept].definition).rstrip(". ") == english}
            if len(matches) == 1:
                exact[next(iter(matches.values())).id].update(record.chinese)
            elif selected := definition_match(record, candidates, concepts):
                exact[selected.id].update(record.chinese)
    unambiguous = defaultdict(set)
    for sid, meanings in exact.items():
        sense = senses[sid]
        for meaning in meanings:
            unambiguous[sense.head, sense.part, meaning].add(sense.concept)
    return {sid: sorted(meaning for meaning in meanings
                        if len(unambiguous[senses[sid].head, senses[sid].part, meaning]) == 1
                        and "|" not in meaning)
            for sid, meanings in exact.items()}


def taxonomy_neighbors(concepts, starts):
    """Keep complete two-edge paths through each anchor, not guessed relatives."""
    children = defaultdict(set)
    for cid, concept in concepts.items():
        for pid in concept.parents:
            if pid in concepts:
                children[pid].add(cid)
    for start in sorted(starts):
        parents = tuple(p for p in concepts[start].parents if p in concepts)
        for upper in parents:
            for broad in concepts[upper].parents:
                if broad in concepts and len({broad, upper, start}) == 3:
                    yield start, (broad, upper, start)
            for lower in sorted(children[start]):
                if len({upper, start, lower}) == 3:
                    yield start, (upper, start, lower)
        for middle in sorted(children[start]):
            for specific in sorted(children[middle]):
                if len({start, middle, specific}) == 3:
                    yield start, (start, middle, specific)


def teaching_aids(senses, concepts, official, main):
    """Choose source candidates close to the exact anchor, before reading their glosses."""
    valid_main = {sid for sid, zh in main.items()
                  if set(zh) & official[senses[sid].head] and senses[sid].concept in concepts}
    by_concept = defaultdict(list)
    for sense in senses.values():
        if sense.part in ("n", "v") and sense.head not in IGNORE_CHAIN and len(sense.head) <= 28:
            by_concept[sense.concept].append(sense)
    starts = {senses[sid].concept for sid in valid_main if senses[sid].part in ("n", "v")}
    # Limit broad ancestor expansions. Each anchor still considers all of its direct
    # parents and its lexicalized children, with book vocabulary preferred where possible.
    candidates = defaultdict(list)
    nodes = set()
    for start, triple in taxonomy_neighbors(concepts, starts):
        if all(by_concept.get(cid) for cid in triple):
            candidates[start].append(triple)
    for start, triples in candidates.items():
        triples.sort(key=lambda triple: (
            triple.index(start), -sum(any(t.head in official for t in by_concept[c]) for c in triple),
            sum(min(len(t.head) for t in by_concept[c]) for c in triple), triple))
        candidates[start] = triples[:64]
        nodes.update(c for triple in candidates[start] for c in triple)
    ids = {p for sid in valid_main for p in senses[sid].antonyms if p in senses}
    for node in nodes:
        group = sorted(by_concept[node], key=lambda t: (t.head not in official, len(t.head), t.head, t.id))
        ids.update(t.id for t in group[:10])
    return valid_main, candidates, ids


def expanded_relations(path, editions):
    official = defaultdict(set)
    for edition in editions.values():
        for word in edition["words"]:
            official[normalize(word["headword"])].update(gloss_parts(word["gloss_zh"]))
    senses, concepts = read_archive(path)
    formal = {sid: s for sid, s in senses.items() if s.head in official}
    primary = aligned_senses(formal, concepts, read_glosses(official))
    main, candidates, aids = teaching_aids(senses, concepts, official, primary)
    reference = read_glosses({senses[sid].head for sid in aids if senses[sid].head not in official})
    # Polysemy is checked against all senses of a given auxiliary head, never just
    # against the desired sense on the path. This prevents false-positive alignment.
    notes = {**primary, **aligned_senses(senses, concepts, reference)}
    aid = {sid: Lexeme(senses[sid].head, "|".join(zh)) for sid, zh in notes.items() if zh}
    main_terms = {sid: Lexeme(senses[sid].head, "|".join(z for z in notes[sid] if z in official[senses[sid].head]))
                  for sid in main}
    by_concept = defaultdict(list)
    for sid in main | aids:
        if (term := aid.get(sid)) and senses[sid].part in ("n", "v") and term.head not in IGNORE_CHAIN:
            by_concept[senses[sid].concept].append(sid)
    seen = set()
    for sid, target in sorted(main_terms.items()):
        sense = senses[sid]
        for peer in sense.antonyms:
            if peer not in aid or senses[peer].part != sense.part or aid[peer].head == target.head:
                continue
            pair = target, aid[peer]
            key = "R03", tuple(sorted((e.head, e.senses) for e in pair))
            if key not in seen:
                seen.add(key)
                yield Relation("R03", pair, "对应教材义项的相反关系",
                               source=f"{ATTRIBUTION} · {sense.concept}, {senses[peer].concept}")
        entered = 0
        for triple in candidates.get(sense.concept, ()):
            index = triple.index(sense.concept)
            members = [[sid] if i == index else sorted(
                (p for p in by_concept.get(node, ()) if senses[p].part == sense.part),
                key=lambda p: (aid[p].head not in official, len(aid[p].head), p))[:3]
                for i, node in enumerate(triple)]
            for path_ in product(*members):
                chain = tuple(target if p == sid else aid[p] for p in path_)
                key = "R09", tuple((e.head, e.senses) for e in chain)
                if (key in seen or len({e.head for e in chain}) != 3
                        or any(a.head in b.head.split() or b.head in a.head.split()
                               for i, a in enumerate(chain) for b in chain[i + 1:])):
                    continue
                seen.add(key)
                entered += 1
                yield Relation("R09", chain, "词义包含关系", source=f"{ATTRIBUTION} · " + ", ".join(triple))
                break
            if entered == 6:
                break
