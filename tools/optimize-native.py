#!/usr/bin/env python3
"""Battle of Power browser performance patch. Run on CI, never on the uploads."""
import shutil, argparse, gzip, hashlib, io, json, re, struct, wave, zipfile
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
                                        catch (err) { await globalThis.BOPAssets.evict(l.asset); data = await globalThis.BOPAssets.decode(l.asset, await globalThis.BOPAssets.read(l.asset, path)); }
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
        const bopBudget = 160 * 1024 * 1024;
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
                bopTimer = setTimeout(() => bopTrim(), 8000);
        }
        globalThis.__bopTrimVfs = bopTrim;
        globalThis.__bopVfsStats = () => ({bytes:[...bopIdle.keys()].reduce((n,x)=>n+(x.buf?.byteLength||0),0),budget:bopBudget,files:bopIdle.size});''','idle buffer manager')
    text=once(text,'node.buf = data;\n                                node.size = data.length;', 'node.buf = data;\n                                node.size = data.length;\n                                bopRemember(node, l, path);','remember backing')
    text=once(text,'const fd = nextFd++;\n                                fds.set(fd, {\n                                        node,','if (accmode !== constants.O_RDONLY || (flags & constants.O_TRUNC)) bopForget(node);\n                                else if (bopIdle.has(node)) bopIdle.set(node, Date.now());\n                                const fd = nextFd++;\n                                fds.set(fd, {\n                                        node,','open tracking')
    text=once(text,'if (!fds.delete(fd) && fd > 2) throw errnoError("EBADF", "fd " + fd);','const closed = fds.get(fd);\n                        if (!fds.delete(fd) && fd > 2) throw errnoError("EBADF", "fd " + fd);\n                        if (closed && bopIdle.has(closed.node)) { bopIdle.set(closed.node, Date.now()); bopSchedule(); }','close tracking')
    text=once(text,'function truncateNode(node, length) {','function truncateNode(node, length) {\n                bopForget(node);','truncate tracking')
    text=text.replace('else if (node.lazy && lows.some((p) => (rel + name).toLowerCase().startsWith(p))) {',
        'else if (node.lazy && lows.some((p) => (rel + name).toLowerCase().startsWith(p)) && !/^data\\/(mugen1|mugen|ikemen2|ikemen3)\\//i.test(rel + name) && (node.lazy.compSize <= 1024 * 1024 || /^data\\/ikemen1\\/system\\.sff$/i.test(rel + name))) {')
    fs.write_text(text)
    main=web/'main.js'; text=main.read_text()
    text=once(text,'mountZipIndex("content.zip", "/ikemen", { onProgress: dlProgress })','globalThis.mountBopAssets("/ikemen")','boot loader')
    text=once(text,'["data/", "font/", "external/", "video/"]','["data/", "font/", "external/"]','skip video boot prefetch')
    # Filter only explicit launcher selections; direct native access keeps the full roster.
    text=once(text,'globalThis.process.chdir("/ikemen");','''// Normal native roster retained.
                // All fighters are always available. No user-managed session roster.
                globalThis.process.chdir("/ikemen");''','launcher roster')
    text=once(text,'if (new URLSearchParams(location.search).get("eager") === "1") {','if (false) { /* Full archive intentionally not shipped in V1.0. */','remove full archive path')
    text=once(text,'const dlProgress = (loaded, total) => {','globalThis.BOPAssets.warmEngine();\n        const dlProgress = (loaded, total) => {','parallel engine boot')
    text=once(text,'setStatus("Downloading core data…");','setStatus("Preparing game menu…");','boot text')
    text=text.replace('"Downloading core data… "','"Preparing game menu… "')
    begin=text.index('let result;');finish=text.index('overlay.classList.add("hidden");',begin)
    if 'WebAssembly.instantiateStreaming(fetch("ikemen.wasm")' not in text[begin:finish]:raise ValueError('Upstream changed: wasm instantiation')
    text=text[:begin]+'const result = await globalThis.BOPAssets.instantiate(go.importObject);\n        '+text[finish:]
    text=once(text,'overlay.classList.add("hidden");','overlay.classList.add("hidden");\n                globalThis.BOPAssets.ready(result.instance);','ready notification')
    text=text.replace(" · F8 = load game", "")
    main.write_text(text)
    html=web/'index.html'; text=html.read_text()
    text=once(text,'<script src="main.js"></script>','<script src="bop-assets.js"></script>\n<script src="main.js"></script>','script order')
    text=text.replace('<h1>IKEMEN GO</h1>','<h1>BATTLE OF POWER</h1>').replace('content="Ikemen GO"','content="Battle of Power"')
    text=text.replace('</head>','<link rel="manifest" href="../manifest.webmanifest"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Battle of Power"></head>',1)
    # Remove duplicate upstream manifest links, keeping our root scope.
    text=re.sub(r'<link(?=[^>]*rel=["\']manifest["\'])(?![^>]*href=["\']\.\./manifest\.webmanifest["\'])[^>]*>','',text,flags=re.I)
    # The upstream ZIP importer is optional (main.js checks whether it exists).
    # Do not patch its internal IIFE: upstream can contain multiple matching
    # expressions. Remove its script include instead. Leave loader.js intact.
    text, removed = re.subn(
        r"<script\b(?=[^>]*\bsrc\s*=\s*[\"'](?:\./)?loader\.js(?:\?[^\"']*)?[\"'])[^>]*>\s*</script\s*>",
        '', text, flags=re.I)
    print(f'Optional upstream ZIP importer disabled ({removed} script includes removed)')
    text=text.replace('</head>','<style>#credit{display:none}html.bop-dev #credit{display:block}</style><script>if(new URLSearchParams(location.search).get("dev")==="1")document.documentElement.classList.add("bop-dev")</script></head>',1)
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
    # Bundle many small core assets in a single hashed transfer, leaving individual blobs as a safe fallback.
    small=[e for e in entries if e['path'].lower().startswith(('data/','font/','external/')) and 0<e['bytes']<=65536]
    pack=bytearray(); packed=[]; packed_hashes=set()
    for e in sorted(small,key=lambda e:e['sha']):
        if e['sha'] in packed_hashes:continue
        packed_hashes.add(e['sha'])
        packed.append({'sha':e['sha'],'offset':len(pack),'bytes':e['bytes']});pack.extend((blobs/(e['sha']+'.bin')).read_bytes())
    corepack=None
    if pack and len(pack)<=8*1024**2:
        sha=hashlib.sha256(pack).hexdigest();(blobs/(sha+'.bin')).write_bytes(pack);corepack={'sha':sha,'bytes':len(pack),'members':packed}
    wasm=web/'ikemen.wasm'; raw=wasm.read_bytes(); gz=gzip.compress(raw,compresslevel=6,mtime=0)
    (web/'ikemen.wasm.gz').write_bytes(gz)
    engine={'sha':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'gzipSha':hashlib.sha256(gz).hexdigest(),'gzipBytes':len(gz)}
    manifest={'version':2,'entries':entries,'dirs':dirs,'total':sum(e['bytes'] for e in entries),'engine':engine,'stages':stages,'groups':groups,'select':select,'corepack':corepack}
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
    (site/'manifest.webmanifest').write_text(json.dumps({'id':'./','name':'Battle of Power','short_name':'Battle of Power','start_url':'./native/','scope':'./','display':'standalone','theme_color':'#11151e','background_color':'#0b0e16','icons':icons},separators=(',',':')))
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


# V1.0 build-time asset transforms. The source archives are never modified.
import subprocess, concurrent.futures, os, math, zlib

def menu_pack(data):
    """Exact sparse byte ranges for SFF preload. Missing bytes fall back to the original archive."""
    if data[:12]!=b'ElecbyteSpr\0' or len(data)<64: raise ValueError('SFF signature')
    spans=[]; sprites=[]
    def add(a,b):
        if not 0<=a<=b<=len(data): raise ValueError(f'SFF range {a}:{b}')
        if a<b: spans.append((a,b))
    def u32(p):return struct.unpack_from('<I',data,p)[0]
    add(0,min(512,len(data)))
    version=data[15]
    if version==1:
        count,offset=struct.unpack_from('<II',data,20)
        if not 0<count<=100000:raise ValueError('SFF count')
        for i in range(count):
            nxt,size,x,y,g,n,link=struct.unpack_from('<IIhhHHH',data,offset)
            end=nxt if nxt else len(data)
            if end<offset+32 or end>len(data):raise ValueError('SFF chain')
            add(offset,min(offset+33,end))
            # Preserve palettes exactly, including unusual shared-palette references.
            if end>=768:add(max(0,end-769),end)
            sprites.append((g,n,link,offset+32,end,size))
            if i+1<count and not nxt:raise ValueError('early end')
            offset=nxt
    elif version==2:
        so,count,po,pc,lo,ll,to,tl=struct.unpack_from('<8I',data,36)
        if not 0<count<=100000 or pc>100000:raise ValueError('SFF directory count')
        add(so,so+28*count);add(po,po+16*pc)
        for i in range(pc):
            off,size=struct.unpack_from('<II',data,po+i*16+8)
            if size:add(lo+off,lo+off+size)
        for i in range(count):
            g,n,w,h,x,y,link,fmt,depth,off,size,pal,flags=struct.unpack_from('<6H HBBIIHH',data,so+i*28)
            start=(to if flags&1 else lo)+off
            sprites.append((g,n,link,start,start+size,size))
    else:raise ValueError('SFF version')
    wanted={i for i,(g,n,*_) in enumerate(sprites) if g==9000 or (g==0 and n==0)}
    wanted.add(0)
    # Preserve linked source images as well.
    for i in list(wanted):
        visited=set()
        while not sprites[i][5] and i not in visited:
            visited.add(i);j=sprites[i][2]
            if j>=i or j>=len(sprites):break
            wanted.add(j);i=j
    for i in wanted:
        _,_,_,a,b,size=sprites[i]
        if size:add(a,b)
    merged=[]
    for a,b in sorted(spans):
        if merged and a<=merged[-1][1]:merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else:merged.append((a,b))
    # Format: magic, original length, range count, directory (offset,length), payloads.
    out=bytearray(b'BOPMENU1'+struct.pack('<II',len(data),len(merged)))
    for a,b in merged:out.extend(struct.pack('<II',a,b-a))
    for a,b in merged:out.extend(data[a:b])
    return bytes(out)

GO_MENU = r'''package main

