"""Theme index for source-labelled listening distractors from formal senior units."""

from collections import defaultdict
from functools import lru_cache
import re

from .challenge_bank import normalize, require
from .challenge_textbooks import gloss_parts
from .seven_games import anchor, assert_anchors


TOPIC_MATCH = {
    "校园与学习": r"education|learn(?:ing|er|ers)?|strategies and habits|school(?:life|mates)?|teachers?|"
                   r"teenage life|new start|welcome unit|careers?|life choices|exam|classroom|学校|校园|学习|教育",
    "语言文学与传媒": r"language(?:s)?|english|poetr(?:y|ies)|poems?|literature|writing|words|"
                       r"exploring literature|digital media|media|the internet|world online|"
                       r"languages around the world|文学|语言|诗歌|媒体|网络",
    "体育与健康": r"sports?|fitness|sporty|health(?:y)?|fit for life|olympic|faster, higher, stronger|"
                  r"first aid|stress|feeling good|human biology|the senses|体育|运动|健身|健康|人体|急救",
    "亲友与交往": r"friends?(?:hip)?|family|parents?|relationships?|getting along|helpful schoolmates|"
                  r"elders|hope and love|volunteer(?:ing|s)?|body language|charity|友谊|朋友|亲情|家庭|志愿|人际",
    "文化与节庆": r"culture|cultures|cultural|heritage|festivals?|traditions?|celebrat(?:e|ions?)|"
                  r"customs|civilisation|civilization|文化|传统|节日|文明",
    "自然与环境": r"nature|natural disasters?|wild(?:life)?|animals?|plants?|greener earth|"
                  r"green living|earth first|conservation|environment|delicate world|survival|"
                  r"save the planet|humans and nature|working the land|自然|环境|植物|动物|生态|灾害|农业",
    "旅行与地理": r"travel(?:l?ing|l?ers?)?|on the road|adventur(?:e|ing)|geography|places of interest|"
                  r"vast land|travel(?:l?ers?)' tales|parks|journey|tourism|"
                  r"places|旅行|旅游|地理|交通|园区",
    "科学与技术": r"technology|science|scientists?|invention|innovation|space exploration|"
                  r"internet|digital humans|future living|looking into the future|vr and our life|"
                  r"information technology|the world online|科技|科学|技术|发明|航空|太空",
    "音乐与表演艺术": r"music|films?|stage|screen|movie|cinema|camera|performances?|"
                       r"art|artists?|painting|meeting the muse|the universal language|"
                       r"艺术|音乐|电影|舞台|表演",
    "饮食与营养": r"food|healthy diet|nutrition|meal|cooking|working the land|饮食|营养|食品",
    "情绪与心理": r"being a teenager|let's talk teens|face values|attitude to life|"
                  r"the story of success|lessons in life|self-control|non-verbal communication",
    "沟通与处理分歧": r"non-verbal communication|conflict and compromise|morals and virtues|"
                       r"understanding each other|caring for each other",
}
PATTERNS = {
    label: re.compile(rf"(?<![a-z])(?:{pattern})(?![a-z])")
    for label, pattern in TOPIC_MATCH.items()
}
# This title is generic. Its actual reading and glossary cover water scarcity,
# climate displacement and water conservation, not a generic civic topic.
REVIEWED_UNIT_TOPICS = {
    ("she-2020-hs-en-selective-compulsory-1", "u2"): {
        "conserve": ("自然与环境", frozenset({"concern", "concerned", "convert"})),
    },
}
# The newer, cross-book topic groups require word-level review as well as a
# matching chapter theme. A shared heading alone is not enough evidence.
REVIEWED_TOPIC_PAIRS = {
    "情绪与心理": frozenset({
        ("impression", "expression"), ("impression", "depression"),
        ("press", "pressure"), ("frightful", "frightened"),
        ("despair", "distress"), ("despair", "depress"), ("despair", "disgust"),
    }),
    "沟通与处理分歧": frozenset({("complaint", "complain")}),
}


@lru_cache(maxsize=600)
def themes(title):
    text = normalize(title).replace("’", "'")
    return frozenset(label for label, rule in PATTERNS.items() if rule.search(text))


