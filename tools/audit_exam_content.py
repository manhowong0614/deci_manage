"""Read-only integrity checks for the published learner exam catalogs."""
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app
from deyan.archive_exercises import practice_material, student_questions
from deyan.banks import stage_catalog, training_catalog
from deyan.courses import EXAM_STAGES
from deyan.exam_import import walk_blocks
from deyan.exam_source import is_answer_marker, visible_source
from deyan.models import BankEntry
from ext import db


def audit():
    totals = Counter()
    for stage in EXAM_STAGES:
        for section in ('papers', 'specials'):
            query = stage_catalog(section, stage).where(BankEntry.is_public)
            if section == 'papers':
                query = training_catalog(query)
            for edition in db.session.scalars(query):
                totals[stage, section] += 1
                content = edition.content
                questions = content.get('questions', ())
                groups = practice_material(content)
                for path, value in enumerate_content(student_questions(questions), groups):
                    if is_answer_marker(value) or visible_source(value).strip() != value.strip():
                        totals['answer_markers', section] += 1
                        print(f'{edition.course_id}: editorial marker in {path}')
                if any(q.get('archive_group') for q in questions):
                    totals['source_based_sections', section] += 1
                if content.get('paper_based') and not content.get('archive_interactive'):
                    totals['source_based_papers', section] += 1
                if groups:
                    ranges = [n for g in groups for n in range(g['first'], g['last']+1)]
                    if ranges != [q['number'] for q in questions]:
                        totals['material_range_mismatch', section] += 1
                        print(f'{edition.course_id}: material/question range mismatch')
    print(dict(totals))


def enumerate_content(questions, groups):
    for group in groups:
        for b in walk_blocks(group['blocks']):
            if b.get('text'):
                yield 'material: '+group['label'], b['text']
    for index, q in enumerate(questions, 1):
        yield f'q{index}: stem', q['stem']
        for option in q.get('options') or ():
            yield f'q{index}: option', option


if __name__ == '__main__':
    with create_app().app_context():
        audit()
