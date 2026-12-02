"""Word-list import for the course bank, preserving the document's entry order."""
import io
import re
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from deyan.courses import STAGES, empty_course
from deyan.exam_import import W, xml

LIMIT = 5000
PACK_SIZE = 80
HEADERS = {'单词','词汇','英文','英语','英文单词','英语单词','word','words','vocabulary','expression','词组'}
MEANINGS = {'释义','中文','中文释义','中文意思','词义','意义','翻译','meaning','definition','translation'}
EXAMPLES = {'例句','英文例句','英语例句','example','example sentence','sentence'}
EXAMPLE_TRANSLATIONS = {'例句翻译','例句译文','例句释义','中文例句','example translation','sentence translation'}
WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[ \-–'’./][A-Za-z0-9]+)*")
PREFIX = re.compile(r'^\s*\d{1,4}[.．、)\s]\s*')
HEADING = re.compile(r'^(?:第\s*[\d一二三四五六七八九十]+\s*[课单元章]|unit\s+\d+\b|(?:初中|高中)?(?:英语)?词汇表(?:\s|$))',re.I)
RIGHTS_NOTICE = re.compile(r'^(?:©|\(c\)\s+|copyright\s+(?:©|\(c\)|\d{4})|all rights reserved\.?$|(?:版权|许可|来源|出处)\s*[:：])',re.I)
PRONUNCIATION = re.compile(r'\s+(?:\[[^\]]{1,80}\]|/[^/]{1,80}/)\s*')
POS = re.compile(r'^(?:(?:adj|adv|prep|conj|pron|num|int|vt|vi|[nv])\.\s*)+',re.I)


def word_text(paragraph):
    ordinary = f'{W}t'
    return ''.join(node.text or '' if node.tag==ordinary else '\t' if node.tag==f'{W}tab' else '\n'
                   for node in paragraph.iter() if node.tag in (ordinary,f'{W}tab',f'{W}br'))


def doc_rows(data):
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            document = xml(archive,'word/document.xml',3*1024*1024)
            body = document.find(f'{W}body')
            if body is None:
                raise ValueError
            for item in body:
                if item.tag==f'{W}p':
                    positioning = item.find(f'{W}pPr/{W}pStyle')
                    is_title = positioning is not None and positioning.get(f'{W}val','').lower().startswith(('title','heading'))
                    for line in word_text(item).splitlines():
                        if not is_title or '\t' in line or ' — ' in line:
                            yield line
                elif item.tag==f'{W}tbl':
                    word_column = meaning_column = example_column = translation_column = None
                    for tr in item.findall(f'{W}tr'):
                        cells = [' '.join(word_text(p).strip() for p in cell.iter(f'{W}p')).strip()
                                 for cell in tr.findall(f'{W}tc')]
                        if word_column is None:
                            found_word = next((i for i,c in enumerate(cells) if c.casefold() in HEADERS),None)
                            found_meaning = next((i for i,c in enumerate(cells) if c.casefold() in MEANINGS),None)
                            if found_word is not None and found_meaning is not None:
                                word_column,meaning_column = found_word,found_meaning
                                example_column = next((i for i,c in enumerate(cells) if c.casefold() in EXAMPLES),None)
                                translation_column = next((i for i,c in enumerate(cells) if c.casefold() in EXAMPLE_TRANSLATIONS),None)
                                continue
                        if word_column is not None and max(word_column,meaning_column)<len(cells):
                            columns = [cells[word_column],cells[meaning_column]]
                            if example_column is not None and example_column<len(cells) and cells[example_column]:
                                columns.append(cells[example_column])
                                if translation_column is not None and translation_column<len(cells):
                                    columns.append(cells[translation_column])
                            yield '\t'.join(columns)
                        else:
                            yield '\t'.join(cells)
    except (BadZipFile, KeyError, ET.ParseError, OSError, RuntimeError, ValueError) as exc:
        raise ValueError('无法读取词汇 DOCX，请用 Word 另存后重试。') from exc


def split_entry(line):
    line = PREFIX.sub('',line.strip())
    if not line or HEADING.match(line) or RIGHTS_NOTICE.match(line):
        return None
    left, *rest = re.split(r'\t+|\s+[—–-]\s+|[：:]',line,maxsplit=1)
    if not rest:
        pair = re.fullmatch(r'(.+?)\s+((?:[a-z]{1,4}\.\s*)?[\u3400-\u9fff].*)',line,flags=re.S)
        if not pair:
            raise ValueError
        left, detail = pair.groups()
    else:
        detail = rest[0].replace('\t',' ').strip()
    left = PRONUNCIATION.sub(' ',left).strip()
    detail = ' '.join(detail.split())
    if left.casefold() in HEADERS and detail.casefold() in MEANINGS:
        return None
    if not WORD.fullmatch(left) or not detail or len(left)>90 or len(detail)>400:
        raise ValueError
    return left, detail


def parse_words(data, name):
    if name.lower().endswith('.docx'):
        rows = doc_rows(data)
    elif name.lower().endswith('.txt'):
        rows = data.decode('utf-8-sig').splitlines()
    else:
        raise ValueError('词汇文档支持 DOCX 或 UTF-8 TXT。')
    words, invalid = {}, []
    for i,line in enumerate(rows,1):
        try:
            columns = line.strip().split('\t')
            example = None
            if len(columns) in (3,4) and WORD.fullmatch(PRONUNCIATION.sub(' ',PREFIX.sub('',columns[0])).strip()):
                en = ' '.join(columns[2].split())
                zh = ' '.join(columns[3].split()) if len(columns)==4 else ''
                if en and (len(en)>600 or len(zh)>600 or not re.search('[A-Za-z]',en)):
                    raise ValueError
                example = dict(en=en,zh=zh) if en else None
                entry = split_entry('\t'.join(columns[:2]))
            else:
                entry = split_entry(line)
        except ValueError:
            invalid.append(i)
            continue
        if entry:
            word,detail = entry
            found = words.setdefault(word.casefold(),{'word':word,'meanings':[]})
            if detail not in found['meanings']:
                if len(found['meanings'])>=20:
                    raise ValueError(f'第 {i} 行的词条释义过多，请合并近义项。')
                found['meanings'].append(detail)
            if example:
                examples = found.setdefault('examples',[])
                if example not in examples:
                    if len(examples)>=20:
                        raise ValueError(f'第 {i} 行的词条例句过多，每词最多 20 条。')
                    examples.append(example)
            if len(words)>LIMIT:
                raise ValueError(f'单次最多导入 {LIMIT} 个不同词条，请拆分文档。')
    if invalid:
        examples = '、'.join(str(i) for i in invalid[:5])
        suffix = f'等 {len(invalid)} 处' if len(invalid)>5 else ''
        raise ValueError(f'未能识别第 {examples} 行{suffix}。请使用「单词 + Tab 或长横线 + 释义」，或 Word 两列表格。')
    if not words:
        raise ValueError('没有找到可导入的词条。')
    return list(words.values())


def vocabulary_pack(title, stage, words):
    questions = []
    for entry in words:
        accepted = list(dict.fromkeys(
            meaning.strip() for text in entry['meanings']
            for meaning in [text,POS.sub('',text),*(POS.sub('',v) for v in re.split(r'[；;|]',text))]
            if meaning.strip()
        ))
        questions.append(dict(type='blank',stem=f'写出 {entry["word"]} 的释义。',accepted=accepted,explanation=''))
    return dict(empty_course(),track=STAGES[stage],kind='词汇',title=title,bank_format=True,
                vocabulary=words,questions=questions,graded_count=len(questions),
                intro='先阅读词条，再闭卷自测。自动核对以文档中的释义为准。')
