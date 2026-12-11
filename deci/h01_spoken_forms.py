"""Attested inflection contrasts for the phoneme-based H01 challenge."""

from collections import defaultdict
from pathlib import Path
import re

from .american_pronunciations import documented_american
from .challenge_bank import normalize
from .challenge_textbooks import gloss_parts
from .h04_audio import HETERONYMS
from .wordnet_lexical import coarse_pos
from .challenge_bank import require


EXPRESSION = re.compile(r"[a-z]+(?: [a-z]+){0,3}\Z")
FINITE = {"singular": "第三人称单数", "past": "过去式", "plural": "复数", "related": "相关近音"}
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
# These are literal textbook expressions, not token guesses. A comma variant
# or a phrase containing a learner placeholder cannot enter the audio plan.
REVIEWED_VERB_PHRASES = frozenset("""
adapt to|appeal to|apply for|argue with|ask for|associate with|back away|back down|bank on|benefit from|break down|
bring about|bring up|build up|burst into|call on|call up|care for|carry on|carry out|catch up|check in|check out|
come about|come across|come along|come from|come out|come up|come up with|consist of|contribute to|cope with|
count on|cut down|deal with|depend on|die away|die out|draw water|dress up|drop out|end with|fade away|fall apart|
fall asleep|figure out|fill in|fit in|focus on|get across|get along|get back|get into|get off|get on|get out|
get out of|get over|get rid of|give away|give in|give up|go ahead|go against|go beyond|go by|go in for|go off|
go out|grow up|hand in|hang out|head for|head to|help out|hold back|hold on|hold on to|interact with|join in|
keep away from|keep off|keep on|keep silent|lead to|leave out|let down|lie down|live off|live on|look after|
look around|look down on|look for|look forward to|look into|look out|look up|lose heart|make a difference|
make a living|make it|make sense|make up|mean to|move on|open up|opt out|participate in|pass by|pass down|
pass on|pay for|pick out|pick up|point out|point to|pop up|pull out|put aside|put away|put down|put into practice|
put off|put on|put out|put up|raise awareness|reach out|refer to|relate to|rely on|result from|result in|
run away|run out|run out of|scale up|seek out|sell out|send for|set apart|set aside|set off|set out|set sail|
set up|settle down|settle in|share in|show up|shrink from|shut down|shut off|sign in|sign up|sit back|slow down|
sort out|speed up|stand by|stand for|stand out|start with|stay up|steer clear of|step into|stick to|suffer from|
switch off|switch on|take a breath|take a shower|take a tour|take action|take apart|take care of|take down|
take in|take off|take on|take out|take over|take part in|take turns|talk about|test out|think twice|throw away|
turn around|turn down|turn in|turn into|turn off|turn on|turn out|turn to|use up|wake up|watch out|wear out|
weigh up|wipe out|work on|work out|wrap up|belong to|cheer up|delight in|hold fast to|insist on|
keep in mind|make ends meet|make sure|take advantage of|clean up|hang on|make mistakes|dawn on|trip over|
gather crops|sail past|pave the way|stare at|keep fit|take place|derive from|devote to|flock to|take risks|
step into|keep silent|take cover|go out for a picnic|hold a big parade|express thanks|
engage with|comment on|use up|exceed the speed|make preparations|take scans of|stick with|soak up|
have yet to|have a say|lay aside|give something away
""".replace("\n", "").split("|"))
SHARED_READINGS = {
    "a": "AH0", "an": "AH0 N", "and": "AH0 N D", "around": "ER0 AW1 N D",
    "be": "B IY1", "for": "F AO1 R", "in": "IH1 N", "into": "IH1 N T UW0",
    "on": "AA1 N", "the": "DH AH0", "to": "T UW1", "that": "DH AH0 T", "with": "W IH1 TH",
}
REVIEWED_US_READINGS = {
    "get": "G EH1 T", "gets": "G EH1 T S",
    "landscape": "L AE1 N D S K EY2 P", "landscapes": "L AE1 N D S K EY2 P S",
    "advertised": "AE1 D V ER0 T AY2 Z D",
    "evolution": "EH2 V AH0 L UW1 SH AH0 N",
    "has": "HH AE1 Z", "be": "B IY1", "been": "B IH1 N", "is": "IH1 Z",
}
CMU_SPELLINGS = {"favoured": "favored", "favour": "favor", "favours": "favors"}
NO_PLURAL_CONTRAST = frozenset("""
advice anger baggage cash chaos clothing commerce comprehension confidence courage dust education energy equipment
evidence feedback fitness food furniture grief happiness health help homework ignorance information intelligence
justice knowledge laughter leisure literature luggage mail membership mercy money music news patience permission
pollution poverty progress publicity relief research rice safety software space staff stationery traffic tuition
unease violence waste water weather wisdom work
""".split())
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
    if word in REVIEWED_VERB_PHRASES or part == "v" and all(t in PARTICLES for t in rest):
        s = {"have": "has", "do": "does", "go": "goes"}.get(first, ending_s(first))
        return tuple((kind, " ".join([new, *rest])) for kind, new in
                     [("singular", s), *(("past", p) for p in past_spellings(first))] if new != first)
    if part == "n" and not rest and word not in NO_PLURAL_CONTRAST:
        other = IRREGULAR_PLURAL.get(first, ending_s(first))
        return (("plural", other),) if other != first else ()
    return ()


