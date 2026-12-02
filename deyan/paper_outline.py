"""Recover the printed outline without inventing questions for archive papers."""
import io
import re
from dataclasses import dataclass
from unicodedata import normalize

from pypdf import PdfReader

from deyan.exam_import import original_layout, text, walk_blocks
from deyan.exam_source import filter_source


REGIONS = {
    '听力':'听力', '阅读':'阅读', '语言':'语言', '写作':'写作', '书面表达':'写作',
    '知识运用':'语言', '单项填空':'语法', '完形填空':'完形填空', '短文改错':'短文改错',
    '翻译':'翻译', '语法填空':'语法', '语言知识及运用':'语言', '英语知识运用':'语言',
}
ENGLISH = (
    ('listeningcomprehension','听力'), ('grammarandvocabulary','语言'), ('grammarvocabulary','语言'),
    ('cloze','完形填空'), ('readingcomprehension','阅读'), ('summarywriting','概要写作'),
    ('translation','翻译'), ('guidedwriting','写作'), ('writing','写作'),
)
PART = re.compile(r'^(?P<ordinal>第[一二三四五六七八九十0-9]+(?:[部都]分|大题)[:、.]?)?'
                  r'(听力(?:理解|部分)?|阅读理解|阅读|语言(?:知识(?:及)?)?运用|(?:英语)?知识运用|写作|书面表达|单项填空|完形填空|短文改错|翻译|语法填空)'
                  r'(?=$|[:、(.（])')
SUB = re.compile(r'^第([一二三四五六七八九十0-9]+)节[:、.]?')
SECTION = re.compile(r'^section([a-f])(?=directions|$|[:(])',re.I)
NUMBER = re.compile(r'^\s*\(?(\d{1,3})(?:\s*[.、)]\s*|\s+(?=A\s*[.、)])|\s{2,}(?=[A-Z][a-z]))(?=\D)(?!\s*\d)(.{2,})$')
STANDALONE_MATCH_NUMBER = re.compile(r'^(\d{1,3})\s*[.、)]\s*_{0,}$')
LISTENING_TABLE_NUMBER = re.compile(r'(?<!\d)(?:(?<=_)|(?<= {2}))(\d{1,3})(?=_{2,}| {2,})')
BLANK = re.compile(r'_+\s*\(?\s*(\d{1,3})\s*\)?\s*_+|(?<!\d)\[\s*(\d{1,3})\s*\]|'
                   r'\(\s*(\d{1,3})\s*\)\s*_+|(?<![\d\w])(\d{1,3})\s*\.?\s*_{3,}|_{3,}\s*(\d{1,3})(?!\d)')
SPACED_BLANK = re.compile(r'(?<!\s) {2,}([1-9]\d{0,2})\s*[. ]+(?= |$)')
AUDIO = re.compile(r'听(?:下面)?(?:第[\d一二三四五六七八九十]+段|一段|下[一二三四五六七八九十]?段).{0,25}?(?:回答|完成)')
RANGE = re.compile(r'第?\s*([\dlI]{1,3})\s*(?:题\s*)?[-—–~至到]\s*(?:第\s*)?([\dlI]{1,3})\s*(?:[五两三四六七八九十\d]+道)?(?:小)?题')
EN_RANGE = re.compile(r'\bquestions?\s*(\d{1,3})\s*(?:[-–—]|to|through)\s*(\d{1,3})\b',re.I)
DECLARED = re.compile(r'(?:共|计)\s*(\d{1,3})\s*(?:道|小)?题')
ROMAN = re.compile(r'^\(?(?:[ivx]+|[\d]+|[пнш]+)[.)、:]+|^[ivx]+(?=listening|grammar|reading|summary|translation|guided|writing)',re.I)
INLINE_SECTION = re.compile(r'(section\s*[a-f])(?=\s|directions|[:：.(]|$)',re.I)
WRITING_TOPICS = {'应用文','读后续写','书面表达','概要写作','情景作文','开放作文'}


def normalized(line):
    text = normalize('NFKC',line).replace('\uffff','').replace('↩',' ').strip()
    # Some answer sheets print an empty selection bubble before each question number.
    return re.sub(r'^\([\s_]*\)\s*(?=\d{1,3}\s*[.、)])','',text)


