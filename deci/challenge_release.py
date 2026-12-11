"""Publish audited game sheets independently of learner data."""

from collections import defaultdict
import json
from pathlib import Path

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s, textbooks
from .challenge_bank import DIFFICULTIES, GAMES, SPECIALTIES, independent_form, normalize, require, validate_form
from .challenge_extensions import verify_support, word_senses
from .training_levels import TRAINING_LEVELS, WORD_TIERS, level_for, word_levels

CATALOG = "challenge:catalog"


def mastery_inventory(unit, disabled=(), *, history=None):
    """Reachable mastery with the released forms and optionally existing learner evidence."""
    disabled = set(disabled)
    history = history or {}
    words = unit["words"]
    abilities = unit["abilities"]
    specialty = unit.get("specialty_targets", {})
    targets = {ability: set(specialty.get(ability, ())) for ability in SPECIALTIES}
    viable = set()
    mastered = 0
    reserved = 0
    for word in words:
        states = history.get(word["id"], {})
        variants = defaultdict(set)
        alternatives = set()
        ready = {a for a, state in states.items() if state.get("level") == "P2"}
        has_reserved = False
        for form in word["forms"]:
            if form["id"] in disabled or not form.get("available", True):
                continue
            if form.get("mastery_only"):
                has_reserved = True
            elif independent_form(form):
                ability = GAMES[form["game"]].ability
                variant = (form["game"], form["variant_key"])
                variants[ability].add(variant)
                state = states.get(ability, {})
                if (state.get("level") == "P1" and form["id"] != state.get("first_form")
                        and list(variant) != state.get("first_variant")):
                    alternatives.add(ability)
        ready.update(a for a, items in variants.items() if len(items) >= 2)
        ready.update(alternatives)
        viable.update((word["id"], ability) for ability in ready)
        needed = set(abilities) | {a for a, items in targets.items() if word["id"] in items}
        mastered += needed <= ready
        reserved += has_reserved
    required = (4 * len(words) + 4) // 5
    gaps = {
        ability: max(0, (4 * len(items) + 4) // 5 - sum((wid, ability) in viable for wid in items))
        for ability, items in targets.items()
        if items
    }
    return dict(total=len(words), ready=mastered, required=required, missing=max(0, required - mastered),
                can_clear=bool(words) and mastered >= required and not any(gaps.values()),
                specialty_gaps=gaps, reserved=reserved, reserved_required=min(5, len(words)))


def selected_level_inventory(unit, disabled=()):
    """Count only forms reachable through the three levels in the public selector."""
    words = (unit or {}).get("words", [])
    inferred = word_levels(words) if any("word_tier" not in word for word in words) else {}
    disabled = set(disabled)
    levels = {game: dict.fromkeys(TRAINING_LEVELS, 0) for game in GAMES}
    for word in words:
        tier = word.get("word_tier", inferred.get(word["id"]))
        eligible = {
            (f["game"], level)
            for f in word["forms"]
            if f["id"] not in disabled and f.get("available", True) and not f.get("mastery_only")
            and (f["game"] == "W03" or not f["face"].get("cold"))
            and (level := level_for(tier, f["difficulty"]))
        }
        for game, level in eligible:
            levels[game][level] += 1
    return levels


def playable_inventory(unit, disabled=()):
    """Count distinct words with an enabled form, irrespective of any one learner's filters."""
    by_game = {game: dict.fromkeys(DIFFICULTIES, 0) for game in GAMES}
    disabled = set(disabled)
    for word in (unit or {}).get("words", []):
        usable = {
            (form["game"], form["difficulty"])
            for form in word["forms"]
            if form["id"] not in disabled and form.get("available", True) and not form.get("mastery_only", False)
        }
        for game, difficulty in usable:
            by_game[game][difficulty] += 1
    return by_game


def require_coverage(book, unit, edition, disabled=(), *, full=False):
    by_game = selected_level_inventory(edition, disabled)
    missing = (
        [f"{game}/{d}" for game, counts in by_game.items() for d in TRAINING_LEVELS if not counts[d]]
        if full
        else [game for game, counts in by_game.items() if not any(counts.values())]
    )
    require(not missing, f"{book}/{unit} 缺少题面：{'、'.join(missing)}")


def verify(unit):
    require(unit["reviewed"] is True, "须由内容负责人确认已审校")
    require(isinstance(unit["version"], str) and unit["version"].strip() and unit["words"], "缺少版本或词表")
    seen_words, seen_forms, seen_variants = set(), set(), set()
    enabled = 0
    unit_senses = word_senses(unit["words"])
    for word in unit["words"]:
        wid = word["id"]
        require(isinstance(wid, str) and wid and wid not in seen_words, "词条 ID 重复或无效")
        require(all(isinstance(word[k], str) and word[k].strip() for k in ("headword", "gloss_zh")), "缺少教材词条")
        if "word_tier" in word or "level_rule" in unit:
            require(word.get("word_tier") in WORD_TIERS, "词汇档位无效或缺失")
        seen_words.add(wid)
        form_difficulty = {}
        for form in word["forms"]:
            game, difficulty, variant = form["game"], form["difficulty"], form["variant_key"]
            require(game in GAMES and difficulty in DIFFICULTIES, "玩法或难度无效")
            require(isinstance(form["id"], str) and form["id"] and form["id"] not in seen_forms, "题面 ID 重复或无效")
            require(
                isinstance(variant, str) and variant and (wid, game, difficulty, variant) not in seen_variants,
                "变体 ID 重复或无效",
            )
            require(type(form.get("available", True)) is bool, "available 须为布尔值")
            require(type(form.get("mastery_only", False)) is bool, "mastery_only 须为布尔值")
            if form.get("mastery_only"):
                require(game == "W01" and difficulty == "hard", "三星保留题必须为整词且无提示的 W01")
                require(
                    not any(
                        f.get("mastery_only") is not True
                        and f["game"] == game
                        and (f["variant_key"] == variant or f["face"]["prompt"] == form["face"]["prompt"])
                        for f in word["forms"]
                    ),
                    "三星保留题须使用独立题面",
                )
            seen_forms.add(form["id"])
            seen_variants.add((wid, game, difficulty, variant))
            validate_form(form)
            verify_support(form, normalize(word["headword"]), unit_senses)
            if "level_rule" in unit and game != "R01":
                material = (game, s.digest([form["face"], form["answer"]]))
                require(
                    form_difficulty.setdefault(material, difficulty) == difficulty,
                    f"{wid}/{game} 的同一题面不可在多个玩法难度原样复用",
                )
            if game == "H01":
                station = form["face"]["stations"][0]
                answer_id = form["answer"]["stations"][0]
                target = next(option["label"] for option in station if option["id"] == answer_id)
                require(normalize(target) == normalize(word["headword"]), "狐獴录音目标与主测词不一致")
            if game == "R01":
                cards = {c["id"]: c["label"] for c in form["face"]["cards"]}
                en, zh = [normalize(cards[c], chinese=True) for c in form["answer"]["pair"]]
                require(en == normalize(word["headword"], chinese=True) and zh, "仓鼠配对须按英文、中文排序")
            enabled += form.get("available", True) and not form.get("mastery_only")
    require(enabled, "至少发布一道可用题")
    if "specialty_targets" in unit:
        targets = unit["specialty_targets"]
        require(isinstance(targets, dict) and set(targets) == {"contrast", "derivation"}, "须分别配置易混和词族适用词")
        for words in targets.values():
            require(
                isinstance(words, list)
                and all(isinstance(w, str) for w in words)
                and len(set(words)) == len(words)
                and set(words) <= seen_words,
                "专项适用词 ID 无效",
            )


def form_ids(unit):
    return {
        form["id"]: (w["id"], form["game"], form["difficulty"], form["variant_key"])
        for w in unit["words"]
        for form in w["forms"]
    }


def install_unit(unit, stage, expected):
    """Install one checked version while the caller holds the catalog lock."""
    book, uid = unit["book_id"], unit["unit_id"]
    identity = [(w["id"], w["headword"], w["gloss_zh"]) for w in unit["words"]]
    require(identity == expected, "词表、顺序或义项与教材不一致")
    unit["abilities"] = list("MFU" if stage == "senior" else "MF")
    old = s.get("game_edition", [book, uid], owner=CATALOG)
    if old:
        require(old == unit or old["version"] != unit["version"], "修订题面须使用新版本号")
        require(
            [(w["id"], w["headword"], w["gloss_zh"]) for w in old["words"]] == identity,
            "教材词表变化须使用新单元 ID",
        )
        disabled = s.get("game_disabled", [book, uid], [], owner=CATALOG)
        before, after = mastery_inventory(old, disabled), mastery_inventory(unit, disabled)
        require(not before["can_clear"] or after["can_clear"], "新版本会让已可解锁的单元失去二星通关路径")
        require(before["reserved"] < before["reserved_required"] or after["reserved"] >= after["reserved_required"],
                "新版本会让三星保留题数量不足")
    # Persist historical identities even when a form disappears from the latest edition.
    seen = s.get("game_form_ids", [book, uid], {}, owner=CATALOG)
    current = {fid: list(identity) for fid, identity in form_ids(unit).items()}
    require(
        all(seen.get(fid, identity) == identity for fid, identity in current.items()),
        "题面 ID 已归属于其他词条、玩法或变体",
    )
    frozen = s.get("game_revision", [book, uid, unit["version"]], owner=CATALOG)
    require(frozen is None or frozen == unit, "已发布的版本号不可覆盖")
    s.put("game_revision", [book, uid, unit["version"]], unit, owner=CATALOG)
    s.put("game_form_ids", [book, uid], seen | current, owner=CATALOG)
    s.put("game_edition", [book, uid], unit, owner=CATALOG)
    index = s.get("game_unit_index", book, {}, owner=CATALOG)
    index[uid] = dict(total=len(identity), version=unit["version"])
    s.put("game_unit_index", book, index, owner=CATALOG)


def publish_manifest(unit, *, require_playable=False):
    """Validate and stage a release in the caller's transaction."""
    from .catalog import GLOBAL, catalog_book, published_word

    verify(unit)
    book, uid = unit["book_id"], unit["unit_id"]
    s.lock(CATALOG)
    if require_playable:
        require_coverage(book, uid, unit, s.get("game_disabled", [book, uid], [], owner=CATALOG))
    official = textbooks.book(book)
    meta = official or catalog_book(book)
    require(meta, "教材不存在")
    node = next((u for u in meta["units"] if u["id"] == uid), None)
    require(node, "教材单元不存在")
    if official:
        entries = [w for i in range((node["word_count"] + 7) // 8) for w in textbooks.group_words(book, uid, i)]
    else:
        catalog = s.get("book", book, owner=GLOBAL)
        selected = next(u for u in catalog["units"] if u["id"] == uid)
        entries = [published_word(book, uid, w) for w in selected["words"]]
    expected = [(w["entry_id"], w["en"], w["zh"]) for w in entries]
    first_for_book = not s.get("game_unit_index", book, owner=CATALOG)
    install_unit(unit, meta["stage"], expected)
    if first_for_book:
        from .inbox import textbook
        textbook(book, meta)
    return uid


@click.command("deci-publish-unit")
@click.argument("manifest", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--require-playable", is_flag=True, help="要求单元的全部玩法至少有一档可开局。")
@with_appcontext
def publish_unit(manifest, require_playable):
    """Publish the new 24-game manifest for a real textbook unit."""
    try:
        uid = publish_manifest(json.loads(manifest.read_text(encoding="utf-8-sig")), require_playable=require_playable)
        db.session.commit()
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo("已发布玩法题库 " + uid)


def set_form_availability(book, unit, form, enabled):
    s.lock(CATALOG)
    key = [book, unit]
    edition = s.get("game_edition", key, owner=CATALOG)
    require(edition and form in form_ids(edition), "题面不存在")
    disabled = set(s.get("game_disabled", key, [], owner=CATALOG))
    if enabled:
        disabled.discard(form)
    else:
        disabled.add(form)
    s.put("game_disabled", key, sorted(disabled), owner=CATALOG)


@click.command("deci-form-availability")
@click.argument("book")
@click.argument("unit")
@click.argument("form")
@click.argument("status", type=click.Choice(["enable", "disable"]))
@with_appcontext
def form_availability(book, unit, form, status):
    """Affect future rounds only; in-progress questions are frozen."""
    try:
        set_form_availability(book, unit, form, status == "enable")
    except ValueError as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    db.session.commit()
    click.echo("题面可用状态已更新")
