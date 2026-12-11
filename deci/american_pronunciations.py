"""Read documented single-pronunciation words from a CMUdict text snapshot."""

from collections import defaultdict
import re


SYMBOLS = dict(zip(
    "AA AE AH AO AW AY B CH D DH EH ER EY F G HH IH IY JH K L M N NG OW OY P R S SH T TH UH UW V W Y Z ZH".split(),
    "ɑ æ ʌ ɔ aʊ aɪ b tʃ d ð ɛ ɝ eɪ f g h ɪ i dʒ k l m n ŋ oʊ ɔɪ p r s ʃ t θ ʊ u v w j z ʒ".split(),
    strict=True,
))
KEY = re.compile(r"([a-z]+)(?:\([1-9][0-9]*\))?\Z")


def documented_american(path, heads, excluded=(), preferred=None):
    """Use documented pronunciations. A preferred reading must be present in the file."""
    selected = set(heads) - set(excluded)
    records = defaultdict(set)
    with path.open(encoding="utf-8") as entries:
        for line in entries:
            words = line.partition("#")[0].split()
            if len(words) < 2 or not (match := KEY.fullmatch(words[0])):
                continue
            head = match[1]
            if head in selected:
                # Keep stress for the ambiguity check so noun/verb pairs are not merged.
                records[head].add(tuple(words[1:]))
    result = {}
    for head, choices in records.items():
        if preferred and head in preferred:
            choices = choices & {tuple(preferred[head].split())}
        if len(choices) != 1:
            continue
        sounds = next(iter(choices))
        try:
            result[head] = tuple(
                "ə" if p == "AH0" else "ɚ" if p == "ER0" else SYMBOLS[p.rstrip("012")]
                for p in sounds
            )
        except KeyError:
            continue
    return result
