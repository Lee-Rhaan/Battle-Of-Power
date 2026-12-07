#!/usr/bin/env python3
"""Battle of Power browser performance patch. Run on CI, never on the uploads."""
import argparse, gzip, hashlib, io, json, re, struct, wave, zipfile
from pathlib import Path, PurePosixPath


def snd_entries(data):
    if data[:11] != b'ElecbyteSnd' or len(data) < 24:
        raise ValueError('Invalid SND signature')
    count, offset = struct.unpack_from('<II', data, 16)
    if count > 100000 or offset < 24 or offset > len(data):
        raise ValueError('Invalid SND directory')
    first = offset
    for i in range(count):
        if offset + 16 > len(data): raise ValueError('Truncated SND header')
        nxt, size, group, number = struct.unpack_from('<IIii', data, offset)
        end = offset + 16 + size
        if end > len(data): raise ValueError('Truncated SND clip')
        if i+1 < count and (nxt < end or nxt >= len(data)): raise ValueError('Invalid next SND offset')
        yield group, number, data[offset+16:end]
        offset = nxt


def optimize_wave(payload):
    # Python 3.12 ships audioop. Keep original low-rate mono clips byte-for-byte.
    import audioop
    with wave.open(io.BytesIO(payload), 'rb') as src:
        channels, width, rate, frames, compression, _ = src.getparams()
        if compression != 'NONE' or channels not in (1,2) or width not in (1,2,3,4):
            return payload
        if channels == 1 and rate <= 24000: return payload
        pcm = src.readframes(frames)
    # WAV 8-bit samples are unsigned; audioop expects signed samples.
    if width == 1: pcm = audioop.bias(pcm, 1, -128)
    if width != 2: pcm = audioop.lin2lin(pcm, width, 2)
    if channels == 2: pcm = audioop.tomono(pcm, 2, .5, .5)
    out_rate = min(rate, 24000)
    if out_rate != rate: pcm, _ = audioop.ratecv(pcm, 2, 1, rate, out_rate, None, 1, 1)
    out = io.BytesIO()
    with wave.open(out, 'wb') as dst:
        dst.setnchannels(1); dst.setsampwidth(2); dst.setframerate(out_rate); dst.writeframes(pcm)
    result = out.getvalue()
    return result if len(result) < len(payload) else payload


def optimize_snd(path):
    original = path.read_bytes()
    entries = list(snd_entries(original))
    first = struct.unpack_from('<I', original, 20)[0]
    out = bytearray(original[:first]); changed = 0
    for group, number, clip in entries:
        try: new = optimize_wave(clip)
        except (wave.Error, EOFError, ValueError): new = clip
        changed += new != clip
        nxt = len(out) + 16 + len(new)
        out.extend(struct.pack('<IIii', nxt, len(new), group, number)); out.extend(new)
    rebuilt = list(snd_entries(out))
    assert [(g,n) for g,n,_ in entries] == [(g,n) for g,n,_ in rebuilt], 'Sound ID mismatch'
    # Validate durations and every rewritten PCM file before replacing the staged copy.
    for (_,_,a),(_,_,b) in zip(entries, rebuilt):
        if a == b: continue
        with wave.open(io.BytesIO(a)) as wa, wave.open(io.BytesIO(b)) as wb:
            assert abs(wa.getnframes()/wa.getframerate()-wb.getnframes()/wb.getframerate()) <= .002
    if len(out) < len(original):
        path.write_bytes(out); after = len(out)
    else: after = len(original); changed = 0
    return {'file':path.name,'before':len(original),'after':after,'clips':len(entries),'converted':changed}


def prepare(upstream):
    # Only Luffy is changed by default; the two proven Zoro packs remain untouched.
    report=[]
    for path in sorted((upstream/'content/chars/luffy').glob('*')):
        if path.suffix.lower()=='.snd':
            report.append(optimize_snd(path))
    (upstream/'bop-audio-report.json').write_text(json.dumps(report,indent=2))
    print('Audio optimization:',json.dumps(report))
    # Remove the optional opening movie from the default motif, not from fighters or stages.
    motif=upstream/'content/data/ikemen1/system.def'
    if motif.is_file():
        text=motif.read_bytes()
        changed=re.sub(rb'(?im)^([ \t]*logo\.storyboard[ \t]*=)[^\r\n]*',rb'\1 ',text)
        if changed!=text:
            motif.write_bytes(changed)
            print('Optional logo storyboard disabled for faster startup')


