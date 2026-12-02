"""Build an answer sheet from section headings while preserving the original paper."""
import io
import re
from unicodedata import normalize

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from deyan.courses import empty_course
from deyan.exam_import import original_layout, text, walk_blocks


CHINESE_SECTION = re.compile(
    r'^(?:第[一二三四五六七八九十1-9]+部分[:：]?)?'
    r'(听力|阅读理解|阅读|语言知识运用|语言运用|知识运用|英语知识运用|书面表达|写作)(?=\(|$)')
ENGLISH_SECTION = re.compile(
    r'^(?:[ivx]+\.)?(listeningcomprehension|grammarandvocabulary|readingcomprehension|translation|guidedwriting)'
    r'(?=section[a-z]|directions|\(|$)')
ENGLISH_TRANSLATIONS = dict(listeningcomprehension='听力',grammarandvocabulary='语法与词汇',
                            readingcomprehension='阅读理解',translation='翻译',guidedwriting='写作')


def paper_text(paper):
    if paper.mime == 'application/pdf':
        reader = PdfReader(io.BytesIO(paper.data))
        return '\n'.join(page.extract_text() for page in reader.pages[:40])
    layout, _ = original_layout(paper.data)
    return '\n'.join(text(block) for block in walk_blocks(layout['blocks']))


def answer_sections(raw):
    labels = []
    for source in normalize('NFKC',raw).splitlines():
        line = source.strip()
        if labels and re.fullmatch(r'(?:参考)?答案(?:与解析|及解析|解析)?[：:]?',line):
            break
        if len(line)>180:
            continue
        compact = re.sub(r'[\s↩]+','',line)
        if match := CHINESE_SECTION.match(compact):
            if not re.search(r'满分|\d+分',compact) and ('(' in compact or not compact.startswith('第')):
                continue  # Usually a cover note referring to a later section.
            label = match[1]
        elif match := ENGLISH_SECTION.match(compact.lower()):
            label = ENGLISH_TRANSLATIONS[match[1]]
        else:
            continue
        label = {'阅读':'阅读理解','书面表达':'写作','知识运用':'语言运用',
                 '语言知识运用':'语言运用','英语知识运用':'语言运用'}.get(label,label)
        if label not in labels:
            labels.append(label)
    # A whole-paper field supports editions with unreadable or ambiguous section headings.
    return [*labels, '其他题目'] if len(labels)>=2 else ['全卷答题']


def paper_training_content(title, track, paper, review):
    try:
        labels = answer_sections(paper_text(paper))
    except (ValueError, OSError, PyPdfError):
        labels = ['全卷答题']
    questions = [dict(type='written', number=number, stem=label, reference='', explanation='')
                 for number,label in enumerate(labels,1)]
    return dict(empty_course(), title=title, track=track, kind='综合卷', bank_format=True,
                paper_based=True, paper_mime=paper.mime, questions=questions, graded_count=0, rights_review=review)
