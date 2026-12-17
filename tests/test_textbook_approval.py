"""Review gates and evidence matching do not depend on a live database."""
from copy import deepcopy

import pytest

from deci.course_approval import allowed, approved, digest, links
from deci.course_mysql import MySQLCourseConnection
from tools.review_textbooks import AUTO, BLOCKED, examples, make_item, missing_gloss_span, preserve_review, speech_matches
from tools.course_quality import restored_entries, validate
from tools.release_course_practice import spoken_text, textbook_utterance
from tools.draft_textbook_translations import flags, normalize, page_check
from tools.review_course_phrases import checked_span
from deci.textbook_games import spotlight
from tools.textbook_evidence import (complete_sentence, glossary_problem, glossary_senses, pattern, sentences,
                                     source_match, stray_gloss_letter, truncated_headword)



@pytest.mark.parametrize('term,raw,complete', [
    ('in spite', 'in spite /spaIt/of 不管;尽管', 'in spite of'),
    ('mashed', 'mashed /m{St/potatoes 土豆泥', 'mashed potatoes'),
    ('the Andes', 'the Andes /ˈændi:z/Mountains安第斯山脉', 'the Andes Mountains'),
    ('absorbed', 'absorbed /@b"sO:bd/ in sth/sb 被……吸引住', 'absorbed in sth/sb'),
])
def test_phonetic_inside_a_headword(term,raw,complete):
    assert truncated_headword(term,raw)
    assert not truncated_headword(complete,raw)
    assert not truncated_headword('mass','mass /mæs/ n. 团，块')
    assert not truncated_headword('colour','colour /ˈkʌlə/ (US color) n. 颜色')


@pytest.mark.parametrize("term,zh,raw,problem", [
    ("these this", "的复数形式", "these this的复数形式", "headword_mismatch"),
    ("after school", "课外的", "afterschool课外的", "headword_mismatch"),
    ("hesitate", "犹豫", "hesitate vi.犹豫； (15)", "truncated_gloss"),
    ("There is ...", "有……", "There is/are ... 有……", "truncated_headword"),
    ("Open", "打开", "Open/Close the window, please. 请打开/关上窗户。", "truncated_headword"),
    ("What colour is it?", "它是什么颜色？", "What colour is it/are they? 它/它们是什么颜色？", "truncated_headword"),
    ("turn one's back (on sb)", "不理睬", "turn one's back (on sb / sth) 不理睬", "truncated_headword"),
])
def test_glossary_rejects_cut_or_merged_entries(term,zh,raw,problem):
    senses = [dict(pos='',zh=zh)]
    assert glossary_problem(term,zh,senses,raw,senses)==problem


def test_glossary_alternatives_keep_ipa_and_grammar_notes_separate():
    from tools.textbook_evidence import omitted_alternative
    assert not omitted_alternative("she", "she /Si:/ 她")
    assert not omitted_alternative("be", "be (am/is/are) 是")
    assert not omitted_alternative("hello/hi", "hello / hi 你好")
    assert not omitted_alternative("at the mercy of sb./sth.", "at the mercy of sb/sth 任……处置")
    assert not omitted_alternative("these", "these this的复数形式")


def test_printed_semicolon_cannot_be_collapsed_into_a_comma():
    raw = 'niece n. 侄女; 外甥女 4'
    one = [dict(pos='n.', zh='侄女，外甥女')]
    assert glossary_problem('niece',one[0]['zh'],one,raw,one) == 'gloss_conflict'
    assert not glossary_problem('niece',one[0]['zh'],one,raw.replace(';','，'),one)
    preserved = [dict(pos='n.',zh='侄女；外甥女')]
    senses = glossary_senses(preserved, raw)
    assert [s['zh'] for s in senses] == ['侄女','外甥女']
    assert not glossary_problem('niece',preserved[0]['zh'],senses,raw,preserved)


def test_repaired_sentences_require_the_matching_source_and_translation():
    from tools.course_quality import sentence_corrections, translation_corrections, checked_translation
    translations = translation_corrections()
    repairs = sentence_corrections()
    for key, (sha, page, line, prior, updated) in translations.items():
        if key in repairs:
            checksum, source_page, fragment, full = repairs[key]
            assert (checksum, source_page, full) == (sha, page, line)
            assert full.endswith(fragment) and full != fragment
        for text in (prior, updated):
            assert checked_translation(translations,key,sha,page,line,text) == updated
        for ref in [(sha,page+1,line,prior), ('',page,line,prior), (sha,page,line+'!',prior),
                    (sha,page,line,'other')]:
            with pytest.raises(ValueError):
                checked_translation(translations,key,*ref)


