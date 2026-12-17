"""The 24 game rules and the reviewed content that drives them."""

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit

from . import store as s
from .audio_assets import lookup as audio_entry
from .image_assets import image_digest

DIFFICULTIES = ("easy", "normal", "hard")
SPECIALTIES = ("contrast", "derivation")
POINTS = {"N0": 0, "R0": 0, "P1": 1, "P2": 2}
STATIC = Path(__file__).resolve().parent / "static"


@dataclass(frozen=True)
class Game:
    title: str
    rule: str
    ability: str | None = None
    media: tuple[str, ...] = ()


GAMES = {
    "H01": Game("狐獴声呐救援", "stations", "F", ("first", "second")),
    "H02": Game("水獭盲听派件", "choice", media=("prompt",)),
    "H03": Game("啄木鸟节拍林", "choice", media=("prompt",)),
    "H04": Game("海豚切声浪", "interval", media=("prompt",)),
    "H05": Game("河狸听令工地", "fields", media=("prompt",)),
    "S01": Game("鹦鹉回声镜", "echo", media=("sample",)),
    "S02": Game("浣熊口令柜", "speech_word"),
    "S03": Game("企鹅路线电台", "speech_slots", media=("prompt",)),
    "S04": Game("松鼠禁词谜箱", "speech_features"),
    "R01": Game("仓鼠消消乐", "board", "M"),
    "R02": Game("兔子空篮记", "open_text", "M"),
    "R03": Game("熊猫反转消", "board"),
    "R04": Game("变色龙词形追踪", "fields"),
    "R05": Game("猫头鹰夜巡案", "fields", "U"),
    "R06": Game("狐狸辨词法庭", "fields", "contrast"),
    "R07": Game("雪豹改写寻踪", "choice", "U"),
    "R08": Game("蜜蜂词族蜂巢", "fields", "derivation"),
    "R09": Game("蚂蚁词义地宫", "order"),
    "W01": Game("鼹鼠字母矿道", "spelling", "F"),
    "W02": Game("蝙蝠密报台", "spelling", media=("prompt",)),
    "W03": Game("蜘蛛搭配织网", "collocation", "U"),
    "W04": Game("螃蟹词块码头", "slots", "U"),
    "W05": Game("信鸽任务投递", "open_text"),
    "W06": Game("章鱼改稿工坊", "open_fields"),
}

# Public choice sets and required components of an atomic submission.
FIELDS = {
    "H05": ("object", "reference", "relation"),
    "R04": ("position", "lemma"),
    "R05": ("meaning", "evidence"),
    "R06": ("first", "second"),
    "R08": ("affix", "meaning"),
}

OPEN_FIELDS = {"W06": ("first", "second")}


def normalize(value, *, chinese=False):
    value = " ".join(unicodedata.normalize("NFKC", value).casefold().replace("’", "'").split())
    return value.rstrip("。！？；：，.!?;:,").rstrip() if chinese else value


def words(value):
    return re.findall(r"[^\W_]+(?:'[^\W_]+)?", normalize(value))


def media_url(value):
    if not isinstance(value, str):
        return False
    if value.startswith("/deci/static/"):
        if any(part in (".", "..") for part in value.split("/")) or any(c in value for c in "\\%?#"):
            return False
        if value.lower().endswith(".wav"):
            return audio_entry(value) is not None
        if image_digest(value):
            return True
        path = (STATIC / value.removeprefix("/deci/static/")).resolve()
        return path.is_relative_to(STATIC) and path.is_file()
    try:
        url = urlsplit(value)
    except ValueError:
        return False
    return url.scheme == "https" and bool(url.hostname) and not url.username and not url.password


def text_list(values):
    return isinstance(values, list) and bool(values) and all(isinstance(v, str) and normalize(v) for v in values)


def unique(values):
    return len(values) == len(set(values))


def choice_ids(options):
    return {option["id"] for option in options}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def options(value):
    require(isinstance(value, list) and len(value) >= 1, "候选项不能为空")
    for option in value:
        require(
            isinstance(option, dict) and set(option) <= {"id", "label", "image_url"},
            "候选项仅支持 id、label、image_url",
        )
        require(isinstance(option.get("id"), str) and option["id"].strip(), "候选 ID 无效")
        require(isinstance(option.get("label"), str) and option["label"].strip(), "候选文本无效")
        if "image_url" in option:
            require(media_url(option["image_url"]), "候选图像地址无效")
    ids = choice_ids(value)
    require(len(ids) == len(value), "候选 ID 重复")
    return ids


