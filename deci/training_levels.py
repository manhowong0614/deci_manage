"""Independent, unit-relative vocabulary bands and editorial profiles for all games."""

from collections import Counter
import re

WORD_TIERS = ("basic", "core", "stretch")
WORD_TIER_NAMES = dict(basic="基础词", core="进阶词", stretch="拓展词")
LEVEL_RULE = "unit-vocabulary-1"
TRAINING_LEVELS = {
    "low": ("低", "basic", "easy"),
    "medium": ("中", "core", "normal"),
    "high": ("高", "stretch", "hard"),
}

# Each row describes the evidence or assistance the author must vary. A description by
# itself never makes a game available: availability always comes from reviewed forms.
FORM_PROFILES = {
    "H01": ("远音干扰，分站辨认", "加入同首音干扰", "用近音词及不同录音辨认"),
    "H02": ("用轮廓差异明显的三张图", "用同主题三张图", "用同类且外观近似的三张图"),
    "H03": ("分拍提示，辨认明显的音节", "自然语速，辨认重读", "弱读或相邻节奏接近"),
    "H04": ("标出大致区域，裁切孤立目标", "依据自然语流定位", "连读中定位并避开紧邻词"),
    "H05": ("先给对象指引，再听单条指令", "一次听清对象、参照、关系", "指令成组，参照或关系更相似"),
    "S01": ("显示词形，边听边模仿", "先听范音，再查看词形跟读", "不看词形，听后复述并自检"),
    "S02": ("图加类别或首音线索", "单看明确图像说完整词", "从相似场景辨认并说完整词"),
    "S03": ("地图高亮路线并给关系提示", "普通地图，口述三个语义槽", "相似地标中独立说明三个语义槽"),
    "S04": ("给特征类别提示，不显示禁词答案", "保留审核的禁词和三个候选", "近义候选，靠排他性特征区分"),
    "R01": ("英汉分区，缩小搜索范围", "英汉卡混排，核对教材词义", "相似词形及词义集中排列"),
    "R02": ("给词性或中文长度线索回忆", "无提示回忆一个教材义项", "根据真实例句判断在语境中的义项"),
    "R03": ("给出反义维度，干扰差异明显", "依同一维度配对反义词", "同主题近义词干扰，仍只在明确维度配对"),
    "R04": ("标记词形位置，识别原形", "独立定位并还原原形", "再判断实际变化形式"),
    "R05": ("标出证据所在分句", "从全文确定义项和证据", "相邻义项干扰，必须选择有区分力的证据"),
    "R06": ("给出词义对照，区别两个用法", "用成对语境独立辨析", "使用更相似的语境和例外用法"),
    "R07": ("给出释义线索和短片段", "在片段中定位有效改写", "同主题改写干扰，保留语义要点"),
    "R08": ("给词根提示，选词缀和含义", "独立辨认词缀和词义变化", "用近形词缀或同词族干扰"),
    "R09": ("给概念类别提示，排三层", "独立按意义范围排三层", "同主题抽象概念，独立排三层"),
    "W01": ("隔字母显示词形线索", "只给首字母", "不给字母提示，写完整词形"),
    "W02": ("先给中文义项，再听音拼写", "听音拼写，提示字母个数", "只按读音写完整词形"),
    "W03": ("即时题用明显的错误搭配", "即时题加常见干扰，冷题不展示选项", "使用近似搭配或更少的语境线索"),
    "W04": ("保留相邻词块，只填一个货槽", "填两个货槽，还原一个语境", "在两个不同审校语境中还原"),
    "W05": ("给写作结构提示，完成一个任务句", "按交际意图独立写句", "在语境约束下独立写句"),
    "W06": ("标明两处问题并给修改方向", "独立修订两个字段", "近义表达干扰，修订后同时符合两处语义"),
}


def word_levels(words, *, repeats=None):
    """Rank within the selected unit using visible lexical evidence, not learner history.

    Short, recurrent one-word entries tend to the basic band; phrases, longer
    spellings and multiple senses tend to stretch. Explicit editorial bands win.
    """
    repeats = repeats or {}
    ranked = []
    for position, row in enumerate(words):
        head = row["headword"].casefold().strip()
        tokens = re.findall(r"[a-z]+(?:['’-][a-z]+)*", head)
        letters = sum(ch.isalpha() for ch in head)
        senses = len({piece.strip() for piece in re.split(r"[；;\n]", row["gloss_zh"]) if piece.strip()})
        complexity = (
            5 * max(0, len(tokens) - 1)
            + min(letters, 25)
            + 2 * max(0, senses - 1)
            + int("-" in head or "'" in head)
            - min(3, max(0, repeats.get(head, 1) - 1))
        )
        ranked.append((complexity, position, row.get("id") or row["entry_id"], row.get("word_tier")))
    ordered = sorted(ranked)
    total = len(ordered)
    bands = {}
    for i, (_, _, identifier, manual) in enumerate(ordered):
        if total == 1:
            inferred = "core"
        elif total == 2:
            inferred = ("basic", "stretch")[i]
        else:
            inferred = WORD_TIERS[min(2, (i * 3) // total)]
        bands[identifier] = manual or inferred
    return bands


def prepare_levels(unit):
    if any("word_tier" not in w for w in unit["words"]):
        bands = word_levels(unit["words"])
        for word in unit["words"]:
            word.setdefault("word_tier", bands[word["id"]])
    return unit


def tier_summary(unit):
    counts = Counter(w["word_tier"] for w in unit["words"])
    return [dict(id=t, label=WORD_TIER_NAMES[t], count=counts[t]) for t in WORD_TIERS]


def level_options(unit):
    counts = Counter(w["word_tier"] for w in unit["words"])
    return [
        dict(
            id=id,
            label=label,
            word_tier=tier,
            word_label=WORD_TIER_NAMES[tier],
            difficulty=difficulty,
            word_count=counts[tier],
        )
        for id, (label, tier, difficulty) in TRAINING_LEVELS.items()
    ]


def level_counts(tier_counts):
    return {id: tier_counts[tier][difficulty] for id, (_, tier, difficulty) in TRAINING_LEVELS.items()}


def level_for(tier, difficulty):
    return next((id for id, profile in TRAINING_LEVELS.items() if profile[1:] == (tier, difficulty)), None)
