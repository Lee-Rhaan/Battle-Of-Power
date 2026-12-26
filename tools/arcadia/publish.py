"""Produce an inert, content-verified release independent of the playable Pages entry."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
from zipfile import ZipFile, ZIP_STORED

HERE = Path(__file__).resolve().parent
META = 'deployment.json'
INDEX = 'index.html'
MANIFEST = 'native/bop-manifest.json'
BUILD = 'build.json'


def pack(site):
    deployment = json.loads((site / META).read_text())
    build = json.loads((site / BUILD).read_text())
    release = build['id']
    if not re.fullmatch(r'[a-f0-9]{24}', release) or deployment['buildId'] != release or deployment['qualifiedCommit'] != build['commit']:
        raise ValueError('Inconsistent deployment receipt')
    folder = site / 'arcadia'
    folder.mkdir()
    package = folder / (release + '.zip')
    with ZipFile(package, 'w', compression=ZIP_STORED) as archive:
        for name in ('sw.js', 'recover.html', 'manifest.webmanifest', BUILD, META):
            archive.write(site / name, name)
        for path in sorted((site / 'native').rglob('*')):
            if path.is_symlink():
                raise ValueError('Unexpected link in runtime')
            if path.is_file():
                archive.write(path, path.relative_to(site).as_posix())
    with package.open('rb') as f:
        sha = hashlib.file_digest(f, 'sha256').hexdigest()
    receipt = dict(deployment, sha256=sha, size=package.stat().st_size, format=1)
    if receipt['size'] > 250 * 1024**2:
        raise ValueError('Release exceeds the delivery budget')
    (folder / 'release.json').write_text(json.dumps(receipt))
    shutil.copyfile(HERE / 'saves.html', site / 'saves.html')
    return receipt


def retire(site):
    # Keep the production receipt and manifest for the existing asset retention checks.
    keep = {MANIFEST, BUILD, META, 'saves.html', '.nojekyll', 'native/bop-hosting-report.json'}
    for path in site.rglob('*'):
        name = path.relative_to(site).as_posix()
        if path.is_file() and name not in keep and not name.startswith('arcadia/'):
            path.unlink()
    for name in (INDEX, 'native/index.html', 'recover.html', '404.html'):
        shutil.copyfile(HERE / 'saves.html', site / name)
    shutil.copyfile(HERE / 'retire.js', site / 'sw.js')


if __name__ == '__main__':
    root = Path('_site')
    receipt = pack(root)
    if (HERE / 'retire-approved').is_file():
        retire(root)
    print('Arcadia release ready', receipt['buildId'], receipt['size'])