def test_retained_alternatives_require_exact_head_and_location():
    from tools.course_quality import checked_forms, form_variants
    variants = form_variants()
    k = 'primary-en-3641977a92d1/vocab-0060'
    sha,page,head,forms = variants[k]
    book = dict(source_sha256=sha)
    row = dict(term=head,file_page=page)
    fixed = checked_forms(variants,k,book,row)
    assert head == 'Open the window, please.'
    assert fixed['variants'] == ['Close the window, please.']
    assert checked_forms(variants,k,book,fixed) == fixed
    for wrong in (dict(row,term='Open'),dict(row,file_page=page+1),dict(row,variants=['unexpected'])):
        with pytest.raises(ValueError):
            checked_forms(variants,k,book,wrong)
    assert textbook_utterance('regard … as …') == 'regard somebody as something'


def test_draft_captures_keep_complete_classroom_forms_and_singular_notes():
    from tools.capture_primary_batch import PHONETIC, primary_entry, primary_forms
    assert PHONETIC.findall("Goodbye!/Bye-bye!/Bye!  再见!") == []
    assert PHONETIC.findall("be (am/is/are) 是") == []
    assert PHONETIC.findall("hello/hi /haɪ/ 喂") == ["haɪ"]
    assert PHONETIC.findall("backflip / ˈbækflɪp / n. 直体后空翻") == [" ˈbækflɪp "]
    assert PHONETIC.findall("she /ʃiː/ 她") == ["ʃiː"]
    assert primary_forms("Goodbye!/Bye-bye!/Bye!") == ["Goodbye!", "Bye-bye!", "Bye!"]
    assert primary_forms("What colour is it/are they?") == ["What colour is it?", "What colour are they?"]
    assert primary_forms("Open / Close the window, please.") == [
        "Open the window, please.", "Close the window, please."]
    assert primary_forms("It's a/an ...") == ["It's a ...", "It's an ..."]
    assert primary_forms("It's nice.") == ["It's nice."]
    for term, singular in [('these', 'this'), ('those', 'that')]:
        raw = term + ' ' + singular + '的复数形式'
        forms, zh = primary_entry(term + ' ' + singular, '的复数形式')
        assert forms == [term] and zh == singular + ' 的复数形式'
        senses = [dict(pos='', zh=zh)]
        assert not glossary_problem(term, zh, senses, raw, senses)
        assert glossary_problem(term, 'other 的复数形式', senses, raw, senses) == 'gloss_conflict'
        gloss = ('这些' if term == 'these' else '那些') + '(' + singular + '的复数形式)'
        senses = [dict(pos='', zh=gloss)]
        assert not glossary_problem(term, gloss, senses, term + ' ' + gloss, senses)
        assert glossary_problem(term, gloss.replace(singular, 'other'), senses, term + ' ' + gloss, senses) == 'gloss_conflict'


def test_glossary_requires_intact_readings_and_balanced_marks():
    def check(term,zh,original=None):
        return glossary_problem(term,zh,[dict(zh=zh)],'',[dict(zh=original or zh)])
    assert check('swing','秋干','秋千')=='gloss_conflict'
    assert check('swing','秋千') is None
    assert check('grow','生长 linkingV.变得')=='unresolved_pos'
    assert check('artemisinin','药]青蒿素')=='unbalanced_gloss'
    assert check('Journey to the West','西游记》')=='unbalanced_gloss'
    assert check('Journey to the West','《西游记》') is None
    assert check('dolphin','海豚 豚')=='truncated_gloss'
    assert check('Yangtze River Dolphin','白')=='truncated_gloss'
    page = dict(gloss_rows=[(10,215,1,'其他'),(431,216,2,'白'),(458,216,2,'豚'),(310,232,2,'考拉')])
    row = dict(y=215,column=2)
    assert missing_gloss_span(page,row,'Yangtze River Dolphin 白')
    assert not missing_gloss_span(page,row,'Yangtze River Dolphin 白𬶨豚')
    for reason in ('truncated_gloss','gloss_conflict','truncated_headword',
                   'unbalanced_gloss','speech_mismatch','incomplete_sentence','adapted_text'):
        assert reason in BLOCKED
        assert not preserve_review(target(),dict(target(),reason=reason))


def test_pronunciation_and_bilingual_checks_are_bound_to_reviewed_text():
    import json
    def match(word,voice):
        return speech_matches(word,json.dumps({'spoken_text':voice}),target=True)
    assert match('MR','mister')
    assert not match('MR','M R')
    assert match('MR (mixed reality)','M R, mixed reality')
    assert not match('my name','myname')
    assert not match('my name',None)
    assert match('switch off/on','switch off, or switch on')
    assert not match('switch off/on','switch off')
    assert not match('mashed potatoes','mashed')
    assert complete_sentence("How are you?", "你好吗？")
    assert not complete_sentence("Because I still won't be old enough.", "因为我年龄还不够。")
    assert not complete_sentence("Connect your personal experience with the poem.", "把你的亲身经历和这首诗联系起来。")
    assert not complete_sentence("Think about other exercises inspired by animals.", "想一想其他受动物启发的运动。")
    assert complete_sentence("Because of this, we stayed home.", "因此我们待在家里。")
    assert complete_sentence("Because it rained, we stayed home.", "因为下雨，我们待在家里。")
    assert not complete_sentence("How are you?", "你好吗。")
    assert not complete_sentence("Do you ...?", "你……吗？")
    assert not complete_sentence("Share what you know about sharks.", "分享你知道的鲨鱼知识。")
    assert not complete_sentence("We saw a bird.", "我们看到了一只鸟")


