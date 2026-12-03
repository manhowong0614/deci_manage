"""Small, isolated PRD examples used for content and end-to-end tests."""

from copy import deepcopy

from deci import store as s
from deci.catalog import GLOBAL, published_word

BOOK = "animal-test-book"
UNIT = "unit-1"
AUDIO = "/deci/static/assets/voice/"
IMAGE = "/deci/static/assets/atlas/flash.png"


def choices(*values):
    return [dict(id=value, label=value) for value in values]


def make(game, answer, **face):
    return dict(
        id=game.lower() + "-a",
        game=game,
        difficulty="normal",
        variant_key="a",
        face=dict(prompt="完成练习", **face),
        answer=answer,
        feedback="核对审校答案。",
    )


def combo(game, values, domains, **face):
    return make(game, {"combinations": [values]}, fields={k: choices(*v) for k, v in domains.items()}, **face)


def forms():
    return {
        "H01": make(
            "H01",
            {"stations": ["quiet", "quiet"]},
            media=dict(first=AUDIO + "book.wav", second=AUDIO + "apple.wav"),
            stations=[choices("quiet", "quite", "quick"), choices("quick", "quiet", "quite")],
        ),
        "H02": make(
            "H02",
            {"choices": ["dock_a"]},
            media=dict(prompt=AUDIO + "book.wav"),
            choices=[dict(id=f"dock_{i}", label=f"码头 {i}", image_url=IMAGE) for i in "abc"],
        ),
        "H03": make("H03", {"choices": ["bout"]}, media=dict(prompt=AUDIO + "book.wav"), choices=choices("a", "bout")),
        "H04": make(
            "H04",
            {"target": [1200, 1800], "neighbors": [[900, 1100], [1900, 2100]], "segment": "b"},
            media=dict(prompt=AUDIO + "book.wav"),
            duration_ms=3000,
            segments=[
                dict(id="a", bounds=[300, 500]),
                dict(id="b", bounds=[1200, 1800]),
                dict(id="c", bounds=[1100, 2100]),
            ],
        ),
        "H05": combo(
            "H05",
            dict(object="key", reference="notebook", relation="under"),
            dict(object=("key", "pen"), reference=("notebook", "book"), relation=("under", "over")),
            media=dict(prompt=AUDIO + "book.wav"),
            context="物品与参照物",
        ),
        "S01": make("S01", {}, media=dict(sample=AUDIO + "book.wav")),
        "S02": make("S02", {"accepted": ["umbrella"]}, image_url=IMAGE),
        "S03": make(
            "S03",
            {"slots": dict(destination=["library"], reference=["school"], relation=["across from"])},
            media=dict(prompt=AUDIO + "book.wav"),
            image_url=IMAGE,
        ),
        "S04": make(
            "S04",
            {"forbidden_forms": ["umbrellas"], "features": ["head", "dry", "handle"], "distinguishing": ["head"]},
            image_url=IMAGE,
            choices=choices("umbrella", "coat", "hat"),
            forbidden=["umbrella"],
        ),
        "R01": make("R01", {"pair": ["book", "书"]}, cards=choices("book", "书")),
        "R02": make("R02", {"accepted": ["推迟", "延迟"], "wrong": ["提前"]}),
        "R03": make("R03", {"pair": ["wide", "narrow"]}, cards=choices("wide", "narrow", "blue"), dimension="宽度"),
        "R04": combo(
            "R04",
            dict(position="went", lemma="go"),
            dict(position=("went", "home"), lemma=("go", "wend")),
            context="They went home early.",
        ),
        "R05": make(
            "R05",
            {"combinations": [dict(meaning="deal", evidence="refund"), dict(meaning="deal", evidence="response")]},
            fields=dict(meaning=choices("deal", "speak"), evidence=choices("refund", "response", "company")),
            context="The company addressed the complaints by offering refunds in response to the complaints.",
        ),
        "R06": combo(
            "R06", dict(first="borrow", second="lend"), dict(first=("borrow", "lend"), second=("borrow", "lend"))
        ),
        "R07": make(
            "R07",
            {"choices": ["late", "delay"]},
            clue="move to a later date",
            choices=choices("late", "delay", "sell"),
            segments=[
                dict(text="put off the match", choice_id="late"),
                dict(text="delay the match", choice_id="delay"),
                dict(text="sold tickets for the match", choice_id="sell"),
            ],
        ),
        "R08": combo(
            "R08", dict(affix="less", meaning="without"), dict(affix=("less", "ful"), meaning=("without", "with"))
        ),
        "R09": make(
            "R09", {"orders": [["vehicle", "bus", "school bus"]]}, choices=choices("bus", "vehicle", "school bus")
        ),
        "W01": make("W01", {"accepted": ["receive"]}, mask="r______"),
        "W02": make("W02", {"accepted": ["receive"]}, media=dict(prompt=AUDIO + "book.wav")),
        "W03": make(
            "W03", {"choice": "progress", "accepted": ["make progress"]}, choices=choices("progress", "school")
        ),
        "W04": make(
            "W04",
            {"scenes": [[dict(object="me", link="from", action="waking")]]},
            scenes=[
                dict(
                    prompt="The broken alarm prevented ...",
                    slots=["object", "link", "action"],
                    choices=choices("me", "from", "waking", "to", "wake"),
                )
            ],
        ),
        "W05": make(
            "W05",
            {
                "accepted": ["Heavy rain prevented us from going out."],
                "wrong": ["Heavy rain allowed us to go out."],
                "frames": [
                    [
                        dict(id="cause", variants=["heavy rain", "the storm"]),
                        dict(id="target", variants=["prevented"]),
                        dict(id="agent", variants=["us"]),
                        dict(id="structure", variants=["from"]),
                        dict(id="event", variants=["going out", "leaving the house"]),
                    ]
                ],
            },
        ),
        "W06": make(
            "W06",
            {
                "accepted": dict(first=["cost-effective"], second=["practical", "easy to implement"]),
                "wrong": dict(second=["cost-effective"]),
            },
            fields=dict(first="省钱的方案", second="易执行的方案"),
        ),
    }


