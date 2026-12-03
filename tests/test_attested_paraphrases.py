from deci.attested_paraphrases import cue_form, factual_foils, paraphrase_sentence
from deci.challenge_bank import grade, validate_form
from deci.reviewed_form_depth import form_paraphrase, paraphrase_bank
from deci.wordnet_depth import aligned_senses, taxonomy_neighbors
from deci.wordnet_lexical import Concept, Gloss, Sense


def test_definition_substitution_respects_part_of_speech_and_determiner():
    assert paraphrase_sentence("envelope", "n", "a folded paper cover for a letter",
                               "The envelope lay on the desk before dinner.") == (
        "The folded paper cover for a letter lay on the desk before dinner.")
    assert paraphrase_sentence("envelope", "n", "a folded paper cover for a letter",
                               "She brought an envelope to school.") == (
        "She brought a folded paper cover for a letter to school.")
    assert paraphrase_sentence("envelope", "n", "a folded paper cover for a letter",
                               "These envelope labels were printed yesterday.") is None
    assert paraphrase_sentence("consider", "v", "to think about something carefully",
                               "He wanted to consider the risks before acting.") is None
    assert paraphrase_sentence("quiet", "a", "causing little noise",
                               "We found a quiet room next to the library.") is None
    assert not factual_foils("The conductor checks the ticket at least twice.", "ticket")


def test_paraphrase_and_revision_use_actual_sentence_and_two_independent_edits():
    w = dict(id="unit-entry", headword="envelope")
    scenes = [
        dict(original="The envelope lay on the desk before dinner.", glosses=["信封"], translation="晚饭前信封就放在书桌上。",
             draft="The folded paper cover for a letter lay on the desk before dinner."),
        dict(original="She brought an envelope to school for the contest.", glosses=["信封"], translation="她为了比赛带了信封到学校。",
             draft="She brought a folded paper cover for a letter to school for the contest."),
    ]
    reading = cue_form(w, "high", "R07", scenes)
    edits = cue_form(w, "high", "W06", scenes)
    for form in reading, edits:
        validate_form(form)
    assert grade(reading, {"choice_id": "correct"}) == "correct"
    assert grade(reading, {"choice_id": "context-a"}) == "incorrect"
    assert grade(edits, {"fields": {k: v[0] for k, v in edits["answer"]["accepted"].items()}}) == "correct"
    assert grade(edits, {"fields": edits["face"]["fields"]}) == "incorrect"
    assert cue_form(w, "high", "W06", scenes[:1]) is None


def test_wordnet_paths_require_two_actual_edges_through_the_main_concept():
    concepts = {"vehicle": Concept("a device for transport", ()),
                "boat": Concept("a watercraft", ("vehicle",)),
                "ferry": Concept("a boat for carrying passengers", ("boat",)),
                "rock": Concept("stone", ())}
    triple = ("vehicle", "boat", "ferry")
    assert set(taxonomy_neighbors(concepts, concepts)) == {(part, triple) for part in triple}


def test_authored_counterfacts_change_one_detail_and_do_not_change_the_main_word():
    note = paraphrase_bank()["sculpture"]
    assert "at the entrance on Monday" in note["equivalent"]
    assert {s.split(" of a bird ", 1)[1] for s in note["foils"]} == {
        "in the courtyard on Monday.", "at the entrance on Friday.",
    }
    word = dict(id="sculpture-in-u1", headword="sculpture", gloss_zh="雕像")
    assert form_paraphrase(word, note, "high", "R07")["answer"] == {"choices": ["same"]}
    assert form_paraphrase(dict(word, gloss_zh="雕刻"), note, "high", "R07") is None


def test_exact_single_token_definition_cannot_override_two_real_senses():
    one = {"s1": Sense("s1", "still", "a", "silence", ())}
    meanings = {"still": {Gloss("a", frozenset({"安静的"}), "silent")}}
    defs = {"silence": Concept("silent", ()), "also-silent": Concept("silent", ())}
    assert aligned_senses(one, defs, meanings) == {"s1": ["安静的"]}
    assert not aligned_senses({**one, "s2": Sense("s2", "still", "a", "also-silent", ())}, defs, meanings)
