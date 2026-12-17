"""Publish the first-lesson covers, recordings and original game audio to private OSS."""

import argparse
from array import array
import io
import json
from math import exp, pi, sin
import os
from pathlib import Path
from random import Random
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import application_database_url
from deci.course_oss import CourseOSS, digest

RATE = 22050
COURSE = "deci/course-materials/v1/bjpress-en-grade3a-2024-ed1/unit-01"
GAME = "deci/game-assets/v1/word-match/audio"
SOUNDS = {"music": "happy-forest-loop", "correct": "pair-correct", "incorrect": "pair-try-again", "clear": "round-clear"}


def sound(name):
    bars = ((60,64,67,72),(57,60,64,69),(53,57,60,65),(55,59,62,67))
    melody = (76,79,81,79,72,76,79,76,74,77,81,77,74,71,67,71)
    if name == "music":
        duration = 8
        notes = [(i*.5,.32,n,.19,0) for i,n in enumerate(melody)]
        for b,chord in enumerate(bars):
            notes += [(b*2+i*.5,.34,chord[k],.095,0) for i in range(4) for k in (1,2)]
            notes += [(b*2+i,.4,chord[0]-12,.15,1) for i in range(2)]
    elif name == "correct":
        duration, notes = .38, [(0,.22,79,.38,0),(.09,.27,84,.33,0)]
    elif name == "incorrect":
        duration, notes = .53, [(0,.205,76,.64,0),(.188,.30,69,.66,0)]
    elif name == "clear":
        duration = 1.05
        notes = [(i*.105,.25,n,.34,0) for i,n in enumerate((72,76,79,84))]
        notes += [(.495,.49,n,.20,0) for n in (72,76,79,84)]
    elif name == "clap":
        return applause()
    else:
        raise ValueError(name)
    out = [0.] * round(RATE*duration)
    for start, length, midi, volume, soft in notes:
        start_i, count = round(start*RATE), round(length*RATE)
        frequency = 440 * 2**((midi-69)/12)
        for j in range(min(count,len(out)-start_i)):
            t = j/RATE
            phase = 2*pi*frequency*t
            env = min(t/.014,1) * exp(-t*(9 if soft else 6)) * min((length-t)/.04,1)
            sample = sin(phase) + (0.10 if soft else .27)*sin(phase*2) + (0 if soft else .09)*sin(phase*3)
            out[start_i+j] += sample*env*volume
    return wave_payload(out)


def applause():
    rng = Random(18)
    out = [0.] * round(RATE * .86)
    for start, volume in ((.05,.82),(.077,.24),(.27,.74),(.302,.27),(.50,.85),(.527,.28)):
        fast = slow = 0
        onset = round(start * RATE)
        for i in range(min(round(.18 * RATE), len(out) - onset)):
            t = i / RATE
            noise = rng.uniform(-1,1)
            fast += .72 * (noise-fast)
            slow += .09 * (noise-slow)
            attack = min(1,t/.0015)
            decay = .78*exp(-t/.014)+.22*exp(-t/.048)
            slap = .22*sin(2*pi*340*t)*exp(-t/.013)
            out[onset+i] += volume*attack*(1.4*(fast-slow)*decay+slap)
    return wave_payload(out)


def wave_payload(samples):
    pcm = array('h',(round(max(-.95,min(.95,s)) * 32767) for s in samples))
    if sys.byteorder != 'little':
        pcm.byteswap()
    stream = io.BytesIO()
    with wave.open(stream,'wb') as output:
        output.setparams((1,2,RATE,0,'NONE','not compressed'))
        output.writeframes(pcm.tobytes())
    return stream.getvalue()


