"""Source-only vocabulary and sentence extraction. No generated meanings or translations."""
from collections import defaultdict
from functools import lru_cache
import json
import re
import unicodedata

CJK = re.compile(r'[\u3400-\u9fff]')
PART = r'(?:linking\s+v|modal\s+v|aux|abbr|adj|adv|prep|pron|num|conj|interj|excl|det|art|vt|vi|n|v)\.'
# A shared gloss may follow "n., vi. & vt." or "vi., vt. & n.".
POS = re.compile(r'(?<![a-zA-Z])'+PART+r'(?:\s*[,，&]\s*'+PART+r')*')
TOKEN = re.compile(r"[a-z]+(?:[-'][a-z]+)*")
INSTRUCTION = re.compile(r'\b(?:blank[s]?|underline|partner|discuss|in pairs|listen and|look at the picture|'
                         r'read the|work in|fill in|the following|the passage|the text|correct answer|exercise|'
                         r'complete the|answer the|your group|classmates|which of|tick the|true or false)\b', re.I)


def clean(text):
    return ' '.join(unicodedata.normalize('NFKC', text).replace('’', "'").replace('‘', "'")
                    .replace('\xad', '').replace('‐','-').replace('‑','-').split())


# A faithfully extracted false statement can still be a poor teaching example.
# Inspect the exercise instruction, which is often in a different text block.
_EXERCISE_PAGE = re.compile(
    r'correct(?:the|any|all|these|\d|four|five|three|two|six|them|their|grammatical|factual){0,4}'
    r'(?:mistakes?|errors?|false|wrong|incorrect)|true(?:or|/|\(t\)or)false|true\(t\)/false\(f\)'
    r'|false(?:statements?|sentences?)|identifythemistakes|find(?:the|andcorrectthe)(?:mistakes|errors)'
    r'|decidewhether.{0,62}?true|tick(?:the)?(?:true|false)|判断(?:正误|对错)|改错|纠错|改正错误'
    r'|write(?:t|true)fortrue|write(?:t|true)ifthe(?:sentence|statement)|t\(true\)orf\(false\)'
    r'|(?:write|choose|circle|mark|decide)(?:either)?t(?:or|/)f\b'
    r'|choosethe(?:correcttopic|sentencesthatdescribe|benefitsof)|matchthemtothecharacters')


def exercise_page(texts):
    return any(_EXERCISE_PAGE.search(re.sub(r'\s+', '', clean(t).casefold())) for t in texts if t)


def key(text):
    return ''.join(ch for ch in clean(text).casefold() if ch.isalnum())


def separate_readings(raw):
    """Distinct IPA blocks attached to grammatical categories need sense-aware audio."""
    labels = re.findall(r'/([^/\u3400-\u9fff]{1,60})/\s*(' + PART + ')', (raw or '').replace('．','.'))
    return len({clean(ipa) for ipa, _ in labels}) > 1


# Some glossaries omit parts of speech. Only flag known contrasts for review.
# These labels are not pronunciations and never select or approve a recording.
_GLOSS_CONTRASTS = {
    'wind': (r'风', r'蜿蜒|上发条|缠绕|迂回'),
    'close': (r'关|合上|闭合', r'接近|靠近|亲密'),
    'content': (r'内容|目录|含量', r'满意|满足'),
    'tear': (r'泪', r'撕'),
    'bow': (r'弓|蝴蝶结', r'鞠躬|低[（(]?头|点头'),
    'buffet': (r'自助餐', r'猛击|打来打去'),
    'lead': (r'带领|领导|引导', r'铅'),
    'polish': (r'波兰', r'磨光|抛光|擦光|擦亮|润色|润饰'),
    'live': (r'居住|生活', r'活的|现场|直播'),
}