import (
    "encoding/binary"
    "fmt"
    "io"
    "sort"
    "strings"
)

type bopSpan struct { start, end int64; data []byte }
type bopMenuReader struct { name string; size, pos int64; spans []bopSpan; full io.ReadSeekCloser }

// Only preload reads use the sparse archive. Full combat SFF loading is untouched.
func bopOpenMenu(name string) (io.ReadSeekCloser, error) {
    if !strings.HasSuffix(strings.ToLower(name), ".sff") { return OpenFile(name) }
    file, err := OpenFile(name + ".bopmenu")
    if err != nil { return OpenFile(name) }
    raw, err := io.ReadAll(file); file.Close()
    if err != nil || len(raw)<16 || string(raw[:8])!="BOPMENU1" { return OpenFile(name) }
    size:=int64(binary.LittleEndian.Uint32(raw[8:12])); count:=int(binary.LittleEndian.Uint32(raw[12:16]))
    if count<=0 || count>(len(raw)-16)/8 { return OpenFile(name) }
    r:= &bopMenuReader{name:name,size:size}; pos:=16+count*8; var last int64
    for i:=0;i<count;i++ { h:=16+i*8; a:=int64(binary.LittleEndian.Uint32(raw[h:h+4])); n:=int64(binary.LittleEndian.Uint32(raw[h+4:h+8])); b:=a+n
        if a<last || b>size || n<=0 || n>int64(len(raw)-pos) { return OpenFile(name) }
        r.spans=append(r.spans,bopSpan{a,b,raw[pos:pos+int(n)]}); pos+=int(n);last=b
    }
    if pos!=len(raw) { return OpenFile(name) }; return r,nil
}
func (r *bopMenuReader) Seek(off int64, whence int)(int64,error){
    switch whence { case io.SeekStart: case io.SeekCurrent: off+=r.pos; case io.SeekEnd: off+=r.size; default:return r.pos,fmt.Errorf("invalid seek") }
    if off<0{return r.pos,fmt.Errorf("negative seek")};r.pos=off;return off,nil
}
func (r *bopMenuReader) Read(p []byte)(int,error){
    if len(p)==0{return 0,nil};if r.pos>=r.size{return 0,io.EOF};if int64(len(p))>r.size-r.pos{p=p[:int(r.size-r.pos)]}
    if r.full==nil { i:=sort.Search(len(r.spans),func(i int)bool{return r.spans[i].end>r.pos}); if i<len(r.spans){s:=r.spans[i];if r.pos>=s.start && r.pos+int64(len(p))<=s.end { n:=copy(p,s.data[int(r.pos-s.start):]);r.pos+=int64(n);return n,nil }}
        // Unexpected portrait or animated select sprite: use the exact source file.
        f,err:=OpenFile(r.name);if err!=nil{return 0,err};r.full=f;r.spans=nil
    }
    if _,err:=r.full.Seek(r.pos,io.SeekStart);err!=nil{return 0,err};n,err:=r.full.Read(p);r.pos+=int64(n);return n,err
}
func (r *bopMenuReader) Close()error{r.spans=nil;if r.full!=nil{return r.full.Close()};return nil}
'''

def patch_engine(upstream):
    src=upstream/'engine/src';image=src/'image.go';s=image.read_text();start=s.index('func preloadSff(');end=s.index('func (s *Sff) loadPalettes',start)
    part=s[start:end];part=once(part,'f, err := OpenFile(filename)','f, err := bopOpenMenu(filename)','SFF preload reader');image.write_text(s[:start]+part+s[end:]);(src/'bop_menu.go').write_text(GO_MENU)
    # Native Go Vorbis decoder, not browser-specific WebAudio codec support.
    sound=src/'sound.go';s=sound.read_text();s=once(s,'func readSound(f io.ReadSeekCloser, size uint32) (*Sound, error) {','''type bopSoundReader struct { *bytes.Reader }
