"""Exercise the shipped menus in touch Chromium without loading the WASM engine."""
import json
import os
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
    assert dialog.locator('.universe-mark svg').count() == 3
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
    assert page.evaluate("BOPCupUI('homePoll')") == 'quick|freebattle|1|1'
    assert page.locator('#bop-transition').is_visible()
    page.evaluate('BOPStartEngine()')
    button('Fight').tap()
    button('More options').tap()
    button('Team mode').tap()
    dialog.get_by_role('button', name='Cancel').tap()
    button('Apply options').tap()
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
            BOPAssets.installedFighters = async () => new Set(saved);
            BOPAssets.fighterPlan = async keys => ({keys, total:keys.every(k => saved.has(k)) ? 0 : 1});
            BOPAssets.saveOffline = async plan => {
                plan.keys.forEach(key => saved.add(key));
                return {cancelled:false};
            };
            window.BOPStartEngine = () => BOPCupUI('homeOpen', BOPRoster.map((f, id) =>
                [id, f.label, f.universe, f.key].join('\\t')).join('\\n'));
            BOPShowHome();
        }""")
        check_menu(page)
        assert not errors, errors
        browser.close()
    print(f'Mobile menus passed across {len(SIZES)} viewport sizes and {len(keys)} fighters')


if __name__ == '__main__':
    main()