def sense_audio_risks(targets):
    """An OCR omission in one edition must not hide a conflict seen in another."""
    explicit = set()
    by_word = defaultdict(set)
    categories = {}
    shared = defaultdict(set)
    readings = defaultdict(set)
    for ident, row in targets:
        pos = {re.sub(r'^v[ti]\.$', 'v.', tag)
               for s in row['senses'] for tag in re.findall(PART, s['pos'])}
        word = clean(row['en']).casefold()
        checksum = row.get('audio_sha256')
        if checksum:
            shared[word, checksum].add(ident)
        if word in _GLOSS_CONTRASTS:
            gloss = ' '.join(s.get('zh','') for s in row['senses'])
            groups = {i for i,rx in enumerate(_GLOSS_CONTRASTS[word]) if re.search(rx,gloss)}
            if len(groups)>1:
                explicit.add(ident)
            if checksum:
                readings[word, checksum].update(groups)
        if word == 'upload' and {'n.', 'v.'} <= pos:
            explicit.add(ident)
        if len(pos)>1:
            categories[ident] = word, pos
        if separate_readings(row.get('raw')):
            explicit.add(ident)
            by_word[word].update(pos)
    # This only nominates a pronunciation check. No audio or sense is copied.
    related = {k for k,(word,pos) in categories.items()
               if word in by_word and len(pos & by_word[word])>1}
    # Asset IDs vary by book even when the actual recording is identical.
    for key, ids in shared.items():
        if ids & (explicit | related) or len(readings.get(key, ()))>1:
            related.update(ids)
    return explicit, related - explicit


def source_match(line, text):
    # Preserve word boundaries, in particular for short words such as "he" and "in".
    value = clean(line).lower()
    return bool(value and re.search(r'(?<![a-z])'+re.escape(value)+r'(?![a-z])', clean(text).lower()))


def split_senses(rows):
    senses = []
    for row in rows:
        part = row.get('pos') or ''
        # Do not split inside usage notes.
        for gloss in re.split(r'[;；](?![^（(]*[）)])', row['zh']):
            gloss = gloss.strip(' ,，;；')
            item = {'pos':part, 'zh':gloss}
            if CJK.search(gloss) and item not in senses:
                senses.append(item)
    return senses


# A parenthetical short form belongs to the headword, not the Chinese gloss.
_SHORT_FORM = re.compile(r'[（(][^()（）一-龥]*?\babbr\.\s*[A-Z]{2,8}\s*[)）]')


def parse_glossary(text):
    """Keep separate verb, noun, etc. blocks. Original typography is retained separately."""
    text = re.sub(r'[\x00-\x1f]', ' ', text).replace('．', '.')
    # Some two-column word lists append the next unit label to a page number.
    text = re.sub(r'\s*\d{1,3}\s+UNIT\s*\d{1,2}\s*$', '', text)
    text = re.sub(r'\s*(?:[（(]\s*\d+\s*[)）]|\d{1,3})\s*$', '', text)
    # Remove paired verb forms before the IPA matcher can join their two slashes.
    text = re.sub(r'[(（]\s*[a-z]+/[a-z]+,\s*[a-z]+/[a-z]+\s*[)）]', ' ', text)
    text = re.sub(r'/[^/\u4e00-\u9fff]{1,70}/', ' ', text)
    text = re.sub(r'\s*Unit\s+\d+.*$', '', text)
    text = _SHORT_FORM.sub(' ', text)
    parts = list(POS.finditer(text))
    rows = []
    for i, part in enumerate(parts):
        gloss = text[part.end():parts[i+1].start() if i+1<len(parts) else None].strip()
        gloss = re.sub(r'^\([a-zA-Z, /-]+\)\s*', '', gloss)
        gloss = re.sub(r'(?<=[一-龥])\s+(?=[一-龥])', '', gloss)
        if gloss.endswith('」') and '「' not in gloss:
            gloss = gloss[:-1].rstrip()
        if CJK.search(gloss):
            label = ' '.join(part[0].split())
            if ',' in label or '，' in label:
                label = re.sub(r'\s*[,，]\s*', ', ', re.sub(r'\s*&\s*', ' & ', label))
            rows.append(dict(pos=label, zh=gloss))
    return split_senses(rows)


_GLOSS_LABEL = re.compile(r'(?<![a-zA-Z])(?:n|vt|vi|v|adj|adv|prep)(?=[.．]?\s*[（(一-龥])')


def stray_gloss_letter(text):
    """An isolated Latin letter in a Chinese gloss needs a source check."""
    text = re.sub(r'T恤|X光|(?<![A-Za-z])I(?=\s*(?:的|后))', ' ', text)
    return bool(re.search(r'(?<![A-Za-z])[A-Za-z]\s*[一-龥]|[一-龥]\s*[A-Za-z](?![A-Za-z])', text))


