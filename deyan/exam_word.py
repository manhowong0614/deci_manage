"""The portion of Word formatting used by the responsive exam reader."""
import re

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
BLANK = re.compile(r'_{2,}\s*([0-9０-９]{1,3})\s*_{2,}')
FONT_FAMILIES = {
    'Times New Roman': '"Times New Roman",serif', 'Cambria': 'Cambria,serif',
    'Georgia': 'Georgia,serif', 'Arial': 'Arial,sans-serif', 'Calibri': 'Calibri,sans-serif',
    '宋体': 'SimSun,"Songti SC",serif', 'SimSun': 'SimSun,"Songti SC",serif',
    '仿宋': 'FangSong,STFangsong,serif', '楷体': 'KaiTi,STKaiti,serif',
    '黑体': 'SimHei,"Heiti SC",sans-serif', '微软雅黑': '"Microsoft YaHei",sans-serif',
}


def node(parent, name):
    return parent.find(f'{W}{name}') if parent is not None else None


def value(element, name='val'):
    return element.get(f'{W}{name}') if element is not None else None


def number(raw):
    return int(raw) if raw and re.fullmatch(r'-?[0-9]{1,7}', raw) else None


def measure(raw, factor=20, low=0, high=144, unit='pt'):
    n = number(raw)
    return f'{max(low, min(high, n/factor)):g}{unit}' if n is not None else None


def merge(elements, names):
    props = {}
    for element in elements:
        for name in names:
            child = node(element, name)
            if child is not None:
                props.setdefault(name, {}).update(child.attrib)
                if name in ('b', 'i', 'u', 'strike') and value(child) is None:
                    props[name][f'{W}val'] = 'single' if name == 'u' else '1'
    return {name: {key.removeprefix(W): val for key, val in data.items()} for name, data in props.items()}


def paragraph_css(elements):
    props = merge(elements, ('jc', 'ind', 'spacing'))
    css = {}
    align = props.get('jc', {}).get('val')
    if align in ('left', 'right', 'center', 'both', 'distribute', 'start', 'end'):
        css['text-align'] = 'justify' if align in ('both','distribute') else align
    indent = props.get('ind', {})
    left = measure(indent.get('start', indent.get('left')))
    right = measure(indent.get('end', indent.get('right')))
    first = measure(indent.get('firstLineChars'), 100, -6, 8, 'em') or measure(indent.get('firstLine'), 20, -72)
    hanging = measure(indent.get('hangingChars'), 100, 0, 8, 'em') or measure(indent.get('hanging'), 20, 0, 72)
    if first or hanging:
        css['text-indent'] = first or f'calc(-1 * {hanging})'
    if left or hanging:
        css['margin-inline-start'] = f'max({left or "0pt"},{hanging})' if hanging else left
    if right:
        css['margin-inline-end'] = right
    space = props.get('spacing', {})
    for field, side in (('before','start'), ('after','end')):
        val = measure(space.get(field+'Lines'),100,0,4,'em') or measure(space.get(field),20,0,64)
        if val:
            css['margin-block-' + side] = val
    line = space.get('line')
    if space.get('lineRule','auto') == 'auto':
        if (n := number(line)) is not None:
            css['line-height'] = f'{max(1, min(3,n/240)):g}'
    elif val := measure(line,20,8,72):
        css['line-height'] = f'max(1em,{val})'
    return css


def table_border(border):
    kind = value(border)
    if not kind:
        return None
    if kind in ('nil','none'):
        return '0'
    width = measure(value(border,'sz'),8,.25,6) or '0.5pt'
    color = value(border,'color') or ''
    ink = '#' + color if re.fullmatch(r'[0-9a-fA-F]{6}',color) and color!='000000' else 'currentColor'
    return f'{width} { {"double":"double","dotted":"dotted","dashed":"dashed"}.get(kind,"solid") } {ink}'


