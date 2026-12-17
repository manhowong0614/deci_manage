"""Add the captured Beijing Grade 3A contents to the isolated course lab only."""

from collections import Counter
import json
from pathlib import Path
import time

import click

from .course_lab import EDITION, add, conn_for, encoded, lab_file
from .challenge_bank import validate_form
from .challenge_progress import board_pool

SCHEMA = Path(__file__).with_name("course_book_schema.sql")


def ready_item(head, gloss):
    return dict(game="R01", difficulty="normal", variant_key="grade3a-word-match",
                face={"prompt": "找出一个英文和它的中文意思。",
                      "cards": [{"id": "en", "label": head}, {"id": "zh", "label": gloss}], "dimension": "meaning"},
                answer={"pair": ["en", "zh"]}, feedback=f"{head} · {gloss}")


def import_book(db_file, capture, phase):
    path = lab_file(db_file)
    if not path.is_file() or phase not in ("unit1", "all"):
        raise ValueError("An existing course lab and a valid import phase are required.")
    data = json.loads(Path(capture).read_text(encoding="utf-8"))
    if (data["edition_key"] != EDITION or len(data["words"]) != 160 or len(data["lessons"]) != 28
        or len(data["pages"]) != 77 or len(data["units"]) != 8):
        raise ValueError("Invalid or incomplete capture for this edition.")
    conn = conn_for(path)
    try:
        source = conn.execute("SELECT id FROM deci_content_source WHERE edition_id=? AND file_sha256=?",
                              (EDITION, data["source_sha256"])).fetchone()
        if source is None:
            raise ValueError("Capture PDF is not the same source as the existing first lesson.")
        source = source[0]
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(SCHEMA.read_text(encoding="utf-8"))
        if phase == "all" and conn.execute("SELECT count(*) FROM deci_material_release WHERE lesson_id LIKE ? AND state='local_preview' AND game_code='R01'",
                                            (f"{EDITION}/u01-l%",)).fetchone()[0] != 4:
            raise ValueError("Complete and test the four Unit 1 lessons before the full-book import.")

        def key(value):
            return f"{EDITION}/{value}"

        def insert(table, id_, **fields):
            prior = conn.execute(f"SELECT * FROM deci_{table} WHERE id=?", (id_,)).fetchone()
            if prior is None:
                add(conn, table, id=id_, **fields)
            elif any(prior[col] != value for col,value in fields.items()):
                raise ValueError(f"Existing {table} content differs; will not overwrite {id_}.")

        def evidence(name, pdf_page, printed_page, **locator):
            ref = key(name)
            insert("content_evidence", ref, source_id=source, file_page=pdf_page,
                   printed_label=str(printed_page) if printed_page is not None else None, locator_json=encoded(locator))
            return ref

        units = {u["no"]:key(f"u{u['no']:02}") for u in data["units"] if phase=="all" or u["no"]==1}
        for u in data["units"]:
            if u["no"] not in units or u["no"]==1:
                continue  # Keep the validated pilot unit unchanged.
            uid = units[u["no"]]
            ref = evidence(f"unit-{u['no']:02}-toc",u["toc_file_page"],None,title=u["title"], printed_target=u["printed_page"])
            insert("course_unit",uid, edition_id=EDITION,unit_no=u["no"],title=u["title"],evidence_id=ref)

        lessons = {r["no"]: key(f"u{r['unit_no']:02}-l{r['no']:02}") for r in data["lessons"] if r["unit_no"] in units}
        source_counts = Counter(row["lesson_no"] for row in data["words"] if row["lesson_no"] in lessons)
        for lesson in data["lessons"]:
            n=lesson["no"]
            if n not in lessons or n==1:
                continue  # Do not overwrite Lesson 1, its recording assets, or its six training cards.
            ref = evidence(f"lesson-{n:02}-first-page",lesson["printed_page"]+7,lesson["printed_page"],title=lesson["title"])
            insert("course_lesson", lessons[n],unit_id=units[lesson["unit_no"]],lesson_no=n,title=lesson["title"],evidence_id=ref)

        stats = Counter()
        for row in data["words"]:
            n=row["lesson_no"]
            if n not in lessons:
                continue
            stats[n]+=1
            if n==1:
                continue  # Existing first-lesson glossary and alternate forms are already normalized.
            ordinal=stats[n]
            stem=f"gloss-l{n:02}-w{ordinal:02}"
            tid=key(stem)
            ref=evidence(stem+"-source",row["glossary_page"],row["glossary_page"]-7,
                         column=row["column"],text=row["term"],index_file_page=row["index_page"],indexed_lesson=n)
            head,*variants=row["forms"]
            insert("learning_target",tid,edition_id=EDITION,kind="phrase" if " " in head else "vocabulary",display_text=row["term"],evidence_id=ref)
            for idx,word in enumerate((head,*variants)):
                insert("target_form",key(f"{stem}-form-{idx+1}"),target_id=tid,surface=word,kind="head" if idx==0 else "variant")
            sid=key(stem+"-sense")
            insert("target_sense",sid,target_id=tid,order_no=1,meaning_zh=row["zh"],evidence_id=ref)
            lt=key(stem+"-lesson")
            insert("lesson_target",lt,lesson_id=lessons[n],target_id=tid,sense_id=sid,order_no=ordinal,role="core")
            if n in (2,3,4):
                item=ready_item(head,row["zh"])
                validate_form(item)
                insert("game_item",key(stem+"-r01"), lesson_target_id=lt,expression_id=None,game_code="R01",
                       variant=item["variant_key"],training_category="recognize",difficulty=item["difficulty"],
                       face_json=encoded(item["face"]),metadata_json=encoded(dict(origin="textbook_glossary",local_preview=True)))
                conn.execute("INSERT OR IGNORE INTO deci_game_item_solution(item_id,scoring_version,answer_json,feedback) VALUES (?,?,?,?)",
                             (key(stem+"-r01"),"deci-1-rules",encoded(item["answer"]),item["feedback"]))

        for n in (2,3,4):
            pairs = conn.execute("""SELECT i.id,i.face_json FROM deci_game_item i JOIN deci_lesson_target t ON t.id=i.lesson_target_id
                                   WHERE t.lesson_id=? AND i.game_code='R01'""",(lessons[n],)).fetchall()
            if len(pairs)!=source_counts[n] or len(board_pool({r['id']:{"face":json.loads(r['face_json'])} for r in pairs}))!=len(pairs):
                raise ValueError(f"Lesson {n} has an ambiguous or incomplete board.")
            release=key(f"r01-lesson-{n:02}-local-1")
            conn.execute("INSERT OR IGNORE INTO deci_material_release VALUES (?,?,?,?,?)",
                         (release,lessons[n],"local_preview","R01",int(time.time())))
            conn.executemany("INSERT OR IGNORE INTO deci_material_release_item VALUES (?,?)",[(release,r['id']) for r in pairs])

        for page in data["pages"]:
            if page["unit_no"] not in units:
                continue
            loc=evidence(f"book-text-page-{page['file_page']:02}",page["file_page"],page["printed_page"],
                         unit_no=page["unit_no"],lesson_no=page["lesson_no"], capture_method="pdf_text_layer")
            conn.execute("""INSERT OR IGNORE INTO deci_course_page_capture
                (evidence_id,unit_id,lesson_id,capture_kind,text_layer,review_state,original_audio_state) VALUES (?,?,?,?,?,?,?)""",
                (loc,units[page["unit_no"]],lessons.get(page["lesson_no"]),page["kind"],page["text"],page["review_state"],"not_supplied"))
        from .phonics_store import sync_edition
        sync_edition(conn, EDITION)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Capture import violates a course-library foreign key.")
        conn.commit()
        return dict(units=len(units),lessons=len(lessons),words=sum(source_counts.values()),
                    lesson_pages=conn.execute("SELECT count(*) FROM deci_course_page_capture WHERE lesson_id IS NOT NULL").fetchone()[0],
                    supplemental_pages=conn.execute("SELECT count(*) FROM deci_course_page_capture WHERE lesson_id IS NULL").fetchone()[0],
                    open_match_lessons=4)
    finally:
        conn.close()


@click.command("course-lab-import-book")
@click.option("--db-file", type=click.Path(path_type=Path), required=True)
@click.option("--capture", type=click.Path(exists=True,path_type=Path), required=True)
@click.option("--phase",type=click.Choice(("unit1","all")),required=True)
def import_book_command(db_file,capture,phase):
    """Import reconciled book captures without touching the legacy database."""
    click.echo(encoded(import_book(db_file,capture,phase)))
