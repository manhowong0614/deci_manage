import hashlib
import json

import pytest

from tools.draft_textbook_translations import flags, pending_drafts
from tools.review_textbooks import (BLOCKED, REVIEWED_PASSAGES, check_exercise_contexts, make_item,
                                    preserve_review)
from tools.textbook_evidence import complete_sentence, exercise_page
from tools.draft_glossaries import (amend_ocr, candidates, cell, column_entries, native,
                                    overprinted, proposal, recognized, split_printed_entry)
from tools.prepare_sense_audio import materialize, prescriptions, readings, store_private


@pytest.mark.parametrize('instruction', [
    'Read the summary and correct four factual mistakes.',
    'Find the mistakes and rewrite these sentences.',
    'Decide if these sentences are true (T) or false (F).',
    'Choosethe sentences that describe his opinions.',
    'Read again and write True or False.',
    '听录音，判断正误。',
])
def test_activity_instruction_can_be_outside_the_sentence_block(instruction):
    assert exercise_page([instruction, 'This is an ordinary line.'])


@pytest.mark.parametrize('lead', ['After the lesson, however,','When the rain stopped,',
                                   'With the sun shining,','Morning, morning,'])
def test_broken_off_intro_cannot_be_hidden_by_a_transcript(lead):
    line = 'I went to school.'
    page = dict(parts=[line,'It was Friday. '+lead+'\n'+line],blocks=[])
    items = {k:make_item('e','p',k,k,'u',1,dict(en=line,source='pdf'),None)
             for k in ('sentence','excerpt')}
    check_exercise_contexts({1:page},items)
    assert all(r['state']=='pending' and r['reason']=='incomplete_sentence'
               and r['reason'] in BLOCKED for r in items.values())


def test_whole_sentences_and_separate_occurrences_remain_eligible():
    from tools.textbook_evidence import missing_sentence_start
    line = 'I went to school.'
    full = 'After lunch, '+line
    assert not missing_sentence_start(full,[full])
    assert not missing_sentence_start(line,[full+' It was sunny. '+line])
    assert not missing_sentence_start(line,['After lunch, we read. '+line])


def test_mixed_page_whitelists_only_the_checked_passage(monkeypatch):
    sha = '9'*64
    english = 'The team travelled by train.'
    data = dict(en=english,source=sha,zh='他们乘火车出行。')
    pages = {n:dict(parts=['Read the following.'],blocks=['Find the mistakes.',english])
             for n in (3,4)}
    monkeypatch.setitem(REVIEWED_PASSAGES,(sha,3,english),'Opening paragraph')
    def sample(i,n,body,reason=None):
        return make_item('book','pkg',i,'sentence','unit',n,body,reason)
    rows = [sample('a',3,data),sample('b',4,data),sample('c',3,dict(data,source='8'*64)),
            sample('d',3,dict(data,en='The train travelled by itself.')),
            sample('e',3,data,'speech_mismatch'),sample('f',3,data,'translation_review')]
    before = [row.copy() for row in rows]
    check_exercise_contexts(pages,{r['id']:r for r in rows})
    assert rows[0]==before[0]
    for i in (1,2,3):
        assert rows[i]['state']=='pending' and rows[i]['reason']=='exercise_context_required'
        assert rows[i]['reason'] in BLOCKED
        assert not preserve_review(before[i],rows[i])
        assert preserve_review(dict(before[i],state='rejected'),rows[i])
        assert json.loads(rows[i]['payload_json'])==json.loads(before[i]['payload_json'])
    assert rows[4:]==before[4:]


