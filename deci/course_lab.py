"""Isolated local curriculum pilot. Never binds to the legacy Deci database."""

from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from random import SystemRandom
import re
from secrets import token_urlsafe
import sqlite3
import time

import click
from flask import Blueprint, current_app, jsonify, request, send_file
from flask.cli import with_appcontext
from .course_oss import oss_transport

preview = Blueprint("course_lab", __name__, url_prefix="/deci/v1/course-preview")
SCHEMA = Path(__file__).with_name("course_lab_schema.sql")
EDITION = "bjpress-en-grade3a-2024-ed1"
KEY = re.compile(r"[A-Za-z0-9_-]{16,96}\Z")
MAX_AGE = 7 * 86400
MAX_ATTEMPTS = 120
SOUNDS = ("music", "correct", "incorrect", "clear")


def encoded(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(raw):
    return sha256(raw).hexdigest()


def conn_for(path):
    conn = sqlite3.connect(path, timeout=8)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def lab_file(path):
    p = Path(path).resolve()
    if p.name != "deci-course-lab.sqlite3":
        raise ValueError("The local-course database must be named deci-course-lab.sqlite3.")
    return p


def write(conn, name, row):
    keys = list(row)
    marks = ",".join("?" for _ in keys)
    cols = ",".join(f"`{k}`" for k in keys)
    conn.execute(f"INSERT INTO `{name}` ({cols}) VALUES ({marks})", [row[k] for k in keys])


def add(conn, name, **row):
    write(conn, "deci_" + name, row)


def asset_links(bundle, sample):
    manifest = json.loads((bundle / "oss-manifest.json").read_text(encoding="utf-8"))
    links = manifest["objects"]
    if manifest["visibility"] != "private" or set(links) != {a["key"] for a in sample["assets"]} | {f"fx-{s}" for s in SOUNDS}:
        raise ValueError("Incomplete private OSS manifest.")
    for key, a in links.items():
        exp = "deci/game-assets/v1/word-match/audio/" if key.startswith("fx-") else f"deci/course-materials/v1/{EDITION}/unit-01/"
        if (not a["oss_key"].startswith(exp) or not re.fullmatch(r"[a-zA-Z0-9./_-]+", a["oss_key"])
            or ".." in a["oss_key"] or not re.fullmatch(r"[0-9a-f]{64}", a["sha256"])
            or not 1 <= a["byte_length"] <= 2 * 1024 * 1024 or a["mime"] not in ("image/jpeg", "audio/wav")):
            raise ValueError(f"Invalid OSS asset metadata: {key}")
    for row in sample["assets"]:
        if links[row["key"]]["sha256"] != row["sha256"]:
            raise ValueError(f"Asset hash mismatch: {row['key']}")
    return links


def add_sounds(conn, links):
    for role in SOUNDS:
        aid = f"fx-{role}"
        add(conn, "content_asset", id=f"{EDITION}/{aid}", edition_id=EDITION, kind="audio",
            metadata_json=encoded(dict(key=aid, usage="word_match", origin_kind="original_synthesis")), **links[aid])


def move_media_to_oss(conn, links):
    """Replace v1 blobs with previously verified OSS references. Caller owns the write transaction."""
    conn.execute("ALTER TABLE deci_content_asset ADD COLUMN oss_key TEXT NOT NULL DEFAULT ''")
    conn.execute("ALTER TABLE deci_content_asset ADD COLUMN byte_length INTEGER NOT NULL DEFAULT 1 CHECK(byte_length > 0)")
    for row in conn.execute("SELECT id,sha256,length(payload) AS n FROM deci_content_asset").fetchall():
        asset = links[row["id"].rsplit("/", 1)[-1]]
        if (row["sha256"], row["n"]) != (asset["sha256"], asset["byte_length"]):
            raise ValueError("Local bytes and OSS manifest differ; migration aborted.")
        conn.execute("UPDATE deci_content_asset SET oss_key=?,byte_length=? WHERE id=?",
                     (asset["oss_key"], asset["byte_length"], row["id"]))
    conn.execute("CREATE UNIQUE INDEX ux_course_asset_oss_key ON deci_content_asset(oss_key)")
    conn.execute("ALTER TABLE deci_content_asset DROP COLUMN payload")
    add_sounds(conn, links)
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Course asset migration violates a foreign key.")
    conn.execute("PRAGMA user_version = 2")


def read_lesson_package(bundle):
    """Verify the first-lesson source before opening a write transaction."""
    from .challenge_bank import validate_form
    from .challenge_progress import board_pool

    bundle = Path(bundle).resolve()
    raw = (bundle / "lesson1-authoring-sample.json").read_bytes()
    phones = (bundle / "phonetics.json").read_bytes()
    sample, phonetics = json.loads(raw), json.loads(phones)
    if sample["edition"]["key"] != EDITION or sample["public_release"] is not False:
        raise ValueError("Expected the local first-lesson authoring package.")
    assets = asset_links(bundle, sample)
    fingerprints = digest(raw + b"\0" + phones)
    pairs = {}
    for row in sample["items"]:
        if row["game"] == "R01":
            form = {**row, "answer": row["solution"]["answer"], "feedback": row["solution"]["feedback"]}
            validate_form(form)
            if row["lesson_target_key"] in pairs:
                raise ValueError("Multiple cards for the same learning target.")
            pairs[row["lesson_target_key"]] = form
    core = {row["key"] for row in sample["lesson_targets"] if row["teaching_role"] == "core"
            and row["target_key"].startswith("v-")}
    if set(pairs) != core or len(core) != 6 or len(board_pool(pairs)) != len(pairs):
        raise ValueError("The first lesson must supply six unambiguous vocabulary pairs.")

    if any(row["state"] != "development_only" for row in sample["covers"]):
        raise ValueError("Only development covers are allowed in the pilot.")
    return sample, phonetics, assets, fingerprints


def lesson_key(value):
    return f"{EDITION}/{value}" if value is not None else None


def lesson_import_counts(conn):
    tables = ("course_lesson", "lesson_target", "form_phonetic", "content_asset", "game_item", "material_release_item")
    return {name: conn.execute(f"SELECT count(*) FROM deci_{name}").fetchone()[0] for name in tables}


def import_lesson(path, bundle):
    """Seed this explicitly staged edition, preserving an existing same-hash import."""
    path = lab_file(path)
    sample, phonetics, assets, fingerprints = read_lesson_package(bundle)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = conn_for(path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1, 2) or (version == 0 and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone()):
            raise ValueError("Refusing to change a database that is not a fresh course lab or a known version.")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA secure_delete = ON")
        if version == 0:
            conn.executescript(SCHEMA.read_text(encoding="utf-8"))
        conn.execute("BEGIN IMMEDIATE")
        prior = conn.execute("SELECT package_sha256 FROM deci_course_edition WHERE id=?", (EDITION,)).fetchone()
        if prior:
            if prior[0] != fingerprints:
                raise ValueError("A different package already occupies this edition. Do not overwrite a live practice release.")
            if version == 1:
                move_media_to_oss(conn, assets)
            elif version == 2:
                for role in SOUNDS:
                    link = assets[f"fx-{role}"]
                    conn.execute("UPDATE deci_content_asset SET oss_key=?,sha256=?,byte_length=?,mime=? WHERE id=? AND sha256<>?",
                                 (link["oss_key"], link["sha256"], link["byte_length"], link["mime"],
                                  f"{EDITION}/fx-{role}", link["sha256"]))
        else:
            if version == 1:
                move_media_to_oss(conn, assets)
            _seed(conn, sample, phonetics, assets, fingerprints, lesson_key)
        from .phonics_store import sync_edition
        sync_edition(conn, EDITION)
        conn.commit()
        if version == 1:
            conn.execute("VACUUM")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return lesson_import_counts(conn)
    finally:
        conn.close()


def _seed(conn, sample, phonetics, assets, fingerprints, key):
    edition, unit, lesson = (sample[n] for n in ("edition", "unit", "lesson"))
    add(conn, "course_edition", id=EDITION, title=edition["title"], isbn=edition["isbn"],
        package_sha256=fingerprints, manifest_json=encoded(sample))
    for row in sample["sources"]:
        add(conn, "content_source", id=key(row["key"]), edition_id=EDITION, file_sha256=row["file_sha256"], metadata_json=encoded(row))
    for row in sample["evidence"]:
        add(conn, "content_evidence", id=key(row["key"]), source_id=key(row["source_key"]), file_page=row["file_page"],
            printed_label=row["printed_label"], locator_json=encoded(row))
    for name, row, parent in [("course_unit", unit, {"edition_id": EDITION, "unit_no": unit["unit_no"]}),
                              ("course_lesson", lesson, {"unit_id": key(unit["key"]), "lesson_no": lesson["lesson_no"]})]:
        add(conn, name, id=key(row["key"]), title=row["title"], evidence_id=key(row["evidence_key"]), **parent)
    for row in sample["targets"]:
        tid = key(row["key"])
        add(conn, "learning_target", id=tid, edition_id=EDITION, kind=row["target_kind"], display_text=row["display_text"],
            evidence_id=key(row["evidence_key"]))
        for form in row["forms"]:
            add(conn, "target_form", id=f"{tid}:{form['surface']}", target_id=tid, surface=form["surface"], kind=form["form_kind"])
        for sense in row["senses"]:
            add(conn, "target_sense", id=key(sense["key"]), target_id=tid, order_no=sense["sense_order"], meaning_zh=sense["meaning_zh"],
                evidence_id=key(sense["evidence_key"]))
    for row in phonetics["entries"]:
        add(conn, "form_phonetic", form_id=key(f"{row['target']}:{row['surface']}"), locale=phonetics["locale"],
            notation=phonetics["notation"], ipa=row["ipa"], variant=row.get("variant", "default"), source_url=row["source"])
    for row in sample["lesson_targets"]:
        add(conn, "lesson_target", id=key(row["key"]), lesson_id=key(row["lesson_key"]), target_id=key(row["target_key"]),
            sense_id=key(row["sense_key"]), order_no=row["lesson_order"], role=row["teaching_role"])
    for row in sample["lesson_blocks"]:
        add(conn, "lesson_block", id=key(row["key"]), lesson_id=key(row["lesson_key"]), order_no=row["block_order"],
            content_json=encoded(row), evidence_id=key(row["evidence_key"]))
    for row in sample["assets"]:
        add(conn, "content_asset", id=key(row["key"]), edition_id=EDITION, kind=row["kind"],
            metadata_json=encoded(row), **assets[row["key"]])
    add_sounds(conn, assets)
    for row in sample["covers"]:
        add(conn, "course_cover", id=key(row["key"]), asset_id=key(row["asset_key"]), alt=row["alt_text"],
            unit_id=key(row["scope_key"]) if row["scope_kind"] == "unit" else None,
            lesson_id=key(row["scope_key"]) if row["scope_kind"] == "lesson" else None)
    for row in sample["expressions"]:
        add(conn, "expression", id=key(row["key"]), lesson_target_id=key(row["lesson_target_key"]), evidence_id=key(row["evidence_key"]),
            text_en=row["text_en"], text_zh=row["text_zh"], origin_kind=row["origin_kind"])
    for row in sample["recordings"]:
        add(conn, "content_recording", id=key(row["key"]), form_id=key(row.get("form_key")), expression_id=key(row.get("expression_key")),
            asset_id=key(row["asset_key"]), locale=row["accent"], pace=row["pace"], metadata_json=encoded(row))
    release = key("r01-local-1")
    add(conn, "material_release", id=release, lesson_id=key(lesson["key"]), state="local_preview", game_code="R01", created_at=int(time.time()))
    for row in sample["items"]:
        item = key(row["id"])
        add(conn, "game_item", id=item, lesson_target_id=key(row["lesson_target_key"]), expression_id=key(row.get("expression_key")),
            game_code=row["game"], variant=row["variant_key"], training_category=row["training_category"], difficulty=row["difficulty"],
            face_json=encoded(row["face"]), metadata_json=encoded({k: v for k, v in row.items() if k not in ("face", "solution")}))
        solution = row["solution"]
        add(conn, "game_item_solution", item_id=item, scoring_version=solution["scoring_version"], answer_json=encoded(solution["answer"]),
            feedback=solution["feedback"])
        if row["game"] == "R01":
            add(conn, "material_release_item", release_id=release, item_id=item)


@click.command("course-lab-import")
@click.option("--db-file", type=click.Path(path_type=Path), required=True)
@click.option("--bundle", type=click.Path(exists=True, file_okay=False, path_type=Path), required=True)
def import_command(db_file, bundle):
    """Import the first lesson into the separate local course-lab file."""
    try:
        click.echo(encoded(import_lesson(db_file, bundle)))
    except (ValueError, OSError, sqlite3.Error) as err:
        raise click.ClickException(str(err)) from err


@click.command("course-mysql-import")
@click.option("--bundle", type=click.Path(exists=True, file_okay=False, path_type=Path), required=True)
@with_appcontext
def import_mysql_command(bundle):
    """Import the first-lesson package directly into the configured MySQL database."""
    from ext import db
    from .course_mysql import CourseSchemaMissing, mysql_course_database

    if db.engine.dialect.name != "mysql":
        raise click.ClickException("This command requires the application MySQL database.")
    try:
        sample, phonetics, assets, fingerprints = read_lesson_package(bundle)
        with mysql_course_database(db.engine, write=True) as conn:
            prior = conn.execute("SELECT package_sha256 FROM deci_course_edition WHERE id=?", (EDITION,)).fetchone()
            if prior is None:
                _seed(conn, sample, phonetics, assets, fingerprints, lesson_key)
            elif prior[0] != fingerprints:
                raise ValueError("This edition already has a different package. No data was replaced.")
            from .phonics_store import sync_edition
            sync_edition(conn, EDITION)
            counts = lesson_import_counts(conn)
    except CourseSchemaMissing as error:
        raise click.ClickException("Install the MySQL course schema first.") from error
    except (ValueError, OSError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(encoded(counts))


class PilotError(Exception):
    def __init__(self, code, message, status):
        self.code, self.message, self.status = code, message, status


@preview.errorhandler(PilotError)
def pilot_error(error):
    return jsonify(code=error.code, message=error.message), error.status


@preview.errorhandler(sqlite3.Error)
def local_busy(_error):
    return jsonify(code="COURSE_BUSY", message="首课练习服务暂时不可用，请重试。"), 503


@preview.after_request
def no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def require(check, code="INVALID_ACTION", message="请选择有效的卡片。", status=422):
    if not check:
        raise PilotError(code, message, status)


@contextmanager
def database(write=False):
    from ext import db
    from .course_mysql import CourseSchemaMissing, mysql_course_database

    if db.engine.dialect.name == "mysql":
        try:
            with mysql_course_database(db.engine, write=write) as conn:
                yield conn
        except CourseSchemaMissing as error:
            raise PilotError("COURSE_NOT_OPEN", "MySQL 课程数据尚未配置。", 404) from error
        return

    flag = current_app.config.get("DECI_COURSE_LAB_DB") or os.getenv("DECI_COURSE_LAB_DB")
    raw = lab_file(flag) if flag else None
    require(raw and raw.is_file(), "COURSE_NOT_OPEN", "首课试练暂未开放。", 404)
    conn = conn_for(raw)
    try:
        if write:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        if write:
            conn.commit()
    finally:
        conn.close()


def media_url(key):
    if not key:
        return None
    edition, _, asset = key.rpartition('/')
    path = f'{edition}/{asset}' if edition and edition != EDITION else asset
    return '/deci/v1/course-preview/media/' + path


def match_sounds(conn):
    return {r[0].rsplit("/fx-", 1)[-1]: media_url(r[0]) for r in conn.execute(
        "SELECT id FROM deci_content_asset WHERE edition_id=? AND kind='audio' AND id LIKE ?",
        (EDITION, f"{EDITION}/fx-%"))}


def lesson_number(value):
    if type(value) is str and re.fullmatch(r"[0-9]{1,2}",value):
        value=int(value)
    require(type(value) is int and 1<=value<=28,"INVALID_LESSON","请输入有效的课次。",422)
    return value


def lesson_row(conn,no=1):
    row = conn.execute("""SELECT l.id,l.title,l.lesson_no,u.unit_no,u.title AS unit_title,e.title AS book,
        COALESCE(cl.asset_id,cu.asset_id) AS cover
        FROM deci_course_lesson l JOIN deci_course_unit u ON u.id=l.unit_id
        JOIN deci_course_edition e ON e.id=u.edition_id
        LEFT JOIN deci_course_cover cl ON cl.lesson_id=l.id LEFT JOIN deci_course_cover cu ON cu.unit_id=u.id
        WHERE e.id=? AND l.lesson_no=?""", (EDITION,no)).fetchone()
    require(row is not None, "COURSE_NOT_OPEN", "这课暂未开放。", 404)
    return row


@preview.get("/lessons")
def lesson_catalog():
    from .course_practice import mode_counts
    with database() as conn:
        rows=conn.execute("""SELECT l.id,u.unit_no,l.lesson_no,l.title,
          (SELECT count(*) FROM deci_lesson_target t WHERE t.lesson_id=l.id AND t.role='core'
            AND t.target_id IN (SELECT id FROM deci_learning_target WHERE kind IN ('vocabulary','phrase'))
            AND t.id NOT LIKE '%/lt-ph-my-name') AS word_count,
          (SELECT count(*) FROM deci_material_release r JOIN deci_material_release_item ri ON ri.release_id=r.id
             WHERE r.lesson_id=l.id AND r.game_code='R01' AND r.state='local_preview') AS match_pairs
          FROM deci_course_lesson l JOIN deci_course_unit u ON u.id=l.unit_id
          WHERE u.edition_id=? ORDER BY u.unit_no,l.lesson_no""",(EDITION,))
        counts=mode_counts(conn)
        return jsonify(lessons=[dict({field:row[field] for field in row.keys() if field!='id'},
                                     preview_modes=dict(recognize=row['match_pairs'],**counts.get(row['id'],{})),
                                     original_audio='not_supplied', listening_open=False, speaking_open=False) for row in rows])


@preview.get("/lesson")
def lesson_detail():
    no=lesson_number(request.args.get('lesson','1'))
    with database() as conn:
        lesson = lesson_row(conn,no)
        rows = conn.execute("""SELECT t.id,t.display_text,s.meaning_zh,f.surface,f.kind,p.ipa,p.locale,p.source_url,r.asset_id
            FROM deci_lesson_target lt JOIN deci_learning_target t ON t.id=lt.target_id
            JOIN deci_target_sense s ON s.id=lt.sense_id JOIN deci_target_form f ON f.target_id=t.id
            LEFT JOIN deci_form_phonetic p ON p.form_id=f.id AND p.locale='en-US' AND p.notation='IPA'
            LEFT JOIN deci_content_recording r ON r.form_id=f.id AND r.locale='en-US' AND r.pace='natural'
            WHERE lt.lesson_id=? AND t.kind IN ('vocabulary','phrase') AND lt.role IN ('core','review') AND lt.id NOT LIKE '%/lt-ph-my-name'
            ORDER BY lt.order_no, (f.kind='head') DESC, f.surface""", (lesson["id"],))
        words = {}
        for row in rows:
            word = words.setdefault(row["id"], {"en": row["display_text"], "zh": row["meaning_zh"], "forms": []})
            word["forms"].append(dict(en=row["surface"], ipa=row["ipa"], locale=row["locale"],
                                      source_url=row["source_url"], audio_url=media_url(row["asset_id"])))
        review = {key: lesson[key] for key in ("title", "lesson_no", "unit_no", "unit_title", "book")}
        pair_count=conn.execute("""SELECT count(*) FROM deci_material_release r JOIN deci_material_release_item i ON i.release_id=r.id
                       WHERE r.lesson_id=? AND r.game_code='R01' AND r.state='local_preview'""",(lesson['id'],)).fetchone()[0]
        return jsonify(**review, words=list(words.values()), pair_count=pair_count, cover_url=media_url(lesson["cover"]), sounds=match_sounds(conn),
                       original_audio='not_supplied', listening_open=False,speaking_open=False,local_preview=True)


@preview.get("/media/<asset>")
@preview.get("/media/<edition>/<asset>")
def media(asset, edition=EDITION):
    from .read_cache import verified_media
    require(re.fullmatch(r"[a-z0-9-]{1,120}", edition) and re.fullmatch(r"[a-z0-9-]{1,64}", asset), status=404)
    with database() as conn:
        row = conn.execute("SELECT oss_key,byte_length,mime,sha256 FROM deci_content_asset WHERE id=? AND edition_id=?",
                           (f"{edition}/{asset}", edition)).fetchone()
        require(row is not None, "NOT_FOUND", "素材不存在。", 404)
    def fetch():
        provider = current_app.config.get("DECI_COURSE_OSS_READER") if current_app.testing else None
        data = (provider or oss_transport().read)(row["oss_key"], row["byte_length"])
        if len(data) != row["byte_length"] or digest(data) != row["sha256"]:
            raise ValueError("OSS object failed integrity validation")
        return data

    try:
        data = verified_media(row["sha256"], row["byte_length"], fetch)
    except Exception as exc:
        current_app.logger.warning("Course OSS read failed (%s)", type(exc).__name__)
        raise PilotError("COURSE_MEDIA_UNAVAILABLE", "课程素材暂时无法播放。", 503) from None
    response = send_file(BytesIO(data), mimetype=row["mime"], etag=row["sha256"], conditional=True)
    response.cache_control.private = True
    return response


def view(row, state):
    cleared = {i for pair in state["pairs"] if pair["cleared"] for i in pair["ids"]}
    ended = row["completed_at"]
    return dict(id=row["id"], lesson_no=row['lesson_no'], cards=[dict(c, cleared=c["id"] in cleared) for c in state["cards"]],
                total=len(state["pairs"]), matched=len(cleared) // 2, complete=ended is not None,
                elapsed=max(0, (ended if ended is not None else int(time.time())) - row["created_at"]),
                hint_available=not state["hint_used"] and ended is None, mistakes=state["mistakes"],
                hints_used=int(state["hint_used"]))


RUN_WITH_LESSON="""SELECT m.*,l.lesson_no FROM deci_course_match_run m
                   JOIN deci_material_release r ON r.id=m.release_id JOIN deci_course_lesson l ON l.id=r.lesson_id"""


def load_run(conn, identifier):
    row = conn.execute(RUN_WITH_LESSON+" WHERE m.id=?", (identifier,)).fetchone()
    require(row and row["created_at"] + MAX_AGE > time.time(), "ROUND_NOT_FOUND", "这局已过期，可以重新开一局。", 404)
    return row


def string_key(value):
    return isinstance(value, str) and KEY.fullmatch(value)


def body_fields(keys,optional=()):
    require(request.content_length is not None and request.content_length <= 4096, status=413)
    body = request.get_json(silent=True)
    require(isinstance(body, dict) and set(keys)<=body.keys()<=set(keys)|set(optional))
    return body


def match_state(row):
    state=json.loads(row["state_json"])
    require(state.get("game","word-match")=="word-match","ROUND_NOT_FOUND","找不到这局消消乐。",404)
    return state


@preview.post("/rounds")
def start():
    body = body_fields(("start_key",),('lesson_no',))
    require(string_key(body["start_key"]))
    no=lesson_number(body.get('lesson_no',1))
    with database(write=True) as conn:
        # Expired anonymous rounds are pruned whenever a fresh board is requested.
        conn.execute("DELETE FROM deci_course_match_run WHERE created_at<=?", (int(time.time()) - MAX_AGE,))
        old = conn.execute(RUN_WITH_LESSON+" WHERE m.start_key=?", (body["start_key"],)).fetchone()
        if old:
            state=json.loads(old["state_json"])
            require(old['lesson_no']==no and state.get("game","word-match")=="word-match",
                    'KEY_REUSED','这次开局编号已用于其他练习。',409)
            return jsonify(view(old,state))
        lesson = lesson_row(conn,no)
        release = conn.execute("SELECT id FROM deci_material_release WHERE lesson_id=? AND game_code='R01' AND state='local_preview'",
                               (lesson["id"],)).fetchone()
        require(release is not None, "COURSE_NOT_OPEN", "这课的消消乐暂未开放。", 404)
        rows = conn.execute("""SELECT i.face_json,s.answer_json FROM deci_material_release_item ri
            JOIN deci_game_item i ON i.id=ri.item_id JOIN deci_game_item_solution s ON s.item_id=i.id
            WHERE ri.release_id=? AND i.game_code='R01'""", (release["id"],)).fetchall()
        require(bool(rows), "COURSE_NOT_OPEN", "首课试练暂未开放。", 404)
        cards, pairs = [], []
        for row in rows:
            labels = {c["id"]: c["label"] for c in json.loads(row["face_json"])["cards"]}
            ordered = json.loads(row["answer_json"])["pair"]
            ids = [token_urlsafe(18), token_urlsafe(18)]
            cards.extend(dict(id=opaque, label=labels[cid], side=side) for opaque, cid, side in zip(ids, ordered, ("en", "zh")))
            pairs.append({"ids": ids, "cleared": False})
        SystemRandom().shuffle(cards)
        state = {"cards": cards, "pairs": pairs, "hint_used": False, "mistakes": 0}
        row = dict(id=token_urlsafe(24), release_id=release["id"], start_key=body["start_key"],
                   created_at=int(time.time()), completed_at=None, state_json=encoded(state))
        add(conn, "course_match_run", **row)
        return jsonify(view(dict(row,lesson_no=no), state))


@preview.get("/rounds/<identifier>")
def resume(identifier):
    with database() as conn:
        row = load_run(conn, identifier)
        return jsonify(view(row, match_state(row)))


@preview.post("/rounds/<identifier>/actions")
def action(identifier):
    body = body_fields(("request_key", "kind", "ids"))
    require(string_key(body["request_key"]))
    kind, ids = body["kind"], body["ids"]
    require(isinstance(ids, list) and ((kind == "hint" and not ids) or (kind == "match" and len(ids) == 2
            and all(string_key(i) for i in ids) and ids[0] != ids[1])))
    fingerprint = digest(encoded([kind, ids]).encode())
    with database(write=True) as conn:
        row = dict(load_run(conn, identifier))
        state = match_state(row)
        prior = conn.execute("SELECT payload_sha256,outcome_json FROM deci_course_match_attempt WHERE run_id=? AND request_key=?",
                             (identifier, body["request_key"])).fetchone()
        if prior:
            require(prior[0] == fingerprint, "KEY_REUSED", "操作编号已使用，请刷新本局。", 409)
            return jsonify(round=view(row, state), **json.loads(prior[1]))
        require(row["completed_at"] is None, "ROUND_COMPLETE", "这局已完成。", 409)
        require(conn.execute("SELECT count(*) FROM deci_course_match_attempt WHERE run_id=?", (identifier,)).fetchone()[0] < MAX_ATTEMPTS,
                "ROUND_LIMIT", "这一局的尝试次数已用完，请重新开局。", 409)
        open_pairs = [p for p in state["pairs"] if not p["cleared"]]
        if kind == "hint":
            require(not state["hint_used"], "HINT_USED", "这局的提示已经用过了。", 409)
            state["hint_used"] = True
            outcome = {"verdict": "hint", "hint_ids": open_pairs[0]["ids"]}
        else:
            live = {i for p in open_pairs for i in p["ids"]}
            require(set(ids) <= live, "STALE_CARDS", "卡片已变化，请刷新进度。", 409)
            pair = next((p for p in open_pairs if set(p["ids"]) == set(ids)), None)
            if pair:
                pair["cleared"] = True
                if all(p["cleared"] for p in state["pairs"]):
                    row["completed_at"] = int(time.time())
                en = next(c for c in state["cards"] if c["id"] == pair["ids"][0])["label"]
                outcome = {"verdict": "correct", "matched_word": en}
            else:
                state["mistakes"] += 1
                outcome = {"verdict": "incorrect"}
        conn.execute("UPDATE deci_course_match_run SET state_json=?,completed_at=? WHERE id=?",
                     (encoded(state), row["completed_at"], identifier))
        add(conn, "course_match_attempt", run_id=identifier, request_key=body["request_key"],
            payload_sha256=fingerprint, outcome_json=encoded(outcome))
        return jsonify(round=view(row, state), **outcome)
