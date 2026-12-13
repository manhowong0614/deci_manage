"""Criterion-referenced scoring for a textbook checkpoint."""
import math
import re

TOKEN = re.compile(r"[A-Za-z]+(?:[-'][A-Za-z]+)*|[0-9]+")
CONNECTORS = {'although', 'whereas', 'unless', 'whether', 'because', 'which', 'whenever', 'since'}
STAGES = {
    'primary': (80, 88, 1.25, 0),
    'junior': (82, 110, 1.14, 3),
    'senior': (85, 132, 1.05, 6),
    'university': (87, 150, 1.00, 9),
}
ALIASES = {'小学': 'primary', '初中': 'junior', '高中': 'senior', '大学': 'university',
           '大学英语': 'university', '大学公共英语': 'university', '高等教育': 'university'}
TASKS = {
    'choice': (12, 7),
    'pair': (15, 10),
    'mark': (23, 10),
    'order': (27, 11),
    'typed': (29, 10),
    'speak': (32, 15),
}


def stage_key(value):
    key = ALIASES.get(value, value)
    return key if key in STAGES else 'primary'


def rate(face, answer, source, stage):
    """Rate response operations, language exposure, distractors and modality independently."""
    _, _, pace, offset = STAGES[stage_key(stage)]
    kind = face['kind']
    base, seconds = TASKS[kind]
    words = TOKEN.findall(source)
    answers = answer if isinstance(answer, list) else [answer]
    longest = max((len(word) for word in words), default=0)
    clauses = sum(word.lower() in CONNECTORS for word in words)
    context = min(24, max(0, len(words) - 1) * 2 + min(8, clauses * 3))
    length = min(9, max(0, longest - 4))
    operations = min(14, max(0, len(answers) - 1) * 2)
    choices = len(face.get('chips', ())) or len(face.get('cards', ())) // 2
    # Additional alternatives increase search load, while adjacent spelling
    # alternatives increase discrimination load.
    target = next((chip['label'].lower() for chip in face.get('chips', ()) if chip['id'] == answer), '')
    related = sum(label != target and label[:3] == target[:3] for label in (
        chip['label'].lower() for chip in face.get('chips', ())
    )) if len(target) >= 4 and kind == 'choice' else 0
    discrimination = min(10, max(0, choices - 2) * 2 + related * 2)
    audio = 7 if face.get('clips') else 0
    independent = 6 if kind == 'typed' and not face.get('prompt') else 0
    score = min(100, base + offset + context + length + operations + discrimination + audio + independent)
    if kind == 'typed':
        seconds += min(18, sum(len(str(part)) for part in answers) // 2)
    if kind == 'speak':
        seconds += min(30, len(words) * 2)
    seconds = min(90, max(8, math.ceil((seconds + context / 2 + operations + choices / 2 + length / 2) * pace)))
    return dict(difficulty=score, weight=1 + score // 21, seconds=seconds)


def threshold(stage, minimum=0):
    accuracy, _, _, _ = STAGES[stage_key(stage)]
    return max(minimum, accuracy)


def assessment(stage, items, minimum=0):
    total = sum(item['weight'] for item in items)
    hard = sum(item['weight'] for item in items if item['difficulty'] >= 63)
    return dict(points_total=total, points_needed=(total * threshold(stage, minimum) + 99) // 100,
                hard_needed=(hard * 3 + 4) // 5)


def balanced(items, stage, salt, *, cover_lessons=False):
    """Fill a time budget with a spread of difficulty when the real pool allows it."""
    from random import Random

    candidates = list(items)
    rng = Random(salt)
    rng.shuffle(candidates)
    candidates.sort(key=lambda item: item['difficulty'])
    budget = STAGES[stage_key(stage)][1]
    picked, remaining = [], budget
    covered = set()
    while candidates and len(picked) < 8:
        eligible = candidates
        if cover_lessons:
            eligible = [item for item in candidates if len(picked) < 3 or item['seconds'] <= remaining]
            if not eligible:
                break
            coverage = [len(set(item['lesson_numbers']) - covered) for item in eligible]
            most = max(coverage)
            eligible = [item for item, count in zip(eligible, coverage) if count == most]
        index = (0, -1, len(eligible) // 2)[len(picked) % 3]
        candidate = eligible[index]
        candidates.remove(candidate)
        if len(picked) >= 3 and candidate['seconds'] > remaining:
            continue
        picked.append(candidate)
        remaining -= candidate['seconds']
        if cover_lessons:
            covered.update(candidate['lesson_numbers'])
    rng.shuffle(picked)
    return picked