@pytest.mark.parametrize('en,wrong,better,reason',[
    ('Good morning.', '早报。','早上好。','greeting_sense'),
    ('My ruler is green.', '我的统治者是绿色的。','我的尺子是绿色的。','stationery_sense'),
    ('What are those?', '这些是什么？','那些是什么？','demonstrative'),
    ("It's a duck.",'鸭子曰。','它是一只鸭子。','broken_translation'),
    ('I am late.', '我来⁇了。','我迟到了。','broken_translation'),
    ('Here we are.', '我们到了'*5+'。','我们到了。','repeated_translation'),
])
def test_translation_issue_shown_in_drafts_and_stops_training(en,wrong,better,reason):
    assert reason in flags(en,wrong,'single_block')
    assert not complete_sentence(en,wrong)
    assert complete_sentence(en,better)


def test_unstaged_exercise_block_cannot_escape_audit():
    from collections import Counter
    from tools.audit_textbook_integrity import reconcile
    record = make_item('book','pkg','item','excerpt','unit',3,dict(en='A complete line.'),
                       'exercise_context_required')
    for state, reason, stale in [('pending','needs_translation_and_review',True),
                                 ('pending','exercise_context_required',False),
                                 ('rejected','Worksheet option',False)]:
        problems = []
        reconcile({'item':record}, {'item':(record['fingerprint'],state,reason,'reviewer')},
                  set(),Counter(),problems)
        assert problems == ([('item','unstaged_block','exercise_context_required')] if stale else [])


def test_rejected_excerpts_require_reopening_before_publication(monkeypatch):
    from tools import decide_textbook_review as review
    row = dict(kind='excerpt',state='rejected',reason='Worksheet option',fingerprint='fp')
    monkeypatch.setattr(review, 'item', lambda *_: (row,{}))
    with pytest.raises(ValueError,match='Reopen'):
        review.validate_decision(None, dict(id='s', state='approved', reason='checked', fingerprint='fp'))


def test_ruler_is_not_automatically_stationery():
    assert complete_sentence('The ruler was kind to his people.', '这位统治者善待他的人民。')
    assert not exercise_page(['He made a mistake.', 'Learning from mistakes is important.'])


def test_automatic_translation_cannot_clobber_revisions_or_revive_old_candidates():
    batch = [('a','v2','auto'),('b','v3','auto'),('c','v4','auto')]
    assert pending_drafts(batch,{'a':('v2','v2'),'b':('v3','v2'),'c':('v4',None)})==batch[1:]
    with pytest.raises(ValueError):
        pending_drafts(batch[:1],{'a':('v3','v1')})
    with pytest.raises(ValueError):
        pending_drafts(batch[:1],{})


def test_printed_senses_and_original_offsets():
    text = '    can /kæn/ n. 罐头；v. 能够 p.14     train     火车'
    rows = list(native(text))
    assert [v['en'] for v in rows]==['can','train']
    assert rows[0]['gloss']=='罐头;v. 能够'
    assert 'check_senses' in rows[0]['flags']
    for row in rows:
        assert text[row['start']:row['end']]==row['raw']
    assert not candidates(text,{})  # not enough evidence of a glossary


def test_keep_printed_dots_out_of_headword():
    rows = list(native('    A              drink… ………………………… 喝(2)   wait in line ⋯排队等候'))
    assert [r['en'] for r in rows]==['drink','wait in line']
    assert [r['gloss']for r in rows]==['喝','排队等候']
    assert proposal('ｍｅｎｄ［ｍｅｎｄ］ｖｔ．／ｖｉ．康复；痊愈；修理（１７）')['pos']=='vt./vi.'
    assert 'check_continuation' in proposal('please v. 使满意；')['flags']


@pytest.mark.parametrize('line',['Good morning! 早上好！','winterwinter 冬天','Unit 2 课程','apple','苹果'])
def test_reject_unpaired_and_corrupt_lines(line):
    assert proposal(line) is None


def box(x,y,txt,score=1):
    return [[[x,y],[x+40,y],[x+40,y+16],[x,y+16]],txt,score]


