from datetime import date, timedelta
from collections import Counter

from deci import challenge_bank
from deci.challenge_release import mastery_inventory, selected_level_inventory
from deci.daily_content import build_pack, bundled_vocab
from deci.daily_rules import FORMAT, GRADES
from deci.h01_audio import station_form


def form(id, game, variant, **flags):
    return dict(id=id, game=game, face={}, variant_key=variant, **flags)


def test_mastery_inventory_excludes_duplicate_variants_warm_practice_disable_and_reserve():
    word = dict(id="test", forms=[
        form("m1", "R01", "meaning"),
        form("m2", "R02", "recall"),
        form("f1", "W01", "letters"),
        form("f2", "W01", "spell"),
        form("f3", "W01", "only-exam", mastery_only=True),
        form("u1", "W04", "same-context"),
        form("u2", "W04", "same-context"),
        form("u3", "W03", "warm-only"),
        form("u4", "W04", "new-context", available=False),
    ])
    unit = dict(words=[word], abilities=list("MFU"))
    assert not mastery_inventory(unit)["can_clear"]
    word["forms"].append(form("u5", "W04", "new-context"))
    inventory = mastery_inventory(unit)
    assert inventory["can_clear"] and inventory["reserved"] == 1
    assert not mastery_inventory(unit, disabled=["u5"])["can_clear"]
    assert not mastery_inventory(unit, disabled=["f2"])["can_clear"]


def test_week_one_daily_packs_have_verified_audio_unique_targets_and_stable_distribution():
    vocab = bundled_vocab()
    start = date(2026, 12, 3)
    headwords = {w["sense_id"]: w["en"] for w in vocab[2].values()}
    for grade in GRADES:
        previous = None
        for i in range(7):
            day = start + timedelta(days=i)
            pack = build_pack(day, grade, vocab)
            assert build_pack(day, grade, vocab) == pack
            questions = pack["questions"]
            assert Counter(q["kind"] for q in questions) == FORMAT
            targets = {q["word_id"] for q in questions}
            assert len(targets) == 10 and targets != previous
            previous = targets
            for q in questions:
                if q["kind"] == "listening":
                    word = vocab[2][headwords[q["word_id"]]]
                    assert q["audio_url"] == "/deci/static/" + word["audio"]
                    assert any(o["id"] == q["answer"] and o["label"] == headwords[q["word_id"]] for o in q["options"])


def test_public_coverage_requires_both_word_and_form_levels_and_excludes_disabled_forms():
    forms = [dict(form("easy", "R01", "easy"), difficulty="easy"),
             dict(form("normal", "R01", "normal"), difficulty="normal"),
             dict(form("hard", "R01", "hard"), difficulty="hard"),
             dict(form("cold", "W03", "cold"), difficulty="normal", face={"cold": True})]
    unit = dict(words=[dict(id="x", headword="example", word_tier="core", forms=forms)])
    assert selected_level_inventory(unit)["R01"] == dict(low=0, medium=1, high=0)
    assert selected_level_inventory(unit)["W03"]["medium"] == 1
    assert not any(selected_level_inventory(unit, disabled=["normal"])["R01"].values())


def test_reachable_mastery_preserves_valid_progress_when_bank_loses_previous_forms():
    word = dict(id="w", forms=[form("new", "W04", "alternate")])
    unit = dict(words=[word], abilities=list("MFU"))
    history = {"w": {"M": {"level": "P2"}, "F": {"level": "P2"},
                     "U": {"level": "P1", "first_form": "old", "first_variant": ["W04", "first"]}}}
    assert not mastery_inventory(unit)["can_clear"]
    assert mastery_inventory(unit, history=history)["can_clear"]
    history["w"]["U"]["first_variant"] = ["W04", "alternate"]
    assert not mastery_inventory(unit, history=history)["can_clear"]


def test_h01_station_form_uses_two_recordings_and_unambiguous_target(tmp_path, monkeypatch):
    root = tmp_path / "assets" / "h01"
    root.mkdir(parents=True)
    for name, fixture in (("one.wav", "book.wav"), ("two.wav", "apple.wav")):
        (root / name).write_bytes((challenge_bank.STATIC / "assets/voice" / fixture).read_bytes())
    monkeypatch.setattr(challenge_bank, "STATIC", tmp_path)
    word = dict(id="target-word", headword="bear", gloss_zh="熊", word_tier="basic")
    others = [dict(headword=head) for head in ("bare", "apple", "stream", "garden")]
    question = station_form(word, others, ("one.wav", "two.wav"))
    challenge_bank.validate_form(question)
    assert all([item["label"] for item in station if item["id"] == "target"] == ["bear"]
               and "bare" not in [item["label"] for item in station] for station in question["face"]["stations"])
    assert question["face"]["media"]["first"] != question["face"]["media"]["second"]

