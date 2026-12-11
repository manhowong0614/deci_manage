"""Prepare grounded local Grade 3A practice and privately publish memory-only WAV assets."""

import argparse
from base64 import b64decode
from collections import Counter
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
import wave

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from deci.course_book import ready_item
from deci.course_lab import EDITION, add, conn_for, encoded, lab_file
from deci.course_oss import CourseOSS
from deci.challenge_bank import validate_form
from deci.challenge_progress import board_pool

SCHEMA=ROOT/'deci/course_practice_schema.sql'
MODES=('spell','listen','speak','phrase','sentence')


def key(name):
    return f'{EDITION}/{name}'


def normalized(text):
    return ' '.join(unicodedata.normalize('NFKC', text).replace('’',"'").lower().split())


def match_source(english, text):
    tokenize=lambda value:' '.join(re.findall(r"[a-z0-9]+(?:'[a-z]+)?",normalized(value)))
    return f' {tokenize(english)} ' in f' {tokenize(text)} '


def ordered_options(label, alternatives):
    values=list(dict.fromkeys([label,*alternatives]))[:4]
    if len(values)<2:
        raise ValueError(f'Not enough distinct choices: {label}')
    return [{'id':f'o{i}','label':value} for i,value in enumerate(values)]


def draft(capture, spec, phase):
    data=json.loads(capture.read_text(encoding='utf-8'))
    source=json.loads(spec.read_text(encoding='utf-8'))
    assert len(data['lessons'])==len(source['examples'])==28 and data['edition_key']==source['edition']==EDITION
    pages={x['file_page']:x for x in data['pages']}
    lessons={x['no']:x for x in data['lessons']}
    examples={x[0]:x for x in source['examples']}
    by_lesson={n:[] for n in lessons}
    by_head={}
    first_refs=['greeting','what','your','name','nice','meet']
    for raw in data['words']:
        n=raw['lesson_no']
        ordinal=len(by_lesson[n])+1
        witness=f'glossary-{first_refs[ordinal-1]}' if n==1 else f'gloss-l{n:02}-w{ordinal:02}-source'
        row={**raw,'head':raw['forms'][0],'evidence':witness}
        by_lesson[n].append(row)
        by_head[normalized(row['head'])]=row

    all_lessons=[]
    for n,lesson in lessons.items():
        if phase=='unit1' and n>4:
            continue
        words=by_lesson[n]
        review=not words
        if review:
            words=[by_head[normalized(head)] for head in source['revision_words'][str(n)]]
            assert all(word['lesson_no']<n for word in words),n
        _,page,phrase,phrase_zh,sentence,sentence_zh=examples[n]
        assert pages[page]['lesson_no']==n and all(match_source(en,pages[page]['text']) for en in (phrase,sentence)),(n,page,phrase,sentence)
        text_ev=f'book-text-page-{page:02}'
        cards={mode:[] for mode in MODES}
        def card(mode,face,answer,evidence,voice=None):
            cards[mode].append(dict(face=face,answer=answer,evidence=evidence,voice=voice))
        for i,row in enumerate(words):
            head,gloss,ev=row['head'],row['zh'],row['evidence']
            if normalized(head) in ('hello','a') and len(row['forms'])>1:
                accepted=row['forms']
            elif head=='Mr':
                accepted=row['forms']
            else:
                # Meaning-only prompts don't accept plurals when their textbook head is singular.
                accepted=[head]
            card('spell',dict(prompt='看中文，写出本课的英文词。',clue=gloss),dict(accepted=accepted),ev)
            distractors=[w['zh'] for w in (words[i+1:]+words[:i]) if w['zh']!=gloss]
            card('listen',dict(prompt='听英文，选出相应的中文意思。',options=ordered_options(gloss,distractors)),
                 dict(choice='o0',expected=f'{head} · {gloss}'),ev,head)
        phrase_alts=[x[2] for other,x in examples.items() if other!=n and lessons[other]['unit_no']==lesson['unit_no']]
        if len(phrase_alts)<2:
            phrase_alts.append(' '.join(reversed(phrase.split())))
        card('phrase',dict(prompt='看中文，选出对应词组。',clue=phrase_zh,options=ordered_options(phrase,phrase_alts)),
             dict(choice='o0',expected=phrase),text_ev)
        chunks=sentence.split()
        foil=next(row['head'] for row in words if normalized(row['head']) not in {normalized(x.strip('!.,?')) for x in chunks})
        card('sentence',dict(prompt='按顺序接上词块，组成一句话。',clue=sentence_zh,slots=len(chunks),
                             options=[dict(id=f't{i}', label=part) for i,part in enumerate(chunks+[foil])]),
             dict(sequence=chunks,expected=sentence),text_ev)
        card('speak',dict(prompt='听范读，再跟读并回听一次。',text=sentence),{},text_ev,sentence)
        all_lessons.append(dict(no=n,unit=lesson['unit_no'],review=review,words=words,cards=cards))
    return all_lessons