def test_inventory_audit_catches_extra_missing_changed_and_automatic_decisions():
    from collections import Counter
    from tools.audit_textbook_integrity import reconcile
    fresh = {k:dict(target(),id=k) for k in ('a','b','c','d')}
    good = target()['fingerprint'],'approved','source_verified',AUTO
    stored = dict(a=good,b=('stale',*good[1:]),d=(good[0],'pending','awaiting_release',AUTO),
                  old=good,withdrawn=('old','pending','source_withdrawn',AUTO))
    counts, issues = Counter(), []
    reconcile(fresh,stored,{'a','d'},counts,issues)
    assert counts['withdrawn']==1
    assert set(issues)=={('b','stale_fingerprint'),('b','invalid_release'),('c','unstaged'),
                         ('d','unapproved_but_visible'),('old','missing_source')}
    issues.clear()
    reconcile({'a':fresh['a']},{'a':good},{'a'},counts,issues,require_signoff=True)
    assert issues==[('a','requires_signoff')]


def test_media_validation_rejects_silence_corrupt_and_wrong_objects():
    from hashlib import sha256
    import io
    import wave
    from tools.verify_course_assets import check_content
    for value in (0,1000):
        f = io.BytesIO()
        with wave.open(f,'wb') as audio:
            audio.setparams((1,2,16000,0,'NONE','not compressed'))
            audio.writeframes(value.to_bytes(2,'little')*2000)
        data = f.getvalue()
        checksum = sha256(data).hexdigest()
        if value:
            check_content(data,'audio/wav',len(data),checksum)
        else:
            with pytest.raises(ValueError, match='silent'):
                check_content(data,'audio/wav',len(data),checksum)
        with pytest.raises(ValueError,match='checksum'):
            check_content(data,'audio/wav',len(data),'bad')
        with pytest.raises(ValueError,match='duration'):
            check_content(data[:-2],'audio/wav',len(data)-2,sha256(data[:-2]).hexdigest())


def test_ocr_apostrophe_misread_as_question_mark_in_a_two_column_page():
    from tools.textbook_evidence import suspect_line_endings, suspect_wrap
    def row(x,y,text):
        return ([(x,y),(x+20,y),(x+20,y+10),(x,y+10)],text,.99)
    line = 'What will we be doing in ten years?'
    rows = [row(210,60,line),row(20,66,'Other column.'),row(210,74,'time? Can we help?')]
    page = dict(suspect_endings=list(suspect_line_endings(rows)))
    assert suspect_wrap(page,line)
    assert not suspect_wrap(page,"What will we be doing in ten years' time?")
    assert not suspect_wrap(dict(page,transcripts=[line]),line)
    assert glossary_problem('Nice to meet you .','很高兴见到你。',[dict(zh='很高兴见到你。')],'',[])=='malformed'


def test_import_batch_preflights_all_sources_before_the_first_write(tmp_path):
    import json
    from tools.import_primary_batch import batch_files
    from tools.prepare_textbook_batch import prepare
    with pytest.raises(ValueError,match='No eligible'):
        prepare(tmp_path/'missing',tmp_path/'empty')
    books = []
    for name in ['a','b']:
        directory = tmp_path/name
        directory.mkdir()
        src = {'sha256':name*64,'data_dir':name}
        books.append(src)
        (directory/'source.json').write_text(json.dumps(src))
        (directory/'capture-checked.json').write_text(json.dumps({'edition':'book-'+name,'source_sha256':name*64}))
    (tmp_path/'inventory.json').write_text(json.dumps(dict(books=books)))
    assert len(batch_files(tmp_path))==2
    (tmp_path/'b'/'capture-checked.json').write_text(json.dumps(dict(edition='book-a',source_sha256='b'*64)))
    with pytest.raises(ValueError,match='unique edition'):
        batch_files(tmp_path)
    (tmp_path/'b'/'capture-checked.json').unlink()
    with pytest.raises(ValueError,match='missing'):
        batch_files(tmp_path)
    assert len(batch_files(tmp_path,only='a'))==1


def test_legacy_instruction_cannot_be_approved_with_a_new_decision(monkeypatch):
    from tools import decide_textbook_review as review
    row = dict(kind='sentence',reason='evidence_changed',fingerprint='fp')
    data = dict(en='Share what you know about sharks.',zh='分享你知道的鲨鱼知识。',source='pdf',asset='a')
    monkeypatch.setattr(review,'item',lambda *_:(row,data))
    with pytest.raises(ValueError,match='instructional'):
        review.validate_decision(None,dict(id='s',state='approved',reason='checked',fingerprint='fp'))


