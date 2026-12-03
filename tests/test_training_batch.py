from copy import deepcopy

import pytest

from deci.challenge_extensions import word_senses
from deci.challenge_release import selected_level_inventory
from deci.lexical_level_depth import form_for, index_relations, relation_bank
from deci.seven_games import anchor
from deci.training_batch import prepare


def inputs():
    word = dict(id="formal-campus", headword="campus", gloss_zh="校园", word_tier="basic", forms=[])
    unit = dict(book_id="book", unit_id="u1", version="active", reviewed=True, words=[word])
    chain = index_relations(relation_bank())["R09", "campus"][0]
    task = form_for(word, chain, "low", word_senses([word]))
    row = dict(word=anchor(word), game="R09", level="low", form=task)
    pack = dict(format="textbook-lexical-depth-1", units=[dict(book_id="book", unit_id="u1", rows=[row])])
    return {("book", "u1"): unit}, pack


def test_training_batch_merges_verified_slots_once_and_skips_an_already_open_slot():
    editions, pack = inputs()
    grouped, preview = prepare(editions, {}, [pack, deepcopy(pack)])
    assert grouped and len(preview[0]["rows"]) == 1
    assert selected_level_inventory(editions["book", "u1"])["R09"]["low"] == 1
    again, details = prepare(editions, {}, [pack])
    assert not again and not details


def test_training_batch_rejects_changed_curricular_identity_and_level_before_release():
    editions, pack = inputs()
    pack["units"][0]["rows"][0]["word"]["gloss_zh"] = "园区"
    with pytest.raises(ValueError, match="主考词"):
        prepare(editions, {}, [pack])
    editions, pack = inputs()
    pack["units"][0]["rows"][0]["level"] = "medium"
    with pytest.raises(ValueError, match="难度"):
        prepare(editions, {}, [pack])
