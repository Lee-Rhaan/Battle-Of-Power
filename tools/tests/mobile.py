"""Exercise the shipped menus in touch Chromium without loading the WASM engine."""
import hashlib
import json
import os
import runpy
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / 'tools/portraits'
SIZES = [(320, 568), (390, 844), (430, 932), (568, 320), (844, 390),
         (768, 1024), (1366, 768)]


def serve(route):
    path = route.request.url.removeprefix('https://menu.test/')
    if not path:
        route.fulfill(content_type='text/html', body=(
            '<!doctype html><html data-bop-launcher><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<body><script src="bop-assets.js"></script></body></html>'))
    elif path == 'bop-assets.js':
        route.fulfill(path=ROOT / path)
    elif len(path) == 7 and path[:2].isdigit() and path.endswith('.webp'):
        route.fulfill(path=ROOT / 'tools/venues/portrait' / path)
    elif path == 'bop-ui/cels/motion.json':
        route.fulfill(json={'pain': ['pain-0.webp']})
    elif path == 'bop-ui/cels/index.json':
        cels = ROOT / 'tools/engine/cels'
        sheets = json.loads((cels/'sheets.json').read_text())
        route.fulfill(json={key: [key+'-0.webp', sheets[key]['0']] for key in ('pain','shanks')})
    elif path in ('bop-ui/cels/pain-0.webp', 'bop-ui/cels/shanks-0.webp'):
        route.fulfill(path=ROOT / 'tools/engine/cels' / Path(path).name)
    elif path.startswith('bop-ui/'):
        asset = ART / path.removeprefix('bop-ui/')
        if asset.is_file() and ART in asset.resolve().parents:
            route.fulfill(path=asset)
        else:
            route.fulfill(status=404)
    else:
        route.abort()


