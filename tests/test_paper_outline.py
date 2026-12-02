from flask import Flask

from deyan.paper_outline import split_source
from deyan.public_locale import learner_ui


def groups(*lines):
    return split_source((1,line) for line in lines)


def test_cloze_range_recovers_dropped_choice_punctuation():
    result = groups('第一部分 知识运用（共两节，30分）', '第一节（共3小题）',
                    '阅读下面短文，掌握其大意，从每题所给的四个选项中选出最佳选项。',
                    'This ___1___ quiz can ___2___ useful examples for practice ___3___.',
                    '1. A. no B. yes', '2  A. test B. run', '3. A. here B. there')
    assert [(row.topic,row.first,row.last) for row in result]==[('完形填空',1,3)]


def test_listening_with_late_playback_and_ocr_heading_keeps_the_printed_numbering():
    result = groups('第一部分 听力（1-20小题）在笔试结束后进行。（共2小题）',
                    '听下面2段对话，回答小题。', '1. First question?', '2. Second question?',
                    '第二都分 阅读（共两节，50分）', '第一节（共3小题）',
                    'Read this short example passage and choose from four choices.',
                    '1. First question?', '2. Second question?', '3. Third question?')
    assert [(row.topic,row.first,row.last) for row in result]==[('听力',1,2),('阅读理解',1,3)]


def test_subtitles_cover_english_headings_and_unnumbered_writing():
    result = groups('П. Grammar and Vocabulary.', 'Section A',
                    'Directions: Beneath each of the following sentences there are four choices.',
                    '25. First question?', '26. Second question?',
                    'III. Reading Comprehension[来源:练习]', 'Section B',
                    '(A)', 'A short reading paragraph introduces this section.', '27. First question?', '28. Second question?',
                    '(B)', 'Another short reading paragraph introduces this section.', '29. Third question?', '30. Fourth question?',
                    'Ⅱ Guided Writing', 'Directions: Write an English composition in 120 words.')
    assert [(row.label,row.first,row.last) for row in result]==[
        ('单项填空',25,26),('阅读理解 A 篇',27,28),('阅读理解 B 篇',29,30),('书面表达',None,None)]


def test_written_beijing_paper_does_not_invent_absent_sections_and_locale_is_display_only():
    result = groups('第一部分 书面表达（共一节，20分）','第一节（共1小题）','44. 请给朋友写一封信，分享你的学习经历。')
    assert [row.topic for row in result]==['应用文']
    original = '2024年高考英语试卷（北京）（机考 无听力）'
    app = Flask(__name__)
    with app.test_request_context(headers={'Cookie':'deyan_locale=en'}):
        assert learner_ui(original)=='2024 Gaokao English · Beijing Paper · No listening section'
        assert learner_ui('2025年高考英语试卷（新课标Ⅱ卷）')=='2025 Gaokao English · New Curriculum Standard Paper II'
        assert learner_ui('书面表达 · 二 节')=='Writing · Section 2'
        assert learner_ui('听力 A 节')=='Listening section A'
        assert learner_ui('请给朋友写一封信')=='请给朋友写一封信'
    with app.test_request_context():
        assert learner_ui(original)==original


def test_pdf_bubbles_and_standalone_paragraph_numbers():
    result = groups('I. Listening Comprehension', 'Section A', '（   ）1. A. Go home.',
                    '（   ） 2. A. Read more.', '（   ）3. A. Meet friends.',
                    'III. Reading Comprehension', 'Section C',
                    'Directions: Choose the most suitable heading from A-F. There is one extra heading.',
                    '76 .', 'First example paragraph.', '77.', 'Second example paragraph.', '78.', 'Third example paragraph.')
    assert [(r.topic,r.first,r.last,r.summary()['count']) for r in result] == [
        ('听力',1,3,3),('段落匹配',76,78,3)]


def test_mixed_underlines_in_listening_table_and_cloze_wrapped_number():
    result = groups('I. Listening Comprehension', 'Section C', 'Directions: Fill in the numbered blanks.',
                    'Name: _____17_____', 'Street:     18      .', 'Time:    19    .',
                    'II. Cloze', 'For each blank in the following passage there are four words or phrases.',
                    '52   First line of a wrapped passage.', '50. A. one B. two C. three D. four',
                    '51. A. one B. two C. three D. four', '52. A. one B. two C. three D. four')
    assert [(r.topic,r.first,r.last) for r in result] == [('听力',17,19),('完形填空',50,52)]
