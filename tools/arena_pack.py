"""Install the optional browser scoreboard and build native parallax arenas."""
from io import BytesIO
from pathlib import Path
import shutil
import struct

from PIL import Image

ROOT = Path(__file__).resolve().parent
# Index order is shared with the offline gallery. Each full-size texture
# goes into the corresponding native stage archive, fetched independently.
ART = ROOT/'venues'
SCENES = [
    ('High Seas', 'deck'), ('Leaf Valley', 'grass'), ('Blossom Gate', 'stone'),
    ('Red Canyon', 'sand'), ('Neon Skyline', 'wet'), ('Broken City', 'stone'),
    ('Jade Orbit', 'grass'), ('Last Core', 'sand'), ('Thunder Falls', 'stone'),
    ('Ashen District', 'sand'), ('Imperial Harbor', 'deck'), ('Cloud Kingdom', 'stone'),
    ('Spirit Citadel', 'stone'), ('Silver Expanse', 'silver'), ('Midnight Crossing', 'wet'),
    ('Infinity Hall', 'deck'), ('Shadow Dominion', 'wet'), ('Starfall', 'alloy'),
    ('Stormspire', 'wet'), ('Underground Pit', 'pit'), ('Crown Coliseum', 'alloy'),
    ('Aurora Keep', 'ice'), ('Temple of Dawn', 'jungle'), ('Sky Circuit', 'race'),
    ('Sunken Court', 'marble'), ('Ember Shrine', 'magma'), ('Astral Archive', 'library'),
]


# Each arena has one full-height portrait painting. The engine and the
# surrounding mobile view both use the same decoded image.
def scenery_paths(stage):
    stem = Path(stage).stem
    if not stem.startswith('bop-') or not stem[4:].isdigit():
        return []
    i = int(stem[4:])-1
    if not 0 <= i < len(SCENES):
        return []
    return [f'stages/portrait/{i+1:02}.webp']


