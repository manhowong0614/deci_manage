"""Install an editorially reviewed release for a specific official textbook unit."""

import json
from pathlib import Path
import click
from flask.cli import with_appcontext
from sqlalchemy import text
from ext import db
from . import store as s, textbooks
from .challenge_bank import ABILITY, CAPACITY, DIFFICULTIES, boss, norm

CATALOG = "challenge:catalog"


def verify(unit):
    words = unit["words"]

    def assert_field(value):
        require(bool(value), "题面或词条缺少必填内容")

    assert_field(unit["version"] and words)
    seen_words, seen_forms = set(), set()
    games = set()
    for w in words:
        wid = w["id"]
        assert_field(wid not in seen_words and wid and w["headword"] and w["gloss_zh"])
        seen_words.add(wid)
        variants = {}
        for f in w["forms"]:
            game, d, face = f["game"], f["difficulty"], f["face"]
            assert_field(f["id"] and f["id"] not in seen_forms and f["feedback"] and face["prompt"])
            seen_forms.add(f["id"])
            require(game in ABILITY and d in DIFFICULTIES, "游戏或难度无效")
            assert_field(f["variant_key"])
            if game in CAPACITY:
                opts = [f["match"], *f["distractors"]]
                assert_field(len(opts) > 1 and all(x["group"] and x["label"] for x in opts))
                assert_field(len(set(x["group"] for x in opts)) == len(opts))
            elif game in ("G03", "G05"):
                assert_field(
                    isinstance(f["answers"], list)
                    and f["answers"]
                    and all(isinstance(x, str) and norm(x, game == "G05") for x in f["answers"])
                )
                if game == "G03" and d != "hard":
                    mask = face["mask"]
                    target = f["answers"][0]
                    letters = sum(c.isalpha() for c in target)
                    count = max(1, letters // 2) if d == "easy" else max(1, letters - 1)
                    assert_field(
                        mask.count("_") == count
                        and len(mask) == len(target)
                        and all((a == "_" and b.isalpha()) or a == b for a, b in zip(mask, target))
                    )
                    if d == "normal" and letters > 1:
                        assert_field(next(a for a, b in zip(mask, target) if b.isalpha()) != "_")
            elif game == "G08":
                chunks = option_ids(face["chunks"])
                lo, hi = {"easy": (3, 5), "normal": (5, 8), "hard": (8, 12)}[d]
                assert_field(
                    lo <= len(chunks) <= hi
                    and f["orders"]
                    and all(len(seq) == len(chunks) and set(seq) == chunks for seq in f["orders"])
                )
            elif game == "G07":
                n = {"easy": 2, "normal": 3, "hard": 4}[d]
                m, e = option_ids(face["meanings"]), option_ids(face["evidence"])
                assert_field(
                    len(m) == len(e) == n
                    and len(f["solution"]) == 2
                    and f["solution"][0] in m
                    and f["solution"][1] in e
                )
            else:
                opts = option_ids(face["choices"])
                n = (
                    {"easy": 2, "normal": 3, "hard": 4}[d]
                    if game == "G06"
                    else 3
                    if game == "G04" and d == "easy"
                    else 4
                )
                assert_field(f["solution"] in opts and len(opts) == n)
                if game == "G06":
                    segments = face["segments"]
                    assert_field("".join(seg["text"] for seg in segments) == face["passage"])
                    marked = [seg["choice_id"] for seg in segments if "choice_id" in seg]
                    assert_field(len(marked) == len(opts) and set(marked) == opts)
                if game == "G04":
                    assert_field(face["audio_url"].startswith(("https://", "/deci/static/")))
            if f.get("available", True):
                variants.setdefault(ABILITY[game], set()).add(f["variant_key"])
                games.add(game)
        require(all(len(variants.get(a, ())) >= 2 for a in unit["abilities"]), "必练能力缺两套审校变体")
    require(set(ABILITY) <= games and boss(unit, {}, "2000-01-01"), "九款玩法或首领不满足发布门槛")


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def option_ids(options):
    require(all(x["id"] and x["label"] for x in options), "候选项缺少 ID 或文本")
    ids = {x["id"] for x in options}
    require(len(ids) == len(options), "候选 ID 重复")
    return ids


@click.command("deci-publish-unit")
@click.argument("manifest", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@with_appcontext
def publish_unit(manifest):
    """Publish a reviewed unit from JSON, verifying its complete official word list."""
    unit = json.loads(manifest.read_text())
    try:
        require(unit["reviewed"] is True, "须由内容负责人确认已审校")
        book, uid = unit["book_id"], unit["unit_id"]
        s.lock(CATALOG)
        meta = textbooks.book(book)
        require(meta and any(x["id"] == uid for x in meta["units"]), "教材或单元不存在")
        unit["abilities"] = list("MFU" if meta["stage"] == "senior" else "MF")
        n = next(x["word_count"] for x in meta["units"] if x["id"] == uid)
        entries = [w for i in range((n + 7) // 8) for w in textbooks.group_words(book, uid, i)]
        require(
            [(w["id"], w["headword"], w["gloss_zh"]) for w in unit["words"]]
            == [(w["entry_id"], w["en"], w["zh"]) for w in entries],
            "词表、排序或教材义项不一致",
        )
        verify(unit)
        for w in unit["words"]:
            if ref := w.get("source_word_id"):
                row = db.session.execute(
                    text("SELECT headword FROM deci_vocab_word WHERE word_id=:id"), {"id": ref}
                ).first()
                require(row and norm(row[0]) == norm(w["headword"]), "补充词库引用不匹配")
        old = s.get("unit_edition", [book, uid], owner=CATALOG)
        if old:
            require(old == unit or old["version"] != unit["version"], "题面修订需要新版本号")

            def identity(x):
                return x["abilities"], [(w["id"], w["gloss_zh"]) for w in x["words"]]

            require(identity(old) == identity(unit), "分母或义项变化需要新单元 ID")
            previous = {f["id"]: (w["id"], f["game"], f["variant_key"]) for w in old["words"] for f in w["forms"]}
            require(
                all(
                    previous.get(f["id"], (w["id"], f["game"], f["variant_key"]))
                    == (w["id"], f["game"], f["variant_key"])
                    for w in unit["words"]
                    for f in w["forms"]
                ),
                "题面 ID 已归属于其他词条或变体",
            )
        s.put("unit_edition", [book, uid], unit, owner=CATALOG)
        index = s.get("unit_index", book, {}, owner=CATALOG)
        index[uid] = dict(total=len(unit["words"]), abilities=unit["abilities"], version=unit["version"])
        s.put("unit_index", book, index, owner=CATALOG)
        db.session.commit()
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo("已发布教材单元 " + uid)


@click.command("deci-form-availability")
@click.argument("book")
@click.argument("unit")
@click.argument("form")
@click.argument("status", type=click.Choice(["enable", "disable"]))
@with_appcontext
def form_availability(book, unit, form, status):
    """Change availability for future rounds while preserving published learning denominators."""
    s.lock(CATALOG)
    key = [book, unit]
    edition = s.get("unit_edition", key, owner=CATALOG)
    if not edition or not any(f["id"] == form for w in edition["words"] for f in w["forms"]):
        raise click.ClickException("题面不存在")
    disabled = set(s.get("unit_disabled", key, [], owner=CATALOG))
    if status == "disable":
        disabled.add(form)
    else:
        disabled.discard(form)
    s.put("unit_disabled", key, sorted(disabled), owner=CATALOG)
    db.session.commit()
    click.echo("题面可用状态已更新")
