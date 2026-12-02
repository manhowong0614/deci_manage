import re
from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from deyan.models import CatalogSearch, utcnow
from deyan.public_locale import LEARNER_UI, public_locale
from ext import db


TOPIC_LABELS = {'阅读':'阅读理解','段落匹配':'七选五','完形填空':'完形填空','语法':'语法','语法填空':'语法填空','听力':'听力',
                '写作':'写作','读后续写':'读后续写','应用文写作':'应用文写作','书面表达':'书面表达','概要写作':'概要写作',
                '阅读表达':'阅读表达','选词填空':'选词填空'}
PAPER_LABELS = {'exam':'历年真题','mock':'模拟卷'}


def search_key(term, section):
    term = term.strip().casefold()
    if section=='papers':
        if re.fullmatch(r'(?:19|20)\d{2}', term):
            return 'year:'+term
        labels = PAPER_LABELS
    elif section=='specials':
        labels = TOPIC_LABELS
    else:
        return None
    for key,label in labels.items():
        aliases = {label,LEARNER_UI.get(label,label),key}
        if key=='段落匹配':
            aliases.update(('段落匹配','Paragraph matching'))
        if key=='应用文写作':
            aliases.add('应用文')
        if term in {x.casefold() for x in aliases}:
            return key
    return None


def record_search(section, stage, term, learner_id):
    keyword = search_key(term,section)
    if not keyword:
        return
    day = (utcnow()+timedelta(hours=8)).date()
    row = db.session.get(CatalogSearch,(section,stage,keyword,day,learner_id))
    if not row:
        db.session.add(CatalogSearch(section=section,stage=stage,keyword=keyword,day=day,learner_id=learner_id))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()  # Concurrent retries for the same learner and keyword.


def hints(section, stage, fallback):
    labels = TOPIC_LABELS if section=='specials' else PAPER_LABELS
    window = (utcnow()+timedelta(hours=8)).date()-timedelta(days=29)
    counts = func.count(func.distinct(CatalogSearch.learner_id))
    ranked = db.session.scalars(db.select(CatalogSearch.keyword).where(CatalogSearch.stage==stage,
        CatalogSearch.section==section,CatalogSearch.day>=window).group_by(CatalogSearch.keyword)
        .order_by(counts.desc(),CatalogSearch.keyword).limit(3)).all()
    result = []
    for key in dict.fromkeys([*ranked,*fallback]):
        label = key[5:] if key.startswith('year:') else labels.get(key)
        if label:
            if key=='段落匹配' and stage!='senior':
                label = '段落匹配'
            result.append(dict(text=LEARNER_UI.get(label,label) if public_locale()=='en' else label, popular=key in ranked))
        if len(result)==3:
            break
    return result
