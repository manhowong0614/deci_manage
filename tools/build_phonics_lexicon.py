"""Build the offline single-reading index using the project's CMUdict snapshot."""

import gzip
import json
from pathlib import Path
from shutil import copyfile

from deci.american_pronunciations import KEY, documented_american


def build(source, output):
    heads = set()
    with source.open(encoding="utf-8") as lines:
        for line in lines:
            if line.strip() and (match := KEY.fullmatch(line.split()[0])):
                heads.add(match[1])
    data = documented_american(source, heads)
    # Preserve the distinction between an unknown and an ambiguous spelling.
    raw = json.dumps({w: data.get(w) for w in sorted(heads)}, ensure_ascii=False, separators=(",", ":"))
    (output / "phonics_cmu.json.gz").write_bytes(gzip.compress(raw.encode(), mtime=0))
    copyfile(source.with_name("cmudict.LICENSE"), output / "cmudict.LICENSE")


if __name__ == "__main__":
    build(Path(".tools/cmudict.dict"), Path("deci"))
