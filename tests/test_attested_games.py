from deci.challenge_bank import grade, validate_form
from deci.challenge_inflections import derive_form, inflections
from deci.h05_audio import scenes
from deci.challenge_textbooks import make_form


def word(id, headword, tier):
    return dict(id=id, headword=headword, word_tier=tier)


def test_h05_real_instructions_follow_the_selected_card_shape_and_position():
    words = [word("a", "camera", "basic"), word("b", "village", "core"), word("c", "advertise", "stretch")]
    plans = scenes(words)
    assert [q["difficulty"] for q in plans] == ["easy", "normal", "hard"]
    assert [q["target_id"] for q in plans] == ["a", "b", "c"]
    assert "Then put the card marked advertise" in plans[-1]["sentence"]
    for q in plans:
        face = dict(q["face"], media=dict(prompt="/deci/static/assets/voice/book.wav"))
        question = make_form(q["target_id"], "H05", q["difficulty"], "test", face, q["answer"], q["feedback"])
        validate_form(question)
        exact = q["answer"]["combinations"][0]
        assert grade(question, {"fields": exact}) == "correct"
        wrong = dict(exact, reference=next(x["id"] for x in face["fields"]["reference"] if x["id"] != exact["reference"]))
        assert grade(question, {"fields": wrong}) == "incorrect"
        # Students get the command through audio, not a transcript containing the correct combination.
        assert q["sentence"] not in face["context"] and q["sentence"] not in face["prompt"]


def test_r04_uses_the_attested_inflected_token_not_the_lemma_or_a_derived_noun():
    rows = [dict(entry_id=x, headword=x, pos="vt.") for x in ("take", "fold", "cut", "send")]
    q = derive_form(rows[0], "hard", "She took the old map out of the drawer.", "她从抽屉里取出旧地图。", rows)
    validate_form(q)
    assert q["face"]["context"] == "She took the old map out of the drawer."
    assert ("took" in {x["label"] for x in q["face"]["fields"]["position"]})
    assert grade(q, dict(fields=dict(position="target", lemma="lemma", form="past"))) == "correct"
    assert grade(q, dict(fields=dict(position="target", lemma="lemma", form="third"))) == "incorrect"
    assert derive_form(rows[0], "easy", "She will take the map to school tomorrow.", "她明天会把地图带去学校。", rows) is None
    assert derive_form(rows[0], "easy", "The photo shows two different takers here.", "照片上显示了两个不同的人。", rows) is None
    assert inflections("study")["studies"] == "third"
    assert inflections("plan")["planning"] == "ing"

