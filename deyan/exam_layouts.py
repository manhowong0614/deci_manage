"""Refresh display data for previously imported exams without changing answers or edition IDs."""
import hashlib

import click
from flask.cli import with_appcontext

from deyan.exam_import import LAYOUT_VERSION, build_content, figure_slots, parse
from deyan.models import BankEntry, BankFile, Course, CourseEdition
from ext import db

QUESTION_SHAPE = ('number','type','stem','options')
QUESTION_LAYOUT = ('outline','word_stem','word_options')


def questions_match(current, extracted):
    return len(current)==len(extracted) and all(
        all(a.get(key)==b.get(key) for key in QUESTION_SHAPE) for a,b in zip(current,extracted)
    )


def formatted_edition(current, extracted, source_id):
    if not current.get('exam_material') or not questions_match(current['questions'],extracted['questions']):
        return None
    questions = [{**q, **{key:fresh[key] for key in QUESTION_LAYOUT if key in fresh}}
                 for q,fresh in zip(current['questions'],extracted['questions'])]
    return {**current,'questions':questions,'exam_material':extracted['exam_material'],
            'exam_source_id':source_id,'exam_layout_version':LAYOUT_VERSION}


def compatible_figures(course_id, extracted, assets):
    slots = figure_slots(extracted['exam_material'])
    if not slots:
        return True
    files = db.session.scalars(db.select(BankFile).where(BankFile.course_id==course_id,BankFile.slot.in_(slots))).all()
    return len(files)==len(slots) and all(assets.get(file.slot)==(file.mime,file.data) for file in files)


def figures_in_draft(parts):
    return {'exam_material':[group for part in parts for group in part['groups']]}


@click.command('refresh-exam-layouts')
@click.option('--apply', is_flag=True, help='Save the verified display changes.')
@click.option('--expect', type=int, help='Require this many changes before writing.')
@with_appcontext
def refresh_exam_layouts(apply, expect):
    """Rebuild Word layout and question excerpts from saved original files."""
    roots = db.session.execute(db.select(Course,BankFile).join(BankFile,BankFile.course_id==Course.id)
        .where(Course.seed_key.startswith('exam-import-'),BankFile.slot=='paper')).all()
    plans, ambiguous, skipped = {}, set(), 0
    for course,paper in roots:
        data = paper.data
        if course.seed_key != 'exam-import-' + hashlib.sha256(data).hexdigest():
            skipped += 1
            continue
        try:
            parts, images, warnings = parse(data)
        except ValueError:
            skipped += 1
            continue
        if not course.published_id:
            batch = course.draft.get('exam_import')
            if batch and course.draft.get('exam_layout_version')!=LAYOUT_VERSION:
                current_q = [q for part in batch['parts'] for group in part['groups'] for q in group['questions']]
                fresh_q = [q for part in parts for group in part['groups'] for q in group['questions']]
                if questions_match(current_q,fresh_q) and compatible_figures(course.id,figures_in_draft(parts),images):
                    plans[course.id] = (course,None,{**course.draft,'exam_layout_version':LAYOUT_VERSION,
                                     'exam_import':{**batch,'parts':parts,'warnings':warnings}})
                else:
                    skipped += 1
            continue

        original = db.session.get(CourseEdition,course.published_id)
        title = original.content['title']
        full = build_content(title,parts,{})
        refreshed = formatted_edition(original.content,full,course.id)
        if not refreshed or not compatible_figures(course.id,full,images):
            skipped += 1
            continue
        if refreshed!=original.content:
            plans[course.id] = (course,original,refreshed)
        for part in parts:
            section = build_content(title,[part],{},special=True)
            candidates = db.session.scalars(db.select(CourseEdition).join(Course,Course.published_id==CourseEdition.id)
                .join(BankEntry,BankEntry.course_id==Course.id).where(
                    CourseEdition.content['title'].as_string()==section['title'],BankEntry.owner_id.is_(None),
                    BankEntry.category=='special',BankEntry.source==course.bank.source)).all()
            matched = []
            for candidate in candidates:
                current = candidate.content
                if current.get('kind')!=section['kind'] or current.get('exam_source_id',course.id)!=course.id:
                    continue
                revised = formatted_edition(current,section,course.id)
                if revised and compatible_figures(candidate.course_id,section,images):
                    matched.append((candidate,revised))
            if len(matched)!=1:
                skipped += 1
                continue
            candidate,revised = matched[0]
            if candidate.course_id in plans:
                ambiguous.add(candidate.course_id)
            elif revised!=candidate.content:
                plans[candidate.course_id] = (candidate.course,candidate,revised)

    for course_id in ambiguous:
        plans.pop(course_id,None)
    click.echo(f'Layout changes ready: {len(plans)}; unmatched sources or parts: {skipped+len(ambiguous)}.')
    if expect is not None and expect!=len(plans):
        raise click.ClickException('The expected update count does not match.')
    if apply:
        for course,edition,revised in plans.values():
            if edition is None or course.draft==edition.content:
                course.draft = revised
            if edition is not None:
                edition.content = revised
        db.session.commit()
        click.echo(f'Updated {len(plans)} layouts. Edition IDs and existing answers were kept.')
