"""Training forms anchored to textbook phrases and attested bilingual examples."""

import re

from . import store as s
from .challenge_bank import normalize

WORD = re.compile(r"[a-z]+(?:['-][a-z]+)*")
CHINESE = re.compile(r"[\u3400-\u9fff]")
DISTRACTORS = ("volcano", "teaspoon", "telescope", "postcard", "penguin", "umbrella")


def option(id, label):
    return dict(id=id, label=label)


def rotate(values, key):
    offset = int(s.digest(key)[0], 16) % len(values)
    return values[offset:] + values[:offset]


def text_record(en, zh, low, high):
    if not isinstance(en, str) or not isinstance(zh, str):
        return
    en, zh = (" ".join(value.strip().split()) for value in (en, zh))
    if not low <= len(WORD.findall(en.casefold())) <= high or len(en) > 170 or len(zh) > 160:
        return
    if not CHINESE.search(zh) or re.search(r"[<>\[\]{}\ufffd]", en + zh):
        return
    return en, zh


def collocations(row, glosses, referenced_phrases, make_form, *, include_entry=True):
    """Use a formal multiword entry or a dictionary phrase with the same target sense."""
    head = normalize(row["headword"])
    candidates = [(head, glosses[0])] if include_entry and len(head.split()) >= 2 else []
    candidates.extend(
        (en, zh)
        for en, zh in referenced_phrases
        if isinstance(zh, str) and any(len(g) >= 2 and g in normalize(zh, chinese=True) for g in glosses)
    )
    for phrase, zh in candidates:
        checked = text_record(phrase, zh, 2, 6)
        if not checked:
            continue
        phrase, zh = checked
        english = normalize(phrase)
        if not re.fullmatch(r"[a-z]+(?:[ '-][a-z]+)*", english):
            continue
        tokens = english.split()
        if len(tokens) < 2:
            continue
        if english == head:
            index = max(range(len(tokens)), key=lambda i: len(tokens[i]))
        elif head in tokens and tokens.count(head) == 1:
            index = tokens.index(head)
        else:
            continue
        part = tokens[index]
        if len(part) < 2:
            continue
        foil = [x for x in DISTRACTORS if x not in tokens]
        variant = "attested-" + s.digest([english, zh])[:18]
        blank = " ".join(tokens[:index] + ["____"] + tokens[index + 1 :])
        feedback = f"来源搭配：{phrase} · {zh}"
        for level, clue, distractor_count in (
            ("easy", f"{blank} · 缺词首字母为 {part[0]}", 1),
            ("normal", blank, 2),
            ("hard", blank, 3),
        ):
            choices = [option("target", part)] + [
                option(f"d{i}", word) for i, word in enumerate(foil[:distractor_count])
            ]
            yield make_form(
                row["entry_id"],
                "W03",
                level,
                variant,
                dict(
                    prompt=f"根据「{zh}」补全搭配，再独立写出完整短语。\n{clue}",
                    choices=rotate(choices, [row["entry_id"], level]),
                ),
                dict(choice="target", accepted=[english]),
                feedback,
            )
            frame = f"\n{clue}" if level != "hard" else f"\n共 {len(tokens)} 个单词。"
            yield make_form(
                row["entry_id"],
                "W03",
                level,
                variant + "-cold",
                dict(prompt=f"根据「{zh}」写出完整的教材搭配。{frame}", cold=True),
                dict(accepted=[english]),
                feedback,
            )
        break


def writing(row, audited, make_form):
    """An attested model sentence is accepted; other responses still go through review."""
    if not audited:
        return
    en, zh = audited[0]
    prefix = " ".join(en.split()[:2])
    variant = "attested-" + s.digest([normalize(en), normalize(zh, chinese=True)])[:18]
    for difficulty, help_text in (
        ("easy", f"使用教材词「{row['headword']}」写完整的英文句。参考开头：{prefix} …"),
        ("normal", f"写一个英语句子表达这个意思，使用教材词「{row['headword']}」。"),
        ("hard", "不看英文框架，写出能完整表达以下意思的英语句子。"),
    ):
        yield make_form(
            row["entry_id"],
            "W05",
            difficulty,
            variant,
            dict(prompt=f"{help_text}\n{zh}"),
            dict(accepted=[en]),
            f"参考例句：{en}\n{zh}",
        )


