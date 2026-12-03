from copy import deepcopy

import pytest

from deci.challenge_bank import DIFFICULTIES, grade
from deci.challenge_release import playable_inventory, require_coverage, verify
from deci.challenge_textbooks import compose, merge_expansion


def word(id, head, meaning, pos="n."):
    return dict(
        entry_id=id,
        headword=head,
        gloss_zh=meaning,
        pos=pos,
        card={},
        record_status="glossary_only",
        allow_spelling=True,
        accepted_spellings=[head],
    )


def test_attested_collocations_writing_context_and_adverb_formation():
    rows = [
        word("a", "make progress", "取得进展"),
        word("b", "direct", "直接的；指挥", "adj."),
        word("c", "slow", "慢的；缓慢", "adj."),
    ]
    refs = {"direct": {"b": {"直接的", "指挥"}}, "slow": {"c": {"缓慢"}}}
    examples = {"b": [("She will direct the school play this year.", "她今年将指挥学校的演出。")]}
    evidence = {"cognates": {"c": [("slowly", "缓慢地", "adv."), ("slowest", "最慢", "adv.")]}}
    pack = compose("book", "unit", rows, refs, examples, material=evidence)
    verify(pack)
    by_word = {w["id"]: w["forms"] for w in pack["words"]}
    for level in DIFFICULTIES:
        keyed = {(f["game"], f["difficulty"]): f for f in by_word["b"] if f["game"] in {"W05", "R05"}}
        fit = keyed["R05", level]
        assert grade(fit, {"fields": {"meaning": "m", "evidence": "e"}}) == "correct"
        model = keyed["W05", level]
        assert grade(model, {"text": "She will direct the school play this year."}) == "correct"
        assert grade(model, {"text": "She will direct a play at school this year."}) == "pending_review"
        cold, instant = sorted(
            (f for f in by_word["a"] if f["game"] == "W03" and f["difficulty"] == level),
            key=lambda f: not f["face"].get("cold", False),
        )
        assert "choices" not in cold["face"] and grade(cold, {"text": "make progress"}) == "correct"
        assert grade(instant, {"text": "make progress"}) == "correct"
        r08 = next(f for f in by_word["c"] if f["game"] == "R08" and f["difficulty"] == level)
        assert grade(r08, {"fields": {"affix": "ly", "meaning": "adv"}}) == "correct"


def test_expansion_retains_old_forms_and_coverage_does_not_count_disabled_questions():
    rows = [word("a", "make progress", "取得进展")]
    candidate = compose("b", "u", rows, {}, {})
    before = deepcopy(candidate)
    retained = next(f for f in before["words"][0]["forms"] if f["game"] == "R01")
    retained["feedback"] = "既有审校反馈"
    before["words"][0]["word_tier"] = "stretch"
    before["words"][0]["forms"] = [retained]
    merged = merge_expansion(before, candidate)
    assert merged["words"][0]["word_tier"] == "stretch" and merged["words"][0]["forms"][0] == retained
    assert any(f["game"] == "W03" for f in merged["words"][0]["forms"])
    assert playable_inventory(before, [retained["id"]])["R01"] == dict.fromkeys(DIFFICULTIES, 0)
    with pytest.raises(ValueError, match="H01"):
        require_coverage("b", "u", merged)