def archive(images):
    """SFF v2 true-colour PNG records, horizontal axes at sprite centre."""
    start = 512 + len(images)*28
    result = bytearray(start)
    result[:12] = b'ElecbyteSpr\0'
    result[15] = 2
    for i, image in enumerate(images):
        png = BytesIO()
        image.save(png, 'PNG')
        payload = struct.pack('<I', image.width*image.height*3) + png.getvalue()
        struct.pack_into('<4H2hHBBIIHH', result, 512+i*28, i, 0, *image.size,
                         image.width//2, 0, 0, 11, 24, len(result)-start, len(payload), 0, 0)
        result.extend(payload)
    struct.pack_into('<8I', result, 36, 512, len(images), start, 0,
                     start, len(result)-start, len(result), 0)
    return result


def stages(content):
    roster = content/'data/select.def'
    text = roster.read_bytes()
    anchor = b'\nstages/takezo.def'
    if text.count(anchor) != 1:
        raise ValueError('Expected the original ExtraStages list')
    # Put the new coliseum in the retired slot. All previous IDs
    # therefore stay stable for v6 Cup checkpoints, including round overrides.
    portrait_dir = content/'stages/portrait'
    portrait_dir.mkdir(exist_ok=True)
    paths = []
    for i in [20, *range(20), *range(21, len(SCENES))]:
        title, surface = SCENES[i]
        shutil.copyfile(ART/'portrait'/f'{i+1:02}.webp', portrait_dir/f'{i+1:02}.webp')
        with Image.open(ART/f'{i+1:02}.webp') as bg, Image.open(ART/(surface+'.webp')) as floor:
            if bg.size != (1120, 450) or floor.size != (1254, 200):
                raise ValueError('Incorrect stage texture dimensions for '+title)
            filename = f'bop-{i+1}'
            stage = content/'stages'/filename
            stage.with_suffix('.sff').write_bytes(archive((bg, floor)))
            stage.with_suffix('.def').write_text(f'''[Info]
name = "{title}"
displayname = "{title}"
mugenversion = 1.1
author = "Battle of Power"

[Camera]
boundleft = -500
boundright = 500
boundhigh = -450
boundlow = 0
verticalfollow = .85
floortension = 200
tension = 200
zoomin = 1
zoomout = .85

[PlayerInfo]
p1startx = -280
p2startx = 280
p1facing = 1
p2facing = -1
p3startx = -400
p4startx = 400
leftbound = -4000
rightbound = 4000

[Bound]
screenleft = 60
screenright = 60

[StageInfo]
zoffset = 635
autoturn = 1
resetBG = 1
localcoord = 1280,720

[Shadow]
intensity = 125
color = 0,0,0
yscale = .22
fade.range = -150,-350

[BGdef]
spr = {filename}.sff

[BG Panorama]
type = normal
spriteno = 0,0
start = 0,-112
scalestart = 1.7,1.93
delta = .18,.04
mask = 0

[BG Platform]
type = normal
spriteno = 1,0
start = 0,556
scalestart = 1.1,1.5
tile = 1,0
delta = 1,1
mask = 0
''', encoding='ascii')
            paths.append(f'stages/{filename}.def'.encode())
    selected = text.replace(anchor, b'\n'+b'\n'.join(paths))
    # The upstream demo also references the stage beside its sample fighter.
    roster.write_bytes(selected.replace(b'stages/takezo.def', paths[0]))
    for filename in ('takezo.def', 'takezo.sff'):
        (content/'stages'/filename).unlink(missing_ok=True)


def bridge(src):
    def patch(name, before, after):
        target = src/name
        code = target.read_text()
        if code.count(before) != 1:
            raise ValueError('Unexpected arena hook in '+name+': '+before)
        target.write_text(code.replace(before, after))

    # HTML provides stage previews. Leave an empty animation table for the
    # native selector in both eager and queued boot modes. Loader.loadStage
    # still opens the complete SFF when a match is actually started.
    system = 'system.go'
    hook = 'func (s *Select) preloadStageAssets(ref int) error {'
    patch(system, hook, hook+'''
        if ref > 0 && ref <= len(s.stagelist) {
                stage := s.stagelist[ref-1]
                file := strings.ToLower(filepath.Base(stage.def))
                if strings.HasPrefix(file, "bop-") || file == "stage0-720.def" {
                        if stage.sff == nil {
                                stage.sff = newSff()
                                stage.anims.updateSff(stage.sff)
                        }
                        return nil
                }
        }''')
    match = 'func (s *System) runMatch() (reload bool) {'
    patch(system, match, match+'\n        defer releasePortrait()')
    patch(system, 's.stage.draw(0, bgx, bgy, scl)',
          'if !bopDrawPortrait(s, x, y, scl) { s.stage.draw(0, bgx, bgy, scl) }')
    patch(system, 'gfx.EndFrame()', 'gfx.EndFrame()\n                bopArenaPresented()')
    draw = 's.draw(dx, dy, dscl)'
    patch(system, draw, 'bopArenaActive = bopArenaFrame(s, dx, dy, dscl)\n                '+draw)
    patch('fightscreen.go', 'if fs.visible() {', 'if !bopArenaActive && fs.visible() {')
    for guard in ('true', 'false'):
        line = 'ghv.guarded = '+guard+'\n'
        patch('char.go', line, line+'\t\t\t\tbopArenaContact(getter, '+guard+')\n')
    patch('char.go', 'sys.spriteList.add(charSD)',
          'bopArenaRim(c, charSD)\n\t\t\tsys.spriteList.add(charSD)')
    shutil.copyfile(ROOT/'engine/bop_arena_js.go', src/'bop_arena_js.go')
    (src/'bop_arena_native.go').write_text('''//go:build !js
package main
var bopArenaActive bool
func bopArenaContact(*Char, bool) {}
func bopArenaPresented() {}
func releasePortrait() {}
func bopDrawPortrait(*System, float32, float32, float32) bool {return false}
func bopArenaRim(*Char, *SpriteData) {}
func bopArenaFrame(*System, float32, float32, float32) bool {return false}
''')


def install(upstream):
    bridge(upstream/'engine/src')
    stages(upstream/'content')
