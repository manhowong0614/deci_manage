"""Capture the nine supplied secondary textbooks with physical page evidence."""

import argparse
from bisect import bisect_right
from collections import Counter
import importlib.util
import json
from pathlib import Path
import re
import unicodedata

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
CAPTURE_ROOT = ROOT / 'instance/textbook-batch-secondary'
CJK = re.compile(r'[\u3400-\u9fff]')
POS = re.compile(r'(?<![A-Za-z])(?:linking\s+v|modal\s+v|abbr|adj|adv|prep|pron|num|conj|interj|det|vt|vi|n|v)\.')
HIGH_VOLUMES = {
    'cd1b44e52f16fdca': ('compulsory1', '必修第一册', ['Welcome Unit', 'Teenage Life', 'Travelling Around', 'Sports and Fitness', 'Natural Disasters', 'Languages Around the World']),
    '52ec9f7b5e7e7e07': ('compulsory2', '必修第二册', ['Cultural Heritage', 'Wildlife Protection', 'The Internet', 'History and Traditions', 'Music']),
    '65a8dff64f93127f': ('compulsory3', '必修第三册', ['Festivals and Celebrations', 'Morals and Virtues', 'Diverse Cultures', 'Space Exploration', 'The Value of Money']),
    'cc9e0d8d9402f90f': ('selective1', '选择性必修第一册', ['People of Achievement', 'Looking into the Future', 'Fascinating Parks', 'Body Language', 'Working the Land']),
    '8a2366ac1c9333ca': ('selective2', '选择性必修第二册', ['Science and Scientists', 'Bridging Cultures', 'Food and Culture', 'Journey Across a Vast Land', 'First Aid']),
    '14546e8e2dc72d2d': ('selective3', '选择性必修第三册', ['Art', 'Healthy Lifestyle', 'Environmental Protection', 'Adversity and Courage', 'Poems']),
    'f886f18f1c0dcc83': ('selective4', '选择性必修第四册', ['Science Fiction', 'Iconic Attractions', 'Sea Exploration', 'Sharing', 'Launching Your Career']),
}
JUNIOR_A, JUNIOR_B = '107d5e3ece6ae223', 'c7acb467eeb8e6a4'
IPA_SYMBOLS = {'"':'ˈ', '%':'ˌ', '3':'ɜ', '@':'ə', 'A':'ɑ', 'D':'ð', 'Q':'ɒ', 'S':'ʃ', 'T':'θ', 'U':'ʊ',
               'V':'ʌ', 'Z':'ʒ', '{':'æ', 'I':'ɪ', 'N':'ŋ', 'O':'ɔ', ':':'ː', '~':'̃', 'g':'ɡ', '\u03ad':'ː'}
PRIVATE_ASCII = dict.fromkeys(range(0xf020, 0xf07f))
PRIVATE_ASCII = {n:chr(n-0xf000) for n in PRIVATE_ASCII}


