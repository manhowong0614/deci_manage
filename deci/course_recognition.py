"""Read the locally released English/Chinese recognition pairs."""

import json


def published_pairs(conn, anchor, *, whole_edition=False):
    if whole_edition:
        scope="""u.edition_id=(SELECT au.edition_id FROM deci_course_lesson al
                               JOIN deci_course_unit au ON au.id=al.unit_id WHERE al.id=?)"""
    else:
        scope="l.unit_id=(SELECT unit_id FROM deci_course_lesson WHERE id=?)"
    rows=conn.execute(f"""SELECT l.id AS lesson_id,l.lesson_no,r.id AS release_id,i.face_json,s.answer_json
                         FROM deci_course_lesson l JOIN deci_course_unit u ON u.id=l.unit_id
                         JOIN deci_material_release r ON r.lesson_id=l.id
                         JOIN deci_material_release_item ri ON ri.release_id=r.id
                         JOIN deci_game_item i ON i.id=ri.item_id
                         JOIN deci_game_item_solution s ON s.item_id=i.id
                         WHERE {scope} AND r.game_code='R01' AND i.game_code='R01' AND r.state='local_preview'
                         ORDER BY l.lesson_no,r.created_at DESC,r.id,ri.item_id""",(anchor,))
    bank,seen,release=[],set(),None
    for row in rows:
        if row['lesson_id']==anchor:
            release=release or row['release_id']
        labels={c['id']:c['label'].strip() for c in json.loads(row['face_json'])['cards']}
        en_id,zh_id=json.loads(row['answer_json'])['pair']
        en,zh=labels[en_id],labels[zh_id]
        if not en or not zh or en.casefold() in seen:
            continue
        seen.add(en.casefold())
        bank.append(dict(en=en,zh=zh,lesson_no=row['lesson_no']))
    return release,bank