def paired_marks(text):
    stack = []
    marks = {'(':')', '[':']', '《':'》', '“':'”', '〈':'〉'}
    for char in clean(text):
        if char in marks:
            stack.append(marks[char])
        elif char in marks.values() and (not stack or stack.pop() != char):
            return False
    return not stack


def truncated_headword(term, raw):
    """An IPA column can split one English headword across two spans."""
    text = re.sub(r'/[^/一-龥]{1,80}/', ' ', clean(raw))
    prefix = re.split(r'[一-龥《]', text, 1)[0].strip('* ')
    if (term, prefix) in (('these', 'these this'), ('those', 'those that')) and '的复数形式' in raw:
        return False
    if not prefix.startswith(term):
        return False
    tail = prefix[len(term):].strip()
    # Exclude POS labels, usage notes, US/UK variants and alternate forms.
    if not tail or tail[0] in '([=/,.;' or POS.match(tail):
        return False
    if re.match(r'^(?:modal\s*v|linking\s*v|number|abbr|adv|adj|prep|conj|pron)\b', tail, re.I):
        return False
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z' -]{1,55}(?:/sb|/sth)?\s*(?:\([^)]*\)\s*)*\(?", tail))


# A slash between classroom alternatives is not the delimiter of an IPA
# transcription. Match only short, known pairs in the English column.
_ALTERNATIVE = re.compile(
    r"(?<![a-z/])(?:a/an|hello/hi|goodbye!/bye-bye!/bye!|good/nice|"
    r"this/that|these/those|she/he|it/are they|open/close|on/off|"
    r"talk/eat|sb/sth|there is/are)(?![a-z/])", re.I)


def omitted_alternative(term, raw):
    if not raw or len(raw)>240:
        return False
    def normalize(value):
        text = re.sub(r'\s*/\s*', '/', clean(value).casefold())
        return re.sub(r'\b(sb|sth)\.', r'\1', text)
    prefix = normalize(CJK.split(raw,1)[0].strip('* '))
    head = normalize(term)
    return any(m[0] not in head for m in _ALTERNATIVE.finditer(prefix))


def glossary_problem(term, zh, senses, raw, captured, *, native=False):
    if not senses:
        return 'missing_sense'
    if re.match(r'^的(?:复数|单数|过去|比较|最高|现在分词)',zh.strip()):
        return 'headword_mismatch'
    if term in ('these', 'those') and raw and '的复数形式' in raw:
        singular = 'this' if term == 'these' else 'that'
        notes = re.findall(r'(?<![A-Za-z])([A-Za-z]+)\s*的复数形式', zh)
        if notes != [singular]:
            return 'gloss_conflict'
    if omitted_alternative(term,raw):
        return 'truncated_headword'
    # A single OCR gloss can collapse printed sense boundaries into commas.
    # Require the entire sequence in the source, outside parenthetical notes.
    if len(senses) == 1 and raw:
        parts = re.split(r'[，,](?![^（(]*[）)])', senses[0]['zh'])
        if len(parts) > 1 and all(re.fullmatch(r'[一-龥（）() ]+', part) for part in parts):
            printed = re.sub(r'\s+', '', raw.replace(';', '；'))
            expected = re.sub(r'\s+', '', '；'.join(parts))
            if expected in printed:
                return 'gloss_conflict'
    if len(senses)==1 and re.search(r'[一-龥][;；]\s*[(（]\d{1,3}[)）]\s*$',raw or ''):
        return 'truncated_gloss'
    if term.casefold()=='after school' and re.match(r'^\s*[*]?\s*afterschool(?=[一-龥\s/])',raw or '',re.I):
        return 'headword_mismatch'
    if term.casefold() == 'the' and re.fullmatch(r'[这那些个，、,；;（）()\s]+', zh):
        return 'article_context_required'
    if not all(paired_marks(s) for s in [term, zh, *(a['zh'] for a in senses)]):
        return 'unbalanced_gloss'
    if any(stray_gloss_letter(s['zh']) for s in senses):
        return 'stray_gloss_letter'
    if any(re.search(r'(?i:linking\s*v|modal\s*v|adj|adv|vt|vi)\.', s['zh']) for s in senses):
        return 'unresolved_pos'
    # A non-embedded glyph can detach a trailing character into the previous row.
    if re.search(r'([一-龥])\s+\1$', zh) or (
            len(TOKEN.findall(term.lower()))>=3 and len(CJK.findall(zh))==1):
        return 'truncated_gloss'
    if re.search(r'\s+[.?!,:](?!\.)',term):
        return 'malformed'
    # Preserve printed hyphens. OCR output is a reason to check, never to auto-correct.
    if len(term.split()) > 1 and re.match(
            r'^\s*\*?\s*' + r'[-‐‑]'.join(map(re.escape, term.split())) + r'(?=\s|/|$)', raw or '', re.I):
        return 'headword_mismatch'
    # Spaces are significant for compounds. A native "breakthrough" is not "break through".
    if native and ' ' in term and re.match(
            r'^\s*\*?' + re.escape(term.replace(' ', '')) + r'(?=\s|/|$)', raw, re.I):
        return 'headword_mismatch'
    if truncated_headword(term, raw):
        return 'truncated_headword'
    # A native, aligned glossary can be more complete than a paraphrased capture.
    # A second OCR pass is not entitled to silently replace a checked reading.
    kept = ''.join(CJK.findall(''.join(s['zh'] for s in senses)))
    # An aligned native glossary line may have no POS label at all. In that
    # case parse_glossary falls back to the capture, which may be abbreviated.
    if native and raw and ''.join(CJK.findall(raw)) != kept:
        return 'gloss_conflict'
    if not native:
        for item in captured:
            if ''.join(CJK.findall(item['zh'])) not in kept:
                return 'gloss_conflict'
    return None


