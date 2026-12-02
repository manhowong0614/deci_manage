"""Build the same question controls from sections recovered out of original papers."""
import re

from deyan.bank_content import is_graded
from deyan.courses import MAX_QUESTIONS
from deyan.exam_import import blank_outlines, gap_choice, grammar, numbered, writing
from deyan.exam_source import filter_source, visible_source
from deyan.exam_word import BLANK, pieces
from deyan.paper_outline import NUMBER, SPACED_BLANK, WRITING_TOPICS, normalized


ARCHIVE_INTERACTION_VERSION = 1
PAGE_NOISE = re.compile(r'^(?:第\s*\d+\s*页\s*(?:[|｜/]|共)?\s*(?:共\s*)?\d+\s*页?|高考英语试[卷题]\s*第\s*\d+\s*页.*)$')
BLANK_MARK = re.compile(r'_{2,}\s*\(?\s*(\d{1,3})\s*\)?\s*_{2,}|\[\s*(\d{1,3})\s*\]|(?<=\s)(\d{1,3})\s*_{3,}')


def clean_lines(group):
    rows = []
    for _,line in group.lines:
        line = normalized(line)
        line = re.sub(r'\[来源[^\]]{0,100}\]', '', line).strip()
        if line and not PAGE_NOISE.fullmatch(line):
            rows.append({'text':line})
    yield from (value for row in filter_source(rows) if (value:=visible_source(row['text'])))


def blank_line(line, expected):
    def rewrite(match):
        n = next(n for n in match.groups() if n is not None)
        return f' ___{n}___ ' if int(n) in expected else match[0]
    return SPACED_BLANK.sub(rewrite,BLANK_MARK.sub(rewrite,line))


def choice_rows(lines, expected, cloze=False):
    """Do not mistake a wrapped passage blank or an out-of-range date for a new item."""
    starts = []
    for i,line in enumerate(lines):
        match = NUMBER.match(line)
        if not match:
            continue
        n = int(match[1])
        if n not in expected or (cloze and not re.match(r'A\s*[.、)]', match[2])):
            continue
        starts.append((i,n,match[2]))
    if [n for _,n,_ in starts]!=list(expected):
        return None
    known = {i:f'{n}. {tail}' for i,n,tail in starts}
    first = starts[0][0]
    rows = [dict(text=known.get(i,line),question_anchor=i in known) for i,line in enumerate(lines)]
    return rows[:first],rows[first:]


def archive_section(group):
    """Only return interactive items if every expected number/type can be represented."""
    lines = list(clean_lines(group))
    expected = range(group.first,group.last+1) if group.first is not None and group.last is not None else ()
    topic = group.topic
    if not lines:
        return None
    try:
        if topic in ('阅读理解','听力','完形填空','单项填空') and expected:
            source = choice_rows(lines,expected,cloze=topic=='完形填空')
            if not source:
                return None
            material,items = source
            parsed = None
            for compact in (False, True):
                for count in ((3,4) if topic=='听力' else (4,)):
                    try:
                        parsed = numbered(items,group.label,count,answer_rows=topic=='完形填空',
                                          anchors_only=True,compact=compact)
                        break
                    except ValueError:
                        pass
                if parsed:
                    break
            if not parsed or [q['number'] for q in parsed['questions']]!=list(expected):
                return None
            if topic=='完形填空':
                material = [{'text':blank_line(row['text'],expected)} for row in material]
                snippets = blank_outlines(material)
                for q in parsed['questions']:
                    q['outline'] = snippets.get(q['number'])
            return group.label,material,parsed['questions']
        if topic=='阅读表达' and expected:
            source = choice_rows(lines,expected)
            if not source:
                return None
            # Written reading questions are not writing tasks and keep their printed stems.
            material,items = source
            result = []
            for item in items:
                if item['question_anchor']:
                    match = NUMBER.match(item['text'])
                    result.append(dict(number=int(match[1]),type='written',stem=match[2],reference='',explanation=''))
                elif result and len(result[-1]['stem'])+len(item['text'])<1000:
                    result[-1]['stem'] += ' '+item['text']
            if result:
                return group.label,material,result
        if topic in ('七选五','语法填空','选词填空') and expected:
            rows = [dict(text=blank_line(line,expected)) for line in lines]
            parsed = gap_choice(rows) if topic=='七选五' else grammar(rows)
            if [q['number'] for q in parsed['questions']]==list(expected):
                if topic=='选词填空':
                    for q in parsed['questions']:
                        q['stem'] = '根据原卷词库填写答案。'
                return group.label,parsed['blocks'],parsed['questions']
            return None
        if topic in WRITING_TOPICS:
            rows = [dict(text=line) for line in lines]
            if expected and len(expected)==1:
                try:
                    parsed = writing(rows,topic)
                    if parsed['questions'][0]['number']==expected[0]:
                        return topic,rows,parsed['questions']
                except ValueError:
                    pass
            return topic,rows,[dict(number=group.first,type='written',stem=f'按材料要求完成{topic}。',reference='',explanation='')]
    except ValueError:
        return None
    return None