def sense_detection(row, senses, audited, make_form):
    """Use a bilingual context only when its translation resolves a single official sense."""
    if len(senses) < 2:
        return
    head = normalize(row["headword"])
    for en, zh in audited:
        matches = [sense for sense in senses if len(sense) >= 2 and sense in normalize(zh, chinese=True)]
        if len(matches) != 1:
            continue
        spans = list(re.finditer(r"(?<![\w'-])" + re.escape(head) + r"(?![\w'-])", en, re.I))
        if len(spans) != 1:
            continue
        match = spans[0]
        before, after = en[: match.start()].strip(" ,.?!"), en[match.end() :].strip(" ,.?!")
        distractors = [part for part in (before, after) if len(WORD.findall(part.casefold())) >= 2]
        if not distractors:
            continue
        distractor = max(distractors, key=len)
        immediate = max((before, after), key=len)
        correct = (
            (match.group() + " " + " ".join(after.split()[:3])).strip()
            if immediate == after
            else (" ".join(before.split()[-3:]) + " " + match.group()).strip()
        )
        if not correct or head not in normalize(correct) or normalize(distractor) == normalize(correct):
            continue
        variant = "attested-" + s.digest([normalize(en), matches[0]])[:18]
        alternate = [sense for sense in senses if sense != matches[0]]
        for difficulty, prompt, size in (
            ("easy", f"参考译文「{zh}」。判断「{row['headword']}」的义项，并找出含该词的片段。", 1),
            ("normal", f"判断「{row['headword']}」在例句中的教材义项，并找出相关片段。", 2),
            ("hard", f"独立判断「{row['headword']}」的语境义，再选出支持判断的片段。", 3),
        ):
            fields = dict(
                meaning=rotate(
                    [option("m", matches[0])] + [option(f"m{i}", sense) for i, sense in enumerate(alternate[:size])],
                    prompt,
                ),
                evidence=rotate([option("e", correct), option("d", distractor)], difficulty),
            )
            yield make_form(
                row["entry_id"],
                "R05",
                difficulty,
                variant,
                dict(prompt=prompt, context=en, fields=fields),
                dict(combinations=[dict(meaning="m", evidence="e")]),
                f"这句里的「{row['headword']}」表示「{matches[0]}」。参考译文：{zh}",
            )
        break


def derivations(row, glossary, related, make_form):
    """Only a documented adjective-to-adverb -ly spelling and meaning relation."""
    pos = str(row.get("pos") or "").lower().replace(".", "").strip()
    head = normalize(row["headword"])
    if pos != "adj" or not re.fullmatch(r"[a-z]{3,}", head) or head.endswith("ly"):
        return
    child = head[:-1] + "ily" if head.endswith("y") else head + "ly"
    for en, zh, child_pos in related:
        if not isinstance(en, str) or not isinstance(zh, str) or normalize(en) != child:
            continue
        if str(child_pos).lower().strip().strip(".") != "adv":
            continue
        if not any(len(token) >= 2 and token.strip("的") in zh for token in glossary):
            continue
        diff = f"{head} → {child}"
        variant = "adverb-ly-" + s.digest([child, zh])[:12]
        for level, prompt, size in (
            ("easy", f"{diff}。英文从形容词变成副词，找出对应词缀并选作用。", 1),
            ("normal", f"{diff}。判断词缀与词性变化。", 2),
            ("hard", f"{diff}。独立判断派生规则，并区分容易混淆的词缀功能。", 3),
        ):
            fields = {
                "affix": rotate(
                    [option("ly", "-ly")] + [option(v, "-" + v) for v in ("ness", "ful", "less")[:size]], prompt
                ),
                "meaning": rotate(
                    [option("adv", "构成副词，常修饰动作或程度")]
                    + [
                        option(str(i), v)
                        for i, v in enumerate(
                            ("构成名词，表示性质", "构成形容词，表示充满", "构成形容词，表示缺少")[:size]
                        )
                    ],
                    level,
                ),
            }
            yield make_form(
                row["entry_id"],
                "R08",
                level,
                variant,
                dict(prompt=prompt, fields=fields),
                dict(combinations=[dict(affix="ly", meaning="adv")]),
                f"{child}：{zh}",
            )
        break