def test_ocr_requires_a_close_horizontal_neighbor():
    lines = [box(10,10,'fish'),box(55,40,'错误行'),box(600,10,'另一栏'),box(55,10,'鱼',.91)]
    assert not list(recognized(dict(width=900,lines=lines[:3])))
    row, = recognized(dict(width=900,lines=lines))
    assert row['lines']==[1,4] and row['gloss']=='鱼'
    assert {'verify_pair','verify_image','low_confidence'}<=set(row['flags'])


def test_no_duplicate_from_ocr_retry_and_safe_export():
    rows = candidates('cat 猫\ndog 狗\nfox 狐狸',dict(lines=[box(0,5,'cat 猫')],width=900))
    assert len(rows)==3 and all(r['layer']=='text' for r in rows)
    assert all('check_full_entry' in r['flags'] for r in rows)
    assert cell(' =2+3').startswith("'") and '\t' not in cell('one\ttwo')


def span(x, y, text):
    return dict(text=text, origin=(x, y), bbox=(x, y-9, x+10, y+1))


def test_printed_columns_do_not_mix_senses_or_page_numbers():
    cells = [
        span(260, 80, 'writer'), span(310, 80, '作家'), span(400, 80, 'p. 16'),
        span(50, 80, 'get'), span(110, 80, '（ 1 ）变得'), span(180, 80, 'p. 8'),
        span(110, 100, '（ 2 ）获得；得到；'), span(110, 120, '感染上（疾病）'), span(180, 120, 'p. 16'),
        span(260, 100, '（2）无对应词头'), span(400, 100, 'p. 12'),
    ]
    a, b, c = column_entries(cells, 520)
    assert (a['en'], a['gloss'], a['printed_reference']) == ('get','（1）变得',8)
    assert (b['en'], b['gloss'], b['printed_reference']) == ('get','（2）获得；得到；感染上（疾病）',16)
    assert b['headword_boxes'] == a['boxes'] and 'verify_headword_above' in b['flags']
    assert (c['column'], c['en'], c['gloss']) == (2, 'writer', '作家')


def test_cross_column_break_requires_another_matching_page():
    cells = [span(40,625,'more'), span(90,625,'（用于'), span(40,646,'比较'),
             span(260,82,'级）'), span(260,102,'更'), span(405,102,'p. 70')]
    pair = ('more', '（用于比较级）更', 70)
    assert not list(column_entries(cells,520))
    assert not list(column_entries(cells,520,{('more',pair[1],71):93}))
    entry, = column_entries(cells,520,{pair:93})
    assert entry['parallel_page']==93 and entry['end_column']==2
    assert len(entry['boxes'])==6 and entry['gloss']==pair[1]
    assert split_printed_entry('have breakfast/lunch/dinner 吃早餐/午餐/晚餐')[2]==''
    assert split_printed_entry('us /əs/; /ʌs/ 我们')[2]=='/əs/; /ʌs/'


def test_glossary_errata_keep_original_and_reject_drift():
    row = dict(layer='ocr', lines=[7], en='il', gloss='生病的', raw='il生病的', flags=['verify_image'])
    edits = {'7':('il生病的','ill','生病的')}
    amend_ocr([row],edits)
    assert row['en']=='ill' and row['raw']=='il生病的' and row['flags']==['verify_image','verify_transcript']
    with pytest.raises(ValueError,match='Changed OCR'):
        amend_ocr([dict(row, raw='other')],edits)
    with pytest.raises(ValueError,match='Missing OCR'):
        amend_ocr([dict(row, lines=[8])],edits)


def test_repeated_text_layer_needs_independent_raster():
    assert overprinted('vegetablevegetable 蔬菜 ' * 7)
    assert not overprinted('vegetable 蔬菜 ' * 7)


def test_definition_endings_are_not_headwords():
    text = 'plant can grow 种子\nexpress your thanks 感激\nrelating to empathy 同情的'
    assert not candidates(text,{},definitions=True)