def voice_plan(conn, lessons):
    existing={}
    for row in conn.execute("""SELECT cr.asset_id, cr.metadata_json FROM deci_content_recording cr
        WHERE cr.locale='en-US' AND cr.pace='natural' AND cr.id LIKE ?""",(f'{EDITION}/%',)):
        metadata=json.loads(row['metadata_json'])
        if metadata.get('text'):
            existing[normalized(metadata['text'])]=row['asset_id']
    plan={}
    for lesson in lessons:
        for category,row in ((mode,row) for mode,group in lesson['cards'].items() for row in group if row['voice']):
            text=row['voice']
            if normalized(text) in existing:
                row['asset']=existing[normalized(text)]
                continue
            aid='practice-voice-'+sha256(normalized(text).encode()).hexdigest()[:18]
            row['asset']=key(aid)
            slug=re.sub('[^a-z0-9]+','-',normalized(text)).strip('-')[:72]
            plan.setdefault(aid,dict(id=aid,text=text.replace('’',"'"),slug=slug,unit=lesson['unit'],lesson=lesson['no'],category=category))
    return plan


def publish(plan, index_path, config):
    book=json.loads(index_path.read_text(encoding='utf-8')) if index_path.exists() else {}
    if not plan.keys()-book.keys():
        return book
    oss=CourseOSS(config)
    pending={k:v for k,v in plan.items() if k not in book}
    with tempfile.TemporaryDirectory(prefix='deci-course-voice-') as temp:
        name=Path(temp)/'plan.json'  # Text-only input. WAV bytes stream in memory and are never staged on disk.
        name.write_text(json.dumps(list(pending.values()),ensure_ascii=True),encoding='utf-8')
        argv=['powershell.exe','-NoProfile','-File',str(Path(__file__).with_name('course_voice.ps1')),'-Plan',str(name)]
        output=subprocess.run(argv,stdout=subprocess.PIPE,check=True,timeout=180,encoding='ascii')
        for line in output.stdout.splitlines():
            message=json.loads(line)
            item=pending.pop(message['id'])
            audio=b64decode(message['audio'],validate=True)
            if not audio.startswith(b'RIFF'):
                assert len(audio)%2==0
                memory=io.BytesIO()
                with wave.open(memory,'wb') as f:
                    f.setparams((1,2,16000,0,'NONE','not compressed'))
                    f.writeframes(audio)
                audio=memory.getvalue()
            with wave.open(io.BytesIO(audio)) as f:
                assert f.getframerate()==16000 and f.getnframes()>2000
            checksum=sha256(audio).hexdigest()
            folder='sentences' if item['category']=='speak' else 'words'
            path=(f"deci/course-materials/v1/{EDITION}/unit-{item['unit']:02}/lesson-{item['lesson']:02}/"
                  f"audio/{folder}/en-US/demo-{item['slug']}-{checksum[:12]}.wav")
            oss.put_verified(path,audio,'audio/wav')
            book[item['id']]=dict(oss_key=path,sha256=checksum,byte_length=len(audio),mime='audio/wav',text=item['text'])
            if len(pending)%15==0:
                atomic_json(index_path,book)
                print('new demo recordings still to verify:',len(pending),flush=True)
        assert not pending
    atomic_json(index_path,book)
    return book