_COLOURS = {
    'red':'红', 'orange':'橙', 'yellow':'黄', 'green':'绿', 'blue':'蓝',
    'purple':'紫', 'black':'黑', 'white':'白', 'brown':'棕', 'pink':'粉',
    'grey':'灰', 'gray':'灰',
}


def colour_order_conflict(en, zh):
    """Flag reordered colour lists without treating names or 黑白相间 as literal lists."""
    palette = '|'.join(_COLOURS)
    terms = re.findall(r'\b(?:'+palette+r')\b', en.lower())
    if len(terms)<2:
        return False
    values = re.findall(r'([红橙黄绿蓝紫黑白棕粉灰])色', zh.replace('粉红色','粉色').replace('橘色','橙色'))
    labels = [_COLOURS[t] for t in terms]
    return sorted(values)==sorted(labels) and values!=labels


def translation_issue(en, zh):
    """Definite OCR/translation failures. Never infer a replacement from a keyword."""
    if re.search(r'[\ufffd⁇\ue000-\uf8ff]|(?:师乃|师曰|臣禹锡等谨按|贡举志|谓.{1,3}曰|曰[。！？])',zh):
        return 'broken_translation'
    if re.search(r'(.{3,10})\1{3,}',zh):
        return 'repeated_translation'
    source = clean(en).casefold()
    if re.fullmatch(r'good morning(?:[, ].*)?[.!]',source) and '早报' in zh:
        return 'greeting_sense'
    if ('统治者' in zh and re.search(r'\brulers?\b',source) and re.search(
            r'\b(?:crayons?|pens?|pencils?|schoolbags?|green|yellow|red|blue|book|eraser|on the desk)\b',source)):
        return 'stationery_sense'
    if re.fullmatch(r"(?:what(?:'s| is) that|what are those)\?",source) and zh.startswith(('这是','这些是')):
        return 'demonstrative'
    return None


def complete_sentence(en, zh):
    """Reject incomplete examples even when the page really contains that fragment."""
    # A dialogue can print a dependent answer on its own line. Require
    # context for these, while retaining "Because of ..." and full clauses.
    if re.match(r'^Because\s+(?!of\b)[^,;:!?]+[.!]$', clean(en), re.I):
        return False
    if re.match(r'^(?:Think about other exercises\b|Connect your personal experience with the\b|'
                r'Listen and |Work in (?:pairs|groups)|Share what you know about |Read the text\b|'
                r'Look at the (?:picture|video)|Fill in the blanks|Match the |Complete the |Underline |'
                r'Choose the (?:best|correct) )', en, re.I):
        return False
    return (en.endswith(('.', '?', '!')) and zh.endswith(('。', '？', '！', '?', '!'))
            and bool(CJK.search(zh) and TOKEN.search(en.lower()))
            and en.endswith('?')==zh.endswith(('?', '？'))
            and paired_marks(en) and paired_marks(zh)
            and not colour_order_conflict(en, zh)
            and not re.search(r'_{2,}|\.{3}|…|\S[,;:!?][A-Za-z]|�', en)
            and not translation_issue(en,zh))