@dataclass
class PrintedGroup:
    label: str
    topic: str
    kind: str | None
    lines: list
    first: int | None = None
    last: int | None = None

    @property
    def original(self):
        return '\n'.join(line for _,line in self.lines).strip()

    def summary(self):
        snippet = [ln for _,ln in self.lines if len(ln) > 14][:4]
        count = self.last-self.first+1 if self.first is not None else self.verified_count()
        return dict(label=self.label,first=self.first,last=self.last,page=self.lines[0][0],
                    excerpt='\n'.join(snippet)[:450],count=count)

    def verified_count(self):
        if self.topic in WRITING_TOPICS or self.topic=='短文改错':
            return 1
        return declared_count(self.lines)


def source_lines(paper):
    if paper.mime=='application/pdf':
        reader = PdfReader(io.BytesIO(paper.data))
        seen = set()
        for number,page in enumerate(reader.pages[:40],1):
            raw = page.extract_text() or ''
            if raw in seen:
                continue
            seen.add(raw)
            for line in raw.splitlines():
                if line.strip():
                    yield number,line.strip()
    else:
        layout,_ = original_layout(paper.data)
        for row in walk_blocks(layout['blocks']):
            for line in text(row).splitlines():
                if line.strip():
                    yield None,line.strip()


def main_heading(line):
    compact = re.sub(r'\s+','',normalize('NFKC',line))
    compact = re.sub(r'\[(?:来源|出处).*$', '',compact)
    lower = ROMAN.sub('',compact.lower()).rstrip('.。')
    for prefix,category in ENGLISH:
        if lower.startswith(prefix) and (len(lower)==len(prefix) or
                lower[len(prefix):].startswith(('section','directions',':','('))):
            return category
    compact = re.sub(r'^[一二三四五六七八九十0-9]+[.、:]','',compact)
    match = PART.match(compact)
    if not match:
        return None
    if not match['ordinal'] and re.search(r'(?:笔试|试卷|考试)结束后|不计入|另行组织|请勿',compact):
        return None
    if len(compact)<=len(match[0])+1 or re.search(r'满分|共[两一二三四五六七八九十0-9]+[小道节题]|每小题|分\)',compact) or match['ordinal']:
        category = match[2]
        if category.startswith(('听力','阅读','语言')):
            return category[:2]
        return REGIONS.get(category,category)
    return None


