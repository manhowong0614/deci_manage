"""Publish source-page previews and covers to private OSS, then bind them in MySQL."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
import json
from pathlib import Path

import pymupdf

from import_primary_batch import engine_for
from deci.course_lab import add,encoded,media_url
from deci.course_mysql import mysql_course_database
from deci.course_oss import CourseOSS,digest


def publish(engine,store,file):
    book=json.loads(file.read_text(encoding='utf-8'));edition=book['edition'];folder=file.parent
    with mysql_course_database(engine) as conn:
        if not conn.execute('SELECT id FROM deci_course_edition WHERE id=?',(edition,)).fetchone():return
    receipt=folder/'page-assets.json'
    if receipt.exists():
        assets=json.loads(receipt.read_text(encoding='utf-8'))
    else:
        path=Path(book['source']['source'])
        with path.open('rb') as stream:
            if file_digest(stream,'sha256').hexdigest()!=book['source_sha256']:raise ValueError('Source PDF changed.')
        def upload(name,no,payload):
            checksum=digest(payload);key=f'deci/course-materials/v1/{edition}/book/{name}-{checksum}.jpg'
            store.put_verified(key,payload,'image/jpeg')
            return dict(id=f'{edition}/{name}',edition_id=edition,kind='image',mime='image/jpeg',sha256=checksum,
                        oss_key=key,byte_length=len(payload),metadata_json=encoded(dict(file_page=no,label='教材原页' if name!='book-cover' else '教材封面')))
        with pymupdf.open(path) as doc,ThreadPoolExecutor(max_workers=8) as pool:
            futures=[]
            for page in doc:
                no=page.number+1;scale=1200/max(page.rect.width,page.rect.height)
                image=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),colorspace=pymupdf.csRGB)
                futures.append(pool.submit(upload,f'book-page-{no:03}',no,image.tobytes('jpeg',jpg_quality=85)))
                if no==1:
                    clip=pymupdf.Rect(page.rect.width*.523,0,page.rect.width,page.rect.height) if page.rect.width>page.rect.height*1.2 else page.rect
                    front=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),clip=clip,colorspace=pymupdf.csRGB)
                    futures.append(pool.submit(upload,'book-cover',1,front.tobytes('jpeg',jpg_quality=88)))
            assets=[future.result() for future in futures]
        receipt.write_text(json.dumps(assets,ensure_ascii=False,indent=2),encoding='utf-8')
    if len(assets)!=book['source']['pages']+1:raise ValueError('Incomplete page images.')
    with mysql_course_database(engine,write=True) as conn:
        existing={r[0]:r[1] for r in conn.execute('SELECT id,sha256 FROM deci_content_asset WHERE edition_id=?',(edition,))}
        for asset in assets:
            if asset['id'] in existing:
                if existing[asset['id']]!=asset['sha256']:raise ValueError('Existing asset differs.')
            else:add(conn,'content_asset',**asset)
        for row in conn.execute('''SELECT e.id,e.file_page,e.locator_json FROM deci_content_evidence e
                                  JOIN deci_course_source_page p ON p.evidence_id=e.id WHERE p.edition_id=?''',(edition,)).fetchall():
            locator=json.loads(row['locator_json']);locator['image']=f'book-page-{row["file_page"]:03}'
            conn.execute('UPDATE deci_content_evidence SET locator_json=? WHERE id=?',(encoded(locator),row['id']))
        manifest=json.loads(conn.execute('SELECT manifest_json FROM deci_course_edition WHERE id=?',(edition,)).fetchone()[0])
        manifest['cover_url']=manifest['route']['cover_url']=media_url(edition+'/book-cover')
        conn.execute('UPDATE deci_course_edition SET manifest_json=? WHERE id=?',(encoded(manifest),edition))
    print(edition+': '+str(len(assets))+' verified page and cover images',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--mysql-config',type=Path,required=True)
    parser.add_argument('--oss-config',type=Path,required=True)
    parser.add_argument('--only',default='')
    args=parser.parse_args();engine=engine_for(args.mysql_config);store=CourseOSS(args.oss_config)
    pymupdf.TOOLS.mupdf_display_errors(False)
    try:
        for file in sorted(args.root.glob('*/capture-checked.json')):
            if args.only and file.parent.name not in args.only.split(','):continue
            publish(engine,store,file)
    finally:engine.dispose()
