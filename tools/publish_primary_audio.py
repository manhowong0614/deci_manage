"""Resume missing recordings for only the checked editions in a textbook batch."""

import argparse
import json
from pathlib import Path

from import_primary_batch import batch_files, engine_for
from release_course_practice import repair_word_audio
from deci.course_oss import CourseOSS


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--mysql-config',type=Path,required=True)
    parser.add_argument('--oss-config',type=Path,required=True)
    args=parser.parse_args();engine=engine_for(args.mysql_config);store=CourseOSS(args.oss_config)
    results=[]
    try:
        for file in batch_files(args.root):
            book=json.loads(file.read_text(encoding='utf-8'))
            try:
                repair_word_audio(engine,book['edition'],store)
                result=dict(edition=book['edition'],completed=True)
            except Exception as error:
                result=dict(edition=book['edition'],completed=False,error=str(error))
            results.append(result);print(json.dumps(result),flush=True)
            (args.root/'audio-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:engine.dispose()
    if not results or any(not r['completed'] for r in results):
        raise SystemExit(1)
