"""Shareable result snapshots issued when a formal game meets its target."""
import re

from flask import g

from . import store as s
from .api import endpoint

OWNER = 'course-report:shared'


def save_report(policy, run, result):
    lesson = run['lesson']
    report = dict(id=run['id'], owner=g.owner, book=policy['id'], book_title=policy['title'],
                  unit_id=lesson['unit_id'], unit_no=lesson['unit_no'], lesson_id=lesson['id'],
                  lesson_no=lesson['lesson_no'], game=run['game'])
    report.update({key: result[key] for key in ('points', 'points_total', 'answers_correct', 'answers_total',
                                                'coins', 'xp', 'lesson_passed', 'completed_on')})
    s.put('course_battle_report', report['id'], report, owner=OWNER)
    return report['id']


def load_report(id):
    s.check(re.fullmatch(r'[a-f0-9]{32}', id), 'NOT_FOUND', 404)
    report = s.get('course_battle_report', id, owner=OWNER)
    s.check(report, 'NOT_FOUND', 404)
    return report


@endpoint('GET', '/course-reports/{id}')
def view_report(id):
    report = load_report(id)
    owner = report.pop('owner')
    return dict(report, mine=owner == g.owner)