def atomic_json(path, payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    temp.replace(path)


def write_activity(conn, table, row):
    prior=conn.execute(f'SELECT * FROM deci_{table} WHERE id=?',(row['id'],)).fetchone()
    if prior is None:
        add(conn,table,**row)
    elif any(prior[col]!=value for col,value in row.items()):
        raise ValueError(f'Will not overwrite existing training content: {row["id"]}')


def seed(conn, lessons, index):
    conn.executescript(SCHEMA.read_text(encoding='utf-8'))
    conn.execute('BEGIN IMMEDIATE')
    counts=Counter()
    for lesson in lessons:
        n=lesson['no']
        lid=key(f"u{lesson['unit']:02}-l{n:02}")
        assert conn.execute('SELECT 1 FROM deci_course_lesson WHERE id=?',(lid,)).fetchone()
        for mode,group in lesson['cards'].items():
            for i,card in enumerate(group,1):
                voice=card.get('asset')
                if voice and voice.rsplit('/',1)[-1] in index:
                    data=index[voice.rsplit('/',1)[-1]]
                    write_activity(conn,'content_asset',dict(id=voice,edition_id=EDITION,kind='audio',
                        metadata_json=encoded(dict(origin='synthetic',purpose='local_training_demo',text=data['text'])),
                        **{k:data[k] for k in ('oss_key','sha256','byte_length','mime')}))
                if voice and not conn.execute('SELECT 1 FROM deci_content_asset WHERE id=?',(voice,)).fetchone():
                    raise ValueError(f'Unverified audio for training lesson {n}')
                write_activity(conn,'course_activity',dict(id=key(f'practice-v1-l{n:02}-{mode}-{i:02}'),lesson_id=lid,
                   evidence_id=key(card['evidence']),mode=mode,ordinal=i,face_json=encoded(card['face']),
                   answer_json=encoded(card['answer']),asset_id=voice,state='local_preview'))
                counts[mode]+=1
        if n<=4:
            counts['recognize']+=len(lesson['words'])
            continue  # Preserve existing boards and active rounds.
        release=key(f'practice-r01-l{n:02}-local-1')
        conn.execute('INSERT OR IGNORE INTO deci_material_release VALUES (?,?,?,?,?)',(release,lid,'local_preview','R01',int(time.time())))
        forms={}
        for i,word in enumerate(lesson['words'],1):
            ev=key(word['evidence'])
            sid=conn.execute("""SELECT t.id FROM deci_lesson_target t JOIN deci_learning_target w ON w.id=t.target_id
                             WHERE w.evidence_id=? AND t.role='core'""",(ev,)).fetchone()[0]
            if lesson['review']:
                original=conn.execute('SELECT target_id,sense_id FROM deci_lesson_target WHERE id=?',(sid,)).fetchone()
                sid=key(f'practice-review-l{n:02}-w{i:02}')
                write_activity(conn,'lesson_target',dict(id=sid,lesson_id=lid,target_id=original['target_id'],
                               sense_id=original['sense_id'],order_no=i,role='review'))
            form=ready_item(word['head'],word['zh'])
            validate_form(form)
            iid=key(f'practice-r01-l{n:02}-w{i:02}')
            forms[iid]=form
            write_activity(conn,'game_item',dict(id=iid,lesson_target_id=sid,expression_id=None,game_code='R01',
                           variant='grade3a-full-curriculum',training_category='recognize',difficulty='normal',
                           face_json=encoded(form['face']),metadata_json=encoded(dict(original='textbook_glossary',review=lesson['review']))))
            conn.execute('INSERT OR IGNORE INTO deci_game_item_solution VALUES(?,?,?,?)',
                           (iid,'deci-1-rules',encoded(form['answer']),form['feedback']))
            conn.execute('INSERT OR IGNORE INTO deci_material_release_item VALUES(?,?)',(release,iid))
        if len(board_pool(forms))!=len(forms):
            raise ValueError(f'Ambiguous recognition board for Lesson {n}')
        counts['recognize']+=len(forms)
    if conn.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('Course practice contains a broken source or media reference')
    conn.commit()
    return counts


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--phase',required=True,choices=('unit1','all'))
    cli.add_argument('--db-file',type=Path,required=True)
    cli.add_argument('--capture',type=Path,required=True)
    cli.add_argument('--examples',type=Path,required=True)
    cli.add_argument('--voice-index',type=Path,required=True)
    cli.add_argument('--oss-config',type=Path,required=True)
    args=cli.parse_args()
    path=lab_file(args.db_file)
    if not path.is_file():
        raise ValueError('Expected the populated local course lab')
    lessons=draft(args.capture,args.examples,args.phase)
    with conn_for(path) as conn:
        plan=voice_plan(conn,lessons)
        manifest=publish(plan,args.voice_index,args.oss_config)
        counts=seed(conn,lessons,manifest)
    print('Local preview lessons:',len(lessons),'counts:',dict(counts),'additional OSS recordings:',len(manifest))


if __name__=='__main__':
    main()
