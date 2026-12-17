"""Release checks for the shared MySQL course catalog. Missing decisions are closed."""
from hashlib import sha256
import json

from .course_mysql import MySQLCourseConnection


BLOCKED = frozenset({
    'article_context_required', 'exercise_context_required', 'source_review_required', 'headword_mismatch', 'not_a_phrase', 'awaiting_lesson', 'source_withdrawn', 'not_core_vocabulary', 'source_unverified', 'missing_source_row',
    'unverified_source_unit', 'page_text_mismatch', 'missing_recording_or_form', 'capture_mismatch', 'malformed',
    'speech_mismatch', 'truncated_gloss', 'unbalanced_gloss', 'truncated_headword', 'gloss_conflict', 'incomplete_sentence', 'adapted_text',
    'missing_gloss', 'missing_sense', 'unresolved_pos', 'stray_gloss_letter', 'missing_audio_or_translation', 'extension_mismatch',
})

# A missing flag is supported for the legacy course packages only. An explicit
# unknown status, including null or an empty string, is never a positive decision.
SAFE_AUDIO = """(JSON_EXTRACT(a.metadata_json,'$.review_state') IS NULL
                OR JSON_UNQUOTE(JSON_EXTRACT(a.metadata_json,'$.review_state'))='approved')"""
# Audio IDs vary by edition. Retain the bytes as evidence for listening,
# but refuse identical recordings even when reused under a different ID.
HELD_CLIPS = {
    '30f2ab5b8713c549423fce4cf97f6674718e11a1006880f59c10717910e2ccf6': 'Apsaras',
    'f754ba85173ce7c549eac95ed91c23e76562f9edce06e0d85350043cbe3aa607': 'excuse',
    '9adf2cff799af746d6222cae303db6f400f72eabca0efe03219bd091a7040b2d': 'baa',
    '091eac8ee782a2212d876dd1f893e56f62616a3d6efb7a37e00367ddcc071fa0': 'shh',
    'bda40e9f3554c3d811956046dd3d0c64bf44551708604ed304d0f5f0700f6843': 'er',
    'e8bfd96c70378aa8cdd4520618cb549f1783d8387756a0520fc9115f372aa8e2': 'sow',
    '09d3bc4251f04f1baaab8f96bdc1826b5934da0c017edf0cf65fffc39e5dc1be': 'use',
    '5a44338e745f97577eede770de6f0abcd5894cb430722205358b7c5568ab4334': 'graduate from',
    '8cae332e1dddd91ae1f052525eb2d571a606580b593df4694e312880a4e70d29': 'wind up',
    '8ca5c08b536f7aee6c44c50f9b4503f0637e0c78a81cfa98451e2c93685df16b': 'good/bad-tempered',
    'fcbcfbaa9cf032ba7db8690d5c06037c1609dfc364991a89c2312f99ca36d150': 'compare … with/to …',
    'b9cbef83bce7c3c223aa03cc4829a80f2bdba228a8a511e9761bab485b45628c': 'range from ... to ...',
    '712c6001a43b3c9f893bd898f488fbf452ad7e0bbcf148863abeedc39135f25a': "help sb to one's feet",
    'f7833369fa864a632939efb4f5210d3c2e2b127e8ca9fb15291cf1443f1cd4ce': 'associate',
    '06c780fc038202cac34c37f7d3f27fe4f632de82421a76ed3b1733e4d00e7c09': 'Gather ye rosebuds while ye may.',
    'b1eef0565bc1de9ea4c0506e51ec036dec5663e8ca1b8dc007b9adad7b2db1df': 'these this',
    '87b69057ed1bc2c21d3fb2178ac783f05e80996ab26fa4c61df58fccaae6409a': 'Use less fuel for transport.',
}
RECHECK_HEADWORDS = frozenset(text.casefold() for text in HELD_CLIPS.values())
BOOK_STATES = ('source_checked', 'ocr_source_checked', 'user_pdf_verified')
SAFE_BOOK = f"""(JSON_EXTRACT(b.manifest_json,'$.source_review') IS NULL
                 OR JSON_UNQUOTE(JSON_EXTRACT(b.manifest_json,'$.source_review')) IN {BOOK_STATES})"""


def decision_filter(alias):
    blocked = tuple(sorted(BLOCKED | {'evidence_changed','word_pending','sentence_pending','sense_review'}))
    return (f"TRIM({alias}.reviewer)<>'' AND TRIM({alias}.reason)<>'' "
            f"AND TRIM({alias}.reason) NOT IN {blocked}")


def digest(*values):
    data = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return sha256(data.encode()).hexdigest()


