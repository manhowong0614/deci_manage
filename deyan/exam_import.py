"""Parse the printed structure of a standard new Gaokao English DOCX."""
import io
import re
from pathlib import PurePosixPath
from functools import lru_cache
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from PIL import Image

from deyan.bank_content import is_graded
from deyan.courses import empty_course, validate
from deyan.exam_source import ANSWER_HEADING, filter_source, visible_source
from deyan.exam_word import BLANK, W, WordStyle, number, pieces, word_table

R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
WP = '{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}'
PART = re.compile(r'^第\s*([一二三四1-4])\s*[部都]\s*分\s*[:：、.]?\s*(听力|阅读理解|阅读|语言知识运用|语言运用|写作)')
SUB = re.compile(r'^第\s*([一二12])\s*节(?:\s|[（(：:]|$)')
QUESTION = re.compile(r'^([0-9]{1,3})(?:\s*[.．、]\s*|\s+)(.+)$')
OPTION = re.compile(r'(?:^|\t+| {2,})([A-G])(?:[.．、]\s*|[ \t]+)(?=\S)')
INLINE_OPTION = re.compile(r'(?<!\S)([A-G])[.．、]\s+(?=\S)')
# Archive text layers can join labels to the option, or keep spaces unevenly.
ARCHIVE_OPTION = re.compile(r'(?<!\S)([A-G])\s*[.．、)]\s*(?=\S)')
AUDIO_MARKER = re.compile(r'【此处可播放相关音频[^】]*】')
LABELS = ('听力', '阅读理解', '七选五', '完形填空', '语法填空', '应用文', '读后续写')
KINDS = ('听力', '阅读', '段落匹配', '完形填空', '语法', '写作', '写作')
PART_NAMES = ('听力', '阅读', '语言', '写作')
DIGITS = str.maketrans('０１２３４５６７８９', '0123456789')
LAYOUT_VERSION = 2


def xml(archive, name, limit):
    info = archive.getinfo(name)
    if info.file_size > limit:
        raise ValueError('文档内部结构过大，请精简后重新上传。')
    data = archive.read(info).decode('utf-8-sig')
    if '<!DOCTYPE' in data or '<!ENTITY' in data:
        raise ValueError('无法读取此 DOCX，请用 Word 另存后重试。')
    return ET.fromstring(data)


