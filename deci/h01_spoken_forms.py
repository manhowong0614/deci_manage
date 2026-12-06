"""Attested inflection contrasts for the phoneme-based H01 challenge."""

from collections import defaultdict
import re

from .american_pronunciations import documented_american
from .challenge_bank import normalize
from .challenge_textbooks import gloss_parts
from .h04_audio import HETERONYMS
from .wordnet_lexical import coarse_pos


EXPRESSION = re.compile(r"[a-z]+(?: [a-z]+){0,3}\Z")
FINITE = {"singular": "第三人称单数", "past": "过去式", "plural": "复数"}
IRREGULAR_PAST = {
    "begin": "began", "bend": "bent", "bring": "brought", "build": "built",
    "buy": "bought", "catch": "caught", "choose": "chose", "come": "came",
    "deal": "dealt", "draw": "drew", "drink": "drank", "drive": "drove",
    "eat": "ate", "fall": "fell", "feel": "felt", "find": "found",
    "forget": "forgot", "freeze": "froze", "get": "got", "give": "gave",
    "go": "went", "grow": "grew", "hang": "hung", "have": "had",
    "hear": "heard", "hide": "hid", "hold": "held", "keep": "kept",
    "know": "knew", "lay": "laid", "lead": "led", "leave": "left",
    "lend": "lent", "lose": "lost", "make": "made", "meet": "met",
    "pay": "paid", "rise": "rose", "run": "ran", "say": "said",
    "see": "saw", "sell": "sold", "send": "sent", "shake": "shook",
    "shine": "shone", "shoot": "shot", "sing": "sang", "sink": "sank",
    "sit": "sat", "sleep": "slept", "speak": "spoke", "spend": "spent",
    "stand": "stood", "steal": "stole", "strike": "struck", "swim": "swam",
    "take": "took", "teach": "taught", "tear": "tore", "tell": "told",
    "think": "thought", "throw": "threw", "understand": "understood",
    "wake": "woke", "wear": "wore", "win": "won", "write": "wrote",
    # Some verbs have no distinct past spelling. Do not invent one.
    "burst": "burst", "cost": "cost", "cut": "cut", "hit": "hit", "hurt": "hurt",
    "let": "let", "put": "put", "quit": "quit", "set": "set", "shut": "shut",
    "split": "split", "spread": "spread", "upset": "upset",
}
# In multiword textbook verbs these common particles can be pronounced as a
# separate word. Use exactly the same particle sequence in every option.
PARTICLES = frozenset("about across ahead along around away back by down for forward from in into off on out over through to together toward towards under up upon with".split())
IRREGULAR_PLURAL = {
    "child": "children", "foot": "feet", "goose": "geese", "man": "men",
    "mouse": "mice", "person": "people", "tooth": "teeth", "woman": "women",
    "deer": "deer", "fish": "fish", "sheep": "sheep",
}


def ending_s(word):
    if word.endswith("y") and word[-2] not in "aeiou":
        return word[:-1] + "ies"
    if word.endswith(("s", "sh", "ch", "x", "z", "o")):
        return word + "es"
    return word + "s"


def past_spellings(word):
    if word in IRREGULAR_PAST:
        return (IRREGULAR_PAST[word],)
    if word.endswith("e"):
        return (word + "d",)
    if word.endswith("y") and word[-2] not in "aeiou":
        return (word[:-1] + "ied",)
    spellings = [word + "ed"]
    if re.search(r"[^aeiou][aeiou][^aeiouwxy]\Z", word):
        spellings.append(word + word[-1] + "ed")
    return spellings


def inflections(word, part):
    if not (5 <= len(word) <= 29 and EXPRESSION.fullmatch(word)):
        return ()
    first, *rest = word.split()
    if len(first) < 2 or first in HETERONYMS:
        return ()
    if part == "v" and all(t in PARTICLES for t in rest):
        s = {"have": "has", "do": "does", "go": "goes"}.get(first, ending_s(first))
        return tuple((kind, " ".join([new, *rest])) for kind, new in
                     [("singular", s), *(("past", p) for p in past_spellings(first))] if new != first)
    if part == "n" and not rest:
        other = IRREGULAR_PLURAL.get(first, ending_s(first))
        return (("plural", other),) if other != first else ()
    return ()


def documented_forms(editions, source_units, cmu_dictionary):
    """Use confirmed textbook POS and CMUdict entries, without guessing how a form sounds."""
    candidates = {}
    anchors = {}
    surface = set()
    for key, edition in editions.items():
        official = {r["entry_id"]: r for r in source_units[key]}
        for word in edition["words"]:
            if word["word_tier"] != "stretch" or word["id"] not in official:
                continue
            source = official[word["id"]]
            head = normalize(word["headword"])
            if head != normalize(source["headword"]):
                continue
            if not (forms := inflections(head, coarse_pos(source.get("pos")))):
                continue
            meanings = gloss_parts(word["gloss_zh"])
            if not meanings:
                continue
            key_word = key, word["id"]
            anchors[key_word] = head, meanings[0]
            candidates[key_word] = forms
            for label in (head, *(form for _, form in forms)):
                surface.update(label.split())
    sounds = documented_american(cmu_dictionary, surface, HETERONYMS)
    result, primary = {}, defaultdict(set)

    def combined(label):
        tokens = label.split()
        return tuple(p for token in tokens for p in sounds[token]) if all(t in sounds for t in tokens) else None

    for key_word, entries in candidates.items():
        head, meaning = anchors[key_word]
        if (spoken := combined(head)) is None:
            continue
        primary[head].add(spoken)
        unique = {}
        for kind, label in entries:
            if len(label) <= 32 and (pronunciation := combined(label)) and pronunciation != spoken:
                unique.setdefault(kind, []).append((label, pronunciation))
        # Spelling alternatives need a single documented pronunciation. If
        # pronunciation is identical, prefer the canonical un-doubled form.
        result[key_word] = {
            choices[0][0]: (kind, choices[0][1], meaning) for kind, choices in unique.items()
            if len({p for _, p in choices}) == 1
        }
    return result, {label: next(iter(values)) for label, values in primary.items() if len(values) == 1}
