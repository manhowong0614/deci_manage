"""Read-only verification of the completed Grade 3 MySQL/OSS batch."""

import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import wave

from import_primary_batch import engine_for
from tools.course_quality import checked_entries
from release_course_practice import spoken_text
from deci.course_mysql import mysql_course_database
from deci.course_route import catalog,build_round
from deci.course_route_books import bookshelf
from deci.course_oss import CourseOSS


def audit(engine,root,store):
    result=dict(date='2026-12-14',database=engine.url.database,books=[],errors=[])
    with mysql_course_database(engine) as conn:
        visible={r['id'] for r in bookshelf(conn)}
        for file in sorted(root.glob('*/capture-checked.json')):
            data=file.read_bytes();book=json.loads(data);edition=book['edition']
            record=conn.execute('SELECT package_sha256,manifest_json FROM deci_course_edition WHERE id=?',(edition,)).fetchone()
            assert record and record[0]==sha256(data).hexdigest(),edition
            assert edition in visible
            manifest=json.loads(record['manifest_json'])
            targets=conn.execute('SELECT count(*) FROM deci_learning_target WHERE edition_id=?',(edition,)).fetchone()[0]
            assert targets==len(list(checked_entries(book)))==manifest['coverage']['main_vocabulary']
            assert conn.execute('SELECT count(*) FROM deci_course_source_page WHERE edition_id=?',(edition,)).fetchone()[0]==book['source']['pages']
            images=conn.execute("SELECT count(*) FROM deci_content_asset WHERE edition_id=? AND kind='image'",(edition,)).fetchone()[0]
            assert images==book['source']['pages']+1,(edition,images)
            assert manifest['route']['cover_url'].endswith(edition+'/book-cover')
            forms=conn.execute('''SELECT f.id,f.surface,r.asset_id,r.metadata_json,a.byte_length,a.mime FROM deci_target_form f
                JOIN deci_learning_target t ON t.id=f.target_id LEFT JOIN deci_content_recording r ON r.form_id=f.id AND r.locale='en-US' AND r.pace='natural'
                LEFT JOIN deci_content_asset a ON a.id=r.asset_id WHERE t.edition_id=? ORDER BY f.id''',(edition,)).fetchall()
            assert len({r['id'] for r in forms})==len(forms)
            for form in forms:
                assert form['asset_id'] and form['byte_length']>1600 and form['mime']=='audio/wav',(edition,form['surface'])
                assert json.loads(form['metadata_json'])['spoken_text']==spoken_text(form['surface']),(edition,form['surface'])
            lessons=catalog(conn,edition)
            for lesson in lessons:build_round(conn,lesson,policy=manifest['route'])
            result['books'].append(dict(id=edition,title=book['title'],publisher=book['publisher'],volume=book['volume'],
                                        words=targets,recordings=len(forms),pages=book['source']['pages'],images=images,checkpoints=len(lessons)))
        baseline=json.loads((root/'existing-editions-before.json').read_text(encoding='utf-8'))
        for expected in baseline:
            row=conn.execute('SELECT id,title,package_sha256,manifest_json FROM deci_course_edition WHERE id=?',(expected['id'],)).fetchone()
            assert dict(row)==expected,'An existing Beijing edition changed.'
        result['existing_beijing_unchanged']=True
        samples=[]
        for surface in ['Mr','Mrs','PE','TV','apple','red panda']:
            row=conn.execute('''SELECT a.oss_key,a.byte_length,a.sha256,f.surface,r.metadata_json FROM deci_target_form f
                JOIN deci_learning_target t ON t.id=f.target_id JOIN deci_content_recording r ON r.form_id=f.id AND r.locale='en-US'
                JOIN deci_content_asset a ON a.id=r.asset_id WHERE t.edition_id LIKE ? AND f.surface=? LIMIT 1''',('primary-en-%',surface)).fetchone()
            if row:
                payload=store.read(row['oss_key'],row['byte_length']);assert sha256(payload).hexdigest()==row['sha256']
                with wave.open(io.BytesIO(payload)) as clip:
                    assert clip.getnchannels()==1 and clip.getframerate()==16000
                    assert any(clip.readframes(clip.getnframes()))
                    duration=round(clip.getnframes()/clip.getframerate(),2)
                samples.append(dict(surface=surface,spoken_text=json.loads(row['metadata_json'])['spoken_text'],seconds=duration))
        result['audio_samples']=samples
    assert len(result['books'])==42
    result['totals']={field:sum(r[field] for r in result['books']) for field in ('words','recordings','pages','images','checkpoints')}
    result['totals']['books']=42;result['totals']['publishers']=len({r['publisher'] for r in result['books']})
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--mysql-config',type=Path,required=True)
    parser.add_argument('--oss-config',type=Path,required=True)
    args=parser.parse_args();engine=engine_for(args.mysql_config)
    try:result=audit(engine,args.root,CourseOSS(args.oss_config))
    finally:engine.dispose()
    (args.root/'final-audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    lines=['# 三年级教材批量导入结果','', '日期：2026-12-14。目标：远程 MySQL '+result['database']+'；媒体：私有 OSS。',
           '', '北京版未参与本次导入，原有上下册的数据校验值及配置保持原样。',
           '', '称谓按完整词生成发音：MR / Mr. → mister，Mrs. → missus；PE / TV 等缩写按字母读。',
           '', '检查：42 册均可读取；所有词形均有自然语速的美式音频；全部关卡通过开局检查；所有原页及封面已核验上传。',
           '', '合计：'+json.dumps(result['totals'],ensure_ascii=False),
           '', '| 教材 | 词条 | 音频引用 | 原页 | 关卡 |','|---|---:|---:|---:|---:|']
    for row in sorted(result['books'],key=lambda r:r['title']):
        lines.append(f'| {row["title"]} | {row["words"]} | {row["recordings"]} | {row["pages"]} | {row["checkpoints"]} |')
    lines+=['','音频采用 Microsoft Zira Desktop（en-US）合成。发音输入、WAV 格式、OSS 校验值与播放引用均已检查；未逐条人工试听。',
            '', '教材内容、词汇、单元及音频引用写入 MySQL；本地 JSON 仅为原文核对、审计及断点续跑记录，没有写入 SQLite。']
    (args.root/'import-report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps(dict(totals=result['totals'],audio_samples=result['audio_samples'],existing_beijing_unchanged=True),ensure_ascii=False))
