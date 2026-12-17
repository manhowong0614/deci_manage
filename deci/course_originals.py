"""Supplementary dictionary examples. They never enter the PDF corpus or game prompts."""
import re
import unicodedata
from collections import Counter, defaultdict

from .course_approval import SAFE_AUDIO, approved, digest


def identity(name):
    return ' '.join(unicodedata.normalize('NFKC', name or '').casefold().split())


def surface(term, text):
    match = re.search(r"(?<![a-z'-])"+re.escape(term)+r"(?![a-z'-])", text, flags=re.I)
    return match[0] if match else ''


def fingerprint(item, number, en, zh, author):
    if (item.get('kind')!='target' or type(number) is not int or not 1<=number<=len(item['senses'])
            or not identity(author) or not surface(item['en'], en) or not en.endswith(('.', '!', '?'))
            or not re.search('[\u3400-\u9fff]', zh) or not zh.endswith(('。','！','？'))):
        raise ValueError('Expected a released word, exact sense and complete bilingual example')
    return digest('original-v1',item['fingerprint'],number,en,zh,author)


def decision_hash(fp, author, reviewer, reason, asset):
    if (not identity(reviewer) or identity(author)==identity(reviewer) or not asset
            or not (reason or '').strip()):
        raise ValueError('An independent reviewer, rationale and recording are required')
    return digest(fp,reviewer,reason,asset)


def originals(conn, edition, pairs, target=None, problems=None):
    """Only fill shortages, up to two distinct contexts per sense. Prefer textbook evidence."""
    index = approved(conn, edition)
    if not index:
        return []
    seen, counts = defaultdict(set), Counter()
    def normalized(text):
        return ' '.join(text.casefold().split()).rstrip('.?!')
    for word, sid, _, number in pairs:
        key = normalized(index[sid]['en'])
        if key not in seen[word]:
            counts[word,number] += 1
            seen[word].add(key)
    sql = f"""SELECT o.target_id,o.sense_no,o.text_en,o.text_zh,o.author,o.fingerprint,
            o.reviewer,o.reason,a.id,o.decision_hash
        FROM deci_course_original_example o JOIN deci_course_review_item r ON o.target_id=r.id
        LEFT JOIN deci_content_asset a ON a.id=o.asset_id AND a.kind='audio' AND {SAFE_AUDIO} AND a.edition_id=r.edition_id
        WHERE o.state='approved' AND r.edition_id=?"""
    if target:
        sql += ' AND o.target_id=?'
    sql += ' ORDER BY o.target_id,o.sense_no,o.fingerprint'
    result = []
    for word,n,en,zh,author,fp,reviewer,reason,asset,decision in conn.execute(
            sql, (edition,target) if target else (edition,)):
        item = index.get(word, {})
        try:
            valid = (fp==fingerprint(item,n,en,zh,author)
                     and decision==decision_hash(fp,author,reviewer,reason,asset))
        except ValueError:
            valid = False
        if not valid:
            if problems is not None:
                problems.append((word,fp,'invalid_original'))
            continue
        key = normalized(en)
        if key in seen[word] or counts[word,n]>=2:
            continue
        seen[word].add(key)
        counts[word,n] += 1
        result.append(dict(target=word,sense_no=n,en=en,zh=zh,form=surface(item['en'],en),
                           asset=asset,id='original-'+fp))
    return result