def related_terms():
    """Read the pair-level semantic review, not just an orthographic prefix."""
    result = defaultdict(dict)
    path = Path(__file__).with_name("data") / "sonar-reviewed-near-forms.tsv"
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line or line.startswith("#"):
            continue
        base, base_sense, label, auxiliary_sense = line.split("\t")
        require(EXPRESSION.fullmatch(base) and EXPRESSION.fullmatch(label) and base != label
                and base_sense and auxiliary_sense and label not in result[base], "近音对照词需要独立审校记录")
        result[base][label] = base_sense.split("|"), auxiliary_sense
    return result


def documented_forms(editions, source_units, cmu_dictionary):
    """Use confirmed textbook POS and CMUdict entries, without guessing how a form sounds."""
    candidates = {}
    anchors = {}
    surface = set()
    reviewed = related_terms()
    for key, edition in editions.items():
        official = {r["entry_id"]: r for r in source_units[key]}
        for word in edition["words"]:
            if word["word_tier"] != "stretch" or word["id"] not in official:
                continue
            source = official[word["id"]]
            head = normalize(word["headword"])
            if head != normalize(source["headword"]):
                continue
            meanings = gloss_parts(word["gloss_zh"])
            if not meanings:
                continue
            forms = [(kind, label, meanings[0]) for kind, label in inflections(head, coarse_pos(source.get("pos")))]
            forms.extend(("related", label, note) for label, (allowed, note) in reviewed.get(head, {}).items()
                         if any(tag in word["gloss_zh"] for tag in allowed)
                         and not any(other == label for _, other, _ in forms))
            if not forms:
                continue
            key_word = key, word["id"]
            anchors[key_word] = head, meanings[0]
            candidates[key_word] = forms
            for label in (head, *(form for _, form, _ in forms)):
                surface.update(CMU_SPELLINGS.get(t, t) for t in label.split())
    sounds = documented_american(cmu_dictionary, surface, HETERONYMS, preferred=REVIEWED_US_READINGS)
    shared = documented_american(cmu_dictionary, surface & SHARED_READINGS.keys(), preferred=SHARED_READINGS)
    result, primary = {}, defaultdict(set)

    def combined(label):
        first, *rest = (CMU_SPELLINGS.get(t, t) for t in label.split())
        tail = [shared.get(t, sounds.get(t)) for t in rest]
        return sounds[first] + tuple(p for entry in tail for p in entry) if first in sounds and all(tail) else None

    for key_word, entries in candidates.items():
        head, meaning = anchors[key_word]
        if (spoken := combined(head)) is None:
            continue
        primary[head].add(spoken)
        unique = {}
        for kind, label, gloss in entries:
            if len(label) <= 32 and (pronunciation := combined(label)) and pronunciation != spoken:
                entry_key = (kind, label if kind == "related" else None)
                unique.setdefault(entry_key, []).append((label, pronunciation, gloss))
        # Spelling alternatives need a single documented pronunciation. If
        # pronunciation is identical, prefer the canonical un-doubled form.
        result[key_word] = {
            choices[0][0]: (kind, choices[0][1], choices[0][2]) for (kind, _), choices in unique.items()
            if len({p for _, p, _ in choices}) == 1
        }
    return result, {label: next(iter(values)) for label, values in primary.items() if len(values) == 1}
