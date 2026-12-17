"""Prepare offline, per-sense listening drafts. Never modify a release or approve a word."""
import argparse
from base64 import b64decode, b64encode
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
import re
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from deci.course_approval import HELD_CLIPS, digest
from deci.course_mysql import mysql_course_database
from deci.course_oss import CourseOSS
from tools.import_primary_batch import engine_for
from tools.intake_textbooks import missing_object
from tools.review_textbooks import EXTENSION, EXTENSION_PAIRS, SOURCE_HOLDS


def prescriptions():
    recipes = {}
    for line in (ROOT/'tools/course_sense_readings.tsv').read_text(encoding='utf-8').splitlines():
        en, labels, ipa, *sapi = line.split('\t')
        if len(sapi)>1 or not ipa.strip():
            raise ValueError('Check pronunciation plan')
        for label in labels.split(','):
            if (en,label) in recipes:
                raise ValueError('Duplicate reading')
            recipes[en,label] = (en,ipa,sapi[0] if sapi else '')
    return recipes


RETAKE = ('错读重录：','尾音复核：')
DRAFT = ('逐义核音：', *RETAKE)
ORIGINAL = ('原页文本已复核，待听审。', *RETAKE)


# These heteronyms have more than one reading in the same part of speech.
# Keep this list deliberately narrow. A new meaning needs its own source check.
_MEANINGS = {
    'sow': {'v':r'播（种）|播种|种'},
    'bow': {'n':r'琴弓|弓|蝴蝶结', 'v':r'鞠躬|点头|低[（(]头[）)]'},
    'tear': {'n':r'眼泪|泪水|泪珠', 'v':r'撕裂|撕碎'},
    'wind': {'n':r'风', 'v':r'蜿蜒|迂回|上发条|缠绕'},
    'buffet': {'n':r'自助餐', 'v':r'连续猛击|打来打去'},
    'close': {'adj':r'接近的|靠近的', 'v':r'关|合上|关闭|关上|闭合'},
    'patent': {'n':r'专利|专利证书', 'adj':r'有专利的|受专利保护的'},
    'upload': {'n':r'上载（上传）的信息', 'v':r'（使）上载|上载|上传'},
}


def readings(word, sense):
    """Each printed grammatical role needs a separate check, including n.&v."""
    meaning = sense['zh']
    if word == 'associate':
        if (sense['pos'], meaning) in {('vt.', '与某人交往'), ('v.', '与……有关')}:
            return ['v']
        raise ValueError('Confirm verb and specific sense of associate')
    if word in ('graduate from','wind up'):
        if not sense['pos'] and (word,meaning) in {
                ('graduate from','从……毕业'), ('wind up','给（机械）上发条'), ('wind up','使（活动、会议等）结束')}:
            return ['v']
        raise ValueError('Check phrasal verb and sense before re-recording')
    if not sense['pos']:
        if (word, meaning) in {('baa','咩咩叫'),('use','使用'),('use','用,使用'),('use','用')}:
            return ['v']
        if (word,meaning) in {('er','哦,嗯'),('shh','嘘')}:
            return ['interj']
    if word in ('use','baa','er','shh'):
        raise ValueError('Check specific source and sense before re-recording')
    if word=='excuse':
        if (sense['pos'],meaning) in {('vt.','原谅,宽恕'),('','原谅')}:
            return ['v']
        raise ValueError('Check verb meaning for excuse')
    if word=='content':
        if sense['pos'] != 'n.':
            raise ValueError('Check part of speech for content')
        if meaning in ('满意，满足','满意','满足'):
            return ['satisfaction']
        if meaning in ('内容','目录','[pl.] 目录','（书、讲话、节目等的）主题'):
            return ['topic']
        raise ValueError('Check noun meaning')
    if word=='close' and not sense['pos']:
        if meaning=='接近的,靠近的':
            return ['adj']
        if meaning in ('关闭','关,关闭','关,闭合','合上','关上'):
            return ['v']
        raise ValueError('Check missing part of speech')
    if word=='wind' and not sense['pos'] and meaning=='风':
        return ['n']
    tags = re.sub(r'\s+','',sense['pos']).split('&')
    norm = {'adj.':'adj','n.':'n','vi.':'v','vt.':'v','v.':'v'}
    if any(t not in norm for t in tags):
        raise ValueError(f'Check printed category for {word}')
    roles = sorted({norm[t] for t in tags})
    if word in _MEANINGS:
        for role in roles:
            rule = _MEANINGS[word].get(role)
            if not rule or not all(re.fullmatch(rule,m.strip()) for m in re.split('[，,、；;]',meaning)):
                raise ValueError(f'Check meaning and pronunciation for {word}')
    return roles


