"""Small, explicitly authored lexical relations. The unit always supplies the graded word."""

import re

from .challenge_bank import normalize, require
from .challenge_materials import option, rotate

ROLES = {"pair": "配对", "contrast": "对比", "context": "语境"}

# Word, accepted Chinese sense fragments; relation and deliberately off-dimension foils.
ANTONYMS = (
    (
        ("senior", "资历较深的|较高的|高级的"),
        ("junior", "资历较浅的|较低的|初级的"),
        "资历或级别",
        ("local", "active", "formal"),
    ),
    (("wide", "宽的|宽阔的|宽"), ("narrow", "窄的|狭窄的|窄"), "宽度", ("long", "high", "deep")),
    (("long", "长的|长"), ("short", "短的|短"), "长度", ("wide", "round", "bright")),
    (("early", "早的|早|提早"), ("late", "晚的|迟|晚"), "时间先后", ("daily", "quick", "quiet")),
    (("empty", "空的|空"), ("full", "满的|满"), "容纳量", ("round", "clean", "small")),
    (("quiet", "安静的|安静"), ("noisy", "吵闹的|嘈杂的"), "声音大小", ("bright", "cold", "slow")),
    (("expensive", "贵的|昂贵的"), ("cheap", "便宜的|廉价的"), "价格", ("popular", "warm", "clean")),
    (("heavy", "重的|沉重的|重"), ("light", "轻的|轻"), "重量", ("narrow", "soft", "round")),
    (("hot", "热的|炎热的|热"), ("cold", "冷的|寒冷的|冷"), "温度", ("loud", "large", "fresh")),
    (("clean", "干净的|干净"), ("dirty", "脏的|肮脏的|脏"), "清洁程度", ("tall", "new", "thin")),
    (("open", "打开的|开放的|打开"), ("closed", "关闭的|关着的"), "开关状态", ("near", "red", "old")),
    (("possible", "可能的"), ("impossible", "不可能的"), "可能性", ("recent", "active", "safe")),
    (("successful", "成功的"), ("unsuccessful", "不成功的|失败的"), "结果是否成功", ("general", "similar", "quiet")),
    (("similar", "相似的|类似的"), ("different", "不同的|不一样的"), "相似程度", ("early", "warm", "busy")),
    (("increase", "增加|增长"), ("decrease", "减少|下降"), "数量变化", ("describe", "prepare", "follow")),
    (("accept", "接受"), ("reject", "拒绝"), "接受与拒绝", ("arrive", "remember", "build")),
    (("arrive", "到达"), ("depart", "离开|出发"), "出行过程", ("carry", "wait", "move")),
    (("arrive", "到达"), ("leave", "离开"), "出行过程", ("carry", "wait", "move")),
    (("give", "给|给予"), ("receive", "收到|接收|得到"), "传递方向", ("draw", "start", "read")),
    (("borrow", "借入|借用|借来|借"), ("lend", "借出|借给"), "借用方向", ("buy", "take", "own")),
)

# Their two uses are genuinely distinct in the supplied frames. Hard uses a second pair of contexts.
CONTRASTS = (
    (
        ("arise", "出现|发生|产生"),
        ("rise", "升起|上升|上涨"),
        "发生或升起",
        ("A problem may ___ during the project.", "The sun will ___ at six."),
        ("New questions may ___ in class.", "Sea levels may ___ over time."),
        "arise 表示问题等出现，rise 表示升起、上升。",
    ),
    (
        ("rise", "升起|上升|上涨"),
        ("raise", "举起|提高|抬高"),
        "上升或举起",
        ("The water will ___ after the rain.", "Please ___ your hand before speaking."),
        ("Prices may ___ next year.", "The school may ___ the price of lunch."),
        "rise 表示主语自己上升，raise 后接被提高的对象。",
    ),
    (
        ("borrow", "借|借入|借用|借来"),
        ("lend", "借出|借给|借"),
        "借用方向",
        ("May I ___ a pen from you?", "Can you ___ me a pen?"),
        ("Students can ___ books from the library.", "The library can ___ students three books."),
        "borrow 对应从别人那里借入，lend 对应借给别人。",
    ),
    (
        ("arrive", "到达"),
        ("reach", "到达|抵达"),
        "到达时是否直接接地点",
        ("We will ___ at the station at noon.", "We will ___ the station at noon."),
        ("They may ___ in Beijing tonight.", "They may ___ Beijing tonight."),
        "arrive 通常和 at 或 in 搭配，reach 后直接接地点。",
    ),
    (
        ("listen", "听|听着|倾听"),
        ("hear", "听见|听到|听"),
        "主动聆听或听到",
        ("Please ___ to the recording.", "I can ___ a bird outside."),
        ("You should ___ to the teacher.", "Can you ___ the bell?"),
        "listen to 指主动听，hear 后可直接接听到的声音。",
    ),
    (
        ("look", "看|看着"),
        ("see", "看见|看到|看"),
        "主动看或看见",
        ("Please ___ at the map.", "You can ___ the mountain from here."),
        ("Everyone should ___ at the board.", "I can ___ your name on the list."),
        "look at 指主动看，see 后可直接接看见的对象。",
    ),
    (
        ("say", "说|说话"),
        ("tell", "告诉|讲述"),
        "说的内容或告知对象",
        ("Please ___ hello to Maya.", "Please ___ Maya the news."),
        ("You can ___ thank you to the driver.", "Can you ___ me the time?"),
        "say 后直接说话的内容，tell 可接人物和所告知的内容。",
    ),
    (
        ("job", "工作|职业"),
        ("work", "工作|劳动"),
        "可数职位或工作量",
        ("She found a new ___ at the library.", "She has a lot of ___ to do."),
        ("He applied for a part-time ___.", "We have too much ___ this week."),
        "a job 表示一份工作，泛指待做工作时用不可数的 work。",
    ),
    (
        ("bring", "带来|拿来"),
        ("take", "拿走|带走|携带"),
        "来去方向",
        ("Please ___ the papers here to me.", "Please ___ the empty boxes away."),
        ("Can you ___ your notebook to me?", "___ the dirty plates away, please."),
        "bring 侧重带到说话者所在处，take away 指带离。",
    ),
)

