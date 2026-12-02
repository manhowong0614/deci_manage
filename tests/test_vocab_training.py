from datetime import date

from deyan.vocab_training import act_on_round, cue_for, load_round, round_view
from deyan.vocabulary import Card, spelling


def test_context_requires_one_real_target_and_accepts_variants():
    no_target = Card('1','cat','猫',spellings=('cat',),examples=(('I saw cats today.',''),))
    repeated = Card('1','cat','猫',spellings=('cat',),examples=(('The cat watched another cat.',''),))
    full = Card('2','check in','登记',spellings=('check in',),examples=(('Please check in at the front desk.',''),))
    assert cue_for(no_target) is None and cue_for(repeated) is None
    assert cue_for(full)==('Please ',' at the front desk.','check in')


def test_due_review_is_first_and_deferral_does_not_trap_student():
    cards = [Card('new','bell','铃',spellings=('bell',)), Card('due','colour','颜色',spellings=('colour','color'))]
    day = date(2026,11,30)
    states = load_round(cards, {'due':dict(phase='done',level=2,due='2026-11-29')},day)

    def change(action, **payload):
        before = round_view(cards,states,day)
        assert act_on_round(cards,states,day,dict(action=action,id=before['id'],revision=before['revision'],**payload),spelling) is not None
        return round_view(cards,states,day)

    before = round_view(cards,states,day)
    assert before['id']=='due' and before['phase']=='recall'
    assert change('later')['id']=='new'
    assert change('quick')['id']=='due'
    assert change('later')['id']=='new'
    end = change('answer',answer='bell')
    assert end['phase']=='done' and end['practise']==end['independent']==1
    assert states['due']['due']=='2026-12-01' and states['due']['level']==0