def target():
    data = dict(en='flood', zh='洪水；水灾', asset='word.wav', evidence='ref',
                senses=[{'pos':'n.', 'zh':'洪水'}, {'pos':'v.', 'zh':'淹没'}])
    return make_item('book','pdf','word','target','u01',40,data,None)


def test_clearing_a_source_block_reopens_manual_review():
    checked = target()
    blocked = dict(checked, state='pending', reason='page_text_mismatch')
    assert not preserve_review(blocked, checked)
    assert not preserve_review(checked, blocked)
    assert preserve_review(blocked, blocked)
    assert preserve_review(dict(checked, state='rejected', reason='incorrect translation'), checked)
    assert not preserve_review(dict(checked, reason='source_withdrawn'), checked)
    assert not preserve_review(dict(checked, fingerprint='previous'), checked)


def test_pdf_continuations_and_author_initials_need_the_start_of_the_sentence():
    assert page_check('Chinese characters are symbols.', ['... years. The', 'Chinese characters are symbols.']) == 'check_start'
    assert page_check('Chi promotes calm.', ['Often described as thought in motion, Tai', 'Chi promotes calm.']) == 'check_start'
    assert page_check('Rowling is the author.', ['J.K. Rowling is the author.']) == 'check_start'
    assert page_check('Rowling is the author.', ['J. K.', 'Rowling is the author.']) == 'check_start'
    assert page_check('We all agree.', ['They won.', 'We all agree.']) == 'single_block'
    assert page_check('J.K. Rowling is the author.', ['J.K. Rowling is the author.']) == 'single_block'
    assert spoken_text('J.K. Rowling is the author.') == 'J K Rowling is the author.'


def test_isolated_ocr_letters_in_glosses_need_review():
    for gloss in ('U妈妈', 'J顶峰', '吸引l力', '特有的 J', '用l旧的', '里格（l旧时长度单位）'):
        assert stray_gloss_letter(gloss)
    for gloss in ('T恤衫', 'X光', '我（I 的宾格形式）', '男人（man的复数）', '用于第一人称代词 I 后'):
        assert not stray_gloss_letter(gloss)


def test_capture_preserves_multiple_parts_and_meanings():
    initial = [{'pos':'n.','zh':'洪水；水灾'}]
    assert glossary_senses(initial,'flood/fld/n.洪水；水灾 v.淹没 75') == [
        {'pos':'n.','zh':'洪水'},{'pos':'n.','zh':'水灾'},{'pos':'v.','zh':'淹没'}]
    expected = [{'pos':'n.','zh':'洪水'},{'pos':'n.','zh':'水灾'}]
    assert glossary_senses(initial,'flood n.洪水 v.��',True)==expected
    assert glossary_senses(initial,'unrelated n.桌子 v.布置',True)==expected
    result = glossary_senses(initial,'flood /flʌd/ n. 洪水，水灾；大量 vi. & vt. 淹没，泛滥；大量涌入；充满 (23)',True)
    assert len(result)==5 and result[2]==dict(pos='vi. & vt.', zh='淹没，泛滥')


@pytest.mark.parametrize('gloss', ['什么尖版社', '鼻子北师', '火车北师师大版', '桌子教育科', '你好1我', '玩要', '玉兔”月球车', '“旅行者一号'])
def test_reject_watermark_and_adjacent_row_artifacts(gloss):
    with pytest.raises(ValueError):
        validate('word',gloss,'')
    validate('publish','出版','')


def test_restored_entry_requires_exact_original_inventory():
    book = dict(edition='primary-en-f7f30e06bd11',entries=[dict(term='other',unit=1)]*151)
    with pytest.raises(ValueError):
        list(restored_entries(book))
    book['entries'][101] = dict(term='afraid',unit=6,file_page=91,column=1)
    row, = restored_entries(book)
    assert (row['term'],row['zh'],row['unit'],row['file_page'])==('monster','怪物',6,91)
    book['entries'].append(row)
    with pytest.raises(ValueError):
        list(restored_entries(book))


def test_inflection_variants_do_not_become_a_meaning():
    from tools.textbook_evidence import parse_glossary
    actual = parse_glossary('quit /kwɪt/ vi. & vt. （quit/quitted, quit/quitted） 停止；戒掉')
    assert actual == [dict(pos='vi. & vt.', zh='停止'), dict(pos='vi. & vt.', zh='戒掉')]


def test_inline_abbreviation_is_not_a_gloss_or_part_of_speech():
    from tools.textbook_evidence import parse_glossary
    base = [dict(pos='abbr.', zh='科幻小说(或影片等)')]
    assert glossary_senses(base, 'science fiction (informal sci-fi; abbr. SF) 科幻小说(或影片等)') == [
        dict(pos='', zh='科幻小说(或影片等)')]
    assert parse_glossary('barbecue n. (abbr. BBQ) 户外烧烤；烤架') == [
        dict(pos='n.', zh='户外烧烤'), dict(pos='n.', zh='烤架')]
    assert parse_glossary('BCE abbr. 公元前') == [dict(pos='abbr.', zh='公元前')]