def test_sense_audio_separates_noun_and_verb():
    assert readings('record',dict(zh='记录',pos='n. & vt.'))==['n','v']
    assert readings('close',dict(zh='合上',pos=''))==['v']
    assert readings('content',dict(zh='满足',pos='n.'))==['satisfaction']
    assert readings('content',dict(zh='内容',pos='n.'))==['topic']
    for word in ('close','wind','content','record'):
        with pytest.raises(ValueError):
            readings(word,dict(zh='不确定',pos=''))
    recipes = prescriptions()
    for word in ('digest','permit','record'):
        assert recipes[word,'n'][1]!=recipes[word,'v'][1]
    assert recipes['digest','n'][2]!=recipes['digest','v'][2]


def test_us_readings_match_specific_meanings():
    rules = prescriptions()
    assert rules['buffet','n'][1]=='bəˈfeɪ'
    assert rules['buffet','v'][1]=='ˈbʌfɪt'
    assert rules['patent','adj']==rules['patent','n']
    assert rules['patent','adj'][1]=='ˈpætənt'
    for word in ('download','export'):
        assert rules[word,'v']==rules[word,'n']
    for word in ('upload','protest'):
        assert rules[word,'v'][2] and rules[word,'n'][2]!=rules[word,'v'][2]
    assert readings('bow',dict(pos='n.',zh='琴弓'))==['n']
    assert readings('bow',dict(pos='vi.',zh='鞠躬'))==['v']
    assert readings('patent',dict(pos='adj.',zh='受专利保护的'))==['adj']
    assert readings('upload',dict(pos='vi.&vt.',zh='（使）上载，上传'))==['v']


@pytest.mark.parametrize('word,pos,zh',[
    ('excuse','n.','借口'),('excuse','vt.','原谅,理由'),('sow','n.','母猪'),('sow','vt.','种，母猪'),('use','','用途'),('er','','急诊室'),
    ('associate','n.','同事'),('associate','vt.','联合'),('associate','v.','与某人交往'),
    ('graduate from','','毕业生'),('wind up','','风'),('wind up','n.','上发条'),
    ('shh','','安静的'),('baa','','羊毛'),
    ('bow','n.','鞠躬'),('bow','v.','用琴弓演奏'),('patent','adj.','显而易见的'),
    ('wind','n.','风，蜿蜒'),('tear','n.','裂口'),('content','n.','内容，满足'),
    ('buffet','v.','自助餐'),('upload','n.','上载，上传'),
])
def test_unknown_or_mixed_senses_cannot_inherit_a_pronunciation(word,pos,zh):
    with pytest.raises(ValueError):
        readings(word,dict(pos=pos,zh=zh))


@pytest.mark.parametrize('en,pos,zh,role,ipa',[
    ('excuse','vt.','原谅,宽恕','v','ɪkˈskjuz'),('excuse','','原谅','v','ɪkˈskjuz'),
    ('er','','哦,嗯','interj','ɝ'),('shh','','嘘','interj','ʃ'),('sow','vt. & vi.','播种，种','v','soʊ'),
    ('associate','vt.','与某人交往','v','əˈsoʊʃieɪt'),
    ('associate','v.','与……有关','v','əˈsoʊʃieɪt'),
    ('graduate from','','从……毕业','v','ˈɡɹædʒueɪt fɹəm'),
    ('wind up','','给（机械）上发条','v','waɪnd ʌp'),
    ('wind up','','使（活动、会议等）结束','v','waɪnd ʌp'),
    ('baa','','咩咩叫','v','bæ'),('use','','用,使用','v','juz')
])
def test_retake_specific_meaning(en,pos,zh,role,ipa):
    assert readings(en,dict(pos=pos,zh=zh)) == [role]
    assert prescriptions()[en,role][1] == ipa


