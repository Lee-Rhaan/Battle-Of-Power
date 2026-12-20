"""Install the optional browser scoreboard and build native parallax arenas."""
from io import BytesIO
from pathlib import Path
import shutil
import struct

from PIL import Image

ROOT = Path(__file__).resolve().parent
CHARACTER_GO = 'char.go'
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
    ('Kame Island', 'sand'),
    ("Kami's Lookout", 'marble'),
    ('Namek Rupture', 'magma'),
    ('Capsule City', 'grass'),
    ('Hokage Monument', 'stone'),
    ('Valley of the End', 'stone'),
    ('Hidden Sand', 'sand'),
    ('Hidden Rain', 'wet'),
    ('Marineford', 'ice'),
    ('Sabaody Grove', 'grass'),
    ('Wano Flower Capital', 'deck'),
    ('Water Seven', 'deck'),
    ('Las Noches', 'silver'),
    ('Seireitei Heights', 'stone'),
    ('Mount Fujikasane', 'stone'),
    ('Swordsmith Village', 'ice'),
    ('Shibuya Eclipse', 'wet'),
    ('UA High', 'grass'),
    ('City A Invasion', 'stone'),
    ('Shinshinkai Dojo', 'deck'),
    ('Wall Maria', 'stone'),
    ('World Tree', 'marble'),
    ('Central Command', 'wet'),
    ('Magnolia Guild', 'stone'),
    ('Hage Village', 'grass'),
    ('Heavens Arena', 'alloy'),
    ('Twelve Houses', 'marble'),
    ('Morioh Coast', 'stone'),
    ('World Martial Arts Ring', 'stone'),
    ('Hyperbolic Time Chamber', 'marble'),
    ('World of Void', 'alloy'),
    ('Sacred World of the Kai', 'grass'),
    ("King Kai's Planet", 'grass'),
    ('Cell Games', 'stone'),
    ('Ichiraku After Hours', 'wet'),
    ('Forest of Death', 'jungle'),
    ('Great Naruto Bridge', 'stone'),
    ('Uchiha Hideout', 'stone'),
    ('Hidden Cloud', 'stone'),
    ('Training Ground Three', 'grass'),
    ('Enies Lobby', 'stone'),
    ('Impel Down', 'ice'),
    ('Whole Cake Island', 'marble'),
    ('Zou', 'jungle'),
    ('Alubarna', 'sand'),
    ('Fish-Man Island', 'marble'),
    ('Urahara Shop', 'stone'),
    ('Sokyoku Hill', 'sand'),
    ('Silbern', 'ice'),
    ('Karakura High', 'stone'),
    ('Inner World', 'wet'),
    ('Hueco Mundo Gate', 'silver'),
    ('Forest of Menos', 'silver'),
    ('Royal Palace', 'marble'),
    ('Butterfly Mansion', 'deck'),
    ('Mugen Train', 'stone'),
    ('Mount Natagumo', 'jungle'),
    ('Yoshiwara', 'deck'),
    ('Mount Sagiri', 'stone'),
    ('Ubuyashiki Ruins', 'stone'),
    ('Tsuzumi Garden', 'deck'),
    ('Haganezuka Dojo', 'deck'),
    ('Tokyo Jujutsu High', 'stone'),
    ('Sugisawa High', 'stone'),
    ('Shibuya Underground', 'wet'),
    ('Malevolent Shrine', 'wet'),
    ('Horizon of the Captivating Skandha', 'sand'),
    ('Goodwill Ballpark', 'grass'),
    ('Kyoto Jujutsu High', 'stone'),
    ('Shinjuku Skyline', 'alloy'),
    ('Eishu Detention Center', 'stone'),
    ('Sendai Colony', 'ice'),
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
boundleft = -650
boundright = 650
boundhigh = -450
boundlow = 0
verticalfollow = .85
floortension = 200
tension = 200
zoomin = 1.06
zoomout = .80

[PlayerInfo]
p1startx = -432
p2startx = 432
p1facing = 1
p2facing = -1
p3startx = -536
p4startx = 536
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
start = 0,-84
scalestart = 1.52,1.73
delta = .14,.04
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


