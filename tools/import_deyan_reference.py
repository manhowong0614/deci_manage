"""Import the reference design, icons and media without replacing the school learning client.

Run only when deliberately re-importing the design; normal startup never reads
the source HTML. Text and scripts are extracted as data, not executed here.
"""
from pathlib import Path
import argparse
import base64
import json
import re


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    html = args.source.read_text(encoding='utf-8')
    root = Path(__file__).resolve().parents[1]
    target = root / 'static/deyan'
    target.mkdir(parents=True, exist_ok=True)
    styles = re.findall(r'<style[^>]*>(.*?)</style>', html, re.S)
    scripts = re.findall(r'<script([^>]*)>(.*?)</script>', html, re.S)
    assert len(scripts) == 4, 'Reference structure changed; review before import.'
    (target / 'deyan.css').write_text('\n'.join(styles), encoding='utf-8')
    data = scripts[0][1]
    icons = data[:data.index('listening:')].rstrip().removesuffix(',')
    (target / 'course-data.js').write_text(icons+'\n};\n', encoding='utf-8')
    archive = root / 'deyan/archive'
    media = root / 'deyan/media'
    archive.mkdir(exist_ok=True)
    media.mkdir(exist_ok=True)
    for attrs, content in scripts:
        if 'application/json' not in attrs:
            continue
        name = re.search(r'id="([^"]+)"', attrs).group(1)
        if name not in {'deyan-listening-clips', 'deyan-course-banks'}:
            continue
        records = json.loads(content)
        (archive / (name+'.json')).write_text(json.dumps(records, ensure_ascii=False), encoding='utf-8')
        if name == 'deyan-listening-clips':
            (media / 'school-book-club.mp3').write_bytes(base64.b64decode(records[25]))
    print('Imported reference styles, icons and school audio.')


if __name__ == '__main__':
    main()