def test_comparison_audio_never_becomes_a_replacement(monkeypatch):
    from tools import prepare_sense_audio as draft
    sha = hashlib.sha256(b'old').hexdigest()
    monkeypatch.setitem(draft.HELD_CLIPS,sha,'sow')
    monkeypatch.setitem(draft.SOURCE_HOLDS,'test',('fp','错读重录：播种'))
    old = dict(id='test',sha256=sha,reading='original',en='sow')
    assert draft.listening_hint(old)=='原音错读'
    assert draft.listening_hint(dict(old,reading='v',sha256='new'))=='重录候选'
    with pytest.raises(ValueError):
        draft.listening_hint(dict(old,reading='v'))
    with pytest.raises(ValueError,match='held recording'):
        recipes = prescriptions()
        materialize([dict(old,reading='v')],recipes,{recipes['sow','v']:b'old'})


def test_extension_review_must_identify_the_specific_recording_text_and_translation(monkeypatch):
    from tools import decide_textbook_review as review
    from types import SimpleNamespace
    row = dict(kind='phrase',edition_id='e',fingerprint='fp',reason='source_verified')
    data = dict(extension=True,asset='a',source='ext',en='after school',zh='放学后')
    monkeypatch.setattr(review,'item',lambda *_:(row,data))
    conn = SimpleNamespace(execute=lambda *_:SimpleNamespace(fetchone=lambda:('a'*64,)))
    choice = dict(id='p',fingerprint='fp',state='approved',reason='checked',heard_sha256='a'*64,
                  text_checked=True,independent_review=True,en='after school',zh='放学后')
    assert review.validate_decision(conn,choice)==(row,data)
    for fields in [dict(text_checked=False),dict(independent_review=1),dict(heard_sha256='b'*64),
                   dict(zh='上学后'),dict(en='before school')]:
        with pytest.raises(ValueError,match='extension'):
            review.validate_decision(conn,dict(choice,**fields))


@pytest.mark.parametrize('kind,en,zh', [
    ('phrase', 'wind up', '给（机械）上发条'),
    ('sentence', 'Use less fuel for transport.', '减少交通运输中的燃料消耗。'),
])
def test_practice_replacement_is_bound_to_heard_audio(monkeypatch,kind,en,zh):
    from tools import decide_textbook_review as review
    from types import SimpleNamespace
    row = dict(kind=kind,edition_id='e',fingerprint='fp',reason='pronunciation_review')
    data = dict(asset='a',source='src',en=en,zh=zh,review_audio_sha256='a'*64)
    monkeypatch.setattr(review,'item',lambda *_:(row,data))
    conn = SimpleNamespace(execute=lambda *_:SimpleNamespace(fetchone=lambda:('a'*64,)))
    choice = dict(id='p',fingerprint='fp',state='approved',reason='checked',heard_sha256='a'*64)
    assert review.validate_decision(conn,choice)==(row,data)
    with pytest.raises(ValueError,match='replacement'):
        review.validate_decision(conn,dict(choice,heard_sha256='b'*64))
    data['review_audio_sha256']='b'*64
    with pytest.raises(ValueError,match='replacement'):
        review.validate_decision(conn,choice)
    data['review_audio_sha256']='a'*64
    monkeypatch.setitem(review.HELD_CLIPS,'a'*64,en)
    with pytest.raises(ValueError,match='replacement'):
        review.validate_decision(conn,choice)


def test_replacement_requires_exact_audio_and_all_meanings(monkeypatch):
    from tools import decide_textbook_review as review
    from types import SimpleNamespace
    row = dict(kind='target',unit_id='u',edition_id='e',fingerprint='fp',reason='pronunciation_review')
    data = dict(asset='a',source='pdf',en='sow',zh='播种',senses=[{},{}],review_audio_sha256='a'*64)
    monkeypatch.setattr(review,'item',lambda *_:(row,data))
    conn = SimpleNamespace(execute=lambda *_:SimpleNamespace(fetchone=lambda:('a'*64,)))
    choice = dict(id='t',fingerprint='fp',state='approved',reason='verified',
                  confirmed_senses=[1,2],heard_sha256='a'*64)
    assert review.validate_decision(conn,choice)==(row,data)
    for change in [dict(heard_sha256=None),dict(heard_sha256='b'*64),dict(confirmed_senses=[1]),
                   dict(confirmed_senses=[True,2])]:
        with pytest.raises(ValueError,match='replacement'):
            review.validate_decision(conn,dict(choice,**change))
    monkeypatch.setitem(review.HELD_CLIPS,'a'*64,'sow')
    with pytest.raises(ValueError,match='replacement'):
        review.validate_decision(conn,choice)