def test_review_blocks_mixed_parts_of_speech_when_ocr_loses_the_separator():
    from tools.review_textbooks import BLOCKED
    from tools.textbook_evidence import parse_glossary, unresolved_parts_of_speech

    assert 'unresolved_pos' in BLOCKED
    assert unresolved_parts_of_speech('award n. 奖 v授予', [dict(pos='n.', zh='奖；授予')])
    assert unresolved_parts_of_speech('escape n.&v逃跑', [dict(pos='n.', zh='&v逃跑')])
    assert not unresolved_parts_of_speech('average /ˈæv(ə)rɪdʒ/ adj. 平均的', [dict(pos='adj.', zh='平均的')])
    for label in ('train vt. & vi. 训练，培训 n. 火车，列车', 'aid n. & v. 援助；帮助'):
        assert not unresolved_parts_of_speech(label, parse_glossary(label))
    senses = parse_glossary('limit n. 限制；限度 v. 限制；限定')
    assert [s['pos'] for s in senses if s['zh']=='限制'] == ['n.', 'v.']


def test_usage_notes_are_part_of_the_gloss():
    from tools.course_quality import corrections
    for slug, expected in {
        'jj-en-senior-selective2-e91a4a74/vocab-147': ['（政府给予的）福利', '幸福'],
        'jj-en-senior-selective3-05820cdb/vocab-020': ['（在品质上）更好的', '占优势的'],
        'jj-en-senior-selective3-05820cdb/vocab-250': ['悖论', '矛盾的人（或事物、情况）'],
    }.items():
        zh = corrections()[slug][1][1]
        assert [s['zh'] for s in glossary_senses([dict(zh=zh)], '')] == expected
    clean = glossary_senses([dict(zh='幸福，健康；福利')], 'welfare n.幸福，健康；福利 」(59)')
    assert clean[-1] == dict(pos='n.', zh='福利')


def test_secondary_errata_keep_source_and_all_senses(monkeypatch):
    from tools import course_quality

    book = dict(edition='book', entries=[
        dict(term='flood', zh='洪水；淹没', phonetic='bad',
             senses=[dict(pos='n.', zh='洪水'), dict(pos='v.', zh='淹没')]),
        dict(term='Jade', zh='玉兔”月球车', senses=[dict(pos='n.', zh='玉兔”月球车')]),
    ])
    edits = {'book/vocab-001': (('flood','洪水','bad'), ('flood','洪水','flʌd')),
             'book/vocab-002': (('Jade','玉兔”月球车',''), ('Jade Rabbit','“玉兔”月球车',''))}
    monkeypatch.setattr(course_quality, 'corrections', lambda: edits)
    original = deepcopy(book)
    fixed = list(course_quality.secondary_entries(book))
    assert book == original
    assert fixed[0] == dict(original['entries'][0], phonetic='flʌd')
    assert fixed[1]['term'] == 'Jade Rabbit'
    assert fixed[1]['senses'] == [dict(pos='n.', zh='“玉兔”月球车')]
    assert list(course_quality.secondary_entries(dict(book, entries=fixed))) == fixed
    edits['book/vocab-001'] = (('flood','洪水','bad'), ('flood','水灾','flʌd'))
    with pytest.raises(ValueError, match='逐义项'):
        list(course_quality.secondary_entries(book))
    book['entries'][0]['term'] = 'flooding'
    with pytest.raises(ValueError, match='教材源已更改'):
        list(course_quality.secondary_entries(book))


def test_glossary_audio_preserves_both_objects():
    assert textbook_utterance('look at sb/sth')=='look at somebody or something'
    assert textbook_utterance('MR')=='mister'
    assert textbook_utterance('Sputnik 1')=='Sputnik One'
    assert textbook_utterance('Voyager 1')=='Voyager One'
    assert textbook_utterance('Soyuz 11')=='Soyuz Eleven'


def test_draft_flags_are_independent_of_source_release():
    en = 'I have a book.'
    assert page_check(en, [en]) == 'single_block'
    assert page_check(en, ['I have', 'a book.']) == 'verify_image'
    assert page_check(en, [en,en]) == 'repeated'
    assert page_check(en, ['B '+en]) == 'check_start'
    assert page_check('Thompson walked home.', ['Mrs. Thompson walked home.']) == 'check_start'
    assert page_check('Good morning, Mr.', ['Good morning, Mr. Brown.']) == 'check_end'
    assert page_check('Good morning, Mr. Brown.', ['Good morning, Mr. Brown.']) == 'single_block'
    assert normalize('▁这是一本书吗?.') == '这是一本书吗？'
    assert not flags(en, '我有一本书。', 'single_block')
    assert 'negation' in flags("I don't like milk.", '我喜欢牛奶。', 'single_block')
    assert 'ocr' in flags('His shoes we re wet.', '他的鞋湿了。', 'single_block')
    assert 'instruction' in flags('Listen and repeat.', '听录音并跟读。', 'single_block')