def inventory(conn):
    if conn.execute('SELECT DATABASE()').fetchone()[0]!='deci':
        raise ValueError('Expected deci')
    for key,ed,unit,page,fp,payload,book in conn.execute("""SELECT r.id,r.edition_id,r.unit_id,
            r.file_page,r.fingerprint,r.payload_json,b.title FROM deci_course_review_item r
            JOIN deci_course_edition b ON b.id=r.edition_id
            JOIN deci_content_source s ON s.edition_id=b.id AND s.file_sha256=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.source'))
            WHERE r.kind='target' AND r.state='pending' AND r.reason='source_review_required'
              AND b.package_sha256=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.package'))
            ORDER BY r.id"""):
        hold = SOURCE_HOLDS.get(key)
        if not hold or not hold[1].startswith(DRAFT):
            continue
        data = json.loads(payload)
        if hold[0]!=fp or digest(ed,key,'target',unit,page,data)!=fp:
            raise ValueError('Changed review item '+key)
        for number,sense in enumerate(data['senses'],1):
            for role in readings(data['en'],sense):
                yield dict(id=key,edition=ed,title=book,page=page,source=data['source'],en=data['en'],
                           fingerprint=fp,sense=number,meaning=sense,reading=role)


def render(spec):
    with TemporaryDirectory(prefix='deci-readings-') as folder:
        plan = Path(folder)/'plan.json'
        plan.write_text(json.dumps([dict(id=str(i),text=w,ipa=ipa,sapi=seq) for i,(w,ipa,seq)
                                   in enumerate(spec)],ensure_ascii=False),encoding='utf8')
        result = subprocess.run(['powershell.exe','-NoProfile','-File',str(ROOT/'tools/course_voice.ps1'),
                                 '-Plan',str(plan)],check=True,capture_output=True)
    recordings = {}
    for line in result.stdout.splitlines():
        obj = json.loads(line)
        pcm = b64decode(obj['audio'],validate=True)
        if len(pcm)%2 or not 4800<=len(pcm)<=160000 or not any(pcm):
            raise ValueError('Invalid word audio')
        data = BytesIO()
        with wave.open(data,'wb') as wav:
            wav.setparams((1,2,16000,0,'NONE',''))
            wav.writeframes(pcm)
        recordings[spec[int(obj['id'])]] = data.getvalue()
    if len(recordings)!=len(spec) or len(set(recordings.values()))!=len(spec):
        raise ValueError('Missing or indistinguishable reading. Check synthesis and stress.')
    return recordings


def key_for(checksum):
    return 'deci/teaching-review/sense-audio/v1/'+checksum+'.wav'


def store_private(store, data, apply):
    sha = sha256(data).hexdigest()
    params = dict(bucket=store.bucket,key=key_for(sha))
    oss,client = store.oss,store.client
    try:
        acl = client.get_object_acl(oss.GetObjectAclRequest(**params)).acl
    except Exception as exc:
        if not apply or not missing_object(exc):
            raise
        client.put_object(oss.PutObjectRequest(**params,body=data,content_length=len(data),
                          content_type='audio/wav',cache_control='no-store',
                          object_acl='private',forbid_overwrite=True))
        acl = client.get_object_acl(oss.GetObjectAclRequest(**params)).acl
    if acl!='private' or store.read(params['key'],len(data))!=data:
        raise ValueError('Voice draft must be private and byte-identical')


def materialize(rows, recipes, audio):
    result = []
    for row in rows:
        spec = recipes[row['en'],row['reading']]
        data = audio[spec]
        sha = sha256(data).hexdigest()
        if sha in HELD_CLIPS:
            raise ValueError('A held recording cannot be reused as a new draft')
        meta = json.dumps(dict(voice='Microsoft Zira Desktop',locale='en-US',sapi=spec[2],
                               state='pending',meaning=row['meaning'],en=row['en']),ensure_ascii=False,sort_keys=True)
        result.append((row['id'],row['fingerprint'],row['sense'],row['reading'],spec[1],
                       sha,len(data),key_for(sha),meta))
    return result


