from deci import challenge_bank
from deci.audio_level_depth import accepted_spelling, form_for, route_assets
from deci.challenge_textbooks import make_form
from deci.h01_level_depth import neighbors, sounds
from deci.h03_level_depth import dictionary_pattern, one_pronunciation, rhythm_form
from deci.training_audit import build_report, unit_coverage
from deci.seven_games import visual_vocab
from deci.visual_level_depth import assets_for, truthful_neighbors, form_for as visual_form


def sample(tier="basic", forms=()):
    return dict(id="campus-id", headword="campus", gloss_zh="校园", word_tier=tier, forms=list(forms))


def spelling(**fields):
    return dict(game="W01", id="spelling", difficulty="hard", answer=dict(accepted=["campus"]), **fields)


def test_dictation_only_accepts_enabled_independent_textbook_spelling():
    assert accepted_spelling(sample(forms=[spelling()]), ()) == ["campus"]
    assert accepted_spelling(sample(forms=[spelling(mastery_only=True)]), ()) is None
    assert accepted_spelling(sample(forms=[spelling(available=False)]), ()) is None
    assert accepted_spelling(sample(forms=[spelling()]), {"spelling"}) is None
    forms = [form_for("W02", sample(tier, [spelling()]), lambda _: "/recording.wav")
             for tier in ("basic", "core", "stretch")]
    assert [f["difficulty"] for f in forms] == ["easy", "normal", "hard"]
    assert "校园" in forms[0]["face"]["prompt"]
    assert "6 个字母" in forms[1]["face"]["prompt"]
    assert not any(clue in forms[2]["face"]["prompt"] for clue in ("校园", "6", "campus"))
    assert all(f["answer"]["accepted"] == ["campus"] for f in forms)


def test_direction_layout_and_recording_really_change_by_level():
    rows = [route_assets(sample(tier)) for tier in ("basic", "core", "stretch")]
    assert len({text for text, *_ in rows}) == 3
    assert [art["layout"] for _, art, *_ in rows] == ["easy", "normal", "hard"]
    assert len({art["id"] for _, art, *_ in rows}) == 3
    assert "orange marker" in rows[-1][0]
    assert rows[0][2] == rows[2][2]


def test_rhythm_requires_consistent_expressly_stressed_documented_phonetics():
    assert one_pronunciation("ə'bændən") == (3, 2)
    assert one_pronunciation("/ˈkæmpəs/") == (2, 1)
    assert dictionary_pattern({"/ˈkæmpəs/", "ˈkæmpəs"}) == (2, 1)
    assert dictionary_pattern({"æbsənt", "əbˈsɛnt"}) is None
    assert dictionary_pattern({"ˈæbsənt", "əbˈsɛnt"}) is None
    assert one_pronunciation("/ˈbɑtl/") is None
    for tier in ("basic", "core", "stretch"):
        form = rhythm_form(dict(word=sample(tier), syllables=2, stress=1, origin="phonetic"), "/recording.wav")
        assert challenge_bank.grade(form, {"choice_id": "hit"}) == "correct"
        other = next(c["id"] for c in form["face"]["choices"] if c["id"] != "hit")
        assert challenge_bank.grade(form, {"choice_id": other}) == "incorrect"


def test_sonar_uses_distinct_actual_sound_neighbors_and_rejects_homophones():
    assert sounds({"ˈsaɪt", "/saɪt/"}) == ("s", "aɪ", "t")
    assert sounds({"ˈsaɪt", "sɪt"}) is None
    phonetic = {term: sounds({ipa}) for term, ipa in dict(
        site="saɪt", sight="saɪt", sign="saɪn", set="sɛt", night="naɪt", dust="dʌst",
    ).items()}
    words = [dict(sample(), id=head, headword=head) for head in phonetic]
    assert [f["headword"] for _, f in neighbors(words[0], words, phonetic, "medium")] == ["set", "sign"]
    assert [f["headword"] for _, f in neighbors(words[0], words, phonetic, "high")] == ["night", "set", "sign"]


