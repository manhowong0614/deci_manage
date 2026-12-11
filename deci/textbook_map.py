"""Textbook route read models, focused review and reserved mastery challenges."""

import json
from pathlib import Path

import click
from flask.cli import with_appcontext

from ext import db
from . import chapter_route, store as s
from .catalog import catalog_book
from .challenge_bank import DIFFICULTIES, GAMES, SPECIALTIES, independent_form, require
from .challenge_progress import (
    edition,
    gates,
    map_rows,
    metrics,
    milestones,
    passes,
    progress,
    required_by_word,
    today,
)
from .challenge_release import CATALOG, mastery_inventory

THEMES = ("forest", "island", "sky", "mountain")
THEME_NAMES = dict(forest="森林", island="海岛", sky="云港", mountain="山谷")


def chapters(meta, configuration=None):
    ids = [u["id"] for u in meta["units"]]
    configuration = configuration or {}
    if configuration.get("chapters"):
        return configuration["chapters"]
    return [
        dict(
            id=f"chapter-{i + 1}",
            title=f"第 {i + 1} 章 · {THEME_NAMES[THEMES[i % len(THEMES)]]}",
            theme=THEMES[i % len(THEMES)],
            units=ids[offset : offset + 4],
        )
        for i, offset in enumerate(range(0, len(ids), 4))
    ]


def form_choices(word, ability, state):
    entries = [
        f
        for f in word["forms"]
        if GAMES[f["game"]].ability == ability
        and independent_form(f)
        and f.get("available", True)
        and not f.get("mastery_only")
    ]
    if state.get("level") == "P1":
        entries = [
            f
            for f in entries
            if f["id"] != state.get("first_form") and [f["game"], f["variant_key"]] != state.get("first_variant")
        ]
    return sorted(entries, key=lambda f: (("normal", "easy", "hard").index(f["difficulty"]), f["game"], f["id"]))


def focus_plan(content, p):
    route, pairs = chapter_route.plan(content, p)
    if route:
        step = route['next']
        if not step:
            return dict(action='choose', unavailable={}), []
        return dict(action='practice' if pairs else 'unavailable', route_step=step, unavailable={}), pairs
    gap = gates(content, p)
    day = today()
    required = required_by_word(content)
    candidates = []
    unavailable = {a: 0 for a in (*content["abilities"], *SPECIALTIES)}
    scheduled = []
    for order, word in enumerate(content["words"]):
        wid = word["id"]
        states = p["history"].get(wid, {})
        lacking = [a for a in required[wid] if states.get(a, {}).get("level") != "P2"]
        for ability in required[wid]:
            state = states.get(ability, {})
            level = state.get("level", "N0")
            moment = state.get("due")
            due = bool(moment and moment <= day)
            if level == "P2" and not due:
                continue
            forms = form_choices(word, ability, state)
            if not forms:
                unavailable[ability] += 1
                continue
            if level == "P1" and not due:
                if moment:
                    scheduled.append(dict(day=moment, ability=ability))
                continue
            if ability in SPECIALTIES and gap[ability]["missing"]:
                band = 0 if due else 1
                rank = (band, SPECIALTIES.index(ability), len(lacking), order)
            elif due and len(lacking) == 1:
                rank = (2, 0, len(lacking), order)
            else:
                rank = (3, 0 if level == "R0" else 1 if due else 2, len(lacking), order)
            candidates.append((rank, wid, ability, forms[0], due))
    upcoming = min(scheduled, key=lambda x: (x["day"], x["ability"]), default=None)
    absent = {a: n for a, n in unavailable.items() if n}
    if not candidates:
        return dict(
            action="wait" if upcoming else "unavailable" if absent else "choose", review_on=upcoming, unavailable=absent
        ), []
    candidates.sort(key=lambda row: row[0])
    _, wid, ability, form, due = candidates[0]
    # One word is sufficient for a targeted review when approaching a gate.
    return dict(
        action="review" if due else "practice",
        ability=ability,
        word_id=wid,
        game=form["game"],
        difficulty=form["difficulty"],
        cold=bool(form["face"].get("cold")),
        review_on=upcoming,
        unavailable=absent,
    ), [(wid, form)]


def reserved_pairs(content, used=(), excluded=()):
    used, excluded = set(used), set(excluded)
    pairs = []
    for word in content["words"]:
        if word["id"] in excluded:
            continue
        form = next((f for f in word["forms"] if f.get("mastery_only") and f.get("available", True)
                     and f["id"] not in used), None)
        if form:
            pairs.append((word["id"], form))
    return pairs


def mastery_status(content, p):
    book, unit = content["book_id"], content["unit_id"]
    if milestones(book, unit, p)["stars"] >= 3:
        return dict(state="earned"), []
    if not p["clear"] or not passes(gates(content, p)):
        return dict(state="requires_current_pass"), []
    needed = min(5, len(content["words"]))
    used = set(s.get("map_mastery_seen", [book, unit], []))
    shown = s.get("map_answer_exposure", [book, unit], {})
    recent = {wid for wid, at in shown.items() if s.now() - at < 300}
    pairs = reserved_pairs(content, used, recent)
    if not needed or len(pairs) < needed:
        return dict(state="unavailable", needed=needed, available=len(pairs)), []
    return dict(state="ready", needed=needed, available=len(pairs), correct_required=(4 * needed + 4) // 5), pairs[
        :needed
    ]


def remember_visible_mastery_form(round_):
    """Freeze used IDs only as each reserved prompt becomes visible to the learner."""
    if round_["source"] != "mastery" or round_["state"] != "active":
        return
    current = next((item for item in round_["items"] if item["status"] == "open"), None)
    if current:
        key = [round_["book_id"], round_["unit_id"]]
        seen = set(s.get("map_mastery_seen", key, []))
        identifier = current["form"]["id"]
        if identifier not in seen:
            s.put("map_mastery_seen", key, sorted(seen | {identifier}))


