"""Fill the visual game tiers only with meaning-checked, distinguishable pictograms."""

from collections import Counter, defaultdict
from pathlib import Path
import wave

import click
from flask.cli import with_appcontext

from ext import db
from . import store as s
from .audio_level_depth import TIER_INFO, disable_map, merge
from .challenge_bank import normalize, require
from .challenge_materials import rotate
from .challenge_release import CATALOG, install_unit, selected_level_inventory
from .challenge_textbooks import make_form
from .h04_audio import key_for, read_json, write_json
from .seven_games import (ASSETS, PUBLIC, anchor, assert_anchors, catalogue, distractors, editions_for,
                          image_data, ready_art, recording, storyboards, verified_concept, visual_vocab)
from .training_levels import TRAINING_LEVELS

VERSION = "textbook-visual-depth-1"
GAMES = ("H02", "S02", "S04")
AMBIGUOUS_PICTURES = set("aircraft flight alarm bar military band cancer signal spot shadow lap "
                         "grocery outlet note reward rock stone cell fee slice "
                         "bird fish plant tree".split())
VISUAL_FAMILIES = tuple(tuple(row.split()) for row in (
    "ambulance bus train", "boat ship shuttle", "airplane rocket satellite",
    "castle temple church", "campus hospital library school", "cinema theatre stadium",
    "bakery market restaurant", "market factory museum", "hospital laboratory clinic",
    "bamboo grass herb", "cloud rain storm", "flower herb grass", "forest jungle grassland",
    "leaf seed flower", "mountain volcano glacier", "river stream lake", "moon sun star",
    "arm wrist forefinger", "bear fox panda", "cat lion tiger", "bee butterfly spider",
    "bird duck owl peacock", "crab fish shark whale", "cattle deer horse sheep",
    "frog mouse rabbit", "panda penguin zebra", "camera laptop tablet",
    "bench chair ladder", "book notebook newspaper", "clock compass watch",
    "coin medal badge", "envelope ticket certificate", "headset radio microphone",
    "keyboard tablet laptop", "knife fork scissors", "lamp lantern searchlight",
    "lock key plug", "pen pencil needle", "plate basket jar", "ring badge medal",
    "shirt jacket suit uniform", "helmet costume uniform", "bottle wine jar",
    "bread pudding rice", "chart diagram puzzle", "letter manuscript script",
    "brochure advertisement prescription application", "schedule brochure certificate", "calligraphy hieroglyphics manuscript",
    "greenhouse barn factory", "kindergarten library hospital", "aquarium museum clinic",
    "receptionist applicant bridegroom", "archaeologist astronomer geologist",
    "surgeon nurse paramedic", "referee athlete trainer", "lifeboat submarine ship",
    "seagull duck peacock", "seal whale penguin", "necklace bracelet badge", "binoculars microscope camera",
    "telescope camera microscope",
    "helicopter airplane rocket", "crocodile lizard snake", "caterpillar butterfly bee",
    "koala panda fox", "broom scissors pen", "iceberg glacier mountain", "lotus herb blossom",
    "coastline bay strait", "thunderstorm hailstorm snowstorm", "courtyard atrium alley",
)) + (
    ("railway station", "bus stop", "harbour"),
    ("the south pole", "the north pole", "equator"),
    ("carbon dioxide", "hydrogen", "water vapour"),
    ("soccer", "badminton", "table tennis"),
    ("light bulb", "streetlight", "neon light"),
    ("air conditioner", "electric fan", "radiator"),
    ("fountain", "waterfall", "geyser"),
    ("roller skating", "ice skating", "skateboarding"),
    ("fire engine", "ambulance", "bus"),
    ("wheelchair", "bench", "chair"),
    ("cappuccino", "espresso", "caffe latte"),
    ("snowdrift", "iceberg", "glacier"),
    ("be covered with", "be filled with", "be surrounded by"),
    ("honey", "cheese", "butter"),
    ("wardrobe", "locker", "cupboard"),
    ("goalkeeper", "referee", "athlete"),
    ("crossbar", "goalpost", "penalty area"),
    ("globe", "compass", "map"),
    ("squirrel", "fox", "rabbit"),
    ("court", "stadium", "course"),
    ("curtain", "window blind", "window shutter"),
    ("swing", "slide", "seesaw"),
    ("smartphone", "tablet", "laptop"),
    ("cell phone", "tablet", "laptop"),
    ("handkerchief", "paper towel", "tissue"),
    ("branch", "leaf", "seed"),
    ("downstairs", "upstairs", "on the same floor"),
    ("educator", "photographer", "dentist"),
    ("cigarette", "cigar", "smoking pipe"),
    ("ingredient", "mixture", "plated dish"),
    ("barge", "speedboat", "canoe"),
    ("forehead", "ankle", "heel"),
    ("dormitory", "hotel room", "hospital ward"),
    ("signpost", "traffic signal", "regulatory sign"),
    ("alongside", "ahead of", "behind"),
    ("cooperation", "competition", "solo work"),
    ("global", "regional", "local"),
    ("tornado", "hurricane", "thunderstorm"),
    ("battery", "generator", "solar panel"),
    ("conference", "presentation", "appointment"),
    ("component", "electronics kit", "assembled circuit"),
)