def unit_metadata(books, key):
    book = books.get(key[0])
    if not book or book["stage"] != "senior":
        return None
    return next(((book, u) for u in book["units"] if u["id"] == key[1]), None)


def format_source(metadata, theme):
    book, unit = metadata
    # The label shown to learners is enough to trace the exercise back to its official book.
    return f"{book.get('name') or book['id']} · {unit['name']} · {theme}近音对比"


def thematic_matches(key, title, target, foil):
    found = frozenset(topic for topic in themes(title) if topic not in REVIEWED_TOPIC_PAIRS
                      or (target, foil) in REVIEWED_TOPIC_PAIRS[topic]
                      or (foil, target) in REVIEWED_TOPIC_PAIRS[topic])
    reviewed = REVIEWED_UNIT_TOPICS.get(key, {}).get(target)
    if reviewed and foil in reviewed[1]:
        return found | {reviewed[0]}
    return found


class TopicFoilBank:
    def __init__(self, editions, books, phonetic):
        self.by_sound = defaultdict(dict)
        self.metadata = {}
        self.topics = {}
        for key, edition in sorted(editions.items()):
            unit = unit_metadata(books, key)
            if not unit:
                continue
            topics = themes(unit[1]["name"])
            if not topics and key not in REVIEWED_UNIT_TOPICS:
                continue
            self.metadata[key], self.topics[key] = unit, topics
            for word in edition["words"]:
                head = normalize(word["headword"])
                phone = phonetic.get(head)
                if phone and gloss_parts(word["gloss_zh"]):
                    for theme in topics:
                        for side, sound in ((0, phone[0]), (-1, phone[-1])):
                            pool = self.by_sound[theme, side, sound, len(phone)]
                            first = pool.setdefault(head, [])
                            if not first or first[-1][0] != key:
                                first.append((key, theme, word))

    def candidates(self, key, target, phonetic, local_heads):
        result = {}
        target_head = normalize(target["headword"])
        phones = phonetic[target_head]
        if key not in self.metadata:
            return result
        title = self.metadata[key][1]["name"]
        topics = set(self.topics[key])
        if reviewed := REVIEWED_UNIT_TOPICS.get(key, {}).get(target_head):
            topics.add(reviewed[0])
        for theme in sorted(topics):
            for side, token in ((0, phones[0]), (-1, phones[-1])):
                for width in range(len(phones) - 1, len(phones) + 2):
                    for head, origins in self.by_sound.get((theme, side, token, width), {}).items():
                        if head in local_heads or head in result or (
                            theme not in thematic_matches(key, title, target_head, head)
                        ):
                            continue
                        if available := next((p for p in origins if p[0] != key), None):
                            result[head] = available
        return result

    def evidence(self, candidate):
        key, topic, word = candidate
        head = normalize(word["headword"])
        return dict(book=key[0], unit=key[1], topic=topic, word=anchor(word),
                    support=dict(headword=head, gloss_zh=gloss_parts(word["gloss_zh"])[0], role="contrast",
                                 source=format_source(self.metadata[key], topic)))


def verify_topic_foils(rows, key, anchor_word, local_edition, books, editions):
    target = unit_metadata(books, key)
    local_words = {normalize(w["headword"]) for w in local_edition["words"]}
    require(target and 1 <= len(rows) <= 4, "主题近音扩展须对应正式高中教材")
    used = set()
    anchors = []
    for row in rows:
        source_key = row["book"], row["unit"]
        word, theme = row["word"], row["topic"]
        head = normalize(word["headword"])
        source = unit_metadata(books, source_key)
        require(source and source_key != key and head not in local_words and head not in used
                and theme in thematic_matches(key, target[1]["name"], normalize(anchor_word["headword"]), head)
                & themes(source[1]["name"]),
                "近音辅助词须来自同学段、同题材的其他正式教材单元")
        used.add(head)
        assert_anchors(editions[source_key], [word])
        gloss = gloss_parts(word["gloss_zh"])
        require(gloss and row["support"] == dict(headword=head, gloss_zh=gloss[0], role="contrast",
                                                 source=format_source(source, theme)),
                "近音辅助词的教材出处或所用义项不符")
        anchors.append(word)
    return anchors