func (r bopSoundReader) Close() error { return nil }
func bopDecodeSound(data []byte) (beep.StreamSeeker, beep.Format, error) {
    if len(data) >= 4 && string(data[:4]) == "OggS" {
        return vorbis.Decode(bopSoundReader{bytes.NewReader(data)})
    }
    return wav.Decode(bytes.NewReader(data))
}
func readSound(f io.ReadSeekCloser, size uint32) (*Sound, error) {''','sound codec dispatch')
    s=once(s,'s, wavfmt, err := wav.Decode(bytes.NewReader(wavData))','s, wavfmt, err := bopDecodeSound(wavData)','sound decode');s=once(s,'streamer, _, _ := wav.Decode(bytes.NewReader(s.wavData))','streamer, _, _ := bopDecodeSound(s.wavData)','sound playback')
    # CI validates encoded assets completely. Avoid decoding long compressed clips to EOF again on every match load.
    s=once(s,'// Check if the file can be fully played','''if len(wavData) >= 4 && string(wavData[:4]) == "OggS" {
        length := s.Len()
        if c, ok := s.(io.Closer); ok { c.Close() }
        return &Sound{wavData, wavfmt, length}, nil
    }
    // Check if the file can be fully played''','avoid redundant Vorbis decode')
    sound.write_text(s)
    script=src/'script.go';s=script.read_text();s=once(s,'if sys.sel.AddSelectedChar(tn-1, cn, pl) {','if sys.sel.AddSelectedChar(tn-1, cn, pl) {\n            bopPrefetchSelected(sys.sel.GetChar(cn).def)','confirmed fighter hook');script.write_text(s)
    (src/'bop_prefetch_js.go').write_text('''//go:build js && wasm

package main
import "syscall/js"
func bopPrefetchSelected(name string) { defer func(){ _=recover() }(); a:=js.Global().Get("BOPAssets"); if a.Truthy() && a.Get("selected").Type()==js.TypeFunction { a.Call("selected", name) } }
''')
    (src/'bop_prefetch_native.go').write_text('''//go:build !js || !wasm

package main
func bopPrefetchSelected(name string) {}
''')


def ogg_duration(data, rate):
    off=0; last=0; eos=False
    while off<len(data):
        if data[off:off+4]!=b'OggS' or off+27>len(data): raise ValueError('bad Ogg page')
        count=data[off+26];end=off+27+count
        if end>len(data):raise ValueError('bad Ogg lacing')
        granule=struct.unpack_from('<Q',data,off+6)[0]
        if granule!=0xffffffffffffffff:last=granule
        eos=bool(data[off+5]&4)
        off=end+sum(data[end-count:end])
    if off!=len(data) or not eos:raise ValueError('truncated Ogg')
    return last/rate

def encode_clip(clip):
    try:
        with wave.open(io.BytesIO(clip),'rb') as w:
            dur=w.getnframes()/w.getframerate();rate=w.getframerate();channels=w.getnchannels()
            if dur<.28 or len(clip)<16000 or channels not in (1,2):return optimize_wave(clip)
        # Long effects and voices dominate transfer. Keep short latency-sensitive hits PCM.
        target=min(rate,24000)
        # Vorbis supports the original rate for standard WAVs; preserve mono or stereo.
        cmd=['ffmpeg','-nostdin','-v','error','-threads','1','-f','wav','-i','pipe:0','-map_metadata','-1','-ac',str(channels),'-ar',str(target),'-c:a','libvorbis','-q:a','3','-f','ogg','pipe:1']
        result=subprocess.run(cmd,input=clip,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=40,check=True).stdout
        if len(result)<128 or len(result)>=len(clip)*.85:return optimize_wave(clip)
        if abs(ogg_duration(result,target)-dur)>.02:return optimize_wave(clip)
        # Decode every new clip completely with ffmpeg; failure falls back to PCM.
        subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-threads','1','-f','ogg','-i','pipe:0','-f','null','-'],input=result,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=40,check=True)
        return result
    except (ValueError,EOFError,wave.Error,subprocess.SubprocessError,OSError):
        try:return optimize_wave(clip)
        except Exception:return clip


def modern_snd(path):
    original=path.read_bytes();entries=list(snd_entries(original));unique={hashlib.sha256(c).digest():c for _,_,c in entries}
    # Stable Ogg stream serials: ffmpeg chooses random serials. Rebuild checksums after normalising serial.
    # This is important for content hashes across deploys.
    def stable_ogg(b, key):
        if not b.startswith(b'OggS'):return b
        a=bytearray(b);off=0;serial=key[:4]
        while off<len(a):
            end=off+27+a[off+26];end+=sum(a[off+27:end]);a[off+14:off+18]=serial;a[off+22:off+26]=b'\0'*4
            crc=0
            for byte in memoryview(a)[off:end]:crc=((crc<<8)&0xffffffff)^OGG_CRC[((crc>>24)^byte)&255]
            struct.pack_into('<I',a,off+22,crc);off=end
        return bytes(a)
    def task(item):
        k,c=item;return k,stable_ogg(encode_clip(c),k)
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6,os.cpu_count() or 2)) as pool:converted=dict(pool.map(task,unique.items()))
    first=struct.unpack_from('<I',original,20)[0];out=bytearray(original[:first]);ogg=0
    for g,n,c in entries:
        b=converted[hashlib.sha256(c).digest()];ogg+=b.startswith(b'OggS');nxt=len(out)+16+len(b);out.extend(struct.pack('<IIii',nxt,len(b),g,n));out.extend(b)
    rebuilt=list(snd_entries(out));assert [(g,n) for g,n,_ in entries]==[(g,n) for g,n,_ in rebuilt]
    if len(out)<len(original):path.write_bytes(out)
    return {'file':path.name,'before':len(original),'after':min(len(original),len(out)),'clips':len(entries),'unique':len(unique),'ogg':ogg if len(out)<len(original) else 0}