def valid_interval(bounds, duration):
    return (
        isinstance(bounds, list)
        and len(bounds) == 2
        and all(type(x) is int for x in bounds)
        and 0 <= bounds[0] < bounds[1] <= duration
    )


def interval_correct(bounds, target, neighbors):
    lo, hi = bounds
    a, b = target
    overlap = max(0, min(hi, b) - max(lo, a))
    union = max(hi, b) - min(lo, a)
    return 10 * overlap >= 7 * union and not any(lo <= n[0] and n[1] <= hi for n in neighbors)


def allowed_choice(value, choices):
    s.check(value in choice_ids(choices))
    return value


def validate_form(form):
    """Reject incomplete media, ambiguous IDs, and unreviewed answer structures."""
    game = form["game"]
    spec = GAMES[game]
    face, key = form["face"], form["answer"]
    rule = spec.rule
    fields = {"prompt"}
    if spec.media:
        fields.add("media")
    if rule == "choice":
        fields.add("choices")
        if game == "R07":
            fields |= {"clue", "segments"}
    elif rule in ("fields", "open_fields"):
        fields.add("fields")
        if game in ("H05", "R04", "R05"):
            fields.add("context")
    elif rule == "order":
        fields.add("choices")
    elif rule == "slots":
        fields.add("scenes")
    elif rule == "stations":
        fields.add("stations")
    elif rule == "interval":
        fields |= {"duration_ms", "segments"}
    elif rule == "board":
        fields |= {"cards", "dimension"}
    elif rule == "collocation":
        fields |= {"choices", "cold"}
    elif rule == "spelling":
        fields.add("mask")
    elif rule == "speech_features":
        fields |= {"image_url", "forbidden", "choices"}
    elif rule == "speech_word":
        fields.add("image_url")
    elif rule == "speech_slots":
        fields.add("image_url")
    require(isinstance(face, dict) and face.keys() <= fields, "题面包含未公开字段")
    require(isinstance(face.get("prompt"), str) and face["prompt"].strip(), "缺少题干")
    require(isinstance(key, dict), "缺少判分规则")
    require(isinstance(form["feedback"], str) and form["feedback"].strip(), "缺少讲解")
    media = face.get("media", {})
    require(
        isinstance(media, dict) and set(media) == set(spec.media) and all(map(media_url, media.values())),
        "音频素材不完整",
    )
    if rule == "choice":
        ids = options(face["choices"])
        require(len(ids) >= 2 and text_list(key["choices"]) and set(key["choices"]) < ids, "选择题答案无效")
        if game == "H02":
            require(len(ids) == 3 and all(c.get("image_url") for c in face["choices"]), "盲听派件须有三张图")
        if game == "R07":
            require(
                isinstance(face["clue"], str) and face["clue"].strip() and len(ids) == 3,
                "改写寻踪须有线索和三个片段候选",
            )
            segments = face["segments"]
            require(
                all(
                    set(seg) <= {"text", "choice_id"} and isinstance(seg["text"], str) and seg["text"]
                    for seg in segments
                ),
                "短文片段无效",
            )
            linked = [seg["choice_id"] for seg in segments if "choice_id" in seg]
            require(set(linked) == ids and unique(linked), "候选项须对应短文中唯一的可选片段")
    elif rule == "fields":
        names = FIELDS[game] + (("form",) if game == "R04" and form["difficulty"] == "hard" else ())
        require(isinstance(face["fields"], dict) and set(face["fields"]) == set(names), "组合题字段不符")
        domains = {name: options(face["fields"][name]) for name in names}
        require(
            key["combinations"]
            and all(
                set(combo) == set(names) and all(value in domains[name] for name, value in combo.items())
                for combo in key["combinations"]
            ),
            "组合题答案无效",
        )
    elif rule == "order":
        ids = options(face["choices"])
        require(
            len(ids) == 3 and key["orders"] and all(len(order) == 3 and set(order) == ids for order in key["orders"]),
            "词义路径须有三层",
        )
    elif rule == "slots":
        scenes = face["scenes"]
        require(len(scenes) == (2 if form["difficulty"] == "hard" else 1), "句型场景数不符")
        require(len(key["scenes"]) == len(scenes), "缺少句型答案")
        for scene, answers in zip(scenes, key["scenes"]):
            require(
                set(scene) == {"prompt", "slots", "choices"}
                and text_list(scene["slots"])
                and unique(scene["slots"])
                and isinstance(scene["prompt"], str),
                "句型货槽无效",
            )
            ids = options(scene["choices"])
            require(len(ids) > len(scene["slots"]), "句型须有结构干扰项")
            require(
                answers
                and all(
                    set(a) == set(scene["slots"]) and len(set(a.values())) == len(a) and set(a.values()) <= ids
                    for a in answers
                ),
                "货槽答案无效",
            )
    elif rule == "stations":
        require(len(face["stations"]) == len(key["stations"]) == 2, "救援须有两站")
        require(media["first"] != media["second"], "两站录音不能相同")
        for station, correct in zip(face["stations"], key["stations"]):
            require(len(options(station)) >= 2 and correct in choice_ids(station), "救援答案无效")
        labels = [
            next(c["label"] for c in station if c["id"] == correct)
            for station, correct in zip(face["stations"], key["stations"])
        ]
        require(normalize(labels[0]) == normalize(labels[1]), "两站须辨认同一个目标词")
    elif rule == "interval":
        duration = face["duration_ms"]
        segments = face["segments"]
        require(type(duration) is int and duration > 0 and valid_interval(key["target"], duration), "目标区间无效")
        require(
            len(segments) == 3
            and unique([c["id"] for c in segments])
            and all(
                set(c) == {"id", "bounds"}
                and isinstance(c["id"], str)
                and c["id"]
                and valid_interval(c["bounds"], duration)
                for c in segments
            ),
            "须提供三个有效候选区间",
        )
        require(all(valid_interval(n, duration) for n in key["neighbors"]), "邻词区间无效")
        require(
            [c["id"] for c in segments if interval_correct(c["bounds"], key["target"], key["neighbors"])]
            == [key["segment"]],
            "候选片段须唯一通过区间校验",
        )
    elif rule == "board":
        ids = options(face["cards"])
        pair = key["pair"]
        require(len(pair) == len(set(pair)) == 2 and set(pair) <= ids, "配对必须连接两张不同卡")
        require(unique([normalize(c["label"]) for c in face["cards"]]), "盘面词卡不可同义重复")
        if game == "R01":
            require(len(ids) == 2, "英汉消除每道题只提供一对词卡")
    elif rule in ("open_text", "spelling", "speech_word"):
        require(text_list(key["accepted"]), "缺少已审校的答案")
        if rule == "open_text":
            require(not key.get("wrong") or text_list(key["wrong"]), "明确错误的表达须为列表")
            cn = game == "R02"
            require(
                not (
                    {normalize(v, chinese=cn) for v in key["accepted"]}
                    & {normalize(v, chinese=cn) for v in key.get("wrong", [])}
                ),
                "答案与错例冲突",
            )
            if game == "W05":
                for frame in key.get("frames", []):
                    require(isinstance(frame, list) and len(frame) >= 3, "写句语义框架缺少槽位")
                    names = []
                    for slot in frame:
                        require(
                            set(slot) == {"id", "variants"}
                            and isinstance(slot["id"], str)
                            and slot["id"]
                            and text_list(slot["variants"])
                            and all(words(v) for v in slot["variants"]),
                            "写句语义槽无效",
                        )
                        names.append(slot["id"])
                    require(
                        unique(names) and {"target", "structure", "event"} <= set(names),
                        "写句语义框架须包含目标词、结构和事件",
                    )
        if rule == "spelling" and "mask" in face:
            mask = face["mask"]
            require(
                isinstance(mask, str)
                and "_" in mask
                and all(fits_mask(normalize(value), mask) for value in key["accepted"]),
                "拼写空位和答案不匹配",
            )
    elif rule == "open_fields":
        names = OPEN_FIELDS[game]
        require(
            set(face["fields"]) == set(names) == set(key["accepted"])
            and all(isinstance(value, str) and value.strip() for value in face["fields"].values())
            and all(text_list(key["accepted"][n]) for n in names),
            "改稿须有两处已审校答案",
        )
        require(set(key.get("wrong", {})) <= set(names), "无效的改稿字段")
        for name, values in key.get("wrong", {}).items():
            require(
                text_list(values)
                and not ({normalize(v) for v in values} & {normalize(v) for v in key["accepted"][name]}),
                "改稿答案与错例冲突",
            )
    elif rule == "collocation":
        require(type(face.get("cold", False)) is bool, "cold 须为布尔值")
        if face.get("cold"):
            require("choices" not in face and text_list(key["accepted"]), "冷题不得展示任何候选")
        else:
            ids = options(face["choices"])
            require(len(ids) >= 2 and key["choice"] in ids and text_list(key["accepted"]), "缺少搭配判分材料")
    elif rule == "speech_slots":
        require(
            set(key["slots"]) == {"destination", "reference", "relation"}
            and all(text_list(v) for v in key["slots"].values()),
            "指路必须审校三个语义槽",
        )
    elif rule == "speech_features":
        require(
            text_list(face["forbidden"])
            and text_list(key["forbidden_forms"])
            and len(options(face["choices"])) == 3
            and text_list(key["features"])
            and isinstance(key["distinguishing"], list)
            and bool(key["distinguishing"])
            and len(set(key["features"])) >= 2
            and set(key["distinguishing"]) <= set(key["features"]),
            "谜箱缺少禁词或排他线索",
        )
    elif rule == "echo":
        require(not key, "回声镜不设置发音答案")
    if rule in ("speech_word", "speech_slots", "speech_features"):
        require(media_url(face["image_url"]), "需提供已核对的图像或地图")
    if game == "W02" or (game == "W01" and form["difficulty"] == "hard"):
        require("mask" not in face, "独立整词题不得显示答案字母")
    elif game == "W01":
        require("mask" in face, "简单或普通拼写须提供词形空位")
        if form["difficulty"] == "normal":
            require(
                sum(c.isalpha() for c in face["mask"]) == 1
                and next(c for c in face["mask"] if c.isalpha() or c == "_") != "_",
                "普通拼写仅能提供首字母",
            )


