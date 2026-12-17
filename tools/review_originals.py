"""Stage JSON originals for exact targets, export queue or apply independent decisions.

--stage takes a list of {target_id,sense_no,en,zh}, --actor identifies the author.
--queue returns review fingerprints with the actual edition-specific gloss.
--decisions takes a list of {fingerprint,state,reason}, --actor identifies the
independent reviewer. Rejection also withdraws an existing release.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from deci.course_approval import approved
from deci.course_mysql import mysql_course_database
from deci.course_originals import decision_hash, fingerprint, identity
from deci.course_oss import CourseOSS
from tools.import_primary_batch import engine_for
from tools.release_course_practice import add_voice_assets, voice_assets


def check_database(conn):
    if conn.execute('SELECT DATABASE()').fetchone()[0]!='deci':
        raise ValueError('Expected deci')


def stage(conn, drafts, author, apply=False):
    check_database(conn)
    staged = {}
    for draft in drafts:
        target,n = draft['target_id'],draft['sense_no']
        item = approved(conn,target.split('/')[0]).get(target,{})
        en,zh = draft['en'].strip(),draft['zh'].strip()
        fp = fingerprint(item,n,en,zh,author)
        staged[fp] = (fp,target,n,en,zh,author)
    if apply and staged:
        conn.insert_many("""INSERT INTO deci_course_original_example
            (fingerprint,target_id,sense_no,text_en,text_zh,author) VALUES (?,?,?,?,?,?)
            ON DUPLICATE KEY UPDATE fingerprint=VALUES(fingerprint)""",list(staged.values()))
    return list(staged)


def queue(conn, pending=True):
    check_database(conn)
    sql = """SELECT o.fingerprint,o.target_id,o.sense_no,o.text_en,o.text_zh,o.author,o.state,r.edition_id
        FROM deci_course_original_example o JOIN deci_course_review_item r ON r.id=o.target_id"""
    if pending:
        sql += " WHERE o.state='pending'"
    for fp,target,n,en,zh,author,state,edition in conn.execute(sql+' ORDER BY o.target_id,o.sense_no,o.fingerprint'):
        item = approved(conn,edition).get(target,{})
        if not item or not 1<=n<=len(item['senses']) or fp!=fingerprint(item,n,en,zh,author):
            continue
        yield dict(fingerprint=fp,edition=edition,target_id=target,word=item['en'],sense_no=n,
                   sense=item['senses'][n-1],en=en,zh=zh,author=author,current=state)


def validated(conn, records, actor):
    current = {x['fingerprint']:x for x in queue(conn,pending=False)}
    result = {}
    for rec in records:
        fp,state,reason = rec['fingerprint'],rec['state'],rec['reason'].strip()
        row = current.get(fp)
        if (not row or fp in result or not reason or len(reason)>240 or not identity(actor)
                or identity(row['author'])==identity(actor) or state not in ('approved','rejected')
                or state=='approved' and row['current']!='pending'):
            raise ValueError('Check fingerprint, status, rationale and independent reviewer')
        result[fp] = dict(row,state=state,reason=reason)
    return result


def decide(engine, config, records, actor, apply=False):
    with mysql_course_database(engine) as conn:
        batch = validated(conn,records,actor)
    if not apply:
        return
    lines = defaultdict(set)
    for row in batch.values():
        if row['state']=='approved':
            lines[row['edition']].add(row['en'])
    audio = {ed:voice_assets(CourseOSS(config),ed,sorted(values)) for ed,values in lines.items()}
    with mysql_course_database(engine,write=True) as conn:
        if validated(conn,records,actor)!=batch:
            raise ValueError('Decision changed during review')
        for ed,assets in audio.items():
            add_voice_assets(conn,ed,assets)
        updates = []
        for fp,row in batch.items():
            asset = signature = None
            if row['state']=='approved':
                asset = audio[row['edition']][row['en']]['id']
                signature = decision_hash(fp,row['author'],actor,row['reason'],asset)
            updates.append((row['state'],actor,row['reason'],asset,signature,fp))
        conn.insert_many("""UPDATE deci_course_original_example SET state=?,reviewer=?,reason=?,
            asset_id=?,decision_hash=? WHERE fingerprint=?""",updates)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-config',type=Path,default=ROOT/'instance/deci.ini')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--stage',type=Path)
    group.add_argument('--queue',action='store_true')
    group.add_argument('--decisions',type=Path)
    parser.add_argument('--actor',default='')
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args()
    engine = engine_for(args.mysql_config)
    try:
        if args.queue:
            with mysql_course_database(engine) as conn:
                print(json.dumps(list(queue(conn)),ensure_ascii=False,indent=2))
        else:
            actor = args.actor.strip()
            if not identity(actor) or len(actor)>120:
                parser.error('Supply --actor')
            data = json.loads((args.stage or args.decisions).read_text(encoding='utf-8-sig'))
            if args.stage:
                with mysql_course_database(engine,write=args.apply) as conn:
                    data = stage(conn,data,actor,args.apply)
            else:
                decide(engine,args.mysql_config,data,actor,args.apply)
            print(len(data),'applied' if args.apply else 'validated')
    finally:
        engine.dispose()