def make_ogg_table():
    table=[]
    for i in range(256):
        c=i<<24
        for _ in range(8):c=((c<<1)&0xffffffff)^(0x04c11db7 if c&0x80000000 else 0)
        table.append(c)
    return table
OGG_CRC=make_ogg_table()

def simplify_title_menu(path):
    data=path.read_bytes()
    header=re.search(rb'(?im)^\[Title Info\][^\r\n]*',data)
    if not header: raise ValueError('Missing Title Info: '+str(path))
    following=re.search(rb'(?m)^\[',data[header.end():])
    end=header.end()+following.start() if following else len(data)
    section=data[header.end():end]
    keys=re.compile(rb'(?im)^[ \t]*menu\.itemname\.([a-z0-9_.]+)[ \t]*=[^\r\n]*')
    found=list(keys.finditer(section))
    if not found: raise ValueError('Missing title menu items: '+str(path))
    # Direct game modes; no extra menu or fake tournament button. Explicitly
    # blank defaults so the engine cannot fall back to its stock menu.
    enabled={'freebattle':'FIGHT','training':'TRAINING','watch':'WATCH CPU','options':'SETTINGS'}
    disabled={m.group(1).decode('ascii').lower() for m in found} | set('arcade versus teamarcade teamversus teamcoop survival survivalcoop training watch options exit versuscoop freebattle storymode serverhost serverjoin timeattack bonusgames randomtest replay'.split())
    disabled-=set(enabled)
    newline=b'\r\n' if b'\r\n' in section else b'\n'
    lines=[b'menu.itemname.'+k.encode()+b' = '+v.encode() for k,v in enabled.items()]
    lines += [b'menu.itemname.'+k.encode()+b' =' for k in sorted(disabled)]
    # Replace existing menu rows, preserving background, fonts, controls and submenus elsewhere.
    start=found[0].start()
    section=section[:start]+newline.join(lines)+newline+keys.sub(b'',section[start:])
    path.write_bytes(data[:header.end()]+section+data[end:])
    print('Simplified title menu:',path,', '.join(enabled.values()))

