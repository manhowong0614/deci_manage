from deci import challenge_bank as rules
from deci.challenge_release import selected_level_inventory
from deci.seven_games import GAMES, forms_for, plan_from, visual_vocab, stress_vocab


def sample():
    return dict(book_id="sample", unit_id="first", words=[
        dict(id="w-map", headword="map", gloss_zh="地图", word_tier="basic"),
        dict(id="w-campus", headword="campus", gloss_zh="校园", word_tier="core"),
    ])


def test_plan_is_stable_and_target_belongs_to_the_official_scope():
    unit = sample()
    catalogue = {("sample", "first"): unit}
    p = plan_from(set(catalogue), catalogue)
    assert p == plan_from(set(catalogue), catalogue)
    row = p["units"][0]
    assert row["visual"]["id"] == "w-map" and row["rhythmic"]["id"] == "w-campus"
    assert len(p["art"]) == 4 and len(p["jobs"]) == 3
    assert any(a.get("relation") for a in p["art"])


def test_all_seven_have_valid_contracts_and_their_actual_bound_level(tmp_path, monkeypatch):
    unit = sample()
    catalogue = {("sample", "first"): unit}
    p = plan_from(set(catalogue), catalogue)
    folder = tmp_path / "assets" / "seven"
    folder.mkdir(parents=True)
    for image in p["art"]:
        (folder / (image["id"] + ".png")).touch()
    from deci.audio_assets import INDEX, PREFIX
    urls = [PREFIX + line.split("\t")[0] for line in INDEX.read_text().splitlines()
            if line.startswith("assets/seven/")]
    voices = dict(zip(("H02", "H03", "S03"), urls[:3], strict=True))
    monkeypatch.setattr(rules, "STATIC", tmp_path)
    row, = p["units"]
    forms = forms_for(row, visual_vocab(), stress_vocab(), voices)
    ids = {w["id"]: w for w in unit["words"]}
    for wid, form in forms:
        rules.validate_form(form)
        ids[wid].setdefault("forms", []).append(form)
    levels = selected_level_inventory(unit)
    assert set(f["game"] for _, f in forms) == set(GAMES)
    assert all(sum(levels[name].values()) == 1 for name in GAMES)
    assert levels["H03"] == dict(low=0, medium=1, high=0)
    by_game = {form["game"]:form for _,form in forms}
    blank = by_game["H02"]
    assert all("map" not in c["label"] and c["image_url"] for c in blank["face"]["choices"])
    assert rules.grade(blank, {"choice_id": blank["answer"]["choices"][0]}) == "correct"
    assert rules.grade(by_game["R07"], {"choice_id": "equivalent"}) == "correct"
    assert rules.grade(by_game["R07"], {"choice_id": "negation"}) == "incorrect"
    assert rules.grade(by_game["H03"], {"choice_id": "hit"}) == "correct"
    edit = by_game["W06"]
    answers = {key: values[0] for key, values in edit["answer"]["accepted"].items()}
    assert rules.grade(edit, {"fields": answers}) == "correct"
    unchanged = dict(answers, first=edit["answer"]["wrong"]["first"][0])
    assert rules.grade(edit, {"fields": unchanged}) == "incorrect"
    assert rules.grade_speech(by_game["S02"], dict(reliable=True, transcript="a map")) == "correct"
    route = by_game["S03"]
    slots = {k:v[0] for k,v in route["answer"]["slots"].items()}
    assert rules.grade_speech(route, dict(reliable=True, transcript="The route", slots=slots)) == "correct"
    hidden = by_game["S04"]
    assert rules.grade_speech(hidden, dict(reliable=True, transcript="It is a drawing of an area.",
                                           features=hidden["answer"]["features"])) == "correct"
    assert rules.grade_speech(hidden, dict(reliable=True, transcript="A map", features=hidden["answer"]["features"])) == "incorrect"

