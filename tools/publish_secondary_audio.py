"""Publish vocabulary, phrase and sentence WAVs for the secondary batch."""

import argparse
import json
from pathlib import Path

from capture_secondary_books import CAPTURE_ROOT
from import_primary_batch import batch_files, engine_for
from release_course_practice import add_voice_assets,repair_word_audio,spoken_text,textbook_utterance,voice_assets
from deci.course_mysql import mysql_course_database
from deci.course_oss import CourseOSS


def publish_practice(engine,store,edition):
    with mysql_course_database(engine) as conn:
        rows=conn.execute('SELECT id,kind,text_en FROM deci_course_practice_text WHERE edition_id=? AND asset_id IS NULL',(edition,)).fetchall()
        existing={row[0]:row[1] for row in conn.execute('''SELECT f.surface,r.asset_id,r.metadata_json FROM deci_target_form f
            JOIN deci_learning_target t ON t.id=f.target_id JOIN deci_content_recording r ON r.form_id=f.id
            WHERE t.edition_id=? AND r.locale='en-US' AND r.pace='natural' ''',(edition,))
                  if json.loads(row[2] or '{}').get('spoken_text')==spoken_text(row[0])}
    pending=[row['text_en'] for row in rows if row['text_en'] not in existing]
    assets=voice_assets(store,edition,pending,render_text=spoken_text)
    with mysql_course_database(engine,write=True) as conn:
        add_voice_assets(conn,edition,assets)
        for row in rows:
            en=row['text_en']
            asset=existing.get(en) or assets[en]['id']
            conn.execute('UPDATE deci_course_practice_text SET asset_id=? WHERE id=? AND asset_id IS NULL',(asset,row['id']))
    print(edition+f': {len(rows)} phrase/sentence references added',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=CAPTURE_ROOT)
    parser.add_argument('--mysql-config',type=Path,required=True)
    parser.add_argument('--oss-config',type=Path,required=True)
    args=parser.parse_args();engine=engine_for(args.mysql_config);store=CourseOSS(args.oss_config)
    results=[]
    try:
        for file in batch_files(args.root):
            edition=json.loads(file.read_bytes())['edition']
            try:
                repair_word_audio(engine,edition,store,render_text=textbook_utterance)
                publish_practice(engine,store,edition)
                results.append(dict(edition=edition,completed=True))
            except Exception as error:
                results.append(dict(edition=edition,completed=False,error=str(error)))
                print(edition,type(error).__name__,str(error),flush=True)
            (args.root/'audio-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:engine.dispose()
    if not results or any(not r['completed'] for r in results):raise SystemExit(1)
