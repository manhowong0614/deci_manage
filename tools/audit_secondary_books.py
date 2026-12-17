"""Verify secondary textbook source, media and real mission readiness in MySQL."""

import argparse
from collections import Counter,defaultdict
from hashlib import sha256
import io
import json
from pathlib import Path
import wave

from capture_secondary_books import CAPTURE_ROOT,read
from import_primary_batch import engine_for
from release_course_practice import textbook_utterance
from deci.course_content import textbook_content
from deci.course_mission_items import candidates,graded_skills
from deci.course_mysql import mysql_course_database
from deci.course_oss import CourseOSS
from deci.course_route import build_round,catalog
from deci.course_route_books import bookshelf


def verify_asset(row,store):
    data=store.read(row['oss_key'],row['byte_length'])
    assert sha256(data).hexdigest()==row['sha256']
    if row['mime']=='audio/wav':
        with wave.open(io.BytesIO(data)) as wav:
            assert (wav.getnchannels(),wav.getsampwidth(),wav.getframerate())==(1,2,16000)
            assert .2<wav.getnframes()/wav.getframerate()<45
            assert any(wav.readframes(wav.getnframes()))
    else:assert row['mime']=='image/jpeg' and data.startswith(b'\xff\xd8')


def validate_book(conn,policy,file,store):
    book=read(file);edition=policy['id']
    assert (policy['edition'],policy['stage'],policy['grade'],policy['volume'])==(book['publisher'],book['stage'],book['grade'],book['volume'])
    source=conn.execute('SELECT file_sha256 FROM deci_content_source WHERE edition_id=?',(edition,)).fetchone()
    assert source[0]==book['source_sha256']
    db_book=conn.execute('SELECT package_sha256 FROM deci_course_edition WHERE id=?',(edition,)).fetchone()
    assert db_book[0]==sha256(file.read_bytes()).hexdigest()
    p=conn.execute('''SELECT e.file_page,e.printed_label,p.unit_id,p.section,e.locator_json,a.id AS asset
        FROM deci_course_source_page p JOIN deci_content_evidence e ON e.id=p.evidence_id
        LEFT JOIN deci_content_asset a ON a.id=CONCAT(p.edition_id,?) AND a.kind='image'
        WHERE p.edition_id=? ORDER BY e.file_page''',('/book-cover',edition)).fetchall()
    assert len(p)==book['source']['pages'] and p[0]['asset']
    for row,expected in zip(p,book['pages']):
        no=row['file_page'];assert no==expected['file_page'] and row['section']==expected['section']
        assert row['printed_label']==(str(expected['printed_page']) if expected['printed_page'] is not None else None)
        assert row['unit_id']==(f"{edition}/u{expected['unit_no']:02}" if expected['unit_no'] else None)
        assert json.loads(row['locator_json'])['image']==f'book-page-{no:03}'
    assets={row['id']:row for row in conn.execute('''SELECT id,oss_key,sha256,byte_length,mime FROM deci_content_asset
                                                    WHERE edition_id=?''',(edition,))}
    for row in p:assert f'{edition}/book-page-{row["file_page"]:03}' in assets
    forms=conn.execute('''SELECT t.id AS target,f.id,f.surface,r.asset_id,r.metadata_json FROM deci_target_form f
        JOIN deci_learning_target t ON t.id=f.target_id LEFT JOIN deci_content_recording r ON r.form_id=f.id
        AND r.locale='en-US' AND r.pace='natural' WHERE t.edition_id=? ORDER BY f.id''',(edition,)).fetchall()
    assert len({r['target'] for r in forms})==len(book['entries'])
    assert len({r['id'] for r in forms})==len(forms)
    for row in forms:
        assert row['asset_id'] in assets and assets[row['asset_id']]['mime']=='audio/wav'
        assert json.loads(row['metadata_json'])['spoken_text']==textbook_utterance(row['surface']),row['surface']
    text=conn.execute('''SELECT t.kind,t.text_en,t.asset_id,e.locator_json FROM deci_course_practice_text t
        JOIN deci_content_evidence e ON e.id=t.evidence_id WHERE t.edition_id=?''',(edition,)).fetchall()
    unit_sentences=defaultdict(set)
    for row in text:
        assert row['asset_id'] in assets and assets[row['asset_id']]['mime']=='audio/wav'
        locator=json.loads(row['locator_json'])
        if row['kind']=='sentence':unit_sentences[locator['unit_no']].add(row['text_en'])
    assert set(unit_sentences).issubset({unit['no'] for unit in book['units']})
    lessons=catalog(conn,edition);games=Counter();per_unit=set();missing_sentence=[]
    for lesson in lessons:
        build_round(conn,lesson,policy=policy)
        pool=candidates(conn,policy,lesson,salt=lesson['id'])
        assert len(graded_skills(pool))>=2,(edition,lesson['id'],pool.keys())
        assert 'match' in pool and any(mode in pool for mode in ('mine','detective','word-vault','word-rebuild'))
        assert any(mode in pool for mode in ('courier','fireworks','sound-scout','sound-spell','listen-order'))
        if lesson['unit_no'] not in per_unit:
            per_unit.add(lesson['unit_no'])
            content=textbook_content(conn,policy,lesson['unit_no'])
            assert content['pages'] and all(row['image_url'] for row in content['pages'])
        if 'camera' not in pool:missing_sentence.append(lesson['id'])
        games.update(pool.keys())
    samples=[assets[edition+'/book-cover'],assets[edition+f'/book-page-{book["units"][0]["file_page"]:03}'],
             assets[forms[0]['asset_id']]]
    if unit_sentences:
        samples.append(assets[next(row['asset_id'] for row in text if row['kind']=='sentence')])
    for asset in samples:verify_asset(asset,store)
    return dict(edition=edition,title=book['title'],units=len(book['units']),pages=len(p),words=len(book['entries']),
                word_audio=len(forms),phrase=sum(row['kind']=='phrase' for row in text),sentence=sum(row['kind']=='sentence' for row in text),
                checkpoints=len(lessons),lessons_without_camera=missing_sentence,mission_modes=dict(games),ipa=conn.execute('''SELECT count(*) FROM deci_form_phonetic p
                    JOIN deci_target_form f ON f.id=p.form_id JOIN deci_learning_target t ON t.id=f.target_id WHERE t.edition_id=?''',(edition,)).fetchone()[0])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=CAPTURE_ROOT)
    parser.add_argument('--mysql-config',type=Path,required=True)
    parser.add_argument('--oss-config',type=Path,required=True)
    args=parser.parse_args();engine=engine_for(args.mysql_config);store=CourseOSS(args.oss_config)
    results=[]
    try:
        with mysql_course_database(engine) as conn:
            policies={row['id']:row for row in bookshelf(conn)}
            for file in sorted(args.root.glob('*/capture-checked.json')):
                edition=read(file)['edition'];row=validate_book(conn,policies[edition],file,store)
                results.append(row);print(edition,row['checkpoints'],row['word_audio'],row['sentence'],flush=True)
    finally:engine.dispose()
    assert results
    totals={k:sum(row[k] for row in results) for k in ('units','pages','words','word_audio','phrase','sentence','checkpoints','ipa')}
    (args.root/'final-audit.json').write_text(json.dumps(dict(totals=totals,books=results),ensure_ascii=False,indent=2),encoding='utf-8')
    report=['# 高中人教版及北师大版七年级教材导入结果','',
            '教材和训练引用已写入远程 MySQL。封面、原页预览和 WAV 音频保存在私有 OSS。','',
            '| 册次 | 词条 | 词形发音 | 短语练习 | 句子练习 | 页数 | 关卡 |','|---|---:|---:|---:|---:|---:|---:|']
    for row in results:
        report.append('| '+row['title']+' | '+' | '.join(str(row[k]) for k in ('words','word_audio','phrase','sentence','pages','checkpoints'))+' |')
    report.extend(['','已逐关用当前任务生成器核验认词、拼写与听力。原句按审核结果收录，题量不足的关卡暂停句子排序。',
                   '', '七年级下册为扫描件。词条经 OCR 及原页校对，未从 OCR 音标生成 IPA。合成音频验证了文件、播放引用和代表样本。'])
    (args.root/'import-report.md').write_text('\n'.join(report)+'\n',encoding='utf-8')
    print(json.dumps(totals,ensure_ascii=False))
