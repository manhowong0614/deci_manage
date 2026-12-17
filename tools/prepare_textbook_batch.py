"""Inventory supplied textbooks and retain page text for source review before import."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re

import pymupdf


def prepare(source, output):
    output.mkdir(parents=True, exist_ok=True)
    seen = set()
    records = []
    excluded = []
    for path in sorted(source.rglob('*.pdf')):
        if '北京版' in path.relative_to(source).parts[:-1]:
            excluded.append(str(path))
            continue
        with path.open('rb') as stream:
            checksum = file_digest(stream, 'sha256').hexdigest()
        if checksum in seen:
            raise ValueError(f'Duplicate PDF content: {path.name}')
        seen.add(checksum)
        folder = output / checksum[:16]
        if (folder/'capture-checked.json').exists():
            raise ValueError(f'Use a new batch directory to preserve reviewed evidence: {folder.name}')
        folder.mkdir(exist_ok=True)
        with pymupdf.open(path) as document:
            pages = []
            for page in document:
                text = page.get_text(sort=True)
                pages.append(dict(file_page=page.number + 1, text=text,
                                  has_english=bool(re.search(r'[A-Za-z]{2}', text)),
                                  has_chinese=bool(re.search(r'[\u3400-\u9fff]', text))))
            candidates = [p['file_page'] for p in pages if re.search(
                r'word\s*(?:list|bank)|vocabulary|词汇表|单词表|词语表|词汇与|词汇索引', p['text'], re.I)]
            document[0].get_pixmap(matrix=pymupdf.Matrix(.75, .75)).save(folder / 'cover.png')
            record = dict(source=str(path), publisher=path.parent.name, sha256=checksum,
                          bytes=path.stat().st_size, pages=len(pages),
                          text_pages=sum(p['has_english'] for p in pages),
                          bilingual_pages=sum(p['has_english'] and p['has_chinese'] for p in pages),
                          glossary_candidates=candidates, review_state='pending',
                          data_dir=folder.name)
            (folder / 'pages.json').write_text(json.dumps(pages, ensure_ascii=False, indent=2), encoding='utf-8')
            (folder / 'pages.txt').write_text('\n\n'.join(
                f'===== PDF PAGE {p["file_page"]} =====\n{p["text"]}' for p in pages), encoding='utf-8')
            (folder / 'source.json').write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
        records.append(record)
        print(f'{path.parent.name}: {len(pages)} pages, {record["text_pages"]} with English', flush=True)
    if not records:
        raise ValueError('No eligible PDFs in source folder')
    result = dict(source=str(source), excluded=excluded, books=records,
                  counts=dict(books=len(records), excluded=len(excluded),
                              pages=sum(r['pages'] for r in records)),
                  imported=0, note='Source intake only; vocabulary and unit mappings require review.')
    (output / 'inventory.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.source, args.output)['counts']))
