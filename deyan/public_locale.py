import re
from unicodedata import normalize
from urllib.parse import urlsplit

from flask import current_app, request
from werkzeug.exceptions import HTTPException


LANGUAGES = ('zh-CN', 'en')
COOKIE_NAME = 'deyan_locale'
RETURN_PATHS = {'/', '/learn', '/learn/', '/courses', '/courses/junior', '/courses/senior',
                '/practice', '/help', '/login', '/register'}


def public_locale():
    value = request.cookies.get(COOKIE_NAME)
    return value if request.blueprint != 'admin' and value in LANGUAGES else 'zh-CN'


def translate(chinese, english):
    return english if public_locale() == 'en' else chinese


LEARNER_UI = {
    '得 · 成长':'Growth','得 · 词汇':'Vocabulary','得 · 应试':'Exam practice','得 · 复盘':'Review',
    '得 · 成长子菜单':'Growth submenu','得言学习首页':'Deyan learning home','学习空间':'Learning workspace','学习导航':'Learning navigation',
    '初中英语':'Middle School English','高中英语':'High School English','高考英语':'Gaokao English',
    '大学英语四级':'CET-4','大学英语六级':'CET-6','考研英语':'Postgraduate English','场景英语':'Everyday English',
    '高中题型专栏':'High School Topic Practice','初中题型专栏':'Middle School Topic Practice',
    '高中真题模拟':'High School Practice Exams','初中真题模拟':'Middle School Practice Exams',
    '高中英语真题库':'High School Practice Exams','初中英语真题库':'Middle School Practice Exams',
    '题型专栏':'Topic Practice','题型专项':'Topic Practice','真题模拟':'Practice Exams','课程作答':'Answer Questions',
    '练习方式':'Practice mode','选择题型':'Question type','全部题型':'All topics','试卷类别':'Paper type',
    '全部试卷':'All papers','历年真题':'Past papers','模拟卷':'Mock exams','专项练习':'Topic practice',
    '更多筛选':'More filters','按名称搜索':'Search by title','搜索题库':'Search the bank','重试':'Retry','全部':'All',
    '年级':'Grade','来源':'Source','已筛选':'Filters applied','应用筛选':'Apply filters','清除筛选':'Clear filters',
    '全部公开':'All public materials','用户分享':'Shared by a learner','推荐排序':'Recommended',
    '最多人学':'Most popular','最新上架':'Most recent','课程包排序':'Sort practice materials','查看全部':'View all',
    '返回题型总览':'Back to topics','返回':'Back to ','试卷列表':'Papers','专项列表':'Topics','词汇库':'Vocabulary library',
    '月度榜单':'Monthly rankings','月度热榜':'Monthly rankings','本周主编精选':'This Week’s Picks','热榜口径':'How rankings work',
    '查看完整榜单':'View full rankings','近 30 天大家都在学':'Popular in the last 30 days','近 30 天暂无练习记录':'No practice in the last 30 days',
    '近 30 天':'Last 30 days','人在学':'learners','上一页':'Previous','下一页':'Next','加载中…':'Loading…',
    '榜单暂时无法加载。':'Could not load the rankings.','关闭':'Close','近期暂无精选':'No picks yet',
    '暂无符合条件的练习':'No matching practice materials','此栏目还没有发布资料':'No materials have been published yet',
    '此栏目还没有发布词包':'No word lists have been published yet','暂无符合条件的词包':'No matching word lists',
    '你还没有上传符合条件的练习':'No matching uploaded materials',
    '阅读理解':'Reading comprehension','阅读':'Reading','听力':'Listening','听力材料':'Listening material','阅读表达':'Reading response',
    '七选五':'Sentence insertion','段落匹配':'Paragraph matching','完形填空':'Cloze','语法':'Grammar','语法填空':'Grammar completion',
    '语法与词汇':'Grammar and vocabulary','选词填空':'Word choice','单项填空':'Multiple-choice grammar','短文改错':'Error correction',
    '语言运用':'Use of English','写作':'Writing','书面表达':'Writing','概要写作':'Summary writing','情景作文':'Situational writing',
    '开放作文':'Open-ended writing','读后续写':'Story continuation','应用文':'Practical writing','应用文写作':'Practical writing','翻译':'Translation',
    '综合卷':'Full paper','其他题目':'Other questions','全卷答题':'Full paper','整卷':'Full paper','词汇':'Vocabulary',
    '语音知识':'Phonetics','单词拼写':'Spelling','用户分享':'Shared by a learner',
    '我的题库':'My question bank','我的答卷':'My answer sheets','错题本':'Mistakes','生词本':'Saved words','笔记本':'Notebook',
    '作答记录':'Answer history','查看作答':'Review answers','查看我的作答':'Review my answers','继续作答':'Resume','已交卷':'Submitted',
    '已作答':'Answered','进行中':'In progress','暂无答卷':'No answer sheets yet','已停止共享的题目':'Practice material is no longer shared',
    '交卷时间':'Submission date','最新交卷':'Latest first','最早交卷':'Earliest first','去选题':'Find practice',
    '展开菜单':'Expand menu','收起菜单':'Collapse menu','我的账号':'My account','个人资料':'Personal profile','账号设置':'Account settings',
    '学生':'Student','老师':'Teacher','家长':'Parent','主题':'Theme','浅色模式':'Light mode','深色模式':'Dark mode','退出登录':'Sign out',
    '语言':'Language','题目大纲':'Question outline','词汇表':'Word list','查看原卷':'View original','下载原题':'Download original',
    '打开原题':'Open original','下载试卷':'Download paper','按卷作答':'Answer from the original paper','按原卷作答':'Answer from the original paper',
    '相关课程':'Related practice','暂无热门推荐':'No popular recommendations yet','分享给好友':'Share','本卷排行榜':'Paper leaderboard',
    '评论区':'Comments','写评论':'Write a comment','暂无评分':'Not rated yet','还没有评论':'No comments yet','开始作答':'Start',
    '开始自测':'Start self-test','题目材料':'Source material','题目作答':'Answer questions','写译任务':'Writing task',
    '保持全屏':'Stay in full screen','退出全屏':'Exit full screen','全屏作答':'Full screen','看材料':'Read material',
    '去作答':'Answer','私人笔记':'Private notes','保存笔记':'Save notes','仅自己可见':'Only you can see this',
    '作答会自动保存':'Answers save automatically','开始计时':'Start timer','限时考试':'Timed exam','答题卡':'Answer sheet',
    '上一组':'Previous group','下一组':'Next group','上一题':'Previous question','下一题':'Next question',
    '保存草稿，稍后继续':'Save draft and continue later','交卷看结果':'Submit and view results','结果':'Results',
    '选择题':'Multiple choice','填空题':'Gap fill','书面作答':'Written answer','自由作答':'Open response',
    '限时答卷已提交':'Timed exam submitted','答卷已提交':'Answer sheet submitted','返回试卷':'Back to paper',
    '提交的作答':'Your answer','参考作答':'Sample answer','正确答案':'Correct answer','所选答案':'Your choice',
    '未提供标准答案，本题不计分。':'No answer key is available. This question is not scored.',
}