def word_table(table, read_children):
    tbl = node(table,'tblPr')
    grid = node(table,'tblGrid')
    widths = [max(0,number(value(col,'w')) or 0) for col in grid] if grid is not None else []
    total = sum(widths)
    width = node(tbl,'tblW')
    count = value(width,'w')
    actual = measure(count,50,0,100,'%') if value(width,'type')=='pct' else measure(count,20,0,1440)
    css = {'inline-size':f'min(100%,{actual})'} if actual and number(count) else {}
    if value(node(tbl,'jc'))=='center':
        css['margin-inline'] = 'auto'
    elif value(node(tbl,'jc'))=='right':
        css['margin-inline-start'] = 'auto'
    borders = node(tbl,'tblBorders')
    margins = node(tbl,'tblCellMar')
    rows, vertical = [], {}
    positions = ('top','right','bottom','left')
    for tr in table.findall(f'{W}tr'):
        index, new_vertical, cells = 0, {}, []
        for tc in tr.findall(f'{W}tc'):
            cp = node(tc,'tcPr')
            span = max(1,min(32,number(value(node(cp,'gridSpan'))) or 1))
            merge = node(cp,'vMerge')
            if merge is not None and value(merge)!='restart' and index in vertical:
                cell = vertical[index]
                cell['rows'] += 1
                new_vertical[index] = cell
                index += span
                continue
            cell_css = {}
            cb, cm = node(cp,'tcBorders'), node(cp,'tcMar')
            for side in positions:
                inner = side == 'top' and rows or side == 'left' and index
                family = 'insideH' if side == 'top' else 'insideV'
                border = table_border(node(cb,side)) or table_border(node(borders,family if inner else side))
                if border:
                    cell_css[f'border-{side}'] = border
                pad = value(node(cm,side),'w') or value(node(margins,side),'w')
                if length := measure(pad,20,0,30):
                    cell_css[f'padding-{side}'] = length
            align = value(node(cp,'vAlign'))
            if align in ('top','center','bottom'):
                cell_css['vertical-align'] = 'middle' if align=='center' else align
            cell = {'cols':span,'rows':1,'css':cell_css,'blocks':read_children(tc)}
            cells.append(cell)
            if merge is not None:
                new_vertical[index] = cell
            index += span
        rows.append(cells)
        vertical = new_vertical
    return {'table':rows,'columns':[round(100*n/total,4) for n in widths] if total else [],'css':css}


def run_css(elements, text=''):
    props = merge(elements, ('rFonts','sz','b','i','u','strike','vertAlign'))
    css = {}
    fonts = props.get('rFonts', {})
    east_asian = re.search(r'[\u2e80-\u9fff]', text)
    name = (fonts.get('eastAsia') if east_asian else fonts.get('ascii') or fonts.get('hAnsi'))
    if name in FONT_FAMILIES:
        css['font-family'] = FONT_FAMILIES[name]
    if size := measure(props.get('sz', {}).get('val'),2,7,36):
        css['font-size'] = size
    for key, prop, enabled, disabled in (('b','font-weight','700','400'), ('i','font-style','italic','normal')):
        if key in props:
            css[prop] = disabled if props[key].get('val') in ('0','false','off') else enabled
    if 'u' in props or 'strike' in props:
        decorations = []
        if 'u' in props and props['u'].get('val') not in ('none','0','false','off'):
            decorations.append('underline')
        if 'strike' in props and props['strike'].get('val') not in ('0','false','off'):
            decorations.append('line-through')
        css['text-decoration-line'] = ' '.join(decorations) or 'none'
    align = props.get('vertAlign', {}).get('val')
    if align in ('superscript','subscript'):
        css['vertical-align'] = 'super' if align == 'superscript' else 'sub'
        css['font-size'] = '0.75em'
    return css


def pieces(text):
    pos, tokens = 0, []
    for match in BLANK.finditer(text):
        if match.start() > pos:
            tokens.append({'text':text[pos:match.start()]})
        tokens.append({'text':match[0],'blank':int(match[1])})
        pos = match.end()
    if pos < len(text):
        tokens.append({'text':text[pos:]})
    return tokens


class WordStyle:
    def __init__(self, root):
        defaults = node(root,'docDefaults')
        self.default_p = node(node(defaults,'pPrDefault'),'pPr')
        self.default_r = node(node(defaults,'rPrDefault'),'rPr')
        self.styles = {value(s,'styleId'):s for s in root.findall(f'{W}style')} if root is not None else {}
        self.normal = next((key for key,s in self.styles.items()
                            if value(s,'type')=='paragraph' and value(s,'default') in ('1','true')),None)

    def inherited(self, style):
        chain, seen = [], set()
        while style in self.styles and style not in seen and len(chain)<24:
            seen.add(style)
            current = self.styles[style]
            chain.append(current)
            style = value(node(current,'basedOn'))
        return list(reversed(chain))

    def paragraph(self, p):
        direct = node(p,'pPr')
        chain = self.inherited(value(node(direct,'pStyle')) or self.normal)
        p_css = paragraph_css([self.default_p, *(node(s,'pPr') for s in chain), direct])
        base = [self.default_r, *(node(s,'rPr') for s in chain)]
        p_css.update(run_css(base))
        return p_css, base

    def run(self, run, base, text):
        direct = node(run,'rPr')
        chain = self.inherited(value(node(direct,'rStyle')))
        return run_css([*base, *(node(s,'rPr') for s in chain), direct],text)