def objects(bundle):
    sample=json.loads((bundle/'lesson1-authoring-sample.json').read_text(encoding='utf-8'))
    recordings={r['asset_key']:r for r in sample['recordings']}
    for row in sample['assets']:
        aid=row['key']
        if row['kind']=='image':
            prefix=f"{COURSE}/covers/{'lesson-01' if 'lesson-01' in aid else 'unit'}/cover"
            ext,mime='jpg','image/jpeg'
        else:
            rec=recordings[aid]
            scope='sentences' if 'expression_key' in rec else 'phrases' if rec['form_key'].startswith('ph-') else 'words'
            label=rec.get('expression_key') or rec['form_key'].split(':',1)[1]
            slug=label.lower().replace(' ','-')
            prefix=f"{COURSE}/lesson-01/audio/{scope}/{rec['accent']}/{slug}-{rec['pace']}"
            ext,mime='wav','audio/wav'
        path=(bundle/row['storage_ref']).resolve()
        if not path.is_relative_to(bundle/'assets'):
            raise ValueError('Refusing to read a file outside the bundle')
        data=path.read_bytes()
        if digest(data)!=row['sha256']:
            raise ValueError(f"Source hash mismatch: {aid}")
        yield aid,prefix,ext,mime,data
    for role,stem in SOUNDS.items():
        yield f'fx-{role}',f'{GAME}/{stem}','wav','audio/wav',sound(role)


def publish_clap(config):
    from sqlalchemy import create_engine
    from deci.course_lab import EDITION, encoded
    from deci.course_mysql import mysql_course_database

    engine = create_engine(application_database_url(os.environ['DECI_DATABASE_URL']))
    try:
        if engine.dialect.name != 'mysql':
            raise ValueError('Game audio publication requires MySQL.')
        data = sound('clap')
        checksum = digest(data)
        key = f'{GAME}/xiaode-clap-{checksum[:12]}.wav'
        CourseOSS(config).put_verified(key, data, 'audio/wav')
        with mysql_course_database(engine, write=True) as conn:
            conn.execute('''INSERT INTO deci_content_asset (id,edition_id,kind,mime,sha256,oss_key,byte_length,metadata_json)
                VALUES (?,?,'audio','audio/wav',?,?,?,?)
                ON DUPLICATE KEY UPDATE sha256=VALUES(sha256),oss_key=VALUES(oss_key),
                byte_length=VALUES(byte_length),metadata_json=VALUES(metadata_json)''',
                         (f'{EDITION}/fx-clap', EDITION, checksum, key, len(data),
                          encoded({'role':'clap','origin_kind':'original_game_effect'})))
        print('Verified and indexed', key)
    finally:
        engine.dispose()


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--bundle',type=Path)
    cli.add_argument('--config',required=True,type=Path)
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument('--refresh-incorrect',action='store_true',help='Publish only the updated wrong-match cue')
    mode.add_argument('--publish-clap',action='store_true',help='Publish and register the applause sound in MySQL')
    args=cli.parse_args()
    if args.publish_clap:
        publish_clap(args.config)
        return
    if not args.bundle:
        cli.error('--bundle is required unless publishing only the applause sound')
    store=CourseOSS(args.config)
    bundle=args.bundle.resolve()
    target=bundle/'oss-manifest.json'
    published={}
    if args.refresh_incorrect:
        current=json.loads(target.read_text(encoding='utf-8'))
        if current['visibility']!='private' or 'fx-incorrect' not in current['objects']:
            raise ValueError('Expected the existing private word-match publication')
        data=sound('incorrect')
        h=digest(data)
        name=f"{GAME}/{SOUNDS['incorrect']}-{h[:12]}.wav"
        store.put_verified(name,data,'audio/wav')
        current['objects']['fx-incorrect']=dict(oss_key=name,sha256=h,byte_length=len(data),mime='audio/wav')
        staged=target.with_suffix('.json.tmp')
        staged.write_text(json.dumps(current,indent=2)+'\n',encoding='utf-8')
        staged.replace(target)
        print('Verified and indexed',name)
        return
    if target.exists() and not (bundle/'assets'/'rec-01.wav').exists():
        for aid,row in json.loads(target.read_text(encoding='utf-8'))['objects'].items():
            if digest(store.read(row['oss_key'],row['byte_length']))!=row['sha256']:
                raise ValueError(f'OSS verification failed: {aid}')
            published[aid]=row
    else:
        for aid,prefix,ext,mime,data in objects(bundle):
            h=digest(data)
            name=f'{prefix}-{h[:12]}.{ext}'
            store.put_verified(name,data,mime)
            published[aid]=dict(oss_key=name,sha256=h,byte_length=len(data),mime=mime)
            print('verified',name,flush=True)
        target.write_text(json.dumps(dict(visibility='private',objects=published),indent=2)+'\n',encoding='utf-8')
    print('Verified objects:',len(published))


if __name__=='__main__':
    main()