def original_recordings(conn):
    """Recheck held corrections against the actual audio, never against a new synthesis."""
    held = {k:fp for k,(fp,note) in SOURCE_HOLDS.items() if note.startswith(ORIGINAL)}
    for key,ed,unit,kind,page,fp,payload,title,sha,size,path,meta,package in conn.execute("""
            SELECT r.id,r.edition_id,r.unit_id,r.kind,r.file_page,r.fingerprint,r.payload_json,
                   b.title,a.sha256,a.byte_length,a.oss_key,a.metadata_json,b.package_sha256
            FROM deci_course_review_item r JOIN deci_course_edition b ON b.id=r.edition_id
            JOIN deci_content_source s ON s.edition_id=b.id
                AND s.file_sha256=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.source'))
            JOIN deci_content_asset a ON a.edition_id=b.id AND a.kind='audio' AND a.mime='audio/wav'
                AND a.id=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.asset'))
            WHERE r.state='pending' AND r.reason='source_review_required' ORDER BY r.id"""):
        if key not in held:
            continue
        data = json.loads(payload)
        if (held.pop(key)!=fp or fp!=digest(ed,key,kind,unit,page,data)
                or package!=data['package'] or json.loads(meta).get('spoken_text')!=data['en']):
            raise ValueError('Check held text and recording '+key)
        if SOURCE_HOLDS[key][1].startswith(RETAKE) and HELD_CLIPS.get(sha)!=data['en']:
            raise ValueError('Original retake audio changed '+key)
        for number,sense in enumerate(data.get('senses') or [dict(zh=data['zh'],pos='')],1):
            yield dict(id=key,edition=ed,title=title,page=page,source=data['source'],en=data['en'],
                       fingerprint=fp,sense=number,meaning=sense,reading='original',ipa='',
                       kind=kind,sha256=sha,oss_key=path,byte_length=size)
    if held:
        raise ValueError('Missing held recording or changed release status')


def checked_original(store,row):
    data = store.read(row['oss_key'],row['byte_length'])
    if len(data)!=row['byte_length'] or sha256(data).hexdigest()!=row['sha256']:
        raise ValueError('Original audio bytes changed')
    with wave.open(BytesIO(data),'rb') as clip:
        frames = clip.getnframes()
        pcm = clip.readframes(frames)
        if (clip.getnchannels()!=1 or clip.getsampwidth()!=2 or clip.getframerate()!=16000
                or frames<2400 or len(pcm)!=2*frames or not any(pcm)):
            raise ValueError('Check missing, truncated or silent audio')
    return data


def extension_recordings(conn):
    """Each occurrence has a separate file and evidence even when audio bytes match."""
    if conn.execute('SELECT DATABASE()').fetchone()[0]!='deci':
        raise ValueError('Expected deci')
    source = sha256(EXTENSION).hexdigest()
    for key,ed,unit,page,kind,fp,payload,book,anchor,sha,path,size in conn.execute("""
        SELECT r.id,r.edition_id,r.unit_id,r.file_page,r.kind,r.fingerprint,r.payload_json,b.title,
               JSON_UNQUOTE(JSON_EXTRACT(e.locator_json,'$.anchor')),a.sha256,a.oss_key,a.byte_length
        FROM deci_course_review_item r JOIN deci_course_edition b ON b.id=r.edition_id
        LEFT JOIN deci_content_evidence e ON e.id=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.evidence'))
        LEFT JOIN deci_content_asset a ON a.id=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.asset'))
            AND a.edition_id=b.id AND a.kind='audio'
        WHERE INSTR(r.id,'/extension-')>0 AND r.state IN ('approved','pending')
          AND r.reason NOT IN ('source_withdrawn','extension_mismatch')
        ORDER BY r.edition_id,r.id"""):
        data = json.loads(payload)
        if (not sha or sha in HELD_CLIPS or not path or not size or not data.get('extension')
                or kind not in ('phrase','sentence') or data['source']!=source
                or (anchor,data['en'],data['zh']) not in EXTENSION_PAIRS
                or fp!=digest(ed,key,kind,unit,page,data)):
            raise ValueError('Mismatched extension '+key)
        yield dict(id=key,edition=ed,title=book,source=source,anchor=anchor,kind=kind,
                   en=data['en'],zh=data['zh'],fingerprint=fp,reading='extension',
                   sha256=sha,oss_key=path,byte_length=size)