def check_menu(page):
    def button(label):
        return page.get_by_role('button', name=label, exact=True)

    def fits(selector):
        elements = page.locator(selector)
        assert elements.count(), selector
        assert elements.evaluate_all("""els => els.every(el => {
            const r = el.getBoundingClientRect();
            return r.x >= 0 && r.y >= 0 && r.bottom <= innerHeight + 1 &&
                   r.right <= innerWidth + 1 && r.height >= 44 && r.width >= 44;
        })"""), (page.viewport_size, selector)

    for width, height in SIZES:
        page.set_viewport_size(dict(width=width, height=height))
        assert page.locator('.mode-dock button').first.get_attribute('data-mode') == 'randomtest'
        fits('.home-tile, .full-toggle')
        button('Fight').tap()
        fits('.home-slot, .roster-search input, .roster-search button, .select-footer button')
        assert page.locator('.select-scroll').evaluate(
            'el => el.clientHeight >= 80 && el.scrollWidth <= el.clientWidth')
        assert button('Start fight').is_disabled()
        button('Back').tap()

    page.set_viewport_size(dict(width=390, height=844))
    button('Settings').tap()
    button('Cinematic director').tap()
    for mode in ['Performance', 'Cinematic', 'Balanced', 'Sunset', 'Moonlight', 'Original']:
        button(mode).tap()
        assert button(mode).get_attribute('aria-pressed') == 'true'
    for setting in ['Adaptive music', 'Instant replay']:
        controls = page.get_by_role('group', name=setting)
        for option in ['Off', 'On']:
            toggle = controls.get_by_role('button', name=option, exact=True)
            toggle.tap()
            assert toggle.get_attribute('aria-pressed') == 'true'
    button('Back to settings').tap()
    button('Back to home').tap()
    button('Fight').tap()
    cards = page.locator('.home-pick')
    total = page.evaluate('BOPRoster.length')
    assert 0 < cards.count() < total
    while cards.count() < total:
        count = cards.count()
        page.locator('.select-scroll').evaluate('el => el.scrollTop = el.scrollHeight')
        page.wait_for_function("n => document.querySelectorAll('.home-pick').length > n", arg=count)

    search = page.get_by_role('searchbox')
    universe = page.locator('.roster-search select')
    assert universe.locator('option').all_text_contents() == ['All universes', 'Naruto', 'Other']
    dialog = page.locator('#bop-dialog')
    button('Filter by universe').tap()
    assert dialog.locator('.universe-mark').count() == 3
    assert dialog.locator('img').get_attribute('src') == 'bop-ui/glacier/logos/naruto.webp'
    dialog.get_by_role('button', name='Naruto', exact=True).tap()
    assert universe.input_value() == 'Naruto'
    search.fill('shanks')
    assert cards.count() == 0 and page.locator('.no-results').is_visible()
    search.fill('pain')
    assert cards.count() == 1
    assert button('Pain').locator('.download-lock').is_visible()
    button('Pain').tap()
    button('Cancel').tap()
    assert page.locator('.home-slot.empty').count() == 2
    button('Pain').tap()
    button('Download').tap()
    page.locator('.slot-painting img').wait_for()
    assert not button('Pain').locator('.download-lock').is_visible()
    assert button('Start fight').is_disabled()
    button('Filter by universe').tap()
    dialog.get_by_role('button', name='All universes', exact=True).tap()
    search.fill('shanks')
    button('Shanks').tap()
    assert button('Start fight').is_enabled()
    assert button('Shanks').locator('img').get_attribute('src') == 'bop-ui/shanks.webp'
    page.locator('.slot-painting img').nth(1).wait_for()
    assert page.locator('.slot-painting img').evaluate_all(
        'els => els.map(el => [el.getAttribute("src"), el.style.left])') == [
            ['bop-ui/glacier/duel-1.webp', '0%'], ['bop-ui/glacier/duel-1.webp', '-100%']]
    page.locator('.slot-drawing').nth(1).wait_for()
    assert page.locator('.slot-drawing').evaluate_all('''canvases => canvases.every(c =>
        c.getContext('2d').getImageData(0,0,c.width,c.height).data.some((v,i)=>i%4===3 && v>240))''')
    # A missing wide illustration still leaves a working AI banner.
    page.route('**/duel-2.webp', lambda route: route.abort())
    button('Edit Your fighter').tap()
    search.fill('kakashi')
    button('Kakashi').tap()
    assert page.locator('.slot-art .arena-portrait').get_attribute('src') == 'bop-ui/kakashi.webp'
    search.fill('akuma')
    button('Akuma').tap()
    fallback = page.locator('.slot-art .arena-portrait')
    assert fallback.get_attribute('src') == 'bop-ui/akuma.webp'
    search.fill('shanks')
    button('Edit Your fighter').tap()
    button('Shanks').tap()
    assert button('Shanks').locator('.arena-check').inner_text() == '1+2'
    button('Start fight').tap()
    button('Download').tap()
    assert page.evaluate("BOPCupUI('autoArena')") == '5'
    assert page.evaluate("BOPCupUI('homePoll')") == 'quick|freebattle|1|1'
    assert page.locator('#bop-transition').is_visible()
    page.evaluate('BOPStartEngine()')
    button('Fight').tap()
    button('Arena').tap()
    assert dialog.locator('.stage-thumb[data-weather]').count() == 99
    assert dialog.locator('.arena-gallery').evaluate('''list =>
        list.scrollHeight>list.clientHeight && [...list.querySelectorAll('.stage-thumb')].every(
            thumb=>thumb.offsetHeight+16<=thumb.parentElement.offsetHeight)''')
    worlds = dialog.get_by_role('combobox', name='Filter arenas by universe')
    worlds.select_option('Dragon Ball')
    assert dialog.locator('.stage-thumb[data-weather]:visible').count() == 12
    assert dialog.get_by_role('button', name='Kame Island').is_visible()
    worlds.select_option('')
    crown = dialog.get_by_role('button', name='Crown Coliseum', exact=True)
    assert crown.locator('.download-lock').is_visible()
    assert not dialog.get_by_role('button', name='High Seas').locator('.download-lock').is_visible()
    crown.tap()
    dialog.get_by_role('button', name='Cancel').tap()
    crown.tap()
    button('Download').tap()
    assert button('Arena').inner_text() == 'Crown Coliseum'
    button('Arena').tap()
    assert not crown.locator('.download-lock').is_visible()
    archive = dialog.get_by_role('button', name='Astral Archive', exact=True)
    assert archive.locator('.download-lock').is_visible()
    archive.tap()
    button('Download').tap()
    assert button('Arena').inner_text() == 'Astral Archive'
    button('Arena').tap()
    assert not archive.locator('.download-lock').is_visible()
    dialog.get_by_role('button', name='Mountain').tap()
    assert button('Arena').inner_text() == 'Mountain'
    button('Team mode').tap()
    dialog.get_by_role('button', name='Cancel').tap()
    button('Apply options').tap()
    assert 'Mountain' in page.locator('.match-summary').inner_text()
    button('Back').tap()
    button('Competitions').tap()
    assert page.evaluate("BOPCupUI('homePoll')") == 'randomtest'
    page.evaluate(r"""BOPCupUI('setup', BOPRoster.map((f, id) =>
        [id, f.label, f.universe, f.key].join('\t')).join('\n'))""")
    modes = page.locator('.arena-mode')
    assert modes.count() == 4
    modes.nth(2).tap()
    assert modes.nth(2).get_attribute('aria-pressed') == 'true'
    page.locator('.arena-options summary').tap()
    assert button('Lab history').is_visible()
    button('Random selection').tap()
    assert page.locator('.arena-count').inner_text().startswith('8 / ')
    strip = page.locator('.lineup-rail')
    assert strip.locator('button').count() == 8
    button('Select all').tap()
    assert strip.locator('button').count() == total
    assert strip.locator('b').all_text_contents() == list(map(str, range(1, total + 1)))
    assert strip.evaluate('el => el.scrollWidth > el.clientWidth')
    strip.locator('button').last.tap()
    assert strip.locator('button').count() == total - 1
    button('Clear').tap()
    page.locator('#bop-cup-ui').evaluate('el => el.scrollTop = el.scrollHeight')
    button('Filter by universe').tap()
    dialog.get_by_role('button', name='Other', exact=True).tap()
    assert page.locator('.arena-fighter').first.evaluate('el => el.getBoundingClientRect().top < innerHeight')
    button('Filter by universe').tap()
    dialog.get_by_role('button', name='Naruto', exact=True).tap()
    fighter = page.locator('.arena-roster .arena-fighter')
    assert fighter.count() == 1
    fighter.tap()
    assert fighter.locator('input').is_checked()
    assert strip.locator('button').first.get_attribute('aria-label') == 'Remove Pain'
    modes.first.tap()
    button('Arena').tap()
    assert dialog.locator('.stage-thumb[data-weather]').count() == 99
    dialog.get_by_role('button', name='Mountain').tap()
    button('Filter by universe').tap()
    dialog.get_by_role('button', name='All universes', exact=True).tap()
    fighter.nth(1).tap()
    button('Start Battle of Power Cup').tap()
    assert page.evaluate("BOPCupUI('poll')") == 'start|1|240|8|random|0,1|arena=4'
    page.evaluate('''() => {
        const ui=BOPCupUI;
        ui('begin','0,1');ui('round','1|M,0,1');ui('match','1,1,1,0,1,1');
        ui('fight');ui('nativeMatchReady');
    }''')
    # Same int32 layout as tools/engine/bop_arena_js.go, using a real
    # competition transition so the live overlay can't cover menus.
    page.evaluate(r"""() => {
        const stage=document.createElement('div');
        stage.id='stage';stage.style='position:fixed;inset:0;display:grid;place-items:center';
        const game=document.createElement('canvas');game.id='ikemen-canvas';
        game.style='width:min(100vw,177.77778vh);height:min(100vh,56.25vw)';
        stage.append(game);document.body.prepend(stage);
        const data=window.liveData=new Int32Array([
            1,2,60,1,0,2,2,2,
            0,0,800,1000,2040,3000,3,3200,8400,2100,0,0,1,
            1,1,400,1000,1000,3000,0,6700,8400,2100,0,0,-1]);
        window.drawScore=(tall=false)=>BOPArenaFrame(new Uint8Array(data.buffer),
            'pain\tPain\nshanks\tShanks\n','Blossom Gate',640,635,0,0,tall);
    }""")
    assert page.evaluate('drawScore()') == 2
    assert page.evaluate('''() => {
        const panel = document.createElement('div');
        BOPLive.settings(panel);
        const select = name => [...panel.querySelectorAll('button')].find(b => b.textContent === name).click();
        select('Performance');
        const performance = drawScore();
        select('Classic sprites');
        const original = drawScore();
        select('Enhanced sprites');
        const enhanced = drawScore();
        select('Balanced');
        return [performance, original, enhanced, drawScore(), localStorage.getItem('bop-fighter-art')];
    }''') == [1, 9, 1, 2, 'Enhanced sprites']
    assert page.evaluate('BOPArenaFrame()') is False
    assert not page.locator('.live-hud').is_visible()
    page.emulate_media(reduced_motion='reduce')
    assert page.evaluate('drawScore()') == 1
    page.emulate_media(reduced_motion='no-preference')
    assert page.evaluate('drawScore()') == 2
    page.evaluate("BOP29Event('persistentForm','',1,1)")
    assert page.locator('.live-fighter.awakened').count() == 1
    page.evaluate("BOP29Event('persistentForm','',1,0)")
    assert page.locator('.live-fighter.awakened').count() == 0
    assert page.locator('.live-round').inner_text() == 'FINAL'
    page.evaluate("BOP29Event('super','',1,3000)")
    assert page.locator('.cinema-flash.cut-in strong').text_content() == 'Pain'
    page.evaluate("BOP29Event('clash','',1,0)")
    # Consecutive calls share a 360 ms HUD cooldown. A pursuit has a
    # movement trail only and must not replace either fighter's call.
    for kind, side, cost, title in [('pushBlock', 1, 250, 'Push block'), ('breakAway', 2, 500, 'Breakaway')]:
        page.wait_for_timeout(400)
        page.evaluate("([k,s,v]) => {BOP29Event(k,'',s,v);BOP29Event('pursuit','',s,0)}", [kind, side, cost])
        assert page.locator('.live-call').nth(side - 1).text_content() == title
    assert page.locator('.live-count').all_text_contents() == ['2', '1']
    assert page.locator('.live-hits').first.inner_text() == '3 HITS'
    assert page.evaluate("liveData[2]=9;liveData[23]=145;liveData[31]=2;drawScore()")
    assert page.locator('.live-time.urgent').inner_text() == '9'
    assert page.locator('.live-fill').last.get_attribute('data-level') == 'low'
    for width, height in SIZES:
        page.set_viewport_size(dict(width=width,height=height))
        assert page.evaluate('drawScore()')
        assert page.locator('.live-scenery').count() == int(height > width)
        fits('#bop-match-menu')
        assert page.locator('.live-life,.live-meter,.live-face,.live-time').evaluate_all(
            '''els=>els.every(e=>{const b=e.getBoundingClientRect();return b.left>=0 &&
            b.top>=0 && b.right<=innerWidth && b.bottom<=innerHeight})''')
        assert not page.locator('#bop-battle-exit').is_visible()
        button('Match menu').tap()
        button('Hide controls').tap()
        assert not page.locator('#bop-touch-pad').is_visible()
        assert button('Match menu').evaluate('''el=>{
            const css=getComputedStyle(el);
            return css.opacity==='1' && css.pointerEvents!=='none';
        }''')
        if width==390:
            page.evaluate('liveData[14]=18')
            page.wait_for_function('''()=>drawScore() &&
                Number(document.querySelector('.live-scenery').style.getPropertyValue('--heat'))>.8''')
            page.emulate_media(reduced_motion='reduce')
            assert page.evaluate('drawScore()') == 1
            assert page.locator('.live-scenery').evaluate("e=>e.style.getPropertyValue('--heat')") == '0'
            page.emulate_media(reduced_motion='no-preference')
            page.evaluate('liveData[14]=3;drawScore()')
            face = page.locator('.live-face').first.bounding_box()
            bars = page.locator('.live-hud').bounding_box()
            assert bars['y'] + bars['height'] <= height/2 - .40*width
            assert face['height'] <= .29*width and face['width'] <= .34*width
            page.wait_for_function('''()=>document.querySelector('.arena-world')?.naturalWidth>0''')
            assert page.evaluate('''()=>{
                const project=(x,y,zoom,shake)=>BOPPortraitFrame('Blossom Gate',x,y,zoom,shake,1);
                // Measure the native bounds independently of the live combo zoom.
                const game=document.getElementById('ikemen-canvas');
                game.style.transform='scale(1.025)';
                project(0,635,1,0);
                if(document.querySelector('.live-scenery').style.transform!==game.style.transform)return false;
                game.style.transform='';
                const [image,left,top,w,h,aspect]=project(0,635,1,0);
                if(Math.abs(aspect-innerHeight/innerWidth)>.001)return false;
                const foot=(635-top)/h;
                const transform=image.style.transform;
                project(0,635,1,.0001);
                if(image.style.transform!==transform)return false;
                const [,zoomX,zoomY,zoomWidth]=project(0,635,1.06,0);
                if(zoomX!==left||zoomY!==top||zoomWidth!==w)return false;
                const [,shakeX,shakeY,shakeWidth]=project(0,651,1,12);
                const [,pan,up,width,height]=project(210,740,.85,8);
                const box=image.getBoundingClientRect();
                const px=innerWidth/1280;
                return image.naturalWidth>=800 && image.naturalHeight>=1600 &&
                    shakeWidth===w && shakeX===left-12 && shakeY===top+16 &&
                    left!==pan && width>=1280 && Math.abs(up+foot*height-740)<.01 &&
                    Math.abs(box.x-pan*px)<1 && Math.abs(box.y-innerHeight/2-(up-360)*px)<1 &&
                    box.top<=0 && box.bottom>=innerHeight &&
                    !BOPPortraitFrame('High Seas',0,635,1,0,1);
            }''')
            page.evaluate("document.querySelector('#ikemen-canvas').classList.add('portrait-battle')")
            page.wait_for_function('''()=>drawScore() && document.querySelector('.live-paint').height>1500''')
            paint = page.locator('.live-paint').bounding_box()
            assert abs(paint['y'] + paint['height']/2 - height/2) < 4
            page.evaluate("document.querySelector('#ikemen-canvas').classList.remove('portrait-battle')")
            page.evaluate('BOPArenaFrame()')
            assert not page.locator('.live-hud').is_visible()
            assert page.locator('.arena-world').is_visible()
            assert page.evaluate('drawScore(true)')
            compact = page.locator('.live-hud.tall-sprite').bounding_box()
            assert compact['y'] + compact['height'] < bars['y']
            assert page.locator('.live-face').first.bounding_box()['y'] >= 0
            assert page.locator('.live-time').is_visible()
        if width>height:
            assert page.evaluate("BOPPortraitFrame('Blossom Gate',0,635,1,0,1)===null")
        button('Match menu').tap()
        button('Show controls').tap()
        assert page.locator('#bop-touch-pad').is_visible()
    button('Match menu').tap()
    page.keyboard.press('Escape')
    assert not page.locator('#bop-match-drawer').is_visible()
    button('Match menu').tap()
    button('Exit current match').tap()
    dialog.locator('[data-dialog-confirm]').tap()
    assert page.evaluate("BOPCupUI('battleExitPoll')") == 'exit'
    page.evaluate("BOPCupUI('recover','Match interrupted')")
    assert not page.locator('.live-hud').count()
    assert not page.locator('.live-scenery').count()
    assert not page.evaluate('drawScore()')
    assert page.locator('.cup-tile.active').is_visible()
    assert page.locator('#bop-cup-ui button:visible').all_text_contents() == [
        'Retry same match', 'End competition']
    button('Retry same match').tap()
    assert page.evaluate("BOPCupUI('poll')") == 'retry'
    page.evaluate(r"""BOPCupUI('setup', BOPRoster.map((f, id) =>
        [id, f.label, f.universe, f.key].join('\t')).join('\n'))""")
    page.get_by_role('button', name='Resume saved Cup', exact=False).tap()
    assert page.evaluate("BOPCupUI('poll')") == 'start|1|240|8|manual|0,1|arena=4'

    page.set_viewport_size(dict(width=390,height=844))
    page.evaluate(r'''async () => {
        const ui=BOPCupUI;
        ui('begin','0,1');ui('round','1|M,0,1');ui('match','1,1,1,0,1,1');
        ui('fight');ui('nativeMatchReady');
        const data=window.liveData, ctx=document.querySelector('#ikemen-canvas').getContext('2d');
        const frame=flags=>BOPArenaFrame(new Uint8Array(data.buffer),
            'pain\tPain\nshanks\tShanks\n','Crown Coliseum',640,635,4,flags);
        ctx.fillStyle='#fedcba';
        ctx.fillRect(0,0,300,150);
        for(let i=0;i<5;i++){
            if(frame(0)&4)BOPRecordFrame();
            await new Promise(resolve=>setTimeout(resolve,110));
        }
        data[1]=3; data[23]=0;
        frame(1|4|8|16);
        window.showReplay=()=>frame(1|4|8|16);
    }''')
    assert page.locator('.cinema-flash strong').text_content() == 'Perfect'
    page.wait_for_function("()=>{showReplay();return !document.querySelector('.instant-replay').hidden}")
    assert page.locator('.instant-replay canvas').evaluate(
        "el=>el.getContext('2d').getImageData(50,100,1,1).data[0]>100")
    page.evaluate('''() => {
        BOPCupUI('result','1,0,1,0,1,1'); BOPCupUI('champion','0');
    }''')
    page.locator('.victory-print').wait_for()
    assert 'Shanks' in page.locator('.victory-path').text_content()
    assert not page.locator('.podium-bracket').is_visible()
    button('View bracket').tap()
    assert page.locator('.podium-bracket .cup-tile').first.is_visible()
    button('Hide bracket').tap()
    assert page.locator('.film-buttons button').count() == 1
    page.locator('.film-buttons button').tap()
    assert page.locator('.film-buttons button').get_attribute('aria-pressed') == 'true'
    with page.expect_download() as download:
        button('Save victory poster').tap()
    assert download.value.path().read_bytes().startswith(b'\x89PNG')
    button('New tournament').tap()
    assert page.evaluate("BOPCupUI('poll')") == 'cancel'
    page.evaluate("BOPStartEngine()")
    assert page.evaluate("BOPCupUI('homePoll')") == 'randomtest'
    page.evaluate(r"""BOPCupUI('setup', BOPRoster.map((f, id) =>
        [id, f.label, f.universe, f.key].join('\t')).join('\n'))""")
    button('Random selection').tap()
    page.locator('.arena-options summary').tap()
    button('Grand final arena').tap()
    dialog.get_by_role('button', name='Mountain').tap()
    button('Start Battle of Power Cup').tap()
    assert page.evaluate("BOPCupUI('poll')").endswith('|arena=0,0,0,4')


