"""Verify the public OSS mirror before changing the mini-program's JS and WXS origins."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT.parent / 'deci_app/app'


def public_paths(js):
    images = json.loads(re.search(r'^var objects=(.+);$', js, re.M)[1])
    covers = (APP/'lib/material-covers.js').read_text(encoding='utf8')
    score = (APP/'gameplay/shared/score-assets.js').read_text(encoding='utf8')
    tracks = set(re.findall(r'"([a-f0-9]{64})"', score))
    if len(tracks) != 145 or not images:
        raise ValueError('游戏资源清单不完整')
    paths = {'/deci/images/'+value for value in images.values()}
    paths.update('/deci/images/'+digest+'.jpg' for digest in re.findall(r'"([a-f0-9]{64})"', covers))
    paths.update('/deci/game-audio/v1/'+digest+'.mp3' for digest in tracks)
    server = json.loads((ROOT/'deci/data/oss-images.json').read_text(encoding='utf8'))
    paths.update('/deci/images/'+url.rsplit('/', 1)[-1] for url in server['images']['backend'].values())
    return paths


def configure(origin):
    files = [APP/'lib'/('image-assets.'+ext) for ext in ['js','wxs']]
    sources = [p.read_text(encoding='utf8') for p in files]
    if sources[0] != sources[1] or not re.search(r'^var cdn="[^"]*";$', sources[0], re.M):
        raise ValueError('图片清单需要先同步')
    if origin:
        if not re.fullmatch(r'https://[a-zA-Z0-9.-]+', origin):
            raise ValueError('请提供不带路径的 HTTPS 加速域名')

        def verify(path):
            with urlopen(origin+path, timeout=12) as response:
                if (response.status != 200 or not response.geturl().startswith(origin+'/')
                        or sha256(response.read()).hexdigest() != Path(path).stem):
                    raise ValueError('资源与源站不一致 '+path)

        with ThreadPoolExecutor(max_workers=5) as executor:
            list(executor.map(verify, public_paths(sources[0])))
    content = re.sub(r'^var cdn="[^"]*";$', f'var cdn="{origin}";', sources[0], flags=re.M)
    for target in files:
        target.write_text(content, encoding='utf8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--origin')
    group.add_argument('--reset', action='store_true')
    configure((parser.parse_args().origin or '').rstrip('/'))