def context_recordings(conn):
    """Pair expanded forms and sentences with held originals. Neither is a release."""
    for key,ed,unit,kind,page,fp,body,book,package,sha,path,size,n,ipa,sig,oss,length,meta in conn.execute("""
            SELECT r.id,r.edition_id,r.unit_id,r.kind,r.file_page,r.fingerprint,r.payload_json,
                   b.title,b.package_sha256,a.sha256,a.oss_key,a.byte_length,
                   d.sense_no,d.ipa,d.sha256,d.oss_key,d.byte_length,d.metadata_json
            FROM deci_course_sense_voice_draft d
            JOIN deci_course_review_item r ON r.id=d.item_id AND r.fingerprint=d.fingerprint
            JOIN deci_course_edition b ON b.id=r.edition_id
            JOIN deci_content_source s ON s.edition_id=b.id
                AND s.file_sha256=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.source'))
            JOIN deci_content_asset a ON a.edition_id=b.id AND a.kind='audio'
                AND a.id=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.asset'))
            WHERE d.reading='context_demo' AND r.state='pending' AND r.reason='source_review_required'
            ORDER BY r.id,d.sense_no"""):
        data, plan = json.loads(body), json.loads(meta)
        senses = data.get('senses') or [dict(pos='',zh=t) for t in data['zh'].split('；')]
        if (fp!=digest(ed,key,kind,unit,page,data) or package!=data['package']
                or SOURCE_HOLDS.get(key,(None,))[0]!=fp or HELD_CLIPS.get(sha)!=data['en']
                or sig in HELD_CLIPS or oss!=key_for(sig) or not 1<=n<=len(senses)
                or plan.get('schema')!='deci.voice-context.v1' or plan.get('state')!='pending'
                or plan.get('original_sha256')!=sha or plan.get('meaning')!=senses[n-1]
                or not plan.get('spoken_text') or plan.get('source')!=data['source']
                or plan.get('en')!=data['en'] or plan.get('page')!=page or plan.get('kind')!=kind):
            raise ValueError('Context sample or source changed '+key)
        info = dict(id=key,edition=ed,title=book,source=data['source'],page=page,
                    fingerprint=fp,en=data['en'],sense=n,meaning=senses[n-1],kind=kind)
        yield dict(info,reading='original',sha256=sha,oss_key=path,byte_length=size,ipa='',
                   comparison_only=True,focus='隔离原音')
        yield dict(info,reading='context_demo',sha256=sig,oss_key=oss,byte_length=length,ipa=ipa,
                   comparison_only=False,focus='语境重录候选',spoken=plan['spoken_text'],hint=plan['focus'])


def write_listening(output,rows,clips):
    body = json.dumps(dict(rows=rows,audio=clips),ensure_ascii=False).replace('<',r'\u003c')
    html = (ROOT/'tools/sense_listening.html').read_text(encoding='utf8').replace('/*DATA*/null',body)
    prepared = output.with_suffix(output.suffix+'.tmp')
    prepared.write_text(html,encoding='utf8')
    prepared.replace(output)


def prepare_extensions(engine,config,output):
    from tools.extension_review import review_rows
    with mysql_course_database(engine) as conn:
        rows = list(review_rows(conn, extension_recordings(conn)))
    if not rows:
        raise ValueError('No extensions')
    store = CourseOSS(config)
    clips = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        # Read every OSS key before deduplicating. Equal hashes in metadata are insufficient.
        for row,raw in zip(rows,pool.map(lambda row:checked_original(store,row),rows)):
            if row['sha256'] not in clips:
                clips[row['sha256']] = b64encode(raw).decode()
    with mysql_course_database(engine) as conn:
        if list(review_rows(conn, extension_recordings(conn)))!=rows:
            raise ValueError('Extension inventory changed')
    write_listening(output,rows,clips)
    print(dict(extension_items=len(rows),clips=len(clips),books=len({r['edition'] for r in rows})))


