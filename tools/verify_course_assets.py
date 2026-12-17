"""Read back the course objects from OSS. No credentials, media or reports are written."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
from pathlib import Path
import sys
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from deci.course_mysql import mysql_course_database
from deci.course_oss import CourseOSS
from tools.import_primary_batch import engine_for


def check_content(raw, mime, size, checksum):
    if len(raw) != size or sha256(raw).hexdigest() != checksum:
        raise ValueError("checksum")
    if mime == 'image/jpeg':
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as image:
            if image.format != 'JPEG':
                raise ValueError("image format")
            image.load()
        return
    if mime != 'audio/wav':
        raise ValueError("unsupported asset")
    with wave.open(io.BytesIO(raw)) as f:
        if f.getsampwidth() != 2 or f.getnchannels()!=1 or f.getframerate()<8000:
            raise ValueError("PCM format")
        frames = f.getnframes()
        samples = f.readframes(frames)
        if frames < f.getframerate() // 10 or len(samples) != 2*frames:
            raise ValueError("audio duration")
        if not any(abs(sample)>100 for sample in memoryview(samples).cast('h')):
            raise ValueError("silent audio")


def inventory(conn, edition=None):
    if conn.execute('SELECT DATABASE()').fetchone()[0] != 'deci':
        raise ValueError('Expected deci')
    sql = """SELECT id,oss_key,mime,byte_length,sha256 FROM deci_content_asset
             WHERE LEFT(oss_key,22)='deci/course-materials/'"""
    if edition:
        sql += " AND edition_id=?"
    assets = list(conn.execute(sql, (edition,) if edition else ()))
    if not assets:
        raise ValueError("No assets in selected catalog")
    return assets


def verify(store, assets, workers=8):
    def read(row):
        ident, key, mime, size, checksum = row
        for attempt in range(3):
            try:
                raw = store.read(key, size)
                check_content(raw, mime, size, checksum)
                return mime, ident, None
            except Exception as exc:
                if attempt == 2:
                    # Do not echo remote exceptions containing signed URLs.
                    error = str(exc) if type(exc) is ValueError and str(exc) in {
                        "checksum", "image format", "unsupported asset", "PCM format",
                        "audio duration", "silent audio"} else type(exc).__name__
                    return mime, ident, error
                time.sleep(0.5 * (attempt+1))

    successes = Counter()
    failures = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i,(mime,ident,error) in enumerate(pool.map(read, assets), 1):
            if error:
                failures.append((ident,error))
            else:
                successes[mime]+=1
            if i%2500==0:
                print(f'{i}/{len(assets)} checked, failures={len(failures)}', flush=True)
    return successes, failures


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mysql-config', type=Path, default=ROOT/'instance/deci.ini')
    p.add_argument('--edition')
    p.add_argument('--workers', type=int, choices=range(1,17), default=8)
    args = p.parse_args()
    engine = engine_for(args.mysql_config)
    try:
        with mysql_course_database(engine) as conn:
            assets = inventory(conn, args.edition)
        successes, failures = verify(CourseOSS(args.mysql_config), assets, args.workers)
        print(dict(successes), 'failures', len(failures))
        for ident, error in failures:
            print(ident, error)
        return int(bool(failures))
    finally:
        engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