def clean(text):
    text = unicodedata.normalize('NFKC', text).replace('’', "'").replace('–', '-').replace('…', '...')
    return ' '.join(re.sub(r'[\x00-\x08\x0b-\x1f\u200b\ufeff]', '', text).split())


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def load_high_parser():
    script = ROOT.parent / 'deci_app/tools/capture-pep-high1.py'
    spec = importlib.util.spec_from_file_location('pep_high_source_capture', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ipa_value(value):
    return clean(''.join(part if part in ('NAmE', 'BrE', 'US', 'UK') else
                         ''.join(IPA_SYMBOLS.get(char, char) for char in part)
                         for part in re.split(r'(NAmE|BrE|US|UK)', value)))


def high_records(records, index):
    result = []
    for record in records:
        term = clean(record['term'].translate(PRIVATE_ASCII))
        raw = clean(' '.join(record['raw']).translate(PRIVATE_ASCII))
        unit = record['unit']
        if index:
            marker = re.search(r'\(([w1-5])\)', raw)
            unit = marker[1] if marker else None
            raw = re.sub(r'\(([w1-5])\)', '', raw)
        result.append(dict(term=term, raw=raw, unit=unit, file_page=record['file_page'],
                           y=record['y'], column=record['column'], proper=record['proper'], curriculum=record['curriculum']))
    return result


def finish_high(records):
    result = []
    i = 0
    while i < len(records):
        row = records[i]
        term, raw = row['term'], row['raw']
        tail = raw[len(term):].lstrip()
        if term == '(abbr. SF)' and result and result[-1]['term'] == 'science fiction':
            previous = result.pop()
            row = {**previous, 'raw': previous['raw']+' '+raw, 'unit':row['unit']}
            term, raw = row['term'], row['raw']
            tail = raw[len(term):].lstrip()
        renames = {'Aswan':'Aswan Dam', 'the Naadam':'the Naadam Festival', 'Inner':'Inner Mongolia Autonomous Region',
                   'Tadpoles':'Tadpoles Searching for Mother', 'Jean':'Jean Anthelme Brillat-Savarin',
                   'the Jet Propulsion':'the Jet Propulsion Laboratory', 'St Lawrence':'St Lawrence River',
                   'Isaac':'Isaac Asimov', 'dim':'dim sim'}
        merge_next = {'Inner':'Region', 'Tadpoles':'Mother', 'Jean':'Brillat-Savarin',
                      'the Jet Propulsion':'Laboratory', 'cm':'centimeter'}
        if term in merge_next and i+1 < len(records) and records[i+1]['term'] == merge_next[term]:
            other = records[i+1]
            tail += ' ' + other['raw']
            raw += '\n' + other['raw']
            row = {**row, 'unit':row['unit'] or other['unit']}
            i += 1
        # Distinguish the standalone adjective dim from the food in the glossary.
        if term != 'dim' or re.match(r'sim\s*/',tail):
            term = renames.get(term,term)
        phones = re.findall(r'/([^/]+)/',tail)
        text = re.sub(r'/[^/]+/', ' ', tail)
        zh_match = CJK.search(text)
        variants = []
        for match in re.finditer(r'\((?:NAmE|US|BrE|UK)\s+([a-zA-Z-]+)\)',text):
            alternate = match[1]
            if not alternate.startswith('-'):
                variants.append(alternate)
            else:
                for before, after in [('ise','ize'),('isation','ization'),('our','or'),('re','er')]:
                    if alternate[1:] == after and term.endswith(before):variants.append(term[:-len(before)]+after)
        if term=='consist' and not zh_match:
            zh='由……组成（见词组 consist of）'
        elif zh_match:
            first = zh_match.start()
            if '(' in text[:first] and ')' in text[first:]:
                opening = text[:first].rfind('(')
                if not re.search(r'\b(?:NAmE|US|BrE|UK)\b',text[opening:first]):first=opening
            zh = clean(text[first:])
        elif term=='science fiction' and i+1<len(records) and records[i+1]['term']=='(abbr. SF)':
            i+=1
            zh='科幻小说（或影片等）'
            raw+='\n'+records[i]['raw']
            row={**row,'unit':row['unit'] or records[i]['unit']}
        else:
            raise ValueError(f'Missing source definition at {row["file_page"]}: {term!r}')
        senses=[]
        starts = list(POS.finditer(zh))
        if starts:
            senses.append(dict(zh=zh[:starts[0].start()].strip(),pos=''))
            for pos,end in zip(starts,[*(x.start() for x in starts[1:]),len(zh)]):
                gloss=zh[pos.end():end].strip()
                if CJK.search(gloss):senses.append(dict(zh=gloss,pos=pos[0]))
        else:
            senses=[dict(zh=zh,pos='')]
        senses=[x for x in senses if CJK.search(x['zh'])]
        first_pos=list(POS.finditer(text[:max(0,text.find(zh))]))
        if first_pos and senses and not senses[0]['pos']:senses[0]['pos']=first_pos[-1][0]
        phonetic=' / '.join(ipa_value(p).strip('= ') for p in phones)
        if re.search('[\ue000-\uf8ff]',phonetic):
            raise ValueError(f'Unmapped IPA {term}: {phonetic!r}')
        result.append({**row,'term':term,'raw':raw,'zh':zh,'senses':senses,'phonetic':phonetic,
                       'variants':sorted(set(variants)-{term}),'source_type':'unit_glossary'})
        i += 1
    return result


def word_key(term):
    return clean(term).casefold().rstrip(' .')


def high_book(source,pages,ident):
    slug,volume,titles=HIGH_VOLUMES[ident]
    parser=load_high_parser()
    if slug=='compulsory1':
        book=parser.capture(Path(source['source']))
        book.update(publisher='人教版',title=f'人教版高中英语{volume}',source=source,page_offset=7,
                    review_state='source_checked')
        return book
    toc=pages[5]['text']
    notes,grammar,first,index,irregular=[int(re.search(label+r'\s*p\.\s*(\d+)',toc,re.I)[1])+7 for label in
        ('Notes','Grammar','Words and Expressions in Each Unit','Vocabulary','Irregular Verbs')]
    workbook=[int(n)+7 for n in re.findall(r'Unit\s+[1-5]\s+p\.\s*(\d+)',pages[4]['text'])]
    assert len(workbook)==5 and workbook==sorted(workbook)
    starts=[8,20,32,44,56]
    parser.MARKERS={f'unit {n}':n for n in range(1,6)}
    text_rows=parser.text_rows
    parser.text_rows=lambda page,no:text_rows(page,119 if no==first else 125 if no==index else 110)
    with pymupdf.open(source['source']) as document:
        entries=finish_high(high_records(parser.extract(document,first,index-1),False))
        alphabetical=finish_high(high_records(parser.extract(document,index,irregular-1,True),True))
    index_counts=Counter(word_key(r['term']) for r in alphabetical)
    entries_counts=Counter(word_key(r['term']) for r in entries)
    # The cross-reference can list the same proper noun twice, or include an extra headword.
    expected_extra={'52ec9f7b5e7e7e07':{'aswan dam'},'8a2366ac1c9333ca':set(),
                    'cc9e0d8d9402f90f':set(),'f886f18f1c0dcc83':set()}
    index_only=[]
    for row in alphabetical:
        term=word_key(row['term'])
        if term not in entries_counts:
            if not row['unit']:raise ValueError(f'Index-only term has no unit: {term}')
            row['unit']=int(row['unit'])
            row['source_type']='alphabetical_index'
            index_only.append(row)
    missing=list((entries_counts-index_counts).elements())
    if missing:raise ValueError(f'Unreconciled glossary terms: {missing}')
    extras=set((index_counts-entries_counts).elements())-{word_key(r['term']) for r in index_only}
    if extras != expected_extra.get(ident,set()):raise ValueError(f'Unreconciled repeated index terms: {extras}')
    entries.extend(index_only)
    for page in pages:
        n=page['file_page']
        unit = bisect_right(starts,n) if 8<=n<workbook[0] else bisect_right(workbook,n) if workbook[0]<=n<notes else None
        section = next(section for start,section in reversed([(1,'front_matter'),(8,'unit'),(workbook[0],'workbook'),
                    (notes,'notes'),(grammar,'grammar'),(first,'unit_glossary'),(index,'alphabetical_index'),
                    (irregular,'irregular_verbs'),(irregular+2,'back_matter')]) if n>=start)
        page.update(unit_no=unit,section=section,printed_page=n-7 if 8<=n<irregular+2 else None)
    units=[dict(no=i,label=f'Unit {i}',title=title,file_page=start,printed_page=start-7)
           for i,(title,start) in enumerate(zip(titles,starts),1)]
    return dict(edition=f'pep-en-senior-{slug}-{ident[:8]}',stage='高中',grade=10 if slug.startswith('compulsory') else 11,
                publisher='人教版',volume=volume,title=f'人教版高中英语{volume}',isbn='',page_offset=7,source=source,
                source_sha256=source['sha256'],source_filename=Path(source['source']).name,review_state='source_checked',
                entries=entries,primary=[],pages=pages,units=units,samples=[],
                reconciliation=dict(glossary_count=sum(entries_counts.values()),alphabetical_count=len(alphabetical),
                                    index_only=[r['term'] for r in index_only],repeated_index=sorted(extras)))


def junior_native_lines(page):
    for column,left,right in [(1,50,255),(2,265,470)]:
        rows={}
        for block in page.get_text('dict',clip=pymupdf.Rect(left,62,right,663))['blocks']:
            for line in block.get('lines',[]):
                for span in line['spans']:
                    x,y=span['origin']
                    row=next((n for n in rows if abs(y-n)<1.4),y)
                    rows.setdefault(row,[]).append((x,span['text']))
        for y,parts in sorted(rows.items()):
            yield column,round(y,2),min(x for x,_ in parts)-left,clean(''.join(t for _,t in sorted(parts)))


def junior_ocr_lines(page):
    width,height=page['width'],page['height']
    for column in (1,2):
        groups={}
        for box,text,_ in page['lines']:
            x=min(p[0] for p in box)*522/width
            y=sum(p[1] for p in box)/4*737/height
            if not (66<y<664 and (51<=x<255 if column==1 else 263<=x<467)):
                continue
            row=next((n for n in groups if abs(y-n)<4),y)
            groups.setdefault(row,[]).append((x,text))
        for y,parts in sorted(groups.items()):
            yield column,round(y,2),min(x for x,_ in parts)-(50 if column==1 else 265),clean(' '.join(t for _,t in sorted(parts)))


def junior_rows(lines,offset,unit_starts,ocr):
    unit=None
    block=''
    proper=False
    result=[]
    for page,column,y,x,line in lines:
        marker=re.fullmatch(r'Unit\s*([1-6])',line,re.I)
        if marker:
            unit=int(marker[1])+(offset==7);block='';continue
        if re.fullmatch(r'Topic\s*Talk|Lesson\s*\d|(?:Speaking|Writing)\s*Workshop|Reading\s*Club\s*[12]|Check Your Progress|Unit Summary|Project',line,re.I):
            block=line;continue
        if re.fullmatch(r'Proper\s*Nouns|Countries\s*and\s*Places|Names',line,re.I):
            proper=True;continue
        if not unit or not line or line.startswith(('说明','北师','Vocabulary')) or '三级要求以外词汇' in line:
            continue
        begins=x<13 and bool(re.match(r"[* ]*(?:[A-Za-z]|\d+\s+[A-Za-z])",line)) and not POS.match(line)
        if begins:
            result.append(dict(unit=unit,file_page=page,column=column,y=y,raw=line,proper=proper,section=block))
        elif result:
            result[-1]['raw']+=' '+line
    entries=[]
    for row in result:
        raw=row['raw']
        page=re.search(r'(\d{1,3})\s*$',raw)
        if not page:
            raise ValueError(f'Missing reference: {row}')
        ref=int(page[1]);text=raw[:page.start()].strip()
        # These editions print phonetics only for part of the headword inventory.
        zh=CJK.search(text)
        if not zh:raise ValueError(f'Missing Chinese gloss: {row}')
        phonetic=re.findall(r'/([^/]+)/',text)
        before=text[:zh.start()]
        split=POS.search(before)
        term=re.split(r'[/（(]',before[:split.start()] if split else before,1)[0].strip(' *')
        gloss=clean(re.sub(r'/[^/]+/','',text[zh.start():]))
        # Keep a parenthetical Chinese gloss that started just before the first Han character.
        if before.rstrip().endswith('('):gloss='('+gloss
        if ocr:
            fixes={
                'go tobed':'go to bed','getdressed':'get dressed','lookafter':'look after','makesure':'make sure',
                'afew':'a few','startoff':'start off','be ableto':'be able to','spacecapsule':'space capsule',
                'belongto':'belong to','forexample':'for example','thanksto':'thanks to','little bylittle':'little by little',
                'infrontof':'in front of','Whata pity!':'What a pity!','makeprogress':'make progress',
            }
            term=re.sub(r'(?<=[a-z])(?=[A-Z])',' ',fixes.get(term,term))
            gloss=gloss.replace('宅异','惊异').replace('玩要','玩耍').replace('引引起','引起').replace('碘的','腼腆的')
            if term=='T-shirt':gloss='T'+gloss
        gloss=re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])','',gloss)
        if row['proper']:
            row['unit']=max(1,bisect_right(unit_starts,ref))
            if ref>=unit_starts[-1]+22:row['unit']=len(unit_starts)
        entries.append({**row,'term':term,'zh':gloss,'senses':[dict(zh=gloss,pos=split[0] if split else '')],
                        'phonetic':'' if ocr else ' / '.join(phonetic),'variants':[],
                        'reference_page':ref,'source_type':'unit_glossary'})
    return entries