def paragraphs(archive, *, original=False):
    doc = xml(archive, 'word/document.xml', 3 * 1024 * 1024)
    rel_key = 'word/_rels/document.xml.rels'
    rels = {rel.get('Id'): rel.get('Target', '') for rel in xml(archive, rel_key, 256 * 1024)
            if rel.get('TargetMode') != 'External'} if rel_key in archive.namelist() else {}
    styles = WordStyle(xml(archive,'word/styles.xml', 1024 * 1024) if 'word/styles.xml' in archive.namelist() else None)
    images, seen, warnings = {}, {}, set()

    def figure(target):
        if target in seen:
            return seen[target]
        path = PurePosixPath('word', target)
        if tuple(path.parts[:2]) != ('word', 'media') or len(path.parts) != 3:
            return None
        info = archive.getinfo(str(path))
        if (len(images) >= 12 or info.file_size > 2 * 1024 * 1024
                or sum(len(item[1]) for item in images.values()) + info.file_size > 4 * 1024 * 1024):
            raise ValueError('文档图表过多或过大，请压缩图片后重新上传。')
        data = archive.read(info)
        with Image.open(io.BytesIO(data), formats=('PNG', 'JPEG')) as image:
            if image.width * image.height > 8_000_000:
                raise ValueError('文档图表分辨率过高，请缩小后重新上传。')
            image.verify()
            mime = {'PNG': 'image/png', 'JPEG': 'image/jpeg'}[image.format]
        slot = f'fig{len(images) + 1}'
        images[slot] = (mime, data)
        seen[target] = slot
        return slot

    body = doc.find(f'{W}body')
    if body is None:
        raise ValueError('没有找到可导入的试卷正文。')
    def read_paragraph(p):
        rows = []
        p_css, base = styles.paragraph(p)
        lines = [[]]
        new_page = False
        for run in p.iter(f'{W}r'):
            for item in run:
                if item.tag in (f'{W}br',f'{W}cr',f'{W}lastRenderedPageBreak'):
                    if original and (item.tag==f'{W}lastRenderedPageBreak' or item.get(f'{W}type')=='page'):
                        new_page = True
                    if item.tag==f'{W}lastRenderedPageBreak':
                        continue
                    if item.get(f'{W}type') not in ('page','column'):
                        lines.append([])
                    continue
                copy = item.text if item.tag==f'{W}t' else '\t' if item.tag==f'{W}tab' else ''
                if not copy:
                    continue
                style = {key: val for key,val in styles.run(run,base,copy).items() if p_css.get(key)!=val}
                if lines[-1] and lines[-1][-1]['css']==style:
                    lines[-1][-1]['raw'] += copy
                else:
                    lines[-1].append({'raw':copy, 'css':style})
        has_text = False
        for i, line in enumerate(lines):
            raw = ''.join(run['raw'] for run in line)
            normalized = raw.replace('\u00a0', ' ').strip().translate(DIGITS)
            if not normalized:
                continue
            has_text = True
            css = {**p_css}
            if i:
                css.update({'text-indent':'0','margin-block-start':'0'})
            if i+1 < len(lines):
                css['margin-block-end'] = '0'
            runs = [{'parts':pieces(run['raw']), 'css':run['css']} for run in line]
            rows.append({'text':normalized, 'css':css, 'runs':runs,
                         'answer_line': bool(re.fullmatch(r'[_\s]+', normalized))})
        if new_page and rows:
            rows[0]['page_break'] = True
        # These graphics remain in source order. The untouched original is kept
        # available for native rendering, including unsupported vector objects.
        extent = p.find(f'.//{WP}extent')
        for node in p.iter():
            if node.tag.rsplit('}', 1)[-1] not in ('blip', 'imagedata'):
                continue
            target = rels.get(node.get(f'{R}embed') or node.get(f'{R}id'))
            if target and target.lower().endswith(('.png', '.jpg', '.jpeg')):
                slot = figure(target)
                if slot:
                    width = number(extent.get('cx')) if extent is not None else None
                    rows.append({'figure':slot, 'css':{'text-align': p_css.get('text-align','left')},
                                 'width': round(width/12700, 2) if width else None})
            elif not has_text:
                warnings.add('部分非 PNG/JPEG 图表只能在原卷中查看，请核对题目是否需要这些图表。')
        return rows

    def read_children(parent):
        rows = []
        for child in parent:
            if child.tag == f'{W}p':
                rows.extend(read_paragraph(child))
            elif child.tag == f'{W}tbl':
                table = word_table(child,read_children)
                flat = [row for row in walk_blocks([table]) if 'table' not in row]
                if not original and any(PART.match(text(row)) or SUB.match(text(row)) or QUESTION.match(text(row))
                       or BLANK.search(text(row)) for row in flat):
                    rows.extend(flat)
                    warnings.add('部分带题号的表格已展开以识别题目，原表格排版可在 DOCX 中查看。')
                else:
                    rows.append(table)
            elif child.tag in (f'{W}sdt',f'{W}sdtContent',f'{W}customXml'):
                rows.extend(read_children(child))
        return rows

    return read_children(body), images, sorted(warnings)