def interactive_archive(content, groups):
    """Use unique internal indices while displaying the numbers printed by each paper."""
    parsed = [(group,archive_section(group)) for group in groups]
    if not any(section for _,section in parsed):
        return content
    questions, materials = [], []
    for group, section in parsed:
        if section:
            label,blocks,items = section
        else:
            label,blocks = group.label,[dict(text=line) for line in clean_lines(group)]
            items = [dict(number=group.first,type='written',stem=label,archive_group=True,reference='',explanation='')]
        first = len(questions)+1
        numbers = {}
        for q in items:
            n = len(questions)+1
            printed = q['number']
            if printed is not None:
                numbers[printed] = n
            outline = q.get('outline') or ''
            if printed is not None:
                outline = outline.replace(f'〔{printed}〕',f'〔{n}〕')
            questions.append({**q,'number':n,'printed_number':printed,'outline':outline})
        materials.append(dict(label=label,blocks=[display_block(x,numbers) for x in blocks],first=first,last=len(questions),
                              printed_first=group.first,printed_last=group.last,archive_group=section is None,
                              source_page=group.lines[0][0]))
    if len(questions)>MAX_QUESTIONS:
        return content
    return {**content,'material':'','questions':questions,'exam_material':materials,
            'graded_count':sum(is_graded(q) for q in questions),'archive_interactive':ARCHIVE_INTERACTION_VERSION}


def recovery_improves(previous,revised):
    """Compare verified questions by section and printed number across editions."""
    from collections import Counter

    def verified(content):
        questions = {q['number']:q for q in content.get('questions', [])}
        return Counter((group['label'],q.get('printed_number'),q.get('type','choice'))
                       for group in content.get('exam_material',[])
                       for n in range(group['first'],group['last']+1)
                       if (q:=questions.get(n)) and not q.get('archive_group'))

    return verified(previous) < verified(revised)


def display_block(block,numbers):
    if not numbers or not (copy:=block.get('text')) or not BLANK.search(copy):
        return block
    copy=BLANK.sub(lambda m:f'___{numbers[int(m[1])]}___' if int(m[1]) in numbers else m[0], copy)
    printed = {v:k for k,v in numbers.items()}
    return {'text':copy,'runs':[{'css':{},'parts':[dict(part,display=printed.get(part['blank'],part['blank']))
             if 'blank' in part else part for part in pieces(copy)]}],'css':{}}


PASSAGE_LETTER = re.compile(r'[A-F]')
WRITING_HEADER = re.compile(r'^((?:[IVX]+[.．]?\s+)?(?:Summary|Continuation) Writing)(?:\s+(Directions?[:：].*))?$',re.I)
PASSAGE_SUBHEAD = re.compile(r"[A-Z][A-Za-z'’\-]+(?:[ ,]+[A-Z][A-Za-z'’\-]+){1,5}")
TERMINAL = re.compile(r'[.!?。？！:：]["”’»\)\]]*$')
SOURCE_LIST_ITEM = re.compile(r'^(?:\(?\d{1,3}[.)、]|[A-G][.)、]|[•●◆]|第\s*[一二三四五六七八九十]+\s*[节部分])')
ENGLISH_LINE = re.compile(r'^["“‘(]*[A-Za-z]')
MISSING_COMMA_SPACE = re.compile(r'(?<=[A-Za-z]),(?=[A-Za-z])')
MISSING_STOP_SPACE = re.compile(r"\b([A-Za-z]{3,})\.(?=[A-Z][a-z]{1,16}\b)(?![A-Z][a-z]+\.[A-Z]\.)")
ABBREVIATIONS = {'mrs','miss','prof','rev','gen','maj','col','capt','sgt','etc','approx','fig','ave','inc','ltd'}


