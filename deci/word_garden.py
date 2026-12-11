"""Plant real vocabulary, answer to tend it, and keep one care stamp per date."""
from datetime import date, timedelta
from random import SystemRandom

from . import store as s, textbooks
from .accounts import day
from .api import endpoint
from .catalog import GLOBAL, WORDS
from .learned_textbook import recall_words

DURATION = 45
MILESTONES = ((3, '花边小径', '🌼'), (7, '小小风车', '🎐'), (14, '彩虹花园', '🌈'))


def state():
    return s.get('word_garden', 'me', dict(plots={}, stamps=[], seeds_spent=0, harvested=0, watered={}))


def wallet_seeds(garden, learned):
    return max(0, 1 + len(learned) // 5 - garden['seeds_spent'])


def textbook_words(profile):
    book_id = profile['books'].get(profile['stage'] or 'primary')
    if not book_id:
        return []
    official = textbooks.book(book_id)
    book = official or s.get('book', book_id, owner=GLOBAL)
    if not book or not book['units']:
        return []
    unit_id = profile.get('units', {}).get(book_id)
    unit = next((entry for entry in book['units'] if entry['id'] == unit_id), book['units'][0])
    rows = textbooks.group_words(book_id, unit['id'], 0) if official else unit.get('words', [])[:8]
    return [dict(en=w['en'], zh=w['zh']) for w in rows if w['en'].strip() and w['zh'].strip()]


def choice_content(garden, learned, profile):
    current = textbook_words(profile)
    targets = current if not garden['seeds_spent'] and current else learned or current
    s.check(targets, 'GARDEN_NEEDS_WORDS', 409)
    used = {s.digest([plot['en'], plot['zh']]) for plot in garden['plots'].values()}
    recent = set(garden.get('recent_words', []))
    eligible = [word for word in targets if s.digest([word['en'], word['zh']]) not in used]
    target = next((word for word in eligible if s.digest([word['en'], word['zh']]) not in recent),
                  eligible[0] if eligible else None)
    s.check(target, 'GARDEN_NEEDS_WORDS', 409)
    distractors = list(dict.fromkeys(w['zh'] for w in current + learned + list(WORDS.values())
                                    if w['zh'] != target['zh'] and w['en'].casefold() != target['en'].casefold()))
    labels = [target['zh'], *SystemRandom().sample(distractors, min(3, len(distractors)))]
    s.check(len(labels) >= 2, 'GARDEN_NEEDS_WORDS', 409)
    SystemRandom().shuffle(labels)
    return dict(target, choices=[dict(id=str(i), label=label) for i, label in enumerate(labels)])


def available_plots(garden):
    return 3 if garden['harvested'] >= 3 else 2


def view(garden, learned=None):
    now = s.now()
    today = day(now)
    page = date.fromisoformat(today)
    profile = s.profile()
    seeds = wallet_seeds(garden, recall_words() if learned is None else learned)
    plots = []
    for index in range(1, 4):
        row = garden['plots'].get(str(index))
        public = dict(index=index, status='locked' if index > available_plots(garden) else 'empty')
        if row:
            public.update({key: row[key] for key in ('id', 'en', 'ready_at', 'choices')})
            public.update(status='ready' if now >= row['ready_at'] else 'growing', watered=row.get('watered_on') == today)
        plots.append(public)
    dates = [(page - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    return dict(plots=plots, fruit=garden['harvested'], seeds=seeds, balance=profile['balance'], at=now,
                water_left=max(0, 3 - garden['watered'].get(today, 0)), days=len(garden['stamps']),
                today_done=today in garden['stamps'],
                calendar=[dict(day=d, complete=d in garden['stamps']) for d in dates],
                milestones=[dict(days=n, title=title, icon=icon, unlocked=len(garden['stamps']) >= n)
                            for n, title, icon in MILESTONES],
                words_to_seed=5 - len(learned if learned is not None else recall_words()) % 5)


@endpoint('GET', '/garden')
def garden_home():
    return view(state(), recall_words())


@endpoint('POST', '/garden/plant')
def garden_plant(body):
    garden, learned = state(), recall_words()
    index = body['plot']
    s.check(1 <= index <= available_plots(garden) and str(index) not in garden['plots'], 'GARDEN_PLOT_UNAVAILABLE', 409)
    s.check(wallet_seeds(garden, learned) > 0, 'GARDEN_NEEDS_SEEDS', 409)
    entry = choice_content(garden, learned, s.profile())
    garden['plots'][str(index)] = dict(entry, id=s.uid(), ready_at=s.now() + DURATION)
    garden['seeds_spent'] += 1
    s.put('word_garden', 'me', garden)
    return view(garden, learned)


@endpoint('POST', '/garden/care')
def garden_care(body):
    garden = state()
    index, action = str(body['plot']), body['action']
    row = garden['plots'].get(index)
    s.check(row and row['id'] == body['plant_id'], 'GARDEN_PLOT_UNAVAILABLE', 409)
    now, today = s.now(), day()
    if action == 'harvest':
        s.check(now >= row['ready_at'], 'GARDEN_NOT_READY', 409)
    else:
        s.check(row.get('watered_on') != today and garden['watered'].get(today, 0) < 3, 'GARDEN_WATER_USED', 409)
    choice = next((choice for choice in row['choices'] if choice['id'] == body['choice']), None)
    s.check(choice)
    if choice['label'] != row['zh']:
        return dict(garden=view(garden, recall_words()), correct=False)
    if action == 'harvest':
        garden['plots'].pop(index)
        garden['harvested'] += 1
        garden['recent_words'] = (garden.get('recent_words', []) + [s.digest([row['en'], row['zh']])])[-12:]
    else:
        row['watered_on'] = today
        row['ready_at'] = max(now, row['ready_at'] - 10)
        garden['watered'] = {today: garden['watered'].get(today, 0) + 1}
    if today not in garden['stamps']:
        garden['stamps'].append(today)
    s.put('word_garden', 'me', garden)
    return dict(garden=view(garden, recall_words()), correct=True, word=dict(en=row['en'], zh=row['zh']), harvested=action == 'harvest')