def check_living_arenas(page):
    page.set_viewport_size(dict(width=1280, height=720))
    names = page.evaluate("""() => {
        const cinema = window.BOPCinema;
        const state = cinema.setup({music:false,replay:false});
        const game = document.createElement('canvas');
        game.width=1280;
        game.height=720;
        const ctx=game.getContext('2d');
        cinema.attach(state,game,game);
        const names=[];
        const floor=()=>{
            ctx.clearRect(0,0,game.width,game.height);
            cinema.paint(ctx,state,5000,2);
            return ctx.getImageData(820,608,260,80).data;
        };
        for(const [name] of cinema.themes){
            const frame=(round,time,center)=>cinema.update(state,[],[round,2,60,0,0,2,2],
                name,[center,635,4,0],time,1,0);
            frame(1,1000,640);
            if(state.life.alarm)throw Error('Stale alarm in '+name);
            if(state.life.props?.length)throw Error('Unexpected roadside props in '+name);
            const world=72;
            const before=floor();
            const player={x:640+4*world};
            cinema.contact(state,player,'guard',1100);
            if(state.life.alarm)throw Error('Guard disturbed scenery in '+name);
            cinema.contact(state,player,'heavy',1150);
            if(state.life.alarm<=1150||state.life.direction!==-1)throw Error('Missing background reaction in '+name);
            cinema.paint(ctx,state,1250,1);
            cinema.contact(state,player,'slam',1300);
            if(state.wave?.world!==world)throw Error('Missing shockwave in '+name);
            cinema.contact(state,player,'heavy',1400);
            const after=floor();
            if(after.some((channel,i)=>channel!==before[i]))throw Error('Permanent floor marks in '+name);
            frame(2,5100,300);
            if(state.wave)throw Error('Stale shockwave in '+name);
            names.push(name);
        }
        cinema.stop(state);
        return names;
    }""")
    scenes = runpy.run_path(str(ROOT/'tools/arena_pack.py'))['SCENES']
    assert names == [name for name, _ in scenes]