def listening_hint(row):
    """Mark comparison-only recordings, including previously cached decisions."""
    note = SOURCE_HOLDS[row['id']][1]
    original = row['reading']=='original'
    locked = row['sha256'] in HELD_CLIPS
    if locked != (original and note.startswith(RETAKE)):
        raise ValueError('Unexpected held recording in listening material')
    if note.startswith(RETAKE):
        if original:
            return '原音错读' if note.startswith('错读重录：') else '原音尾音待核'
        return '重录候选'
    return ''


def run(engine,config,apply,verify,output):
    recipes = prescriptions()
    with mysql_course_database(engine) as conn:
        rows = list(inventory(conn))
    if not rows:
        raise ValueError('No held items')
    expected = {k for k,(_,note) in SOURCE_HOLDS.items() if note.startswith(DRAFT)}
    if {r['id'] for r in rows} != expected:
        raise ValueError('Missing or stale held word in listening inventory')
    spec = sorted({recipes[r['en'],r['reading']] for r in rows})
    audio = render(spec)
    proposed = materialize(rows,recipes,audio)
    if verify or apply:
        store = CourseOSS(config)
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(lambda d:store_private(store,d,apply),audio.values()))
        with mysql_course_database(engine,write=apply) as conn:
            if list(inventory(conn))!=rows:
                raise ValueError('Source changed')
            def current():
                return {tuple(row[:4]):tuple(row) for row in
                        conn.execute("""SELECT item_id,fingerprint,sense_no,reading,ipa,sha256,byte_length,
                        oss_key,metadata_json FROM deci_course_sense_voice_draft""")}
            saved = current()
            add = [r for r in proposed if r[:4] not in saved]
            if apply and add:
                conn.insert_many("""INSERT INTO deci_course_sense_voice_draft
                    (item_id,fingerprint,sense_no,reading,ipa,sha256,byte_length,oss_key,metadata_json)
                    VALUES (?,?,?,?,?,?,?,?,?)""",add)
            after = current()
            if any(after.get(r[:4])!=r for r in proposed):
                raise ValueError('Draft is missing or differs, do not overwrite')
    originals = []
    comparisons = []
    existing = {}
    if verify or apply:
        with mysql_course_database(engine) as conn:
            originals = list(original_recordings(conn))
            comparisons = list(context_recordings(conn))
        for row in originals+comparisons:
            if row['oss_key'] not in existing:
                existing[row['oss_key']] = checked_original(store,row)
                if row['reading']=='context_demo':
                    store_private(store,existing[row['oss_key']],False)
            if sha256(existing[row['oss_key']]).hexdigest()!=row['sha256']:
                raise ValueError('Original recording changed')
    if output:
        readings_out = [dict(row,ipa=d[4],sha256=d[5],oss_key=d[7]) for row,d in zip(rows,proposed)]
        readings_out.extend(originals)
        for row in readings_out:
            row['focus'] = listening_hint(row)
            row['comparison_only'] = row['sha256'] in HELD_CLIPS
        readings_out.extend(comparisons)
        clips = {sha256(d).hexdigest():b64encode(d).decode() for d in [*audio.values(),*existing.values()]}
        write_listening(output,readings_out,clips)
    print(dict(words=len({r['id']for r in rows}), senses=len({(r['id'],r['sense'])for r in rows}),
               bindings=len(rows), clips=len(audio), original_checks=len(originals),
               context_pairs=len(comparisons)//2, applied=apply, verified=verify or apply))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=ROOT/'instance/deci.ini')
    parser.add_argument('--output',type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--extensions',action='store_true',help='Verify and export independent extension checks')
    mode.add_argument('--apply',action='store_true')
    mode.add_argument('--verify',action='store_true')
    args = parser.parse_args()
    engine = engine_for(args.config)
    try:
        if args.extensions:
            if not args.output:
                parser.error('--extensions requires --output')
            prepare_extensions(engine,args.config,args.output)
        else:
            run(engine,args.config,args.apply,args.verify,args.output)
    finally:
        engine.dispose()