def prepare_v10(upstream):
    if not shutil.which('ffmpeg'):raise ValueError('ffmpeg is required for V1.0')
    patch_engine(upstream);report=[];menus=[]
    for p in sorted((upstream/'content/chars').rglob('*')):
        if not p.is_file():continue
        if p.suffix.lower()=='.snd':report.append(modern_snd(p));print('Audio:',report[-1],flush=True)
        elif p.suffix.lower()=='.sff':
            try:
                original=p.read_bytes();pack=menu_pack(original)
                if len(pack)<len(original)*.8:
                    p.with_name(p.name+'.bopmenu').write_bytes(pack)
                    menus.append({'file':str(p.relative_to(upstream)),'full':len(original),'menu':len(pack),'menuDeflate':len(zlib.compress(pack,6))});print('Menu:',menus[-1],flush=True)
            except (ValueError,struct.error) as e:print('Menu fallback',p,e)
    (upstream/'bop-audio-report.json').write_text(json.dumps({'audio':report,'menus':menus},indent=2))
    motif=upstream/'content/data/ikemen1/system.def'
    if motif.is_file():motif.write_bytes(re.sub(rb'(?im)^([ \t]*logo\.storyboard[ \t]*=)[^\r\n]*',rb'\1 ',motif.read_bytes()))
    else: raise ValueError('Expected native motif missing: '+str(motif))
    simplify_title_menu(motif)