def source_role(line, position, after_letter, prose):
    if PASSAGE_LETTER.fullmatch(line) or WRITING_HEADER.fullmatch(line):
        return 'title'
    if re.match(r'^Directions?[:：]',line,re.I):
        return 'directions'
    if prose and position < 4 and len(line) <= 86 and not TERMINAL.search(line):
        if (after_letter and re.fullmatch(r"[A-Z][A-Za-z'’ ,&:–-]+", line)) or re.fullmatch(r'\d{1,3}\.\s*[A-Z][^.!?]+', line):
            return 'title'
    if prose and len(line) <= 44 and PASSAGE_SUBHEAD.fullmatch(line):
        return 'subtitle'
    if prose and ENGLISH_LINE.match(line) and not SOURCE_LIST_ITEM.match(line):
        return 'body'
    return ''


def source_spaces(line):
    line = MISSING_COMMA_SPACE.sub(', ', line)
    return MISSING_STOP_SPACE.sub(lambda m:m[0] if m[1].lower() in ABBREVIATIONS else m[0]+' ', line)


def practice_blocks(blocks):
    result = []
    for block in filter_source(blocks):
        line = block.get('text','')
        if line and PAGE_NOISE.fullmatch(normalized(line)):
            continue
        if 'table' in block:
            result.append(dict(block,table=[[dict(cell,blocks=practice_blocks(cell['blocks'])) for cell in row]
                                           for row in block['table']]))
            continue
        cleaned = visible_source(line)
        if line.strip() and cleaned != line:
            # The original rich runs can contain the very suffix being removed.
            if cleaned:
                result.append({**{k:v for k,v in block.items() if k!='runs'},'text':cleaned})
        else:
            result.append(block)
    return result


def student_questions(questions):
    result = []
    for q in questions:
        revised = dict(q)
        for field, rich in (('stem','word_stem'),('outline',None),('options','word_options')):
            value = q.get(field)
            if not value:
                continue
            clean = [visible_source(option) for option in value] if field=='options' else visible_source(value)
            if clean != value:
                if field=='options':
                    # Never change option positions or grading indices in a published version.
                    clean = [option or '请查看原卷选项' for option in clean]
                revised[field] = clean or ('请查看原卷题目' if field=='stem' else '')
                if rich:
                    revised.pop(rich,None)
        result.append(revised)
    return result


def student_outline(groups):
    return [dict(g,excerpt='\n'.join(visible_source(b['text']) for b in
                  filter_source({'text':ln} for ln in (g.get('excerpt') or '').splitlines())).strip()) for g in groups]


def practice_material(content):
    """Reflow extracted source for on-screen practice without editing the stored original."""
    groups = content.get('exam_material', [])
    archive = content.get('archive_interactive')
    result = []
    for group in groups:
        source = practice_blocks(group.get('blocks', []))
        if not archive:
            result.append(dict(group,blocks=source))
            continue
        blocks = []
        previous_line = ''
        prose = group.get('label','').startswith(('阅读','概要写作','读后续写','七选五','完形填空','语法填空'))
        for position, block in enumerate(source):
            line = block.get('text', '').strip()
            if not line or block.get('css') or block.get('table') is not None or block.get('figure'):
                blocks.append(block)
                previous_line = ''
                continue
            if not block.get('runs') and (header := WRITING_HEADER.fullmatch(line)) and header[2]:
                blocks.append(dict(block,text=header[1],source_role='title'))
                blocks.append(dict(text=header[2],source_role='directions'))
                previous_line = ''
                continue
            role = source_role(line, position, bool(PASSAGE_LETTER.fullmatch(previous_line)), prose)
            if not block.get('runs'):
                if role == 'body':
                    line = source_spaces(line)
                elif role == 'title':
                    line = re.sub(r'^(\d{1,3}\.)\s*(?=[A-Z])', r'\1 ', line)
                    line = re.sub(r':(?=[a-zA-Z])', ': ', line)
            if (role == 'body' and previous_line and len(previous_line) >= 50
                    and not TERMINAL.search(previous_line) and blocks[-1].get('source_role') == 'body'
                    and not block.get('runs') and not blocks[-1].get('runs') and not block.get('page_break')):
                blocks[-1]['text'] += ' ' + line
            else:
                blocks.append(dict(block, text=line, source_role=role))
            previous_line = line
        result.append(dict(group, blocks=blocks))
    return groups if groups == result else result