def identify(base, sub, lines):
    raw = [normalized(ln) for _,ln in lines]
    header = re.sub(r'\s','',raw[0])
    head = ' '.join(raw[:9]).lower()
    compact = re.sub(r'\s+','',head)
    entire = '\n'.join(raw)
    choice_lines = sum(bool(re.search(r'^\(?\d+(?:[.、)]\s*|\s+)A[.、)]',ln,re.I)) for ln in raw)
    if base=='听力':
        return '听力','听力'
    if re.search(r'短文[改该]错',header) or base=='短文改错' or '每处错误' in compact:
        return '短文改错',None
    if '单词拼写' in header:
        return '单词拼写',None
    if '翻译' in header or base=='翻译':
        return '翻译',None
    if '完形填空' in header or base=='完形填空' or (base in ('阅读','语言') and (
            'fourwordsorphrases' in compact or (base=='阅读' and sub=='A' and choice_lines>=8) or (re.search(r'短文.{0,115}(?:空白处|掌握其大意).{0,85}最佳选项',compact) and
            ('四个选项' in compact or choice_lines>=3)))):
        return '完形填空','完形填空'
    if base=='阅读':
        if re.search(r'多余选|项为多余|选项中.{0,22}多余|morethanyouneed|bestfitseachgap|extrasentence|sentencesinthebox|propersentencegiven|mostsuitableheading',compact):
            return ('七选五' if re.search(r'[两二2]项.{0,10}多余|有[两二2]项|twoextra',compact) else '段落匹配'),'段落匹配'
        count = declared_count(lines)
        options = set(re.findall(r'(?m)^([A-G])[.、)]\s*',entire))
        if sub and count==5 and options==set('ABCDEFG') and len(question_anchors(lines,'七选五')[0])>=3:
            return '七选五','段落匹配'
        if re.search(r'回答下列问题|用英语回答|按要求回答|阅读表达|answer the questions',head) and not re.search(
                r'([a-d][.、)]\s*.*){4}|选项|fourchoices|fourpossibleanswers',compact):
            return '阅读表达','阅读'
        return '阅读理解','阅读'
    if base in ('语言','语法'):
        if re.search(r'给词的正确形式|括号内.{0,16}正确形式|适当的内容.{0,8}单词|(?:一个|1个)适当的单词|所给单词的正确|properforms|thecorrectform|grammaticallycorrect|语法填空',compact):
            return '语法填空','语法'
        bank_letters = set(re.findall(r'(?:^|\s)([A-K])\.\s*[a-z]',entire))
        if sub=='B' and (re.search(r'words?inthebox|properwordgivenin|words?giveninthebox|usingthewordsin|wordchosenfromthebox',compact)
                         or set('ABCDEFGHIJK')<=bank_letters):
            return '选词填空','语法'
        if base=='语法' or re.search(r'单项填空|语法和词汇知识|单项选择|forsentence.{0,15}fourchoices|beneatheachofthefollowingsentences|foreachsentencethereare',compact):
            return '单项填空','语法'
        if choice_lines>=3 and (re.search(r'(?:each blank|每题所给|每题给|每小题所给|每个空格|短文|passage)',head) or
                                len(question_anchors(lines,'完形填空')[1])>=3):
            return '完形填空','完形填空'
        if re.search(r'语音知识|语音辨析',header):
            return '语音知识',None
        if sub=='A' and len(re.findall(r'\([a-z]{2,}\)',entire))>=3 and len(re.findall(r'\(\d{1,3}\)',entire))>=3:
            return '语法填空','语法'
        return '语言运用','语法'
    if base=='概要写作' or re.search(r'概要写作|write a summary',head):
        return '概要写作','写作'
    if base=='写作':
        if re.search(r'回答问题|回答下列问题|用英语回答|用英文回答|阅读表达|answer the questions',head):
            return '阅读表达','阅读'
        if re.search(r'情景作文|开放作文',header):
            return ('情景作文' if '情景作文' in header else '开放作文'),'写作'
        if re.search(r'续写两段|续写[第两二12一].{0,8}段|两段.*续写|段落开头语|paragraph openings',entire,re.I):
            return '读后续写','写作'
        if re.search(r'写一封|电子邮件|发言稿|写一篇.{0,8}演讲|写信|征文|投稿|写一份|请你.{0,15}(?:写封|致信)|write (?:an? )?(?:email|letter)|应用文',entire,re.I):
            return '应用文','写作'
        return '书面表达','写作'
    return base,None


def declared_count(lines):
    match = DECLARED.search(' '.join(normalized(ln) for _,ln in lines[:2]))
    return int(match[1]) if match else None


def question_anchors(lines, topic):
    raw = [normalized(ln) for _,ln in lines]
    numbered = [int(m[1]) for ln in raw if (m:=NUMBER.match(ln))]
    blanks = [int(next(n for n in value if n)) for value in BLANK.findall('\n'.join(raw))]
    if not blanks and topic in {'七选五','段落匹配','完形填空','语法填空','选词填空','语言运用'}:
        blanks = [int(n) for ln in raw for n in SPACED_BLANK.findall(ln)]
        if not blanks:
            blanks = [int(n) for ln in raw for n in re.findall(r'\(\s*(\d{1,3})\s*\) *(?= {2,}|$)',ln)]
    sources = (blanks, numbered) if topic in {'七选五','段落匹配','语法填空','选词填空'} else (numbered, blanks)
    special = recovery_anchors(raw,topic)
    if special and topic=='完形填空':
        sources = (special,*sources)
    elif special:
        sources = (*sources,special)
    return [list(dict.fromkeys(n for n in source if 1<=n<=160)) for source in sources]


