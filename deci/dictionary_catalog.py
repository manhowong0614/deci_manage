"""Navigation for the imported word books. The selectable identity is always book_slug."""
import re

CATEGORIES = {
    'primary': '小学同步教材', 'junior': '初中同步教材', 'junior_exam': '初中通用与中考',
    'senior': '高中同步教材', 'senior_exam': '高中通用与高考', 'university': '大学公共英语',
    'major': '英语专业考试', 'postgrad': '国内考研英语', 'language': '留学语言考试',
    'admissions': '海外升学考试', 'business': '商务英语', 'other': '其他词书',
}
SERIES = {
    'PEPXiaoXue': ('primary', '人教版'), 'PEPChuZhong': ('junior', '人教版'),
    'WaiYanSheChuZhong': ('junior', '外研社版'), 'ChuZhong': ('junior_exam', '初中与中考词汇'),
    'PEPGaoZhong': ('senior', '人教版'), 'BeiShiGaoZhong': ('senior', '北师大版'),
    'GaoZhong': ('senior_exam', '高中与高考词汇'), 'CET4': ('university', '大学四级'),
    'CET6': ('university', '大学六级'), 'Level4': ('major', '英语专四'), 'Level8': ('major', '英语专八'),
    'KaoYan': ('postgrad', '考研英语'), 'IELTS': ('language', '雅思'), 'TOEFL': ('language', '托福'),
    'SAT': ('admissions', 'SAT'), 'GRE': ('admissions', 'GRE'), 'GMAT': ('admissions', 'GMAT'),
    'BEC': ('business', 'BEC'),
}


def classification(book):
    family = book['book_slug'].partition('_')[0].removesuffix('luan')
    family = re.sub(r'^(PEP(?:XiaoXue|ChuZhong))\d+$', r'\1', family)
    category, series = SERIES.get(family, ('other', '其他词书'))
    title = book['title_zh'] or book['book_slug']
    grade = re.search(r'([一二三四五六七八九十\d]+年级)(上册|下册|全一册|全册)$', title)
    course = re.search(r'(选择性必修|选修|必修)([一二三四五六七八九十\d]+)$', title)
    section, label = '', title
    if grade:
        section, label = grade.groups()
    elif course:
        section, label = course.group(1), course.group()
    return dict(category_id=category, category_name=CATEGORIES[category], series_name=series,
                section_name=section, leaf_name=label)


def category_tree(books):
    categories = {}
    for book in books:
        fields = ('category_id','category_name','series_name','section_name','leaf_name')
        meta = {field:book[field] for field in fields} if 'category_id' in book else classification(book)
        key = meta['category_id']
        category = categories.setdefault(key, {})
        series = category.setdefault(meta['series_name'], {})
        series.setdefault(meta['section_name'], []).append(dict(book, **meta))
    items = []
    for key, name in CATEGORIES.items():
        if key not in categories:
            continue
        series = []
        for series_name, sections in categories[key].items():
            series.append(dict(name=series_name, sections=[dict(name=n, books=leaves) for n, leaves in sections.items()]))
        items.append(dict(id=key, name=name, series=series))
    return items