def check_portrait_art(page):
    page.set_viewport_size(dict(width=591, height=1280))
    page.evaluate("""async () => {
        const cinema = window.BOPCinema;
        const state = cinema.setup({music:false,replay:false});
        const game = document.createElement('canvas');
        document.body.append(game);
        cinema.attach(state,game,game);
        const canvas = document.createElement('canvas');
        canvas.width=256;canvas.height=556;
        const ctx=canvas.getContext('2d');
        ctx.setTransform(.2,0,0,.2,0,206);
        state.padding=1030;
        for(const [name] of cinema.themes){
            cinema.update(state,[],[1,2,60,0,0,2,2],name,[640,635,4,0],1000,1,0);
            const project=(pan,ground,zoom,shake=0)=>BOPPortraitFrame(name,pan,ground,zoom,shake,1);
            for(let retry=0;!state.projection && retry<100;retry++)
                await new Promise(resolve=>setTimeout(resolve,20));
            if(!state.projection||!state.life.below)throw Error('Missing scenery in '+name);
            const [,left,top,w,h]=project(0,635,.80);
            const foot=(635-top)/h;
            if(w>1560||project(0,635,1.06)[3]!==w)
                throw Error('Excess opening crop in '+name+' '+w);
            // Cover both camera stops at wide and close zoom, including shake.
            for(const [pan,ground,zoom] of [[-520,595,.80],[520,595,.80],[0,635,1],[-900,890,1.06],[900,890,1.06]]){
                const [,x,y,width,height]=project(pan,ground,zoom,-Math.sign(pan)*16);
                if(x>0||x+width<1280||y> -1027||y+height<1747||
                   Math.abs(y+foot*height-ground)>.01)
                    throw Error('Uncovered frame or drifting floor in '+name);
            }
            cinema.paint(ctx,state,1250,1);
            const pixels=ctx.getImageData(0,415,256,140).data;
            if(!pixels.some((v,i)=>i%4===3 && v>0))throw Error('Empty foreground in '+name);
            ctx.clearRect(0,-1030,1280,2780);
        }
        cinema.stop(state);
        game.remove();
    }""")