def test_context_phrase_requires_one_exact_reviewed_span():
    source = dict(kind='sentence',fingerprint='current',unit='u01',en='I looked at them in panic.')
    assert checked_span(source,'current','in panic','惊慌地') == (17,25)
    for override in (dict(fingerprint='changed'),dict(extension=True),dict(unit=None),
                     dict(en='I looked at them in panic and ran in panic.'),
                     dict(en='I looked at them in panicked silence.')):
        with pytest.raises(ValueError):
            checked_span({**source,**override},'current','in panic','惊慌地')
    row = dict(id='s1',line=source['en'])
    phrase = dict(id='p1',source_sentence='s1',line='in panic',clue='惊慌地')
    assert not spotlight({**row,'id':'s2'}, [phrase])
    _,answer,refs=spotlight(row,[phrase])
    assert answer==['4','5'] and refs==[row,phrase]


@pytest.mark.parametrize('term,sentence,found',[
    ('lie in','The difficulty lies in the timing.', 'lies in'),
    ('bring … into focus','It brings the problem into focus.', 'brings the problem into focus'),
    ('bring … into focus','It brings into focus the whole problem.', 'brings into focus'),
    ('have','He had a dog.', 'had'),
    ('cat','The cats are playing.', 'cats'),
    ('tooth','I brush my teeth.', 'teeth'),
    ('he','She came home.', None),
    ('cat','The catalog is new.', None),
])
def test_match_form(term,sentence,found):
    match = pattern(term).search(sentence)
    assert (match[0] if match else None)==found


def test_candidates_have_no_unit_quota_or_auto_release():
    text = ' '.join(f'The flood covered the {word}.' for word in ('town','city','road','village','bridge','farm'))
    assert len(list(sentences(text,20)))==6
    assert not source_match('he','She likes cats.')
    assert source_match("It's sunny.",'He says “It’s sunny.”')
    pages = {7:dict(parts=[text,text],source='pdf',evidence='p07',section='unit',unit='u01'),
             8:dict(parts=[text],source='pdf',evidence='p08',section='unit',unit='u02')}
    items = {'word':target()}
    pairs = examples('book','pdf',pages,items,20)
    assert len(pairs)==6 and len(items)==7
    assert all(r['state']=='pending' and r['sense_no'] is None for r in pairs)
    assert all(r['file_page']==7 and r['state']=='pending' for r in items.values() if r['kind']=='excerpt')


class ReviewedConnection(MySQLCourseConnection):
    def __init__(self, records, binding=None):
        self.records = records
        self.binding = binding

    def execute(self, sql, params):
        if 'example_link' in sql:
            return [self.binding] if self.binding else []
        assert "r.state='approved'" in sql
        return [(x['edition_id'],x['id'],x['kind'],x['unit_id'],x['file_page'],x['payload_json'],
                 x['fingerprint'],x.get('locator_json'))
                for x in self.records if x['state']=='approved']


def test_extension_disappears_if_anchor_or_its_meaning_changes():
    import json
    word = target()
    row = make_item('book','pdf','book/extension-x/001','phrase',None,1,
                    dict(en='a flood',zh='一场洪水',extension=True),None)
    proof = dict(target='word',fingerprint=word['fingerprint'],sense=1,meaning=dict(pos='n.',zh='洪水'))
    row.update(state='approved',locator_json=json.dumps(dict(anchor='flood',extension_review=proof)))
    assert row['id'] in approved(ReviewedConnection([row,word]),'book')
    assert not approved(ReviewedConnection([row]),'book')
    for edit in [dict(sense=2),dict(fingerprint='obsolete'),dict(target='other')]:
        row['locator_json']=json.dumps(dict(anchor='flood',extension_review={**proof,**edit}))
        assert row['id'] not in approved(ReviewedConnection([row,word]),'book')


def test_missing_pending_rejected_or_modified_material_cannot_be_used():
    for status in ('approved','pending','rejected'):
        row = target()
        row['state'] = status
        index = approved(ReviewedConnection([row]),'book')
        params = ['target','word','u01','flood','洪水；水灾','word.wav','ref',40]
        assert allowed(index,*params) == (status=='approved')
        for n in range(len(params)):
            altered = params.copy()
            altered[n] = 'changed'
            assert not allowed(index,*altered)
    forged = deepcopy(target())
    forged['payload_json'] = forged['payload_json'].replace('洪水','洪灾')
    assert not approved(ReviewedConnection([forged]),'book')
    assert not allowed({},*params)


