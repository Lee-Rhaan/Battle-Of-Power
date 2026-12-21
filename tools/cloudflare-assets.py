#!/usr/bin/env python3
"""Stage, retain, verify and remove only content-addressed remote assets.
No billing resources or Worker code. Existing native archive format is unchanged.
"""
import argparse, concurrent.futures, hashlib, json, os, re, shutil, time, urllib.error, urllib.request
from pathlib import Path

HOST='https://battle-of-power-assets.rhaanking.workers.dev'
LIVE='https://lee-rhaan.github.io/Battle-Of-Power/native/bop-manifest.json'
ORIGIN='https://lee-rhaan.github.io'
HEX=re.compile(r'[a-f0-9]{64}\Z')
CHUNK=16*1024**2
THRESHOLD=64*1024
REPORT_NAME='report.json'
CELS = Path('bop-ui/cels')
MOTION_NAME = re.compile(r'[a-z0-9_-]+-motion-[0-9]+-([a-f0-9]{16})\.webp')

def digest(b): return hashlib.sha256(b).hexdigest()
def valid(h):
    if not isinstance(h,str) or not HEX.fullmatch(h): raise ValueError('Invalid content hash')
    return h

def fetch(url, cors=False):
    # The manifest can become visible before every immutable chunk has
    # propagated. Immutable asset GETs can briefly return 409 or 404.
    # Retry with a fresh URL and still require the exact bytes and CORS.
    is_asset=url.startswith(HOST+'/assets/')
    attempts=8 if is_asset else 4
    for i in range(attempts):
        request_url=url
        if i and is_asset:
            separator='&' if '?' in url else '?'
            request_url=url+separator+'bop_verify='+str(time.time_ns())
        try:
            req=urllib.request.Request(request_url,headers={'Cache-Control':'no-cache','Origin':ORIGIN,'User-Agent':'Battle-of-Power-asset-ci'})
            with urllib.request.urlopen(req,timeout=90) as r:
                if cors and r.headers.get('Access-Control-Allow-Origin') not in ('*',ORIGIN):
                    raise ValueError('Missing asset CORS: '+url)
                return r.read()
        except urllib.error.HTTPError as exc:
            retryable = exc.code in (404,408,425,429,500,502,503,504) or (is_asset and exc.code == 409)
            if not retryable or i==attempts-1:
                raise ValueError(f'Remote HTTP {exc.code}: {url}') from exc
            if i==0:
                print(f'Retrying remote HTTP {exc.code}: {url}',flush=True)
        except (OSError,ValueError) as exc:
            if i==attempts-1:
                raise ValueError('Remote fetch failed: '+url) from exc
        time.sleep(min(2**i,12))
    raise ValueError('Remote fetch exhausted: '+url)

def writejson(p,x): p.write_text(json.dumps(x,separators=(',',':')),encoding='utf-8')
def readjson(p): return json.loads(p.read_text())
def manifest(site): return site/'native/bop-manifest.json'
def motion_parts(remote):
    # These names are used to prune and restore files. Never trust paths from
    # a manifest, including the previous live build used for retention.
    for name, page in remote.get('motion', {}).items():
        match = MOTION_NAME.fullmatch(name)
        h = valid(page['sha'])
        if not match or not h.startswith(match[1]) or not valid_chunk_size(page['bytes']):
            raise ValueError('Invalid motion page: '+name)
        yield name, h, page['bytes']


def remote_parts(remote):
    if remote.get('schema')!=1 or remote.get('base')!=HOST or not isinstance(remote.get('blobs'),dict): raise ValueError('Unexpected remote routing configuration')
    out={}
    for h,e in remote['blobs'].items():
        valid(h); n=e['bytes']; parts=e['parts']
        if type(n)!=int or n<=0 or not parts: raise ValueError('Invalid blob size')
        if sum(p['bytes'] for p in parts)!=n: raise ValueError('Invalid parts size')
        for p in parts:
            ph=valid(p['sha']); size=p['bytes']
            if type(size)!=int or not 0<size<=CHUNK or (ph in out and out[ph]!=size): raise ValueError('Invalid chunk')
            out[ph]=size
    for _, h, size in motion_parts(remote):
        if h in out and out[h] != size:
            raise ValueError('Conflicting motion page size')
        out[h] = size
    return out

