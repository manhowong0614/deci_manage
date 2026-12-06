from deci.american_pronunciations import documented_american
from deci.sonar_topics import thematic_matches


def test_documented_american_excludes_stress_variants_and_unknown_phones(tmp_path):
    dataset = tmp_path / "cmudict.dict"
    dataset.write_text(
        "arena AH0 R IY1 N AH0 # source note\n"
        "record R EH1 K ER0 D\n"
        "record(2) R IH0 K AO1 R D\n"
        "unknown AH1 MYSTERY\n"
        "read R IY1 D\n",
        encoding="utf-8",
    )
    assert documented_american(dataset, ["arena", "record", "unknown", "read", "other"], ["read"]) == {
        "arena": ("ə", "r", "i", "n", "ə")
    }


def test_later_topic_index_requires_related_word_pair_not_just_chapter_title():
    lesson = ("sample", "u1")
    assert "情绪与心理" in thematic_matches(lesson, "Unit 2 · Lessons in life", "despair", "distress")
    assert "情绪与心理" not in thematic_matches(lesson, "Unit 2 · Lessons in life", "possession", "pageant")