def unresolved_parts_of_speech(proof, senses):
    """Catch OCR merging two grammatical categories into a single glossary entry."""
    if any(re.match(r'&\s*(?:vt|vi|v|n|adj|adv)(?:\b|[一-龥])', s['zh']) for s in senses):
        return True
    proof = re.sub(r'/[^/\u4e00-\u9fff]{1,70}/', ' ', proof)
    tags = set(_GLOSS_LABEL.findall(proof))
    return len(tags) > 1 and len({s['pos'] for s in senses}) < 2


def glossary_abbreviation(term, proof):
    """An abbreviation after the full headword is a spelling, not a POS."""
    match = re.fullmatch(r'\s*' + re.escape(term) + r'\s+abbr[.．]\s*([A-Z]{2,8})\s+([一-龥].*)',
                         proof, re.S)
    if not match:
        return None
    initials = ''.join(w[0].upper() for w in term.split() if w.lower() not in ('the','of','and'))
    return match[1] if match[1] == initials else None


def glossary_senses(base, proof, native=False, *, aligned=False, transcribed=False):
    """Supplement an authenticated capture only with aligned, legible source blocks."""
    checked = split_senses(base)
    if _SHORT_FORM.search(proof) and not re.search(r'\babbr\.', _SHORT_FORM.sub('', proof)):
        checked = [dict(s, pos='') if s['pos']=='abbr.' else s for s in checked]
    parsed = parse_glossary(proof)
    if not parsed or '�' in proof:
        return checked
    # Some cards distinguish identical translations with a grammatical hint.
    # Only restore the label from a checked transcription, never from the hint alone.
    if transcribed and len(checked)==len(parsed) and not any(s['pos'] for s in checked):
        # A verified range such as （0～9 的任何一个）数字 is part of
        # the gloss. Keep the digit guard on all unverified OCR.
        if (len(parsed) == 1 and parsed[0]['zh'] == checked[0]['zh']
                and re.match(r'^[（(]\d+～\d+\s*的', checked[0]['zh'])):
            return parsed
        suffix = {'n.':'（名词）', 'v.':'（动词）', 'vt.':'（动词）', 'vi.':'（动词）',
                  'vi. & vt.':'（动词）', 'vt. & vi.':'（动词）'}.get(parsed[-1]['pos'])
        if (suffix and checked[-1]['zh']==parsed[-1]['zh']+suffix
                and all(a['zh']==b['zh'] for a,b in zip(checked[:-1],parsed[:-1]))
                and len({s['pos'] for s in parsed})==1):
            return [dict(s, pos=parsed[0]['pos']) for s in checked]
    han = lambda s: ''.join(CJK.findall(s))
    if not checked or not aligned and not any(han(a['zh']) in han(b['zh']) or han(b['zh']) in han(a['zh'])
                              for a in checked for b in parsed):
        return checked
    if any(re.search(r'[�\ue000-\uf8ff]|Unit|课程标准|出版社|^\W*[/0-9]', s['zh'])
           or s['zh'].endswith(('，', '、', '（')) for s in parsed):
        return checked
    if native or (len({s['pos'] for s in parsed})>1
                  and not any(re.search('[a-zA-Z0-9]',s['zh']) for s in parsed)
                  and not any(s['zh'].count('（')!=s['zh'].count('）') for s in parsed)):
        return parsed
    # OCR candidates with different spelling/meaning stay in the evidence for review.
    prior = [han(s['zh']) for s in checked]
    extra = [s for s in parsed if han(s['zh']) not in prior]
    if not extra and all(meaning in [han(s['zh']) for s in parsed] for meaning in prior):
        return parsed
    return checked