def valid_chunk_size(n):
    return isinstance(n,int) and not isinstance(n,bool) and 0<n<=CHUNK


def link_blob(source, target):
    # Immutable blobs can be shared across staging directories on one volume.
    try: os.link(source,target)
    except OSError: shutil.copyfile(source,target)

def stage_motion(folder, dest):
    catalog = folder / 'motion.json'
    if not catalog.is_file():
        return {}
    pages = {}
    for names in readjson(catalog).values():
        for name in names:
            match = MOTION_NAME.fullmatch(name)
            if not match:
                raise ValueError('Unexpected motion filename: '+name)
            source = folder / name
            size = source.stat().st_size
            if not valid_chunk_size(size):
                raise ValueError('Unsupported motion page size: '+name)
            h = digest(source.read_bytes())
            if not h.startswith(match[1]):
                raise ValueError('Motion page integrity: '+name)
            target = dest / (h+'.bin')
            if not target.exists():
                link_blob(source, target)
            pages[name] = {'sha': h, 'bytes': size}
    return pages


def prepare(site,stage,previous=None):
    m=readjson(manifest(site)); assert m['version']==2 and 'buildId' not in m,'Expected unfinalized native manifest'
    public=stage/'public'; dest=public/'assets'; dest.mkdir(parents=True,exist_ok=False)
    blobs=site/'native/asset-blobs'; selected={}; keep=set()
    for e in m['entries']:
        if e.get('ranges'): continue
        h=valid(e['sha']); n=e['bytes']
        if e['path'].lower().startswith(('chars/','stages/')) and n>=THRESHOLD: selected[h]=n
        else: keep.add(h)
    keep.add(m['engine']['gzipSha'])
    for p in [m.get('corepack'),*m.get('scriptpacks',{}).values()]:
        if p: keep.add(p['sha'])
    for h in keep: selected.pop(h,None)
    if not selected: raise ValueError('No external asset candidates')
    routes={}
    for h,n in sorted(selected.items()):
        b=(blobs/(h+'.bin')).read_bytes()
        if len(b)!=n or digest(b)!=h: raise ValueError('Local asset integrity: '+h)
        parts=[]
        for start in range(0,n,CHUNK):
            part=b[start:start+CHUNK]; ph=h if n<=CHUNK else digest(part); p=dest/(ph+'.bin')
            if not p.exists():
                if n<=CHUNK: link_blob(blobs/(h+'.bin'),p)
                else: p.write_bytes(part)
            parts.append({'sha':ph,'bytes':len(part)})
        routes[h]={'bytes':n,'parts':parts}
    motion = stage_motion(site/'native'/CELS, dest)
    remote={'schema':1,'base':HOST,'blobs':routes,'motion':motion}
    current=remote_parts(remote)
    # Retain the actual currently published Pages release, not an abandoned upload.
    old=previous if previous is not None else json.loads(fetch(LIVE+'?migration='+str(time.time_ns())))
    if old.get('version')!=2 or not old.get('buildId'): raise ValueError('Cannot confirm previous live build')
    prior=remote_parts(old['remoteAssets']) if 'remoteAssets' in old else {}
    combined=dict(current)
    for h,n in prior.items():
        if h in combined and combined[h]!=n: raise ValueError('Conflicting prior asset size')
        combined[h]=n
    if len(combined)+3>20000: raise ValueError('Cloudflare free asset-file limit; no deployment made')
    index={'schema':1,'run':os.getenv('GITHUB_RUN_ID','local')+'-'+os.getenv('GITHUB_RUN_ATTEMPT','1'),'parts':combined,'previousBuild':old['buildId']}
    reuse=False
    # A failed publisher may already have uploaded a matching remote index.
    # Never treat that index as proof that newly added assets are live. Reuse
    # only when the current assets are covered by the actual published Pages build.
    if prior and set(current).issubset(prior) and os.getenv('BOP_FORCE_ASSET_DEPLOY','').lower()!='true':
        try:
            deployed=json.loads(fetch(HOST+'/manifest.json?reuse='+str(time.time_ns()),cors=True))
            # The worker may still retain chunks from the preceding release.
            # Reuse only when it also serves every current and live chunk.
            parts=deployed.get('parts')
            if (deployed.get('schema')==1 and isinstance(deployed.get('run'),str)
                    and isinstance(parts,dict) and len(parts)+3<=20000
                    and all(HEX.fullmatch(h) and valid_chunk_size(n) for h,n in parts.items())
                    and all(parts.get(h)==n for h,n in combined.items())):
                index=deployed; combined=parts; reuse=True
        except Exception as e: print('Remote manifest not reusable; will deploy:',type(e).__name__)
    writejson(public/'manifest.json',index)
    (stage/'deploy-required').write_text('false' if reuse else 'true')
    print('Cloudflare deployment:', 'unchanged — reuse existing version' if reuse else 'required')
    (public/'_headers').write_text('/*\n  Access-Control-Allow-Origin: *\n  X-Content-Type-Options: nosniff\n/manifest.json\n  Cache-Control: no-store\n/assets/*\n  Cache-Control: public, max-age=31536000, immutable\n')
    (public/'index.html').write_text('<!doctype html><html lang="en"><meta charset="utf-8"><title>Battle of Power assets</title><h1>Battle of Power asset service</h1><p>Static character and stage resources. Play on the original GitHub Pages site.</p></html>')
    writejson(stage/'wrangler.jsonc',{'name':'battle-of-power-assets','compatibility_date':'2026-12-09','workers_dev':True,'assets':{'directory':'./public','html_handling':'auto-trailing-slash','not_found_handling':'none'}})
    m['remoteAssets']=remote; writejson(manifest(site),m)
    writejson(stage/REPORT_NAME,{'currentBytes':sum(current.values()),'currentBlobs':len(selected),'motionPages':len(motion),'currentParts':len(current),'retainedParts':len(set(combined)-set(current)),'deployedParts':len(combined),'deployedBytes':sum(combined.values()),'reusedDeployment':int(reuse)})
    print('Cloudflare asset plan:',readjson(stage/REPORT_NAME))

