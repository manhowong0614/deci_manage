"""Illustrated topic covers, rendered in memory and served directly from OSS."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter, defaultdict
import hashlib
import io
import os
from urllib.parse import quote, urlsplit
from urllib.request import urlopen

import click
from flask import g
from flask.cli import with_appcontext
from PIL import Image, ImageDraw

from deyan.models import CatalogSearch, TopicCover
from deyan.study import topic_name
from ext import db


TOPICS = {
    'reading': ('阅读理解', '阅读'), 'response': ('阅读表达',), 'matching': ('七选五', '段落匹配'),
    'cloze': ('完形填空',), 'grammar': ('语法填空', '语法', '单项填空', '语言运用'),
    'listening': ('听力',), 'letter': ('应用文', '应用文写作'), 'story': ('读后续写',),
    'summary': ('概要写作',), 'writing': ('写作', '书面表达', '情景作文', '开放作文'), 'word-choice': ('选词填空',),
}
TOPIC_MAP = {label:key for key,labels in TOPICS.items() for label in labels}
CAMPUS_TILES = {
    'reading': (0,1,8), 'response': (1,0,8), 'matching': (2,3,4), 'cloze': (3,2,4),
    'grammar': (4,3,2), 'listening': (5,5,5), 'letter': (6,7,6), 'story': (7,8,7),
    'summary': (8,0,1), 'writing': (8,6,7), 'word-choice': (2,4,3),
}
CAMPUS_COLLECTION = {
    'reading': ('reading',)*16,
    'reading_b': ('reading','response')*7+('reading',)*2,
    'matching': ('matching','matching','word-choice','matching')*4,
    'cloze_grammar': ('cloze','grammar')*8,
    'listening': ('listening',)*16,
    'writing': ('letter','letter','story','writing','writing','letter','story','story',
                'story','story','story','writing','writing','summary','letter','summary'),
    'short_writing': ('summary','letter','summary','story'),
}
COMPANION_COVERS = {
    'reading': ('response',),'response': ('reading','summary'),
    'matching': ('word-choice','cloze','grammar'),'word-choice': ('matching','grammar'),
    'cloze': ('grammar','matching','word-choice'),'grammar': ('cloze','word-choice','matching'),
    'letter': ('writing','story'),'story': ('writing','summary','letter'),
    'summary': ('writing','response'),'writing': ('story','letter','summary'),
}
PALETTES = (
    ('#ebe5cf','#fff9e8','#145f56','#2d3931','#df9262','#b9c6a4'),
    ('#dce7e9','#f7f8ec','#395d83','#242f4c','#edc282','#8ca2c2'),
    ('#f4e0d5','#fff5e4','#8e4a40','#442c32','#eeb86f','#d0b2ae'),
    ('#e6dedf','#fff5eb','#6a5478','#3b3341','#d89a78','#b0acc8'),
    ('#e0e9df','#fff6de','#4f6551','#203b2c','#b88b4d','#aabea0'),
)


def family(content):
    return TOPIC_MAP.get(topic_name(content),TOPIC_MAP.get(content.get('kind'),'reading'))


def cover_asset(edition):
    code = family(edition.content)
    if 'topic_cover_index' not in g:
        g.topic_cover_index = dict(db.session.execute(db.select(TopicCover.key,TopicCover.url)).all())
        g.topic_cover_pools = defaultdict(list)
        g.topic_cover_used = Counter()
        g.topic_cover_assignments = {}
        for key,url in sorted(g.topic_cover_index.items()):
            if key.startswith('campus-v2-'):
                family_code = key.removeprefix('campus-v2-').rsplit('-',1)[0]
                g.topic_cover_pools[family_code].append((key,url))
    pools = g.topic_cover_pools
    if pool := pools[code]:
        cid = edition.course_id
        if cid not in g.topic_cover_assignments:
            choices = [(0,key,url) for key,url in pool]
            for order, companion in enumerate(COMPANION_COVERS.get(code,()),1):
                choices.extend((order,key,url) for key,url in pools[companion])
            _,_,url = min(choices,key=lambda row:(g.topic_cover_used[row[2]],row[0],
                hashlib.blake2s(f'{cid}:{row[1]}'.encode(),digest_size=8).digest()))
            g.topic_cover_assignments[cid] = url
            g.topic_cover_used[url] += 1
        return code,g.topic_cover_assignments[cid]
    variant = int(hashlib.sha256(str(edition.course_id).encode()).hexdigest()[:6],16)%3
    return code, g.topic_cover_index.get(f'{code}-{variant}')


def atlas_tiles(path,grid):
    with Image.open(path) as source:
        width,height = source.size
        if width<900 or height<500 or abs(width/height-16/9)>.05:
            raise click.ClickException(f'{path} must be a landscape 16:9 atlas.')
        for i in range(grid**2):
            x,y = i%grid,i//grid
            tile = source.crop((round(width*x/grid)+2,round(height*y/grid)+2,
                                round(width*(x+1)/grid)-2,round(height*(y+1)/grid)-2)).convert('RGB')
            out = io.BytesIO()
            tile.save(out,'WEBP',quality=88,method=6)
            yield out.getvalue()


def expanded_assets(sheets):
    paths = dict(value.split('=',1) for value in sheets if '=' in value)
    if len(paths)!=len(sheets) or set(paths)!=set(CAMPUS_COLLECTION):
        raise click.ClickException('Provide one --sheet name=path for every campus collection sheet.')
    counters = Counter()
    assets = []
    for source,families in CAMPUS_COLLECTION.items():
        try:
            images = list(atlas_tiles(paths[source],2 if len(families)==4 else 4))
        except OSError as exc:
            raise click.ClickException(f'Could not read {source} atlas.') from exc
        for family_code,data in zip(families,images,strict=True):
            counters[family_code] += 1
            assets.append((f'campus-v2-{family_code}-{counters[family_code]:02}',data))
    if len(assets)!=100 or len({hashlib.sha256(data).digest() for _,data in assets})!=100:
        raise click.ClickException('The campus collection must contain 100 distinct images.')
    return assets


def illustration(code, variant):
    """Produce original paper-cut artwork as PNG. Never create a local image file."""
    i = list(TOPICS).index(code)
    bg,paper,accent,ink,gold,pastel = PALETTES[(i+variant)%len(PALETTES)]
    im = Image.new('RGB',(800,450),bg)
    d = ImageDraw.Draw(im)
    d.ellipse((500,-185,1010,310),fill=pastel)
    d.polygon(((0,341),(800,283),(800,450),(0,450)),fill=pastel)
    d.line((25,367,780,320),fill=accent,width=2)
    for j in range(8):
        x,y = (56+101*j+variant*31)%790, 27 + (j*53)%200
        d.ellipse((x,y,x+7,y+7),fill=ink if j%3==0 else gold)
    d.arc((33,48,282,303),215,336,fill=paper,width=3)
    d.arc((615,181,780,344),25,270,fill=paper,width=3)
    d.ellipse((192,343,646,401),fill=accent)

    def line(x,y,length,color=accent):
        d.rounded_rectangle((x,y,x+length,y+7),radius=3,fill=color)

    def sheet(x,y,w,h,colors=paper):
        d.rounded_rectangle((x+8,y+11,x+w+8,y+h+11),radius=13,fill=ink)
        d.rounded_rectangle((x,y,x+w,y+h),radius=13,fill=colors,outline=ink,width=2)

    if code in ('reading','story'):
        d.polygon(((175,130),(398,151),(625,122),(630,325),(400,374),(174,330)),fill=ink)
        d.polygon(((181,109),(296,101),(402,150),(509,109),(622,94),(620,310),(502,317),(399,358),(287,323),(179,318)),fill=paper)
        d.line((402,151,399,355),fill=pastel,width=6)
        if code=='story':
            path = ((214,253),(279,207),(326,231),(357,181),(405,247),(479,213),(543,177),(589,154))
            d.line(path,fill=accent,width=6,joint='curve')
            for x,y in path[1::2]: d.ellipse((x-7,y-7,x+7,y+7),fill=gold)
            d.polygon(((540,159),(601,112),(582,173),(569,154)),fill=accent)
        else:
            for x in (215,445):
                for j,length in enumerate((113,127,106,135,91)): line(x,169+j*24,length)
            d.polygon(((523,108),(543,105),(543,270),(533,262),(523,274)),fill=gold)
    elif code=='listening':
        d.arc((257,68,545,375),181,355,fill=ink,width=36)
        d.arc((279,86,523,356),195,342,fill=accent,width=13)
        for x in (236,467):
            d.rounded_rectangle((x,215,x+95,352),radius=38,fill=accent,outline=ink,width=4)
            d.rounded_rectangle((x+17,227,x+73,338),radius=25,fill=paper)
        for j,height in enumerate((23,59,86,43,74,56,24)):
            x = 348+j*16
            d.rounded_rectangle((x,273-height//2,x+6,273+height//2),radius=3,fill=gold)
    elif code=='letter':
        sheet(260,77,277,236)
        for j,length in enumerate((110,191,160,175)): line(297,117+j*25,length)
        d.polygon(((190,198),(612,198),(612,350),(190,350)),fill=accent,outline=ink,width=3)
        d.polygon(((190,202),(403,307),(613,202),(614,351),(190,351)),fill=gold,outline=ink,width=3)
        d.ellipse((380,262,425,307),fill=accent,outline=ink,width=3)
    elif code=='matching':
        for j,(x,y,color) in enumerate(((204,117,paper),(358,95,gold),(294,221,pastel),(447,200,paper))):
            d.rounded_rectangle((x,y,x+150,y+113),radius=10,fill=color,outline=ink,width=3)
            d.ellipse((x+51,y+84,x+101,y+135),fill=color,outline=ink,width=3)
            d.rectangle((x+53,y+86,x+99,y+111),fill=color)
            line(x+22,y+31,71)
            line(x+22,y+54,100)
    elif code=='response':
        for x,y,w,color in ((177,108,291,paper),(370,199,237,gold)):
            d.rounded_rectangle((x,y,x+w,y+128),radius=33,fill=color,outline=ink,width=3)
            d.polygon(((x+34,y+115),(x+79,y+117),(x+28,y+150)),fill=color)
            for j,length in enumerate((w-65,w-110,w-143)): line(x+34,y+36+j*24,length)
    else:
        sheet(283,73,302,269)
        sheet(216,104,302,254)
        if code=='writing':
            for j,length in enumerate((159,218,175,119)): line(247,150+j*33,length)
            d.polygon(((436,306),(445,264),(578,131),(612,166),(472,298)),fill=gold,outline=ink,width=4)
            d.polygon(((436,306),(442,279),(463,299)),fill=ink)
        elif code=='summary':
            for j in range(4): line(247,151+j*33,201-j*23)
            d.polygon(((535,159),(604,159),(608,225),(580,209),(565,224)),fill=gold,outline=ink,width=3)
        else:
            for j in range(4):
                y = 144+j*43
                line(244,y,61+j*15)
                d.rounded_rectangle((331,y-10,421,y+18),radius=4,fill=paper if code=='cloze' else gold,outline=accent,width=2)
                line(438,y,51-j*6)
                if code=='grammar':
                    d.ellipse((355,y-2,363,y+6),fill=ink)
                    d.arc((367,y-5,395,y+11),10,272,fill=ink,width=3)
            if code=='word-choice':
                for j in range(3): sheet(469+j*23,239+j*16,101,35,pastel if j%2 else gold)
    stream = io.BytesIO()
    im.save(stream,'PNG',optimize=True)
    return stream.getvalue()


@click.command('init-catalog-data')
@with_appcontext
def init_catalog_data():
    with db.engine.begin() as conn:
        for table in (TopicCover.__table__,CatalogSearch.__table__):
            table.create(conn,checkfirst=True)
    click.echo('Catalog tables ready.')


@click.command('sync-topic-covers')
@click.option('--ask-credentials',is_flag=True,help='Read one-time credentials without echoing or saving them.')
@click.option('--atlas',type=click.Path(exists=True,dir_okay=False,path_type=str),help='Split this original 3-by-3 campus illustration atlas in memory and upload it to OSS.')
@click.option('--sheet',multiple=True,help='Campus collection source as name=path. Use once per sheet.')
@with_appcontext
def sync_topic_covers(ask_credentials,atlas,sheet):
    """Upload missing content-addressed PNGs and register verified OSS URLs."""
    import alibabacloud_oss_v2 as oss
    bucket = os.environ.get('DEYAN_OSS_BUCKET','')
    region = os.environ.get('DEYAN_OSS_REGION','')
    endpoint = os.environ.get('DEYAN_OSS_ENDPOINT')
    root = os.environ.get('DEYAN_OSS_ROOT','').strip('/')
    base = os.environ.get('DEYAN_OSS_URL','').rstrip('/')
    parsed = urlsplit(base)
    if not bucket or not region or parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.query or parsed.fragment:
        raise click.ClickException('Set DEYAN_OSS_BUCKET, DEYAN_OSS_REGION and DEYAN_OSS_URL first.')
    config = oss.config.load_default()
    config.region = region
    config.endpoint = endpoint or None
    if ask_credentials:
        access = click.prompt('OSS access key ID',hide_input=True)
        secret = click.prompt('OSS access key secret',hide_input=True)
        config.credentials_provider = oss.credentials.StaticCredentialsProvider(access,secret)
    else:
        config.credentials_provider = oss.credentials.EnvironmentVariableCredentialsProvider()
    client = oss.Client(config)
    prefix = '/'.join(p for p in (root,'deyan/topic-covers') if p)
    current = {row.key:row for row in db.session.scalars(db.select(TopicCover)).all()}
    assets = []
    if sheet and atlas:
        raise click.ClickException('Choose --sheet or --atlas, not both.')
    if sheet:
        candidates = [(key,key,'webp',data) for key,data in expanded_assets(sheet)]
    else:
        tiles = list(atlas_tiles(atlas,3)) if atlas else None
        candidates = []
        for code in TOPICS:
            for variant in range(3):
                key = f'{code}-{variant}'
                if tiles is None and key in current and '/campus-' in current[key].object_key:
                    continue
                if tiles is not None:
                    index = CAMPUS_TILES[code][variant]
                    candidates.append((key,f'campus-{index+1}','webp',tiles[index]))
                else:
                    candidates.append((key,key,'png',illustration(code,variant)))
    for key,stem,media,data in candidates:
        path = f'{prefix}/{stem}-{hashlib.sha256(data).hexdigest()[:16]}.{media}'
        url = f'{base}/{quote(path,safe="/")}'
        if key not in current or (current[key].object_key,current[key].url)!=(path,url):
            assets.append((key,path,url,data))

    # Test a single object first so invalid credentials or bucket settings do not fan out.
    def upload(asset):
        key,path,url,data = asset
        try:
            info = 'image/webp' if path.endswith('.webp') else 'image/png'
            client.put_object(oss.PutObjectRequest(bucket=bucket,key=path,body=data,content_type=info,
                cache_control='public, max-age=31536000, immutable',acl='public-read'))
            with urlopen(url,timeout=12) as response:
                probe=response.read(12)
                if (response.headers.get_content_type()!=info or not
                        (probe[8:12]==b'WEBP' if info=='image/webp' else probe.startswith(b'\x89PNG\r\n\x1a\n'))):
                    raise ValueError('Not a readable cover')
        except Exception as error:
            raise click.ClickException(f'Could not upload or read {key} ({type(error).__name__}, {getattr(error,"code",None) or getattr(error,"status",None) or "no status"}).') from None

    if assets:
        uploads = list({item[1]:item for item in assets}.values())
        upload(uploads[0])
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(upload,uploads[1:]))
        for key,path,url,_ in assets:
            db.session.merge(TopicCover(key=key,object_key=path,url=url))
        db.session.commit()
    click.echo(f'OSS topic covers uploaded={len(assets)} total={100 if sheet else len(TOPICS)*3}.')