def stage_check(z, names):
    roster=names.get('data/select.def')
    if not roster: raise ValueError('Missing data/select.def')
    stages=set()
    for line in z.read(roster).decode('latin-1').splitlines():
        line=line.split(';',1)[0]
        for path in re.findall(r'(stages[/\\][^,;\r\n]+?\.def)',line,re.I):
            stages.add(path.replace('\\','/').strip())
    if not stages: raise ValueError('No stages found in select.def')
    for stage in sorted(stages):
        actual=names.get(stage.casefold())
        if not actual: raise ValueError('Missing stage: '+stage)
        section=''; sprite_refs=[]
        for line in z.read(actual).decode('latin-1').splitlines():
            line=line.split(';',1)[0].strip()
            if line.startswith('['): section=line.strip('[]').strip().lower()
            elif '=' in line and section=='bgdef':
                key,value=line.split('=',1)
                if key.strip().lower()=='spr' and value.strip(): sprite_refs.append(value.strip().strip('"').replace('\\','/'))
        for ref in sprite_refs:
            rel=str(PurePosixPath(stage).parent/ref)
            if ref.casefold() not in names and rel.casefold() not in names:
                raise ValueError(f'{stage}: missing sprite archive {ref}')
    return sorted(stages)


def once(source, anchor, replacement, label):
    if source.count(anchor)!=1: raise ValueError('Upstream changed: '+label+' (patch not applied)')
    return source.replace(anchor,replacement,1)


