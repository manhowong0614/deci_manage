import pytest

from deci.challenge_bank import grade, validate_form
from deci.challenge_extensions import verify_support
from deci.context_level_depth import (double_context, evidence_form, reviewed_evidence, reviewed_examples,
                                      reviewed_phrase_families)
from deci.reviewed_form_depth import form_family
from deci.seven_games import visual_vocab
from deci.visual_level_depth import truthful_neighbors


def word(head, gloss):
    return dict(id="formal-unit-word", headword=head, gloss_zh=gloss, word_tier="stretch", forms=[])


def test_high_context_uses_two_distinct_bilingual_scenes_and_grades_both():
    example = reviewed_examples()["responsibility"][0][1]
    target = word("responsibility", "责任")
    proof = double_context(target, example)
    validate_form(proof)
    assert proof["difficulty"] == "hard"
    assert "审校编写" in proof["feedback"]
    correct = [answers[0] for answers in proof["answer"]["scenes"]]
    assert grade(proof, {"scenes": correct}) == "correct"
    wrong = [correct[0], dict(correct[1], **{"2": "foil"})]
    assert grade(proof, {"scenes": wrong}) == "incorrect"
    with pytest.raises(ValueError, match="两个独立场景"):
        double_context(target, (example[0], example[0]))
    with pytest.raises(ValueError, match="完整主考词"):
        double_context(target, (example[0], ("The library opened again after the unexpected storm.", "图书馆在突如其来的暴风雨后重新开放。")))


def test_evidence_requires_correct_textbook_sense_and_an_actual_explanatory_span():
    note = reviewed_evidence()["work out"][0]
    assert evidence_form(word("work out", "算出答案"), "high", note) is None
    form = evidence_form(word("work out", "做运动；算出答案"), "high", note)
    validate_form(form)
    assert all(opt["label"] in form["face"]["context"] for opt in form["face"]["fields"]["evidence"])
    assert grade(form, {"fields": {"meaning": "correct", "evidence": "proof"}}) == "correct"
    assert grade(form, {"fields": {"meaning": "correct", "evidence": "side-a"}}) == "incorrect"


def test_phrase_family_grades_only_formal_phrase_and_attributes_auxiliaries():
    formal = word("keep silent", "保持安静")
    _, pair, sentence = reviewed_phrase_families()["keep silent"][0]
    f = form_family(formal, pair, "high", {}, "得词审校短语词族表", phrase_context=sentence)
    validate_form(f)
    verify_support(f, formal["headword"], {})
    assert formal["headword"] in f["face"]["prompt"]
    assert grade(f, {"fields": {"affix": "affix", "meaning": "purpose"}}) == "correct"
    assert {x["headword"] for x in f["support_words"]} == {"silent", "silently"}
    with pytest.raises(ValueError, match="必须在原句中"):
        form_family(formal, pair, "high", {}, phrase_context="Please wait in the corridor.")


def test_new_visual_families_use_two_independent_same_topic_foils():
    bank = visual_vocab()
    for head in ("helicopter", "air conditioner", "roller skating", "light bulb"):
        concept = bank[head]
        pictures = [concept, *truthful_neighbors(concept, bank, "high")]
        assert len(pictures) == 3
        assert len({p["glyph"] for p in pictures}) == len({p["trait"] for p in pictures}) == 3
        assert len({p["group"] for p in pictures}) == 1
