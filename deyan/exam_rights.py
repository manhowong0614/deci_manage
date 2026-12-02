"""Local triage of copyright declarations. A document's claims are not proof of permission."""
import io
import re
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from deyan.exam_import import W, xml

URL = re.compile(r'https?://[^\s<>"“”]+',re.I)
BLOCKS = {
    '禁止转载或仅限个人使用': re.compile(r'禁止(?:转载|转发|公开传播|商用|改编)|仅供(?:个人|内部)(?:学习|使用)|未经.{0,16}(?:不得|禁止).{0,12}(?:转载|传播|改编|复制)|all rights reserved|for personal use only|no redistribution',re.I),
    '非商业或禁止演绎条款': re.compile(r'\bCC[\s-]*(?:BY[\s-]*)?(?:NC|ND)(?:\b|[-\s])|\bCC[\s-]*BY[\s-]+(?:SA[\s-]+)?(?:NC|ND)\b|不允许商业使用|不得用于商业用途|不得演绎',re.I),
}


def cc_label(url):
    try:
        u = urlsplit(url.rstrip('.,;。；，)]）'))
        if u.scheme not in ('http','https') or u.netloc.casefold() not in ('creativecommons.org','www.creativecommons.org'):
            return None
    except ValueError:
        return None
    segments = u.path.lower().strip('/').split('/')
    if len(segments)<3 or not re.fullmatch(r'\d\.\d',segments[2]):
        return None
    section, kind, version = segments[:3]
    if section=='licenses' and kind in ('by','by-sa','by-nc','by-nc-sa','by-nc-nd','by-nd','by-nd-nc'):
        return f'CC {kind.upper()} {version}'
    if section=='publicdomain' and kind in ('zero','mark'):
        return f'CC0 {version}' if kind=='zero' else f'公有领域标识 {version}'
    return None


def scan_docx(data):
    fragments = []
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            for path in archive.namelist():
                if path == 'word/document.xml':
                    limit = 3*1024*1024
                elif path == 'docProps/core.xml' or re.fullmatch(r'word/(?:header|footer)\d+\.xml|word/_rels/document\.xml\.rels',path):
                    limit = 256*1024
                else:
                    continue
                root = xml(archive,path,limit)
                if path.endswith('.rels'):
                    fragments.extend(rel.get('Target','') for rel in root if rel.get('Type','').endswith('/hyperlink'))
                elif path.startswith('docProps/'):
                    fragments.extend(el.text or '' for el in root)
                else:
                    fragments.extend(''.join(el.text or '' for el in p.iter(f'{W}t')) for p in root.iter(f'{W}p'))
    except (BadZipFile, ET.ParseError, KeyError, OSError, UnicodeError, RuntimeError, ValueError):
        return {'state':'unverified','licenses':[],'restrictions':[],'incomplete':True}
    return classify_text('\n'.join(fragments))


def classify_text(text):
    licenses = sorted({label for link in URL.findall(text) if (label := cc_label(link))})
    restrictions = [label for label,pattern in BLOCKS.items() if pattern.search(text)]
    # URL patterns are authoritative names, but a link in a file does not show
    # that the document uploader was authorized to license the material.
    if any('-NC' in label or '-ND' in label for label in licenses) and '非商业或禁止演绎条款' not in restrictions:
        restrictions.append('非商业或禁止演绎条款')
    return {'state':'restricted' if restrictions else 'candidate' if licenses else 'unverified',
            'licenses':licenses,'restrictions':restrictions}


def scan_attachment(asset):
    if asset is None:
        return {'state':'unverified','licenses':[],'restrictions':[],'incomplete':True}
    if asset.name.lower().endswith('.docx'):
        return scan_docx(asset.data)
    if asset.mime=='text/plain':
        return classify_text(asset.data.decode('utf-8-sig'))
    # Compressed PDF text and scanned pages are not searchable in the raw file.
    head,tail = asset.data[:262144],asset.data[-262144:]
    return {**classify_text((head+b'\n'+tail).decode('utf-8','ignore')),'incomplete':True}


def evidence(text, label):
    text = text.strip()
    if len(text)>450 or len(text)<8 or any(ord(c)<32 and c not in '\n\t' for c in text):
        raise ValueError(f'请填写可核查的{label}（8–450 字）。')
    return text


def require_review(scan, form, *, audio, splitting=False):
    if scan['state']=='restricted':
        raise ValueError('检出可能冲突的使用限制，当前文件不能发布。请改用有明确许可的资料。')
    if form.get('rights_reviewed')!='yes':
        scope = '公开发布、按题型拆分及其中的第三方材料' if splitting else '公开发布及使用所附材料'
        raise ValueError(f'请先核对授权范围是否包含{scope}。')
    origin = evidence(form.get('rights_evidence',''),'文档授权依据链接或凭证')
    sound = evidence(form.get('audio_evidence',''),'听力音频授权依据') if audio else ''
    return {'document':scan,'evidence':origin,'audio_evidence':sound}