def patch_shell(web):
    fs=web/'fs-shim.js'; text=fs.read_text()
    text=once(text,'if (l.compSize === 0 && l.size === 0) {', '''if (l.asset) {
                                try {
                                        const raw = await globalThis.BOPAssets.read(l.asset, path);
                                        globalThis.BOPAssets.phase(path, "Decoding assets");
                                        try { data = await globalThis.BOPAssets.decode(l.asset, raw); }
                                        catch (err) { await globalThis.BOPAssets.evict(l.asset); throw err; }
                                } catch (err) {
                                        globalThis.BOPAssets.report(path, err);
                                        throw err;
                                } finally { globalThis.BOPAssets.done(path); }
                        } else if (l.compSize === 0 && l.size === 0) {''','lazy hydration')
    text=once(text,'globalThis.mountZipIndex = mountZipIndex;', '''globalThis.mountBopAssets = async function (mountPoint) {
                const manifest = await globalThis.BOPAssets.manifest();
                mountPoint = absPath(mountPoint);
                mkdirAt(mountPoint);
                for (const dir of manifest.dirs || []) mkdirAt(mountPoint + "/" + dir);
                let files = 0;
                for (const e of manifest.entries) {
                        setFileAt(mountPoint + "/" + e.path, makeLazyFile({
                                asset: e, compSize: e.bytes, size: e.raw, method: e.method, crc: e.crc
                        }));
                        lazyState.files++;
                        lazyState.bytes += e.bytes;
                        files++;
                }
                const restored = restoreSaves();
                return { lazy: true, files, restored, total: manifest.total };
        };
        globalThis.mountZipIndex = mountZipIndex;''','manifest mount')
    # Bound only immutable large character buffers; never discard open or modified nodes.
    text=once(text,'const fds = new Map();','''const fds = new Map();
        const bopIdle = new Map();
        const bopBudget = 96 * 1024 * 1024;
        let bopTimer;
        function bopRemember(node, backing, path) {
                if (!backing.asset || backing.size < 4 * 1024 * 1024 ||
                    !/^\\/ikemen\\/chars\\/.*\\.(sff|snd)$/i.test(absPath(path)) || node.bopDirty) return;
                node.bopBacking = backing;
                bopIdle.set(node, Date.now());
                bopSchedule();
        }
        function bopForget(node) {
                node.bopDirty = true;
                delete node.bopBacking;
                bopIdle.delete(node);
        }
        function bopTrim(budget = bopBudget) {
                const opened = new Set(Array.from(fds.values(), f => f.node));
                let bytes = 0, released = 0;
                for (const node of bopIdle.keys()) bytes += node.buf?.byteLength || 0;
                for (const [node, time] of [...bopIdle].sort((a,b) => a[1]-b[1])) {
                        if (bytes <= budget) break;
                        if (opened.has(node) || node.lazyFetch || !node.bopBacking || !node.buf || !globalThis.BOPAssets.canReuse(node.bopBacking.asset)) continue;
                        const n = node.buf.byteLength;
                        node.lazy = node.bopBacking;
                        node.buf = null;
                        bopIdle.delete(node);
                        delete node.bopBacking;
                        lazyState.hydrated--;
                        lazyState.hydratedBytes -= node.lazy.compSize;
                        bytes -= n; released += n;
                }
                return released;
        }
        function bopSchedule() {
                clearTimeout(bopTimer);
                bopTimer = setTimeout(() => bopTrim(), 1200);
        }
        globalThis.__bopTrimVfs = bopTrim;
        globalThis.__bopVfsStats = () => ({bytes:[...bopIdle.keys()].reduce((n,x)=>n+(x.buf?.byteLength||0),0),budget:bopBudget,files:bopIdle.size});''','idle buffer manager')
    text=once(text,'node.buf = data;\n                                node.size = data.length;', 'node.buf = data;\n                                node.size = data.length;\n                                bopRemember(node, l, path);','remember backing')
    text=once(text,'const fd = nextFd++;\n                                fds.set(fd, {\n                                        node,','if (accmode !== constants.O_RDONLY || (flags & constants.O_TRUNC)) bopForget(node);\n                                else if (bopIdle.has(node)) bopIdle.set(node, Date.now());\n                                const fd = nextFd++;\n                                fds.set(fd, {\n                                        node,','open tracking')
    text=once(text,'if (!fds.delete(fd) && fd > 2) throw errnoError("EBADF", "fd " + fd);','const closed = fds.get(fd);\n                        if (!fds.delete(fd) && fd > 2) throw errnoError("EBADF", "fd " + fd);\n                        if (closed && bopIdle.has(closed.node)) { bopIdle.set(closed.node, Date.now()); bopSchedule(); }','close tracking')
    text=once(text,'function truncateNode(node, length) {','function truncateNode(node, length) {\n                bopForget(node);','truncate tracking')
    fs.write_text(text)
    main=web/'main.js'; text=main.read_text()
    text=once(text,'mountZipIndex("content.zip", "/ikemen", { onProgress: dlProgress })','globalThis.mountBopAssets("/ikemen")','boot loader')
    text=once(text,'["data/", "font/", "external/", "video/"]','["data/", "font/", "external/"]','skip video boot prefetch')
    # Filter only explicit launcher selections; direct native access keeps the full roster.
    text=once(text,'globalThis.process.chdir("/ikemen");','''const selectedRoster = globalThis.BOPAssets.configureRoster(await globalThis.BOPAssets.manifest());
                if (selectedRoster !== null) globalThis.fs.writeFileSync("/ikemen/data/select.def", new TextEncoder().encode(selectedRoster));
                globalThis.process.chdir("/ikemen");''','launcher roster')
    text=once(text,'if (new URLSearchParams(location.search).get("eager") === "1") {','if (false) { /* Full archive intentionally not shipped in V0.9. */','remove full archive path')
    # Only the engine binary is intercepted, not arbitrary fetches or save data.
    if text.count('fetch("ikemen.wasm")') != 2: raise ValueError('Upstream changed: wasm fetch')
    text=text.replace('fetch("ikemen.wasm")','globalThis.BOPAssets.engine()')
    text=once(text,'overlay.classList.add("hidden");','overlay.classList.add("hidden");\n                globalThis.BOPAssets.ready(result.instance);','ready notification')
    main.write_text(text)
    html=web/'index.html'; text=html.read_text()
    text=once(text,'<script src="main.js"></script>','<script src="bop-assets.js"></script>\n<script src="main.js"></script>','script order')
    text=text.replace('<h1>IKEMEN GO</h1>','<h1>BATTLE OF POWER</h1>').replace('content="Ikemen GO"','content="Battle of Power"')
    html.write_text(text)