def check_motion_recovery(page):
    # A stalled decode from a previous selection must release the worker
    # queue. Simulate the stall with a worker that never replies.
    assert page.evaluate("""async () => {
        const WorkerClass = window.Worker;
        let terminated = false;
        try {
            let started;
            const decoding = new Promise(resolve => { started = resolve; });
            window.Worker = class {
                postMessage() { started(); }
                terminate() { terminated = true; }
            };
            await BOPLive.warmMotion(['pain']);
            await Promise.race([decoding, new Promise(resolve => setTimeout(resolve, 3000))]);
            await BOPLive.warmMotion([]);
            return terminated && !BOPMotionImage('pain-0.webp');
        } finally {
            window.Worker = WorkerClass;
        }
    }""")
    # A hung confirmed decoder must fall back to the image path. Picker
    # updates during preparation cannot discard the confirmed lineup.
    assert page.evaluate("""async () => {
        const original = window.Worker;
        const file = 'pain-0.webp';
        let stopped = false;
        try {
            window.Worker = class {
                postMessage() {}
                terminate() { stopped = true; }
            };
            const loading = BOPLive.prepareMotion([file]);
            await BOPLive.warmMotion([]);
            await loading;
            return stopped && BOPMotionImage(file)?.complete;
        } finally {
            window.Worker = original;
        }
    }""")
    # A single transient failure gets one retry, shared by mirror fighters.
    assert page.evaluate("""async () => {
        const file = 'pain-0.webp', original = window.fetch;
        let requests = 0;
        try {
            window.fetch = (url, opts) => {
                if (String(url).endsWith(file) && ++requests === 1) {
                    return Promise.resolve(new Response(null, {status: 503}));
                }
                return original(url, opts);
            };
            await BOPLive.warmMotion(['pain']);
            await BOPLive.prepareMotion([file, file]);
            return requests === 2 && BOPMotionImage(file)?.complete;
        } finally {
            window.fetch = original;
        }
    }""")