def verify_site(site):
    web=site/'native'; m=json.loads((web/'bop-manifest.json').read_text()); blobs=web/'asset-blobs'; checked=set()
    for e in m['entries']:
        if e['sha'] in checked:continue
        raw=(blobs/(e['sha']+'.bin')).read_bytes()
        assert len(raw)==e['bytes'] and hashlib.sha256(raw).hexdigest()==e['sha'], e['path']
        decoded=zlib.decompress(raw,-15) if e['method']==8 else raw
        assert len(decoded)==e['raw'] and zlib.crc32(decoded)&0xffffffff==e['crc'], e['path']
        checked.add(e['sha'])
    pack=m.get('corepack')
    if pack:
        raw=(blobs/(pack['sha']+'.bin')).read_bytes();assert len(raw)==pack['bytes'] and hashlib.sha256(raw).hexdigest()==pack['sha']
        for e in pack['members']:
            assert hashlib.sha256(raw[e['offset']:e['offset']+e['bytes']]).hexdigest()==e['sha']
    gz=(web/'ikemen.wasm.gz').read_bytes();assert hashlib.sha256(gz).hexdigest()==m['engine']['gzipSha']
    wasm=gzip.decompress(gz);assert wasm[:4]==b'\0asm' and hashlib.sha256(wasm).hexdigest()==m['engine']['sha']
    for required in ('index.html','sw.js','manifest.webmanifest','native/index.html','native/bop-assets.js','native/bop-worker.js'):
        assert (site/required).is_file(),required
    assert not (web/'content.zip').exists() and not (web/'ikemen.wasm').exists()
    print('Validated',len(checked),'content hashes, ZIP checksums, core bundle and WASM')