def test_links_require_two_approved_endpoints_correct_sense_and_same_unit():
    word = target()
    for unit,number,state,success in [('u01',2,'approved',True), ('u02',2,'approved',False),
                                      ('u01',3,'approved',False),('u01',2,'pending',False)]:
        sentence = make_item('book','pdf','line','sentence',unit,9,dict(en='They flood the field.'),None)
        sentence['state'] = state
        fp = digest(word['fingerprint'],sentence['fingerprint'],'flood')
        conn = ReviewedConnection([word,sentence],('word','line','flood',number,fp))
        assert bool(list(links(conn,'book')))==success


def test_context_phrase_withdrawn_or_changed_parent_is_not_released():
    parent = make_item('book','pdf','line','sentence','u01',7,dict(en='I looked at them in panic.'),None)
    phrase = make_item('book','pdf','span','phrase','u01',7,dict(
        en='in panic',source_sentence='line',sentence_fingerprint=parent['fingerprint']),None)
    assert 'span' in approved(ReviewedConnection([parent,phrase]),'book')
    parent['state']='rejected'
    assert 'span' not in approved(ReviewedConnection([parent,phrase]),'book')
    newer = make_item('book','pdf','line','sentence','u01',7,dict(en='I left in panic.'),None)
    assert 'span' not in approved(ReviewedConnection([newer,phrase]),'book')


def test_plural_suffix_alternatives_must_stay_separate():
    from tools.course_quality import corrections, secondary_entries
    before, after = corrections()['pep-en-senior-compulsory1-cd1b44e5/vocab-276']
    assert after == ('volcano', '（pl. -oes or -os）火山', before[2])
    validate(*after)
    validate('bacterium', '(pl.-ria)细菌', '')
    for bad in (before[1], '(pl. -oes or-os)火山', '(pl. -oesor -os)火山'):
        with pytest.raises(ValueError, match='复数形式'):
            validate('volcano', bad, '')
        with pytest.raises(ValueError, match='复数形式'):
            list(secondary_entries(dict(edition='unseen', entries=[
                dict(term='volcano', zh=bad, senses=[dict(pos='n.', zh=bad)])])))


def test_primary_column_bleed_and_numbered_gloss_refs():
    from tools.capture_primary_batch import printed_reference, record_reference
    from tools.course_quality import checked_entries

    for term, text in [('buy','买6 也;还'), ('nine',"九' clock (表示整点)......点钟")]:
        with pytest.raises(ValueError):
            validate(term, text, '')
    validate('league','里格（相当于3英里）','')
    row = dict(term='colour',zh='颜色；为……着色')
    assert printed_reference('(2) (用颜料、') is None
    for line in ('colour (1) 颜色 p. 66','为……着色 p. 70'):
        record_reference(row,int(printed_reference(line)[1]))
    assert (row['reference_page'],row['additional_references'])==(66,[70])
    with pytest.raises(ValueError,match='逐义核对'):
        list(checked_entries(dict(edition='new-book', entries=[row])))


def test_only_verified_wraparound_lines_may_complete_an_unfinished_definition(monkeypatch):
    from tools.capture_primary_batch import finish_column
    from tools.course_quality import checked_entries, PRIMARY_REFERENCES
    row = dict(term='Mr',zh='(用于男子的姓氏或',file_page=92,column=1)
    book = dict(edition='new-book',entries=[row])
    with pytest.raises(ValueError,match='截断'):
        list(checked_entries(book))
    loc = dict(text='姓名前)先生 p. 8',column=2,y=82)
    assert not finish_column('another-book',92,row,loc)
    assert not finish_column('bab0d025267da3c6',92,row,dict(loc,text='姓名前)先生 p. 9'))
    assert finish_column('bab0d025267da3c6',92,row,loc)
    assert row['zh']=='(用于男子的姓氏或姓名前)先生' and row['reference_page']==8
    assert row['continuations'][0]['raw']==loc['text']
    monkeypatch.setitem(PRIMARY_REFERENCES, 'new-book/vocab-0001', ('colour',70,(66,70)))
    book['entries'] = [dict(term='colour',zh='颜色；为……着色',reference_page=66,additional_references=[71])]
    with pytest.raises(ValueError,match='逐义核对'):
        list(checked_entries(book))


def test_restore_right_column_preserves_original_identifiers():
    book = dict(edition='primary-en-bab0d025267d', entries=[dict(term='other',unit=4)]*116,
                units=[dict(no=6,file_page=94)])
    for i,term in enumerate(['buy','tomorrow','make','candy'],104):
        book['entries'][i-1]=dict(term=term,unit=5,file_page=94,column=1)
    book['entries'][108]=dict(term='have',unit=6,file_page=95,column=1)
    restored = list(restored_entries(book))
    assert len(restored)==20
    fish = next(r for r in restored if r['term']=='fish')
    assert (fish['unit'],fish['file_page'],fish['column'],fish['reference_page'],fish['zh'])==(6,94,2,70,'鱼肉')
    assert book['entries'][103]['term']=='buy'
    book['units'][0]['file_page']=95
    with pytest.raises(ValueError):
        list(restored_entries(book))