def retain(site,stage):
    # PRs never deploy. Retrieve superseded production chunks on the publisher
    # only, validating against the same immutable promotion receipt.
    index=readjson(stage/'public/manifest.json')
    current=remote_parts(readjson(manifest(site))['remoteAssets'])
    dest=stage/'public/assets'
    def restore_prior(item):
        h,n=item
        path=dest/(valid(h)+'.bin')
        if h in current:
            if current[h]!=n or path.stat().st_size!=n:raise ValueError('Invalid staged asset: '+h)
            return
        if not valid_chunk_size(n):raise ValueError('Invalid retained size')
        b=fetch(HOST+'/assets/'+h+'.bin',cors=True)
        if len(b)!=n or digest(b)!=h:raise ValueError('Prior live asset unavailable: '+h)
        path.write_bytes(b)
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(restore_prior,index['parts'].items()))

def prune(site):
    m=readjson(manifest(site)); remote_parts(m['remoteAssets'])
    for h in m['remoteAssets']['blobs']: (site/'native/asset-blobs'/(h+'.bin')).unlink(missing_ok=True)

    for name, _, _ in motion_parts(m['remoteAssets']):
        (site/'native'/CELS/name).unlink(missing_ok=True)

def restore(site,cache):
    m=readjson(manifest(site)); remote_parts(m['remoteAssets'])
    for h in m['remoteAssets']['blobs']:
        name=h+'.bin'; p=site/'native/asset-blobs'/name
        if not p.exists(): link_blob(cache/'asset-blobs'/name,p)

    for name, _, _ in motion_parts(m['remoteAssets']):
        path = site/'native'/CELS/name
        if not path.exists():
            link_blob(cache/CELS/name, path)

def verify(site,stage):
    index=readjson(stage/'public/manifest.json')
    for i in range(15):
        try:
            if json.loads(fetch(HOST+'/manifest.json?run='+index['run'],cors=True))==index: break
        except Exception: pass
        time.sleep(4)
    else: raise ValueError('New Cloudflare deployment not visible')
    def check(item):
        h,n=item
        url=HOST+'/assets/'+valid(h)+'.bin'
        try:
            b=fetch(url,cors=True)
        except (OSError,ValueError) as exc:
            raise ValueError('Remote chunk unavailable: '+h+' ('+str(n)+' bytes): '+str(exc)) from exc
        if len(b)!=n or digest(b)!=h:
            raise ValueError('Remote integrity failed: '+h)
    # Both checks read the same immutable deployment. Run the browser while
    # the asset checks are in flight, and require every result before Pages.
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        checks = pool.map(check, index['parts'].items())
        verify_loader(site)
        for _ in checks:
            pass
    print('All current and retained remote chunks verified:',len(index['parts']))