def _verified_rows(conn, edition, identifiers):
    # Check the live source as well as the snapshot. Saved rounds and sentence
    # links also use this index, even when no new word cards are being built.
    if edition is None and not identifiers:
        return
    scope = 'r.edition_id=?' if edition is not None else "r.kind='target'"
    sql = f"""SELECT r.edition_id,r.id,r.kind,r.unit_id,r.file_page,r.payload_json,r.fingerprint,
                     IF(INSTR(r.id,'/extension-')>0,e.locator_json,NULL)
        FROM deci_course_review_item r JOIN deci_course_edition b ON b.id=r.edition_id
        JOIN deci_content_evidence e ON e.id=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.evidence'))
        JOIN deci_content_source src ON src.id=e.source_id AND src.edition_id=b.id
        JOIN deci_content_asset a ON a.id=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.asset'))
        WHERE {scope} AND r.state='approved' AND r.kind<>'excerpt'
        AND {SAFE_BOOK} AND {decision_filter('r')}
        AND (INSTR(r.id,'/extension-')=0 OR (
            r.reviewer<>'source-check-v1' AND r.reason NOT IN ('source_verified','independent_review_required')
            AND JSON_UNQUOTE(JSON_EXTRACT(e.locator_json,'$.source_type'))='extension'
            AND JSON_UNQUOTE(JSON_EXTRACT(e.locator_json,'$.extension_review.item'))=r.fingerprint
            AND JSON_UNQUOTE(JSON_EXTRACT(e.locator_json,'$.extension_review.heard'))=a.sha256
            AND JSON_UNQUOTE(JSON_EXTRACT(e.locator_json,'$.extension_review.reviewer'))=r.reviewer))
        AND a.edition_id=b.id AND a.kind='audio' AND {SAFE_AUDIO} AND e.file_page=r.file_page
        AND a.sha256 NOT IN {tuple(HELD_CLIPS)}
        AND (LOWER(JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.en'))) NOT IN ({','.join('?' for _ in RECHECK_HEADWORDS)})
             OR a.sha256=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.review_audio_sha256')))
        AND src.file_sha256=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.source'))
        AND JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.package'))=b.package_sha256
        AND ((r.kind='target' AND EXISTS (
            SELECT 1 FROM deci_learning_target t
            JOIN deci_target_sense s ON s.target_id=t.id AND s.order_no=1
            JOIN deci_target_form f ON f.target_id=t.id AND f.kind='head'
            JOIN deci_content_recording v ON v.form_id=f.id AND v.pace='natural'
            WHERE t.id=r.id AND t.edition_id=b.id AND t.evidence_id=e.id AND v.asset_id=a.id
            AND f.surface=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.en'))
            AND s.meaning_zh=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.zh'))))
        OR (r.kind IN ('phrase','sentence') AND EXISTS (
            SELECT 1 FROM deci_course_practice_text p WHERE p.id=r.id AND p.edition_id=b.id
            AND p.kind=r.kind AND p.evidence_id=e.id AND p.asset_id=a.id
            AND p.text_en=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.en'))
            AND p.text_zh=JSON_UNQUOTE(JSON_EXTRACT(r.payload_json,'$.zh')))))"""
    params = [edition] if edition is not None else []
    params.extend(sorted(RECHECK_HEADWORDS))
    if identifiers:
        sql += ' AND r.id IN ('+','.join('?' for _ in identifiers)+')'
        params.extend(identifiers)
    rows = conn.execute(sql,params)
    for book, key, kind, unit, page, data, fingerprint, locator in rows:
        payload = json.loads(data)
        if bool(payload.get('extension')) != ('/extension-' in key):
            continue
        if fingerprint == digest(book, key, kind, unit, page, payload):
            if payload.get('extension'):
                payload['_extension_locator'] = json.loads(locator)
            yield book, key, dict(payload, kind=kind, unit=unit, page=page, fingerprint=fingerprint)


def approved_targets(conn, identifiers):
    """Validate one dictionary batch across books. Target ids are global primary keys."""
    items = {}
    for book, key, item in _verified_rows(conn, None, identifiers):
        if item.get('source_sentence'):
            # Retain the same sentence-parent checks as a complete edition.
            items.update(approved(conn, book, [key]))
        else:
            items[key] = item
    return items


def verified_anchor(locator, target):
    # The legacy sense table may combine multiple meanings in one row.
    # Use the reviewed split senses bound by the target's full fingerprint.
    stamp = locator.get('extension_review') or {}
    number = stamp.get('sense')
    return bool(target and target['kind']=='target' and target['en'].casefold()==locator.get('anchor')
                and target['fingerprint']==stamp.get('fingerprint')
                and type(number) is int and 1<=number<=len(target['senses'])
                and target['senses'][number-1]==stamp.get('meaning'))