# Each level is a subtype of the preceding level, not simply a related word.
HIERARCHIES = (
    ("食物分类", (("food", "食物|食品"), ("fruit", "水果|果实"), ("apple", "苹果"))),
    ("饮品分类", (("drink", "饮料|饮品"), ("tea", "茶|茶叶"), ("green tea", "绿茶"))),
    ("动物分类", (("animal", "动物"), ("bird", "鸟|鸟类"), ("eagle", "鹰|老鹰"))),
    ("动物分类", (("animal", "动物"), ("mammal", "哺乳动物"), ("whale", "鲸|鲸鱼"))),
    ("交通工具分类", (("vehicle", "车辆|交通工具"), ("bus", "公共汽车|公交车|公共巴士"), ("school bus", "校车"))),
    ("学校分类", (("institution", "机构"), ("school", "学校"), ("primary school", "小学"))),
    ("出版物分类", (("publication", "出版物"), ("book", "书|书籍"), ("textbook", "教材|课本|教科书"))),
    ("运动分类", (("sport", "运动|体育运动"), ("ball sport", "球类运动"), ("basketball", "篮球|篮球运动"))),
    ("服装分类", (("clothes", "衣服|服装"), ("coat", "外套|大衣"), ("raincoat", "雨衣"))),
    ("写作体裁", (("writing", "写作|文章"), ("essay", "短文|散文|文章"), ("personal essay", "个人随笔"))),
)


def sense_matches(confirmed, sense_key):
    return bool(set(confirmed) & {normalize(part, chinese=True) for part in sense_key.split("|")})


def word_senses(words):
    result = {}
    for word in words:
        if (
            not isinstance(word, dict)
            or not isinstance(word.get("headword"), str)
            or not isinstance(word.get("gloss_zh"), str)
        ):
            continue
        head = normalize(word["headword"])
        result.setdefault(head, set()).update(
            normalize(part, chinese=True) for part in re.split(r"[；;，,、\n]+", word["gloss_zh"]) if part.strip()
        )
    return result


def aid_words(words, unit_heads, topic, role):
    return [
        dict(headword=head, gloss_zh=senses.split("|")[0], role=role, source="得词题材词表 · " + topic)
        for head, senses in words
        if not sense_matches(unit_heads.get(head, ()), senses)
    ]


def with_aid(form, aids):
    if aids:
        form["support_words"] = aids
    return form