def active_for_book(book, rows):
    rid = s.get("animal_pointer", "active")
    r = s.get("animal_round", rid) if rid else None
    if not r or r["book_id"] != book or r["state"] not in ("active", "pending"):
        return None
    if r["state"] == "active" and r["expires_at"] <= s.now():
        return None
    free = r.get("free_practice", False)
    if not any(n["unit_id"] == r["unit_id"] and n["published" if free else "unlocked"] for n in rows):
        return None
    return dict(round_id=rid, unit_id=r["unit_id"], state=r["state"]), free


def map_payload(book):
    meta = catalog_book(book)
    s.check(meta, "NOT_FOUND", 404)
    raw = map_rows(book, meta=meta)
    groups = chapters(meta, s.get("map_chapters", book, owner=CATALOG))
    themes = {uid: group for group in groups for uid in group["units"]}
    running = active_for_book(book, raw)
    active = running[0] if running and not running[1] else None
    free_active = running[0] if running and running[1] else None
    last = s.get("map_position", [book, meta["version"]])
    result = []
    for node in raw:
        uid = node["unit_id"]
        p = progress(book, uid)
        content = edition(book, uid) if node["published"] else None
        current = metrics(content, p) if content else {k: node[k] for k in ("total", "mastered", "covered", "percent")}
        group = themes[uid]
        history = milestones(book, uid, p) if node["unlocked"] else dict(stars=0, earned={})
        route = None
        if chapter_route.stages(content):
            if node['unlocked']:
                route, _ = chapter_route.plan(content, p)
            else:
                route = dict(total=len(chapter_route.stages(content)), passed=0)
        gate = gates(content, p) if content and not route else None
        played = bool(p["history"] or history["stars"])
        rec = None
        mastery = None
        if node["unlocked"] and content:
            rec = (dict(action='practice' if route['next']['available'] else 'unavailable', route_step=route['next'])
                   if route and route['next'] else None if route else focus_plan(content, p)[0])
            if rec:
                rec.update(book_id=book, unit_id=uid)
            mastery, _ = mastery_status(content, p)
        state = (
            "unpublished"
            if not node["published"]
            else "locked"
            if not node["unlocked"]
            else "cleared"
            if p["clear"]
            else "in_progress"
            if played or active and active["unit_id"] == uid
            else "ready"
        )
        details = node | current
        result.append(
            details
            | dict(
                chapter_id=group["id"],
                theme=group["theme"],
                state=state,
                star_count=history["stars"],
                stars=history,
                gates=gate,
                mastery_coverage=mastery_inventory(content, history=p["history"]) if content and not route else None,
                **({'chapter_route': route} if route else {}),
                needs_consolidation=bool(p["clear"] and gate and not passes(gate)),
                recommendation=rec,
                mastery=mastery,
            )
        )
    for index, node in enumerate(result):
        if node["unlocked"] or not node["published"] or not index:
            continue
        previous = result[index - 1]
        node["unlock_gap"] = previous["gates"]
        node["unlock_coverage"] = previous["mastery_coverage"]
        earliest = next((prior for prior in result[:index] if prior["unlocked"] and not prior["clear"]), None)
        actionable = previous if previous["unlocked"] else earliest
        node["recommendation"] = actionable["recommendation"] if actionable else None
        if previous["gates"]:
            node["missing"] = previous["gates"]["unit"]["missing"]
    current_node = (
        (active["unit_id"] if active else None)
        or next((n["unit_id"] for n in result if n["unlocked"] and not n["clear"]), None)
        or (
            last and last["unit_id"]
            if last and any(n["unit_id"] == last["unit_id"] and n["unlocked"] for n in result)
            else None
        )
    )
    return dict(
        book_id=book,
        book={k: meta[k] for k in ("id", "edition", "grade", "volume", "stage", "version")},
        state="available" if any(n["total"] for n in result) else "unavailable",
        chapters=groups,
        units=result,
        current_unit=current_node,
        active=active,
        free_active=free_active,
        progress=dict(total=sum(n["total"] for n in result), mastered=sum(n["mastered"] for n in result)),
    )


def validate_chapters(meta, sections):
    ordered = [u["id"] for u in meta["units"]]
    require(isinstance(sections, list) and sections, "章节列表不能为空")
    identifiers, units = set(), []
    for section in sections:
        require(set(section) == {"id", "title", "theme", "units"}, "章节字段无效")
        require(
            all(isinstance(section[k], str) and section[k].strip() for k in ("id", "title"))
            and section["id"] not in identifiers
            and section["theme"] in THEMES,
            "主题章信息无效",
        )
        require(isinstance(section["units"], list) and section["units"], "主题章需要至少一个单元")
        identifiers.add(section["id"])
        units.extend(section["units"])
    require(ordered == units, "章节必须按教材顺序恰好覆盖每个单元")


def install_chapters(document):
    book = document["book_id"]
    s.lock(CATALOG)
    meta = catalog_book(book)
    require(meta, "教材不存在")
    validate_chapters(meta, document["chapters"])
    s.put("map_chapters", book, dict(chapters=document["chapters"]), owner=CATALOG)
    return book


@click.command("deci-configure-map")
@click.argument("manifest", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@with_appcontext
def configure_map(manifest):
    """Set contiguous visual chapters for a textbook without changing its gates."""
    try:
        install_chapters(json.loads(manifest.read_text(encoding="utf-8-sig")))
        db.session.commit()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo("教材地图主题章已更新")
