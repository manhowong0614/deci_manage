"""Prepare same-book sense choices for independent review, never approve them."""
from collections import defaultdict
import re

from deci.course_approval import approved


def usage_check(anchor, en, zh, meaning):
    """Restrict known false matches even when the same spelling is available."""
    text, pos = meaning['zh'], meaning['pos']
    if (('brother' in en and '哥哥' in zh and 'older brother' not in en)
            or ('sister' in en and '姐姐' in zh and 'older sister' not in en)):
        return '英文未交代长幼，当前译文指定了长幼，须先核对修订稿。'
    if anchor in ('yellow', 'white'):
        colour = '黄色' if anchor=='yellow' else '白色'
        if 'in '+anchor in en:
            if pos not in ('','n.') or text not in (colour, colour+'(的)', colour+'（的）'):
                return 'in 后指颜色，缺少可确认的颜色名词义。'
        elif 'yellow duck' in en or 'white rabbit' in en:
            if pos not in ('','adj.') or text==colour:
                return '此处修饰名词，须核对形容词义。'
    if anchor=='balance' and 'keep a balance' in en and '平衡' not in text:
        return '工作与休息之间保持平衡，不能选“均匀”。'
    if anchor=='harvest' and 'good harvest' in en and '季节' in text:
        return '表示收成，不能选收获季节。'
    if anchor=='theory' and 'in theory' in en and '理论' not in text:
        return 'in theory 表示理论上，不能选某一具体学说。'
    if anchor=='shadow' and 'cast a shadow' in en and '背光处' in text:
        return '指树投下的影子，不能选背光处。'
    if anchor == 'water' and en in ('in the water', 'The ducks swim in the water.',
                                    'Please drink some warm water.'):
        if pos not in ('', 'n.') or not re.search(r'(?:^|[,，、；;])水(?:$|[,，、；;])', text):
            return '此处指水，不能关联动词“浇水”。'
    if anchor == 'fish' and en in ('for the fish', 'Here is some food for the fish.',
                                   'The little fish can swim fast.'):
        if pos not in ('', 'n.') or not re.search(r'(?<![钓捕])鱼(?!肉)', text):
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
