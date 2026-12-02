"""Module 1 integration fixture. Visible only to the configured local QA profile."""

from functools import lru_cache
import random
from hashlib import sha256
from ..challenge_bank import DIFFICULTIES

BOOK = "qa-junior-module"
# headword, matching glosses, near-sound distractors, sentence chunks, collocation, context clue
DATA = [
    ("flight", "航班", "班机", "fight|light", "Our|flight|leaves|at|noon.", "a direct flight", "leaves at noon"),
    (
        "because of",
        "由于",
        "因为",
        "in case of|instead of",
        "We|stayed|home|because of|rain.",
        "because of rain",
        "rain kept us home",
    ),
    (
        "direct",
        "直达的",
        "直达无中转的",
        "directly|director",
        "We|took|a|direct|train.",
        "a direct train",
        "there was no change of train",
    ),
    (
        "pilot",
        "飞行员",
        "飞机驾驶员",
        "pirate|pillow",
        "The|pilot|landed|the|plane.",
        "an airline pilot",
        "landed the plane",
    ),
    (
        "succeed",
        "成功",
        "取得成功",
        "success|seed",
        "They|hope|to|succeed|tomorrow.",
        "succeed in doing",
        "achieve their goal",
    ),
    (
        "as long as",
        "只要",
        "只需满足条件",
        "as soon as|as far as",
        "Come|as long as|you|feel|well.",
        "as long as you agree",
        "one condition is enough",
    ),
    (
        "school-leaver",
        "毕业生",
        "学校毕业生",
        "school leader|schoolteacher",
        "The|school-leaver|found|a|job.",
        "a young school-leaver",
        "just finished school",
    ),
    (
        "exactly",
        "确切地",
        "精确地",
        "exact|exactness",
        "She|knew|exactly|where|to go.",
        "exactly right",
        "with complete precision",
    ),
    (
        "stupid",
        "愚蠢的",
        "笨的",
        "student|studied",
        "That|was|a|stupid|mistake.",
        "a stupid mistake",
        "showing poor judgment",
    ),
    (
        "take care",
        "当心",
        "小心",
        "take charge|take turns",
        "Please|take care|on|wet|steps.",
        "take care on the ice",
        "avoid slipping",
    ),
    (
        "officer",
        "官员",
        "公务官员",
        "office|official",
        "An|officer|checked|our|forms.",
        "a customs officer",
        "checked our forms at customs",
    ),
    (
        "sir",
        "先生",
        "对男士的尊称",
        "stir|serve",
        "Thank|you,|sir,|for|helping.",
        "thank you, sir",
        "polite address to a man",
    ),
    (
        "expect",
        "预料",
        "预计",
        "except|expert",
        "We|expect|rain|this|evening.",
        "expect rain",
        "the forecast says rain is likely",
    ),
    (
        "wealthy",
        "富有的",
        "富裕的",
        "healthy|wealth",
        "The|wealthy|family|funded|it.",
        "a wealthy family",
        "they have ample money",
    ),
]


def options(labels):
    return [dict(id=str(i), label=label) for i, label in enumerate(labels)]


def unit_fixture(uid):
    return _unit(uid)