def verify_loader(site):
    from playwright.sync_api import sync_playwright
    m=readjson(manifest(site)); remote=m['remoteAssets']['blobs']; bypath={e['path']:e for e in m['entries']}; chosen={}
    for g in m['groups']:
        if g['kind']!='fighter':continue
        paths=list(g['paths']); paths+= [r['path'] for p in g['paths'] for r in bypath[p].get('ranges',[])]
        es=[bypath[p] for p in paths if p in bypath and not bypath[p].get('ranges') and bypath[p]['sha'] in remote]
        if es: chosen[g['id']]=min(es,key=lambda e:(not (e.get('parent') or e['path'].lower().endswith(('.sff','.snd'))),e['bytes']))['path']
    if not chosen: raise ValueError('No fighter assets selected for browser test')
    split=next((e for e in m['entries'] if not e.get('ranges') and e['sha'] in remote and len(remote[e['sha']]['parts'])>1),None)
    paths=list(dict.fromkeys([*chosen.values(),*([split['path']] if split else [])]))
    with sync_playwright() as p:
        launch={'headless':True,'args':['--no-sandbox']}
        if os.getenv('BOP_CHROMIUM'):launch['executable_path']=os.environ['BOP_CHROMIUM']
        else: launch['channel']='chromium'
        browser=p.chromium.launch(**launch)
        try:
            page=browser.new_page(service_workers='block');page.set_default_timeout(180000)
            prefix=ORIGIN+'/Battle-Of-Power/native/'
            def route(r):
                from urllib.parse import urlparse,unquote
                name=unquote(urlparse(r.request.url).path).split('/native/',1)[-1]
                if name=='__cloudflare_probe__.html':r.fulfill(status=200,content_type='text/html',body='<!doctype html><html data-bop-launcher><script src="bop-assets.js"></script><body></body></html>');return
                file=(site/'native'/name).resolve()
                if not file.is_relative_to((site/'native').resolve()) or not file.is_file():r.fulfill(status=404,body='Missing test file');return
                if name.endswith('.js'):r.fulfill(path=str(file),content_type='application/javascript')
                elif name.endswith('.json'):r.fulfill(path=str(file),content_type='application/json')
                else:r.fulfill(path=str(file))
            page.route(prefix+'**',route);requests=[]
            page.on('request',lambda r:requests.append(r.url) if r.url.startswith(HOST+'/assets/') else None)
            page.goto(prefix+'__cloudflare_probe__.html')
            js="""async paths=>{const a=BOPAssets,m=await a.manifest();for(const path of paths){const e=m.entries.find(x=>x.path===path);const b=await a.readDecoded(e,path);if(b.length!==e.raw)throw Error('Wrong decoded size '+path);a.done(path);}
            const file=Object.keys(m.remoteAssets.motion||{})[0];
            if(file){
                const image=await createImageBitmap(await a.motionSheet(file));
                image.close();
            }
            return a.diagnostics().counters.network;}"""
            assert page.evaluate(js,paths)>0 and requests,'Production loader did not download remote assets'
            requests.clear();page.reload();assert page.evaluate(js,paths)==0 and not requests,'Persistent cache was not reused'
            print('Production browser loader and persistent cache passed:',len(chosen),'fighters sampled')
        finally:browser.close()

def report(site,stage):
    r=readjson(stage/REPORT_NAME); r['publishedBytes']=sum(p.stat().st_size for p in site.rglob('*') if p.is_file());r['pagesHeadroomBytes']=max(0,1_000_000_000-r['publishedBytes'])
    writejson(site/'native/bop-hosting-report.json',r)
    if r['publishedBytes']>950*1024**2:raise ValueError('Pages still too large')
    with open(os.environ.get('GITHUB_STEP_SUMMARY',os.devnull),'a') as f:
        f.write('\n## Cloudflare static asset migration\n'+''.join(f'- {k}: {v:,}\n' for k,v in r.items()))
    print(r)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','retain','prune','restore','verify','report']);p.add_argument('site',type=Path);p.add_argument('other',type=Path,nargs='?');a=p.parse_args()
    if a.action=='prune':prune(a.site)
    else:globals()[a.action](a.site,a.other)
