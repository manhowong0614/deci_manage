"""Finish the few writing slots whose official expressions are safe to assess verbatim."""

from collections import Counter, defaultdict
from pathlib import Path
import wave

import click
from flask.cli import with_appcontext
from sqlalchemy.exc import OperationalError

from ext import db
from . import store as s
from .audio_level_depth import ASSETS, TIER_INFO, disable_map, form_for as dictation, merge, waveform
from .challenge_bank import normalize, require
from .challenge_extensions import has_term, sense_matches
from .challenge_release import selected_level_inventory
from .challenge_textbooks import gloss_parts, make_form
from .h04_audio import key_for, read_json, write_json
from .lexical_level_depth import DATA, LEXEME, publish_packages
from .reviewed_form_depth import rows
from .seven_games import anchor, catalogue, editions_for

VERSION = "textbook-reviewed-writing-1"


def review_rows():
    result = []
    seen = set()
    for book, unit, kind, head, task, answers in rows(DATA / "level-writing-finish.tsv", 6):
        require(kind in ("spelling", "collocation", "writing") and LEXEME.fullmatch(head), "书写尾批缺少正式词形")
        identity = book, unit, kind
        require(identity not in seen, "同单元的书写尾批类型重复")
        seen.add(identity)
        accepted = [s.strip() for s in answers.split("|")]
        require(all(has_term(s, head) for s in accepted) and len({normalize(s) for s in accepted}) == len(accepted),
                f"{head} 的审校答案必须包含该教材表达")
        if kind == "spelling":
            require(accepted == [head] and 2 <= len(head.split()) <= 4, "录音只能使用已确认的固定教材短语")
        if kind == "writing":
            require(all(s.endswith((".", "!", "?")) and len(s.split()) >= 6 for s in accepted), "写句须提供完整句")
        result.append(dict(book=book, unit=unit, kind=kind, head=head, task=task, accepted=accepted))
    return result


def material_plan(eds, excluded):
    jobs, planned = {}, []
    for case in review_rows():
        book, unit, head = case["book"], case["unit"], case["head"]
        edition = eds[book, unit]
        words = [w for w in edition["words"] if normalize(w["headword"]) == head]
        require(len(words) == 1, f"{head} 并非此单元唯一的正式教材词")
        word = words[0]
        level, _ = TIER_INFO[word["word_tier"]]
        coverage = selected_level_inventory(edition, excluded.get(s.digest([book, unit]), ()))
        kind = case["kind"]
        games = {"spelling": ("W01", "W02"), "collocation": ("W03",), "writing": ("W05",)}[kind]
        missing = [g for g in games if not coverage[g][level]]
        if not missing:
            continue
        if kind == "spelling":
            require(level == "high" and sense_matches(gloss_parts(word["gloss_zh"]), "|".join(gloss_parts(case["task"]))),
                    f"{head} 的词形题与正式教材义项不符")
            if "W02" in missing:
                jobs[key_for(word["headword"])] = word["headword"]
        planned.append(dict(case, word=anchor(word), games=missing))
    return dict(format=VERSION, rows=planned, jobs=[dict(id=k, text=v) for k, v in sorted(jobs.items())])


def form_for(case, word, game, clips):
    _, difficulty = TIER_INFO[word["word_tier"]]
    if game == "W01":
        face = dict(prompt=f"根据教材义项「{case['task']}」，写出完整的英语短语。不提供字母提示。")
        answer = dict(accepted=case["accepted"])
    elif game == "W02":
        return dictation(game, word, lambda spoken: waveform(clips, spoken))
    elif game == "W03":
        face = dict(prompt=case["task"], cold=True)
        answer = dict(accepted=case["accepted"])
    else:
        face = dict(prompt=f"用本课表达「{word['headword']}」完整写一句英语。保持下面给出的人物、时间和意图。\n{case['task']}")
        answer = dict(accepted=case["accepted"])
    variant = VERSION + "-" + s.digest([face, answer])[:16]
    return make_form(word["id"], game, difficulty, variant, face, answer,
                     "参考答案（审校编写）：\n" + "\n".join(case["accepted"]))


@click.command("deci-writing-finish-plan")
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def writing_finish_plan(output):
    try:
        _, keys = catalogue()
        eds, excluded = editions_for(keys), disable_map()
        db.session.remove()
        plan = material_plan(eds, excluded)
        write_json(output, plan)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"书写尾批 {dict(Counter(g for row in plan['rows'] for g in row['games']))}")


@click.command("deci-writing-finish-release")
@click.argument("plan", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("clips", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.argument("report", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--publish", is_flag=True)
@with_appcontext
def writing_finish_release(plan, clips, report, publish):
    try:
        books, keys = catalogue()
        editions, excluded = editions_for(keys), disable_map()
        db.session.remove()
        data = read_json(plan)
        require(data == material_plan(editions, excluded), "教材或在库档位已变化，须重新生成审核清单")
        ASSETS.mkdir(parents=True, exist_ok=True)
        proposed = defaultdict(list)
        for case in data["rows"]:
            key = case["book"], case["unit"]
            anchor_ = case["word"]
            word = next(w for w in editions[key]["words"] if w["id"] == anchor_["id"])
            state = dict(word, forms=list(word["forms"]))
            for game in case["games"]:
                f = form_for(case, state, game, clips)
                proposed[key].append((anchor_, f, TIER_INFO[word["word_tier"]][0]))
                state["forms"].append(f)
        grouped, preview, counts = defaultdict(list), [], Counter()
        for (book, unit), draft in sorted(proposed.items()):
            if merge(editions[book, unit], [(w["id"], f) for w, f, _ in draft],
                     set(excluded.get(s.digest([book, unit]), ())), VERSION):
                grouped[book].append((unit, draft))
                preview.append(dict(book_id=book, unit_id=unit, rows=[
                    dict(game=f["game"], level=level, word=w, form=f) for w, f, level in draft]))
                counts.update(f["game"] for _, f, _ in draft)
        write_json(report, dict(format=VERSION, units=preview))
        if publish:
            publish_packages(books, grouped, VERSION)
    except OperationalError as exc:
        db.session.invalidate()
        raise click.ClickException("MySQL 书写尾批提交未完成，请先复核覆盖再重跑。") from exc
    except (KeyError, TypeError, ValueError, OSError, wave.Error) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '通过预检'} {sum(counts.values())} 个档位 {dict(counts)}")
