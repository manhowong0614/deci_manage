"""得词 browser learning area."""
from flask import Blueprint, abort, g, render_template

deci = Blueprint('deci', __name__, url_prefix='/deci', static_folder='static',
                 template_folder='templates')

PAGES = {
    'home': '挑战主页', 'library': '我的词库', 'rank': '个人排行', 'profile': '我的',
    'game': '单词配对', 'play': '词汇挑战', 'route': '选关地图', 'book': '教材挑战',
    'settings': '教材与学习设置', 'shop': '发现小铺', 'clinic': '错词处方',
    'daily': '每日挑战赛',
}
TABS = {'home': '挑战', 'library': '词库', 'rank': '排行', 'profile': '我的'}


@deci.get('', defaults={'page': 'home'}, strict_slashes=False)
@deci.get('/<page>')
def screen(page):
    if page not in PAGES:
        abort(404)
    owner = str(g.learner.id) if g.learner else 'guest'
    if page == 'daily':
        return render_template('deci/daily.html', owner=owner)
    return render_template('deci/screen.html', page=page, title=PAGES[page],
                           tabs=TABS, owner=owner)