def check_motion_progress(page):
    # Each finished sheet renews the idle timer. The absolute deadline
    # must stay fixed and both timers must be released at match start.
    assert page.evaluate("""async () => {
        const schedule = window.setTimeout;
        const cancel = window.clearTimeout;
        const active = new Set();
        let idle = 0, limit = 0;
        try {
            window.setTimeout = (fn, delay, ...args) => {
                const id = schedule(fn, delay, ...args);
                if (delay === 8000) idle++;
                if (delay === 30000) limit++;
                if (delay === 8000 || delay === 30000) active.add(id);
                return id;
            };
            window.clearTimeout = id => {
                active.delete(id);
                cancel(id);
            };
            const files = ['pain-0.webp', 'shanks-0.webp'];
            await BOPLive.prepareMotion(files);
            return files.every(f => BOPMotionImage(f)?.complete)
                && idle === 3 && limit === 1 && !active.size;
        } finally {
            window.setTimeout = schedule;
            window.clearTimeout = cancel;
        }
    }""")


def check_roshi_layers(page):
    # Compare the live packed pixels for every shared pose with the original
    # page. A changed export must not silently leave an unregistered pose.
    key = 'master_roshi_definitive'
    folder = ROOT / 'tools/engine/motion' / key
    atlas = json.loads((folder / 'atlas.json').read_text())
    files = {}
    for index in range(len(atlas['pages'])):
        source = folder / f'{index}.webp'
        digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        name = f'{key}-motion-{index}-{digest}.webp'
        files[name] = source
        page.route('**/cels/'+name, lambda route: route.fulfill(path=files[Path(route.request.url).name]))
    ref = ROOT / 'tools/engine/cels' / f'{key}-0.webp'
    digest = hashlib.sha256(ref.read_bytes()).hexdigest()[:16]
    page.route(f'**/cels/{key}-0-{digest}.webp', lambda route: route.fulfill(path=ref))
    rects = sorted({tuple(frame[8:]) for frame in atlas['frames']})
    assert len(rects) == 74
    script = """async ([files,rects,fallback]) => {
        const original = BOPAssets.motionSheet, bitmap=window.createImageBitmap;
        try {
            if(fallback)window.createImageBitmap=undefined;
            BOPAssets.motionSheet = async () => null;
            await BOPLive.prepareMotion(files);
            const missed=[];
            for(const [i,file] of files.entries()){
                const sheet=BOPMotionImage(file);
                const source=new Image();
                source.src='bop-ui/cels/'+file;
                await source.decode();
                const canvas=document.createElement('canvas');
                canvas.width=source.width;
                canvas.height=source.height;
                const ctx=canvas.getContext('2d',{willReadFrequently:true});
                ctx.drawImage(source,0,0);
                for(const [index,x,y,w,h] of rects){
                    if(index!==i)continue;
                    const before=ctx.getImageData(x,y,w,h).data;
                    const crop=sheet.pixels(x,y,w,h);
                    const after=fallback?crop.getContext('2d').getImageData(0,0,w,h).data:crop;
                    if(after.length!==before.length)throw new Error('wrong decode path');
                    let changed=0;
                    for(let j=0;j<before.length;j+=4){
                        if(Math.abs(before[j]-after[j])>35)changed++;
                    }
                    if(changed<100||changed>w*h/4)missed.push([file,x,y,changed]);
                }
            }
            return missed;
        }finally{
            BOPAssets.motionSheet=original;
            window.createImageBitmap=bitmap;
        }
    }"""
    for fallback in (False, True):
        missing = page.evaluate(script, [list(files), rects, fallback])
        assert not missing, missing