def truthful_neighbors(concept, concepts, level):
    if level == "low":
        return distractors(concept, concepts)
    if level == "high":
        families = [family for family in (*VISUAL_FAMILIES, *storyboards()[1]) if concept["head"] in family]
    else:
        families = [tuple(head for head, c in concepts.items() if c["group"] == concept["group"])]
    for group in families:
        chosen, used_glyphs = [], {concept["glyph"]}
        used_traits = {concept["trait"]}
        for head in group:
            foil = concepts.get(head)
            if (head in AMBIGUOUS_PICTURES or not foil or head == concept["head"] or
                    foil["glyph"] in used_glyphs or foil["trait"] in used_traits or
                    foil["kind"] == concept["kind"] or
                    (level == "high" and any(a in b or b in a for a in foil["senses"] for b in concept["senses"])) or
                    set(foil["senses"]) & set(concept["senses"])):
                continue
            used_glyphs.add(foil["glyph"])
            used_traits.add(foil["trait"])
            chosen.append(foil)
            if len(chosen) == 2:
                return chosen
    return []


def assets_for(word, concept, neighbors, game):
    level, _ = TIER_INFO[word["word_tier"]]
    cards = [image_data(c) for c in [concept, *neighbors]]
    if game == "S02" and level == "high":
        layout = rotate(cards, [word["id"], "cabinet"])
        data = dict(rendering="centered-1",
                    panels=[{key: panel[key] for key in ("glyph", "group", "scene") if key in panel} for panel in layout])
        return [dict(data, id=s.digest(data)[:24])], layout.index(cards[0]) + 1
    if game == "S02":
        return cards[:1], None
    return rotate(cards, [word["id"], game]), cards[0]["id"]


def audio_text(word, concept=None):
    head = word["headword"]
    if word["word_tier"] != "basic" and concept and concept.get("audio"):
        return concept["audio"]
    return f"On this delivery, the label says {head}." if word["word_tier"] == "stretch" else head


def material_plan(rows, concepts):
    art = {}
    jobs = set()
    for row in rows:
        w = row["word"]
        c = verified_concept(w, concepts)
        ns = truthful_neighbors(c, concepts, TIER_INFO[w["word_tier"]][0])
        assets, _ = assets_for(w, c, ns, row["game"])
        art.update((card["id"], card) for card in assets)
        if row["game"] == "H02":
            jobs.add(audio_text(w, c))
    return dict(format=VERSION, rows=rows, jobs=[dict(id=key_for(line), text=line) for line in sorted(jobs)],
                art=list(art.values()))


def rows_for(eds, disabled, concepts):
    rows = []
    for key, edition in sorted(eds.items()):
        coverage = selected_level_inventory(edition, disabled.get(s.digest(list(key)), ()))
        repeated = Counter(normalize(w["headword"]) for w in edition["words"])
        for level, (_, tier, _) in TRAINING_LEVELS.items():
            words = [w for w in edition["words"] if w["word_tier"] == tier and
                     normalize(w["headword"]) not in AMBIGUOUS_PICTURES and
                     repeated[normalize(w["headword"])] == 1 and verified_concept(w, concepts)]
            words.sort(key=lambda w: (concepts[normalize(w["headword"])]["group"] == "action",
                                      len(w["headword"]), w["headword"], w["id"]))
            for game in GAMES:
                if coverage[game][level]:
                    continue
                if level == "high" or game != "S02":
                    candidates = (w for w in words if truthful_neighbors(concepts[normalize(w["headword"])], concepts, level))
                else:
                    candidates = iter(words)
                if word := next(candidates, None):
                    rows.append(dict(book=key[0], unit=key[1], game=game, word=anchor(word)))
    return rows


