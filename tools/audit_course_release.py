"""Read-only internal acceptance using the current mission generator and MySQL catalogue."""
import argparse
import json
from pathlib import Path
from collections import Counter
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.import_primary_batch import engine_for
from tools.course_quality import validate, plan
from deci.course_mysql import MySQLCourseConnection, mysql_course_database
from deci.course_approval import approved
from deci.writing_games import clean
from deci import course_route as route, course_mission_items as bank, course_missions as missions


class Snapshot(MySQLCourseConnection):
    """Cache identical SELECTs for this edition inside a single read-only transaction."""
    def __init__(self, conn):
        self.conn, self.cache = conn, {}

    def execute(self, sql, args=()):
        key = (sql, tuple(args))
        if key not in self.cache:
            self.cache[key] = list(self.conn.execute(sql, args))
        return self.cache[key]

    def has_table(self, name):
        return self.conn.has_table(name) if name != 'deci_course_practice_text' else True


def play(mode, item):
    q = dict(item, accepted=[], cleared=[])
    answer, kind = q['answer'], q['face']['kind']
    check = lambda payload: missions.adjudicate(q, payload, mode in bank.COMPARISONS)
    if mode in bank.COMPARISONS:
        return check(dict(text='compared' if kind=='speak' else q['references'][0]['line']))
    if kind == 'pair':
        for pair in answer:
            result = check(dict(parts=pair))
            if not result[0]:
                return result
        return result
    if kind == 'order':
        for label in answer:
            choice = next(c for c in q['face']['chips'] if c['id'] not in q['accepted'] and c['label']==label)
            result = check(dict(selection=choice['id']))
            if not result[0]:
                return result
        return result
    return check({{'typed':'text','choice':'selection','mark':'parts'}[kind]:answer})


def check_formal_pool(index, pool, lesson):
    if not bank.graded_skills(pool):
        raise ValueError((lesson['id'], 'no graded game'))
    checked = 0
    for game, items in pool.items():
        for question in items:
            if question.get('extension') or not question.get('references'):
                raise ValueError((lesson['id'], game, 'missing textbook evidence'))
            for ref in question['references']:
                row = index.get(ref['id'])
                if (not row or row.get('extension') or row['kind'] not in ('target','phrase','sentence')
                        or clean(row['en']) != clean(ref['line']) or clean(row['zh']) != clean(ref['clue'])):
                    raise ValueError((lesson['id'], game, ref['id'], 'unconfirmed material'))
                checked += 1
    return checked


def check_saved_cards(conn):
    """A corrected source must agree with the already materialised cards and answer keys."""
    from deci.course_practice import normal
    targets, evidence = {}, {}
    for key, data in conn.execute("""SELECT id,payload_json FROM deci_course_review_item
            WHERE state='approved' AND kind='target'"""):
        row = json.loads(data)
        targets[key] = evidence[row['evidence']] = (row['en'],row['zh'])
    counts = Counter()
    for ident,key,face in conn.execute("""SELECT g.id,l.target_id,g.face_json FROM deci_game_item g
            JOIN deci_lesson_target l ON l.id=g.lesson_target_id WHERE g.game_code='R01'"""):
        if key not in targets:
            continue
        cards = {card['id']:card['label'] for card in json.loads(face)['cards']}
        if (cards.get('en'),cards.get('zh'))!=targets[key]:
            raise ValueError((ident,'stale match card'))
        counts['match_cards'] += 1
    for ident,ref,mode,face,key in conn.execute("""SELECT id,evidence_id,mode,face_json,answer_json
            FROM deci_course_activity WHERE mode IN ('spell','phrase')"""):
        if ref not in evidence:
            continue
        en,zh = evidence[ref]
        prompt, answer = json.loads(face),json.loads(key)
        if mode=='spell':
            # The live spelling judge accepts a trailing full stop in abbreviations.
            valid = normal(en) in {normal(value) for value in answer['accepted']}
        else:
            labels = [o['label'] for o in prompt['options'] if o['id']==answer['choice']]
            valid = labels==[en] and answer['expected']==en
        if not valid or prompt.get('clue')!=zh:
            raise ValueError((ident,'stale practice answer'))
        counts['practice_answers'] += 1
    return counts


def check_listening_choices(conn):
    """Across a whole book, the same audio cannot identify two different answers."""
    sounds = {}
    for edition, sha, line in conn.execute("""SELECT r.edition_id,a.sha256,
            JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.en'))
            FROM deci_course_review_item r JOIN deci_content_asset a
              ON a.id=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.asset'))
            WHERE r.state='approved' AND r.kind='target' AND a.kind='audio'"""):
        key = bank.games.sound_key(line)
        if sounds.setdefault((edition,sha),key)!=key:
            raise ValueError((edition,line,'ambiguous listening choices'))


def audit(conn):
    if plan(conn):
        raise ValueError('Pending errata')
    check_listening_choices(conn)
    totals, books = check_saved_cards(conn), []
    for w,z,ipa in conn.execute("""SELECT f.surface,s.meaning_zh,p.ipa FROM deci_target_sense s
            JOIN deci_target_form f ON f.target_id=s.target_id AND f.kind='head'
            LEFT JOIN deci_form_phonetic p ON p.form_id=f.id"""):
        validate(w,z,ipa)
        totals['sense_checks']+=1
    for line, length, kind in conn.execute("""SELECT f.surface,a.byte_length,a.kind FROM deci_target_form f
            LEFT JOIN deci_content_recording r ON r.form_id=f.id AND r.pace='natural'
            LEFT JOIN deci_content_asset a ON a.id=r.asset_id"""):
        if not length or length<1600 or kind!='audio':
            raise ValueError(('audio',line))
        totals['recordings']+=1
    for book in route.editions.bookshelf(conn):
        key = book['id']
        c = Snapshot(conn)
        lessons = route.catalog(conn, key)
        index = approved(c, key)
        for lesson in lessons:
            pool = bank.candidates(c, book, lesson, salt=lesson['id'])
            totals['verified_references'] += check_formal_pool(index, pool, lesson)
            totals['lessons']+=1
        first = lessons[0]
        pool = bank.candidates(c, book, first, salt=first['id'])
        missing = [g for g in bank.PUBLISHED_MODES if g not in pool]
        if missing:
            pool.update(bank.candidates(c, book, None, salt=key, modes=missing))
        if set(pool)!=set(bank.PUBLISHED_MODES):
            raise ValueError((key, set(bank.PUBLISHED_MODES)-set(pool)))
        extra = []
        for game, questions in pool.items():
            if questions[0].get('extension'):
                extra.append(game)
            totals['book_games'] += 1
            for q in questions:
                if play(game, q) != (True,True):
                    raise ValueError((key,game,q['face']))
                totals['questions'] += 1
        books.append(dict(id=key,title=book['title'],stage=book['stage'],lessons=len(lessons),
                          available=len(pool),extension=extra))
    return dict(totals=dict(totals,books=len(books)),books=books)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mysql-config', type=Path, required=True)
    p.add_argument('--output', type=Path)
    args=p.parse_args()
    engine=engine_for(args.mysql_config)
    with mysql_course_database(engine) as conn:
        conn.execute('START TRANSACTION READ ONLY')
        if not conn.has_table('deci_course_practice_text'):
            raise ValueError('Course material schema missing')
        report=audit(conn)
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2),encoding='utf8')
    print(report['totals'])
