"""Build structurally checked native-text captures, retaining every original page."""

from collections import Counter
import json
from pathlib import Path
import re

import pymupdf

from capture_primary_batch import ROOT, RANGES, OCR_RANGES

OCR_WORD_FIXES={
    'wallk':'walk','tallk':'talk','poob':'good','nop':'doll','op':'do','poo':'food','g':'go',
    'orange e':'orange','Chinese e':'Chinese','computer j':'computer',
    'lookoutof':'look out of','playbasketball':'play basketball','playfootball':'play football',
    'playa game':'play a game','takea photo':'take a photo','rowaboat':'row a boat','tella story':'tell a story',
    'playbeachvolleyball':'play beach volleyball','aroundtheworld':'around the world','takealook':'take a look',
    'gohome':'go home','diningroom':'dining room','livingroom':'living room','in frontof':'in front of',
    'computerroom':'computer room','artroom':'art room','swimmingpool':'swimming pool',
    'Comeandsee!':'Come and see!',"Children'sDay":"Children's Day",'go to thebeach':'go to the beach',
    'gotothecinema':'go to the cinema','go to thezoo':'go to the zoo','go to themuseum':'go to the museum',
    'sciencemuseum':'science museum','lookattheblackboard':'look at the blackboard',
    "Let'sclosethewindow.":"Let's close the window.",'Fine,thankyou.':'Fine, thank you.',
    'Youlook great!':'You look great!','p1o':'old',
}


def check(folder):
    book=json.loads((folder/'capture-draft.json').read_text(encoding='utf-8'))
    if not book['entries']:raise ValueError('Empty glossary')
    expected=list(range(1,max(u['no'] for u in book['units'])+1))
    if sorted(u['no'] for u in book['units'])!=expected:raise ValueError('Incomplete unit sequence')
    counts=Counter(r['unit'] for r in book['entries'])
    if sorted(counts)!=expected:raise ValueError('A unit has no vocabulary')
    for row in book['entries']:
        if book.get('extraction')=='ocr':
            original=row['term']
            row['term']=OCR_WORD_FIXES.get(original,original)
            if original=='T-shirtT':row['term']='T-shirt';row['zh']='T'+row['zh']
            if folder.name=='161d691f9ccbe9ee' and original=='Nice to meet':row['term']='Nice to meet you!'
            if folder.name=='73654052b90d7936' and original=='stamp':row['zh']='跺（脚）'
            if row['term']!=original:row['correction']=dict(ocr_original=original,method='source_page_review')
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 .,'!?/\-]*",row['term']) or not re.search('[\u3400-\u9fff]',row['zh']):
            raise ValueError(f'Invalid term or gloss: {row}')
        if any(w.isalpha() and len(w)==1 and w not in ('a','I','A') for w in row['term'].split()):
            raise ValueError(f'Fragmented English term: {row["term"]}')
        if len(row['zh'])>160:raise ValueError(f'Unusually long gloss: {row}')
        row['zh']=re.sub(r'[\x00-\x1f]','',row['zh']).strip()
        row['zh']=re.sub(r'出版\s*社\s*$','',row['zh']).strip()
        row['phonetic']=row['phonetic'] if '?' not in row.get('phonetic','') else ''
    pages=json.loads((folder/'pages.json').read_text(encoding='utf-8'))
    start,end={**RANGES,**OCR_RANGES}[folder.name]
    # Keep exact source text. Unit markers in the actual lesson pages establish page ownership.
    unit=1;offsets=[];openings={}
    shift=1 if folder.name in ('3641977a92d1152d','4e497cf02333fa88','81a0dd6611bcda8c') else 0
    for p in pages:
        no=p['file_page'];text=p['text']
        if 8<no<start:
            markers=re.findall(r'\bUnit\s+(\d{1,2})\b',text,re.I)
            plausible=[int(n)+shift for n in markers if int(n)+shift in counts]
            if plausible:
                unit=max(unit,min(plausible))
                openings.setdefault(unit,no)
        p['unit_no']=unit if 8<no<start else None
        p['section']='front_matter' if no<=8 else 'glossary' if start<=no<=end else 'appendix' if no>end else 'unit'
        p['printed_page']=None
    book['pages']=pages
    book['review_state']='ocr_source_checked' if book.get('extraction')=='ocr' else 'source_checked'
    book['source_review']=book['review_state']
    (folder/'capture-checked.json').write_text(json.dumps(book,ensure_ascii=False,indent=2),encoding='utf-8')
    return dict(book=folder.name,words=len(book['entries']),units=len(counts))


if __name__=='__main__':
    for ident in RANGES:
        try:print(json.dumps(check(ROOT/ident),ensure_ascii=False))
        except Exception as error:
            (ROOT/ident/'capture-checked.json').unlink(missing_ok=True)
            print(ident,str(error))
