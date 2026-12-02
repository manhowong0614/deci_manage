"""Identify editorial answer marks without matching words in a real passage."""
import re


ANSWER_HEADING = re.compile(
    r'^(?:(?:英语(?:试题|试卷)?)?(?:参考)?答案(?:及评分标准|(?:与|及)解析|解析)?'
    r'|参考范文|参考译文|suggested answers?|answer key|model answer)\s*[:：]?$', re.I)
ANSWER_ROW = re.compile(r'^\s*(?:\d{1,3}\s*(?:[.．、:：)）]\s*)?[A-K]\s*[,，、;；.]?\s*){4,}$')
ANSWER_ONLY = re.compile(
    r'^\s*(?:[【\[]\s*(?:参考答案|答案|解析)\s*[】\]]|(?:正确|参考)?答案\s*(?:是|为|[:：])'
    r'|(?:正确|参考)答案(?=\s+[A-K]\s*[.。]?$)|参考(?:范文|译文)\s*[:：]'
    r'|(?:the\s+)?(?:correct|sample|model)\s+answer\s*[:：]|answer\s*(?:is\s+[A-K]\s*[.。]?$|[:：]))', re.I)
INLINE_KEY = re.compile(
    r'\s*(?:[【\[]\s*(?:参考答案|答案|解析)\s*[】\]]|[（(](?:参考答案|答案|解析)\s*[:：]|'
    r'(?<!\S)(?:参考答案|正确答案|参考范文|答案|解析)\s*[:：]|(?<!\S)(?:correct answer|answer key)\s*[:：]).*$', re.I)
EXAMPLE = re.compile(r'^(?:例\s*(?:题|如)?|示例|(?:worked\s+)?example)\s*[:：]|^例(?=\s*[：:（(])', re.I)


def is_answer_marker(line):
    return bool(ANSWER_ONLY.match(line) or ANSWER_HEADING.fullmatch(line.strip()) or ANSWER_ROW.fullmatch(line))


def visible_source(line):
    if len(lines := line.splitlines()) > 1:
        return '\n'.join(visible_source(row['text']) for row in
                         filter_source({'text':row} for row in lines)).rstrip()
    if is_answer_marker(line):
        return ''
    return INLINE_KEY.sub('', line).rstrip()


def filter_source(rows):
    """Remove verified worked examples and answer rows. Do not remove directions."""
    rows = list(rows)
    i = 0
    while i < len(rows):
        row = rows[i]
        line = row.get('text', '').strip()
        if ANSWER_HEADING.fullmatch(line):
            break
        if EXAMPLE.match(line):
            end = next((j for j in range(i,min(i+8,len(rows)))
                        if ANSWER_ONLY.match(rows[j].get('text','').strip())),None)
            if end is not None:
                i = end+1
                continue
            if INLINE_KEY.search(line):
                i += 1
                continue
        if not line or not is_answer_marker(line):
            yield row
        i += 1