def test_visual_high_level_requires_independently_distinguishable_cards():
    concepts = visual_vocab()
    target = concepts["rabbit"]
    ns = truthful_neighbors(target, concepts, "high")
    assert {c["head"] for c in ns} == {"frog", "mouse"}
    assert len({target["glyph"], *(c["glyph"] for c in ns)}) == 3
    word = dict(sample("stretch"), id="rabbit", headword="rabbit", gloss_zh="兔子")
    cabinet, slot = assets_for(word, target, ns, "S02")
    assert len(cabinet[0]["panels"]) == 3
    assert cabinet[0]["panels"][slot - 1]["glyph"] == target["glyph"]
    speech = visual_form(dict(word=word, game="S02"), concepts, lambda _: "")
    assert str(slot) in speech["face"]["prompt"]
    assert "兔子" not in speech["face"]["prompt"] and "rabbit" not in speech["face"]["prompt"]
    heard = visual_form(dict(word=word, game="H02"), concepts, lambda _: "/recording.wav")
    right = heard["answer"]["choices"][0]
    assert challenge_bank.grade(heard, {"choice_id": right}) == "correct"
    assert len({c["image_url"] for c in heard["face"]["choices"]}) == 3


def test_new_diagrams_are_carried_into_individually_addressable_cabinet_panels():
    concepts = visual_vocab()
    target = concepts["brochure"]
    ns = truthful_neighbors(target, concepts, "high")
    assert {foil["scene"] for foil in ns} <= {"promotion", "prescription", "application"}
    assert len(ns) == 2
    word = dict(sample("stretch"), id="reviewed-brochure", headword="brochure", gloss_zh="小册子")
    cabinet, slot = assets_for(word, target, ns, "S02")
    panels = cabinet[0]["panels"]
    assert panels[slot - 1]["scene"] == "brochure"
    assert len({p["scene"] for p in panels}) == 3


def test_audit_requires_bound_level_and_detects_missing_media():
    w = sample()
    live = make_form(w["id"], "W01", "easy", "spelling-valid",
                     dict(prompt="写出校园", mask="c_m_u_"), dict(accepted=["campus"]), "campus")
    wrong_tier = make_form(w["id"], "W01", "hard", "spelling-cross", live["face"], live["answer"], "campus")
    missing_audio = form_for("W02", sample(forms=[spelling()]), lambda _: "/deci/static/assets/nonexistent.wav")
    w["forms"] = [live, wrong_tier, missing_audio]
    result = unit_coverage(dict(words=[w], rules={}))
    assert result["W01"]["low"]["words"] == 1
    assert result["W01"]["high"]["words"] == 0
    assert result["W02"]["low"]["words"] == 0
    assert result["W02"]["low"]["invalid"][0]["id"] == missing_audio["id"]
    assert unit_coverage(dict(words=[w], rules={}), {live["id"]})["W01"]["low"]["words"] == 0


def test_audit_keeps_one_word_opening_separate_from_eight_word_goal():
    w = sample()
    w["forms"].append(make_form(w["id"], "W01", "easy", "single-validated", dict(prompt="写出校园", mask="c_m_u_"),
                                dict(accepted=["campus"]), "campus"))
    books = [dict(id="textbook", units=[dict(id="unit")])]
    editions = {("textbook", "unit"): dict(version="v1", words=[w], rules={})}
    open_report = build_report(books, editions, {})
    depth_report = build_report(books, editions, {}, minimum=8)
    assert open_report["total_cells"] == depth_report["total_cells"] == 72
    assert open_report["ready_cells"] == 1 and open_report["missing_cells"] == 71
    assert depth_report["ready_cells"] == 0 and depth_report["missing_cells"] == 72
    assert open_report["fully_open_games"] == [] and open_report["fully_open_units"] == 0
