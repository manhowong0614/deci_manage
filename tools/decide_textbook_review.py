"""List the review queue or apply signed-off decisions bound to exact source fingerprints."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from deci.course_approval import HELD_CLIPS, RECHECK_HEADWORDS, approved, digest, links
from deci.course_lab import add, encoded
from deci.course_mysql import mysql_course_database
from deci.course_oss import CourseOSS
from tools.import_primary_batch import engine_for
from tools.extension_review import usage_check
from tools.release_course_practice import add_voice_assets, voice_assets
from tools.review_textbooks import (AUTO, BLOCKED, EXTENSION_PAIRS, SOURCE_HOLDS, make_item,
                                   source_only_review, transcripts, suspend_links)
from tools.textbook_evidence import CJK, complete_sentence, separate_readings


def history_flags(row):
    """Differences are review prompts. OCR can contain extra text or lose characters."""
    if row.get('extension'):
        return ['extension']
    if row['kind']!='target':
        return []
    raw = ''.join(CJK.findall(row.get('raw') or ''))
    gloss = ''.join(CJK.findall(''.join(s['zh'] for s in row['senses'])))
    flags = []
    if raw!=gloss:
        flags.append('compare_original_gloss')
    if len(row['senses'])>1:
        flags.append('check_senses')
        if len({sense.get('pos') or '' for sense in row['senses']}) > 1:
            flags.append('check_sense_pos')
    if separate_readings(row.get('raw')):
        flags.append('check_pronunciations')
    return flags


def queue(conn, edition, *, source_only=False):
    drafts = {ident:dict(draft_zh=zh, model=model, page_check=page_check, flags=json.loads(flags))
              for ident,zh,model,page_check,flags in conn.execute("""
        SELECT d.item_id,d.draft_zh,d.model,d.page_check,d.flags_json
        FROM deci_course_translation_draft d JOIN deci_course_review_item r
        ON r.id=d.item_id AND r.fingerprint=d.fingerprint
        WHERE r.edition_id=? AND r.kind IN ('excerpt','sentence') AND r.state='pending'""",(edition,))}
    rows = conn.execute("""SELECT id,kind,file_page,payload_json,fingerprint,reason,state,reviewer,unit_id
        FROM deci_course_review_item WHERE edition_id=? ORDER BY file_page,id""",(edition,))
    data, history = {}, []
    for ident,kind,page,body,fp,reason,state,reviewer,unit in rows:
        data[ident] = dict(id=ident,kind=kind,page=page,fingerprint=fp,reason=reason,**json.loads(body))
        if source_only:
            if state=='approved' and source_only_review(reviewer, reason):
                history.append(dict(data[ident],edition=edition,unit=unit,senses=data[ident].get('senses'),
                                    flags=history_flags(data[ident])))
        elif state=='pending' and reason!='source_withdrawn':
            if reason=='source_review_required' and ident in SOURCE_HOLDS and SOURCE_HOLDS[ident][0]==fp:
                data[ident]['hold_note'] = SOURCE_HOLDS[ident][1]
            yield dict(data[ident],**drafts.get(ident,{}))
    if source_only:
        priority = ('compare_original_gloss', 'check_senses', 'check_pronunciations', 'check_sense_pos')
        yield from sorted(history, key=lambda r: tuple(tag not in r['flags'] for tag in priority))
        return
    for w,s,form,fp in conn.execute("""SELECT l.target_id,l.sentence_id,l.matched_form,l.fingerprint
            FROM deci_course_example_link l JOIN deci_course_review_item t ON t.id=l.target_id
            JOIN deci_course_review_item s ON s.id=l.sentence_id
            WHERE t.edition_id=? AND l.state='pending' AND s.state<>'rejected'
            AND t.state<>'rejected' AND l.reason<>'source_withdrawn'""",(edition,)):
        yield dict(id=s,target_id=w,fingerprint=fp,form=form,word=data[w]['en'],senses=data[w]['senses'],
                   en=data[s]['en'],zh=data[s]['zh'],page=data[s]['page'],**drafts.get(s,{}))


def item(conn, ident):
    row = conn.execute("""SELECT r.*,e.package_sha256 FROM deci_course_review_item r
        JOIN deci_course_edition e ON e.id=r.edition_id WHERE r.id=?""",(ident,)).fetchone()
    if not row:
        raise ValueError(f'Unknown review item {ident}')
    row = dict(row)
    data = json.loads(row['payload_json'])
    if (data['package']!=row['package_sha256'] or row['fingerprint']!=digest(
            row['edition_id'],ident,row['kind'],row['unit_id'],row['file_page'],data)):
        raise ValueError(f'Source changed for {ident}')
    return row,data


def validate_decision(conn, decision):
    row,data = item(conn,decision['id'])
    state = decision['state']
    if state not in ('approved','rejected','pending') or not decision['reason'].strip():
        raise ValueError('A decision and explanation are required')
    if row['reason'] in BLOCKED:
        raise ValueError('Correct the source and recompile first')
    if row['kind']=='excerpt' and state=='approved' and row['state']=='rejected' and 'target_id' not in decision:
        raise ValueError('Reopen and recheck a rejected excerpt against its source first')
    if 'target_id' in decision:
        target,word = item(conn,decision['target_id'])
        link = conn.execute("""SELECT fingerprint,matched_form FROM deci_course_example_link
            WHERE target_id=? AND sentence_id=? AND reason<>'source_withdrawn'""",(target['id'],row['id'])).fetchone()
        if (not link or link[0]!=decision['fingerprint'] or
            link[0]!=digest(target['fingerprint'],row['fingerprint'],link[1])):
            raise ValueError('Stale link decision')
        if state=='approved' and not (
            target['kind']=='target' and target['state']=='approved' and row['kind']=='sentence'
            and row['state']=='approved' and row['unit_id'] and row['unit_id']==target['unit_id']
            and row['edition_id']==target['edition_id'] and not data.get('extension')
            and type(decision.get('sense_no')) is int and 1<=decision['sense_no']<=len(word['senses'])):
            raise ValueError('Both ends must be released for the same unit and a known sense')
    elif decision['fingerprint']!=row['fingerprint']:
        raise ValueError('Stale item decision')
    elif state=='approved':
        if row['kind']=='excerpt':
            if not complete_sentence(data['en'],decision.get('zh','').strip()) or not decision.get('bindings'):
                raise ValueError('A translation and at least one specific target sense are required')
            for target,number in decision['bindings'].items():
                origin,word = item(conn,target)
                if not (origin['state']=='approved' and origin['kind']=='target'
                    and origin['edition_id']==row['edition_id'] and origin['unit_id']==row['unit_id']
                    and type(number) is int and 1<=number<=len(word['senses'])):
                    raise ValueError(f'Unverified target sense {target}')
                link = conn.execute("""SELECT fingerprint,matched_form FROM deci_course_example_link
                    WHERE target_id=? AND sentence_id=? AND state<>'rejected'
                    AND reason<>'source_withdrawn'""",(target,row['id'])).fetchone()
                if not link or link[0]!=digest(origin['fingerprint'],row['fingerprint'],link[1]):
                    raise ValueError('Stale target or missing source match')
        elif row['kind']=='sentence' and not complete_sentence(data['en'],data['zh']):
            raise ValueError('Incomplete or instructional content cannot be approved')
        elif (not data.get('asset') or not data.get('source') or not CJK.search(data['zh'])
              or (row['kind']=='target' and (not row['unit_id'] or not data.get('senses')))):
            raise ValueError('Correct the source and recompile first')
        recheck = row['kind'] in ('target','phrase','sentence') and data['en'].casefold() in RECHECK_HEADWORDS
        if recheck or data.get('extension'):
            audio = conn.execute("""SELECT sha256 FROM deci_content_asset
                WHERE id=? AND edition_id=? AND kind='audio'""",(data['asset'],row['edition_id'])).fetchone()
            if (not audio or not audio[0] or audio[0] in HELD_CLIPS or decision.get('heard_sha256')!=audio[0]):
                raise ValueError('Check the replacement or extension recording')
        if data.get('extension'):
            if (decision.get('independent_review') is not True or decision.get('text_checked') is not True
                    or (decision.get('en'),decision.get('zh'))!=(data['en'],data['zh'])):
                raise ValueError('Independently review each extension and translation')
        if recheck and audio[0]!=data.get('review_audio_sha256'):
            raise ValueError('Check the replacement recording against each sense')
        if recheck and row['kind']=='target':
            confirmed = decision.get('confirmed_senses')
            if (confirmed!=list(range(1,len(data['senses'])+1))
                    or any(type(n) is not int for n in confirmed)):
                raise ValueError('Check the replacement recording against each sense')
    return row,data


def publish_excerpt(conn, row, data, decision, asset, reviewer):
    ed,unit,page = row['edition_id'],row['unit_id'],row['file_page']
    ident = row['id']
    lesson = conn.execute("""SELECT u.unit_no,MIN(l.lesson_no) FROM deci_course_unit u
        JOIN deci_course_lesson l ON l.unit_id=u.id WHERE u.id=? AND u.edition_id=? GROUP BY u.unit_no""",
        (unit,ed)).fetchone()
    # Notes on an appendix page can belong to different units. A NULL unit
    # is allowed only for a checked, unit-specific quotation from this exact PDF.
    quoted = (ed,data['source'],str(page),data['en'],[unit]) in transcripts(ed)
    original = conn.execute("""SELECT e.source_id,e.printed_label FROM deci_content_evidence e
        JOIN deci_course_source_page p ON p.evidence_id=e.id JOIN deci_content_source s ON s.id=e.source_id
        WHERE (p.unit_id=? OR (p.unit_id IS NULL AND ?=1)) AND p.edition_id=? AND e.file_page=? AND e.id=? AND s.file_sha256=?""",
        (unit,int(quoted),ed,page,data['evidence'],data['source'])).fetchone()
    if not original or not lesson:
        raise ValueError('No matching source page')
    add_voice_assets(conn,ed,{data['en']:asset})
    data.update(zh=decision['zh'].strip(),asset=asset['id'],evidence=ident+'-ref')
    add(conn,'content_evidence',id=data['evidence'],source_id=original[0],file_page=page,printed_label=original[1],
        locator_json=encoded(dict(section='reviewed_sentence',unit_no=lesson[0],lesson_no=lesson[1],
                                  source_text=data['en'],translation='reviewed',adapted=False)))
    add(conn,'course_practice_text',id=ident,edition_id=ed,evidence_id=data['evidence'],kind='sentence',
        text_en=data['en'],text_zh=data['zh'],asset_id=data['asset'])
    current = make_item(ed,data['package'],ident,'sentence',unit,page,data,None)
    conn.execute("""UPDATE deci_course_review_item SET kind='sentence',fingerprint=?,payload_json=? WHERE id=?""",
                 (current['fingerprint'],current['payload_json'],ident))
    for target,matched,fp,state,prior,why in conn.execute("""SELECT l.target_id,l.matched_form,t.fingerprint,
            l.state,l.reviewer,l.reason
            FROM deci_course_example_link l JOIN deci_course_review_item t ON t.id=l.target_id WHERE l.sentence_id=?""",
            (ident,)).fetchall():
        sense = decision['bindings'].get(target)
        # Releasing a translation should not erase an earlier rejection of a homograph.
        if state!='rejected':
            state,prior,why = ('approved',reviewer,decision['reason']) if sense else ('pending',AUTO,'sense_review')
        conn.execute("""UPDATE deci_course_example_link SET state=?,sense_no=?,fingerprint=?,reviewer=?,reason=?
            WHERE target_id=? AND sentence_id=?""",(state,sense,digest(fp,current['fingerprint'],matched),
            prior,why,target,ident))


def review_history(engine, decisions, reviewer, apply=False):
    """A text recheck can only annotate a visible, unchanged source-only release."""
    reviewer = reviewer.strip()
    if not reviewer or reviewer.casefold()==AUTO or len(reviewer)>120 or not decisions:
        raise ValueError('A named reviewer and explicit decisions are required')
    grouped = defaultdict(dict)
    for d in decisions:
        ed = d['edition']
        if (d['id'] in grouped[ed] or d['state']!='approved' or not d['reason'].strip()
                or len(d['reason'])>240 or source_only_review(reviewer,d['reason'])
                or d['reason'].strip() in BLOCKED or 'target_id' in d):
            raise ValueError('Expected one explained text recheck per item')
        grouped[ed][d['id']] = d
    with mysql_course_database(engine,write=apply) as conn:
        if conn.execute('SELECT DATABASE()').fetchone()[0]!='deci':
            raise ValueError('Expected deci')
        for ed, batch in grouped.items():
            rows = {k:(fp,prior,why) for k,fp,prior,why in conn.execute(
                """SELECT id,fingerprint,reviewer,reason FROM deci_course_review_item
                   WHERE edition_id=? AND state='approved'""" + (' FOR UPDATE' if apply else ''), (ed,))}
            visible = approved(conn,ed)
            changes = []
            for k,d in batch.items():
                fp,prior,why = rows.get(k, (None,None,None))
                entry = visible.get(k)
                if (not entry or entry.get('extension') or why in BLOCKED
                        or not source_only_review(prior, why)
                        or fp!=d['fingerprint'] or fp!=entry['fingerprint']
                        or any(d[f]!=entry.get(f) for f in ('kind','source','page','unit','en','zh','senses'))):
                    raise ValueError(f'Not an unchanged historical textbook item: {k}')
                flags = history_flags(entry)
                if 'compare_original_gloss' in flags and (
                        not entry.get('raw') or d.get('raw')!=entry['raw'] or d.get('raw_confirmed') is not True):
                    raise ValueError(f'Check the differing source gloss against the PDF: {k}')
                if 'check_senses' in flags:
                    numbers = d.get('confirmed_senses')
                    if (not entry.get('raw') or d.get('raw') != entry['raw']
                            or not isinstance(numbers, list) or any(type(n) is not int for n in numbers)
                            or numbers != list(range(1, len(entry['senses']) + 1))
                            or d.get('sense_pages') != entry.get('sense_pages')):
                        raise ValueError(f'Confirm every sense and its printed references against the PDF: {k}')
                reason = d['reason']
                if prior!=AUTO:
                    # Retain existing voice verification separately from the old source-only marker.
                    prior_note = why.split('原审 '+AUTO,1)[0].strip()
                    reason += f' 前次 {prior} {prior_note}'
                    if len(reason)>240:
                        raise ValueError('Combined review note exceeds 240 characters')
                changes.append((k,reason))
            if apply:
                # Locked above. Do not touch the state, a link or the material itself.
                for start in range(0,len(changes),100):
                    part = changes[start:start+100]
                    cases = ' '.join('WHEN ? THEN ?' for _ in part)
                    ids = ','.join('?' for _ in part)
                    values = [v for pair in part for v in pair]
                    result = conn.execute(f"""UPDATE deci_course_review_item
                        SET reviewer=?,reason=CASE id {cases} ELSE reason END
                        WHERE edition_id=? AND state='approved' AND id IN ({ids})""",
                        (reviewer,*values,ed,*(k for k,_ in part)))
                    if result.result.rowcount!=len(part):
                        raise ValueError('Incomplete review update')


def extension_attestation(conn, row, data, decision, reviewer, *, save=False):
    """A recording and a spelling alone do not identify a textbook meaning."""
    if not data.get('extension') or decision['state'] != 'approved':
        return
    if source_only_review(reviewer, decision['reason']) or reviewer.strip().lower().startswith('codex-'):
        raise ValueError('Independent extension reviewer required')
    ed, ident = row['edition_id'], row['id']
    proof = conn.execute("""SELECT e.locator_json FROM deci_content_evidence e
        JOIN deci_content_source s ON s.id=e.source_id
        WHERE e.id=? AND s.edition_id=? AND s.file_sha256=?""", (ident, ed, data['source'])).fetchone()
    if not proof or data['evidence'] != ident:
        raise ValueError('Missing extension attribution')
    origin = json.loads(proof[0])
    anchor = origin.get('anchor')
    target = decision.get('anchor_id')
    number = decision.get('anchor_sense')
    word = approved(conn, ed).get(target)
    if (not word or word['kind'] != 'target' or word['en'].casefold() != anchor
            or origin.get('source_type') != 'extension'
            or (anchor, data['en'], data['zh']) not in EXTENSION_PAIRS
            or decision.get('anchor_fingerprint') != word['fingerprint']
            or type(number) is not int or not 1 <= number <= len(word['senses'])
            or decision.get('anchor_meaning') != word['senses'][number-1]
            or usage_check(anchor, data['en'], data['zh'], word['senses'][number-1])):
        raise ValueError('Confirm the current target and exact meaning in the same book')
    if not save:
        return
    origin['extension_review'] = dict(target=target, fingerprint=word['fingerprint'], sense=number,
                                      meaning=word['senses'][number-1],
                                      heard=decision['heard_sha256'], item=row['fingerprint'], reviewer=reviewer)
    changed = conn.execute("UPDATE deci_content_evidence SET locator_json=? WHERE id=? AND locator_json=?",
                           (encoded(origin), ident, proof[0]))
    if changed.result.rowcount != 1:
        raise ValueError('Extension evidence changed during review')


def decide(engine, config, decisions, reviewer, apply=False):
    if not reviewer.strip() or reviewer.strip().casefold()==AUTO or len(reviewer)>120:
        raise ValueError('Reviewer identity is required')
    pending = defaultdict(list)
    seen = set()
    with mysql_course_database(engine) as conn:
        if conn.execute('SELECT DATABASE()').fetchone()[0]!='deci':
            raise ValueError('Expected deci')
        for d in decisions:
            key = (d['id'],d.get('target_id'))
            if key in seen:
                raise ValueError('Duplicate decision')
            seen.add(key)
            row,data = validate_decision(conn,d)
            extension_attestation(conn, row, data, d, reviewer)
            if row['kind']=='excerpt' and d['state']=='approved':
                pending[row['edition_id']].append(data['en'])
    if not apply:
        return
    voices = {ed:voice_assets(CourseOSS(config),ed,lines) for ed,lines in pending.items()}
    with mysql_course_database(engine,write=True) as conn:
        released = defaultdict(set)
        changed_parents = set()
        for d in decisions:
            row,data = validate_decision(conn,d)
            extension_attestation(conn, row, data, d, reviewer, save=True)
            if d['state']=='approved':
                released[row['edition_id']].add((d.get('target_id'),d['id']))
                for word in d.get('bindings',{}):
                    released[row['edition_id']].add((word,d['id']))
            args = (d['state'],d['reason'],reviewer)
            if 'target_id' in d:
                conn.execute("""UPDATE deci_course_example_link SET state=?,reason=?,reviewer=?,sense_no=?
                    WHERE target_id=? AND sentence_id=?""",(*args,d.get('sense_no'),d['target_id'],d['id']))
                continue
            if d['state']!='approved' and row['kind'] in ('target','sentence'):
                changed_parents.add(row['edition_id'])
            if row['kind']=='excerpt' and d['state']=='approved':
                publish_excerpt(conn,row,data,d,voices[row['edition_id']][data['en']],reviewer)
            conn.execute("UPDATE deci_course_review_item SET state=?,reason=?,reviewer=? WHERE id=?",(*args,d['id']))

        vars(conn).pop('_approved_course', None)
        for edition in changed_parents:
            suspend_links(conn.connection,edition)
        # Confirm what students would actually see before committing the batch.
        for edition,expected in released.items():
            visible = {(None,k) for k in approved(conn,edition)}
            visible.update((k,s) for k,s,_,_ in links(conn,edition))
            if expected-visible:
                raise ValueError(f'Inactive review decisions for {edition}: {expected-visible}')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-config',type=Path,default=ROOT/'instance/deci.ini')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--queue',metavar='EDITION')
    group.add_argument('--decisions',type=Path,help='UTF-8 JSON list containing the exact reviewed fingerprints')
    group.add_argument('--history',type=Path,help='Recheck exact already visible textbook items without releasing anything')
    parser.add_argument('--source-only',action='store_true',help='List existing source-only releases for second review')
    parser.add_argument('--reviewer',default='')
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args()
    if args.source_only and not args.queue:
        parser.error('--source-only requires --queue')
    engine = engine_for(args.mysql_config)
    try:
        if args.queue:
            with mysql_course_database(engine) as conn:
                for record in queue(conn,args.queue,source_only=args.source_only):
                    print(json.dumps(record,ensure_ascii=False))
        else:
            decisions = json.loads((args.history or args.decisions).read_text(encoding='utf-8-sig'))
            if args.history:
                review_history(engine,decisions,args.reviewer,args.apply)
            else:
                decide(engine,args.mysql_config,decisions,args.reviewer,args.apply)
            print(len(decisions),'applied' if args.apply else 'validated')
    finally:
        engine.dispose()