def ocr_proof(folder, entries):
    proof_file = folder/'proof.json'
    if proof_file.is_file():
        return [row['proof'].strip() for row in json.loads(proof_file.read_bytes())]
    if not entries or not (folder/f"ocr-{entries[0]['file_page']:03}.json").exists():
        return ['']*len(entries)
    lines = defaultdict(list)
    for page in {row['file_page'] for row in entries}:
        path = folder/f'ocr-{page:03}.json'
        if not path.is_file():
            continue
        data = json.loads(path.read_bytes())
        for quad, text, _ in data['lines']:
            x = min(x for x,y in quad) * 1430/data['width']
            y = sum(y for x,y in quad) * 1430/(4*data['width'])
            lines[page, 1+int(x>=703)].append((y,x,text))
    result = []
    for i,row in enumerate(entries):
        p,col,y = (row[k] for k in ('file_page','column','y'))
        following = entries[i+1] if i+1<len(entries) else {}
        stop = following['y'] if (following.get('file_page'),following.get('column'))==(p,col) else 1910
        raw = ' '.join(z for v,x,z in sorted(lines[p,col]) if y-15<=v<stop-15)
        result.append(re.split(r'(?<=\))\s+(?=[A-Za-z*])',raw,maxsplit=1)[0])
    return result


def suspect_line_endings(rows):
    """OCR can mistake a possessive apostrophe at a line wrap for a question mark."""
    for quad, text, score in rows:
        text = clean(text)
        if score<.86 or len(text)<6 or not text.endswith('?'):
            continue
        x,y = quad[0]
        height = max(1,quad[3][1]-y)
        # Look below this line in its own column, not at the next OCR record.
        below = [(box[0][1],clean(s)) for box,s,confidence in rows
                 if confidence>=.8 and abs(box[0][0]-x)<2.5*height
                 and .6*height<box[0][1]-y<2.75*height]
        if below and re.match(r"^[a-z]+(?: [a-z]+){0,2}\?", min(below)[1]):
            yield text


def missing_sentence_start(line, texts):
    """Reject a standalone tail after an introductory clause split by a page wrap."""
    sentence = clean(line)
    if not sentence:
        return False
    found_tail = False
    for text in texts:
        if not text:
            continue
        source = clean(text)
        start = source.find(sentence)
        while start >= 0:
            before = source[:start].rstrip()
            # A second, genuinely standalone occurrence can support the same sentence.
            if not before or before.endswith(('.', '?', '!', '。', '！', '？')):
                return False
            if re.search(r"(?:^|[.!?。！？]\s*|\s)(?:"
                         r"(?:With|When|After|Before|While|Although|Since|If|As|Until|Once)\s+"
                         r"[^.?!。！？]{1,140}|([A-Za-z]+),\s*(?i:\1)),$", before):
                found_tail = True
            start = source.find(sentence, start + len(sentence))
    return found_tail


def suspect_wrap(page, line):
    return any(clean(line).endswith(suffix) for suffix in page.get('suspect_endings',())) and not any(
        clean(line)==clean(t) for t in page.get('transcripts',()))


def extra_pages(folder, page):
    for prefix in ('win', 'ocr'):
        filename = folder/f'{prefix}-{page:03}.json'
        if not filename.exists():
            continue
        data = json.loads(filename.read_bytes())
        if prefix == 'win':
            yield '\n'.join(line['v'] for line in data['lines'])
        else:
            yield '\n'.join(text for _,text,score in data['lines'] if score>=.86)


def sentences(text, limit):
    text = clean(text)
    for match in re.finditer(r"""(?:^|(?<=[.!?])\s+|["“])([A-Z][a-zA-Z ,'\-]{6,175}[.!?])(?=\s|$|["”])""", text):
        line = match[1]
        if (3<=len(line.split())<=limit and not INSTRUCTION.search(line)
                and not re.search(r'\b[A-Z]{2,}\b|[a-z][A-Z]|\b(?:of|in|and|a|the|to)[.?!]$',line)):
            yield line



# Work inside a single PDF text block. A line wrap is not a sentence boundary.
# Speaker labels may be present even when a dialogue uses no quotation marks.
_SPEAKER = re.compile(
    r"(?:^|(?<=[.!?])\s+|\n)\s*(?:(?:Mr|Ms|Mrs|Dr)\.?\s+)?"
    r"(?:[A-Z][a-z]{1,16}(?: [A-Z][a-z]{1,16})?|[A-Z]{1,12})\s*[:：]\s*(?=[“\"A-Z])")
