"""Prepare same-book sense choices for independent review, never approve them."""
from collections import defaultdict
import re

from deci.course_approval import approved


def usage_check(anchor, en, zh, meaning):
    """Restrict known false matches even when the same spelling is available."""
    text, pos = meaning['zh'], meaning['pos']
    if anchor == 'water' and en in ('in the water', 'The ducks swim in the water.',
                                    'Please drink some warm water.'):
        if pos not in ('', 'n.') or not re.search(r'(?:^|[,，、；;])水(?:$|[,，、；;])', text):
            return '此处指水，不能关联动词“浇水”。'
    if anchor == 'fish' and en in ('for the fish', 'Here is some food for the fish.',
                                   'The little fish can swim fast.'):
        if not re.search(r'鱼(?!肉)', text) or '钓鱼' == text:
            return '此处为活鱼，不能关联鱼肉或钓鱼。'
    if anchor == 'decrease' and 'a sharp decrease' in en and pos != 'n.':
        return 'a sharp decrease 要核对名词义及重音。'
    if anchor == 'weekly' and 'weekly meeting' in en and pos != 'adj.':
        return 'weekly 修饰 meeting，不能关联名词“周刊”。'
    if anchor in ('balance', 'harvest', 'frame') and pos and pos != 'n.':
        return '核对名词用法，排除同形动词。'
    if anchor == 'frame' and 'wooden frame' in en and '画面' in text:
        return '指装画的框，不能混用“画面”。'
    if anchor == 'riddle' and '谜语' in zh and '谜语' not in text:
        return '该练习指具体的谜语。'
    if anchor == 'dignity' and '尊严' in zh and '尊严' not in text:
        return '核对“尊严”义。'
    if anchor == 'fiction' and '科幻小说' in zh and '小说' not in text:
        return '核对小说义，不能关联虚构的事。'
    return ''


def annotate(rows, targets):
    for row in rows:
        anchor, en, zh = row['anchor'], row['en'], row['zh']
        choices, issues = [], []
        for ident, word in targets[anchor]:
            for number, meaning in enumerate(word['senses'], 1):
                issue = usage_check(anchor, en, zh, meaning)
                if issue:
                    issues.append(issue)
                    continue
                choices.append(dict(anchor_id=ident, anchor_sense=number, anchor_meaning=meaning,
                                    anchor_fingerprint=word['fingerprint'], page=word['page']))
        row['choices'] = choices
        if not choices:
            row['focus'] = issues[0] if issues else '本册目标词没有可用的已审记录，须先核对词条。'
            row['comparison_only'] = True
        elif (('brother' in en and '哥哥' in zh) or ('sister' in en and '姐姐' in zh)):
            row['focus'] = '原英文未说明长幼，复核亲属称谓与译文。'
        elif 'story book' in en:
            row['focus'] = '复核复合词写法及能否单独训练 book。'
        elif anchor == 'frame':
            row['focus'] = '原书“框架”与本句“画框”的对应需另核。'
        elif len(choices) > 1:
            row['focus'] = '本册有多个候选，请核对实际所指的词条及义项。'
        else:
            row['focus'] = ''
        yield row


def review_rows(conn, rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row['edition']].append(row)
    for edition, group in grouped.items():
        targets = defaultdict(list)
        for ident, word in sorted(approved(conn, edition).items()):
            if word['kind'] == 'target':
                targets[word['en'].casefold()].append((ident, word))
        yield from annotate(group, targets)