def portrait_hooks(patch):
    # Preserve the logical game resolution. Only the projection, raster bounds
    # and default clipping window extend above and below the normal playfield.
    render = 'render.go'
    patch(render, 'type RenderParams struct {', 'type RenderParams struct {\n\tbopDraw *SpriteData\n\tbopUV [4]float32')
    pipeline = 'gfx.SetSpritePipeline(rp.customShader.name)'
    patch(render, pipeline, pipeline+'\n\tbopBindArt(&rp)')
    patch(render, 'initRenderSpriteQuad(&rp)', 'initRenderSpriteQuad(&rp)\n\tbopPrepareCel(&rp)\n\tbopFrameSprite(&rp)')
    projection = 'gfx.OrthographicProjectionMatrix(0, float32(sys.scrrect[2]), 0, float32(sys.scrrect[3]), -65535, 65535)'
    patch(render, projection, projection.replace(', 0, float32(sys.scrrect[3])',
          ', -float32(bopPadding), float32(sys.scrrect[3]+bopPadding)'), 2)
    fill = 'func FillRect(rect [4]int32, color uint32, alpha [2]int32, fx *PalFX) {'
    patch(render, fill, fill+'\n\trect = bopPortraitClipRect(rect, sys.scrrect)')
    clip = 'gfx.EnableScissor(rp.window[0], rp.window[1], rp.window[2], rp.window[3])'
    patch(render, clip, 'clip := bopPortraitClipRect(*rp.window, sys.scrrect)\n\tgfx.EnableScissor(clip[0], clip[1], clip[2], clip[3])')
    # Sprite tiling also culls vertically, even for a single untiled quad.
    patch(render, 'float32(-sys.scrrect[3])', 'float32(-sys.scrrect[3]-bopPadding)', 8)
    for suffix in ('', 'd'):
        a, b = 'y1'+suffix, 'y4'+suffix
        patch(render, f'{a} >= 0 && {b} >= 0', f'{a} >= float32(bopPadding) && {b} >= float32(bopPadding)')
        patch(render, f'0 > {a} || 0 > {b}', f'float32(bopPadding) > {a} || float32(bopPadding) > {b}')

    animation = 'anim.go'
    patch(animation, 'type SpriteData struct {', 'type SpriteData struct {\n\tbopEffect bool\n\tbopOwner int')
    # AfterImage takes a copy before the rim/lighting pass.
    patch(CHARACTER_GO, 'charSD.anim = anim', 'charSD.anim = anim\n\t\tcharSD.bopOwner = c.playerNo + 1')
    marker = 'sd.screen = e.space == Space_screen'
    patch(CHARACTER_GO, marker, marker+'\n\tsd.bopEffect = true\n\tif !sd.screen && e.anim_ffx=="" {sd.bopOwner = e.spritePN+1}')
    patch(animation, 'isReflection bool, shader CustomShaderRenderData) {',
          'isReflection bool, shader CustomShaderRenderData, draw ...*SpriteData) {')
    patch(animation, 's.fLength, 0, false, s.customShader)',
          's.fLength, 0, false, s.customShader, s)')
    draw_sprite = '\n\tRenderSprite(rp)\n}'
    patch(animation, draw_sprite, '\n\tif len(draw)>0 {rp.bopDraw=draw[0]}'+draw_sprite)

    web = 'render_webgl2.go'
    patch(web, 'realY := sys.scrrect[3] - (y + height)', 'realY := bopScissorY(sys.scrrect[3], y, height)')
    end = 'func (r *Renderer_WebGL2) EndFrame() {'
    patch(web, end, end+'\n\tif bopPadding > 0 { r.presentPortrait(); return }')
    resolve = 'func (r *Renderer_WebGL2) ResolveBackBuffer() Texture {'
    patch(web, resolve, resolve+"""
    if bopPadding > 0 {
        r.SetActiveTexture0()
        glBindTexture(gl_TEXTURE_2D, r.grabTexture.handle)
        glCopyTexSubImage2D(gl_TEXTURE_2D, 0, 0, 0, 0, bopPadding, r.grabTexture.width, r.grabTexture.height)
        return r.grabTexture
    }""")


def bridge(src):
    def patch(name, before, after, count=1):
        target = src/name
        code = target.read_text()
        if code.count(before) != count:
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
    patch(system, match, match+'\n        defer releasePortrait()\n        defer bopReleaseArt()\n        bopPrepareMatchArt(s)')
    portrait_hooks(patch)
    prepare = 'if s.envcol_time == 0 {\n                // Determine fill color'
    patch(system, prepare, 'preparePortrait(s, x, y, scl)\n        '+prepare)
    patch(system, 's.stage.draw(0, bgx, bgy, scl)',
          'if !bopDrawPortrait(s) { s.stage.draw(0, bgx, bgy, scl) }')
    patch(system, 'gfx.EndFrame()', 'gfx.EndFrame()\n                bopArenaPresented()')
    draw = 's.draw(dx, dy, dscl)'
    patch(system, draw, 'bopArenaActive = bopArenaFrame(s, dx, dy, dscl)\n                '+draw)
    patch('fightscreen.go', 'if fs.visible() {', 'if !bopArenaActive && fs.visible() {')
    for guard in ('true', 'false'):
        line = 'ghv.guarded = '+guard+'\n'
        patch(CHARACTER_GO, line, line+'\t\t\t\tbopArenaContact(getter, '+guard+')\n')
    patch(CHARACTER_GO, 'sys.spriteList.add(charSD)',
          'bopArenaRim(c, charSD)\n\t\t\tsys.spriteList.add(charSD)')
    shutil.copyfile(ROOT/'engine/bop_tactics.go', src/'bop_tactics.go')
    shutil.copyfile(ROOT/'engine/bop_fighter_js.go', src/'bop_fighter_js.go')
    shutil.copyfile(ROOT/'engine/bop_view.go', src/'bop_view.go')
    shutil.copyfile(ROOT/'engine/bop_arena_js.go', src/'bop_arena_js.go')
    (src/'bop_arena_native.go').write_text('''//go:build !js
package main
var bopArenaActive bool
func bopArenaContact(*Char, bool) {}
func bopArenaPresented() {}
func releasePortrait() {}
func preparePortrait(*System, float32, float32, float32) {}
func bopDrawPortrait(*System) bool {return false}
func bopArenaRim(*Char, *SpriteData) {}
func bopBindArt(*RenderParams) {}
func bopPrepareCel(*RenderParams) {}
func bopReleaseArt() {}
func bopPrepareMatchArt(*System) {}
func bopArenaFrame(*System, float32, float32, float32) bool {return false}
''')


def sky_light(upstream):
    import json
    import runpy
    art = runpy.run_path(str(ROOT/'fighter_art.py'))
    lines = ['package main', 'var bopSky = map[string][3]float32{']
    for i, (title, _) in enumerate(SCENES, 1):
        with Image.open(ART/f'{i:02}.webp') as image:
            lines.append(json.dumps(title) + ':' + art['go_vector'](art['ambient'](image)) + ',')
    lines.append('}')
    (upstream/'engine/src/bop_sky.go').write_text('\n'.join(lines)+'\n')


def install(upstream):
    sky_light(upstream)
    bridge(upstream/'engine/src')
    stages(upstream/'content')