def recovery_anchors(raw,topic):
    if topic=='段落匹配':
        # In heading-matching exercises the paragraph heading line can have a number and no text.
        bare = [int(m[1]) for ln in raw if (m:=STANDALONE_MATCH_NUMBER.fullmatch(ln))]
        if len(set(bare))>=3:
            return bare
    elif topic=='完形填空':
        # Prefer rows containing the complete printed set of choices over a number at a wrapped paragraph line.
        choices = [int(m[1]) for ln in raw if (m:=NUMBER.match(ln)) and
                   re.match(r'A[.、)].+?\bB[.、)].+?\bC[.、)].+?\bD[.、)]',m[2],re.I)]
        if len(set(choices))>=3:
            return choices
    elif topic=='听力' and re.search(r'numbered\s+blanks|填入.{0,8}空格', ' '.join(raw[:5]),re.I):
        # Fill-in listening tables can mix underscores with spaces where PDF extraction drops rules.
        table = [int(n) for ln in raw for n in LISTENING_TABLE_NUMBER.findall(ln)]
        if len(set(table))>=3:
            return table
    return []


def printed_range(lines, topic, *, whole_heading=True):
    raw = [normalized(ln) for _,ln in lines]
    for line in raw[:4]:
        match = EN_RANGE.search(line) or (RANGE.search(line) if (topic=='听力' or '小题' in line)
                                         and not re.search(r'笔试结束后',line)
                                         and (whole_heading or not main_heading(line)) else None)
        if match:
            start,end = [int(x.replace('l','1').replace('I','1')) for x in match.groups()]
            if 1<=start<=end<=160:
                return start,end
    if topic in WRITING_TOPICS or topic=='短文改错':
        # Older writing tasks are unnumbered. Do not mistake numbered instructions for questions.
        for line in raw[:5]:
            match = NUMBER.match(line)
            if match and 20 <= int(match[1]) <= 160:
                return int(match[1]),int(match[1])
        return None,None
    declared = declared_count(lines)
    for sequence in question_anchors(lines,topic):
        if len(sequence)<2 or sequence!=sorted(sequence):
            continue
        span = sequence[-1]-sequence[0]+1
        if (declared and declared==span and len(sequence)>=max(2,span-2)) or (not declared and span==len(sequence)):
            return sequence[0],sequence[-1]
    return None,None


