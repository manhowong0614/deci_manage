"""Export official textbook rows and textbook-sense-matched dictionary readings."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app  # noqa: E402
from deci.challenge_bank import normalize  # noqa: E402
from deci.challenge_textbooks import decode, gloss_parts, source_rows  # noqa: E402
from ext import db  # noqa: E402


def extract():
    books, units = source_rows()
    official = [row for group in units.values() for row in group]
    wanted = {normalize(row["headword"]) for row in official}
    references = defaultdict(dict)
    for head, identifier, us, uk, zh in db.session.execute(text("""
        SELECT w.headword,w.word_id,w.phonetic_us,w.phonetic_uk,t.gloss_zh
        FROM deci_vocab_word w JOIN deci_vocab_translation t ON t.word_slug=w.word_slug
        ORDER BY w.word_id,t.translation_id
    """)):
        head = normalize(head)
        if head in wanted and (us or uk):
            item = references[head].setdefault(identifier, dict(us=us, uk=uk, senses=set()))
            item["senses"].update(gloss_parts(zh))
    entries = []
    for row in official:
        values = {k: row[k] for k in ("entry_id", "book_id", "unit_id", "headword", "gloss_zh", "pos")}
        card = decode(row["card"], {})
        values["pronunciations"] = card.get("pronunciations", []) if isinstance(card, dict) else []
        senses = set(gloss_parts(row["gloss_zh"]))
        pronunciations, related = set(), []
        for identifier, item in references.get(normalize(row["headword"]), {}).items():
            pair = item["us"], item["uk"]
            if senses & item["senses"] and pair not in pronunciations:
                pronunciations.add(pair)
                related.append(dict(id=identifier, us=pair[0], uk=pair[1]))
        values["related"] = related
        entries.append(values)
    return books, units, entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with create_app().app_context():
        if db.engine.dialect.name != "mysql":
            raise SystemExit("教材发音导出需连接实际 MySQL 教材库")
        books, units, entries = extract()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(entries, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(books)} 册 · {len(units)} 单元 · {len(entries)} 词条")


if __name__ == "__main__":
    main()
