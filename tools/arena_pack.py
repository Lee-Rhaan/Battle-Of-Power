"""Install the optional browser scoreboard and build native parallax arenas."""
from io import BytesIO
from pathlib import Path
import shutil
import struct

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
SCENES = [
    ('High Seas', '#875335', '#f2b670', '#392132'),
    ('Leaf Valley', '#707a51', '#d1d889', '#384537'),
    ('Blossom Gate', '#908496', '#fbe2cf', '#524c65'),
    ('Red Canyon', '#b15f49', '#ffc982', '#69373a'),
    ('Neon Skyline', '#483c66', '#fd92b6', '#181d3d'),
    ('Broken City', '#56586a', '#aaa9b7', '#292d3e'),
]


def platform(index):
    """Shaded deck boards, paving or rooftop panels, drawn at stage resolution."""
    _, base, light, dark = SCENES[index]
    floor = Image.new('RGB', (2688, 288), base)
    draw = ImageDraw.Draw(floor, 'RGBA')
    pitch = (410, 180, 228, 302, 340, 264)[index]
    y, step, row = 0, 15 if index == 0 else 29, 0
    while y < floor.height:
        for x in range(-pitch + (row % 2)*pitch//2, floor.width, pitch):
            dx = int((x-floor.width/2)*step/1700)
            draw.polygon([(x, y), (x+pitch, y), (x+pitch+dx, y+step), (x+dx, y+step)],
                         light+format((x*13+y*71) % 48, '02x'))
            draw.line((x, y, x+dx, y+step), dark, 3)
            draw.line((x+2, y, x+dx+2, y+step), light+'ab', 1)
            if index in (0, 4):
                draw.ellipse((x+8, y+5, x+12, y+9), dark)
            else:
                draw.line((x+6, y+5, x+pitch//3, y+5), light+'63', 2)
        draw.line((0, y, floor.width, y), dark, 3)
        draw.line((0, y+2, floor.width, y+2), light, 2)
        y, step, row = y+step, int(step*1.35), row+1
    for y in range(floor.height):
        draw.line((0, y, floor.width, y), dark+format(y//2, '02x'))
    draw.rectangle((0, 0, floor.width, 5), light)
    return floor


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
    paths = [anchor]
    with Image.open(ROOT/'portraits/glacier/scenes.webp') as atlas:
        for i, (title, *_) in enumerate(SCENES):
            x, y = i%2*768, i//2*341
            sky = atlas.crop((x+1, y+2, x+767, y+339)).convert('RGB')
            # Extend the artwork vertically for aerial camera travel and zoom-out.
            bg = Image.new('RGB', (766, 506))
            bg.paste(sky.crop((0, 0, 766, 2)).resize((766, 104)))
            bg.paste(sky, (0, 104))
            bg.paste(sky.crop((0, 335, 766, 337)).resize((766, 65)), (0, 441))
            filename = f'bop-{i+1}'
            stage = content/'stages'/filename
            stage.with_suffix('.sff').write_bytes(archive((bg, platform(i))))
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
start = 0,-320
scalestart = 2.5,2.5
delta = .20,.12
mask = 0

[BG Platform]
type = normal
spriteno = 1,0
start = 0,556
delta = 1,1
mask = 0
''', encoding='ascii')
            paths.append(f'stages/{filename}.def'.encode())
    roster.write_bytes(text.replace(anchor, b'\n'.join(paths)))


def bridge(src):
    def patch(name, before, after):
        target = src/name
        code = target.read_text()
        if code.count(before) != 1:
            raise ValueError('Unexpected arena hook in '+name+': '+before)
        target.write_text(code.replace(before, after))

    draw = 's.draw(dx, dy, dscl)'
    patch('system.go', draw, 'bopArenaActive = bopArenaFrame(s, dx, dy, dscl)\n                '+draw)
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
func bopArenaRim(*Char, *SpriteData) {}
func bopArenaFrame(*System, float32, float32, float32) bool {return false}
''')


def install(upstream):
    bridge(upstream/'engine/src')
    stages(upstream/'content')
