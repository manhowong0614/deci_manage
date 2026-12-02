"""Store allowed rich-text markup without changing the format of old plain notes."""
import re
from html import escape
from html.parser import HTMLParser

from markupsafe import Markup

PREFIX = 'deyan-note-html-v1\n'
TEXT_LIMIT = 12000
STORAGE_LIMIT = 60000
TAGS = {'b', 'strong', 'i', 'em', 'u', 'ol', 'ul', 'li', 'p', 'div', 'br', 'span', 'font'}
BLOCKS = {'li', 'p', 'div'}
NOTE_FONTS = {'Microsoft YaHei':'微软雅黑','SimSun':'宋体','KaiTi':'楷体','Arial':'Arial','Times New Roman':'Times New Roman'}
NOTE_SIZES = {'2':'13px','3':'16px','4':'18px','5':'24px','6':'32px'}
NOTE_COLORS = {'#334155':'深灰','#b91c1c':'红色','#9a4807':'橙色','#087443':'绿色','#155ab6':'蓝色','#7049ac':'紫色'}
FAMILY_NAMES = {family.casefold():family for family in NOTE_FONTS}
SIZE_NAMES = {**NOTE_SIZES, **dict(zip(('small','medium','large','x-large','xx-large'),NOTE_SIZES.values()))}


def color_value(value):
    value = value.strip().lower()
    if re.fullmatch(r'#[0-9a-f]{6}',value):
        return value
    if match := re.fullmatch(r'rgb\(\s*(\d{1,3}),\s*(\d{1,3}),\s*(\d{1,3})\s*\)',value):
        levels = tuple(map(int,match.groups()))
        if max(levels) <= 255:
            return '#%02x%02x%02x' % levels
    return ''


def text_styles(tag, attrs):
    attrs = dict(attrs)
    if tag=='font':
        declarations = {'font-family':attrs.get('face'),'font-size':attrs.get('size'),'color':attrs.get('color')}
    else:
        declarations = {name.strip().lower():value for item in (attrs.get('style') or '').split(';')
                        if ':' in item for name,value in [item.split(':',1)]}
    styles = {}
    if family := FAMILY_NAMES.get((declarations.get('font-family') or '').strip().strip('"\'').casefold()):
        styles['font-family'] = f"'{family}'"
    size = (declarations.get('font-size') or '').strip().lower()
    if size in NOTE_SIZES.values() or size in SIZE_NAMES:
        styles['font-size'] = SIZE_NAMES.get(size,size)
    if color := color_value(declarations.get('color') or ''):
        styles['color'] = color
    return ';'.join(f'{name}:{value}' for name,value in styles.items())


class NoteHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.output, self.plain = [], [], []

    def handle_starttag(self, tag, attrs):
        if tag == 'br':
            self.output.append('<br>')
            self.plain.append('\n')
        elif tag in TAGS and len(self.tags) < 64:
            converted = 'span' if tag=='font' else tag
            style = text_styles(tag,attrs) if converted=='span' else ''
            attribute = f' style="{escape(style)}"' if style else ''
            self.output.append(f'<{converted}{attribute}>')
            self.tags.append((tag,converted))

    def handle_endtag(self, tag):
        if any(source==tag for source,_ in self.tags):
            while self.tags:
                source,closing = self.tags.pop()
                self.output.append(f'</{closing}>')
                if closing in BLOCKS:
                    self.plain.append('\n')
                if source == tag:
                    break

    def handle_data(self, data):
        self.output.append(escape(data, quote=False))
        self.plain.append(data)

    def finish(self):
        self.close()
        while self.tags:
            self.handle_endtag(self.tags[-1][0])
        return ''.join(self.output), ''.join(self.plain)


def sanitized(source):
    parser = NoteHTML()
    parser.feed(source)
    return parser.finish()


def store_note(body, rich):
    if not rich:
        if len(body) > TEXT_LIMIT:
            raise ValueError('笔记最多 12000 字。')
        return body
    if len(body.encode('utf-8')) > STORAGE_LIMIT:
        raise ValueError('笔记内容或格式过多，请精简后保存。')
    markup, plain = sanitized(body)
    if len(plain) > TEXT_LIMIT:
        raise ValueError('笔记最多 12000 字。')
    if not plain.strip():
        return ''
    encoded = PREFIX + markup
    if len(encoded.encode('utf-8')) > STORAGE_LIMIT:
        raise ValueError('笔记内容或格式过多，请精简后保存。')
    return encoded


def note_view(body):
    if not body.startswith(PREFIX):
        return Markup.escape(body), body
    html, plain = sanitized(body[len(PREFIX):])
    return Markup(html), plain.rstrip('\n')