def catalogue(z, entries, stages):
    names={e['path'].casefold():e['path'] for e in entries}
    select=z.read(names['data/select.def']).decode('latin-1')
    if not select.isascii(): raise ValueError('Non-ASCII select.def needs explicit encoding support')
    groups=[]; section=''; seen=set()
    for line in select.splitlines():
        code=line.split(';',1)[0].strip()
        if code.startswith('['): section=code.lower(); continue
        if section!='[characters]' or not code or 'exclude=1' in code.replace(' ','').lower(): continue
        ref=code.split(',',1)[0].strip().replace('\\','/')
        if ref.lower()=='randomselect': continue
        ref=ref.removeprefix('chars/')
        key=ref.split('/')[0].lower()
        if key in seen: continue
        prefix='chars/'+key+'/'
        paths=[e['path'] for e in entries if e['path'].lower().startswith(prefix)]
        if not paths: continue
        name=key; expected=ref if '/' in ref else ref+'/'+ref+'.def'
        d=names.get(('chars/'+expected).lower())
        if d:
            for ln in z.read(d).decode('latin-1').splitlines():
                if re.match(r'^\s*displayname\s*=',ln,re.I): name=ln.split('=',1)[1].split(';',1)[0].strip().strip('"');break
        groups.append({'id':key,'kind':'fighter','name':name,'paths':paths});seen.add(key)
    groups.append({'id':'stages','kind':'stage','name':'Stages and music','paths':[e['path'] for e in entries if e['path'].lower().startswith(('stages/','sound/'))]})
    groups.append({'id':'core','kind':'core','name':'Engine support files','paths':[e['path'] for e in entries if not e['path'].lower().startswith(('chars/','stages/','sound/','video/'))]})
    groups.append({'id':'video','kind':'optional','name':'Video resources','paths':[e['path'] for e in entries if e['path'].lower().startswith('video/')]})
    # Hidden training dummy can be loaded by Training mode.
    groups.append({'id':'support','kind':'core','name':'Training resources','paths':[e['path'] for e in entries if e['path'].lower().startswith('chars/training/')]})
    if not groups or not seen: raise ValueError('No selectable characters found')
    return groups,select


def package(web):
    blobs=web/'asset-blobs'; blobs.mkdir(exist_ok=True)
    entries=[]; dirs=[]; seen=set()
    with zipfile.ZipFile(web/'content.zip') as z, (web/'content.zip').open('rb') as source:
        names={e.filename.casefold():e.filename for e in z.infolist() if not e.is_dir()}
        stages=stage_check(z,names)
        for e in z.infolist():
            path=e.filename; p=PurePosixPath(path)
            if p.is_absolute() or '..' in p.parts or '\\' in path: raise ValueError('Unsafe ZIP path: '+path)
            if e.is_dir():
                dirs.append(path.rstrip('/')); continue
            if path.casefold() in seen: raise ValueError('Duplicate asset path: '+path)
            seen.add(path.casefold())
            if e.compress_type not in (0,8) or e.flag_bits&1: raise ValueError('Unsupported ZIP entry: '+path)
            source.seek(e.header_offset); header=source.read(30)
            if header[:4]!=b'PK\x03\x04': raise ValueError('Bad local header')
            name_len,extra_len=struct.unpack_from('<HH',header,26)
            source.seek(name_len+extra_len,1)
            raw=source.read(e.compress_size)
            if len(raw)!=e.compress_size: raise ValueError('Truncated ZIP entry')
            sha=hashlib.sha256(raw).hexdigest(); target=blobs/(sha+'.bin')
            if not target.exists(): target.write_bytes(raw)
            entries.append({'path':path,'bytes':e.compress_size,'raw':e.file_size,'method':e.compress_type,'crc':e.CRC,'sha':sha})
        groups,select=catalogue(z,entries,stages)
    wasm=web/'ikemen.wasm'; raw=wasm.read_bytes(); gz=gzip.compress(raw,compresslevel=6,mtime=0)
    (web/'ikemen.wasm.gz').write_bytes(gz)
    engine={'sha':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'gzipSha':hashlib.sha256(gz).hexdigest(),'gzipBytes':len(gz)}
    manifest={'version':2,'entries':entries,'dirs':dirs,'total':sum(e['bytes'] for e in entries),'engine':engine,'stages':stages,'groups':groups,'select':select}
    (web/'bop-manifest.json').write_text(json.dumps(manifest,separators=(',',':')),encoding='utf-8')
    patch_shell(web)
    # Do not publish duplicate bulk data. Keep raw input in the upstream build checkout.
    (web/'content.zip').unlink(); wasm.unlink()
    print(f'Engine transfer: {engine["bytes"]} -> {engine["gzipBytes"]} bytes; {len(groups)} content groups')
    print(f'Published {len(entries)} indexed files, {len(list(blobs.iterdir()))} unique blobs, {len(stages)} checked stages')

