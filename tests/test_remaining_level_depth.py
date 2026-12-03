from pathlib import Path

import pytest

from deci.challenge_bank import grade, validate_form
from deci.cognate_level_depth import relation
from deci.editorial_tail import form_for as write_form
from deci.h01_level_depth import check_foils, documented_sound, sounds, topic_option
from deci.h03_level_depth import PHRASE_ORIGIN, phrase_reviews, rhythm_form
from deci.phrase_inflection import combine_examples, forms_for, phrase_variants
from deci.reviewed_form_depth import context_meaning, paraphrase_bank
from deci.sonar_topics import TopicFoilBank, thematic_matches, themes


def sample(head, gloss, tier="stretch"):
    return dict(id=head, headword=head, gloss_zh=gloss, word_tier=tier, forms=[])


def test_reviewed_water_conservation_topic_is_scoped_to_the_formal_unit():
    title = "Unit 2 · Making a difference"
    key = "she-2020-hs-en-selective-compulsory-1", "u2"
    assert thematic_matches(key, title, "conserve", "convert") == {"自然与环境"}
    assert not thematic_matches(key, title, "conserve", "conceive")
    assert not thematic_matches(("another-book", "u2"), title, "conserve", "convert")


def test_near_sound_phrases_need_one_complete_documented_pronunciation():
    assert documented_sound("keep it", {"/kip ɪt/"}) == sounds({"/kip ɪt/"})
    assert documented_sound("keep it", {"/kip/"}) is None
    assert documented_sound("keep it", {"/kip/", "/kip ɪt/"}) is None


def test_near_sound_support_must_have_traceable_same_theme_and_not_replace_the_lesson_word():
    a, b, c = ("first", "u1"), ("other", "u1"), ("different", "u1")
    book = lambda name, unit: dict(name=name, stage="senior", units=[dict(id="u1", name=unit)])
    books = {"first": book("First Book", "Unit 1 · School Life"),
             "other": book("Second Book", "Welcome Unit"),
             "different": book("Science", "Unit 1 · Wildlife Protection")}
    main = sample("confidence", "自信")
    local = sample("confident", "自信的", "core")
    close = sample("conference", "会议", "core")
    wrong_source = sample("competence", "胜任", "core")
    eds = {a: {"words": [main, local]}, b: {"words": [close]}, c: {"words": [wrong_source]}}
    phones = {k: sounds({phonetic}) for k, phonetic in {
        "confidence": "'kɑnfɪdəns", "confident": "'kɑnfɪdənt", "conference": "'kɑnfərəns", "competence": "'kɑnfɪtəns",
    }.items()}
    assert themes("School Life") == themes("Welcome Unit")
    found = topic_option(a, "stretch", "high", [main, local], phones, {"confidence", "confident"},
                         TopicFoilBank(eds, books, phones))
    assert found["word"]["id"] == main["id"]
    assert found["topic_foils"][0]["book"] == "other"
    assert "competence" not in {w["headword"] for w in found["foils"]}
    check_foils(eds, a, found, books)
    found["topic_foils"][0]["book"] = "different"
    with pytest.raises(ValueError, match="同学段、同题材"):
        check_foils(eds, a, found, books)


def test_rhythm_at_high_level_keeps_the_entire_current_unit_expression():
    phrase, focus, count, stress = phrase_reviews()["pep-2019-hs-en-compulsory-1", "u3"]
    main = sample(phrase, "树立榜样")
    form = rhythm_form(dict(word=main, syllables=count, stress=stress,
                            origin=PHRASE_ORIGIN, focus=focus), "/review.wav")
    assert "set an example" in form["face"]["prompt"] and "第 3 个词" in form["face"]["prompt"]
    assert "example" in form["feedback"] and "第 2 个" in form["feedback"]
    assert grade(form, {"choice_id": "hit"}) == "correct"


def test_hard_spelling_is_a_whole_reviewed_textbook_phrase():
    main = sample("credit card", "信用卡")
    case = dict(task="信用卡", accepted=["credit card"])
    form = write_form(case, main, "W01", Path("."))
    validate_form(form)
    assert "mask" not in form["face"] and "credit" not in form["face"]["prompt"]
    assert grade(form, {"text": "Credit Card"}) == "correct"
    assert grade(form, {"text": "credit cart"}) == "incorrect"


def test_dictionary_family_needs_a_scope_matching_bilingual_sense():
    assert relation("active", "活跃的", "a", "actively", "活跃地", "r")
    assert relation("late", "迟到的", "a", "lately", "最近", "r") == []
    assert relation("active", "活跃的", "a", "actively", "活跃地", "v") == []


def test_r04_tracks_whole_phrase_and_does_not_confuse_r02_senses():
    inventory = combine_examples()
    assert "set up" not in phrase_variants("set up")
    word = sample("work out", "做运动；想出解决办法")
    official = [dict(headword="take a trip", pos="v."), dict(headword="carry out", pos="v.")]
    r04 = forms_for(word, inventory["work out"][0], "high", "R04", official, inventory)
    r02 = forms_for(word, inventory["work out"][0], "high", "R02", official, inventory)
    validate_form(r04)
    validate_form(r02)
    assert grade(r04, {"fields": {"position": "changed", "lemma": "base", "form": "past"}}) == "correct"
    assert r02["answer"]["accepted"] == ["想出解决办法"]


def test_reviewed_context_only_accepts_the_textbook_sense_used_in_the_sentence():
    word = sample("nationality", "国籍；民族")
    form = context_meaning(word, paraphrase_bank()["nationality"])
    validate_form(form)
    assert form["answer"]["accepted"] == ["国籍"]
    assert grade(form, {"text": "国籍"}) == "correct"
