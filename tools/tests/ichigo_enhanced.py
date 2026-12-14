"""Run with the verified Ichigo ZIP as the only argument. No engine or browser needed."""
from pathlib import Path
import re
import runpy
import tempfile
import sys

TOOLS = Path(__file__).resolve().parents[1]
prep = runpy.run_path(str(TOOLS / 'prepare-native.py'))
opt = runpy.run_path(str(TOOLS / 'optimize-native.py'))


def snapshot(directory):
    return {p.name: prep['sha256_file'](p) for p in directory.iterdir() if p.is_file()}


def check(archive, root):
    assert prep['sha256_file'](archive) == '28c93f9b71248fb150c89854193ee1425bae0b5f3fe1c6a6acd5883d8d3eac60'
    chars = root / 'content/chars'
    chars.mkdir(parents=True)
    ref = prep['install'](archive, 'ichigo', chars)
    original = chars / 'ichigo'
    files = prep['read_def'](chars / ref)['files']
    prep['repair_ichigo_actions'](original, files)
    before = snapshot(original)
    roster, audit = {'ichigo': ref}, [{'id': 'ichigo', 'universal': True}]
    prep['add_enhanced_ichigo'](chars, roster, audit)
    enhanced = chars / 'ichigo_enhanced'
    assert snapshot(original) == before
    assert audit[-1]['derivedFrom'] == 'ichigo'
    assert list(roster) == ['ichigo', 'ichigo_enhanced']
    assert prep['read_def'](chars / roster['ichigo_enhanced'])['info']['displayname'] == 'Ichigo Enhanced'
    after = snapshot(enhanced)
    for field in ('sprite', 'sound'):
        assert after[files[field]] == before[files[field]]
    air = (enhanced / files['anim']).read_text(encoding='latin1')
    actions = re.findall(r'(?im)^\[begin action (\d+)\]', air)
    assert len(actions) == len(set(actions)) == 894
    sprites = opt['bop50_sprite_sizes']((enhanced / files['sprite']).read_bytes())
    extra = (TOOLS / 'ichigo-enhanced/actions.air').read_text()
    for g, n in re.findall(r'(?m)^(\d+),(\d+),', extra):
        assert (int(g), int(n)) in sprites, (g, n)

    script = (enhanced / files['st1']).read_text(encoding='latin1')
    states = re.findall(r'(?im)^\[statedef (390\d\d)\]', script)
    assert len(states) == len(set(states)) == 11
    for n in re.findall(r'(?im)^(?:stateno|value) = (390\d\d)$', script):
        assert n in states or n in actions, n
    for n in re.findall(r'(?im)^anim = (\d+)$', (TOOLS / 'ichigo-enhanced/moves.cns').read_text()):
        assert n in actions, n
    for n in ('600', '2600', '11600', '15600'):
        assert f'StateNo = {n}' in script
    print('Verified distinct Ichigo slots, original file hashes, shared media and enhanced action references.')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]), Path(tmp))