def approved(conn, edition, identifiers=None):
    # Import buffers and the isolated SQLite preview are not student-facing stores.
    if not isinstance(conn, MySQLCourseConnection):
        return None
    cache = vars(conn).setdefault('_approved_course', {})
    if identifiers is not None:
        cache = {}
    if edition not in cache:
        items = {key: item for _, key, item in _verified_rows(conn, edition, identifiers)}
        evidence = {key:item.pop('_extension_locator') for key,item in items.items() if item.get('extension')}
        anchors = {key:loc['extension_review'].get('target') for key,loc in evidence.items()}
        missing_targets = {k for k in anchors.values() if isinstance(k,str) and k not in items}
        extra = ({k:v for ed,k,v in _verified_rows(conn,None,missing_targets) if ed==edition}
                 if identifiers and missing_targets else {})
        for key, target in anchors.items():
            word = (items.get(target) or extra.get(target)) if isinstance(target,str) else None
            if not verified_anchor(evidence[key], word):
                del items[key]
        # An extracted phrase is valid only in its reviewed sentence and source version.
        missing = {item['source_sentence'] for item in items.values()
                   if item.get('source_sentence') and item['source_sentence'] not in items}
        parents = approved(conn, edition, missing) if identifiers and missing.difference(identifiers) else {}
        for key, phrase in list(items.items()):
            parent_id = phrase.get('source_sentence')
            if not parent_id:
                continue
            parent = items.get(parent_id) or parents.get(parent_id)
            if not (parent and parent['kind']=='sentence' and parent['unit']==phrase['unit']
                    and parent['page']==phrase['page'] and parent['fingerprint']==phrase['sentence_fingerprint']):
                del items[key]
        cache[edition] = items
    return cache[edition]


def allowed(index, kind, key, unit, en, zh, asset, evidence, page):
    if index is None:
        return True
    item = index.get(key)
    return bool(item and item['kind'] == kind and item['unit'] == unit
                and item['en'] == en and item['zh'] == zh and item['asset'] == asset
                and item['evidence'] == evidence and item['page'] == page)


def links(conn, edition, target=None):
    index = approved(conn, edition)
    if not index:
        return
    sql = f"""SELECT l.target_id,l.sentence_id,l.matched_form,l.sense_no,l.fingerprint
        FROM deci_course_example_link l JOIN deci_course_review_item t ON t.id=l.target_id
        WHERE t.edition_id=? AND l.state='approved' AND {decision_filter('l')}"""
    if target:
        sql += ' AND l.target_id=?'
    for word, sentence, form, number, fingerprint in conn.execute(sql, (edition, target) if target else (edition,)):
        a, b = index.get(word), index.get(sentence)
        if (a and b and a['unit'] == b['unit'] and a['kind'] == 'target' and b['kind'] == 'sentence'
                and number and 0 < number <= len(a['senses'])
                and fingerprint == digest(a['fingerprint'], b['fingerprint'], form)):
            yield word, sentence, form, number


def filter_active(edition, slots):
    """Recheck saved prompts after withdrawals without changing passed lessons or history."""
    from flask import has_request_context
    from ext import db
    from .writing_games import clean
    active = [(container,key,container[key]) for container,key in slots if container.get(key)
              and (container[key].get('status') or container[key].get('state'))=='active']
    if not active or not has_request_context() or db.engine.dialect.name!='mysql':
        return
    keys = None
    if all('items' in run for _,_,run in active):
        keys = {ref['id'] for _,_,run in active for q in run['items'] for ref in q.get('references',())}
    index = approved(MySQLCourseConnection(db.session.connection()),edition,keys)
    pairs = {(clean(x['en']).casefold(),clean(x['zh'])) for x in index.values() if not x.get('extension')}
    for container,key,run in active:
        if 'items' in run:
            def current(ref):
                row = index.get(ref['id'])
                return (row and clean(row['en'])==clean(ref['line']) and clean(row['zh'])==clean(ref['clue'])
                        and (not row.get('extension') or run.get('mode')=='practice'))
            valid = all(q.get('references') and all(current(ref) for ref in q['references']) for q in run['items'])
        else:
            cards = run.get('questions',run.get('cards',[]))
            valid = all((clean(q.get('line') or q['answer']).casefold(),clean(q['clue'])) in pairs for q in cards)
        if not valid:
            del container[key]
            if key in ('run','other_run'):
                container[key] = None