def fits_mask(value, mask):
    return len(value) == len(mask) and all(
        (char.isalpha() if hint == "_" else char == hint.casefold()) for char, hint in zip(value, mask)
    )


def spelling(text, face, accepted):
    value = normalize(text)
    s.check(any(c.isalpha() for c in value))
    if mask := face.get("mask"):
        s.check(bool(value))
        if not fits_mask(value, mask):
            if len(value) == mask.count("_") and value.isalpha():
                chars = iter(value)
                value = "".join(next(chars) if c == "_" else c for c in mask).casefold()
            else:
                # A complete input can be wrong, but an incomplete grid is not a submission.
                s.check(len(value) == len(mask) and all(c.isalpha() for c, m in zip(value, mask) if m == "_"))
    return value in {normalize(v) for v in accepted}


def open_text(value, good, wrong=(), *, chinese=False):
    value = normalize(value, chinese=chinese)
    s.check(words(value))
    if any(value == normalize(v, chinese=chinese) for v in good):
        return "correct"
    if any(value == normalize(v, chinese=chinese) for v in wrong):
        return "incorrect"
    return "pending_review"


def frame_match(text, frame):
    """A complete sequence of audited slots can be accepted without a single model sentence."""
    tokens = words(text)
    positions = {0}
    for slot in frame:
        variants = [words(v) for v in slot["variants"]]
        positions = {i + len(v) for i in positions for v in variants if tokens[i : i + len(v)] == v}
        if not positions:
            return False
    return len(tokens) in positions