SECTION_NUMBER = dict(zip('一二三四五六七八九十', map(str,range(1,11))))
ENGLISH_REGIONS = dict(zip('北京 上海 天津 浙江 江苏 山东 广东 福建 重庆 四川 湖南 湖北 安徽 江西 辽宁 海南'.split(),
                           'Beijing Shanghai Tianjin Zhejiang Jiangsu Shandong Guangdong Fujian Chongqing Sichuan Hunan Hubei Anhui Jiangxi Liaoning Hainan'.split()))


def english_edition(value):
    """Translate controlled printed edition labels, not question content."""
    value = re.sub(r'\s+', '', normalize('NFKC', value))
    if match := re.fullmatch(r'(全国|新课标|新高考|新教材|新课)(III|II|I|[123甲乙丙])?卷?', value):
        series = {'全国':'National','新课标':'New Curriculum Standard','新课':'New Curriculum Standard',
                  '新高考':'New Gaokao','新教材':'New Textbook'}[match[1]]
        suffix = {'1':'I','2':'II','3':'III','甲':'A','乙':'B','丙':'C'}.get(match[2],match[2])
        return series + (f' Paper {suffix}' if suffix else ' Paper')
    if match := re.fullmatch(r'([\u4e00-\u9fff]{2})(卷|·春考|·秋考)?',value):
        if region := ENGLISH_REGIONS.get(match[1]):
            qualifier = {'·春考':' · Spring','·秋考':' · Autumn'}.get(match[2],'')
            return f'{region} Paper{qualifier}'
    if match := re.fullmatch(r'(浙江)(\d{1,2})月',value):
        return f'Zhejiang Paper ({match[2]}/12)' if match[2]!='1' else 'Zhejiang Paper · January'
    return {'春考':'Spring','秋考':'Autumn','机考无听力':'No listening section',
            '原卷版':'Original edition','空白卷':'Blank paper'}.get(value)


def exam_title_en(title):
    """Use English display names for recognized exam titles; keep custom titles intact."""
    title = normalize('NFKC',title).strip()
    match = re.fullmatch(r'((?:19|20)\d{2})年?高考(?:英语(?:试卷|试题)?|([\u4e00-\u9fff]{2})卷英语)((?:\s*\([^()]+\))*)',title)
    if not match:
        return None
    labels = ([match[2]] if match[2] else []) + re.findall(r'\(([^()]+)\)', match[3])
    parts = [english_edition(label) for label in labels]
    if None in parts:
        return None
    return ' · '.join([f'{match[1]} Gaokao English', *parts])


def topic_english(value):
    return LEARNER_UI.get(value, '')


def learner_ui(value):
    if public_locale()!='en' or not isinstance(value,str):
        return value
    if value in LEARNER_UI:
        return LEARNER_UI[value]
    # Original exam prompts and document text do not pass through this helper.
    if match := re.fullmatch(r'阅读理解 ([A-F]) 篇',value):
        return f'Reading passage {match[1]}'
    if match := re.fullmatch(r'听力(?:第([一二三四五六七八九十\d]+)节| ([A-F]) 节)?(?: · 材料 (\d+))?',value):
        index = match[1] or match[2]
        return ('Listening section '+SECTION_NUMBER.get(index,index) if index else 'Listening') + (f' · Clip {match[3]}' if match[3] else '')
    if match := re.fullmatch(r'(.+) · ([一二三四五六七八九十A-F\d]+) 节',value):
        return f'{learner_ui(match[1])} · Section {SECTION_NUMBER.get(match[2],match[2])}'
    if text := exam_title_en(value) or english_edition(value):
        return text
    return value


def return_path(value):
    if not value or len(value) > 1024 or '\\' in value or any(ord(char) < 32 for char in value):
        return '/'
    if not value.startswith('/') or value.startswith('//'):
        return '/'
    target = urlsplit(value)
    if target.netloc or target.scheme:
        return '/'
    if target.path in RETURN_PATHS:
        return value
    if target.path.startswith('/learn/'):
        try:
            endpoint,_ = current_app.url_map.bind(request.host).match(target.path,method='GET')
        except HTTPException:
            return '/'
        if endpoint.split('.',1)[0] in ('library','study','bank'):
            return value
    if target.path=='/study' and target.fragment.startswith('/'):
        return value
    return '/'