@lru_cache(maxsize=4)
def original_layout(data):
    """Render the original document order independently of the question parser."""
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            if len(archive.infolist())>400:
                raise ValueError('文档内部文件过多。')
            blocks,images,warnings = paragraphs(archive,original=True)
            root = xml(archive,'word/document.xml',3*1024*1024)
            section = root.find(f'.//{W}sectPr')
            size = section.find(f'{W}pgSz') if section is not None else None
            margins = section.find(f'{W}pgMar') if section is not None else None
            width = number(size.get(f'{W}w')) if size is not None else None
            left = number(margins.get(f'{W}left')) if margins is not None else None
            right = number(margins.get(f'{W}right')) if margins is not None else None
    except (BadZipFile, ET.ParseError, KeyError, OSError, RuntimeError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError('无法预览此 DOCX，请下载原文件查看。') from exc
    return {'blocks':blocks,'width':max(280,min(1000,(width or 11906)/20)),
            'left':max(0,min(144,(left if left is not None else 1440)/20)),
            'right':max(0,min(144,(right if right is not None else 1440)/20)),
            'warnings':warnings}, images


def walk_blocks(blocks):
    for block in blocks:
        yield block
        for row in block.get('table',()):
            for cell in row:
                yield from walk_blocks(cell['blocks'])


def figure_slots(groups):
    return {block['figure'] for group in groups for block in walk_blocks(group['blocks']) if 'figure' in block}


def text(row):
    return row.get('text', '')


def sections(rows):
    result = []
    started = False
    for row in rows:
        line = text(row)
        match = PART.match(line)
        if match:
            result.append((match.group(2), [row]))
            started = True
        elif started and ANSWER_HEADING.fullmatch(line.strip()):
            break
        elif started:
            result[-1][1].append(row)
    if len(result) != 4 or any(not name.startswith(expected) for (name, _), expected in zip(result, PART_NAMES)):
        raise ValueError('请使用依次包含听力、阅读、语言运用和写作四大部分的新版高考英语 DOCX。')
    output = []
    for _, block in result:
        indices = [i for i, row in enumerate(block) if SUB.match(text(row))]
        if len(indices) != 2 or SUB.match(text(block[indices[0]])).group(1) not in ('一', '1') or SUB.match(text(block[indices[1]])).group(1) not in ('二', '2'):
            raise ValueError('试卷各部分应按“第一节、第二节”标注，请检查分节标题。')
        first, second = indices
        output.extend([(text(block[first]), block[:second]), (text(block[second]), block[second:])])
    return output


def group(label, material, questions):
    if not questions:
        raise ValueError(f'没有找到「{label}」的题目，请检查题号和正文。')
    return {'label': label, 'blocks': material, 'questions': questions}


def styled_excerpt(row, excerpt):
    runs = row.get('runs',[])
    flattened = [(''.join(piece['text'] for piece in run['parts']),run['css']) for run in runs]
    raw = ''.join(copy for copy,_ in flattened)
    start = raw.replace('\u00a0',' ').translate(DIGITS).find(excerpt)
    if start < 0:
        return [{'text':excerpt}]
    result, offset, end = [], 0, start + len(excerpt)
    for copy, css in flattened:
        if offset+len(copy)>start and offset<end:
            result.append({'text':copy[max(0,start-offset):end-offset],'css':css})
        offset += len(copy)
    return result


def has_style(runs):
    return any(run.get('css') for run in runs)


def numbered(rows, label, option_count, *, answer_rows=False, anchors_only=False, compact=False):
    material, chunks = [], []
    for row in filter_source(rows):
        match = QUESTION.match(text(row)) if not anchors_only or row.get('question_anchor') else None
        if match:
            chunks.append((int(match[1]), [(row,match[2])]))
        elif chunks:
            if text(row):
                chunks[-1][1].append((row,text(row)))
            else:
                # Drawings in the question area are shown in its companion material.
                material.append(row)
        else:
            material.append(row)
    questions = []
    for number, body in chunks:
        stem, rendered, options = [], [], []
        for row, source in body:
            line = visible_source(AUDIO_MARKER.sub('',source).strip())
            if not line:
                continue
            matches = list((ARCHIVE_OPTION if compact else OPTION).finditer(line))
            if not compact and matches and len(matches) == 1:
                fallback = list(INLINE_OPTION.finditer(line))
                if len(fallback) > 1 and fallback[0].start() == matches[0].start():
                    matches = fallback
            if not matches:
                if options:
                    letter, current, fragments = options[-1]
                    options[-1] = (letter,current+' '+line,fragments+[{'text':' '},*styled_excerpt(row,line)])
                else:
                    if stem:
                        rendered.append({'text':' '})
                    stem.append(line)
                    rendered.extend(styled_excerpt(row,line))
                continue
            if lead := line[:matches[0].start()].strip():
                if stem:
                    rendered.append({'text':' '})
                stem.append(lead)
                rendered.extend(styled_excerpt(row,lead))
            for i, match in enumerate(matches):
                end = matches[i + 1].start() if i + 1 < len(matches) else len(line)
                option = line[match.end():end].strip()
                options.append((match[1],option,styled_excerpt(row,option)))
        expected = 'ABCDEFG'[:option_count]
        if ''.join(letter for letter, _, _ in options) != expected or any(not item or len(item) > 1000 for _,item,_ in options):
            raise ValueError(f'「{label}」第 {number} 题未识别到完整的 {option_count} 个选项，请检查选项标记和分行。')
        prompt = ' '.join(stem).strip()
        if len(prompt) > 2000 or (not prompt and not answer_rows):
            raise ValueError(f'「{label}」第 {number} 题缺少题干。')
        question = dict(number=number,type='choice',stem=prompt or '选择短文中此空的最佳选项。',
                        options=[item for _,item,_ in options],answer=None,explanation='')
        if has_style(rendered):
            question['word_stem'] = rendered
        if any(has_style(fragments) for _,_,fragments in options):
            question['word_options'] = [fragments for _,_,fragments in options]
        questions.append(question)
    return group(label, material, questions)


def listening_groups(rows):
    cues = [i for i, row in enumerate(rows) if re.match(r'^听下面(?:一段|第).+回答', text(row))]
    if not cues:
        return [numbered(rows, '听力第二节', 3)]
    groups = []
    for j, i in enumerate(cues):
        end = cues[j + 1] if j + 1 < len(cues) else len(rows)
        if not j and any(QUESTION.match(text(row)) for row in rows[:i]):
            return [numbered(rows, '听力第二节', 3)]
        groups.append(numbered(
            ([] if j else rows[:i]) + [{'text': AUDIO_MARKER.sub('', text(rows[i]))}] + rows[i + 1:end],
            f'听力第二节 · 材料 {j + 1}', 3))
    return groups


def reading(rows):
    slots = [(i, text(row)) for i, row in enumerate(rows) if text(row) in ('A', 'B', 'C', 'D')]
    if [name for _, name in slots] != list('ABCD'):
        raise ValueError('阅读理解须依次用独立的 A、B、C、D 标记四篇材料。')
    result = []
    for j, (start, name) in enumerate(slots):
        end = slots[j + 1][0] if j + 1 < len(slots) else len(rows)
        extra = rows[:start] if not j else []
        result.append(numbered(extra + rows[start:end], f'阅读理解 {name} 篇', 4))
    return result


def blanks(rows):
    return [int(match) for row in rows for match in BLANK.findall(text(row))]


def blank_outlines(rows, before_limit=54, after_limit=63):
    snippets = {}
    for row in rows:
        line = ' '.join(text(row).split())
        for match in BLANK.finditer(line):
            before, after = line[:match.start()], line[match.end():]
            if len(before) > before_limit:
                before = '…' + before[-before_limit:].split(' ',1)[-1]
            if len(after) > after_limit:
                after = after[:after_limit].rsplit(' ',1)[0] + '…'
            surround = lambda content: BLANK.sub('____',content)
            n = int(match[1])
            snippets[n] = surround(before) + f'〔{n}〕' + surround(after)
    return snippets


def inline_exam_modes(content):
    return {number:('letter' if group['label']=='七选五' else 'word')
            for group in content.get('exam_material',[]) if group['label'] in ('七选五','语法填空')
            for number in range(group['first'],group['last']+1)}


def inline_exam_rows(content):
    modes = inline_exam_modes(content)
    if not modes:
        return {}
    outlines = {}
    for group in content['exam_material']:
        if group['first'] in modes:
            limits = (40,44) if modes[group['first']]=='word' else (54,63)
            outlines.update(blank_outlines(list(walk_blocks(group['blocks'])),*limits))
    rows = {}
    for question in content['questions']:
        number = question.get('number')
        if number in modes:
            excerpt = outlines.get(number) or question.get('outline') or ''
            before, _, after = excerpt.partition(f'〔{number}〕')
            rows[number] = dict(mode=modes[number], before=before, after=after)
    return rows


def writing_outline(blocks, number):
    """Keep the prompt but omit the section heading and the answer-sheet model."""
    rows = []
    for block in blocks:
        paragraph = text(block)
        if not rows:
            match = QUESTION.match(paragraph)
            if match and int(match[1]) == number:
                rows.append(block)
            continue
        if block.get('answer_line') or re.match(r'^(?:注意(?:事项)?(?:\s*[:：]|$)|(?:Dear|Hi|Hello)\s+.+[,，])',paragraph,re.I):
            break
        rows.append(block)
    return rows


def continuation_task(blocks, number):
    rows = list(walk_blocks(blocks))
    start = next((i for i,row in enumerate(rows) if (m:=QUESTION.match(text(row))) and int(m[1])==number),None)
    if start is None:
        return {'excerpt':'','starts':()}
    excerpt, starts, tail = [], [], []
    notes = False
    for i,row in enumerate(rows[start+1:],start+1):
        line = text(row).strip()
        if re.match(r'^注意(?:事项)?(?:\s*[:：]|$)',line):
            notes = True
        if m := re.match(r'^(?:Para(?:graph)?\.?\s*[12]|第[一二]段)\s*[:：]\s*(.*)$',line,re.I):
            notes = True
            opening = m[1] or (text(rows[i+1]).strip() if i+1<len(rows) else '')
            if opening and opening not in starts:
                starts.append(opening)
        elif notes and re.match(r'^[A-Za-z“"‘\']',line):
            tail.append(line)
        elif not notes and line and not re.fullmatch(r'[_\s]+',line):
            excerpt.append(line)
        if (row.get('answer_line') or re.fullmatch(r'[_\s]+',line)) and i>start+1:
            opening = text(rows[i-1]).strip()
            if re.match(r'^[A-Za-z“"‘\']',opening) and opening not in starts:
                starts.append(opening)
    if len(starts)<2 and len(tail)==2:
        starts = tail
    preview = ' '.join(excerpt)
    if len(preview)>520:
        preview = preview[:520].rsplit(' ',1)[0]+'…'
    return {'instruction':QUESTION.match(text(rows[start]))[2],'excerpt':preview,'starts':tuple(starts[:2])}


def continuation_openings(content):
    return {group['first']:task['starts'] for group in content.get('exam_material',[])
            if group['label']=='读后续写' and len((task:=continuation_task(group['blocks'],group.get('printed_first',group['first'])))['starts'])==2}


def split_continuation(answer, starts):
    first, sep, second = answer.partition('\n\n'+starts[1])
    return first.removeprefix(starts[0]).strip(), second.strip() if sep else ''


def exam_answer_keys(questions, keys, *, replace=False):
    keyed = []
    for original in questions:
        q = dict(original)
        field = f"key_{q['number']}"
        if replace and field not in keys:
            raise ValueError('答题表单不完整，请重新打开后保存。')
        key = keys.get(field,'').strip()
        empty = not key or key in ('?', '？')
        number = q['number']
        if not empty or replace:
            if q['type']=='choice':
                letters = 'ABCDEFG'[:len(q['options'])]
                if not empty and (len(key)!=1 or key.upper() not in letters):
                    raise ValueError(f'第 {number} 题请填写一个有效的选项字母。')
                q['answer'] = None if empty else letters.index(key.upper())
            elif q['type']=='blank':
                accepted = [item.strip() for item in key.split('|') if item.strip()] if not empty else []
                if not empty and (len(key)>400 or not accepted):
                    raise ValueError(f'第 {number} 题的参考答案无效（最多 400 字）。')
                q['accepted'] = accepted
            else:
                if len(key)>4000:
                    raise ValueError(f'第 {number} 题参考范文最多 4000 字。')
                q['reference'] = '' if empty else key
        keyed.append(q)
    return keyed


def gap_choice(rows):
    last_gap = max((i for i,row in enumerate(rows) if BLANK.search(text(row))), default=-1)
    start = next((i for i in range(last_gap+1,len(rows)) if OPTION.match(text(rows[i]))),len(rows))
    # The seven common options are kept as actual choices on each blank.
    shared = numbered([{'text': '1. 选择最合适的句子。'}, *rows[start:]], '七选五', 7)['questions'][0]
    material = rows[:start]
    snippets = blank_outlines(material)
    return group('七选五', material, [dict(number=n, type='choice', stem='选择填入此空的最佳句子。', outline=snippets.get(n),
                                         options=shared['options'], word_options=shared.get('word_options'), answer=None, explanation='') for n in blanks(material)])


def grammar(rows):
    snippets = blank_outlines(rows)
    return group('语法填空', rows, [dict(number=n, type='blank', stem='填写短文中此空的答案。', outline=snippets.get(n),
                                     accepted=[], explanation='') for n in blanks(rows)])


def writing(rows, label):
    numbers = [(i, match) for i, row in enumerate(rows) if (match := QUESTION.match(text(row)))]
    if len(numbers) != 1:
        raise ValueError(f'「{label}」应包含一道带原卷题号的写作题。')
    i, match = numbers[0]
    excerpt = ' '.join([match[2], *(text(row) for row in rows[i+1:i+3] if text(row))]).strip()
    excerpt = excerpt[:149] + '…' if len(excerpt)>150 else excerpt
    return group(label, rows, [dict(number=int(match[1]), type='written', stem=f'按材料要求完成{label}。', outline=excerpt,
                                        reference='', explanation='')])


def parse(data):
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            if len(archive.infolist()) > 400:
                raise ValueError('文档内部文件过多，请精简试卷后再上传。')
            rows, images, warnings = paragraphs(archive)
    except (BadZipFile, ET.ParseError, KeyError, OSError, RuntimeError, UnicodeError, Image.DecompressionBombError) as exc:
        raise ValueError('无法读取此 DOCX 的正文或图片，请用 Word 另存后重试。') from exc
    split = sections(rows)
    first_audio = numbered(split[0][1], '听力第一节', 3)
    second_audio = listening_groups(split[1][1])
    listening = [first_audio, *second_audio]
    read = reading(split[2][1])
    gaps = gap_choice(split[3][1])
    cloze = numbered(split[4][1], '完形填空', 4, answer_rows=True)
    cloze_snippets = blank_outlines(cloze['blocks'])
    for q in cloze['questions']:
        q['outline'] = cloze_snippets.get(q['number'])
    fill = grammar(split[5][1])
    letter = writing(split[6][1], '应用文')
    continuation = writing(split[7][1], '读后续写')
    groups = [listening, read, [gaps], [cloze], [fill], [letter], [continuation]]
    check_groups = [[first_audio], second_audio, *groups[1:]]
    for (heading, _), found in zip(split, check_groups):
        declared = re.search(r'共\s*([0-9]{1,3})\s*(?:道|小)?题', heading)
        if declared and int(declared[1]) != sum(len(g['questions']) for g in found):
            raise ValueError(f'「{found[0]["label"]}」识别的题量与原卷标题不符，请检查题号。')
    numbers = [q['number'] for found in groups for g in found for q in g['questions']]
    if numbers != list(range(1, len(numbers) + 1)) or len(numbers) > 160:
        raise ValueError('原卷题号应从 1 开始，依次连续且不可重复，最多 160 题。')
    if blanks(cloze['blocks']) != [q['number'] for q in cloze['questions']]:
        raise ValueError('完形填空短文的空格题号与选项题号不一致。')
    blocks = [row for found in groups for g in found for row in walk_blocks(g['blocks'])]
    if sum(len(text(row)) for row in blocks) > 40000:
        raise ValueError('试卷材料正文超过 40000 字，请精简后重新上传。')
    images = {slot: item for slot, item in images.items() if any(row.get('figure') == slot for row in blocks)}
    return [{'label': label, 'kind': kind, 'groups': found} for label, kind, found in zip(LABELS, KINDS, groups)], images, warnings


def build_content(title, parts, keys, *, special=False, missing_audio=False, track='高中英语'):
    groups, questions = [], []
    for part in parts:
        for group in part['groups']:
            group_questions = exam_answer_keys(group['questions'],keys)
            groups.append(dict(label=group['label'], blocks=group['blocks'],
                               first=group_questions[0]['number'], last=group_questions[-1]['number']))
            questions.extend(group_questions)
    only = parts[0]
    label = only['label'] if special else '综合卷'
    intro = f'选自《{title}》，保留原卷题号。' if special else '按原卷题号作答，可逐题切换。'
    if missing_audio and (not special or only['kind'] == '听力'):
        intro += '此卷未提供听力音频。'
    content = dict(empty_course(), title=f'{label} · {title}' if special else title, track=track,
                   kind=only['kind'] if special else '综合卷', intro=intro, questions=questions,
                   exam_material=groups, exam_layout_version=LAYOUT_VERSION,
                   bank_format=True, graded_count=sum(is_graded(q) for q in questions))
    validate(content)
    return content