def grade(form, answer):
    game, face, key = form["game"], form["face"], form["answer"]
    rule = GAMES[game].rule
    if rule == "choice":
        result = allowed_choice(answer.get("choice_id"), face["choices"]) in key["choices"]
    elif rule == "fields":
        values = answer.get("fields", {})
        s.check(set(values) == set(face["fields"]))
        for name, choices in face["fields"].items():
            allowed_choice(values[name], choices)
        result = values in key["combinations"]
    elif rule == "order":
        selection = answer.get("ids", [])
        s.check(len(selection) == 3 and set(selection) == choice_ids(face["choices"]))
        result = selection in key["orders"]
    elif rule == "slots":
        values = answer.get("scenes", [])
        s.check(len(values) == len(face["scenes"]))
        for scene, selection in zip(face["scenes"], values):
            s.check(set(selection) == set(scene["slots"]) and len(set(selection.values())) == len(selection))
            for option in selection.values():
                allowed_choice(option, scene["choices"])
        result = all(selection in correct for selection, correct in zip(values, key["scenes"]))
    elif rule == "interval":
        if "choice_id" in answer:
            s.check("bounds" not in answer and answer["choice_id"] in {x["id"] for x in face["segments"]})
            result = answer["choice_id"] == key["segment"]
        else:
            bounds = answer.get("bounds")
            s.check(valid_interval(bounds, face["duration_ms"]))
            result = interval_correct(bounds, key["target"], key["neighbors"])
    elif rule in ("spelling", "collocation"):
        s.check(normalize(answer["text"]))
        result = (
            spelling(answer["text"], face, key["accepted"])
            if rule == "spelling"
            else normalize(answer["text"], chinese=True) in {normalize(x, chinese=True) for x in key["accepted"]}
        )
    elif rule == "open_text":
        value = answer["text"]
        verdict = open_text(value, key["accepted"], key.get("wrong", []), chinese=game == "R02")
        if game == "W05" and verdict == "pending_review" and any(frame_match(value, f) for f in key.get("frames", [])):
            return "correct"
        return verdict
    elif rule == "open_fields":
        fields = answer.get("fields", {})
        s.check(set(fields) == set(OPEN_FIELDS[game]))
        results = [
            open_text(value, key["accepted"][name], key.get("wrong", {}).get(name, []))
            for name, value in fields.items()
        ]
        if "incorrect" in results:
            return "incorrect"
        if "pending_review" in results:
            return "pending_review"
        result = all(value == "correct" for value in results)
    else:
        raise ValueError(f"Unsupported automatic rule: {rule}")
    return "correct" if result else "incorrect"