_CONTEXT = re.compile(r"""(?:^|(?<=[.!?])\s+|[“"])([A-Z][a-zA-Z ,'\-]{3,205}[.!?])(?=\s|$|["”])""")
_NOISE = re.compile(
    r"^([A-Z][a-z]{2,}) (?i:\1)\b|\b([A-Za-z']+) +\2\b|\b[A-Z]{2,}\b|[a-z][A-Z]|^[A-H] [A-Z]|(?<![a-zA-Z'])[b-hj-z]\b|[, ]+[.!?]$"
    r"|\b(?:of|in|and|a|the|to|with|an|for|my|your|at|is|are|was|were)[.?!]$"
    r"|^(?:Unit|Lesson|Activity|Task|Step|Part|Project|Choose|Match|Read and|Write a|When listening|Let's (?:talk|sing|chant))\b")


def contexts(block, limit):
    """Additional candidates only. Leave imperfect or unverified readings for review."""
    for turn in _SPEAKER.split(block):
        text = clean(turn)
        for match in _CONTEXT.finditer(text):
            line = match[1]
            if (2 <= len(line.split()) <= limit and not _NOISE.search(line)
                    and not INSTRUCTION.search(line) and source_match(line, block)):
                yield line


IRREGULAR = {'go':('went','gone'), 'take':('took','taken'), 'make':('made',), 'bring':('brought',),
             'teach':('taught',), 'buy':('bought',), 'see':('saw','seen'), 'find':('found',),
             'give':('gave','given'), 'run':('ran','running'), 'write':('wrote','written'),
             'get':('got','gotten','getting'), 'do':('does','did','done'), 'come':('came',),
             'think':('thought',), 'have':('has','had'), 'say':('said',), 'eat':('ate','eaten'),
             'child':('children',), 'man':('men',), 'woman':('women',), 'foot':('feet',),
             'tooth':('teeth',)}


@lru_cache(maxsize=24000)
def forms(term):
    value = clean(term).casefold()
    words = TOKEN.findall(value)
    if not words or value.startswith(('sb.', 'sth.')):
        return ()
    head = words[0]
    variants = {head}
    if len(head)>=3 and head not in {'the','and','for','with','from','into','are','you','its','his'}:
        variants.update(IRREGULAR.get(head, ()))
        variants.add(head+'s')
        if head.endswith(('s','sh','ch','x','o')):
            variants.add(head+'es')
        if re.search('[^aeiou]y$', head):
            variants.update((head[:-1]+'ies',head[:-1]+'ied'))
        variants.add(head+('d' if head.endswith('e') else 'ed'))
        variants.add((head[:-1] if head.endswith('e') else head)+'ing')
    return tuple(sorted(variants))


@lru_cache(maxsize=24000)
def pattern(term):
    original = clean(term).casefold()
    parts = re.split(r"(\.{2,}|…+|\bsb\.?|\bsth\.?)", original)
    head = forms(term)
    if not head or not parts[0].strip():
        return None
    lead = TOKEN.match(parts[0])
    if not lead:
        return None
    chunks = []
    for i,part in enumerate(parts):
        if i%2:
            chunks.append(r"(?:\s+[a-z][a-z'-]*){0,4}" if part.startswith('.') else r"(?:\s+[a-z][a-z'-]*){1,4}")
        elif not i:
            tail = part[lead.end():].rstrip()
            # A compound noun can inflect at its end. Do not pluralise phrasal verbs.
            if original == 'monarch butterfly':
                chunks.append(r'monarch butterfl(?:y|ies)')
            else:
                chunks.append('(?:'+'|'.join(map(re.escape,head))+')'+re.escape(tail))
        elif part.strip():
            chunks.append(r'\s+'+re.escape(part.strip()))
    return re.compile(r"(?<![a-z'-])"+''.join(chunks)+r"(?![a-z'-])",re.I)


def matched_sense(senses, zh):
    # Only an unambiguous, whole source gloss warrants automated sense attribution.
    hits = [n for n,s in enumerate(senses,1) if any(
        len(g)>=2 and g in zh for g in re.split('[，,、]',s['zh']) if CJK.search(g))]
    return hits[0] if len(hits)==1 else None