def finalize(site):
    native=site/'native'
    # Precache only the launcher and browser shell, not the engine or character blobs.
    # Old workers retain their own matching manifest and scripts until all old tabs close.
    icons=[]
    for n,size in [('ikemen-192.png',192),('ikemen-512.png',512)]:
        if (native/'icons'/n).is_file(): icons.append({'src':'native/icons/'+n,'sizes':f'{size}x{size}','type':'image/png','purpose':'any'})
    (site/'manifest.webmanifest').write_text(json.dumps({'id':'./','name':'Battle of Power','short_name':'Battle of Power','start_url':'./','scope':'./','display':'standalone','theme_color':'#11151e','background_color':'#0b0e16','icons':icons},separators=(',',':')))
    files=['index.html','manifest.webmanifest','native/index.html','native/bop-manifest.json','native/bop-assets.js','native/bop-worker.js']
    for f in sorted(native.rglob('*')):
        if f.is_file() and 'asset-blobs' not in f.parts and f.stat().st_size <= 2*1024**2 and f.suffix.lower() in ('.js','.mjs','.css','.png','.svg','.json','.txt','.woff','.woff2'):
            rel=f.relative_to(site).as_posix()
            if rel not in files: files.append(rel)
    for p in files:
        if not (site/p).is_file(): raise ValueError('Missing shell file '+p)
    release=hashlib.sha256(b''.join(hashlib.sha256((site/p).read_bytes()).digest() for p in files)).hexdigest()[:24]
    sw='const RELEASE='+json.dumps(release)+';\nconst FILES='+json.dumps(files)+';\n'+'''const SCOPE=self.registration.scope;
const PREFIX='bop-shell:'+new URL(SCOPE).pathname+':';
const CACHE=PREFIX+RELEASE;
const URLS=new Map(FILES.map(p=>[new URL(p,SCOPE).href,p]));
self.addEventListener('install',event=>event.waitUntil((async()=>{const c=await caches.open(CACHE);await c.addAll(FILES.map(p=>new Request(new URL(p,SCOPE),{cache:'reload'})));})()));
self.addEventListener('activate',event=>event.waitUntil((async()=>{for(const k of await caches.keys())if(k.startsWith(PREFIX)&&k!==CACHE)await caches.delete(k);await self.clients.claim();})()));
self.addEventListener('fetch',event=>{const r=event.request;if(r.method!=='GET')return;const u=new URL(r.url);if(u.origin!==location.origin||!u.href.startsWith(SCOPE))return;u.search='';u.hash='';if(u.href===SCOPE)u.href=new URL('index.html',SCOPE).href;if(u.href===new URL('native/',SCOPE).href)u.href=new URL('native/index.html',SCOPE).href;if(!URLS.has(u.href))return;event.respondWith((async()=>{const c=await caches.open(CACHE);return (await c.match(u.href))||fetch(r);})());});
'''
    (site/'sw.js').write_text(sw)
    size=sum(f.stat().st_size for f in site.rglob('*') if f.is_file())
    print(f'Pages release {release}: {len(files)} shell files, {size/1048576:.1f} MiB total')
    if size>950*1024**2: raise ValueError('Site approaching GitHub Pages size limit. Move character blobs to an external asset host before adding more fighters.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('action',choices=['prepare','package','finalize']); parser.add_argument('path',type=Path); args=parser.parse_args()
    {'prepare':prepare,'package':package,'finalize':finalize}[args.action](args.path)
