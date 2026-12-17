"""Coverage requires a distinct verified example of the right textbook sense."""
from collections import Counter

import pytest

from tools.audit_course_release import check_formal_pool
from tools.course_quality_goals import metrics, outcomes, priorities, traceable


def test_release_requires_every_reference_to_be_confirmed_and_unchanged():
    index = {'one': dict(kind='target', en='light', zh='灯')}
    question = dict(references=[dict(id='one', line='light', clue='灯')])
    lesson = dict(id='lesson')
    assert check_formal_pool(index, {'maze':[question]}, lesson)==1
    for invalid in ({'radio':[question]}, {'maze':[dict(question, extension=True)]},
                    {'maze':[dict(references=[])]}, {'maze':[dict(references=[
                        *question['references'],dict(id='one',line='light',clue='轻的')])]}):
        with pytest.raises(ValueError):
            check_formal_pool(index, invalid, lesson)
    for stale in ({}, {'one':dict(index['one'], extension=True)}):
        with pytest.raises(ValueError):
            check_formal_pool(stale, {'maze':[question]}, lesson)


def test_page_hash_range_text_and_appendix_unit_are_independently_checked():
    row = dict(source='abc', page=2, unit='book/u02', en='Take a seat.')
    page = dict(unit=None, source='abc', parts=['a scan'], unit_quotes={'book/u02':['Take a seat.']})
    valid = lambda r: traceable(r,{2:page},'abc',2)
    assert valid(row)
    for change in [dict(page=1),dict(source='wrong'),dict(unit='book/u03'),dict(en='Take a bus.')]:
        assert not valid(dict(row, **change))
    assert not traceable(row,{2:page},'abc',1)
    page.update(unit_quotes={},native_text='Take a seat. How are you?')
    assert valid(row)
    assert not valid(dict(row,en='ake a seat.'))


def test_coverage_never_pools_across_books_or_counts_duplicate_contexts():
    core = {k:dict(en='light', edition=k, senses=['灯','轻的']) for k in ('a','b')}
    pairs = [('a',1,'Turn on the light.'),('a',1,'Turn on the LIGHT!')]
    totals,gaps = metrics(core,pairs,minimum_books=2)
    assert totals['covered']==1 and totals['core']==2 and totals['two_examples']==0
    assert totals['all_senses']==0 and totals['bound_senses']==1
    assert [(g['target'],g['missing_senses']) for g in gaps]==[('b',[1,2]),('a',[2])]
    totals,gaps = metrics(core,[*pairs,('a',2,'The box is light.')],minimum_books=2)
    assert totals['all_senses']==totals['two_examples']==1
    assert len(gaps)==1 and gaps[0]['target']=='b'
    with pytest.raises(ValueError):
        metrics(core,[('a',3,'Invalid sense.')])


def test_priorities_can_override_frequency_and_empty_denominators_cannot_pass(tmp_path):
    file = tmp_path/'priorities.tsv'
    file.write_text('frequent\ta\nfocus\tb\n',encoding='utf8')
    core = {k:dict(en='light', edition=k, senses=['灯','轻的']) for k in ('a','b')}
    totals,_ = metrics(core,[],priorities(file))
    assert totals['priority']==totals['polysemous']==1
    assert not any(v for k,v in outcomes(Counter()).items() if k!='confirmed')
    assert outcomes(Counter(core=10,covered=9))['core']
    assert not outcomes(Counter(core=1000,covered=899))['core']
    file.write_text('frequent\ta\nfocus\tunknown\n',encoding='utf8')
    with pytest.raises(ValueError):
        metrics(core,[],priorities(file))
