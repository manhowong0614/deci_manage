import pytest

from deci.challenge_bank import grade, validate_form
from deci.challenge import board_for, handle_board
from deci.challenge_extensions import verify_support, word_senses
from deci.lexical_level_depth import form_for, index_relations, opposite_foils, relation_bank
from deci.wordnet_lexical import Concept, Gloss, Sense, definition_match, tuples_for_chain


def w(head, gloss, tier, id=None):
    return dict(id=id or head, headword=head, gloss_zh=gloss, word_tier=tier, forms=[])


def test_authored_topic_bank_has_valid_independent_contrasts():
    entries = list(relation_bank())
    index = index_relations(entries)
    assert index["R09", "campus"] and index["R06", "affect"] and index["R03", "visible"]
    word = w("affect", "影响", "stretch")
    r = index["R06", "affect"][0]
    form = form_for(word, r, "high", word_senses([word]))
    validate_form(form)
    assert r.frames[-2] in form["face"]["prompt"] and r.frames[0] not in form["face"]["prompt"]
    assert grade(form, {"fields": {"first": "a", "second": "b"}}) == "correct"
    assert grade(form, {"fields": {"first": "b", "second": "a"}}) == "incorrect"
    assert form["support_words"][0]["headword"] == "effect"


def test_concept_chain_keeps_main_word_and_support_keeps_its_source():
    word = w("campus", "校园", "basic")
    local = [word, w("place", "场所", "basic")]
    r = index_relations(relation_bank())["R09", "campus"][0]
    form = form_for(word, r, "low", word_senses(local))
    validate_form(form)
    assert grade(form, {"ids": ["a", "b", "c"]}) == "correct"
    assert grade(form, {"ids": ["c", "b", "a"]}) == "incorrect"
    assert {s["headword"] for s in form["support_words"]} == {"educational site"}
    assert all(s["source"] and s["gloss_zh"] for s in form["support_words"])
    verify_support(form, "campus", word_senses(local))
    with pytest.raises(ValueError, match="义项"):
        form_for(w("campus", "公司园区", "basic"), r, "low", {})
    with pytest.raises(ValueError, match="档位"):
        form_for(word, r, "medium", {})


def test_antonym_distractors_do_not_include_another_recorded_answer():
    target = w("visible", "看得见的", "stretch")
    local = [target, *[w(x, "教材释义", "basic") for x in ("clear", "dark", "stable", "unseen", "invisible")]]
    r = index_relations(relation_bank())["R03", "visible"][0]
    foils = opposite_foils(target, r, local, {"visible": {"unseen", "invisible"}}, "high")
    assert set(foils) == {"clear", "dark", "stable"}
    form = form_for(target, r, "high", word_senses(local), foils)
    validate_form(form)
    item = dict(status="open", form=form)
    cards = board_for([item], "frozen-round")
    by_label = {c["label"]: c["id"] for c in cards}
    _, verdict = handle_board(dict(items=[item], cards=cards, game="R03", source="unit"),
                              {"ids": [by_label["invisible"], by_label["visible"]]})
    assert verdict == "correct"


def test_wordnet_alignment_rejects_ambiguous_or_wrong_part_of_speech():
    land = Sense("land-id", "bank", "n", "land", ())
    money = Sense("money-id", "bank", "n", "finance", ())
    concepts = {
        "land": Concept("sloping land beside a body of water", ()),
        "finance": Concept("financial institution accepting deposits and lending money", ()),
    }
    gloss = Gloss("n", frozenset({"银行"}), "financial institution accepting deposits and lending money")
    assert definition_match(gloss, [land, money], concepts) == money
    ambiguous = concepts | {"land": concepts["finance"]}
    assert definition_match(gloss, [land, money], ambiguous) is None
    assert definition_match(Gloss("v", gloss.chinese, gloss.english), [land, money], concepts) is None


def test_wordnet_concept_chain_must_have_both_actual_hypernym_edges():
    graph = {
        "animal": Concept("living organism", ()),
        "bird": Concept("feathered animal", ("animal",)),
        "owl": Concept("nocturnal bird", ("bird",)),
        "wing": Concept("part used for flight", ()),
    }
    compiled = {name: [Sense(name, name, "n", name, ())] for name in graph}
    paths = [tuple(x.head for x in p) for p in tuples_for_chain(graph, compiled, set(graph))]
    assert paths == [("animal", "bird", "owl")]
