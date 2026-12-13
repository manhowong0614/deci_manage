"""Publish reviewed PDF excerpts and synthesized practice audio from a TSV stream."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deci.course_game_material import course_words
from deci.course_lab import add, encoded
from deci.course_mysql import mysql_course_database
from deci.course_oss import CourseOSS, digest

TITLES = {'Mr':'mister', 'Mrs':'missus', 'Ms':'miz', 'Dr':'doctor', 'Prof':'professor'}
TITLE = re.compile(r'(?<![\w])(' + '|'.join(TITLES) + r')\.?(?![\w])')
VERIFIED_IPA = {
    'Mr': ('ˈmɪs.tər', 'https://dictionary.cambridge.org/dictionary/english/mr'),
    'Mr.': ('ˈmɪs.tər', 'https://dictionary.cambridge.org/dictionary/english/mr'),
    'OK': ('ˌoʊˈkeɪ', 'https://dictionary.cambridge.org/pronunciation/english/ok'),
    'am': ('æm', 'https://dictionary.cambridge.org/pronunciation/english/am'),
}


def spoken_text(line):
    expanded = TITLE.sub(lambda match: TITLES[match[1]], line)
    return re.sub(r'\bOK\b', 'okay', expanded)


def tokens(text):
    return ' '.join(re.findall(r"[A-Za-z]+(?:[-'][A-Za-z]+)*", text.replace('’', "'").casefold()))


def read_excerpts(lines, source_pages):
    result = {}
    for line in lines:
        if not line.strip():
            continue
        number, kind, en, zh = (part.strip() for part in line.rstrip('\n').split('|'))
        evidence, source = source_pages[int(number)]
        canonical = tokens(en)
        if kind not in ('phrase', 'sentence') or not zh or f' {canonical} ' not in f' {tokens(source)} ':
            raise ValueError(f'PDF page {number} does not verify {en!r}.')
        result.setdefault((kind, canonical), dict(evidence_id=evidence, kind=kind, text_en=en, text_zh=zh))
    return list(result.values())


def voice_assets(store, edition, lines):
    def publish(utterance):
        with TemporaryDirectory(prefix='deci-utterance-') as temp:
            path = Path(temp) / 'voice.wav'
            subprocess.run(['say', '-v', 'Samantha', '-r', '145', '--file-format=WAVE',
                            '--data-format=LEI16@22050', '-o', str(path), utterance], check=True, capture_output=True)
            payload = path.read_bytes()
        checksum = digest(payload)
        asset_id = f'{edition}/practice-voice-{checksum[:32]}'
        oss_key = f'deci/course-materials/v1/{edition}/practice-voice/{checksum}.wav'
        store.put_verified(oss_key, payload, 'audio/wav')
        return dict(id=asset_id, edition_id=edition, kind='audio', mime='audio/wav', sha256=checksum,
                    oss_key=oss_key, byte_length=len(payload), metadata_json=encoded({'origin_kind': 'synthesized_from_text',
                                                                                  'voice': 'Samantha', 'locale': 'en-US',
                                                                                  'spoken_text': utterance}))

    speech = {line:spoken_text(line) for line in lines}
    unique = list(dict.fromkeys(speech.values()))
    with ThreadPoolExecutor(max_workers=8) as pool:
        recordings = dict(zip(unique, pool.map(publish, unique)))
    return {line:recordings[utterance] for line, utterance in speech.items()}


def add_voice_assets(conn, edition, assets):
    existing = {row[0] for row in conn.execute('SELECT id FROM deci_content_asset WHERE edition_id=?', (edition,))}
    for asset in assets.values():
        if asset['id'] not in existing:
            add(conn, 'content_asset', **asset)
            existing.add(asset['id'])


def repair_word_audio(engine, edition, store):
    with mysql_course_database(engine) as conn:
        forms = [dict(row) for row in conn.execute('''
            SELECT f.id AS form_id,f.surface,r.id AS recording_id,r.asset_id,r.metadata_json
            FROM deci_target_form f JOIN deci_learning_target t ON t.id=f.target_id
            LEFT JOIN deci_content_recording r ON r.form_id=f.id AND r.locale='en-US' AND r.pace='natural'
            WHERE t.edition_id=? AND t.kind IN ('vocabulary','phrase')
            ORDER BY f.id,r.id''', (edition,))]
    if not forms:
        raise ValueError(f'No vocabulary forms found for {edition}')
    edits = [row for row in forms if not row['asset_id'] or (
        spoken_text(row['surface']) != row['surface'] and
        json.loads(row['metadata_json']).get('spoken_text') != spoken_text(row['surface']))]
    assets = voice_assets(store, edition, [row['surface'] for row in edits])
    with mysql_course_database(engine, write=True) as conn:
        add_voice_assets(conn, edition, assets)
        for row in edits:
            ident = row['recording_id'] or f'{edition}/practice-word-{digest(row["form_id"].encode())[:32]}'
            meta = encoded({'origin_kind':'synthesized_from_text', 'spoken_text':spoken_text(row['surface'])})
            conn.execute('''INSERT INTO deci_content_recording
                (id,form_id,expression_id,asset_id,locale,pace,metadata_json) VALUES (?,?,NULL,?,'en-US','natural',?)
                ON DUPLICATE KEY UPDATE asset_id=VALUES(asset_id),metadata_json=VALUES(metadata_json)''',
                         (ident, row['form_id'], assets[row['surface']]['id'], meta))
        for row in forms:
            if row['surface'] in VERIFIED_IPA:
                ipa, url = VERIFIED_IPA[row['surface']]
                conn.execute('''INSERT INTO deci_form_phonetic (form_id,locale,notation,variant,ipa,source_url)
                    VALUES (?,'en-US','IPA','default',?,?)
                    ON DUPLICATE KEY UPDATE ipa=VALUES(ipa),source_url=VALUES(source_url)''',
                             (row['form_id'], ipa, url))
    print(f'{edition}: reviewed {len(forms)} word and phrase forms, updated {len(edits)} recordings.', flush=True)


def publish(engine, edition, lines, store):
    with mysql_course_database(engine) as conn:
        pages = {r[0]: (r[1], r[2]) for r in conn.execute('''
            SELECT e.file_page,p.evidence_id,p.text_layer FROM deci_course_source_page p
            JOIN deci_content_evidence e ON e.id=p.evidence_id WHERE p.edition_id=?''', (edition,))}
        edits = read_excerpts(lines, pages)
        words = [word for word in course_words(conn, edition) if not word['asset_id']]
    utterances = list(dict.fromkeys([*(w['line'] for w in words),
                                    *(row['text_en'] for row in edits if row['kind']=='sentence')]))
    print(f'Validated {len(edits)} source excerpts; publishing {len(utterances)} audio clips.', flush=True)
    assets = voice_assets(store, edition, utterances)
    with mysql_course_database(engine, write=True) as conn:
        add_voice_assets(conn, edition, assets)
        for word in {w['form_id']: w for w in words}.values():
            ident = f'{edition}/practice-word-{digest(word["form_id"].encode())[:32]}'
            meta = encoded({'origin_kind':'synthesized_from_text', 'spoken_text':spoken_text(word['line'])})
            conn.execute('''INSERT IGNORE INTO deci_content_recording
                (id,form_id,expression_id,asset_id,locale,pace,metadata_json) VALUES (?,?,NULL,?,'en-US','natural',?)''',
                         (ident, word['form_id'], assets[word['line']]['id'], meta))
        for row in edits:
            ident = f'{edition}/practice-{row["kind"]}-{digest(tokens(row["text_en"]).encode())[:32]}'
            asset = assets.get(row['text_en'])
            conn.execute('''INSERT INTO deci_course_practice_text (id,edition_id,evidence_id,kind,text_en,text_zh,asset_id)
                VALUES (?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE text_zh=VALUES(text_zh),asset_id=VALUES(asset_id)''',
                         (ident, edition, row['evidence_id'], row['kind'], row['text_en'], row['text_zh'], asset['id'] if asset else None))
    print(f'Published resources for {edition}.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('edition')
    parser.add_argument('--oss-config', type=Path, required=True)
    parser.add_argument('--repair-word-audio', action='store_true',
                        help='Fill missing textbook recordings and correct reviewed abbreviations')
    args = parser.parse_args()
    import os
    engine = create_engine(os.environ['DECI_DATABASE_URL'])
    if engine.dialect.name != 'mysql':
        raise ValueError('Course practice publication requires MySQL.')
    try:
        store = CourseOSS(args.oss_config)
        if args.repair_word_audio:
            repair_word_audio(engine, args.edition, store)
        else:
            publish(engine, args.edition, sys.stdin, store)
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()