def grade_speech(form, recognition):
    """Use only calibrated, server-verified recognition; never trust a client transcript."""
    if not isinstance(recognition, dict) or recognition.get("reliable") is not True:
        return "unjudged"
    game, key = form["game"], form["answer"]
    transcript = recognition.get("transcript")
    if not isinstance(transcript, str) or not words(transcript):
        return "unjudged"
    if game == "S02":
        tokens = words(transcript)
        if tokens[0] in ("a", "an", "the"):
            tokens = tokens[1:]
        matched = any(tokens == words(v) for v in key["accepted"])
    elif game == "S03":
        slots = recognition.get("slots", {})
        if (
            not isinstance(slots, dict)
            or set(slots) != set(key["slots"])
            or not all(isinstance(x, str) and words(x) for x in slots.values())
        ):
            return "unjudged"
        matched = all(words(slots[n]) in [words(v) for v in accepted] for n, accepted in key["slots"].items())
    else:
        tokens = words(transcript)
        forbidden = [words(v) for v in form["face"]["forbidden"] + key["forbidden_forms"]]
        if any(tokens[i : i + len(phrase)] == phrase for phrase in forbidden if phrase for i in range(len(tokens))):
            return "incorrect"
        features = recognition.get("features")
        if not isinstance(features, list) or not all(isinstance(x, str) for x in features):
            return "unjudged"
        hits = set(features) & set(key["features"])
        matched = len(hits) >= 2 and bool(hits & set(key["distinguishing"]))
    return "correct" if matched else "incorrect"


def advance(old, correct, form, at, today):
    state = dict(old, last_at=at, last_form=form["id"])
    variant = [form["game"], form["variant_key"]]
    state.setdefault("by_game", {})[form["game"]] = form["id"]
    if not correct:
        state.update(level="R0", error_at=at, error_form=form["id"], first_date=None, first_form=None, due=None)
    elif old.get("level", "N0") in ("N0", "R0"):
        state.update(
            level="P1",
            first_date=today,
            first_form=form["id"],
            first_variant=variant,
            due=(date.fromisoformat(today) + timedelta(days=1)).isoformat(),
        )
    elif old["due"] <= today and (
        old["level"] == "P2" or (form["id"] != old["first_form"] and variant != old.get("first_variant"))
    ):
        state.update(level="P2", due=(date.fromisoformat(today) + timedelta(days=7)).isoformat())
    return state


def independent_form(form):
    return bool(GAMES[form["game"]].ability) and (form["game"] != "W03" or form["face"].get("cold") is True)