STARTER = [
    (15,'school subjects','Chinese|语文,English|英语,maths|数学,music|音乐,art|美术'),
    (17,'family members','mum|妈妈,dad|爸爸,brother|哥哥；弟弟,aunt|姑妈；姨妈,uncle|叔叔；舅舅,grandma|奶奶；外婆,grandpa|爷爷；外公'),
    (19,'jobs','doctor|医生,cook|厨师,nurse|护士'),
    (21,'things in the room','balls|球,bed|床,chair|椅子,clock|钟,coat|外套,computer|电脑,desk|书桌,shoes|鞋,floor|地板,wall|墙'),
    (23,'places','cinema|电影院,hospital|医院,bus stop|公交车站,park|公园,library|图书馆,supermarket|超市,post office|邮局'),
]


def junior_book(source,pages,folder):
    upper=folder.name==JUNIOR_A
    offset=7 if upper else 6
    titles=(['Starter','Family','School Life','Home and Places','Interests and Abilities'] if upper else
            ['Every Day','Food and Health','Rain or Shine','Landmarks','Now and Then','Animals'])
    starts=[1,29,51,73,95] if upper else [1,23,45,67,89,111]
    unit_end,lex_start,lex_end=(117,145,153) if upper else (133,168,179)
    with pymupdf.open(source['source']) as doc:
        lines=[(n,*line) for n in range(lex_start,lex_end+1) for line in
               (junior_native_lines(doc[n-1]) if upper else junior_ocr_lines(read(folder/f'ocr-{n:03}.json')))]
        (folder/'glossary-lines.json').write_text(json.dumps(lines,ensure_ascii=False,indent=2),encoding='utf-8')
        entries=junior_rows(lines,offset,starts,not upper)
    if upper:
        starter=[]
        for no,section,pairs in STARTER:
            for pair in pairs.split(','):
                term,zh=pair.split('|')
                if not re.search(r'(?<![A-Za-z])'+re.escape(term)+r'(?![A-Za-z])',pages[no-1]['text'],re.I):
                    raise ValueError(f'Starter term not present: {term}')
                starter.append(dict(unit=1,file_page=no,column=1,y=None,raw=term,section=section,term=term,zh=zh,
                                    senses=[dict(zh=zh,pos='')],phonetic='',variants=[],reference_page=no-offset,source_type='starter_word_builder'))
        entries=starter+entries
    for page in pages:
        n=page['file_page'];printed=n-offset
        ocr_file=folder/f'ocr-{n:03}.json'
        if not upper and ocr_file.exists():page['text']='\n'.join(r[1] for r in read(ocr_file)['lines'])
        page.update(printed_page=printed if 1<=printed<=lex_end-offset else None,
                    unit_no=bisect_right(starts,printed) if 1<=printed<unit_end else None,
                    section='front_matter' if printed<1 else 'unit' if printed<unit_end else
                    'unit_glossary' if lex_start<=n<=lex_end else 'appendix')
    units=[dict(no=i,label='Starter' if upper and i==1 else f'Unit {i-int(upper)}',title=title,file_page=start+offset,printed_page=start)
           for i,(title,start) in enumerate(zip(titles,starts),1)]
    volume='七年级上册' if upper else '七年级下册'
    return dict(edition=f'bnu-en-grade7{"a" if upper else "b"}-{source["sha256"][:8]}',stage='初中',grade=7,publisher='北师大版',
                volume=volume,title=f'北师大版英语{volume}',isbn='',page_offset=offset,source=source,
                source_sha256=source['sha256'],source_filename=Path(source['source']).name,
                review_state='source_checked' if upper else 'ocr_draft',entries=entries,primary=[],pages=pages,units=units,samples=[])


def capture(folder):
    source=read(folder/'source.json');pages=read(folder/'pages.json');ident=folder.name
    book=high_book(source,pages,ident) if ident in HIGH_VOLUMES else junior_book(source,pages,folder)
    (folder/'capture-draft.json').write_text(json.dumps(book,ensure_ascii=False,indent=2),encoding='utf-8')
    print(ident,book['title'],len(book['entries']),Counter(r['unit'] for r in book['entries']),book.get('reconciliation',''),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--only',nargs='*')
    args=parser.parse_args()
    for folder in sorted(p.parent for p in CAPTURE_ROOT.glob('*/source.json')):
        if args.only and folder.name not in args.only:continue
        try:capture(folder)
        except ValueError as error:print(folder.name,'ERROR',str(error),flush=True)