def check_motion_loading(page):
    # A direct match can bypass the picker entirely. A discarded selection
    # must never evict the confirmed set, even with a delayed catalog.
    assert page.evaluate("""async () => {
        const panel = document.createElement('div');
        BOPLive.settings(panel);
        const select = name => [...panel.querySelectorAll('button')].find(b => b.textContent === name).click();
        const file = 'pain-0.webp';
        select('Performance');
        select('Classic sprites');
        await BOPLive.prepareMotion([file]);
        if (BOPLive.enhanced || BOPMotionImage(file)) return false;
        select('Enhanced sprites');
        const stale = BOPLive.warmMotion(['shanks']);
        await BOPLive.prepareMotion([file, file]);
        await stale;
        if (!BOPLive.enhanced || !BOPMotionImage(file)?.complete || BOPMotionImage(file)) return false;
        select('Balanced');
        await BOPLive.warmMotion(['pain']);
        await BOPLive.prepareMotion([file]);
        return true;
    }""")


def main():
    keys = ['pain', 'shanks']
    keys += sorted(p.stem for p in ART.glob('*.webp') if p.stem not in keys)
    roster = [dict(key=k, label=k.title(), universe='Naruto' if k == 'pain' else 'Other')
              for k in keys]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chromium', executable_path=os.getenv('CHROMIUM'))
        page = browser.new_page(is_mobile=True, has_touch=True)
        page.set_default_timeout(5000)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('**/*', serve)
        page.add_init_script("Object.defineProperty(document, 'fullscreenEnabled', {value:false})")
        page.add_init_script('window.BOPRoster = ' + json.dumps(roster))
        page.goto('https://menu.test/')
        page.evaluate("""() => {
            const saved = new Set(BOPRoster.slice(1).map(f => f.key));
            const maps = new Set();
            BOPAssets.installedArenas = async () => new Set(maps);
            BOPAssets.arenaPlan = async keys => ({arena:true,keys,total:keys.every(k=>maps.has(k))?0:1});
            BOPAssets.arenaArt = async key => {
                return (await fetch('/'+key.slice(4).padStart(2,'0')+'.webp')).blob();
            };
            BOPAssets.installedFighters = async () => new Set(saved);
            BOPAssets.fighterPlan = async keys => ({keys, total:keys.every(k => saved.has(k)) ? 0 : 1});
            BOPAssets.saveOffline = async plan => {
                plan.keys.forEach(key => (plan.arena?maps:saved).add(key));
                return {cancelled:false};
            };
            window.BOPStartEngine = () => BOPCupUI('homeOpen', '@stage\\t4\\tMountain\\n' +
                BOPCinema.themes.map(([name],i) => '@stage\\t'+(5+i)+'\\t'+name+'\\n').join('') + BOPRoster.map((f, id) =>
                [id, f.label, f.universe, f.key].join('\\t')).join('\\n'));
            BOPShowHome();
        }""")
        check_motion_recovery(page)
        check_motion_progress(page)
        check_menu(page)
        check_roshi_layers(page)
        check_motion_loading(page)
        assert page.evaluate('''async () => {
            const page=BOPMotionImage('pain-0.webp');
            if(!page.complete||BOPMotionImage('pain-0.webp'))return false;
            const image=new Image();
            image.src='bop-ui/cels/pain-0.webp';
            await image.decode();
            const canvas=document.createElement('canvas');
            canvas.width=page.naturalWidth;canvas.height=page.naturalHeight;
            const ctx=canvas.getContext('2d',{willReadFrequently:true});
            ctx.drawImage(image,0,0);
            // Clip across runs, reuse the buffer for a smaller crop, then hit the page edge.
            for(const rect of [[0,0,512,384],[86,72,123,171],[127,5,12,256],[128,0,128,128],[257,10,460,300],[760,7,264,377]]){
                const expected=ctx.getImageData(...rect).data;
                const actual=page.pixels(...rect);
                if(!(actual instanceof Uint8Array)||actual.length!==expected.length)return false;
                if(!expected.every((v,i)=>actual[i]===v))return false;
            }
            return true;
        }''')
        check_living_arenas(page)
        check_portrait_art(page)
        assert not errors, errors
        browser.close()
    print(f'Mobile menus passed across {len(SIZES)} viewport sizes and {len(keys)} fighters')


if __name__ == '__main__':
    main()
