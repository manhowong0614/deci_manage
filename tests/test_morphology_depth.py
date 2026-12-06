from deci.challenge_bank import grade, validate_form
from deci.morphology_depth import examples_for, marked_form, plural, question, reviewed


def row(word, zh, pos):
    return dict(entry_id=word, headword=word, gloss_zh=zh, pos=pos)


def test_r04_nominal_track_keeps_textbook_word_and_requires_plural_evidence():
    main = row("princess", "公主", "n.")
    kinds = list(examples_for(main, reviewed(), {}, {}))
    assert len(kinds) == 1
    f = question(main, "high", *kinds[0], [main, row("king", "国王", "n."), row("prince", "王子", "n.")])
    validate_form(f)
    assert grade(f, {"fields": {"position": "target", "lemma": "lemma", "form": "plural"}}) == "correct"
    assert grade(f, {"fields": {"position": "target", "lemma": "lemma", "form": "possessive"}}) == "incorrect"
    assert not list(examples_for(row("princess", "公主", "adj."), reviewed(), {}, {}))
    assert not list(examples_for(row("port", "端口", "n."), reviewed(), {}, {}))
    assert not marked_form("princess", "plural", "princesses", "The princesses travelled to a coastal town.")
    assert plural("quiz") == "quizzes"


def test_r04_comparative_cannot_substitute_another_adjective_or_discard_context():
    assert marked_form("bright", "comparative", "brighter", "This room is brighter than that room.")
    assert not marked_form("bright", "comparative", "darker", "This room is darker than that room.")
    assert not marked_form("bright", "comparative", "brighter", "They bought the brighter lamp yesterday.")
