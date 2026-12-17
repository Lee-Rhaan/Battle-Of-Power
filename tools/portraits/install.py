"""Install curated browser portraits in the staged site before hashing the release."""
import argparse
import json
import shutil
from pathlib import Path

from PIL import Image


SOURCE = Path(__file__).resolve().parent
MAX_BYTES = 24 * 1024
CREDITS = 'credits.txt'


def validate(path):
    if path.is_symlink() or path.stat().st_size > MAX_BYTES:
        raise ValueError(f'Invalid or oversized portrait: {path}')
    with Image.open(path, formats=['WEBP']) as image:
        if image.size != (208, 208) or image.is_animated:
            raise ValueError(f'Expected a single 208 x 208 WebP: {path}')
        image.load()


def install(site, source=SOURCE):
    native = site / 'native'
    ui = native / 'bop-ui'
    manifest = json.loads((native / 'bop-manifest.json').read_text(encoding='utf-8'))
    fighters = {group['id'] for group in manifest['groups'] if group['kind'] == 'fighter'}
    portraits = sorted(source.glob('*.webp'))
    for path in portraits:
        if path.stem not in fighters:
            raise ValueError(f'No matching fighter for {path.name}')
        validate(path)

    missing = fighters.difference(path.stem for path in portraits)
    if missing:
        raise ValueError('Missing selection portraits in tools/portraits: ' +
                         ', '.join(f'{key}.webp' for key in sorted(missing)))

    # Apply after native cache restoration, before hashing the offline shell.
    # The native build extracted pack art before the curated grid overrides.
    # Keep it under separate URLs so a pick never changes the grid or Cup art.
    banners = ui / 'banners'
    banners.mkdir(exist_ok=True)
    theme = ui / 'glacier'
    theme.mkdir(exist_ok=True)
    for asset in ('cover.webp', 'scenes.webp'):
        shutil.copyfile(source / 'glacier' / asset, theme / asset)
    for path in portraits:
        original = ui / path.name
        banner = banners / path.name
        if original.is_file() and original.read_bytes() != path.read_bytes():
            shutil.copyfile(original, banner)
        elif not banner.exists():
            shutil.copyfile(path, banner)
        shutil.copyfile(path, original)
    shutil.copyfile(source / CREDITS, ui / CREDITS)
    return len(portraits)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('site', type=Path)
    args = parser.parse_args()
    print('Installed curated selection portraits:', install(args.site))
