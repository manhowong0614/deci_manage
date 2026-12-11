"""Prioritize unseen lesson material and repair first-attempt errors by skill."""

from collections import Counter
from itertools import combinations, product

from . import store as s
from .course_practice import normal

SKILLS=('match','spell','phrase','sentence')
DEFAULT_COUNTS=dict(match=2,spell=2,phrase=1,sentence=1)


def question_key(question):
    # Use the textbook prompt and target, not the shuffled options, round IDs or slots.
    line=question.get('line')
    if line is None:
        line=question['answer']
    return s.digest([question['kind'],normal(line),normal(question['clue'])])


def reason(question, records):
    record=records.get(question['key'])
    return 'new' if record is None else 'remedial' if record['due'] else 'revisit'


def priority(items, records):
    known=[records[q['key']] for q in items if q['key'] in records]
    due=[r for r in known if r['due']]
    # Guarantee a repair opportunity before filling with new items. Extra repairs
    # are secondary to unseen items, so a retry doesn't just repeat the previous set.
    return (int(bool(due)),len(items)-len(known),len(due),-sum(row['last'] for row in due),
            -sum(row['last'] for row in known),-sum(row['tries'] for row in known))


def select(pools, records, rng, counts=None, optional=()):
    """Choose a feasible blueprint. Randomness only breaks equal priority ranks."""
    distinct={}
    for kind in SKILLS:
        candidates=({**q,'key':question_key(q)} for q in pools[kind])
        distinct[kind]=list({q['key']:q for q in candidates}.values())
        rng.shuffle(distinct[kind])
    counts=dict(counts or DEFAULT_COUNTS)
    for kind in optional:
        counts[kind]=min(counts[kind],len(distinct[kind]))
    if any(len(distinct[kind])<counts[kind] for kind in SKILLS):
        return None,None

    def aliases(card):
        return {normal(word) for word in card['line'].split('/')}

    match_words=[(q,aliases(q),normal(q['clue'])) for q in distinct['match']]
    matches=[]
    for group in combinations(match_words,counts['match']):
        words=set().union(*(entry[1] for entry in group))
        if len(words)!=sum(len(entry[1]) for entry in group) or len({entry[2] for entry in group})!=len(group):
            continue
        items=tuple(entry[0] for entry in group)
        matches.append((items,words,priority(items,records)))
    spells=[(group,{q['answer'] for q in group},priority(group,records))
            for group in combinations(distinct['spell'],counts['spell'])
            if len({normal(q['clue']) for q in group})==len(group) and len({q['answer'] for q in group})==len(group)]
    best=None
    best_rank=None
    eligible={mode:set() for mode in SKILLS}
    for (matched,seen,mrank),(spelled,words,srank) in product(matches,spells):
        if seen & words:
            continue  # Don't show a spelling answer on the recognition board.
        eligible['match'].update(q['key'] for q in matched)
        eligible['spell'].update(q['key'] for q in spelled)
        rank=tuple(a+b for a,b in zip(mrank,srank))
        if best_rank is None or rank>best_rank:
            best,best_rank=[*matched,*spelled],rank
    if best is None:
        return None,None
    for kind in ('phrase','sentence'):
        if counts[kind]:
            eligible[kind].update(q['key'] for q in distinct[kind])
            best.extend(max(combinations(distinct[kind],counts[kind]),key=lambda qs:priority(qs,records)))
    return best,{kind:sorted(keys) for kind,keys in eligible.items()}


def selection_summary(questions, records):
    counts=Counter(reason(q,records) for q in questions)
    return {kind:counts[kind] for kind in ('new','remedial','revisit')}


def coverage(eligible, records):
    skills={kind:dict(seen=sum(key in records for key in keys),total=len(keys)) for kind,keys in eligible.items()}
    return dict(seen=sum(row['seen'] for row in skills.values()),total=sum(row['total'] for row in skills.values()),skills=skills)


def remember(progress,run):
    """Merge one settled round, including the last legacy round if available."""
    if run.get('history_recorded'):
        return
    history=progress.setdefault('history',{}).setdefault(run['lesson']['id'],dict(attempts=0,records={}))
    history['attempts']+=1
    records=history['records']
    for q in run['questions']:
        if q['first'] is None:
            continue  # Incomplete items in an interrupted attempt aren't evidence.
        key=q.get('key') or question_key(q)
        prior=records.get(key,{})
        records[key]=dict(tries=prior.get('tries',0)+1,last=history['attempts'],due=q['first'] is False)
    run['history_recorded']=True
    if run.get('eligible') and run.get('result') is not None:
        run['result']['coverage']=coverage(run['eligible'],records)
