"""Publish reviewed PDF excerpts and synthesized practice audio from a TSV stream."""

import argparse
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import wave

from sqlalchemy import create_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import application_database_url
from deci.course_lab import add, encoded
from deci.course_mysql import mysql_course_database
from deci.course_oss import CourseOSS, digest

TITLES = {'mr':'mister', 'mrs':'missus', 'ms':'miz', 'dr':'doctor', 'prof':'professor'}
TITLE = re.compile(r'(?<![\w])(' + '|'.join(TITLES) + r')(?!\w)\.?', re.I)
VERIFIED_IPA = {
    'Mr': ('ˈmɪs.tər', 'https://dictionary.cambridge.org/dictionary/english/mr'),
    'Mr.': ('ˈmɪs.tər', 'https://dictionary.cambridge.org/dictionary/english/mr'),
    'OK': ('ˌoʊˈkeɪ', 'https://dictionary.cambridge.org/pronunciation/english/ok'),
    'am': ('æm', 'https://dictionary.cambridge.org/pronunciation/english/am'),
}


def spoken_text(line):
    if line.replace('’', "'") in ("help sb to one's feet", "help sb. to one's feet"):
        return 'help somebody to their feet'
    if line == 'the OB-GYN department':
        return 'the O B G Y N department'
    line = re.sub(r'\bsb\.?\s*/\s*sth\.?', 'somebody or something', line)
    def expand(match):
        # PDF text layers sometimes omit the space after the abbreviation dot.
        separator = ' ' if match.end() < len(line) and line[match.end()].isalnum() else ''
        return TITLES[match[1].lower()] + separator
    expanded = TITLE.sub(expand, line)
    # Read author initials as letters without introducing two sentence pauses.
    expanded = re.sub(r'\b([A-Z])\.\s*([A-Z])\.\s+(?=[A-Z][a-z])', r'\1 \2 ', expanded)
    expanded = re.sub(r'\b(?:sb|smb)\b\.?', 'somebody', expanded, flags=re.I)
    expanded = re.sub(r'\b(?:sth|smth)\b\.?', 'something', expanded, flags=re.I)
    expanded = re.sub(r'\b(?:TV|IT|PE|UK|USA|US|USSR|UN|AI|IQ|EQ|CD|DVD|CCTV|AM|PM|ICT|CPR|DDT|LED|BCE|CE|CV|IV|PLA|PUMC|SF)\b',
                      lambda match: ' '.join(match[0]), expanded)
    expanded = re.sub(r'\b([ap])\.m\.', lambda match: match[1].upper()+' M', expanded, flags=re.I)
    expanded = re.sub(r'\bSt\.?\s+(?=[A-Z])', 'Saint ', expanded)
    return re.sub(r'\bOK\b', 'okay', expanded)


def textbook_utterance(surface):
    """Choose a complete spoken form for a printed glossary pattern."""
    overrides = {
        'absorbed in sth/sb': 'absorbed in something or somebody',
        'goodbye / bye': 'goodbye, or bye',
        'Good morning!/Morning!': 'Good morning! Morning!',
        'Hello!/Hi!': 'Hello! Hi!',
        "I'm good./I'm fine.": "I'm good. I'm fine.",
        "My name is ... /My name's ...": "My name is, or my name's",
        'half past one / two...': 'half past one, or half past two',
        'the North/South Pole': 'the North Pole, or the South Pole',
        'switch off/on': 'switch off, or switch on',
        'face up/down': 'face up, or face down',
        'commit oneself to (sth/doing sth/do sth)': 'commit oneself to something',
        'dress (sb) up': 'dress somebody up',
        'keep (...) in mind': 'keep something in mind',
        'take (...) for granted': 'take something for granted',
        'compare ... with/to ...': 'compare something with something, or compare something to something',
        'regard ... as ...': 'regard somebody as something',
        'range from ... to ...': 'range from something to something',
        'prefer ... to ...': 'prefer something to something',
        'cut ... out': 'cut something out',
        'even if/though': 'even if',
        'good/bad-tempered': 'good-tempered, or bad-tempered',
        'in good / bad shape': 'in good shape, or in bad shape',
        'scare sb / sth away': 'scare somebody away, or scare something away',
        'set sb / sth apart': 'set somebody apart, or set something apart',
        'not ... anymore': 'not, anymore',
        'devote ... to': 'devote something to',
        'have ... in mind': 'have something in mind',
        'take ... for granted': 'take something for granted',
        '2D (2-dimensional)': 'two D, two-dimensional',
        'VR': 'V R', 'AR': 'A R',
        'MR (mixed reality)': 'M R, mixed reality',
        'PhD (Doctor of Philosophy)': 'P H D, Doctor of Philosophy',
        'BBQ': 'barbecue', 'AD': 'A D', 'vol.': 'volume',
        'regard ... as': 'regard somebody as something',
        'take ... into account': 'take something into account',
        'bring ... into focus': 'bring something into focus',
        'set ... in motion': 'set something in motion',
        'bring ... under control': 'bring something under control',
        'reject ... out of hand': 'reject something out of hand',
        'come between ... and ...': 'come between two people',
        'in the short/long term': 'in the short term, or in the long term',
        "knock sb. off one's feet": 'knock somebody off their feet',
        'Voyager 1': 'Voyager One', 'Sputnik 1': 'Sputnik One', 'Soyuz 11': 'Soyuz Eleven',
        'km': 'kilometre', 'kg': 'kilogram', 'cm': 'centimetre',
    }
    text = surface.replace('…', '...').replace('’', "'")
    if text in overrides:
        return spoken_text(overrides[text])
    text = re.sub(r'\bsb\.?\s*/\s*sth\.?', 'somebody or something', text)
    text = re.sub(r'\((?:especially\s+)?(?:US|NAmE|BrE)\s+[^)]+\)', '', text)
    # Alternate spellings and parenthetical expansions are kept in the glossary, not the audio.
    text = re.sub(r'(?<=\w) \((?:[A-Z][A-Za-z ]+|disc)\)$', '', text)
    text = re.sub(r'(?<=\w)/[A-Za-z]+(?:-[A-Za-z]+)?', '', text)
    text = re.sub(r'[()]', '', text)
    text = re.sub(r'\.{3,}', ' ', text)
    text = text.replace(' & ', ' and ')
    return spoken_text(' '.join(text.split()))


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


