from deci.challenge_bank import grade, validate_form
from deci.challenge_extensions import word_senses
from deci.reviewed_form_depth import (families, form_context, form_family, form_inflection,
                                      form_paraphrase, paraphrase_bank, paraphrase_scene_pair, reviewed_inflections)
import pytest


def word(head, text, tier="basic"):
    return dict(id=head, headword=head, gloss_zh=text, word_tier=tier, forms=[])


def test_family_takes_one_real_derivation_and_identifies_the_auxiliary_word():
    main = word("responsible", "对一件事负有责任的；做事可靠的", "stretch")
    case = families()["responsible"][0]
    assert case[1].head == "responsibly"
    form = form_family(main, case, "high", word_senses([main]))
    validate_form(form)
    assert grade(form, {"fields": {"affix": "affix", "meaning": "purpose"}}) == "correct"
    assert grade(form, {"fields": {"affix": "a0", "meaning": "purpose"}}) == "incorrect"
    assert form["support_words"][0]["headword"] == "responsibly"


def test_curated_inflection_keeps_sentence_attribution_and_frozen_form_scope():
    main = word("accumulate", "积累", "stretch")
    row = dict(entry_id="accumulate", headword="accumulate", pos="v.")
    example = reviewed_inflections()["accumulate"][0]
    form = form_inflection(row, main, "high", example, [row], word_senses([main]))
    validate_form(form)
    assert "审校编写例句" in form["feedback"] and "accumulated" in form["face"]["context"]
    assert grade(form, {"fields": {"position": "target", "lemma": "lemma", "form": "past"}}) == "correct"
    assert {r["headword"] for r in form["support_words"]} == {"increase", "settle"}


def test_context_item_requires_both_actual_textbook_senses():
    assert form_context(word("shadow", "阴影"), "low") is None
    form = form_context(word("shadow", "坏影响，阴影"), "low")
    validate_form(form)
    assert grade(form, {"fields": {"meaning": "shape", "evidence": "light"}}) == "correct"
    assert grade(form, {"fields": {"meaning": "shape", "evidence": "time"}}) == "incorrect"


def test_paraphrase_keeps_meaning_and_edits_both_independent_sentences():
    word_ = word("volunteer", "自愿；志愿；志愿者", "stretch")
    note = paraphrase_bank()["volunteer"]
    article = form_paraphrase(word_, note, "high", "R07")
    edit = form_paraphrase(word_, note, "high", "W06")
    for f in (article, edit):
        validate_form(f)
    assert grade(article, {"choice_id": "same"}) == "correct"
    assert grade(article, {"choice_id": "changed-0"}) == "incorrect"
    assert grade(edit, {"fields": {k: v[0] for k, v in edit["answer"]["accepted"].items()}}) == "correct"
    assert grade(edit, {"fields": edit["face"]["fields"]}) == "incorrect"
    assert form_paraphrase(word("volunteer", "自愿参加", "stretch"), note, "high", "W06") is None


def test_paraphrase_templates_keep_the_context_and_require_a_verified_textbook_sense():
    draft, approved = paraphrase_scene_pair("The match took place {immediately} after lunch.", "at once", "immediately")
    assert draft == "The match took place at once after lunch."
    assert approved == "The match took place immediately after lunch."
    with pytest.raises(ValueError, match="明确"):
        paraphrase_scene_pair("I met {the bride} outside.", "the woman getting married", "bridegroom")
    note = paraphrase_bank()["nationality"]
    assert form_paraphrase(word("nationality", "民族", "stretch"), note, "high", "R07") is None
    revised = form_paraphrase(word("nationality", "国籍；民族", "stretch"), note, "high", "W06")
    validate_form(revised)
    assert grade(revised, {"fields": {k: v[0] for k, v in revised["answer"]["accepted"].items()}}) == "correct"