def split_source(lines):
    parts = []
    current = None
    for item in filter_source({'page':page,'text':normalized(line),'original':line} for page,line in lines):
        page,line = item['page'],item['original']
        norm = normalized(line)
        if base := main_heading(norm):
            # A title may share a printed line with the first subsection.
            segment = re.split(r'(?=第[一二三四五六0-9]+节(?:(?:\s*[:(（])|\s+|语法|完形|短文|情景|开放|书面))',line,maxsplit=1)
            if len(segment)>1 and segment[0].strip():
                line, tail = segment
            elif (match:=INLINE_SECTION.search(norm)) and not re.search(r'\bdirections\b',norm[:match.start()],re.I):
                line,tail = norm[:match.start()],norm[match.start():]
            else:
                tail = None
            if current and current[0]==base and len(current[1])<=4 and not any(NUMBER.match(normalized(ln)) for _,ln in current[1]):
                parts.pop()
            current = (base,[(page,line.strip())])
            parts.append(current)
            if tail:
                current[1].append((page,tail.strip()))
        elif current and re.match(r'^(?:Ⅱ|II|2)[.、\s]+Guided\s*Writing',line,re.I):
            current = ('写作',[(page,line)])
            parts.append(current)
        elif current:
            current[1].append((page,line))
    output = []
    seen = set()
    for base, rows in parts:
        if len(rows)<2:
            continue
        blocks = []
        for page,line in rows:
            compact = re.sub(r'\s','',normalized(line))
            match = SUB.match(compact) or SECTION.match(compact) or re.match(r'^directions:insection([a-f])[,，]',compact,re.I)
            sub = match[1].upper() if match else ''
            if not blocks or (sub and sub!=blocks[-1][0]):
                blocks.append((sub,[(page,line)]))
            else:
                blocks[-1][1].append((page,line))
        for sub, block in blocks:
            if len(block)<2:
                continue
            if not sub and len(blocks)>1 and not any(NUMBER.match(normalized(ln)) for _,ln in block[1:]):
                continue
            topic,kind = identify(base,sub,block)
            chunks = [(topic,block)]
            if topic=='听力':
                if not sub and len(blocks)>1 and any(ln.startswith('听下面') for _,ln in block[1:]):
                    sub = '一'
                suffix = ('第'+sub+'节') if sub and sub not in 'ABCDEF' else (' '+sub+' 节' if sub else '')
                name = topic + suffix
                signals = [i for i,(_,ln) in enumerate(block[1:],1) if AUDIO.search(re.sub(r'\s','',normalized(ln)))]
                if signals and any(NUMBER.match(normalized(ln)) for _,ln in block[1:signals[0]]):
                    signals.insert(0,0)
                if len(signals)>=2:
                    chunks = [(f'{name} · 材料 {i+1}',block[start:stop]) for i,(start,stop) in
                              enumerate(zip(signals,signals[1:]+[len(block)]))]
                else:
                    chunks = [(name,block)]
            elif topic=='阅读理解':
                found = reading_passages(block)
                if len(found)>=2 and any(NUMBER.match(normalized(ln)) for _,ln in block[found[-1][1]+1:]):
                    chunks = [(f'阅读理解 {k} 篇',block[i:j]) for (k,i),j in zip(found,[v for _,v in found[1:]]+[len(block)])]
                elif sub:
                    chunks = [(f'阅读理解 · {sub} 节',block)]
            elif topic in ('语言运用','书面表达') and sub:
                chunks = [(f'{topic} · {sub} 节',block)]
            for label,chunk in chunks:
                size = len(' '.join(ln for _,ln in chunk))
                if label in seen or (size<25 and not any(question_anchors(chunk,topic))):
                    continue
                first,last = printed_range(chunk,topic,whole_heading=len(blocks)==1)
                output.append(PrintedGroup(label, topic, kind, chunk, first, last))
                seen.add(label)
    for i,group in enumerate(output):
        if group.topic in WRITING_TOPICS:
            continue
        before = output[i-1].last if i else None
        after = output[i+1].first if i+1<len(output) else None
        count = declared_count(group.lines)
        candidate = (before+1,after-1) if before is not None and after is not None else None
        if group.topic=='短文改错':
            if group.first is None and candidate and candidate[0]==candidate[1] and count is not None:
                group.first,group.last = candidate
            continue
        if group.first is not None:
            if not count and candidate and group.topic in ('段落匹配','听力'):
                anchors = set(recovery_anchors([normalized(ln) for _,ln in group.lines],group.topic))
                span = candidate[1]-candidate[0]+1
                extra = span-(group.last-group.first+1)
                if (3<=span<=12 and 0<extra<=2 and candidate[0]<=group.first<=group.last<=candidate[1]
                        and set(range(group.first,group.last+1))<=anchors<=set(range(candidate[0],candidate[1]+1))):
                    group.first,group.last = candidate
            continue
        if group.topic=='听力' and not count and candidate and candidate[1]-candidate[0] in (1,2,3):
            if AUDIO.search(re.sub(r'\s','',normalized(group.lines[0][1]))) and any(
                    seq and all(candidate[0]<=n<=candidate[1] for n in seq) for seq in question_anchors(group.lines,group.topic)):
                group.first,group.last = candidate
            continue
        if not candidate and count and 2<=count<=30:
            # A declared exercise length may establish the boundary next to one verified neighbor.
            # Only use it if the broken extraction still leaves multiple printed anchors in that window.
            candidate = (after-count,after-1) if after and after>count else (before+1,before+count) if before else None
        if not candidate or not 0<candidate[1]-candidate[0]+1<=30:
            continue
        if count and (candidate[1]-candidate[0]+1)!=count:
            continue
        if any(len(seq)>=2 and seq==sorted(seq) and candidate[0]<=seq[0]<=seq[-1]<=candidate[1]
               for seq in question_anchors(group.lines,group.topic)):
            group.first,group.last = candidate
    return output


def reading_passages(block):
    for pattern in (r'^\(([A-F])\)(?:\s|$)', r'^([A-F])$', r'^([A-F])\s{2,}(?=[A-Z])'):
        found = []
        has_question = False
        for i,(_,raw) in enumerate(block):
            line = normalized(raw)
            if ((match:=re.match(pattern,line)) and match[1]=='ABCDEF'[len(found)] and
                    (not found or has_question)):
                found.append((match[1],i))
                has_question = False
                if len(found)==6:
                    break
            elif NUMBER.match(line):
                has_question = True
        if len(found)>=2:
            return found
    return []


def paper_groups(paper):
    return split_source(source_lines(paper))