def test_incomplete_restoration_cannot_generate_links():
    assert {'awaiting_lesson','source_review_required','not_a_phrase','headword_mismatch'} <= BLOCKED
    target=make_item('b','p','t','target','b/u01',90,dict(en='fish',zh='鱼肉',senses=[dict(pos='',zh='鱼肉')]),'awaiting_lesson')
    sentence=make_item('b','p','s','sentence','b/u01',70,dict(en='I like fish.',zh='我喜欢吃鱼。'),None)
    assert not examples('b','p',{},dict(t=target,s=sentence),11)


def test_preserve_pos_lists_and_only_use_proven_card_labels():
    from tools.textbook_evidence import parse_glossary
    assert parse_glossary('attack /a/ n., vi. &vt.攻击;抨击')==[
        dict(pos='n., vi. & vt.',zh='攻击'),dict(pos='n., vi. & vt.',zh='抨击')]
    base=[dict(pos='',zh='表演；演出（动词）')]
    assert [s['pos'] for s in glossary_senses(base,'perform vi. & vt. 表演；演出',transcribed=True)]==['vi. & vt.']*2
    for proof in ('perform n. 表演；演出','perform v. 做；演出'):
        assert all(not s['pos'] for s in glossary_senses(base, proof, transcribed=True))


def test_native_word_spacing_and_separate_voices():
    from tools.textbook_evidence import separate_readings
    from tools.verify_teaching_release import verify_decisions
    source='breakthrough /x/ n. 重大进展'
    senses=[dict(pos='n.',zh='重大进展')]
    assert glossary_problem('break through','重大进展',senses,source,senses,native=True)=='headword_mismatch'
    assert glossary_problem('breakthrough','重大进展',senses,source,senses,native=True) is None
    hyphenated = '*best-seller /x/n. 畅销书'
    noun = [dict(pos='n.',zh='畅销书')]
    assert glossary_problem('best seller','畅销书',noun,hyphenated,noun)=='headword_mismatch'
    assert glossary_problem('best-seller','畅销书',noun,hyphenated,noun) is None
    assert separate_readings('bow /bəʊ/ n. 弓 /baʊ/ vi. 鞠躬')
    assert not separate_readings('nail /neɪl/ n. 指甲 vt. 钉牢')
    assert not separate_readings('nail /neɪl/ n. 指甲 /neɪl/ vt. 钉牢')
    with pytest.raises(ValueError,match='sense-specific'):
        verify_decisions([dict(id='bow',requires_sense_audio=True)],b'')


def test_pronunciation_risk_cross_checks_the_same_grammatical_categories():
    from tools.textbook_evidence import sense_audio_risks
    one = dict(en='bow',raw='bow /bəʊ/ n. 弓 /baʊ/ vi. 鞠躬',senses=[dict(pos='n.'),dict(pos='vi.')])
    two = dict(en='bow',raw='bow n. 弓 v. 鞠躬',senses=[dict(pos='n.'),dict(pos='v.')])
    verb = dict(en='bow',raw='bow v. 点头',senses=[dict(pos='vi. & vt.')])
    other = dict(two,en='nail')
    explicit, related = sense_audio_risks(enumerate([one,two,verb,other]))
    assert explicit=={0} and related=={1}


def test_colour_order_ignores_names_and_idioms():
    en="They're pink, blue and orange."
    assert not complete_sentence(en,'它们是粉色、橙色和蓝色的。')
    assert complete_sentence(en,'它们是粉色、蓝色和橙色的。')
    assert complete_sentence("It's white and black.",'它是黑白相间的。')
    assert complete_sentence('Hello, Mr Green and Mrs Green!', '格林先生、格林夫人，你们好！')


def test_new_phrase_must_not_be_appended_to_last_meaning(monkeypatch):
    with pytest.raises(ValueError):
        validate('estate','庄园;住宅区;工业区 (real)estate agent 房地产经纪人','')
    validate('estate','庄园；住宅区；工业区','')
    from tools.course_quality import secondary_entries
    book = dict(edition='pep-en-senior-selective4-f886f18f',stage='高中',
                entries=[dict(term='other',unit=1,senses=[dict(zh='其他')])]*327)
    book['entries'][284] = dict(term='estate',unit=5,column=1,file_page=117,phonetic='ɪˈsteɪt',
                                zh='庄园;住宅区;工业区 (real)estate agent 房地产经纪人',
                                senses=[dict(pos='n.',zh='庄园;住宅区;工业区 (real)estate agent 房地产经纪人')])
    from tools import course_quality
    key = book['edition'] + '/vocab-285'
    change = course_quality.corrections()[key]
    monkeypatch.setattr(course_quality, 'corrections', lambda: {key:change})
    entries=list(secondary_entries(book))
    assert entries[284]['senses']==[dict(pos='n.',zh='庄园；住宅区；工业区')]
    assert entries[327]['term']=='(real) estate agent' and entries[327]['unit']==5
    assert entries[327]['senses']==[dict(pos='',zh='房地产经纪人')]