def authored_extensions(row, confirmed, unit_heads, make_form):
    head, wid = normalize(row["headword"]), row["entry_id"]
    for first, second, topic, foils in ANTONYMS:
        pair = (first, second)
        target = next((entry for entry in pair if entry[0] == head and sense_matches(confirmed, entry[1])), None)
        if not target:
            continue
        for level, amount in (("easy", 0), ("normal", 1), ("hard", 3)):
            cards = [
                option("a", first[0]),
                option("b", second[0]),
                *[option(f"foil{i}", foil) for i, foil in enumerate(foils[:amount])],
            ]
            yield with_aid(
                make_form(
                    wid,
                    "R03",
                    level,
                    "-".join((first[0], second[0])),
                    dict(prompt=f"按「{topic}」这一维度选出反义词对。", cards=cards, dimension=topic),
                    dict(pair=["a", "b"]),
                    f"{first[0]} 和 {second[0]} 在「{topic}」这一维度上相反。",
                ),
                aid_words(pair, unit_heads, topic, "pair"),
            )
    for first, second, topic, normal, hard, explanation in CONTRASTS:
        pair = (first, second)
        if not any(head == token and sense_matches(confirmed, meanings) for token, meanings in pair):
            continue
        for level, frames in (("easy", normal), ("normal", normal), ("hard", hard)):
            names = [option("a", first[0]), option("b", second[0])]
            guide = explanation + "\n" if level == "easy" else ""
            prompt = f"{guide}把选项填到各自合适的句子里。\n① {frames[0]}\n② {frames[1]}"
            yield with_aid(
                make_form(
                    wid,
                    "R06",
                    level,
                    "-".join((first[0], second[0])),
                    dict(prompt=prompt, fields=dict(first=rotate(names, frames[0]), second=rotate(names, frames[1]))),
                    dict(combinations=[dict(first="a", second="b")]),
                    explanation,
                ),
                aid_words(pair, unit_heads, topic, "contrast"),
            )
    for topic, sequence in HIERARCHIES:
        if not any(head == token and sense_matches(confirmed, meanings) for token, meanings in sequence):
            continue
        ids = ["broad", "middle", "specific"]
        choices = [option(k, entry[0]) for k, entry in zip(ids, sequence)]
        for level, prompt in (
            ("easy", f"给「{topic}」里的三个词排序，从大类到最具体。"),
            ("normal", "按词义范围由大到小排序，找出最具体的概念。"),
            ("hard", "找出三个概念的上下位关系并排序。"),
        ):
            yield with_aid(
                make_form(
                    wid,
                    "R09",
                    level,
                    "-".join(ids) + "-" + sequence[-1][0],
                    dict(prompt=prompt, choices=rotate(choices, level)),
                    dict(orders=[ids]),
                    "范围由大到小：" + " → ".join(entry[0] for entry in sequence),
                ),
                aid_words(sequence, unit_heads, topic, "context"),
            )


def has_term(text, term):
    return bool(re.search(r"(?<![a-z0-9'-])" + re.escape(term) + r"(?![a-z0-9'-])", normalize(text)))


def visible_strings(value, key=None):
    if isinstance(value, str) and key not in ("id", "image_url"):
        yield value
    elif isinstance(value, dict):
        for label, entry in value.items():
            if label != "media":
                yield from visible_strings(entry, label)
    elif isinstance(value, list):
        for entry in value:
            yield from visible_strings(entry, key)


def verify_support(form, head, unit_heads):
    if "support_words" not in form:
        return
    support = form["support_words"]
    require(isinstance(support, list) and 0 < len(support) <= 12, "扩展素材须列明词汇、释义、用途及出处")
    face = form["face"]
    content = tuple(visible_strings(face))
    seen = set()
    for word in support:
        require(isinstance(word, dict) and set(word) == {"headword", "gloss_zh", "role", "source"}, "扩展词字段无效")
        require(all(isinstance(v, str) and 0 < len(v.strip()) <= 160 for v in word.values()), "扩展词缺少释义或出处")
        token = normalize(word["headword"])
        require(
            token != head and token not in seen and not sense_matches(unit_heads.get(token, ()), word["gloss_zh"]),
            "主考词、同义项教材词或重复词不能作为单元外扩展词",
        )
        require(
            word["role"] in ROLES and any(has_term(text, token) for text in content), "扩展词须与题面的辅助材料相符"
        )
        seen.add(token)
    game, key = form["game"], form["answer"]
    if game == "R03":
        indexed = {card["id"]: normalize(card["label"]) for card in face["cards"]}
        require(head in {indexed[cid] for cid in key["pair"]}, "反义配对必须考核本单元主考词")
    elif game == "R06":
        indexed = {
            field: {o["id"]: normalize(o["label"]) for o in choices} for field, choices in face["fields"].items()
        }
        require(
            all(head in {indexed[k][v] for k, v in combo.items()} for combo in key["combinations"]),
            "词义对比的每个正确组合都必须包括本单元主考词",
        )
    elif game == "R09":
        indexed = {option["id"]: normalize(option["label"]) for option in face["choices"]}
        require(all(head in {indexed[k] for k in ids} for ids in key["orders"]), "概念排序必须考核本单元主考词")
    else:
        require(
            any(has_term(text, head) for text in content) or any(has_term(text, head) for text in visible_strings(key)),
            "使用扩展词的题面缺少本单元主考词",
        )