def test_held_original_recording_must_match_and_be_playable():
    from io import BytesIO
    from types import SimpleNamespace
    import wave
    from tools.prepare_sense_audio import checked_original
    def audio(pcm):
        output=BytesIO()
        with wave.open(output,'wb') as wav:
            wav.setparams((1,2,16000,0,'NONE',''))
            wav.writeframes(pcm)
        return output.getvalue()
    def entry(blob):
        return dict(oss_key='x',byte_length=len(blob),sha256=hashlib.sha256(blob).hexdigest())
    good=audio(bytes([0, 16, 0, 240])*2000)
    store=SimpleNamespace(read=lambda *_:good)
    assert checked_original(store,entry(good))==good
    silent=audio(bytes(8000))
    with pytest.raises(ValueError,match='bytes'):
        checked_original(store,entry(silent))
    for wrong in (silent,good[:-6]):
        with pytest.raises(ValueError,match='silent'):
            checked_original(SimpleNamespace(read=lambda *_:wrong),entry(wrong))


def test_article_without_reference_and_short_form():
    from tools.textbook_evidence import glossary_problem, glossary_abbreviation, sense_audio_risks
    for gloss in ('这(那)个;这(那)些','这个,这些,那个,那些','这，那'):
        assert glossary_problem('the',gloss,[dict(zh=gloss)],'',[])=='article_context_required'
    assert 'article_context_required' in BLOCKED
    assert glossary_problem('this','这个',[dict(zh='这个')],'',[]) is None
    assert glossary_abbreviation('the World Wide Web','the World Wide Web abbr.WWW 万维网;环球信息网')=='WWW'
    assert glossary_abbreviation('the World Wide Web','the World Wide Web abbr.WW 万维网') is None
    assert glossary_abbreviation('BCE','BCE abbr. 公元前') is None
    row=dict(en='upload',senses=[dict(pos='vi.&vt.',zh='上传'),dict(pos='n.',zh='上载的信息')])
    assert sense_audio_risks([('upload',row)])[0]=={'upload'}


def test_voice_draft_never_changes_the_target():
    r = dict(en='record',reading='n',meaning=dict(pos='n.',zh='记录'),id='x',fingerprint='f',sense=2)
    recipes = prescriptions()
    sound = b'test'
    (row,)=materialize([r],recipes,{recipes['record','n']:sound})
    assert row[:4]==('x','f',2,'n')
    assert json.loads(row[-1])['state']=='pending'
    assert row[5]==hashlib.sha256(sound).hexdigest()
    assert row[7].startswith('deci/teaching-review/') and row[5] in row[7]
    assert 'state' not in r


def test_voice_draft_must_be_private_and_match_bytes():
    from types import SimpleNamespace
    acl = SimpleNamespace(acl='public-read')
    fake = SimpleNamespace(bucket='unit-test',read=lambda *args:b'other',
        oss=SimpleNamespace(GetObjectAclRequest=lambda **kw:kw),
        client=SimpleNamespace(get_object_acl=lambda req:acl))
    with pytest.raises(ValueError):
        store_private(fake,b'demo',False)
    acl.acl='private'
    with pytest.raises(ValueError):
        store_private(fake,b'demo',False)
    fake.read=lambda *args:b'demo'
    store_private(fake,b'demo',False)


