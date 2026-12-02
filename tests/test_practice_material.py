from deyan.archive_exercises import archive_section, practice_material, student_questions
from deyan.paper_outline import PrintedGroup


def test_archive_material_centers_headings_and_reflows_pdf_wraps():
    body = 'Ann thinks in pictures.When she was a child she could see vivid scenes'
    blocks = [{'text': x} for x in ('Summary Writing', '21.Ann Grand:a visual thinker', body,
                                   'in her head,like a film.', 'Her new work uses this ability.',
                                   'Hereford, Herefordshire', 'U.S. is not a prose break.')]
    content = dict(archive_interactive=1, exam_material=[dict(label='概要写作', blocks=blocks)])
    view = practice_material(content)[0]['blocks']
    assert [b['source_role'] for b in view] == ['title','title','body','body','subtitle','body']
    assert view[1]['text'] == '21. Ann Grand: a visual thinker'
    assert view[2]['text'] == 'Ann thinks in pictures. When she was a child she could see vivid scenes in her head, like a film.'
    assert view[-1]['text'] == 'U.S. is not a prose break.'
    assert content['exam_material'][0]['blocks'] == blocks and blocks[2]['text'] == body


def test_styled_original_paragraphs_are_preserved():
    blocks = [dict(text='Heading', runs=[dict(text='Heading')], css={'text-align':'right'})]
    groups = [dict(label='阅读理解 A 篇', blocks=blocks)]
    assert practice_material(dict(exam_material=groups)) is groups
    assert practice_material(dict(exam_material=groups,archive_interactive=1))[0]['blocks'] == blocks


def test_summary_heading_does_not_center_the_directions():
    content = dict(archive_interactive=1, exam_material=[dict(label='概要写作',
        blocks=[dict(text='IV. Summary Writing Directions: Read the following passage.')])])
    blocks = practice_material(content)[0]['blocks']
    assert [b['source_role'] for b in blocks] == ['title', 'directions']
    assert blocks[0]['text'] == 'IV. Summary Writing'


def test_listening_worked_example_is_hidden_only_in_student_material():
    rows = ['Listen and choose.', '例: How much is the ticket?', 'A. £2. B. £3. C. £4.', '答案是C.']
    blocks = [{'text': row} for row in [*rows,'Listen to the first conversation.']]
    for archive in (0,1):
        content = dict(archive_interactive=archive,exam_material=[dict(label='听力第一节',blocks=blocks)])
        assert [b['text'] for b in practice_material(content)[0]['blocks']] == [rows[0],blocks[-1]['text']]
        assert content['exam_material'][0]['blocks'] == blocks


def test_choice_archive_drops_numbered_worked_example_and_recovers_compact_options():
    rows = ['Choose the best answer.', '例:', '1. Worked question?',
            'A.Example B.Other C.Sample', '答案是C。', '1. What happened?',
            'A.It rained. B.It snowed.    C.It cleared.', '2. What was next?',
            'A. Call B.Email   C. Wait']
    group = PrintedGroup('听力第一节','听力','听力',list(enumerate(rows,1)),1,2)
    _, material, questions = archive_section(group)
    assert [b['text'] for b in material]==[rows[0]]
    assert [q['stem'] for q in questions]==[rows[5][3:],rows[7][3:]]
    assert questions[0]['options']==['It rained.','It snowed.','It cleared.']
    assert questions[1]['options']==['Call','Email','Wait']
    assert all(q['answer'] is None for q in questions)


def test_old_rich_annotations_are_removed_without_hiding_legitimate_passage_or_changing_key():
    sample = 'Studies show the answer is a big YES.'
    paragraph = 'A sentence. 【答案】 B'
    blocks = [dict(text=sample),dict(text=paragraph,runs=[dict(text=paragraph)],css={'text-align':'center'}),
              dict(text='参考答案'),dict(text='1 B 2 C 3 A 4 D')]
    cleaned = practice_material({'exam_material':[{'label':'阅读理解 A 篇','blocks':blocks}]})
    assert cleaned[0]['blocks']==[blocks[0],dict(text='A sentence.',css={'text-align':'center'})]
    question = dict(stem='What changed? 【答案】 B',word_stem=[dict(text='What changed? 【答案】 B')],
                    options=['Lighter','Darker 【答案】 B'],word_options=[], answer=1)
    public, = student_questions([question])
    assert public['stem']=='What changed?' and 'word_stem' not in public
    assert public['options']==['Lighter','Darker'] and public['answer']==1
    assert question['word_stem']


def test_multiline_answer_annotations_do_not_escape_the_student_view():
    question = dict(stem='Read the notice.\nWhat changed?\n参考答案\nB',
                    options=['Option A\n【解析】 Do not show this'],answer=0)
    cleaned, = student_questions([question])
    assert cleaned['stem']=='Read the notice.\nWhat changed?'
    assert cleaned['options']==['Option A']
