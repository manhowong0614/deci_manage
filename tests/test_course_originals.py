"""Check source locations, independent decisions and fallback limits."""
import json

import pytest

from deci import course_originals
from deci.course_originals import decision_hash, fingerprint, originals
from tools.review_textbooks import examples, has_source_line, make_item
from tools.draft_textbook_translations import flags
from tools.textbook_evidence import contexts, parse_glossary, pattern


def test_unit_headers_plural_compounds_and_duplicate_text():
    assert parse_glossary('file /fail/ n.档案，文件 78 UNIT6')==[dict(pos='n.',zh='档案，文件')]
    assert parse_glossary('onion n. 洋葱（头） 14 UNIT 2')==[dict(pos='n.',zh='洋葱（头）')]
    assert pattern('monarch butterfly').search('Many monarch butterflies migrate.')[0]=='monarch butterflies'
    assert 'ocr' in flags('My name is My name is Tom.','我叫汤姆。','single_block')
    assert 'instruction' in flags('Self-assessment I can name some plants.','我能说出一些植物名称。','single_block')


def test_reading_wraps_dialogue_turns_and_noise_stay_separate():
    block = "Tom: We need water.\nLily: I water the\nflowers every day.\nTom: Thank you!"
    assert list(contexts(block,10))==['We need water.', 'I water the flowers every day.', 'Thank you!']
    for text in ('I need .','Read the passage.','The the water is clear.', 'I can see the'):
        assert not list(contexts(text,12))


def test_second_pass_preserves_first_location_and_notes_need_the_named_unit():
    item = make_item('e','p','w','target','e/u01',2,dict(en='water',senses=[dict(zh='水')]),None)
    items = {'w':item}
    page = dict(section='unit',unit='e/u01',source='p',evidence='p1',parts=[''])
    note = dict(page,section='notes',unit=None,unit_quotes={'e/u01':['I like water.'],
                                                          'e/u02':['We drink water.']})
    pages = {1:dict(page,blocks=['Ann: We need water. Tom: Drink water.']),
             2:dict(page,parts=['We need water.']),3:note}
    bindings = examples('e','p',pages,items,10)
    assert len(bindings)==3
    assert {json.loads(r['payload_json'])['en']:r['file_page'] for r in items.values()
            if r['state']=='pending'}=={'We need water.':2,'Drink water.':1,'I like water.':3}
    assert all(b['state']=='pending' for b in bindings)
    assert has_source_line(note,'e/u01','I like water.')
    assert not has_source_line(note,'e/u01','We drink water.')


def test_original_identity_sense_form_and_bilingual_content():
    item = dict(en='red',kind='target',fingerprint='word',senses=['红色','红色的'])
    for author,reviewer in [('test',' Test '),('test','ＴＥＳＴ'),('author','')]:
        with pytest.raises(ValueError):
            decision_hash('fp',author,reviewer,'Checked','audio')
    for n,en,zh in [(0,'A red flag.','一面红旗。'),(3,'A red flag.','一面红旗。'),
                    (1,'I am tired.','我累了。'),(1,'A red flag.','')]:
        with pytest.raises(ValueError):
            fingerprint(item,n,en,zh,'writer')


def test_original_is_hidden_when_changed_unvoiced_or_redundant(monkeypatch):
    item = dict(kind='target',en='red',fingerprint='word',senses=['红色','红色的'])
    en,zh = 'My pen is red.','我的钢笔是红色的。'
    fp = fingerprint(item,2,en,zh,'writer')
    proof = decision_hash(fp,'writer','reader','Checked','voice')
    record = ['word',2,en,zh,'writer',fp,'reader','Checked','voice',proof]
    index = dict(word=item,a=dict(en='A red hat.'),b=dict(en='A red bag.'),c=dict(en='My pen is RED!'))
    monkeypatch.setattr(course_originals,'approved',lambda *args:index)

    class Connection:
        def execute(self,sql,params):
            assert "o.state='approved'" in sql
            return [self.record]

    conn = Connection()
    conn.record = record
    pairs = [('word','a','red',2),('word','b','red',2)]
    assert not originals(conn,'ed',pairs)
    assert not originals(conn,'ed',[('word','c','red',2)])
    result = originals(conn,'ed',pairs[:1])
    assert len(result)==1 and result[0]['sense_no']==2 and result[0]['form']=='red'
    for i,value in enumerate(['word',1,'Red is nice.','改动。','reader','stale','writer','',None,'stale']):
        if i:
            conn.record = record.copy()
            conn.record[i] = value
            assert not originals(conn,'ed',[])
    conn.record = record
    item['fingerprint'] = 'new'
    assert not originals(conn,'ed',[])