def catalog():
    authored = forms()
    cold = make("W03", {"accepted": ["make progress"]}, cold=True)
    cold.update(id="w03-cold", variant_key="cold")
    first = [authored.pop(game) for game in ("H01", "H02", "H03", "H04", "H05", "S01", "S02", "S03", "S04")]
    second = [authored.pop(game) for game in ("R01", "R02")]
    alternate = deepcopy(second[0])
    alternate.update(id="r01-alt", variant_key="alt")
    second.append(alternate)
    words = [
        dict(en="quiet", zh="安静", forms=first),
        dict(en="book", zh="书", forms=second),
        dict(
            en="map",
            zh="地图",
            forms=[dict(make("R01", {"pair": ["map", "地图"]}, cards=choices("map", "地图")), id="r01-map")],
        ),
        dict(en="receive", zh="收到", forms=[authored.pop("W01"), authored.pop("W02")]),
        dict(en="make progress", zh="取得进展", forms=[authored.pop("W03"), cold]),
    ]
    words.extend(
        dict(en=w, zh=zh, forms=[authored.pop(game)])
        for game, w, zh in [
            ("R03", "wide", "宽"),
            ("R04", "go", "去"),
            ("R05", "address", "处理"),
            ("R06", "borrow", "借入"),
            ("R07", "put off", "推迟"),
            ("R08", "care", "关心"),
            ("R09", "vehicle", "交通工具"),
            ("W04", "prevent", "阻止"),
            ("W05", "prevent from", "防止"),
            ("W06", "plan", "方案"),
        ]
    )
    s.put(
        "book",
        BOOK,
        dict(
            id=BOOK,
            edition="QA",
            grade="QA",
            volume="QA",
            stage="senior",
            version=1,
            units=[dict(id=UNIT, name="试作", words=words)],
        ),
        owner=GLOBAL,
    )
    entries = []
    for word in words:
        wid = published_word(BOOK, UNIT, word)["entry_id"]
        entries.append(dict(id=wid, headword=word["en"], gloss_zh=word["zh"], forms=word["forms"]))
    return dict(reviewed=True, book_id=BOOK, unit_id=UNIT, version="qa-1", words=entries)
