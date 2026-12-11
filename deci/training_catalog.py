"""Read-only training contract, shared game rules and unit launch availability."""

from flask import current_app, request

from . import chapter_route, unit_practice
from .api import endpoint
from .challenge_bank import DIFFICULTIES, GAMES
from .challenge_progress import access, gates, metrics, milestones, progress, specialty_metrics
from .challenge_release import mastery_inventory
from .textbook_map import focus_plan, map_payload, mastery_status
from .textbook_pronunciation import index as pronunciation_index, public_pronunciation
from .training_levels import FORM_PROFILES, WORD_TIERS, level_counts, level_options, tier_summary

RULES_VERSION = "1.1"
SPEECH_RULES = {"speech_word", "speech_slots", "speech_features"}


def speech_judge():
    value = current_app.config.get("DECI_SPEECH_JUDGE")
    return value if callable(value) else None


def public_game(game):
    spec = GAMES[game]
    policy = "completion" if spec.rule == "echo" or (spec.rule in SPEECH_RULES and not speech_judge()) else "scored"
    return dict(id=game, title=spec.title, category=game[0], interaction=spec.rule, ability=spec.ability,
                exploration=spec.ability is None, scoring=policy, difficulty_profiles=dict(zip(DIFFICULTIES, FORM_PROFILES[game])))


def diagnostics(content, p, game, tiers, *, cold=False):
    """Retain editorial tier counts without making them the launch gate."""
    matrix = {tier: {} for tier in WORD_TIERS}
    overall = {}
    for difficulty in DIFFICULTIES:
        forms = unit_practice.candidate_pool(content, p, game, difficulty, cold=cold)
        overall[difficulty] = len(unit_practice.playable_pool(game, forms))
        for tier in matrix:
            subset = {wid: f for wid, f in forms.items() if tiers[wid] == tier}
            matrix[tier][difficulty] = len(unit_practice.playable_pool(game, subset))
    return overall, matrix


def unit_games(content, p, rotations):
    tiers = {word["id"]: word["word_tier"] for word in content["words"]}
    entries = []
    for game in GAMES:
        practice, _ = unit_practice.plan(content, p, game, rotations.get(game, ()))
        counts, by_tier = diagnostics(content, p, game, tiers)
        entry = dict(public_game(game), practice=practice, available=bool(practice["count"]),
                     counts=counts, tier_counts=by_tier, level_counts=level_counts(by_tier))
        if game == "W03":
            cold, cold_tiers = diagnostics(content, p, game, tiers, cold=True)
            entry.update(cold_counts=cold, cold_tier_counts=cold_tiers, cold_level_counts=level_counts(cold_tiers))
        entries.append(entry)
    return entries


@endpoint("GET", "/training/games")
def games():
    return dict(rules_version=RULES_VERSION, items=[public_game(game) for game in GAMES])


@endpoint("GET", "/training/books/{id}/map")
def training_map(id):
    return map_payload(id)


@endpoint("GET", "/training/books/{book_id}/units/{unit_id}")
def training_unit(book_id, unit_id):
    free = request.args.get("mode") == "free"
    unit = access(book_id, unit_id, free_practice=free)
    p = progress(book_id, unit_id, free_practice=free)
    rotations = unit_practice.rotations(book_id, unit_id, free_practice=free)
    pronunciations = pronunciation_index()
    detail = dict(
        book_id=book_id, unit_id=unit_id, version=unit["version"],
        word_tiers=tier_summary(unit), levels=level_options(unit), games=unit_games(unit, p, rotations),
        metrics=metrics(unit, p),
        words=[dict({k: w[k] for k in ("id", "headword", "gloss_zh", "word_tier")},
                    **public_pronunciation(w["id"], w["headword"], w["gloss_zh"], pronunciations)) for w in unit["words"]],
    )
    if free:
        practiced = {wid for sequence in rotations.values() for wid in sequence}
        return dict(detail, free_practice=True, practiced_count=sum(w["id"] in practiced for w in unit["words"]))
    route, _ = chapter_route.plan(unit, p)
    if route:
        detail['chapter_route'] = route
    recommendation, _ = focus_plan(unit, p)
    return dict(detail, specialties=specialty_metrics(unit, p), gates=gates(unit, p),
                mastery_coverage=mastery_inventory(unit, history=p["history"]),
                stars=milestones(book_id, unit_id, p),
                recommendation=recommendation, mastery=mastery_status(unit, p)[0])