@lru_cache(2)
def _unit(uid):
    words = []
    for i, (en, zh, alias, near, chunks, collocation, clue) in enumerate(DATA):
        wid = f"W{i + 1:02d}"
        forms = []
        tokens = chunks.split("|")
        others = [j for j in range(len(DATA)) if j != i]
        for d in DIFFICULTIES:
            for variant in range(2):
                rng = random.Random(f"{uid}/{wid}/{d}/{variant}")
                other = rng.sample(others, 4)

                def add(game, face, **keys):
                    for field in ("choices", "meanings", "evidence", "chunks"):
                        if field not in face:
                            continue
                        mapped = {
                            o["id"]: sha256(f"{uid}:{wid}:{game}:{field}:{o['id']}:{o['label']}".encode()).hexdigest()[
                                :12
                            ]
                            for o in face[field]
                        }
                        for opt in face[field]:
                            opt["id"] = mapped[opt["id"]]
                        if field == "choices":
                            keys["solution"] = mapped[keys["solution"]]
                            for piece in face.get("segments", []):
                                if "choice_id" in piece:
                                    piece["choice_id"] = mapped[piece["choice_id"]]
                        elif field == "chunks":
                            keys["orders"] = [[mapped[k] for k in order] for order in keys["orders"]]
                        else:
                            index = 0 if field == "meanings" else 1
                            keys["solution"][index] = mapped[keys["solution"][index]]
                    forms.append(
                        dict(
                            id=f"{uid}-{wid}-{game}-{d}-{variant}",
                            variant_key=game + str(variant),
                            game=game,
                            difficulty=d,
                            face=face,
                            feedback=f"{en} · {zh}。例句 " + " ".join(tokens),
                            **keys,
                        )
                    )

                def choices(labels):
                    opts = options(labels)
                    rng.shuffle(opts)
                    return opts

                add(
                    "G01",
                    dict(prompt=en if not variant else en + " · " + " ".join(tokens)),
                    match=dict(
                        group=sha256((wid + "meaning").encode()).hexdigest()[:12], label=alias if variant else zh
                    ),
                    distractors=[dict(group="extra", label="码头" if not variant else "候车室")],
                )
                add(
                    "G02",
                    dict(prompt="完成搭配 · " + en if not variant else en + " · " + clue),
                    match=dict(group=sha256((wid + "collocation").encode()).hexdigest()[:12], label=collocation),
                    distractors=[dict(group="other", label="by candlelight")],
                )
                mask = list(en)
                letters = [j for j, c in enumerate(en) if c.isalpha()]
                blanks = rng.sample(letters, max(1, len(letters) // 2)) if d == "easy" else letters[1:] or letters
                for j in blanks:
                    mask[j] = "_"
                face = dict(prompt=zh if not variant else alias)
                if d != "hard":
                    face["mask"] = "".join(mask)
                add("G03", face, answers=[en])
                labels = [en, *near.split("|")[: 2 if d == "hard" else 1], DATA[other[0]][0], DATA[other[1]][0]]
                add(
                    "G04",
                    dict(
                        prompt="听录音，选择词形",
                        audio_url=f"/deci/static/assets/qa-audio/{wid}.wav",
                        choices=choices(labels[: 3 if d == "easy" else 4]),
                    ),
                    solution="0",
                )
                face = dict(prompt=en)
                if d != "hard":
                    face["part_of_speech"] = [
                        "n.",
                        "prep.",
                        "adj.",
                        "n.",
                        "v.",
                        "conj.",
                        "n.",
                        "adv.",
                        "adj.",
                        "phr.",
                        "n.",
                        "n.",
                        "v.",
                        "adj.",
                    ][i]
                if d == "easy":
                    face["topic"] = "Travel"
                if not variant:
                    add("G05", face, answers=[zh, alias])
                n = {"easy": 2, "normal": 3, "hard": 4}[d]
                fragments = [en, *[DATA[j][0] for j in other[: n - 1]]]
                segments = []
                for j, target in enumerate([i, *other[: n - 1]]):
                    sentence = " ".join(DATA[target][4].split("|"))
                    needle = fragments[j]
                    pos = sentence.lower().index(needle)
                    segments.extend(
                        [
                            dict(text=(" " if j else "") + sentence[:pos]),
                            dict(text=sentence[pos : pos + len(needle)], choice_id=str(j)),
                            dict(text=sentence[pos + len(needle) :]),
                        ]
                    )
                passage = "".join(seg["text"] for seg in segments)
                add(
                    "G06",
                    dict(
                        prompt=alias if variant else zh, passage=passage, segments=segments, choices=choices(fragments)
                    ),
                    solution="0",
                )
                add(
                    "G07",
                    dict(
                        prompt=" ".join(tokens) + " (" + clue + ")",
                        meanings=choices([zh, *[DATA[j][1] for j in other[: n - 1]]]),
                        evidence=choices([clue, *[DATA[j][6] for j in other[: n - 1]]]),
                    ),
                    solution=["0", "0"],
                )
                parts = tokens if d != "hard" else ["In", "our", "example,"] + tokens
                pieces = choices(parts)
                add(
                    "G08",
                    dict(prompt="还原例句 · " + (alias if variant else clue), chunks=pieces),
                    orders=[[str(k) for k in range(len(parts))]],
                )
                if d == "normal":
                    add(
                        "boss_choice",
                        dict(prompt=en, choices=choices([zh, *[DATA[j][1] for j in other[:3]]])),
                        solution="0",
                    )
        # Matching senses in the imported junior-school source books.
        refs = [41157, 41129, None, 41196, 41229, 41126, 41207, 46703, 41228, None, 46883, 41215, 41151, 41242]
        word = dict(id=wid, headword=en, gloss_zh=zh, forms=forms)
        if refs[i]:
            word["source_word_id"] = refs[i]
        words.append(word)
    return dict(book_id=BOOK, unit_id=uid, version="qa-1", abilities=["M", "F"], words=words)


def seed_catalog():
    """Install the workbook in the isolated test store through its normal record layout."""
    from .. import store
    from ..catalog import GLOBAL
    from ..challenge_release import CATALOG

    units = []
    index = {}
    for uid in ("module-1", "module-2"):
        unit = unit_fixture(uid)
        words = [dict(en=w["headword"], zh=w["gloss_zh"]) for w in unit["words"]]
        units.append(dict(id=uid, name=uid, words=words))
        store.put("unit_edition", [BOOK, uid], unit, owner=CATALOG)
        index[uid] = dict(total=len(words))
    store.put("unit_index", BOOK, index, owner=CATALOG)
    store.put("book", BOOK, dict(id=BOOK, stage="junior", grade="初中", edition="验证册",
                                volume="Module", version=1, units=units), owner=GLOBAL)