def form_for(row, concepts, voice):
    word, game = row["word"], row["game"]
    head = word["headword"]
    level, difficulty = TIER_INFO[word["word_tier"]]
    concept = verified_concept(word, concepts)
    neighbors = truthful_neighbors(concept, concepts, level)
    cards, selected = assets_for(word, concept, neighbors, game)
    choices = [dict(id=f"card-{i}", label=f"图片 {i + 1}", image_url=PUBLIC + card["id"] + ".png")
               for i, card in enumerate(cards)]
    meaning = next(z for z in concept["senses"] if z in word["gloss_zh"])
    if game == "H02":
        prompt = ("听完整句，分辨最后的包裹标签，从相似图片中选一张。" if level == "high"
                  else "先听口令，从图片里选出对应的教材词义。")
        if concept.get("audio") and level != "low":
            prompt = "听完整的描述，选出最能表现这个词义的情景图。"
        face = dict(prompt=prompt, choices=choices, media={"prompt": voice(audio_text(word, concept))})
        correct = next(choice["id"] for card, choice in zip(cards, choices) if card["id"] == selected)
        answer, feedback = dict(choices=[correct]), f"本题包裹标签是「{head}」，对应「{meaning}」。"
    elif game == "S02":
        prompt = {
            "low": f"看图说出英文口令，提示是「{meaning}」，以 {head[0].upper()} 开头。",
            "medium": "看柜子上的图片，说出对应的英文口令。不提供首字母。",
            "high": f"柜里三张图很相似。只看 {selected} 号柜，说出这张图对应的完整英文口令。",
        }[level]
        face = dict(prompt=prompt, image_url=choices[0]["image_url"])
        answer, feedback = dict(accepted=[head]), f"这个口令是「{head}」，对应「{meaning}」。对照后可回听自己的录音。"
    else:
        url = next(choice["image_url"] for card, choice in zip(cards, choices) if card["id"] == selected)
        prompt = {
            "low": f"图中是「{meaning}」。先想它所属的类别，不用禁词，说类别和看得见的一条特征。",
            "medium": "不用禁词，用英语描述类别和一条特点，让同学从三张图中猜中单独展示的图。",
            "high": "三张候选外观相近。不用禁词，描述类别和一条能排除另外两张图的特征。",
        }[level]
        face = dict(prompt=prompt, image_url=url, forbidden=[head], choices=choices)
        answer = dict(forbidden_forms=[f"the {head}", f"a {head}"],
                      features=["distinguishing-detail", "meaning-kind"], distinguishing=["distinguishing-detail"])
        feedback = f"可参考的线索\n类别：{concept['kind']}\n区分特征：{concept['trait']}"
    return make_form(word["id"], game, difficulty, VERSION + "-" + s.digest([game, face, answer])[:16],
                     face, answer, feedback)


@click.command("deci-visual-depth-plan")
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@with_appcontext
def plan_visual_depth(output):
    _, official = catalogue()
    concepts = visual_vocab()
    rows = rows_for(editions_for(official), disable_map(), concepts)
    write_json(output, material_plan(rows, concepts))
    click.echo(f"图义核验通过 {dict(Counter((r['game'], r['word']['word_tier']) for r in rows))}")


@click.command("deci-visual-depth-release")
@click.argument("plan", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("art", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.argument("clips", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--report", type=click.Path(dir_okay=False, path_type=Path))
@click.option("--publish", is_flag=True)
@with_appcontext
def release_visual_depth(plan, art, clips, report, publish):
    try:
        data = read_json(plan)
        concepts = visual_vocab()
        books, official = catalogue()
        eds = editions_for(official)
        disabled = disable_map()
        rows = rows_for(eds, disabled, concepts)
        require(data == material_plan(rows, concepts), "图义稿或当前正式题库已变化，请重新预检")
        ASSETS.mkdir(parents=True, exist_ok=True)
        ready_art(art, data["art"])
        forms, pending = defaultdict(list), defaultdict(list)
        for row in rows:
            key = row["book"], row["unit"]
            forms[key].append((row, form_for(row, concepts, lambda line: recording(clips, line))))
        for (book, unit), bundle in forms.items():
            pairs = [(row["word"]["id"], f) for row, f in bundle]
            if merge(eds[book, unit], pairs, disabled.get(s.digest([book, unit]), ()), VERSION):
                pending[book].append((unit, bundle))
        if report:
            write_json(report, dict(format=VERSION, units=[
                dict(book_id=book, unit_id=unit, rows=[
                    dict(game=f["game"], level=TIER_INFO[row["word"]["word_tier"]][0], word=row["word"], form=f)
                    for row, f in bundle])
                for book, packages in sorted(pending.items()) for unit, bundle in packages]))
        if publish:
            db.session.rollback()
            for book, group in sorted(pending.items()):
                s.lock(CATALOG)
                for unit, bundle in group:
                    key = [book, unit]
                    edition = s.get("game_edition", key, owner=CATALOG)
                    assert_anchors(edition, [row["word"] for row, _ in bundle])
                    pairs = [(row["word"]["id"], f) for row, f in bundle]
                    if merge(edition, pairs, s.get("game_disabled", key, [], owner=CATALOG), VERSION):
                        expected = [(w["id"], w["headword"], w["gloss_zh"]) for w in edition["words"]]
                        install_unit(edition, books[book]["stage"], expected)
                db.session.commit()
    except (KeyError, ValueError, TypeError, OSError, wave.Error) as exc:
        db.session.rollback()
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{'已发布' if publish else '通过预检'} {dict(Counter(row['game'] for row in rows))}")