def voice_assets(store, edition, lines, *, render_text=spoken_text):
    speech = {line:render_text(line) for line in lines}
    unique = list(dict.fromkeys(speech.values()))
    if not unique:
        return {}
    windows_payloads = {}
    if sys.platform == 'win32':
        with TemporaryDirectory(prefix='deci-voice-plan-') as temp:
            plan = Path(temp) / 'plan.json'
            plan.write_text(json.dumps([dict(id=str(i), text=line) for i,line in enumerate(unique)]), encoding='utf-8')
            rendered = subprocess.run(['powershell.exe', '-NoProfile', '-File',
                                      str(Path(__file__).with_name('course_voice.ps1')), '-Plan', str(plan)],
                                     check=True, capture_output=True, encoding='utf-8')
            for line in rendered.stdout.splitlines():
                row = json.loads(line)
                # SetOutputToAudioStream returns 16 kHz, mono, 16-bit PCM without a RIFF header.
                pcm = b64decode(row['audio'])
                if len(pcm) < 1600 or len(pcm) % 2:
                    raise ValueError('The speech renderer returned invalid PCM.')
                buffer = io.BytesIO()
                with wave.open(buffer, 'wb') as output:
                    output.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
                    output.writeframes(pcm)
                windows_payloads[unique[int(row['id'])]] = buffer.getvalue()
            if set(windows_payloads) != set(unique):
                raise ValueError('The Windows speech renderer omitted an utterance.')

    def publish(utterance):
        if sys.platform == 'win32':
            payload = windows_payloads[utterance]
        else:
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
                                                                                  'voice': 'Microsoft Zira Desktop' if sys.platform == 'win32' else 'Samantha', 'locale': 'en-US',
                                                                                  'spoken_text': utterance}))

    with ThreadPoolExecutor(max_workers=8) as pool:
        recordings = dict(zip(unique, pool.map(publish, unique)))
    return {line:recordings[utterance] for line, utterance in speech.items()}


def add_voice_assets(conn, edition, assets):
    existing = {row[0] for row in conn.execute('SELECT id FROM deci_content_asset WHERE edition_id=?', (edition,))}
    for asset in assets.values():
        if asset['id'] not in existing:
            add(conn, 'content_asset', **asset)
            existing.add(asset['id'])


def repair_word_audio(engine, edition, store, *, render_text=textbook_utterance):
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
        json.loads(row['metadata_json'] or '{}').get('spoken_text') != render_text(row['surface']))]
    assets = voice_assets(store, edition, [row['surface'] for row in edits], render_text=render_text)
    with mysql_course_database(engine, write=True) as conn:
        add_voice_assets(conn, edition, assets)
        for row in edits:
            ident = row['recording_id'] or f'{edition}/practice-word-{digest(row["form_id"].encode())[:32]}'
            meta = encoded({'origin_kind':'synthesized_from_text', 'spoken_text':render_text(row['surface'])})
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
        from deci.phonics_store import sync_edition
        sync_edition(conn,edition)
    print(f'{edition}: reviewed {len(forms)} word and phrase forms, updated {len(edits)} recordings.', flush=True)


def publish(engine, edition, lines, store):
    with mysql_course_database(engine) as conn:
        pages = {r[0]: (r[1], r[2]) for r in conn.execute('''
            SELECT e.file_page,p.evidence_id,p.text_layer FROM deci_course_source_page p
            JOIN deci_content_evidence e ON e.id=p.evidence_id WHERE p.edition_id=?''', (edition,))}
        edits = read_excerpts(lines, pages)
        # Drafts without audio are deliberately absent from the student word pool.
        words = list(conn.execute('''SELECT f.id AS form_id,f.surface AS line
            FROM deci_target_form f JOIN deci_learning_target t ON t.id=f.target_id
            WHERE t.edition_id=? AND f.kind='head' AND t.kind IN ('vocabulary','phrase')
            AND NOT EXISTS (SELECT 1 FROM deci_content_recording r
                            WHERE r.form_id=f.id AND r.pace='natural')''', (edition,)))
    utterances = list(dict.fromkeys([*(w['line'] for w in words),
                                    *(row['text_en'] for row in edits)]))
    print(f'Validated {len(edits)} source excerpts; publishing {len(utterances)} audio clips.', flush=True)
    forms = {w['line'] for w in words}
    assets = voice_assets(store, edition, utterances,
                          render_text=lambda line: textbook_utterance(line) if line in forms else spoken_text(line))
    with mysql_course_database(engine, write=True) as conn:
        add_voice_assets(conn, edition, assets)
        for word in {w['form_id']: w for w in words}.values():
            ident = f'{edition}/practice-word-{digest(word["form_id"].encode())[:32]}'
            meta = encoded({'origin_kind':'synthesized_from_text', 'spoken_text':textbook_utterance(word['line'])})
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
    engine = create_engine(application_database_url(os.environ['DECI_DATABASE_URL']))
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
