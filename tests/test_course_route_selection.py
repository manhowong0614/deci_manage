from random import Random

from deci.course_route_selection import coverage, question_key, remember, select, selection_summary


def catalog():
    entries=[('cat','猫'),('dog','狗'),('bird','鸟'),('book','书'),('duck','鸭'),('pink','粉色'),('red','红色')]
    return dict(match=[dict(kind='match',line=en,clue=zh) for en,zh in entries],
                spell=[dict(kind='spell',answer=en,clue=zh) for en,zh in entries],
                phrase=[dict(kind='phrase',line='a red book',clue='一本红书'),dict(kind='phrase',line='a pink book',clue='一本粉色的书')],
                sentence=[dict(kind='sentence',line='I see a bird.',clue='我看见一只鸟。'),
                          dict(kind='sentence',line='I see a duck.',clue='我看见一只鸭。')])


def note(q,due,last=1):
    return question_key(q),dict(tries=1,last=last,due=due)


def test_plan_repairs_wrong_ability_but_uses_remaining_slots_for_unseen_items():
    bank=catalog()
    wrong_spelling=bank['spell'][0]
    wrong_recognition=bank['match'][1]
    old_phrase=bank['phrase'][0]
    history=dict([note(wrong_spelling,True),note(wrong_recognition,True),note(old_phrase,False),note(bank['match'][0],False)])
    chosen,eligible=select(bank,history,Random(171))
    assert [q['kind'] for q in chosen]==['match','match','spell','spell','phrase','sentence']
    ids={q['key'] for q in chosen}
    assert {question_key(wrong_recognition),question_key(wrong_spelling)} <= ids
    assert question_key(bank['match'][0]) not in ids
    assert question_key(old_phrase) not in ids
    assert selection_summary(chosen,history)==dict(new=4,remedial=2,revisit=0)
    totals=coverage(eligible,history)
    assert totals['seen']==4 and totals['total']==18
    assert totals['skills']['spell']==dict(seen=1,total=7)
    assert totals['skills']['match']==dict(seen=2,total=7)


def test_older_unresolved_error_rotates_without_filling_new_slots_with_repeats():
    bank=catalog()
    cat,dog=bank['spell'][:2]
    records=dict([note(cat,True,last=4),note(dog,True,last=2)])
    chosen,_=select(bank,records,Random(3))
    assert {q['key'] for q in chosen}&records.keys()=={question_key(dog)}
    assert selection_summary(chosen,records)['new']==5


def test_same_word_pending_in_both_abilities_is_not_shown_as_the_spelling_answer():
    bank=catalog()
    match_cat=question_key(bank['match'][0]);spell_cat=question_key(bank['spell'][0])
    records=dict([note(bank['match'][0],True,last=4),note(bank['spell'][0],True,last=1)])
    chosen,_=select(bank,records,Random(1))
    assert {q['key'] for q in chosen}&{match_cat,spell_cat}=={spell_cat}
    assert records[match_cat]['due']  # Not selected is not the same as repaired.


def test_coverage_omits_items_that_cannot_be_combined_in_a_legal_round():
    bank=catalog()
    bank['spell']=bank['spell'][:2]
    _,eligible=select(bank,{},Random(4))
    assert question_key(bank['match'][0]) not in eligible['match']
    assert question_key(bank['match'][1]) not in eligible['match']
    assert len(eligible['match'])==5


def test_contextual_blueprint_does_not_need_the_primary_school_match_board():
    bank=catalog()
    bank['match']=[]
    chosen,eligible=select(bank,{},Random(4),counts=dict(match=0,spell=1,phrase=1,sentence=2))
    assert [q['kind'] for q in chosen]==['spell','phrase','sentence','sentence']
    assert eligible['match']==[]


def test_legacy_round_merges_once_and_only_a_later_first_correct_repairs_pending():
    bank=catalog()
    progress={}
    q1,q2,q3=bank['spell'][:3]
    old=dict(lesson=dict(id='l1'),questions=[dict(**q1,first=False,done=True),dict(**q2,first=None,done=False)])
    remember(progress,old);remember(progress,old)
    history=progress['history']['l1']
    assert history['attempts']==1 and history['records']=={question_key(q1):dict(tries=1,last=1,due=True)}
    remember(progress,dict(lesson=dict(id='l1'),questions=[dict(**q1,first=True,done=True),dict(**q3,first=False,done=True)]))
    assert history['records'][question_key(q1)]==dict(tries=2,last=2,due=False)
    assert history['records'][question_key(q3)]==dict(tries=1,last=2,due=True)
