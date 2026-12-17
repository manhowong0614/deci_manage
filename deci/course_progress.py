"""Per-book learning evidence. Only first responses count toward independent recall."""
from collections import Counter
from datetime import date, timedelta
from .accounts import day
from .course_route_selection import question_key


def record_skill(learning, skill, correct, total, today):
    if not total:
        return
    recent = learning.setdefault('recent', {}).setdefault(skill, [])
    recent.append([today, correct, total])
    del recent[:-6]


def recommendations(progress, today, review=None):
    """Offer practice from recent objective first attempts. Never change the gate."""
    cutoff = (date.fromisoformat(today) - timedelta(days=13)).isoformat()
    sources = [progress.get('learning', {}), review or {}]
    skills = {skill for source in sources for skill in source.get('recent', {})}
    choices = []
    for skill in sorted(skills):
        samples = [r for source in sources for r in source.get('recent', {}).get(skill, [])
                   if cutoff <= r[0] <= today]
        samples = sorted(samples, key=lambda row:row[0])[-6:]
        correct = sum(r[1] for r in samples)
        total = sum(r[2] for r in samples)
        if total >= 3 and correct/total < .8 and total-correct >= 2:
            choices.append(dict(skill=skill, correct=correct, total=total, accuracy=round(100*correct/total)))
    return sorted(choices, key=lambda row:(row['accuracy'], -row['total']))


def remember_checkpoint(progress, lesson_id, skill, words):
    """Give the optional review queue the same evidence as the current mission."""
    kind = {'recognize':'match', 'listen':'match', 'spell':'spell',
            'phrase':'phrase', 'sentence':'sentence'}.get(skill)
    if not kind or not words:
        return
    history = progress.setdefault('history', {}).setdefault(lesson_id, dict(attempts=0, records={}))
    history['attempts'] += 1
    records = history['records']
    for word in words:
        key = question_key(dict(kind=kind, line=word['line'], clue=word['meaning']))
        records[key] = dict(tries=records.get(key, {}).get('tries', 0)+1,
                            last=history['attempts'], due=not word['correct'])


def observe(progress, run, result, today):
    if run['mode'] not in ('formal', 'practice', 'repair', 'unit-match'):
        return
    if run['mode'] == 'formal' and run['game'] not in ('sound-scout', 'listen-order', 'meaning-switch'):
        remember_checkpoint(progress, run['lesson']['id'], run['skill'], result['words'])
    ledger = progress.setdefault('learning', {'skills': {}, 'words': {}})
    record_skill(ledger, run['skill'], result['answers_correct'], result['answers_total'], today)
    skill = ledger['skills'].setdefault(run['skill'], [0, 0])
    skill[0] += result['answers_correct']
    skill[1] += result['answers_total']
    if run['skill'] not in ('listen', 'spell', 'recognize') or run['game'] in ('sound-scout', 'listen-order', 'meaning-switch'):
        return
    for ref in result['words']:
        key = ref['line'].casefold()
        card = ledger['words'].setdefault(key, {'hits': 0})
        if not ref['correct']:
            card.update(hits=0, wrong=True, last=today, mastered=None)
        elif card.get('last') != today:
            card.update(hits=min(2, card['hits'] + 1), last=today, wrong=False)
            if card['hits'] == 2 and not card.get('mastered'):
                card['mastered'] = today


def summary(progress, total, review=None):
    learning = progress.get('learning', {})
    cards = learning.get('words', {})
    skills = learning.get('skills', {})
    today = day()
    def rate(name):
        correct, n = skills.get(name, (0, 0))
        return round(100 * correct / n) if n else None
    clears = Counter(day(row['at']) for row in progress['passed'].values() if row.get('at'))
    remaining = max(0, total - len(progress['passed']))
    # Count durable recall only after all spaced intervals. One course can have
    # separate recognition and spelling records for the same headword.
    weak_dates = {w:c['last'] for w,c in cards.items() if c.get('wrong')}
    familiar = {w for w,c in cards.items() if c['hits'] >= 2}
    confirmed, failed, repaired = {}, {}, {}
    for memory in (review or {}).get('memory', {}).values():
        for record in memory.values():
            word = record.get('word')
            if not word or not record.get('tested'):
                continue
            stamp = record['last_day']
            if record['wrong']:
                failed[word] = max(stamp, failed.get(word,''))
            else:
                repaired[word] = max(stamp, repaired.get(word,''))
                # A delayed pass already proves recall on a second study day.
                if record['step'] >= 1:
                    familiar.add(word)
                if record.get('confirmed'):
                    confirmed[word] = min(stamp, confirmed.get(word,stamp))
    for word, stamp in repaired.items():
        if stamp > weak_dates.get(word,''):
            weak_dates.pop(word, None)
    weak_dates.update(failed)
    for word in list(confirmed):
        if word in weak_dates:
            del confirmed[word]
    weak = sorted(weak_dates, key=lambda w:weak_dates[w], reverse=True)
    return dict(mastered=len(confirmed), new=sum(stamp == today for stamp in confirmed.values()),
                familiar=len(familiar - weak_dates.keys()),
                weak=weak[:4], weak_count=len(weak), listen=rate('listen'), spell=rate('spell'),
                days_left=(remaining * len(clears) + sum(clears.values()) - 1) // sum(clears.values())
                if len(clears) >= 2 and remaining else None,
                coins=sum(row.get('coin', 0) for row in progress['passed'].values()),
                xp=sum(row.get('xp', 0) for row in progress['passed'].values()))
