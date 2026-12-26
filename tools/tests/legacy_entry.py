"""Browser regression for legacy retirement. Uses a loopback origin, never real player data."""
import tempfile,shutil,functools,json,threading,os
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright

if not __debug__:
    raise SystemExit('Enable assertions before running this test')


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control','no-cache, no-store')
        super().end_headers()
    def log_message(self,*args):
        pass

with tempfile.TemporaryDirectory() as folder,sync_playwright() as pw:
    root=Path(folder)/'Battle-Of-Power'
    root.mkdir()
    prefix='bop-shell:/Battle-Of-Power/:'
    (root/'index.html').write_text('<p>Previous launcher</p>')
    (root/'sw.js').write_text("""self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));""")
    server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=folder))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{server.server_port}/Battle-Of-Power/'
    browser=pw.chromium.launch(executable_path=os.getenv('BOP_CHROMIUM'))
    c=browser.new_context()
    p=c.new_page()
    p.goto(url)
    p.evaluate("""async()=>{
        await navigator.serviceWorker.register('./sw.js',{updateViaCache:'none'});
        await navigator.serviceWorker.ready;
        await caches.open('bop-shell:/Battle-Of-Power/:old');
        await caches.open('battle-of-power-assets-v1:/Battle-Of-Power/native/');
        await caches.open('other-app');
        localStorage.setItem('bop-render','high');
    }""")
    p.wait_for_function("!!navigator.serviceWorker.controller")
    shutil.copyfile('tools/arcadia/retire.js',root/'sw.js')
    shutil.copyfile('tools/arcadia/saves.html',root/'index.html')
    p.evaluate("async()=>{const reg=await navigator.serviceWorker.getRegistration(); await reg.update()}")
    for _ in range(100):
        keys=p.evaluate("caches.keys()")
        if not any(x.startswith(prefix) for x in keys) and p.evaluate("async()=>!(await navigator.serviceWorker.getRegistration())"):
            break
        p.wait_for_timeout(100)
    else:
        raise RuntimeError('The retired worker did not finish cache cleanup')
    assert 'other-app' in keys and 'battle-of-power-assets-v1:/Battle-Of-Power/native/' in keys
    assert not any(x.startswith(prefix) for x in keys)
    p.reload()
    p.wait_for_selector('#save')
    with p.expect_download() as download:
        p.click('#save')
    doc=json.loads(download.value.path().read_text())
    assert doc=={'format':'battle-save-1','values':{'render':'high'}}
    assert p.evaluate("localStorage.getItem('bop-render')")=='high'
    clean=browser.new_page()
    clean.route('https://arcadia-4o4.pages.dev/',lambda r:r.fulfill(body='Arcadia',content_type='text/html'))
    clean.goto(url)
    clean.wait_for_url('https://arcadia-4o4.pages.dev/')
    print('PASS scoped legacy worker retirement, preserved external caches, retained save export and new-player redirect')
    browser.close()
    server.shutdown()