@pytest.mark.parametrize('anchor,en,zh,wrong,right', [
    ('water','in the water','在水里','浇水','水'),
    ('fish','for the fish','给鱼','鱼肉','鱼'),
    ('white','in white','穿着白色衣服','白色的','白色'),
    ('yellow','I have a yellow duck.','我有一只黄色的鸭子。','黄色','黄色的'),
    ('balance','keep a balance','保持平衡','均匀','平衡'),
    ('harvest','a good harvest','一次好收成','收获季节','收成'),
    ('theory','in theory','理论上','学说','理论'),
])
def test_extension_requires_the_matching_split_sense(anchor,en,zh,wrong,right):
    from tools.extension_review import annotate
    row = dict(anchor=anchor,en=en,zh=zh)
    word = dict(senses=[dict(pos='',zh=wrong)],page=4,fingerprint='fp')
    targets = {anchor:[('t',word)]}
    blocked, = annotate([row.copy()],targets)
    assert blocked['comparison_only'] and not blocked['choices']
    word['senses'].append(dict(pos='',zh=right))
    offered, = annotate([row.copy()],targets)
    assert [x['anchor_sense'] for x in offered['choices']]==[2]


def test_extension_has_no_automatic_release_or_inferred_age():
    from tools.extension_review import usage_check
    row = make_item('ed','pkg','ed/extension-x/001','phrase',None,1,dict(extension=True),None)
    assert (row['state'],row['reason'])==('pending','independent_review_required')
    assert usage_check('brother','with my brother','和我哥哥一起',dict(pos='',zh='哥哥'))
    assert usage_check('fiction','My sister enjoys reading science fiction.',
                       '我姐姐喜欢读科幻小说。',dict(pos='n.',zh='小说'))


def test_extension_stamp_binds_book_audio_item_and_exact_sense(monkeypatch):
    from types import SimpleNamespace
    from tools import decide_textbook_review as review
    from deci.course_approval import verified_anchor
    saved = []
    def execute(sql,params):
        if sql.startswith('UPDATE'):
            saved.append(json.loads(params[0]))
            return SimpleNamespace(result=SimpleNamespace(rowcount=1))
        return SimpleNamespace(fetchone=lambda:('{"source_type":"extension","anchor":"water"}',))
    conn = SimpleNamespace(execute=execute)
    word = dict(en='water',fingerprint='t-fp',kind='target',
                senses=[dict(pos='v.',zh='浇水'),dict(pos='n.',zh='水')])
    monkeypatch.setattr(review,'approved',lambda _,ed:{'ed/t':word} if ed=='ed' else {})
    row = dict(id='ed/ex',edition_id='ed',fingerprint='e-fp')
    data = dict(source='source',extension=True,en='in the water',zh='在水里',evidence='ed/ex')
    d = dict(state='approved',reason='unit test',heard_sha256='audio',anchor_id='ed/t',
             anchor_fingerprint='t-fp',anchor_sense=2,anchor_meaning=word['senses'][1])
    for change in [dict(anchor_id='other/t'),dict(anchor_fingerprint='old'),dict(anchor_sense=True),
                   dict(anchor_meaning=word['senses'][0]),dict(anchor_sense=1,anchor_meaning=word['senses'][0])]:
        with pytest.raises(ValueError):
            review.extension_attestation(conn,row,data,{**d,**change},'test-reviewer')
    with pytest.raises(ValueError):
        review.extension_attestation(conn,row,data,d,'source-check-v1')
    review.extension_attestation(conn,row,data,d,'test-reviewer')
    assert not saved
    review.extension_attestation(conn,row,data,d,'test-reviewer',save=True)
    loc, = saved
    assert loc['extension_review']['heard']=='audio' and loc['extension_review']['item']=='e-fp'
    assert verified_anchor(loc,word)
    assert not verified_anchor(loc,dict(word,fingerprint='revised'))
    assert not verified_anchor(loc,dict(word,senses=list(reversed(word['senses']))))
    assert not verified_anchor(loc,None)