def browser_smoke(site):
    # Real browser asset path; no game rendering or fake gameplay assertions.
    from playwright.sync_api import sync_playwright
    import http.server, threading, functools
    web=site/'native'; fixture=web/'bop-ci-smoke.html'
    fixture.write_text('<!doctype html><html data-bop-launcher><head><meta charset="utf-8"></head><body><script src="bop-assets.js"></script></body></html>')
    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self,*args): pass
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(site)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            args={'headless':True,'args':['--no-sandbox']}
            if os.environ.get('BOP_CHROMIUM'): args['executable_path']=os.environ['BOP_CHROMIUM']
            b=p.chromium.launch(**args); context=b.new_context(); page=context.new_page()
            page.set_default_timeout(180000)
            url=f'http://127.0.0.1:{server.server_port}/native/bop-ci-smoke.html'
            js="""async()=>{const a=BOPAssets,m=await a.manifest();const entries=[m.entries.find(e=>e.path.endsWith('.bopmenu')),m.entries.find(e=>e.path.startsWith('chars/')&&e.path.endsWith('.snd')),m.entries.find(e=>e.path.startsWith('data/')&&e.bytes>0&&e.bytes<65536)].filter(Boolean);if(!entries.length)throw Error('No game assets');await a.warmEngine();for(const e of entries){const b=await a.decode(e,await a.read(e,e.path));if(b.length!==e.raw)throw Error(e.path);a.done(e.path);}return a.diagnostics().counters;}"""
            page.goto(url); first=page.evaluate(js); page.reload(); second=page.evaluate(js)
            assert first['network']>0 and second['network']==0,(first,second)
            print('Chromium cache smoke passed; first transfer',first['network'],'second transfer',second['network'],'decoded',second['decoded'])
            context.close(); b.close()
    finally:
        server.shutdown();server.server_close();fixture.unlink(missing_ok=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('action',choices=['prepare','package','finalize','verify','smoke']); parser.add_argument('path',type=Path); args=parser.parse_args()
    {'prepare':prepare_v10,'package':package,'finalize':finalize,'verify':verify_site,'smoke':browser_smoke}[args.action](args.path)
