"""Cache OCR with page coordinates for scanned textbook TOCs and appendices."""

import argparse
import re
import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pymupdf
from rapidocr_onnxruntime import RapidOCR


def run(root):
    pymupdf.TOOLS.mupdf_display_errors(False)
    engine = RapidOCR(intra_op_num_threads=4, inter_op_num_threads=1)
    for source in sorted(root.glob('*/source.json')):
        book = json.loads(source.read_text(encoding='utf-8'))
        if book['text_pages'] > 10 and book['publisher'] not in ('沪教版', '川教版', '科普版'):
            continue
        with pymupdf.open(book['source']) as doc:
            numbers = sorted({5,6} | set(range(max(1,len(doc)-12),len(doc))))
            if source.parent.name=='73654052b90d7936':numbers=sorted(set(numbers)|set(range(87,95)))
            for no in numbers:
                target = source.parent / f'ocr-{no:03}.json'
                if target.exists():
                    continue
                page = doc[no-1]
                pix = page.get_pixmap(matrix=pymupdf.Matrix(1600/page.rect.width,1600/page.rect.width), colorspace=pymupdf.csRGB)
                result, _ = engine(np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height,pix.width,3))
                target.write_text(json.dumps(dict(file_page=no,width=pix.width,height=pix.height,lines=result or []),ensure_ascii=False),encoding='utf-8')
            print(source.parent.name+' OCR complete',flush=True)


_OCR = None


def scan_source(args):
    """Retain OCR boxes alongside native text. Recognition never constitutes approval."""
    global _OCR
    if _OCR is None:
        _OCR = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
    folder, meta = args
    from tools.intake_textbooks import checksum, save, ocr_pages
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    if checksum(Path(meta['source'])) != meta['sha256'] or checksum(folder/'pages.json') != meta['pages_sha256']:
        raise ValueError(f"PDF or text mismatch in {folder.name}")
    pages = json.loads((folder/'pages.json').read_bytes())
    wanted = ocr_pages(pages, meta)
    wanted.sort(key=lambda n: (not (n <= 6 or n >= len(pages)-18), -n))
    with pymupdf.open(meta['source']) as book:
        for number in wanted:
            dest = folder / f'ocr-{number:03}.json'
            if dest.exists():
                row = json.loads(dest.read_bytes())
                if row['file_page'] != number or row.get('source') != meta['sha256']:
                    raise ValueError('Stale OCR')
                continue
            page = book[number-1]
            width = 1650 if number > len(book)*.70 else 1280
            scale = width / page.rect.width
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale,scale), colorspace=pymupdf.csRGB,alpha=False)
            image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height,pix.width,3)
            lines, _ = _OCR(image)
            save(dest, dict(file_page=number,source=meta['sha256'],width=pix.width,height=pix.height,
                            lines=lines or [],engine='RapidOCR',review_state='pending'))
    save(folder/'ocr-index.json',dict(source=meta['sha256'],pages=sorted(wanted)))
    return len(wanted)


def scan_batch(root, workers):
    from concurrent.futures import ProcessPoolExecutor, as_completed
    entries = json.loads((root/'inventory.json').read_bytes())['books']
    jobs = sorted(((root/r['data_dir'],r) for r in entries),
                  key=lambda x: x[1]['text_pages']-x[1]['pages'])
    total = 0
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(scan_source, job) for job in jobs]
        for number, future in enumerate(as_completed(futures),1):
            total += future.result()
            if number % 10 == 0 or number == len(jobs):
                print(number,'books',total,'OCR pages',flush=True)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--intake-workers', type=int, default=0)
    args = parser.parse_args()
    if args.intake_workers:
        scan_batch(args.root,args.intake_workers)
    else:
        run(args.root)
