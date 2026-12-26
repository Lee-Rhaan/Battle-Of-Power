#!/usr/bin/env python3
"""Battle of Power browser performance patch. Run on CI, never on the uploads."""
from functools import lru_cache
import shutil, argparse, gzip, hashlib, io, json, re, struct, wave, zipfile
from pathlib import Path, PurePosixPath

BOP_CONTENT_DATA = "content/data"
GAME_VERSION = "11.0.0"
SYSTEM_GO = 'system.go'
AI_SCRIPT_NAME = 'ia.cns'
SECTION_START = re.compile(r'(?m)^[ \t]*\[')
AI_LEVEL_TOKEN = re.compile(r'\bailevel\b', re.IGNORECASE)
GAME_TITLE = "Battle Rhythm"
SFF_PALETTE_ENTRY = struct.Struct('<4HII')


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
                                        data = await globalThis.BOPAssets.readDecoded(l.asset, path);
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
        const bopBudget = () => globalThis.BOPAssets.bufferBudget();
        let bopTimer;
        function bopRemember(node, backing, path) {
                if (!backing.asset || backing.size < 256 * 1024 ||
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
        function bopTrim(budget = bopBudget()) {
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
        globalThis.__bopVfsStats = () => ({bytes:[...bopIdle.keys()].reduce((n,x)=>n+(x.buf?.byteLength||0),0),budget:bopBudget(),files:bopIdle.size});''','idle buffer manager')
    text=once(text,'node.buf = data;\n                                node.size = data.length;', 'node.buf = data;\n                                node.size = data.length;\n                                bopRemember(node, l, path);','remember backing')
    text=once(text,'const fd = nextFd++;\n                                fds.set(fd, {\n                                        node,','if (accmode !== constants.O_RDONLY || (flags & constants.O_TRUNC)) bopForget(node);\n                                else if (bopIdle.has(node)) bopIdle.set(node, Date.now());\n                                const fd = nextFd++;\n                                fds.set(fd, {\n                                        node,','open tracking')
    text=once(text,'if (!fds.delete(fd) && fd > 2) throw errnoError("EBADF", "fd " + fd);','const closed = fds.get(fd);\n                        if (!fds.delete(fd) && fd > 2) throw errnoError("EBADF", "fd " + fd);\n                        if (closed && bopIdle.has(closed.node)) { bopIdle.set(closed.node, Date.now()); bopTrim(); bopSchedule(); }','close tracking')
    text=once(text,'function truncateNode(node, length) {','function truncateNode(node, length) {\n                bopForget(node);','truncate tracking')
    text=text.replace('else if (node.lazy && lows.some((p) => (rel + name).toLowerCase().startsWith(p))) {',
        'else if (node.lazy && lows.some((p) => (rel + name).toLowerCase().startsWith(p)) && !/^data\\/(mugen1|mugen|ikemen2|ikemen3)\\//i.test(rel + name) && (node.lazy.compSize <= 1024 * 1024 || /^data\\/ikemen1\\/system\\.sff$/i.test(rel + name))) {')
    # A selection hint warms exactly one requested archive, not an entire directory.
    text=once(text,'globalThis.mountZipIndex = mountZipIndex;', r'''globalThis.__bopHydrateAsset = async function(path, limit) {
                const full = absPath('/ikemen/' + path);
                if (!/^\/ikemen\/(chars|stages)\/.*\.(sff|snd)$/i.test(full)) return false;
                let node; try { node = getNode(full).node; } catch (_) { return false; }
                if (!node || node.type !== 'file' || node.bopDirty) return false;
                if (!node.lazy) return true;
                const kept = globalThis.__bopVfsStats().bytes;
                if (node.lazy.size > limit || kept + node.lazy.size > limit) return false;
                await hydrate(node, full);
                return true;
        };
        globalThis.mountZipIndex = mountZipIndex;''','selected asset hydration')
    # Extend the existing reclaimable-buffer bookkeeping to stages as well.
    text=text.replace('/^\\/ikemen\\/chars\\/.*\\.(sff|snd)$/i', '/^\\/ikemen\\/(chars|stages)\\/.*(?:\\.(sff|snd|bopmenu)|\\.bopblock\\/[0-9]{6})$/i')
    fs.write_text(text)
    main=web/'main.js'; text=main.read_text()
    text=once(text,'mountZipIndex("content.zip", "/ikemen", { onProgress: dlProgress })','globalThis.mountBopAssets("/ikemen")','boot loader')
    text=once(text,'["data/", "font/", "external/", "video/"]','["data/", "font/", "external/"]','skip video boot prefetch')
    # Filter only explicit launcher selections; direct native access keeps the full roster.
    text=once(text,'globalThis.process.chdir("/ikemen");','''// Normal native roster retained.
                // All fighters are always available. No user-managed session roster.
                globalThis.process.chdir("/ikemen");''','launcher roster')
    text=once(text,'if (new URLSearchParams(location.search).get("eager") === "1") {','if (false) { /* Full archive intentionally not shipped in V1.0. */','remove full archive path')
    text=once(text,'const dlProgress = (loaded, total) => {','globalThis.BOPAssets.warmEngine().catch(()=>{});\n        const dlProgress = (loaded, total) => {','parallel engine boot')
    text=once(text,'setStatus("Downloading core data…");','setStatus("Preparing game menu…");','boot text')
    text=text.replace('"Downloading core data… "','"Preparing game menu… "')
    # Keep both the offscreen render targets and the canvas at the chosen
    # 16:9 size. Canvas-only scaling leaves the native framebuffer at 720p.
    text=once(text,'go.argv = ["ikemen"];','''const display = globalThis.BOPAssets.display;
                go.argv = ["ikemen", "-width", String(display.width), "-height", String(display.height)];''','native render dimensions')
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
    # Battle of Power owns touch input through BOP422TouchMask. Upstream touch.js
    # independently creates #ikemen-touch and synthesizes keyboard events.
    # Do not load a second input system (CSS alone leaves its listeners alive).
    text=bopben_single_touch(text)
    # The modern UI owns fullscreen and the optional battle-only orientation lock.
    text=re.sub(r'<script\b[^>]*\bsrc=["\'](?:\./)?fullscreen\.js["\'][^>]*>\s*</script\s*>','',text,flags=re.I)
    text=text.replace('</head>','<style>#credit{display:none}html.bop-dev #credit{display:block}</style><script>if(new URLSearchParams(location.search).get("dev")==="1")document.documentElement.classList.add("bop-dev")</script></head>',1)
    html.write_text(text)


def catalogue(z, entries, stages):
    names={e['path'].casefold():e['path'] for e in entries}
    select=z.read(names['data/select.def']).decode('latin-1')
    if not select.isascii(): raise ValueError('Non-ASCII select.def needs explicit encoding support')
    groups=[]; section=''; seen=set()
    by_fighter={}
    for entry in entries:
        parts=entry['path'].lower().split('/',2)
        if len(parts)==3 and parts[0]=='chars':
            by_fighter.setdefault(parts[1],[]).append(entry['path'])
    for line in select.splitlines():
        code=line.split(';',1)[0].strip()
        if code.startswith('['): section=code.lower(); continue
        if section!='[characters]' or not code or 'exclude=1' in code.replace(' ','').lower(): continue
        ref=code.split(',',1)[0].strip().replace('\\','/')
        if ref.lower()=='randomselect': continue
        ref=ref.removeprefix('chars/')
        key=ref.split('/')[0].lower()
        if key in seen: continue
        paths=by_fighter.get(key,[])
        if not paths: continue
        name=key; primary=[]; animations=[]; expected=ref if '/' in ref else ref+'/'+ref+'.def'
        d=names.get(('chars/'+expected).lower())
        if d:
            char_section=''
            for ln in z.read(d).decode('latin-1').splitlines():
                ln=ln.split(';',1)[0].strip()
                if ln.startswith('['): char_section=ln.strip('[]').strip().lower();continue
                if '=' not in ln:continue
                field,value=(x.strip() for x in ln.split('=',1));field=field.lower();value=value.strip('"').replace('\\','/')
                if char_section=='info' and field=='displayname': name=value
                if char_section=='files' and field in ('sprite','sound','anim') and value:
                    import posixpath
                    for candidate in (posixpath.normpath(str(PurePosixPath(d).parent/value)),value):
                        actual=names.get(candidate.casefold())
                        if actual and actual in paths:
                            (animations if field=='anim' else primary).append(actual)
                            break
        groups.append({'id':key,'kind':'fighter','name':name,'paths':paths,'primary':list(dict.fromkeys(primary)),'animations':list(dict.fromkeys(animations))});seen.add(key)
    groups.append({'id':'stages','kind':'stage','name':'Stages and music','paths':[e['path'] for e in entries if e['path'].lower().startswith(('stages/','sound/'))]})
    groups.append({'id':'core','kind':'core','name':'Engine support files','paths':[e['path'] for e in entries if not e['path'].lower().startswith(('chars/','stages/','sound/','video/'))]})
    groups.append({'id':'video','kind':'optional','name':'Video resources','paths':[e['path'] for e in entries if e['path'].lower().startswith('video/')]})
    # Hidden training dummy can be loaded by Training mode.
    groups.append({'id':'support','kind':'core','name':'Training resources','paths':[e['path'] for e in entries if e['path'].lower().startswith('chars/training/')]})
    if not groups or not seen: raise ValueError('No selectable characters found')
    return groups,select


# V2.2: independently compressed, content-addressed raw ranges. Keep the legacy
# whole-archive hash/CRC so existing device caches remain valid.
BOP_BLOCK = 2 * 1024 * 1024
BOP_SPLIT_MIN = 4 * 1024 * 1024

def compress_blob_payload(raw):
    # One fast raw-deflate pass per physical block. Incompressible data
    # remains stored. The browser validates the usual ZIP CRC and SHA.
    if os.environ.get('BOP_FAST_DEFLATE')=='1':
        from deflate import deflate_compress
        payload=deflate_compress(raw,6)
    else:
        payload=zlib.compress(raw,6,wbits=-15)
    return (8,payload) if len(payload)<len(raw) else (0,raw)


from functools import lru_cache

@lru_cache(maxsize=1)
def range_cache_identity():
    import inspect
    codec=zlib.ZLIB_RUNTIME_VERSION
    if os.environ.get('BOP_FAST_DEFLATE')=='1':
        import deflate
        codec='libdeflate-'+deflate.__version__
    return hashlib.sha256((codec + '\n' + inspect.getsource(compress_blob_payload)).encode()).hexdigest()[:24]


def cache_payload(raw):
    # Optional build-only cache, never a browser/runtime dependency. Every hit
    # is checked against the actual uncompressed bytes, not just its filename.
    root = os.environ.get('BOP_RANGE_CACHE')
    if not root or len(raw) < 256 * 1024:
        return compress_blob_payload(raw)
    folder = Path(root) / range_cache_identity()
    file = folder / (hashlib.sha256(raw).hexdigest() + '.range')
    try:
        saved = file.read_bytes()
        method, payload = saved[0], saved[1:]
        if method not in (0, 8) or len(payload) > len(raw):
            raise ValueError('Invalid cached range')
        if method == 8:
            decoder = zlib.decompressobj(-15)
            decoded = decoder.decompress(payload, len(raw)+1)
            if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                raise ValueError('Invalid cached deflate stream')
        else:
            decoded = payload
        if decoded != raw:
            raise ValueError('Cached range content mismatch')
        try: os.utime(file, None)
        except OSError: pass
        return method, payload
    except (OSError, IndexError, ValueError, zlib.error):
        pass
    method, payload = compress_blob_payload(raw)
    # Atomic publish: different worker threads may discover the same range.
    import tempfile
    temp = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
            temp = Path(f.name); f.write(bytes([method])); f.write(payload)
        os.replace(temp, file)
    except OSError as e:
        print('Optional range cache write skipped:', e, flush=True)
    finally:
        if temp is not None: temp.unlink(missing_ok=True)
    return method, payload


def prune_range_cache():
    root = os.environ.get('BOP_RANGE_CACHE')
    if not root: return
    # Keep the auxiliary cache bounded so several native releases can coexist
    # in the repository's GitHub Actions cache quota.
    files = [(p, p.stat()) for p in Path(root).rglob('*.range') if p.is_file()]
    total = sum(st.st_size for _, st in files)
    limit = 1024 * 1024**2
    for p, st in sorted(files, key=lambda x: x[1].st_mtime):
        if total <= limit: break
        try: p.unlink(); total -= st.st_size
        except OSError: pass
    print(f'Build-only range cache: {total/1048576:.1f} MiB', flush=True)


def blob_entry(blobs, path, raw):
    method, payload = cache_payload(raw)
    sha = hashlib.sha256(payload).hexdigest()
    target = blobs / (sha + '.bin')
    # Parallel workers can share a content hash; writes contain identical bytes.
    if not target.exists():
        import tempfile
        with tempfile.NamedTemporaryFile(dir=blobs, delete=False) as f:
            tmp = Path(f.name); f.write(payload)
        try:
            tmp.chmod(0o644); os.replace(tmp, target)
        finally: tmp.unlink(missing_ok=True)
    return {'path':path,'bytes':len(payload),'raw':len(raw),'method':method,'crc':zlib.crc32(raw)&0xffffffff,'sha':sha}


def split_archive(blobs, entry, raw):
    path=entry['path']; blocks=[]
    def encode(offset):
        part=blob_entry(blobs, path+'.bopblock/'+f'{offset//BOP_BLOCK:06d}', raw[offset:offset+BOP_BLOCK])
        part['parent']=path;part['offset']=offset
        return part
    offsets=range(0,len(raw),BOP_BLOCK)
    # zlib releases the GIL; ordered results retain the exact native range layout.
    workers=min(4,os.cpu_count() or 1,len(offsets) or 1)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        parts=list(pool.map(encode,offsets))
    for part in parts:
        blocks.append({'path':part['path'],'offset':part['offset'],'raw':part['raw'],'sha':part['sha'],'bytes':part['bytes']})
    entry['ranges']=blocks
    entry['rangeBytes']=sum(x['bytes'] for x in blocks)
    entry['rawSha']=hashlib.sha256(raw).hexdigest()
    if path.lower().endswith('.sff'):
        parts.append(blob_entry(blobs,path+'.boprange',b'BOPRNG01'+struct.pack('<QI',len(raw),BOP_BLOCK)))
    return parts

def decoded_blob(blobs,e):
    payload=(blobs/(e['sha']+'.bin')).read_bytes()
    assert len(payload)==e['bytes'] and hashlib.sha256(payload).hexdigest()==e['sha'],e['path']
    raw=zlib.decompress(payload,-15) if e['method']==8 else payload
    assert len(raw)==e['raw'] and zlib.crc32(raw)&0xffffffff==e['crc'],e['path']
    return raw

def bop42_storage_report(web,manifest):
    blobs=web/'asset-blobs'
    paths={e['path']:e for e in manifest['entries']}
    physical={p.stem:p.stat().st_size for p in blobs.glob('*.bin')}
    referenced={e['sha'] for e in paths.values() if not e.get('ranges')}
    referenced.add(manifest['engine']['gzipSha'])
    if manifest.get('corepack'):referenced.add(manifest['corepack']['sha'])
    referenced.update(p['sha'] for p in manifest.get('scriptpacks',{}).values())
    missing=referenced-physical.keys()
    if missing:raise ValueError('Asset storage report found missing blobs: '+str(sorted(missing)[:4]))
    unused=set(physical)-referenced
    # Every runtime blob is addressed through the manifest. Do not remove unknown files.
    removed=sum(physical[k] for k in unused)
    for k in unused:
        (blobs/(k+'.bin')).unlink();physical.pop(k)
    fighters={}
    for g in manifest['groups']:
        if g['kind']!='fighter':continue
        hashes=set()
        for path in g['paths']:
            e=paths[path]
            hashes.update(r['sha'] for r in e['ranges']) if e.get('ranges') else hashes.add(e['sha'])
        pack=manifest.get('scriptpacks',{}).get(g['id'])
        if pack:hashes.add(pack['sha'])
        fighters[g['id']]=hashes
    from collections import Counter
    owners=Counter(h for hs in fighters.values() for h in hs)
    rows=[{'id':k,'uniqueBytes':sum(physical[h] for h in hs),'exclusiveBytes':sum(physical[h] for h in hs if owners[h]==1),'sharedBytes':sum(physical[h] for h in hs if owners[h]>1)} for k,hs in fighters.items()]
    rows.sort(key=lambda r:r['uniqueBytes'],reverse=True)
    by_type={}
    for e in paths.values():
        if e.get('ranges'):continue
        name=e.get('parent',e['path']);ext=PurePosixPath(name).suffix.lower() or '(none)'
        by_type.setdefault(ext,set()).add(e['sha'])
    result={'release':GAME_VERSION,'assetBlobBytes':sum(physical.values()),'unreferencedBlobBytesRemoved':removed,'fighters':rows,'assetTypes':{ext:sum(physical[h] for h in hs) for ext,hs in by_type.items()},'note':'Per-fighter totals overlap for shared content; asset type totals can overlap for identical hashes. No sprite or sound quality reduction.'}
    (web/'bop-storage-report.json').write_text(json.dumps(result,indent=2))
    print('V4.2 unique asset storage:',json.dumps(result),flush=True)
    return result

# Explicit reviewed exceptions for large, multi-form fighters; all others remain at 100 MiB.
# Crossover PR 26: Shibuya measured 238.3 MiB; Gojo's SFF alone is 128.5 MiB.
# Tanjiro's SFF is 97.3 MiB before sounds/scripts. Allow bounded headroom for
# these locked, cinematic packs without dropping sprites or sound effects.
BOP_FIGHTER_DOWNLOAD_LIMITS_MIB = {
    'naruto': 115, 'goku_dbs': 160, 'ichigo': 230,
    'sukuna_shibuya': 260, 'gojo': 220, 'tanjiro': 175,
    # Locked Legends packs: ~158 MiB and ~96 MiB source archives respectively.
    # Bounded headroom for repackaged range assets, not larger actual downloads.
    'gogeta': 200, 'vegito': 135,
}


def fighter_download_limit_mib(fighter_id, verified_sources=None):
    # The importer has already verified the complete archive digest, every
    # part and the 600 MiB expanded-source bound. A fixed compressed-download
    # cap should not reject a large verified fighter after successful tuning.
    # Preserve the older default/explicit allowances for unverified metadata.
    baseline = BOP_FIGHTER_DOWNLOAD_LIMITS_MIB.get(fighter_id, 100)
    row = (verified_sources or {}).get(fighter_id, {})
    if row.get('id') != fighter_id or row.get('universal') is not True:
        return baseline
    digest = row.get('archiveSHA256')
    size = row.get('installedBytes')
    if (not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest)
            or type(size) is not int or not 0 < size <= 601 * 1024**2):
        return baseline
    # Allow for independently compressed blocks, added state controllers and
    # lossless media conversion. This is an integrity bound derived from the
    # measured installed source, not a fixed limit on cinematic content.
    source_mib = (size + 1024**2 - 1) // 1024**2
    return max(baseline, source_mib + max(32, (source_mib + 3) // 4))


def split_candidate(path, size):
    return (size >= BOP_SPLIT_MIN and path.lower().startswith(('chars/', 'stages/'))
            and path.lower().endswith(('.sff', '.snd')))


def zip_index_path():
    root = os.environ.get('BOP_MEDIA_CACHE')
    return Path(root) / 'zip-index.json' if root else None


@lru_cache(maxsize=1)
def previous_zip_entries():
    # Only the legacy whole-file descriptor is reused. The actual published
    # blocks always come from the new ZIP and pass normal range validation.
    path = zip_index_path()
    if path:
        try:
            envelope = json.loads(path.read_text())
            data = envelope['entries']
            if hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest() != envelope['sha256']:
                return {}
            for e in data:
                if (not isinstance(e['path'], str) or e['method'] not in (0, 8)
                        or not all(type(e[k]) is int for k in ('raw', 'crc', 'bytes'))
                        or not 0 < e['bytes'] <= e['raw']
                        or not all(re.fullmatch('[0-9a-f]{64}', e[k]) for k in ('sha', 'rawSha'))):
                    return {}
            return {e['path']: e for e in data}
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return {}


def save_zip_entries(entries):
    path = zip_index_path()
    if path:
        data = [{k: e[k] for k in ('path', 'rawSha', 'raw', 'crc', 'sha', 'bytes', 'method')}
                for e in entries if e.get('ranges')]
        checksum = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({'entries': data, 'sha256': checksum}))
        except OSError as exc:
            print('Optional ZIP index write skipped:', exc)


def zip_options(upstream):
    # Large archives are virtual parents. Only their individual blocks ship.
    # Info-ZIP accepts a quoted colon-separated suffix list, including spaces.
    content = upstream / 'content'
    stored = []
    for folder in ('chars', 'stages'):
        for path in (content / folder).rglob('*'):
            if path.suffix.lower() not in ('.sff', '.snd') or not path.is_file():
                continue
            name = path.relative_to(content).as_posix()
            if split_candidate(name, path.stat().st_size) and re.fullmatch(r'[a-zA-Z0-9_./ ()=-]+', name):
                stored.append(name)
    return '-n ".Z:.zip:.zoo:.arc:.lzh:.arj:' + ':'.join(sorted(stored)) + '"' if stored else ''


def package_entry(z, source, e, blobs):
    path = e.filename
    source.seek(e.header_offset)
    header = source.read(30)
    if header[:4] != b'PK\x03\x04':
        raise ValueError('Bad local header')
    name_len, extra_len = struct.unpack_from('<HH', header, 26)
    source.seek(name_len + extra_len, 1)
    payload = source.read(e.compress_size)
    if len(payload) != e.compress_size:
        raise ValueError('Truncated ZIP entry')
    sha = hashlib.sha256(payload).hexdigest()
    entry = {'path': path, 'bytes': e.compress_size, 'raw': e.file_size,
             'method': e.compress_type, 'crc': e.CRC, 'sha': sha}
    if split_candidate(path, e.file_size):
        original = payload if e.compress_type == zipfile.ZIP_STORED else z.read(e)
        if len(original) != e.file_size or zlib.crc32(original) != e.CRC:
            raise ValueError('Invalid archive payload: ' + path)
        previous = previous_zip_entries().get(path)
        if (e.compress_type == zipfile.ZIP_STORED and previous
                and previous['rawSha'] == sha and previous['crc'] == e.CRC
                and previous['raw'] == len(original)):
            # Retain the original compressed hash for devices with legacy
            # whole-file caches. The temporary stored entry isn't published.
            entry.update({k: previous[k] for k in ('bytes', 'method', 'sha')})
        return entry, split_archive(blobs, entry, original)
    target = blobs / (sha + '.bin')
    if not target.exists():
        target.write_bytes(payload)
    return entry, []


def core_member(entry):
    # Roster enumeration opens every definition. Including these tiny files
    # in the menu avoids pulling one combat program per unselected fighter.
    path=entry['path'].lower()
    return 0<entry['bytes']<=65536 and (path.startswith(('data/','font/','external/'))
        or path.startswith('stages/') and path.endswith('.def')
        or path.startswith('chars/') and path.endswith(('.def','.act')))


def mobile_asset_report(groups,entries,scripts):
    rows=[]
    for group in groups:
        if group['kind']!='fighter':continue
        primary=[entries[path] for path in group['primary']]
        row={'id':group['id'],'scriptBytes':scripts.get(group['id'],{}).get('bytes',0),
             'animationBytes':sum(entries[path]['bytes'] for path in group.get('animations',[])),
             'spriteBytes':0,'audioBytes':0,'largestReadBytes':0}
        for asset in primary:
            sprite=asset['path'].lower().endswith('.sff')
            row['spriteBytes' if sprite else 'audioBytes']+=asset.get('rangeBytes',asset['bytes'])
            read=asset['raw']
            if sprite and read>16*1024**2 and asset.get('ranges'):
                read=max(part['raw'] for part in asset['ranges'])
            row['largestReadBytes']=max(row['largestReadBytes'],read)
        row['primaryTransferBytes']=sum(row[k] for k in ('scriptBytes','animationBytes','spriteBytes','audioBytes'))
        rows.append(row)
    return sorted(rows,key=lambda item:item['primaryTransferBytes'],reverse=True)


def package(web):
    ui=Path(__file__).resolve().parents[1]/'_fiiight'/'bop-ui'
    if ui.is_dir(): shutil.copytree(ui,web/'bop-ui',dirs_exist_ok=True)
    blobs=web/'asset-blobs'; blobs.mkdir(exist_ok=True)
    entries=[]; dirs=[]; seen=set(); range_report=[]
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
            entry, parts = package_entry(z, source, e, blobs)
            entries.append(entry)
            if parts:
                entries.extend(parts);dirs.append(path+'.bopblock')
                range_report.append({'file':path,'oldBytes':entry['bytes'],'newBytes':entry['rangeBytes'],'blocks':len(entry['ranges'])})
                print('Resumable archive:',range_report[-1],flush=True)
        groups,select=catalogue(z,entries,stages)
        import runpy
        scenery_paths=runpy.run_path(str(Path(__file__).with_name('arena_pack.py')))['scenery_paths']
        stage_deps={}
        for stage in stages:
            refs=[names[stage.casefold()]]
            section=''
            for line in z.read(names[stage.casefold()]).decode('latin-1').splitlines():
                line=line.split(';',1)[0].strip()
                if line.startswith('['): section=line.strip('[]').strip().lower(); continue
                if '=' not in line: continue
                key,value=(x.strip() for x in line.split('=',1))
                if section=='bgdef' and key.lower()=='spr':
                    ref=value.strip('"').replace('\\','/')
                    for candidate in (ref,str(PurePosixPath(stage).parent/ref)):
                        if candidate.casefold() in names:
                            refs.append(names[candidate.casefold()]);break
            refs.extend(names[path] for path in scenery_paths(stage))
            stage_deps[stage.casefold()]=list(dict.fromkeys(refs))
    # Catch malicious/accidental sidecar collisions and excessive future content before publishing.
    indexed={e['path'].casefold():e for e in entries}
    if len(indexed)!=len(entries):raise ValueError('Generated resource path conflicts with supplied archive')
    bypath22={e['path']:e for e in entries};fighter_budgets=[]
    roster_path=web/'roster-status.json'
    verified_sources={}
    if roster_path.is_file():
        verified_sources={row['id']:row for row in json.loads(roster_path.read_text()).get('expansion',[])}
    over_budget=[]
    for group in groups:
        if group['kind']!='fighter':continue
        assets={e['sha']:e for path in group['paths'] if (e:=bypath22[path]) and not e.get('ranges')}
        total=sum(e['bytes'] for e in assets.values())
        limit=fighter_download_limit_mib(group["id"], verified_sources)
        if total>limit*1024**2:
            over_budget.append(f"{group['id']}: {total/1048576:.1f} MiB > {limit} MiB source-derived budget")
        primary=sum(bypath22[p].get('rangeBytes',bypath22[p]['bytes']) for p in group['primary'])
        fighter_budgets.append({'id':group['id'],'installedBytes':total,'primaryBytes':primary,'limitMiB':limit,'overTarget':total>20*1024**2})
        if total>20*1024**2:print(f"Download budget warning: {group['id']} {total/1048576:.1f} MiB (target <=20 MiB)")
    if over_budget:
        raise ValueError('Fighter packaging budgets exceeded:\n'+'\n'.join(over_budget))
    # Bundle many small core assets in a single hashed transfer, leaving individual blobs as a safe fallback.
    small=[e for e in entries if core_member(e)]
    pack=bytearray(); packed=[]; packed_hashes=set()
    for e in sorted(small,key=lambda e:e['sha']):
        if e['sha'] in packed_hashes:continue
        packed_hashes.add(e['sha'])
        packed.append({'sha':e['sha'],'offset':len(pack),'bytes':e['bytes']});pack.extend((blobs/(e['sha']+'.bin')).read_bytes())
    corepack=None
    if pack and len(pack)<=8*1024**2:
        sha=hashlib.sha256(pack).hexdigest();(blobs/(sha+'.bin')).write_bytes(pack);corepack={'sha':sha,'bytes':len(pack),'members':packed}
    # Keep combat programs separate from menu metadata and animation reads.
    # No SFF, SND or video data. Existing individual blobs remain the recovery path.
    scriptpacks={}
    bypath={e['path']:e for e in entries}
    for group in groups:
        if group['kind']!='fighter':continue
        batch=[bypath[path] for path in group['paths'] if PurePosixPath(path).suffix.lower() in ('.cmd','.cns','.st','.zss','.txt','.ini') and 0<bypath[path]['bytes']<=512*1024]
        payload=bytearray(); members=[]; hashes=set()
        for e in sorted(batch,key=lambda e:e['sha']):
            if e['sha'] in hashes:continue
            hashes.add(e['sha']);members.append({'sha':e['sha'],'offset':len(payload),'bytes':e['bytes']});payload.extend((blobs/(e['sha']+'.bin')).read_bytes())
        if len(members)>=2 and len(payload)<=1024*1024:
            sha=hashlib.sha256(payload).hexdigest();(blobs/(sha+'.bin')).write_bytes(payload)
            scriptpacks[group['id']]={'sha':sha,'bytes':len(payload),'members':members}
            print('Fighter script bundle:',group['id'],len(members),'files',len(payload),'bytes')
    wasm=web/'ikemen.wasm'; raw=wasm.read_bytes(); gz=gzip.compress(raw,compresslevel=6,mtime=0)
    engine={'sha':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'gzipSha':hashlib.sha256(gz).hexdigest(),'gzipBytes':len(gz)}
    (blobs/(engine['gzipSha']+'.bin')).write_bytes(gz)
    (web/'ikemen.wasm.gz').unlink(missing_ok=True)
    manifest={'version':2,'release':GAME_VERSION,'entries':entries,'dirs':list(dict.fromkeys(dirs)),'total':sum(e['bytes'] for e in {x['sha']:x for x in entries if not x.get('ranges')}.values()),'engine':engine,'stages':stages,'groups':groups,'select':select,'corepack':corepack,'stageDeps':stage_deps,'scriptpacks':scriptpacks}
    report_path=web/'bop-audio-report.json'
    if report_path.is_file():
        ability_report=json.loads(report_path.read_text()).get('v28',{})
        # Publish only compact state classifications, not raw expressions, with the release.
        compact={key:{'personality':r.get('personality','Adaptive'),'counts':{kind:sum(x['kind']==kind for x in r.get('catalog',[])) for kind in BOP30_KINDS+('attack','unclassified')},'abilities':[{'state':x['state'],'kind':x['kind'],'candidate':x['candidate'],'enabled':x['state'] in r.get(x['kind'],[]),'requirements':x.get('requirements',[]),'nativeAI':x.get('nativeAI',False),'command':x.get('command',False),'costEvidence':x.get('costEvidence',0),'name':x.get('name',''),'family':x.get('family',x['state'])} for x in r.get('catalog',[])], 'skipped':r.get('skipped',[]),'routes':{k:r.get(k,[]) for k in BOP30_KINDS},'objectiveCosts':r.get('objectiveCosts',{}),'formGraph':r.get('formGraph',{}),'nativeGuards':r.get('nativeGuards',0),'comboRoutes':r.get('comboRoutes',[]),'auditedRoutes':r.get('auditedRoutes',[]),'avatarRoutes':r.get('avatarRoutes',[]),'auditRepairs':r.get('auditRepairs',[])} for key,r in ability_report.items()}
        (web/'bop-ability-catalog.json').write_text(json.dumps({'version':GAME_VERSION,'fighters':compact},separators=(',',':')),encoding='utf-8')
    bop42_storage_report(web,manifest)
    (web/'bop-manifest.json').write_text(json.dumps(manifest,separators=(',',':')),encoding='utf-8')
    mobile=mobile_asset_report(groups,bypath,scriptpacks)
    print('Largest primary fighter transfers:',json.dumps(mobile[:8]),flush=True)
    (web/'bop-network-report.json').write_text(json.dumps({'release':GAME_VERSION,'ranges':range_report,'fighterBudgets':fighter_budgets,'mobile':mobile},indent=2))
    patch_shell(web)
    prune_range_cache()
    save_zip_entries(entries)
    # Do not publish duplicate bulk data. Keep raw input in the upstream build checkout.
    (web/'content.zip').unlink(); wasm.unlink()
    print(f'Engine transfer: {engine["bytes"]} -> {engine["gzipBytes"]} bytes; {len(groups)} content groups')
    print(f'Published {len(entries)} indexed files, {len(list(blobs.iterdir()))} unique blobs, {len(stages)} checked stages')

VERSION_BOOT_JS = "(()=>{'use strict';\nconst installed=__BOP_BUILD__, scope=new URL('../',location.href), sw=navigator.serviceWorker;\nlet status='Checking version…',latest=null,busy=false,subs=new Set();\nconst delay=ms=>new Promise(r=>setTimeout(r,ms));\nconst label=b=>`V${b.version}${b.pullRequest?' · PR #'+b.pullRequest:''}${b.run?' · build #'+b.run+(b.attempt>1?'.'+b.attempt:''):''} · ${b.id.slice(0,8)}`;\nfunction snapshot(){return {installed,latest,status,busy,label:label(installed),latestLabel:latest?label(latest):'Not checked'};}\nfunction publish(text){status=text;for(const f of subs)try{f(snapshot());}catch{}}\nfunction bounded(p,ms,message){let t;return Promise.race([p,new Promise((_,reject)=>{t=setTimeout(()=>reject(Error(message)),ms);})]).finally(()=>clearTimeout(t));}\nasync function remote(){const u=new URL('build.json',scope);u.searchParams.set('bop-live','1');u.searchParams.set('t',String(Date.now()));const abort=new AbortController();const t=setTimeout(()=>abort.abort(),4500);try{const r=await fetch(u,{cache:'no-store',signal:abort.signal});if(!r.ok)throw Error('Build check HTTP '+r.status);const b=await r.json();if(!/^[a-f0-9]{24}$/.test(b.id)||typeof b.version!=='string')throw Error('Invalid build information');return b;}finally{clearTimeout(t);}}\nfunction ask(worker,data,ms=1400){if(!worker)return Promise.resolve(null);return new Promise(resolve=>{const ch=new MessageChannel();let timer;const finish=v=>{clearTimeout(timer);ch.port1.close();resolve(v);};ch.port1.onmessage=e=>finish(e.data);timer=setTimeout(()=>finish(null),ms);try{worker.postMessage(data,[ch.port2]);}catch{finish(null);}});}\nconst identity=w=>ask(w,{type:'BOP_BUILD_INFO'});\nfunction navigate(target){const u=new URL(location.href);if(u.searchParams.get('bop-build')===target.id){publish('Restart did not switch builds. Use Repair startup.');return false;}u.searchParams.delete('bop-live');u.searchParams.set('bop-build',target.id);location.replace(u.href);return true;}\nasync function registration(){if(!sw)throw Error('This browser does not support service workers');return bounded(sw.register(new URL('sw.js',scope).href,{scope:scope.href,updateViaCache:'none'}),10000,'Update registration timed out');}\nasync function waitTarget(reg,target){\n const until=Date.now()+45000;\n while(Date.now()<until){\n  // Capture the actual worker object, not a potentially replaced registration slot.\n  const waiting=reg.waiting;\n  if(waiting&&(await identity(waiting))?.id===target.id){\n   if(waiting.state==='installed')return {worker:waiting,active:false};\n   if(waiting.state==='activating'||waiting.state==='activated')return {worker:waiting,active:true};\n  }\n  const active=reg.active;\n  if(active&&(await identity(active))?.id===target.id)return {worker:active,active:true};\n  await delay(300);\n }\n throw Error('The new shell is not verified yet. Try Refresh version again after deployment settles.');\n}\n// Do not ping the outgoing worker during handover. In Chromium, delivering\n// repeated messages can prevent the old worker from becoming idle, delaying\n// the activation it is waiting for. Observe lifecycle events instead.\nfunction waitForControl(worker){return new Promise((resolve,reject)=>{\n let timer;\n const cleanup=()=>{clearTimeout(timer);sw.removeEventListener('controllerchange',check);worker.removeEventListener('statechange',check);};\n function check(){\n  if(worker.state==='redundant'){cleanup();reject(Error('The verified update was replaced or became redundant. Refresh version again.'));return;}\n  if(sw.controller===worker&&worker.state==='activated'){cleanup();resolve();}\n }\n sw.addEventListener('controllerchange',check);worker.addEventListener('statechange',check);\n // Allow Chromium to finish draining existing work (normally immediate).\n // This is a safety bound, not a fixed delay or a reason to skip verification.\n timer=setTimeout(()=>{cleanup();reject(Error('The verified shell is ready but not controlling this tab yet. Close other game tabs and refresh version.'));},45000);\n check(); // Covers a controller change that happened before listeners were attached.\n});}\nasync function activate(reg,target,candidate){\n const worker=candidate.worker;\n if(!candidate.active&&worker.state==='installed'){\n  const reply=await ask(worker,{type:'BOP_ACTIVATE_UPDATE',id:target.id},5000);\n  if(!reply?.ok)throw Error(reply?.reason||'The update was not activated. Try again.');\n }\n await waitForControl(worker);\n // Only the newly activated controller is messaged, once, for identity verification.\n const info=await identity(worker);\n if(info?.id!==target.id||sw.controller!==worker)throw Error('The new controlling worker does not match the verified release. Refresh version again.');\n}\nasync function refresh(startup=false){if(busy)return false;busy=true;publish('Checking deployed version…');let current=null;try{\n  if(sw)current=await identity(sw.controller);\n  try{latest=await remote();}catch(e){publish('Could not check online. Using the installed build.');if(startup&&current?.id&&current.id!==installed.id)return (navigate(current),false);return !startup||!sw?.controller||current?.id===installed.id;}\n  if(!sw){publish(latest.id===installed.id?'Latest version · browser cache only':'New version available · service worker unavailable');return !startup||latest.id===installed.id;}\n  if(current?.id===latest.id){if(latest.id!==installed.id){if(!startup&&!confirm('Restart to use '+label(latest)+'? This ends the current fight or tournament.')){publish('Update ready · restart when convenient');return true;}return (navigate(latest),false);}publish('Up to date');return true;}\n  if(!startup&&latest.id!==installed.id&&!confirm('Update to '+label(latest)+'? This restarts the current game session, but keeps downloaded characters and saved statistics.')){publish('Update available · deferred');return true;}\n  publish('Verifying latest game shell…');const reg=await registration();\n  // update() forces a script revalidation even when registration already exists.\n  if(!reg.installing&&!reg.waiting)await bounded(reg.update(),12000,'Update check timed out').catch(()=>{});\n  const candidate=await waitTarget(reg,latest);await activate(reg,latest,candidate);\n  if(installed.id!==latest.id||(startup&&current&&current.id!==latest.id)){publish('Verified update · restarting…');return (navigate(latest),false);}\n  publish('Up to date');return true;\n}catch(e){publish(e.message||String(e));if(!startup)return true;\n  // Do not launch a new page against an old worker. An older verified shell may\n  // still be played when an update failed or another game tab is active.\n  const info=await identity(sw?.controller);return info?.id===installed.id||(!sw?.controller&&latest?.id===installed.id);\n}finally{busy=false;publish(status);}}\nwindow.BOPVersion={installed,label,snapshot,subscribe(f){subs.add(f);f(snapshot());return()=>subs.delete(f);},refresh:()=>refresh(false),start:()=>refresh(true)};\n})();\n"
VERSION_START_HTML = "<script>(async()=>{const n=document.createElement('div');n.id='bop-version-start';n.style.cssText='position:fixed;z-index:99999;left:50%;top:8px;transform:translateX(-50%);padding:8px 12px;border:1px solid #8c724f;background:#111722;color:#f3d49a;border-radius:8px;font:12px system-ui;text-align:center;max-width:90vw';document.body.append(n);const stop=BOPVersion.subscribe(s=>{n.textContent=s.label+' · '+s.status;});let go=false;try{go=await BOPVersion.start();}catch(e){n.textContent='Version check failed: '+e.message;}if(go){stop();n.remove();const script=document.createElement('script');script.src='main.js';script.onerror=()=>{n.textContent='Game startup failed. Use Repair startup.';document.body.append(n);};document.body.append(script);}else{stop();const a=document.createElement('a');a.href='../recover.html';a.textContent=' · Repair startup';a.style.color='#fff';n.append(a);}})();</script>"

VERSION_RECOVERY_HTML = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Battle of Power — Refresh version</title><style>body{background:#111722;color:#fff;font:16px system-ui;max-width:34rem;margin:10vh auto;padding:20px}button,a{font:inherit;color:#111722;background:#f0bc70;padding:12px 18px;border:0;border-radius:8px;display:inline-block;text-decoration:none;margin:4px 0}button:disabled{opacity:.5}p{line-height:1.5}</style></head><body><h1>Refresh Battle of Power</h1><p>Close other game tabs and installed game windows before continuing. This verifies and activates the latest game shell without clearing downloaded fighters or saved statistics.</p><button id="repair">Refresh version &amp; open game</button><p id="status" role="status"></p><a href="native/">Open game without refreshing</a><script>__RECOVERY_BOOT__</script><script>const b=document.getElementById(\'repair\'),s=document.getElementById(\'status\');BOPVersion.subscribe(v=>{s.textContent=v.label+\' · \'+v.status;b.disabled=v.busy;});b.onclick=async()=>{await BOPVersion.refresh();if(BOPVersion.snapshot().status===\'Up to date\'){location.replace(new URL(\'native/\',location.href).href);}};</script></body></html>'

def portrait_transfers(site,files):
    """Group untouched WebP bytes for installation. Keep original URLs offline."""
    packs=[]
    members=[]
    payload=bytearray()
    def flush():
        if not members:return
        digest=hashlib.sha256(payload).hexdigest()
        name='native/bop-ui/roster-'+digest+'.bin'
        (site/name).write_bytes(payload)
        packs.append(dict(path=name,sha=digest,members=members.copy()))
        members.clear()
        payload.clear()
    for path in sorted(files):
        if not path.startswith('native/bop-ui/') or not path.endswith('.webp'):continue
        if PurePosixPath(path).stem in ('home-hero','arena','versus'):continue
        data=(site/path).read_bytes()
        if not data or len(data)>512*1024:continue
        if len(payload)+len(data)>512*1024:flush()
        members.append([path,len(payload),len(data)])
        payload.extend(data)
    flush()
    return packs


def finalize(site):
    native=site/'native'
    # Precache only the launcher and browser shell, not the engine or character blobs.
    # Build identity is embedded in the native page and worker.
    icons=[]
    for n,size in [('ikemen-192.png',192),('ikemen-512.png',512)]:
        if (native/'icons'/n).is_file(): icons.append({'src':'native/icons/'+n,'sizes':f'{size}x{size}','type':'image/png','purpose':'any'})
    (site/'manifest.webmanifest').write_text(json.dumps({'id':'./','name':'Battle of Power','short_name':'Battle of Power','start_url':'./native/','scope':'./','display':'standalone','theme_color':'#11151e','background_color':'#0b0e16','icons':icons},separators=(',',':')))
    files=['index.html','manifest.webmanifest','native/index.html','native/bop-manifest.json','native/bop-assets.js','native/bop-worker.js']
    for f in sorted(native.rglob('*')):
        if f.is_file() and 'asset-blobs' not in f.parts and f.name not in ('bop-audio-report.json','bop-network-report.json','bop-storage-report.json','loader.js','assets-cdn.js') and f.stat().st_size <= 2*1024**2 and f.suffix.lower() in ('.js','.mjs','.css','.png','.svg','.json','.txt','.woff','.woff2','.webp'):
            rel=f.relative_to(site).as_posix()
            # Per-action cels load with the fighter, outside the mandatory shell.
            if not rel.startswith('native/bop-ui/cels/') and rel not in files: files.append(rel)
    for p in files:
        if not (site/p).is_file(): raise ValueError('Missing shell file '+p)
    import datetime
    initial={p:hashlib.sha256((site/p).read_bytes()).hexdigest() for p in files}
    meta={'version':GAME_VERSION,'title':GAME_TITLE,'run':os.environ.get('GITHUB_RUN_NUMBER',''),
          'runId':os.environ.get('GITHUB_RUN_ID',''),'attempt':int(os.environ.get('GITHUB_RUN_ATTEMPT','1')),
          'commit':os.environ.get('GITHUB_SHA',''),'builtAt':datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}
    # A qualified PR build may be promoted as-is after merge.
    pull = re.fullmatch(r'refs/pull/(\d+)/(?:merge|head)', os.environ.get('GITHUB_REF', ''))
    if pull:
        meta['pullRequest'] = int(pull[1])
    meta['id']=hashlib.sha256(json.dumps([initial,meta],sort_keys=True).encode()).hexdigest()[:24]
    (site/'build.json').write_text(json.dumps(meta,separators=(',',':')),encoding='utf-8')
    manifest_path=native/'bop-manifest.json'
    manifest=json.loads(manifest_path.read_text());manifest['buildId']=meta['id']
    manifest_path.write_text(json.dumps(manifest,separators=(',',':')),encoding='utf-8')
    page=native/'index.html'; html=page.read_text()
    update_js=VERSION_BOOT_JS.replace('__BOP_BUILD__',json.dumps(meta,separators=(',',':')))
    start_html=VERSION_START_HTML
    universes=bop29_universes(native)
    fighters=[{'key':g['id'],'label':g['name'],'universe':universes.get(g['id'],'Unassigned')}
              for g in manifest.get('groups',[]) if g['kind']=='fighter']
    if fighters:
        # The landing page needs only display metadata, never a native roster index.
        roster=json.dumps(fighters,separators=(',',':')).replace('<',r'\u003c')
        update_js+='\nwindow.BOPRoster='+roster+';'
        start_html=once(start_html,'(async()=>{','window.BOPStartEngine=async()=>{','deferred engine')
        start_html=once(start_html,'})();</script>','};window.BOPShowHome();</script>','early home')
    # Inline the checker before any native engine execution. Main starts only after
    # the current document and controlling worker agree (or verified offline fallback).
    html=once(html,'<script src="bop-assets.js"></script>','<script>'+update_js+'</script>\n<script src="bop-assets.js"></script>','version bootstrap')
    html=once(html,'<script src="main.js"></script>',start_html,'version startup gate')
    page.write_text(html)
    # Hash optional fighter drawings too. The worker verifies and caches
    # each content-addressed WebP on first use, outside shell installation.
    cels = sorted(f.relative_to(site).as_posix() for f in (native/'bop-ui/cels').glob('*') if f.is_file())
    hashes={p:hashlib.sha256((site/p).read_bytes()).hexdigest() for p in files+cels}
    release=meta['id']
    packs=portrait_transfers(site,files)
    sw='const PORTRAITS='+json.dumps(packs,separators=(',',':'))+';\nconst RELEASE='+json.dumps(release)+';\nconst BUILD='+json.dumps(meta)+';\nconst FILES='+json.dumps(files)+';\nconst HASHES='+json.dumps(hashes)+';\n'+'''const SCOPE=self.registration.scope;
const PREFIX='bop-shell:'+new URL(SCOPE).pathname+':';
const CACHE=PREFIX+RELEASE;
const URLS=new Map(Object.keys(HASHES).map(p=>[new URL(p,SCOPE).href,p]));
// Validate the complete shell before activating a release. Never erase fighter caches.
async function verifiedShell(path){
 const canonical=new URL(path,SCOPE);let error;
 for(let attempt=0;attempt<2;attempt++)try{
   const request=new URL(canonical);request.searchParams.set('bop-release',RELEASE);
   const r=await fetch(request,{cache:'reload'});if(!r.ok)throw Error('Shell HTTP '+r.status+': '+path);
   const digest=await shellDigest(await r.clone().arrayBuffer());
   if(digest!==HASHES[path])throw Error('Shell release mismatch: '+path);
   return [canonical.href,r];
 }catch(e){error=e;}throw error;
}
async function shellDigest(bytes){
 const hash=await crypto.subtle.digest('SHA-256',bytes);
 return Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('');
}
async function installFiles(cache,paths){
 for(let i=0;i<paths.length;i+=4){
  const batch=await Promise.all(paths.slice(i,i+4).map(verifiedShell));
  for(const [url,response] of batch)await cache.put(url,response);
 }
}
async function installPortraits(cache,previous,pack){
 const missing=[];
 for(const [path] of pack.members){
  const url=new URL(path,SCOPE).href;
  const old=previous && await previous.match(url);
  if(old && await shellDigest(await old.clone().arrayBuffer())===HASHES[path]){
   await cache.put(url,old);
  }else missing.push(path);
 }
 if(!missing.length)return;
 // Small roster updates should fetch just the changed portraits.
 if(missing.length*2<pack.members.length)return installFiles(cache,missing);
 try{
  const result=await fetch(new URL(pack.path,SCOPE));
  if(!result.ok)throw Error('Portrait transfer unavailable');
  const bytes=await result.arrayBuffer();
  if(await shellDigest(bytes)!==pack.sha)throw Error('Invalid portrait pack');
  for(const [path,offset,size] of pack.members){
   const content=bytes.slice(offset,offset+size);
   if(await shellDigest(content)!==HASHES[path])throw Error('Invalid portrait index');
   await cache.put(new URL(path,SCOPE).href,new Response(content,{headers:{'Content-Type':'image/webp'}}));
  }
 }catch{
  await installFiles(cache,missing);
 }
}
self.addEventListener('install',event=>event.waitUntil((async()=>{
 const keys=await caches.keys(),existed=keys.includes(CACHE);
 const prior=keys.find(key=>key.startsWith(PREFIX)&&key!==CACHE);
 const previous=prior?await caches.open(prior):null,c=await caches.open(CACHE);
 try{
  const packed=new Set(PORTRAITS.flatMap(pack=>pack.members.map(m=>m[0])));
  await installFiles(c,FILES.filter(path=>!packed.has(path)));
  for(const pack of PORTRAITS)await installPortraits(c,previous,pack);
 }catch(e){console.error('BOP shell installation failed:',String(e));if(!existed)await caches.delete(CACHE);throw e;}
})()));
self.addEventListener('message',event=>{const d=event.data,port=event.ports[0];
 if(d?.type==='BOP_BUILD_INFO'){port?.postMessage(BUILD);return;}
 if(d?.type!=='BOP_ACTIVATE_UPDATE'||d.id!==RELEASE)return;
 event.waitUntil((async()=>{
  const others=(await self.clients.matchAll({type:'window',includeUncontrolled:true})).filter(c=>c.id!==event.source?.id&&c.url.startsWith(new URL('native/',SCOPE).href));
  if(others.length){port?.postMessage({ok:false,reason:'Another Battle of Power window is open. Close it before refreshing the version.'});return;}
  // Request activation, then release the message event. Do not keep the
  // waiting worker's message alive until its own activation promise settles.
  self.skipWaiting().catch(e=>console.error('BOP activation request failed:',String(e)));
  port?.postMessage({ok:true});
 })());
});
self.addEventListener('activate',event=>event.waitUntil((async()=>{for(const k of await caches.keys())if(k.startsWith(PREFIX)&&k!==CACHE)await caches.delete(k);await self.clients.claim();})()));
self.addEventListener('fetch',event=>{const r=event.request;if(r.method!=='GET')return;const u=new URL(r.url);if(u.searchParams.has('bop-live')||u.pathname===new URL('build.json',SCOPE).pathname)return;if(u.origin!==location.origin||!u.href.startsWith(SCOPE))return;u.search='';u.hash='';if(u.href===SCOPE)u.href=new URL('index.html',SCOPE).href;if(u.href===new URL('native/',SCOPE).href)u.href=new URL('native/index.html',SCOPE).href;if(!URLS.has(u.href))return;event.respondWith((async()=>{const c=await caches.open(CACHE);const saved=await c.match(u.href);if(saved)return saved;try{const [key,response]=await verifiedShell(URLS.get(u.href));await c.put(key,response.clone());return response;}catch(e){return new Response('Verified shell unavailable. Refresh the game version.',{status:503,headers:{'Content-Type':'text/plain'}});}})());});
'''
    (site/'sw.js').write_text(sw)
    # Uncached migration route works even when a pre-2.8.1 shell is still controlling the game.
    recovery_boot=update_js.replace("new URL('../',location.href)","new URL('./',location.href)")
    (site/'recover.html').write_text(VERSION_RECOVERY_HTML.replace('__RECOVERY_BOOT__',recovery_boot),encoding='utf-8')
    size=sum(f.stat().st_size for f in site.rglob('*') if f.is_file())
    storage=native/'bop-storage-report.json'
    if storage.is_file():
        info=json.loads(storage.read_text());info.update(publishedBytesBeforeReportUpdate=size,pagesLimitBytes=1000000000,conservativeHeadroomBytes=max(0,1000000000-size))
        storage.write_text(json.dumps(info,indent=2))
    if size>850*1024**2:print('::warning::Pages build exceeds 850 MiB. Plan external content storage before expanding the roster.',flush=True)
    print(f'Pages release {release}: {len(files)} shell files, {size/1048576:.1f} MiB total')
    if size>950*1024**2: raise ValueError('Site approaching GitHub Pages size limit. Move character blobs to an external asset host before adding more fighters.')


# V1.0 build-time asset transforms. The source archives are never modified.
import subprocess, concurrent.futures, os, math, zlib

def menu_pack(data):
    """Exact sparse byte ranges for SFF preload. Missing bytes fall back to the original archive."""
    if data[:12]!=b'ElecbyteSpr\0' or len(data)<64: raise ValueError('SFF signature')
    spans=[]; sprites=[]; palette_ends=[]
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
            # Mirror preloadSff's paletteLocation for each possible portrait.
            # Shared palettes inherit the last private one, except 0,0 resets
            # to the initial palette. A miss still uses the sparse reader.
            if i==0 or (g,n)==(0,0):
                palette_end=palette_ends[0] if i else end
            elif data[offset+18]==0:
                palette_end=end
            palette_ends.append(palette_end)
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
    wanted={i for i,(g,n,*_) in enumerate(sprites) if (g==9000 and n in (0,1,2,1010)) or (g==0 and n==0)}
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
        if version==1 and palette_ends[i]>=768:
            add(palette_ends[i]-768,palette_ends[i])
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
type bopRangeReader struct { name string; size, pos, block int64; current int64; f io.ReadSeekCloser }

// A menu miss can only request the raw block containing the wanted bytes.
// Keep a single block file open. The browser owns and verifies its lazy data.
func bopOpenRange(name string) (io.ReadSeekCloser, error) {
    f, err := OpenFile(name+".boprange")
    if err != nil { return OpenFile(name) } // Small or non-character archive.
    raw, err := io.ReadAll(f); f.Close()
    if err!=nil {return nil,err}
    if len(raw)!=20 || string(raw[:8])!="BOPRNG01" {return nil,fmt.Errorf("invalid BOP range directory: %s",name)}
    size:=int64(binary.LittleEndian.Uint64(raw[8:16]));block:=int64(binary.LittleEndian.Uint32(raw[16:20]))
    if size<=0 || block<65536 || block>4*1024*1024 || (size-1)/block>=1000000 {return nil,fmt.Errorf("invalid BOP range size: %s",name)}
    return &bopRangeReader{name:name,size:size,block:block,current:-1},nil
}
func (r *bopRangeReader) Seek(off int64,whence int)(int64,error){
    switch whence {case io.SeekStart:case io.SeekCurrent:off+=r.pos;case io.SeekEnd:off+=r.size;default:return r.pos,fmt.Errorf("invalid seek")}
    if off<0{return r.pos,fmt.Errorf("negative seek")};r.pos=off;return off,nil
}
func (r *bopRangeReader) Read(p []byte)(int,error){
    if len(p)==0{return 0,nil};if r.pos>=r.size{return 0,io.EOF}
    n:=0
    for len(p)>0 && r.pos<r.size {
        index:=r.pos/r.block;off:=r.pos%r.block
        if r.f==nil || r.current!=index {
            if r.f!=nil {r.f.Close();r.f=nil}
            f,err:=OpenFile(fmt.Sprintf("%s.bopblock/%06d",r.name,index));if err!=nil{return n,err}
            r.f=f;r.current=index
        }
        want:=int64(len(p));if want>r.block-off{want=r.block-off};if want>r.size-r.pos{want=r.size-r.pos}
        if _,err:=r.f.Seek(off,io.SeekStart);err!=nil{return n,err}
        k,err:=io.ReadFull(r.f,p[:int(want)]);r.pos+=int64(k);n+=k;p=p[k:];if err!=nil{return n,err}
    }
    if len(p)>0{return n,io.EOF};return n,nil
}
func(r *bopRangeReader)Close()error{if r.f!=nil{e:=r.f.Close();r.f=nil;return e};return nil}

// Whole-file hydration allocates a contiguous JS buffer for each fighter.
// Use the same verified blocks as menu misses for large battle archives.
func bopOpenBattle(name string) (io.ReadSeekCloser,error) {
    f,err:=bopOpenRange(name)
    if r,ok:=f.(*bopRangeReader);ok && r.size<=16*1024*1024 {
        r.Close()
        return OpenFile(name)
    }
    return f,err
}

func bopOpenMenu(name string) (io.ReadSeekCloser, error) {
    if !strings.HasSuffix(strings.ToLower(name), ".sff") { return OpenFile(name) }
    file, err := OpenFile(name + ".bopmenu")
    if err != nil { return bopOpenRange(name) }
    raw, err := io.ReadAll(file); file.Close()
    if err != nil || len(raw)<16 || string(raw[:8])!="BOPMENU1" { return bopOpenRange(name) }
    size:=int64(binary.LittleEndian.Uint32(raw[8:12])); count:=int(binary.LittleEndian.Uint32(raw[12:16]))
    if count<=0 || count>(len(raw)-16)/8 { return bopOpenRange(name) }
    r:= &bopMenuReader{name:name,size:size}; pos:=16+count*8; var last int64
    for i:=0;i<count;i++ { h:=16+i*8; a:=int64(binary.LittleEndian.Uint32(raw[h:h+4])); n:=int64(binary.LittleEndian.Uint32(raw[h+4:h+8])); b:=a+n
        if a<last || b>size || n<=0 || n>int64(len(raw)-pos) { return bopOpenRange(name) }
        r.spans=append(r.spans,bopSpan{a,b,raw[pos:pos+int(n)]}); pos+=int(n);last=b
    }
    if pos!=len(raw) { return bopOpenRange(name) }; return r,nil
}
func (r *bopMenuReader) Seek(off int64, whence int)(int64,error){
    switch whence { case io.SeekStart: case io.SeekCurrent: off+=r.pos; case io.SeekEnd: off+=r.size; default:return r.pos,fmt.Errorf("invalid seek") }
    if off<0{return r.pos,fmt.Errorf("negative seek")};r.pos=off;return off,nil
}
func (r *bopMenuReader) Read(p []byte)(int,error){
    if len(p)==0{return 0,nil};if r.pos>=r.size{return 0,io.EOF}
    n:=0
    for len(p)>0 && r.pos<r.size {
        i:=sort.Search(len(r.spans),func(i int)bool{return r.spans[i].end>r.pos})
        if i<len(r.spans) && r.pos>=r.spans[i].start {
            span:=r.spans[i];k:=copy(p,span.data[int(r.pos-span.start):]);r.pos+=int64(k);n+=k;p=p[k:];continue
        }
        end:=r.size;if i<len(r.spans){end=r.spans[i].start};want:=int64(len(p));if want>end-r.pos{want=end-r.pos}
        if r.full==nil {f,err:=bopOpenRange(r.name);if err!=nil{return n,err};r.full=f}
        if _,err:=r.full.Seek(r.pos,io.SeekStart);err!=nil{return n,err}
        k,err:=io.ReadFull(r.full,p[:int(want)]);r.pos+=int64(k);n+=k;p=p[k:];if err!=nil{return n,err}
    }
    if len(p)>0{return n,io.EOF};return n,nil
}
func (r *bopMenuReader) Close()error{r.spans=nil;if r.full!=nil{return r.full.Close()};return nil}
''' 

# The sprite loader performs a seek/read for almost every small header field.
# A four-window reader reduces expensive JS filesystem callbacks without changing any bytes.
GO_BUFFER = r"""package main
import (
 "io"
 "fmt"
)
const bopBlock int64 = 262144
type bopWindow struct { off int64; data []byte; stamp uint64; valid bool }
type bopBuffered struct { f io.ReadSeekCloser; pos int64; clock uint64; windows [4]bopWindow }
func bopBuffer(f io.ReadSeekCloser) *bopBuffered { return &bopBuffered{f:f} }
func (r *bopBuffered) Seek(n int64, whence int) (int64,error) {
 switch whence { case io.SeekStart: case io.SeekCurrent: n+=r.pos; case io.SeekEnd: end,e:=r.f.Seek(0,io.SeekEnd);if e!=nil{return r.pos,e};n+=end; default:return r.pos,fmt.Errorf("invalid seek") }
 if n<0{return r.pos,fmt.Errorf("negative seek")};r.pos=n;return n,nil
}
func (r *bopBuffered) Read(p []byte) (int,error) {
 if len(p)==0{return 0,nil}
 // Big sequential reads bypass the small-read cache, avoiding extra copies.
 if int64(len(p))>=bopBlock { if _,e:=r.f.Seek(r.pos,io.SeekStart);e!=nil{return 0,e};n,e:=r.f.Read(p);r.pos+=int64(n);return n,e }
 n:=0
 for len(p)>0 {
  off:=r.pos/bopBlock*bopBlock; var w *bopWindow
  for i:=range r.windows { x:=&r.windows[i];if x.valid&&x.off==off{w=x;break} }
  if w==nil {
   w=&r.windows[0];for i:=range r.windows{x:=&r.windows[i];if !x.valid {w=x;break};if x.stamp<w.stamp{w=x}}
   w.valid=false
   if cap(w.data)<int(bopBlock){w.data=make([]byte,bopBlock)}else{w.data=w.data[:bopBlock]}
   if _,e:=r.f.Seek(off,io.SeekStart);e!=nil{return n,e}
   k,e:=io.ReadFull(r.f,w.data);if e!=nil&&e!=io.EOF&&e!=io.ErrUnexpectedEOF{return n,e};w.data=w.data[:k];w.off=off;w.valid=true
  }
  r.clock++;w.stamp=r.clock;at:=int(r.pos-off)
  if at>=len(w.data){return n,io.EOF}
  k:=copy(p,w.data[at:]);r.pos+=int64(k);n+=k;p=p[k:]
 }
 return n,nil
}
func (r *bopBuffered) Close() error { for i:=range r.windows{r.windows[i].data=nil};return r.f.Close() }
"""

# Preserve all existing SFF directories and data bytes; add one native RGBA sprite.
# The new sprite lives in the same archive the title already uses.
def append_title_sprite(data,png,w=1280,h=720,sprite_number=0):
    if data[:12]!=b'ElecbyteSpr\0' or len(data)<512:raise ValueError('Expected SFF screenpack')
    if data[15]==1:
        # Legacy screenpacks need an indexed PCX sprite with a separate palette.
        groups,count,offset,header_size=struct.unpack_from('<4I',data,16)
        if header_size!=32 or not 0<count<100000:raise ValueError('Invalid SFF v1 title directory')
        last=None
        for i in range(count):
            if not 512<=offset<=len(data)-32:raise ValueError('Invalid SFF v1 title chain')
            nxt,size,x,y,g,n,link=struct.unpack_from('<IIhhHHH',data,offset)
            if (g,n)==(29999,sprite_number):raise ValueError('Title sprite ID already used')
            last=offset;offset=nxt
        if offset not in (0,len(data)):raise ValueError('Unexpected final SFF v1 offset')
        pcx=subprocess.run(['ffmpeg','-nostdin','-v','error','-f','image2pipe','-vcodec','png','-i','pipe:0','-frames:v','1','-pix_fmt','pal8','-c:v','pcx','-f','image2pipe','pipe:1'],input=png,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,timeout=30).stdout
        if len(pcx)<897 or pcx[0]!=10 or pcx[3]!=8 or pcx[-769]!=12:raise ValueError('Bad PCX title conversion')
        out=bytearray(data);new=len(data);struct.pack_into('<II',out,16,groups+(1 if sprite_number==0 else 0),count+1);struct.pack_into('<I',out,last,new)
        out.extend(struct.pack('<IIhhHHHB13s',new+32+len(pcx),len(pcx),0,0,29999,sprite_number,0,0,b'BOP Title'));out.extend(pcx)
        return bytes(out)
    if data[15]!=2:raise ValueError('Unknown SFF title format')
    so,sc,po,pc,lo,ll,to,tl=struct.unpack_from('<8I',data,36)
    if not 0<sc<100000 or pc>100000:raise ValueError('Bad title SFF directory')
    def section(off,length):
        if length==0:return b''
        if off<512 or off+length>len(data):raise ValueError('Bad title SFF range')
        return data[off:off+length]
    sprites=section(so,sc*28);pals=section(po,pc*16);ldata=section(lo,ll);tdata=section(to,tl)
    if any(struct.unpack_from('<HH',sprites,i*28)==(29999,sprite_number) for i in range(sc)):raise ValueError('Title sprite ID already used')
    payload=struct.pack('<I',w*h*4)+png
    # Standard SFF v2 PNG32, unmodified original sprite/palette payloads and indexes.
    sprites+=struct.pack('<6H HBBIIHH',29999,sprite_number,w,h,0,0,0,12,32,len(tdata),len(payload),0,1)
    head=bytearray(data[:512]);so2=512;po2=so2+len(sprites);lo2=po2+len(pals);to2=lo2+len(ldata)
    struct.pack_into('<8I',head,36,so2,sc+1,po2,pc,lo2,len(ldata),to2,len(tdata)+len(payload))
    result=bytes(head)+sprites+pals+ldata+tdata+payload
    # Validate original payloads and directories remain exactly unchanged.
    assert result[so2:so2+sc*28]==data[so:so+sc*28]
    assert result[po2:po2+pc*16]==pals and result[lo2:lo2+ll]==ldata and result[to2:to2+tl]==tdata
    return result

def title_art(motif,art):
    if not art.is_file():raise ValueError('Upload menu-background.png into repository root')
    png=art.read_bytes()
    if png[:8]!=b'\x89PNG\r\n\x1a\n' or struct.unpack_from('>II',png,16)!=(1280,720):raise ValueError('Expected 1280x720 PNG title artwork')
    png=arena_title_cards(png,motif.parents[3]/'bop-ui')
    sff=motif.parent/'system.sff';data=sff.read_bytes()
    text=motif.read_bytes()
    # Use a native screenpack sprite, not a CSS image over the game canvas.
    bg=re.search(rb'(?im)^\[TitleBGdef\][^\r\n]*',text)
    if not bg:raise ValueError('Title background section missing')
    headers=list(re.finditer(rb'(?m)^\[([^\]\r\n]+)\][^\r\n]*',text[bg.end():]))
    end=next((bg.end()+h.start() for h in headers if not h.group(1).lower().startswith(b'titlebg ')),len(text))
    if end==len(text):raise ValueError('Title background boundary missing')
    try:updated=append_title_sprite(data,png)
    except ValueError as e:
        # Older SFF v1 motifs remain playable; do not break a working deployment.
        print('Title artwork skipped:',e);return False
    replacement=b'[TitleBGdef]\nbgclearcolor = 9,12,23\n\n[TitleBG Battle of Power]\ntype = normal\nspriteno = 29999,0\nlayerno = 0\nstart = -640,0\nmask = 0\n\n'
    text=text[:bg.start()]+replacement+text[end:]
    def section_edit(text,name,values):
        m=re.search(rb'(?im)^\['+re.escape(name)+rb'\][^\r\n]*',text)
        if not m:return text
        follow=re.search(rb'(?m)^\[',text[m.end():]);end=m.end()+follow.start() if follow else len(text)
        sec=text[m.end():end]
        for k,v in values.items():
            pat=rb'(?im)^[ \t]*'+re.escape(k)+rb'[ \t]*=[^\r\n]*'
            sec,n=re.subn(pat,k+b' = '+v,sec)
            if not n:sec+=b'\n'+k+b' = '+v+b'\n'
        return text[:m.end()]+sec+text[end:]
    text=section_edit(text,b'Title Info',{b'menu.pos':b'72,322',b'menu.item.font':b'7,0,1,201,205,216',b'menu.item.active.font':b'7,0,1,255,221,145',b'menu.item.scale':b'1.05,1.05',b'menu.item.active.scale':b'1.05,1.05',b'menu.item.spacing':b'0,58',b'menu.window.visibleitems':b'5',b'menu.boxcursor.visible':b'0',b'footer.title.font':b'-1,0,0',b'footer.info.font':b'-1,0,0',b'footer.version.font':b'-1,0,0'})
    sff.write_bytes(updated);motif.write_bytes(text)
    print('Native crossover title background installed; original screenpack sprites preserved')
    return True

def versus_art(motif,art):
    # Native VS screen: preserve the actual selected fighters, names, order,
    # inputs, loading animation and match-ready checks. Only replace backdrop.
    if not art.is_file():raise ValueError('Upload versus-background.png into repository root')
    png=art.read_bytes()
    if png[:8]!=b'\x89PNG\r\n\x1a\n' or struct.unpack_from('>II',png,16)!=(1280,720):raise ValueError('Expected 1280x720 VS PNG')
    text=motif.read_bytes(); sff=motif.parent/'system.sff'
    bg=re.search(rb'(?im)^\[VersusBGdef\][^\r\n]*',text)
    if not bg:raise ValueError('VersusBGdef missing')
    headers=list(re.finditer(rb'(?m)^\[([^\]\r\n]+)\][^\r\n]*',text[bg.end():]))
    end=next((bg.end()+h.start() for h in headers if not h.group(1).lower().startswith(b'versusbg ')),len(text))
    if end==len(text):raise ValueError('Versus background boundary missing')
    # Reuse title appender; existing archives and portraits are untouched.
    updated=append_title_sprite(sff.read_bytes(),png,sprite_number=1)
    replacement=b'[VersusBGdef]\nbgclearcolor = 9,12,20\n\n[VersusBG Battle of Power]\ntype = normal\nspriteno = 29999,1\nlayerno = 0\nstart = -640,0\nmask = 0\n\n'
    text=text[:bg.start()]+replacement+text[end:]
    m=re.search(rb'(?im)^\[VS Screen\][^\r\n]*',text)
    if m:
        follow=re.search(rb'(?m)^\[',text[m.end():]);e=m.end()+follow.start() if follow else len(text)
        sec=text[m.end():e]
        for key,value in {b'p1.name.font':b'7,0,1,240,240,244',b'p2.name.font':b'7,0,-1,240,240,244'}.items():
            sec=re.sub(rb'(?im)^[ \t]*'+re.escape(key)+rb'[ \t]*=[^\r\n]*',key+b' = '+value,sec)
        text=text[:m.end()]+sec+text[e:]
    sff.write_bytes(updated);motif.write_bytes(text)
    print('Native versus artwork installed; native selected portraits and loading checks retained')

def shorten_transitions(motif):
    # Disable attract mode, which can start loading a fight while the player is idle.
    text=motif.read_bytes()
    def update(section,values):
        nonlocal text
        m=re.search(rb'(?im)^\['+re.escape(section)+rb'\][^\r\n]*',text)
        if not m:return
        follow=re.search(rb'(?m)^\[',text[m.end():]);end=m.end()+follow.start() if follow else len(text)
        sec=text[m.end():end]
        for key,value in values.items():
            sec=re.sub(rb'(?im)^[ \t]*'+re.escape(key)+rb'[ \t]*=[^\r\n]*',key+b' = '+value,sec)
        text=text[:m.end()]+sec+text[end:]
    update(b'Demo Mode',{b'enabled':b'0'})
    # Shorten fixed wait/fade durations only. Native loading/cancel checks remain intact.
    update(b'VS Screen',{b'time':b'180',b'done.time':b'30',b'fadein.time':b'10',b'fadeout.time':b'8'})
    motif.write_bytes(text)

# V1.4: offline candidate planning + native exact-pixel texture reuse.
# The archive, its metadata, palettes and scripts remain byte-for-byte unchanged.
# The plan is only a performance hint: actual decoded bytes are hashed again in Go.
def texture_candidates(data):
    if len(data)<64 or data[:12]!=b'ElecbyteSpr\0':raise ValueError('SFF signature')
    seen={}; pairs=[]; candidates=set(); payload_bytes=0
    def visit(i,w,h,signature,payload):
        nonlocal payload_bytes
        if not (0<w<=8192 and 0<h<=8192) or not payload:return
        key=(w,h,signature,hashlib.sha256(payload).digest())
        if key in seen:
            src=seen[key]; candidates.update((src,i)); pairs.append((i,src,w*h));payload_bytes+=w*h
        else:seen[key]=i
    if data[15]==1:
        count,offset=struct.unpack_from('<II',data,20);prev=False
        if not 0<count<=100000:raise ValueError('SFF count')
        for i in range(count):
            if offset<32 or offset+32>len(data):raise ValueError('SFF1 header')
            nxt,size,x,y,g,n,link=struct.unpack_from('<IIhhHHH',data,offset)
            start=offset+32;end=nxt if nxt>start else start+size
            if size:
                if not start+128<=end<=len(data):raise ValueError('SFF1 payload')
                hdr=data[start:start+128]
                if hdr[0]==10 and hdr[2]==1 and hdr[3]==8 and hdr[65]==1:
                    x1,y1,x2,y2=struct.unpack_from('<4H',hdr,4);w=x2-x1+1;h=y2-y1+1
                    stride=struct.unpack_from('<H',hdr,66)[0]
                    shared=bool(data[offset+18]) and prev
                    # Match the native PCX reader: search backwards from end-769.
                    stop=end if shared else data.rfind(b'\x0c',start+128,end-768)
                    if stop<0:stop=end-769
                    if stride>=w and stop>start+128:visit(i,w,h,('pcx',stride),data[start+128:stop])
                prev=True
            if i+1<count and nxt<=offset:raise ValueError('SFF1 chain')
            offset=nxt
    elif data[15]==2:
        so,count,po,pc,lo,ll,to,tl=struct.unpack_from('<8I',data,36)
        if not 0<count<=100000 or so+28*count>len(data):raise ValueError('SFF2 directory')
        for i in range(count):
            g,n,w,h,x,y,link,fmt,depth,off,size,pal,flags=struct.unpack_from('<7HBBIIHH',data,so+i*28)
            if not size or fmt not in (0,2,3,4,10) or (fmt==0 and depth!=8):continue
            start=(to if flags&1 else lo)+off
            if start<0 or start+size>len(data):raise ValueError('SFF2 payload')
            visit(i,w,h,('sff2',fmt,depth),data[start:start+size])
    else:raise ValueError('SFF version')
    return candidates,pairs,payload_bytes

# No GPU objects are kept alive globally. The map lasts only for this load and
# is populated on the loader goroutine; texture uploads/shares use the engine's
# existing ordered main-thread task queue, exactly like native linked sprites.
GO_TEXTURE = r"""package main
import (
    "crypto/sha256"
    "path"
    "strings"
)
type bopTextureKey struct { w,h uint16; digest [32]byte }
type bopTextureEntry struct { tex Texture }
type bopTexturePool struct { slots map[int]bool; entries map[bopTextureKey]*bopTextureEntry; reused int; bytes uint64 }
func bopNewTexturePool(filename string) *bopTexturePool {
    slots:=bopTexturePlans[strings.ToLower(path.Base(strings.ReplaceAll(filename, "\\", "/")))]; if len(slots)==0{return nil}
    return &bopTexturePool{slots:slots,entries:make(map[bopTextureKey]*bopTextureEntry)}
}
func (p *bopTexturePool) upload(s *Sprite, px []byte) {
    key:=bopTextureKey{s.Size[0],s.Size[1],sha256.Sum256(px)}
    if e,ok:=p.entries[key];ok {
        p.reused++;p.bytes+=uint64(len(px))
        // Only the immutable index texture is shared; NOT palette/offset/state.
        sys.mainThreadTask <- func(){s.Tex=e.tex}
        return
    }
    e:= &bopTextureEntry{};p.entries[key]=e
    sys.mainThreadTask <- func(){s.Tex=gfx.newTexture(int32(s.Size[0]),int32(s.Size[1]),8,false);s.Tex.SetData(px);e.tex=s.Tex}
}
"""

def patch_texture_loader(src):
    image=src/'image.go';s=image.read_text()
    s=once(s,'type Sprite struct {','type Sprite struct {\n    bopTexturePool *bopTexturePool','texture pool field')
    a=s.index('func (s *Sprite) SetPxl(');b=s.index('func (s *Sprite) SetRaw(',a)
    part=s[a:b]
    part=once(part,'sys.mainThreadTask <- func() {','if pool:=s.bopTexturePool;pool!=nil { s.bopTexturePool=nil;pool.upload(s,px);return }\n    sys.mainThreadTask <- func() {','indexed texture sharing')
    s=s[:a]+part+s[b:]
    a=s.index('func loadSff(');b=s.index('func preloadSff(',a)
    part=s[a:b]
    part=once(part,'spriteList := make([]*Sprite, int(s.header.NumberOfSprites))',"""spriteList := make([]*Sprite, int(s.header.NumberOfSprites))
    bopPool := bopNewTexturePool(filename)
    if bopPool != nil { defer func(){ if bopPool.reused>0 { LogMessage("BOP texture reuse %v: %d allocations, %d index bytes avoided",filename,bopPool.reused,bopPool.bytes) } }() }""",'per-archive texture sharing')
    part=once(part,'spriteList[i] = newSprite()','spriteList[i] = newSprite()\n        if bopPool!=nil && bopPool.slots[i] {spriteList[i].bopTexturePool=bopPool}','candidate texture hook')
    part=once(part,'if s.sprites[[2]uint16{spriteList[i].Group, spriteList[i].Number}] != nil {','spriteList[i].bopTexturePool=nil\n        if s.sprites[[2]uint16{spriteList[i].Group, spriteList[i].Number}] != nil {','clear transient texture map')
    image.write_text(s[:a]+part+s[b:]);(src/'bop_textures.go').write_text(GO_TEXTURE)

def build_texture_plans(upstream):
    plans={};report=[]
    for p in sorted([*(upstream/'content/chars').rglob('*'),*(upstream/'content/stages').rglob('*')]):
        if not p.is_file() or p.suffix.lower()!='.sff':continue
        try:slots,pairs,pixels=bopbuild_texture(p.read_bytes())
        except (ValueError,struct.error) as e:print('Texture plan skipped:',p,e);continue
        if slots:plans.setdefault(p.name.lower(),set()).update(slots)
        row={'file':str(p.relative_to(upstream)),'candidateDuplicates':len(pairs),'candidateSlots':len(slots),'indexBytesPotentiallyAvoided':pixels}
        report.append(row);print('Texture plan:',row,flush=True)
    go=['package main','var bopTexturePlans = map[string]map[int]bool{']
    for name,slots in sorted(plans.items()):go.append(json.dumps(name)+': {'+','.join(str(i)+':true' for i in sorted(slots))+'},')
    go.append('}')
    (upstream/'engine/src/bop_texture_plans.go').write_text('\n'.join(go)+'\n')
    (upstream/'bop-texture-report.json').write_text(json.dumps(report,indent=2))
    return report

RECOVERY_HTML = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Battle of Power — repair startup</title><style>body{background:#111722;color:#fff;font:16px system-ui;max-width:34rem;margin:15vh auto;padding:20px}button,a{font:inherit;color:#111722;background:#f0bc70;padding:12px 18px;border:0;border-radius:8px;display:inline-block;text-decoration:none}p{line-height:1.5}</style><h1>Repair game startup</h1><p>Switch to the latest game shell without deleting your saved character downloads. Close other Battle of Power tabs and installed game windows first.</p><button id="repair">Refresh game shell</button><p id="status" role="status"></p><a href="native/">Open game</a><script>document.getElementById('repair').onclick=async()=>{const s=document.getElementById('status');try{const scope=new URL('./',location.href).href;if('serviceWorker'in navigator){for(const r of await navigator.serviceWorker.getRegistrations())if(r.scope===scope)await r.unregister();}s.textContent='Game shell registration reset. Close this tab, then reopen Battle of Power. Your saved assets have not been deleted.';}catch(e){s.textContent='Could not refresh shell: '+e.message;}};</script></html>"""

def patch_bopakuma_intro(upstream):
    # A button currently resolves the hang through Ikemen's native intro skip.
    # Reuse that same cleanup path automatically after four seconds of actual
    # intro simulation ticks. No forced HP, timer, combat or outcome changes.
    path=upstream/'engine/src/system.go';s=path.read_text()
    s,n=re.subn(r'(?m)^([ \t]*introSkipCall[ \t]+bool[ \t]*)$',r'\1\n        bopAkumaIntroTicks int',s)
    if n!=1:raise ValueError('Akuma intro counter anchor changed')
    anchor='func (s *System) runIntroSkip() {'
    patch='''func (s *System) runIntroSkip() {
        if s.gsf(GSF_intro) && s.intro > s.fightScreen.round.ctrl_time && s.fightScreen.round.roundDisplayPhase < 1 {
                akuma := false
                for _, p := range s.chars {
                        if len(p) > 0 && p[0] != nil && bop30Key(p[0]) == "akuma" { akuma = true; break }
                }
                if akuma { s.bopAkumaIntroTicks++ } else { s.bopAkumaIntroTicks = 0 }
        } else { s.bopAkumaIntroTicks = 0 }
'''
    s=once(s,anchor,patch,'Akuma bounded intro clock')
    anchor='if s.introSkipCall {'
    s=once(s,anchor,'if s.bopAkumaIntroTicks >= 240 { s.introSkipCall = true; s.bopAkumaIntroTicks = 0 }\n        '+anchor,'Akuma native intro skip fallback')
    # Explicit reset at match initialization, not only the following frame.
    s,n=re.subn(r'(?m)^([ \t]*)s\.introSkipCall = false\n[ \t]*s\.roundResetFlg = false',r'\1s.introSkipCall = false\n\1s.bopAkumaIntroTicks = 0\n\1s.roundResetFlg = false',s)
    if n!=1:raise ValueError('Akuma intro reset anchor changed')
    path.write_text(s)


def menu_palettes(sprite):
    with sprite.open('rb') as source:
        header=source.read(68)
        if header[15]!=2:return []
        offset,count=struct.unpack_from('<II',header,44)
        if count>65536:raise ValueError('Invalid palette count: '+sprite.name)
        source.seek(offset)
        palettes=set()
        for _ in range(count):
            group,number=struct.unpack_from('<HH',source.read(16))
            if group==1 and number>0:palettes.add(number)
        return sorted(palettes)


def menu_scale(path):
    size=bop50_section(path.read_text(encoding='latin1'),'size')
    if not size:return
    for field in ('xscale','yscale'):
        value=_bop25_field(size[2],field)
        if value:yield field+' = '+value


def palette_placeholder(act, rgba):
    """Detect the two bad ACT layouts without overriding custom costumes."""
    # ACT loads from index 255 down. Ignore transparent index zero.
    if len(act)!=768 or len(rgba)<17*4:
        return False
    internal=[rgba[i:i+3] for i in range(4,68,4)]
    if len(set(internal))<8:
        return False
    colors=[act[i:i+3] for i in range(0,768,3)]
    if len(set(colors[-17:-1]))>2:
        return False
    # Exported in forward order, leaving the visible slots entirely black
    # (Shunsui), or an unused chroma-key template (Kenpachi).
    forward=colors[1:9]==internal[:8] and colors.count(bytes(3))>=200
    green=bytes((0,255,0))
    return forward or (colors.count(green)>=200 and colors[-17:-1].count(green)>=14)


def broken_overrides(folder,refs,sprite):
    # Match Ikemen's first occurrence policy. Never infer a replacement from
    # a missing, duplicate or linked entry, or from another costume slot.
    seen=set()
    with sprite.open('rb') as source:
        header=source.read(68)
        if header[15]!=2:
            return
        table,count,base=struct.unpack_from('<III',header,44)
        for i in range(count):
            source.seek(table+SFF_PALETTE_ENTRY.size*i)
            group,slot,_,_,offset,size=SFF_PALETTE_ENTRY.unpack(source.read(SFF_PALETTE_ENTRY.size))
            key='pal'+str(slot)
            if group!=1 or key in seen or not refs.get(key):
                continue
            seen.add(key)
            if not 68<=size<=1024:
                continue
            source.seek(base+offset)
            colors=source.read(size)
            try:
                act=bop27_path(folder,refs[key]).read_bytes()
            except (FileNotFoundError,ValueError):
                continue
            if palette_placeholder(act,colors):
                yield key


def preserve_sprite_colors(folder,refs,sprite):
    if not refs.get('pal1'):
        return
    broken=set(broken_overrides(folder,refs,sprite))
    if not broken:
        return
    # Only the installed DEF changes. Keep every original sprite, animation,
    # alternate palette and remap target intact.
    path=folder/(folder.name+'.def')
    text=path.read_bytes().decode('latin1')
    fields='|'.join(sorted(broken))
    text=re.sub(r'(?im)^[ \t]*(?:'+fields+r')[ \t]*=[^\r\n]*','',text)
    path.write_bytes(text.encode('latin1'))
    print('Using embedded sprite colors:',folder.name,sorted(broken),flush=True)


def write_menu_profiles(upstream):
    """Put selection metadata into the already bundled DEF files."""
    for folder in bop30_playable_dirs(upstream):
        refs=bop27_def(folder)
        if not refs:continue
        sprite=bop27_path(folder,refs['sprite'])
        palettes=menu_palettes(sprite)
        preserve_sprite_colors(folder,refs,sprite)
        lines=['','[BOPMenu]','palettes = '+','.join(map(str,palettes))]
        if refs.get('cns'):
            lines.extend(menu_scale(bop27_path(folder,refs['cns'])))
        with (folder/(folder.name+'.def')).open('ab') as target:
            target.write(('\n'.join(lines)+'\n').encode('latin1'))


def patch_deferred_selection(src):
    # The browser draws the roster with WebP. Avoid loading hundreds of
    # native preview animations, including SFF reads outside sparse menus.
    path=src/SYSTEM_GO
    s=path.read_text()
    s=once(s,'type SelectChar struct {','type SelectChar struct {\n        bopDeferred bool','deferred selection flag')
    a=s.index('func (s *Select) AddChar(')
    b=s.index('func (s *Select) AddStage(',a)
    part=s[a:b]
    part=once(part,'var cns_orig, sprite_orig, anim_orig string',
              'var menuPalettes []int32\n        var cns_orig, sprite_orig, anim_orig string','menu palette list')
    part=once(part,'case "info":','''case "bopmenu":
                        sc.bopDeferred = true
                        menuPalettes = isec.readI32CsvForStage("palettes")
                        isec.ReadF32("xscale", &sc.cns_scale[0])
                        isec.ReadF32("yscale", &sc.cns_scale[1])
                case "info":''','menu metadata')
    part=once(part,'LoadFile(&cns_orig,','''if sc.bopDeferred {
                files := make(map[int32]string)
                for i, p := range sc.pal { files[p] = sc.pal_files[i] }
                for _, p := range menuPalettes {
                        if _, exists := files[p]; !exists { files[p] = "" }
                }
                sc.pal, sc.pal_files = nil, nil
                for i := 1; i <= sys.cfg.Config.PaletteMax; i++ {
                        if f, ok := files[int32(i)]; ok {
                                sc.pal = append(sc.pal, int32(i))
                                sc.pal_files = append(sc.pal_files, f)
                        }
                }
        } else {
        LoadFile(&cns_orig,''','defer CNS')
    part=once(part,'// preload animations','}\n        // preload animations','end CNS defer')
    part=once(part,'if sys.cfg.Config.BootLoadingMode > 0 {',
              'if sc.bopDeferred || sys.cfg.Config.BootLoadingMode > 0 {','empty menu placeholder')
    s=s[:a]+part+s[b:]
    s=once(s,'func (s *Select) preloadCharAssets(ref int) error {','''func (s *Select) preloadCharAssets(ref int) error {
        if ref >= 0 && ref < len(s.charlist) && s.charlist[ref].bopDeferred { return nil }''','skip background preload')
    # Load the selected native portraits for VS and team HUD, exactly once.
    a=s.index('func (s *Select) AddSelectedChar(')
    b=s.index('func (s *Select) ClearSelected(',a)
    part=once(s[a:b],'sys.selMutex.Lock()','''if s.charlist[n].bopDeferred {
                s.charlist[n].bopDeferred = false
                if err := s.preloadCharAssets(n); err != nil {
                        s.charlist[n].bopDeferred = true
                        LogMessage("Unable to load selected portrait: %v", err)
                        return false
                }
        }
        sys.selMutex.Lock()''','load selected portrait')
    path.write_text(s[:a]+part+s[b:])


def patch_engine(upstream):
    patch_deferred_selection(upstream/"engine/src")
    patch_bopakuma_intro(upstream)
    src=upstream/'engine/src';image=src/'image.go';s=image.read_text();start=s.index('func preloadSff(');end=s.index('func (s *Sff) loadPalettes',start)
    part=s[start:end];part=once(part,'f, err := OpenFile(filename)','f, err := bopOpenMenu(filename)','SFF preload reader');image.write_text(s[:start]+part+s[end:]);(src/'bop_menu.go').write_text(GO_MENU)
    # Full SFF only: sparse menu readers retain their exact fallback behavior.
    s=image.read_text(); start=s.index('func loadSff(');end=s.index('func preloadSff(',start)
    part=s[start:end]
    part=once(part,'f, err := OpenFile(filename)','rawFile, err := bopOpenBattle(filename)','full SFF reader')
    part=once(part,'defer func() {\n\t\tchk(f.Close())','f := bopBuffer(rawFile)\n\tbopNativePhase(filename, true)\n\tdefer bopNativePhase(filename, false)\n\tdefer func() {\n\t\tchk(f.Close())','buffered SFF lifecycle')
    image.write_text(s[:start]+part+s[end:]);(src/'bop_buffer.go').write_text(GO_BUFFER)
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
    # SND parsing does the same fine-grained reads as the sprite loader.
    # Keep the reader change scoped to LoadSndFiltered (not music streams).
    start=s.index('func LoadSndFiltered(');end=s.index('func (s *Snd) Get(',start)
    part=s[start:end]
    old='f, err := OpenFile(filename)'
    close='defer func() { chk(f.Close()) }()'
    if part.count(old)==1 and part.count(close)==1:
        part=part.replace(old,'rawFile, err := OpenFile(filename)',1)
        part=part.replace(close,'f := bopBuffer(rawFile)\n\tbopNativePhase(filename, true)\n\tdefer bopNativePhase(filename, false)\n\t'+close,1)
        s=s[:start]+part+s[end:]
    else: print('Optional SND buffer skipped: upstream loader differs')
    sound.write_text(s)
    script=src/'script.go';s=script.read_text();s=once(s,'if sys.sel.AddSelectedChar(tn-1, cn, pl) {','if sys.sel.AddSelectedChar(tn-1, cn, pl) {\n            bopPrefetchSelected(sys.sel.GetChar(cn).def)','confirmed fighter hook');s=once(s,'sys.sel.SelectStage(sn)\n\t\treturn 0','sys.sel.SelectStage(sn)\n\t\tif sn > 0 { bopPrefetchSelected(sys.sel.GetStage(sn).def) }\n\t\treturn 0','stage selection hook');script.write_text(s)
    (src/'bop_prefetch_js.go').write_text('''//go:build js && wasm

package main
import "syscall/js"
func bopPrefetchSelected(name string) { defer func(){ _=recover() }(); a:=js.Global().Get("BOPAssets"); if a.Truthy() && a.Get("selected").Type()==js.TypeFunction { a.Call("selected", name) } }
func bopNativePhase(name string, begin bool) { defer func(){ _=recover() }(); a:=js.Global().Get("BOPAssets"); if a.Truthy() && a.Get("nativePhase").Type()==js.TypeFunction { a.Call("nativePhase", name, begin) } }
''')
    (src/'bop_prefetch_native.go').write_text('''//go:build !js || !wasm

package main
func bopPrefetchSelected(name string) {}
func bopNativePhase(name string, begin bool) {}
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

# A single multi-minute write can overflow libsndfile's Vorbis analysis
# buffer. Always pass small integral frames, including for stereo sources.
AUDIO_BLOCK_FRAMES = 4096


def encode_vorbis(clip,rate,channels,target):
    import audioop
    import soundfile as sf
    stream=io.BytesIO()
    state=None
    samples=0
    with sf.SoundFile(io.BytesIO(clip)) as source:
        if source.channels!=channels or source.samplerate!=rate:
            raise ValueError('Inconsistent WAV format')
        with sf.SoundFile(stream,'w',target,channels,format='OGG',subtype='VORBIS',compression_level=.7) as encoder:
            while pcm:=source.buffer_read(AUDIO_BLOCK_FRAMES,dtype='int16'):
                if target!=rate:
                    pcm,state=audioop.ratecv(pcm,2,channels,rate,target,state,1,1)
                encoder.buffer_write(pcm,dtype='int16')
                samples+=len(pcm)
    return stream.getvalue(),samples


def verify_vorbis(result,channels,target,expected_bytes):
    import soundfile as sf
    with sf.SoundFile(io.BytesIO(result)) as check:
        if check.channels!=channels or check.samplerate!=target:
            return False
        decoded=0
        while pcm:=check.buffer_read(AUDIO_BLOCK_FRAMES,dtype='int16'):
            decoded+=len(pcm)
        return decoded==expected_bytes


def encode_clip(clip):
    # Use libsndfile in-process. Starting an encoder and decoder process for
    # each voice line dominated cold builds of the expanded roster.
    import audioop
    import soundfile as sf
    try:
        with wave.open(io.BytesIO(clip),'rb') as w:
            dur=w.getnframes()/w.getframerate();rate=w.getframerate();channels=w.getnchannels()
            if dur<.28 or len(clip)<16000 or channels not in (1,2):return optimize_wave(clip)
        target=min(rate,24000)
        if not 8000<=target<=24000:return optimize_wave(clip)
        result,expected_bytes=encode_vorbis(clip,rate,channels,target)
        if len(result)<128 or len(result)>=len(clip)*.85:return optimize_wave(clip)
        if abs(ogg_duration(result,target)-dur)>.02:return optimize_wave(clip)
        if not verify_vorbis(result,channels,target,expected_bytes):return optimize_wave(clip)
        return result
    except (ValueError,EOFError,wave.Error,sf.SoundFileError,OSError,audioop.error):
        try:return optimize_wave(clip)
        except (ValueError,EOFError,wave.Error,OSError,audioop.error):return clip


def modern_snd(path):
    original=path.read_bytes();entries=list(snd_entries(original));unique={hashlib.sha256(c).digest():c for _,_,c in entries}
    # Stable Ogg stream serials: Vorbis encoders choose random serials. Rebuild checksums after normalising serial.
    # This is important for content hashes across deploys.
    def stable_ogg(b, key):
        if not b.startswith(b'OggS'):return b
        a=bytearray(b);off=0;serial=key[:4]
        while off<len(a):
            end=off+27+a[off+26];end+=sum(a[off+27:end]);a[off+14:off+18]=serial;a[off+22:off+26]=b'\0'*4
            crc=ogg_crc(a[off:end])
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

REVERSE_BITS=bytes(int(f'{i:08b}'[::-1],2) for i in range(256))

def ogg_crc(page):
    # Ogg uses the same polynomial as ZIP, MSB first and no complements.
    # Reverse bits around zlib's native CRC instead of looping over every byte.
    reflected=zlib.crc32(page.translate(REVERSE_BITS),0xffffffff)^0xffffffff
    return int.from_bytes(reflected.to_bytes(4,'little').translate(REVERSE_BITS),'big')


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
    enabled={'freebattle':'Fight','training':'Training','watch':'Spectate','randomtest':'Competitions','options':'Settings'}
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

def patch_sound_pool(src):
    # Sound identity is used by the mixer to stop particular sounds. Never share
    # the Sound pointer; share only immutable encoded bytes + parsed format.
    p=src/'sound.go';s=p.read_text()
    s=once(s,'"bytes"','"bytes"\n    "crypto/sha256"','sound digest import')
    s=once(s,'func readSound(f io.ReadSeekCloser, size uint32) (*Sound, error) {','''func readSound(f io.ReadSeekCloser, size uint32) (*Sound, error) {
    return bopReadSound(f,size,nil)
}
func bopReadSound(f io.ReadSeekCloser, size uint32, pool map[[32]byte]*Sound) (result *Sound, err error) {''','sound pooling entry')
    s=once(s,'if _, err := f.Read(wavData); err != nil {','if _, err := io.ReadFull(f,wavData); err != nil {','complete sound read')
    s=once(s,'// Decode the sound at least once, so that we know the format is OK','''if pool != nil {
        key:=sha256.Sum256(wavData)
        if prior,ok:=pool[key];ok && bytes.Equal(prior.wavData,wavData) {
            // Distinct identity: simultaneous playback and stop remain independent.
            clone:=*prior
            return &clone,nil
        }
        defer func(){if err==nil && result!=nil {pool[key]=result}}()
    }
    // Decode the sound at least once, so that we know the format is OK''','sound payload sharing')
    a=s.index('func LoadSndFiltered(');b=s.index('func (s *Snd) Get(',a);part=s[a:b]
    part=once(part,'s := newSnd()','s := newSnd()\n    bopPool:=make(map[[32]byte]*Sound)','per-archive sound cache')
    part=once(part,'tmp, err := readSound(f, subFileLength)','tmp, err := bopReadSound(f, subFileLength,bopPool)','reuse sound validation')
    p.write_text(s[:a]+part+s[b:])

def load_preoptimized(upstream):
    """Verify exact build-time preoptimized inputs; all other packs take the normal V2.0 path."""
    root=upstream/'content/chars'; ready={}
    for marker in sorted(root.glob('*/bop-preoptimized.json')):
        data=json.loads(marker.read_text(encoding='utf-8'))
        if data.get('format')!='bop-v2.0-preoptimized-1':raise ValueError(f'Invalid preoptimized manifest {marker}')
        for entry in data['assets']:
            rel=PurePosixPath(entry['path'])
            if rel.is_absolute() or '..' in rel.parts or rel.suffix.lower() not in ('.sff','.snd'):raise ValueError('Invalid optimized asset path')
            p=marker.parent.joinpath(*rel.parts)
            if p in ready or not p.is_file() or p.is_symlink():raise ValueError(f'Invalid preoptimized asset {p}')
            with p.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
            if digest!=entry['sha256'] or p.stat().st_size!=entry['bytes']:raise ValueError(f'Preoptimized asset integrity failure: {p}')
            if p.suffix.lower()=='.snd':list(snd_entries(p.read_bytes()))
            else:
                raw=p.read_bytes();assert raw[:12]==b'ElecbyteSpr\0',p
                if raw[15]==2:
                    so,count,po,pc,lo,ll,to,tl=struct.unpack_from('<8I',raw,36)
                    assert 0<count<=100000 and so+28*count<=len(raw),p
                    for i in range(count):
                        _,_,w,h,_,_,_,fmt,depth,off,n,_,flags=struct.unpack_from('<7HBBIIHH',raw,so+28*i)
                        if fmt==20 and n:
                            a=(to if flags&1 else lo)+off;rec=raw[a:a+n]
                            assert len(rec)==n and rec[:4]==b'BOP2' and depth==8 and 0<w*h<=16*1024**2 and len(zlib.decompress(rec[4:]))==w*h,p
            ready[p]=entry.get('report',{})
        print('Verified preoptimized inputs:',marker.parent.name,len(data['assets']),flush=True)
    return ready

def optimize_sprites(upstream, preoptimized):
    # Each conversion owns one file. Bound the number of large SFFs resident
    # at once and keep the report in the same order as the serial build.
    paths = sorted(p for p in (upstream/'content/chars').rglob('*')
                   if p.suffix.lower() == '.sff' and p.is_file())

    def convert(p):
        name = str(p.relative_to(upstream))
        if p in preoptimized:
            return dict(preoptimized[p], file=name, preoptimized=True)
        original = p.read_bytes()
        working=original;trim={}
        if p.parent.name in BOP_CROSSOVER_DAMAGE:
            working,trim=bopbuild_cached('transparent-trim',original,lambda:bop_crossover_trim(original))
        converted, result = bopbuild_sprite(working)
        if trim:result['transparentTrim']=trim
        if converted != original:
            p.write_bytes(converted)
        return dict(result, file=name)

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, os.cpu_count() or 1)) as pool:
        report = list(pool.map(convert, paths))
    for result in report:
        print('Fast indexed sprites:', result, flush=True)
    return report


def prepare_v10(upstream):
    if not shutil.which('ffmpeg'):raise ValueError('ffmpeg is required for V1.0')
    preoptimized=load_preoptimized(upstream)
    def convert_audio():
        results=[]
        for p in sorted((upstream/'content/chars').rglob('*')):
            if p.suffix.lower()!='.snd' or not p.is_file():continue
            item=(dict(preoptimized[p],file=str(p.relative_to(upstream)),preoptimized=True)
                  if p in preoptimized else bopbuild_sound(p))
            results.append(item)
            print('Audio:',item,flush=True)
        return results
    # Sound archives are independent of script patching and sprite processing.
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as worker:
        audio=worker.submit(convert_audio)
        balance_report=apply_cup_balance(upstream)
        fairness_report=apply_bop25_fairness(upstream)
        v27_report=apply_bop27(upstream)
        expansion_tuning=bop43_apply(upstream)
        bop44_apply(upstream,expansion_tuning)
        universal_tuning=bop50_prepare(upstream)
        v28_report=apply_bop28(upstream)
        patch_cup(upstream)
        patch_bop28_max_cpu(upstream/'engine/src/script.go')
        v29_report=apply_bop29(upstream)
        patch_bop29(upstream,v28_report)
        v292_report=apply_bop292_kaido(upstream)
        patch_bop292_kaido(upstream,v292_report)
        v297_report=apply_bop297_balance(upstream,v28_report)
        patch_bop297_pressure(upstream,v297_report)
        patch_bop298_abilities(upstream)
        patch_bop30(upstream,v28_report)
        patch_bop33(upstream,v28_report)
        bop43_verify_profiles(v28_report,expansion_tuning)
        bop50_certify(upstream,v28_report,universal_tuning)
        patch_bop31_audio(upstream/'engine/src')
        patch_home_ui(upstream)
        patch_bop422_touch(upstream)
        patch_bop296_input(upstream)
        patch_engine(upstream)
        patch_texture_loader(upstream/'engine/src')
        patch_sound_pool(upstream/'engine/src')
        patch_v20_graphics(upstream/'engine/src')
        import runpy
        runpy.run_path(str(Path(__file__).with_name('arena_pack.py')))['install'](upstream)
        health_report=bop4000_health(upstream)
        fast_report=optimize_sprites(upstream,preoptimized)
        texture_report=build_texture_plans(upstream)
        report=audio.result()
    menus=[]
    for p in sorted((upstream/'content/chars').rglob('*')):
        if not p.is_file():continue
        if p.suffix.lower()=='.sff':
            try:
                original=p.read_bytes();pack,menu_meta=bopbuild_menu(original)
                if pack:
                    p.with_name(p.name+'.bopmenu').write_bytes(pack)
                    menus.append({'file':str(p.relative_to(upstream)),'full':len(original),'menu':len(pack),'menuDeflate':menu_meta['deflate']});print('Menu:',menus[-1],flush=True)
            except (ValueError,struct.error) as e:print('Menu fallback',p,e)
    bopbuild_prune()
    (upstream/'bop-audio-report.json').write_text(json.dumps({'audio':report,'menus':menus,'textures':texture_report,'fastIndexed':fast_report,'balance':balance_report,'rosterHealth':health_report,'fairness':fairness_report,'v27':v27_report,'expansionTuning':expansion_tuning,'universalIntegration':universal_tuning,'v28':v28_report,'v29':v29_report,'v292':v292_report,'v297':v297_report,'release':GAME_VERSION},indent=2))
    motif=upstream/'content/data/ikemen1/system.def'
    if motif.is_file():motif.write_bytes(re.sub(rb'(?im)^([ \t]*logo\.storyboard[ \t]*=)[^\r\n]*',rb'\1 ',motif.read_bytes()))
    else: raise ValueError('Expected native motif missing: '+str(motif))
    simplify_title_menu(motif)
    build_arena_ui(upstream)
    write_menu_profiles(upstream)
    if not title_art(motif,Path(__file__).resolve().parents[1]/"menu-background.png"):
        raise ValueError("Native title art not installed; retaining previous deployment")
    versus_art(motif,Path(__file__).resolve().parents[1]/"versus-background.png")
    shorten_transitions(motif)
    redesign_select(motif,upstream/'content/data/select.def')

def verify_site(site):
    web=site/'native'; m=json.loads((web/'bop-manifest.json').read_text()); blobs=web/'asset-blobs'; checked=set()
    bypath={e['path']:e for e in m['entries']}
    verified_parts = set()
    for e in m['entries']:
        if e['path'] in verified_parts:
            continue
        if e.get('ranges'):
            offset=0;pieces=[];transfer=0
            for i,r in enumerate(e['ranges']):
                part=bypath[r['path']]
                assert part['path']==e['path']+'.bopblock/'+f'{i:06d}' and part['parent']==e['path'] and part['offset']==offset and r['offset']==offset, e['path']
                assert all(part[k]==r[k] for k in ('sha','raw','bytes')),e['path']
                piece=decoded_blob(blobs,part);pieces.append(piece);offset+=len(piece);transfer+=part['bytes']
                # The same entry follows its parent in the flat manifest.
                # Its digest, decoded length and CRC have all been checked.
                verified_parts.add(part['path'])
            decoded=b''.join(pieces)
            assert offset==e['raw'] and transfer==e['rangeBytes'] and hashlib.sha256(decoded).hexdigest()==e['rawSha'] and zlib.crc32(decoded)&0xffffffff==e['crc'],e['path']
            if e['path'].lower().endswith('.sff'):
                assert decoded_blob(blobs,bypath[e['path']+'.boprange'])==b'BOPRNG01'+struct.pack('<QI',e['raw'],BOP_BLOCK),e['path']
        else:
            if e['sha'] in checked:continue
            decoded=decoded_blob(blobs,e)
        if e['path'].lower().endswith('.sff') and len(decoded)>=512 and decoded[15]==2:
            so,count=struct.unpack_from('<II',decoded,36);lo,to=struct.unpack_from('<I',decoded,52)[0],struct.unpack_from('<I',decoded,60)[0]
            for i in range(count):
                _,_,w,h,_,_,_,fmt,depth,off,n,_,flags=struct.unpack_from('<7HBBIIHH',decoded,so+i*28)
                if fmt==20 and n:
                    a=(to if flags&1 else lo)+off;rec=decoded[a:a+n]
                    assert len(rec)==n and rec[:4]==b'BOP2' and depth==8 and len(zlib.decompress(rec[4:]))==w*h, e['path']
        checked.add(e['sha'])
    pack=m.get('corepack')
    if pack:
        raw=(blobs/(pack['sha']+'.bin')).read_bytes();assert len(raw)==pack['bytes'] and hashlib.sha256(raw).hexdigest()==pack['sha']
        for e in pack['members']:
            assert hashlib.sha256(raw[e['offset']:e['offset']+e['bytes']]).hexdigest()==e['sha']
    for key,pack in m.get('scriptpacks',{}).items():
        raw=(blobs/(pack['sha']+'.bin')).read_bytes()
        assert len(raw)==pack['bytes'] and hashlib.sha256(raw).hexdigest()==pack['sha'],key
        for e in pack['members']:
            assert hashlib.sha256(raw[e['offset']:e['offset']+e['bytes']]).hexdigest()==e['sha'],key
    gz=(blobs/(m['engine']['gzipSha']+'.bin')).read_bytes();assert len(gz)==m['engine']['gzipBytes'] and hashlib.sha256(gz).hexdigest()==m['engine']['gzipSha']
    wasm=gzip.decompress(gz);assert wasm[:4]==b'\0asm' and hashlib.sha256(wasm).hexdigest()==m['engine']['sha']
    for required in ('index.html','recover.html','build.json','sw.js','manifest.webmanifest','native/index.html','native/bop-assets.js','native/bop-worker.js'):
        assert (site/required).is_file(),required
    catalog=json.loads((web/'bop-ability-catalog.json').read_text())
    assert catalog['version']==GAME_VERSION and isinstance(catalog['fighters'],dict), 'Ability catalog version or format mismatch'
    build=json.loads((site/'build.json').read_text())
    assert build['version']==m['release']==GAME_VERSION and build['id']==m['buildId'] and build['id'] in (site/'sw.js').read_text() and build['id'] in (web/'index.html').read_text(), 'Build identity mismatch'
    assert f"COMBAT_REV='{GAME_VERSION}'" in (web/'bop-assets.js').read_text(), 'Browser/native release mismatch: upload both update files before deploying'
    assert not BOPBEN_LEGACY_TOUCH.search((web/'index.html').read_text()), 'Upstream duplicate touch script packaged'
    assert not (web/'content.zip').exists() and not (web/'ikemen.wasm').exists()
    motif_entry=next((e for e in m['entries'] if e['path'].lower()=='data/ikemen1/system.def'),None)
    if motif_entry:
        def entry_bytes(e):
            b=(blobs/(e['sha']+'.bin')).read_bytes()
            return zlib.decompress(b,-15) if e['method']==8 else b
        motif=entry_bytes(motif_entry)
        assert b'spriteno = 29999,0' in motif and b'spriteno = 29999,1' in motif, 'Title or VS art missing'
        assert b'menu.itemname.freebattle = Fight' in motif and b'menu.itemname.watch = Spectate' in motif and b'menu.itemname.randomtest = Competitions' in motif, 'Native menu incomplete'
        art=next(e for e in m['entries'] if e['path'].lower()=='data/ikemen1/system.sff')
        data=entry_bytes(art);ids=set()
        if data[15]==2:
            off,count=struct.unpack_from('<II',data,36)
            ids={struct.unpack_from('<HH',data,off+28*i) for i in range(count)}
        elif data[15]==1:
            count,off=struct.unpack_from('<II',data,20)
            for i in range(count):
                ids.add(struct.unpack_from('<HH',data,off+12));off=struct.unpack_from('<I',data,off)[0]
        assert {(29999,0),(29999,1),(29999,2)}<=ids,'Native artwork sprites missing'
        assert b'spriteno = 29999,2' in motif and b'moveoveremptyboxes = 0' in motif and b'showemptyboxes = 0' in motif, 'Native selection redesign missing'
        assert not re.search(rb'(?im)^[ \t]*cell\.[^=\r\n]*-[^=\r\n]*\.projection[ \t]*=',motif), 'Perspective grid remains'
        ui=web/'bop-ui'; catalog=json.loads((ui/'portraits.json').read_text())
        assert (ui/'arena.webp').is_file() and (ui/'versus.webp').is_file(), 'Arena UI backgrounds missing'
        assert (ui/'home-hero.webp').is_file(), 'Responsive home artwork missing'
        assert all((ui/(key+'.webp')).is_file() for key in catalog['available']), 'Arena portrait missing'
        keys={g['id'] for g in m['groups'] if g['kind']=='fighter'}
        missing=keys-set(catalog['available'])
        assert not missing, f'Missing selection portraits: {sorted(missing)}'
        for key in keys:
            definition=bypath[f'chars/{key}/{key}.def']
            assert b'[BOPMenu]' in entry_bytes(definition), f'Missing selection profile: {key}'
        print('Verified native title, selection and VS artwork in packaged archive')
        script_entry=next((e for e in m['entries'] if e['path'].lower()=='external/script/main.lua'),None)
        assert script_entry and b'bopCupRun' in entry_bytes(script_entry), 'Tournament native controller missing'
        assert b'BOPCupUI' in (web/'bop-assets.js').read_bytes(), 'Tournament browser UI missing'
        assert b'runExtra' in entry_bytes(script_entry) and b'BOP29Event' in (web/'bop-assets.js').read_bytes(), 'Battle Evolution competition hooks missing'
        assert b'bopHomeChoice' in entry_bytes(script_entry) and b'homeOpen' in (web/'bop-assets.js').read_bytes(), 'Responsive native home bridge missing'
    print('Validated',len(checked),'content hashes, ZIP checksums, core bundle and WASM')

def smoke_browser_options():
    options = {'headless': True, 'args': ['--no-sandbox']}
    if os.environ.get('BOP_CHROMIUM'):
        options['executable_path'] = os.environ['BOP_CHROMIUM']
    else:
        options['channel'] = 'chromium'
    return options


def version_update_smoke():
    # Exercise the production version bootstrap and service worker, independently of
    # the expensive native engine. A/B are small fixture shells, not actual matches.
    from playwright.sync_api import sync_playwright
    import tempfile, http.server, threading, functools
    with tempfile.TemporaryDirectory(prefix='bop-update-test-') as tmp:
        root=Path(tmp); served=root/'site'; versions=[]
        for tag in ('A','B'):
            fixture=root/tag; native=fixture/'native';native.mkdir(parents=True)
            (fixture/'index.html').write_text('<script>location.replace("native/")</script>')
            (native/'index.html').write_text('<!doctype html><html><head><link rel="icon" href="data:,"></head><body><script src="bop-assets.js"></script><script src="main.js"></script></body></html>')
            (native/'bop-manifest.json').write_text(json.dumps({'release':GAME_VERSION,'version':2,'fixture':tag}))
            (native/'bop-assets.js').write_text('window.assetVersion='+json.dumps(tag)+';')
            (native/'bop-worker.js').write_text('// version test fixture')
            (native/'main.js').write_text('window.engineVersion='+json.dumps(tag)+';')
            ui=native/'bop-ui';ui.mkdir()
            for i in range(77):
                (ui/f'card{i}.webp').write_bytes((tag if i==0 else 'same').encode()+bytes([i]))
            finalize(fixture);versions.append(fixture)
        shutil.copytree(versions[0],served)
        portrait_requests=[]
        class Handler(http.server.SimpleHTTPRequestHandler):
            def do_GET(self):
                if '/bop-ui/' in self.path:portrait_requests.append(self.path.split('?')[0])
                super().do_GET()
            def log_message(self,*args):pass
            def end_headers(self):
                self.send_header('Cache-Control','no-store');super().end_headers()
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(served)))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                args = smoke_browser_options()
                browser=p.chromium.launch(**args);context=browser.new_context()
                from playwright.sync_api import Error as BrowserError
                import time
                errors=[]
                def new_page():
                    pg=context.new_page()
                    pg.on('pageerror',lambda e:errors.append(str(e)))
                    pg.on('console',lambda msg:errors.append(msg.text) if msg.type=='error' else None)
                    pg.on('requestfailed',lambda req:errors.append(f'{req.url}: {req.failure}'))
                    return pg
                def snapshot(pg):
                    try:
                        return pg.evaluate("""async()=>{
                          const reg=await navigator.serviceWorker.getRegistration();
                          return {url:location.href,version:window.BOPVersion?.snapshot(),
                            startup:document.getElementById('bop-version-start')?.textContent,
                            engine:window.engineVersion,asset:window.assetVersion,
                            controller:navigator.serviceWorker.controller?.state,
                            active:reg?.active?.state,waiting:reg?.waiting?.state,installing:reg?.installing?.state};
                        }""")
                    except BrowserError as exc:return {'snapshotError':str(exc)}
                def wait_build(pg,tag,phase,seconds=80):
                    # Poll through document replacement and background-tab throttling.
                    # No success unless BOTH the actual scripts and controlling worker match.
                    expected=json.loads((versions[0 if tag=='A' else 1]/'build.json').read_text())['id']
                    deadline=time.monotonic()+seconds;last=None
                    print(f'Version smoke: {phase}, expecting {tag} ({expected})',flush=True)
                    while time.monotonic()<deadline:
                        try:
                            ok=pg.evaluate("""async ([tag,id])=>{
                              if(window.engineVersion!==tag || window.assetVersion!==tag || window.BOPVersion?.installed?.id!==id)return false;
                              const w=navigator.serviceWorker.controller;if(!w)return false;
                              return await new Promise(resolve=>{const c=new MessageChannel();const t=setTimeout(()=>{c.port1.close();resolve(false)},700);c.port1.onmessage=e=>{clearTimeout(t);c.port1.close();resolve(e.data?.id===id)};try{w.postMessage({type:'BOP_BUILD_INFO'},[c.port2])}catch{clearTimeout(t);resolve(false)}});
                            }""",[tag,expected])
                            if ok:print(f'Version smoke: {phase} passed',flush=True);return
                        except BrowserError as exc:last=str(exc)
                        pg.wait_for_timeout(200)
                    raise AssertionError(f'{phase} failed: {snapshot(pg)!r}; browser errors={errors[-12:]!r}; last poll={last!r}')
                page=new_page();url=f'http://127.0.0.1:{server.server_port}/native/'
                page.goto(url,wait_until='domcontentloaded');wait_build(page,'A','cold startup')
                assert len(portrait_requests)==1 and portrait_requests[0].endswith('.bin'),portrait_requests
                page.evaluate("""async()=>{localStorage.setItem('bop-cup-stats-v28','test-history');const c=await caches.open('battle-of-power-assets-v1:/native/');await c.put('/native/asset-blobs/test.bin',new Response('saved-fighter'));}""")
                # Another native tab must block activation. Explicitly foreground the
                # test page before calling refresh so timers are not background-throttled.
                other=new_page();other.goto(url,wait_until='domcontentloaded');wait_build(other,'A','second tab',30)
                page.bring_to_front()
                shutil.copytree(versions[1],served,dirs_exist_ok=True)
                page.on('dialog',lambda d:d.accept())
                page.evaluate('BOPVersion.refresh()')
                assert page.evaluate("BOPVersion.snapshot().status.includes('Another Battle of Power window')"),snapshot(page)
                assert page.evaluate('window.engineVersion')=='A'
                print('Version smoke: other-tab protection passed',flush=True)
                other.close();page.bring_to_front()
                # Exercise startup update after closing the other browsing context.
                # A cache-busting navigation is still handled by the production SW; it
                # is not a bypass of integrity or activation checks.
                page.goto(url+'?bop-test-reopen=1',wait_until='domcontentloaded')
                wait_build(page,'B','automatic A-to-B startup update',105)
                assert page.evaluate("localStorage.getItem('bop-cup-stats-v28')")=='test-history'
                assert page.evaluate("""async()=>{const c=await caches.open('battle-of-power-assets-v1:/native/');return (await c.match('/native/asset-blobs/test.bin')).text();}""")=='saved-fighter'
                context.set_offline(True);page.reload(wait_until='domcontentloaded');wait_build(page,'B','offline fallback',30)
                assert page.evaluate("async()=>Array.from(new Uint8Array(await (await fetch('bop-ui/card0.webp')).arrayBuffer()))")==[66,0]
                assert page.evaluate("async()=>Array.from(new Uint8Array(await (await fetch('bop-ui/card76.webp')).arrayBuffer()))")==[115,97,109,101,76]
                print('Portrait requests during install and update:',portrait_requests,flush=True)
                context.close();browser.close()
        finally:server.shutdown();server.server_close()
    print('Verified real browser startup, two-release update, other-tab protection, saved resources and offline fallback')

def browser_smoke(site, *, run_matches=False):
    expansion_ids, universal_ids = smoke_roster(site)
    version_update_smoke()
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
            args = smoke_browser_options()
            b=p.chromium.launch(**args); context=b.new_context(); page=context.new_page()
            page.set_default_timeout(180000)
            url=f'http://127.0.0.1:{server.server_port}/native/bop-ci-smoke.html'
            js="""async()=>{const a=BOPAssets,m=await a.manifest();const pack=Object.values(m.scriptpacks||{})[0];const scripts=pack?pack.members.slice(0,2).map(x=>m.entries.find(e=>e.sha===x.sha&&e.path.startsWith('chars/'))):[];const entries=[m.entries.find(e=>e.path.endsWith('.bopmenu')),...scripts,m.entries.find(e=>e.path.startsWith('chars/')&&e.path.endsWith('.snd')&&!e.ranges),m.entries.filter(e=>e.ranges).sort((a,b)=>a.rangeBytes-b.rangeBytes)[0],m.entries.find(e=>e.path.startsWith('data/')&&e.bytes>0&&e.bytes<65536)].filter(Boolean);if(!entries.length)throw Error('No game assets');await a.warmEngine();for(const e of entries){const b=await a.readDecoded(e,e.path);if(b.length!==e.raw)throw Error(e.path);a.done(e.path);}const compressed=entries.find(e=>e.method===8&&!e.ranges);if(compressed){let rejected=false;try{await a.decode({...compressed,crc:(compressed.crc+1)>>>0},await a.read(compressed,compressed.path));}catch{rejected=true;}if(!rejected)throw Error('Bad CRC accepted');a.done(compressed.path);}return a.diagnostics().counters;}"""
            # Regression for the V1.3 startup failure: inject two bad transfers
            # (truncated, then exact length but bad digest) into the real browser.
            # The third attempt must fetch and compile the real immutable engine.
            m=json.loads((web/'bop-manifest.json').read_text()); sha=m['engine']['gzipSha']
            gz=(web/'asset-blobs'/(sha+'.bin')).read_bytes(); assert len(gz)>300
            wrong=bytearray(gz);wrong[len(wrong)//2]^=1;attempts=[]
            pattern='**/asset-blobs/'+sha+'.bin'
            def corrupt_twice(route):
                attempts.append(route.request.url)
                if len(attempts)==1:route.fulfill(status=200,content_type='application/octet-stream',body=gz[:-300])
                elif len(attempts)==2:route.fulfill(status=200,content_type='application/octet-stream',body=bytes(wrong))
                else:route.continue_()
            page.route(pattern,corrupt_twice)
            page.goto(url)
            split=next((e for e in m['entries'] if e.get('ranges') and len({x['sha'] for x in e['ranges']})>1),None)
            if split:
                first_piece=split['ranges'][0];other=next(x for x in split['ranges'] if x['sha']!=first_piece['sha'])
                requested=[];retry=[]
                def log_request(request):
                    if '/asset-blobs/' in request.url:requested.append(request.url.split('/')[-1])
                page.on('request',log_request)
                # One isolated range at 2 Mbps, then resume the full archive at normal speed.
                cdp=context.new_cdp_session(page)
                cdp.send('Network.enable');cdp.send('Network.emulateNetworkConditions',{'offline':False,'latency':100,'downloadThroughput':250000,'uploadThroughput':125000})
                page.evaluate("""async p=>{const m=await BOPAssets.manifest(),e=m.entries.find(x=>x.path===p);const b=await BOPAssets.readDecoded(e,p);if(b.length!==e.raw)throw Error('Partial range mismatch');BOPAssets.done(p)}""",first_piece['path'])
                cdp.send('Network.emulateNetworkConditions',{'offline':False,'latency':0,'downloadThroughput':-1,'uploadThroughput':-1})
                assert requested==[first_piece['sha']+'.bin'],requested
                def fail_once(route):
                    retry.append(route.request.url)
                    if len(retry)==1:route.fulfill(status=503,body='Temporary test failure')
                    else:route.continue_()
                block_pattern='**/asset-blobs/'+other['sha']+'.bin';page.route(block_pattern,fail_once)
                page.evaluate("""async p=>{const m=await BOPAssets.manifest(),e=m.entries.find(x=>x.path===p);const b=await BOPAssets.readDecoded(e,p);if(b.length!==e.raw)throw Error('Full archive mismatch');BOPAssets.done(p)}""",split['path'])
                page.unroute(block_pattern,fail_once);assert len(retry)==2,retry
                assert requested.count(first_piece['sha']+'.bin')==1,requested
                assert split['sha']+'.bin' not in requested,requested
                page.remove_listener('request',log_request)
                print('Chromium 2 Mbps single-range, partial retry and saved-block reuse passed')
            first=page.evaluate(js)
            assert len(attempts)==3,attempts
            print('Engine transfer recovery passed: truncated data, wrong hash, verified retry')
            page.unroute(pattern,corrupt_twice)
            page.reload(); second=page.evaluate(js)
            assert first['network']>0 and second['network']==0,(first,second)
            print('Chromium cache smoke passed; first transfer',first['network'],'second transfer',second['network'],'decoded',second['decoded'])
            # Verify cached WebGL state on a real browser when software WebGL2 is available.
            gpu=page.evaluate("""()=>{const c=document.createElement('canvas');BOPAssets.installGpuStateCache(c);const g=c.getContext('webgl2');if(!g)return {available:false};const t=g.createTexture(),u=g.createTexture();g.activeTexture(g.TEXTURE0);g.bindTexture(g.TEXTURE_2D,t);g.bindTexture(g.TEXTURE_2D,t);if(g.getParameter(g.TEXTURE_BINDING_2D)!==t)throw Error('Texture binding mismatch');g.activeTexture(g.TEXTURE1);g.bindTexture(g.TEXTURE_2D,u);g.activeTexture(g.TEXTURE0);g.bindTexture(g.TEXTURE_2D,t);if(g.getParameter(g.TEXTURE_BINDING_2D)!==t)throw Error('Texture unit mismatch');g.deleteTexture(t);g.bindTexture(g.TEXTURE_2D,null);if(g.getParameter(g.TEXTURE_BINDING_2D)!==null||g.getError()!==g.NO_ERROR)throw Error('Texture deletion mismatch');return {available:true,...BOPAssets.diagnostics().gpuState};}""")
            print('WebGL state smoke:',gpu)
            # Test browser Cup protocol without claiming native combat has been simulated.
            page.evaluate("""async()=>{const ui=BOPCupUI;ui('setup','0\\tLuffy\\n1\\tZoro\\n2\\tKaido');const panel=document.querySelector('#bop-cup-ui');const find=t=>[...panel.querySelectorAll('button')].find(b=>b.textContent===t);if(!find('Start Battle of Power Cup').disabled)throw Error('Cup accepts empty roster');if([...panel.querySelectorAll('label')].some(x=>x.textContent.includes('CPU level')))throw Error('CPU selector still visible');const select=label=>[...panel.querySelectorAll('label')].find(l=>l.textContent.startsWith(label))?.querySelector('select');const format=select('Format'),timer=select('Round timer');if(!format||!timer||format.value!=='1'||timer.value!=='240')throw Error('Cup defaults mismatch');if([...format.options].map(o=>o.value).sort().join(',')!=='1,2,3'||[...timer.options].map(o=>Number(o.value)).sort((a,b)=>a-b).join(',')!=='60,99,120,240')throw Error('Cup options missing');format.value='3';timer.value='60';find('Select all').click();find('Start Battle of Power Cup').click();const customCommand=ui('poll');if(customCommand!=='start|3|60|8|random|0,1,2')throw Error('Cup custom command mismatch: '+customCommand);ui('setup','0\\tLuffy\\n1\\tZoro\\n2\\tKaido');find('Select all').click();find('Start Battle of Power Cup').click();const defaultCommand=ui('poll');if(defaultCommand!=='start|1|240|8|random|0,1,2')throw Error('Cup default command mismatch: '+defaultCommand);ui('begin','0,1,2');ui('round','1|B,0;M,1,2');ui('match','1,1,2,1,2,1');if(!panel.querySelector('.cup-tile.active'))throw Error('Active matchup missing');find('Hold bracket').click();if(ui('poll')!=='hold')throw Error('Bracket hold failed');find('Resume tournament').click();if(ui('poll')!=='')throw Error('Bracket resume failed');ui('fight');if(!panel.hidden)throw Error('Cup blocks combat');const menu=document.querySelector('#bop-match-menu');menu.click();const exit=document.querySelector('#bop-battle-exit');if(!exit||!exit.getClientRects().length)throw Error('CPU battle exit missing');exit.click();document.querySelector('#bop-dialog [data-dialog-cancel]').click();await new Promise(r=>setTimeout(r,0));if(ui('battleExitPoll')!=='')throw Error('Cancelled exit sent command');menu.click();exit.click();document.querySelector('#bop-dialog [data-dialog-confirm]').click();await new Promise(r=>setTimeout(r,0));if(ui('battleExitPoll')!=='exit'||ui('battleExitPoll')!=='')throw Error('CPU exit command mismatch');ui('recover','Test interruption');if(panel.hidden||!panel.querySelector('.cup-board'))throw Error('Cup recovery lost bracket');find('Retry same match').click();if(ui('poll')!=='retry')throw Error('Cup retry command mismatch');ui('fight');ui('result','1,1,2,2,1,2');ui('round','2|M,0,2');ui('result','2,0,2,0,2,2');ui('champion','0');if(!panel.textContent.includes('Luffy')||!panel.textContent.includes('champion'))throw Error('Cup champion missing');if(!panel.querySelector('.cup-champion')||panel.querySelectorAll('.cup-line').length<1)throw Error('Connected Cup bracket missing');find('Battle intelligence').click();if(!panel.textContent.includes('2 decisive matches')||!panel.textContent.includes('1 completed cups'))throw Error('Cup history missing');find('Back').click();find('Return to menu').click();if(ui('poll')!=='cancel')throw Error('Cup exit mismatch');ui('close');}""")
            print('Cup browser UI protocol passed')
            # Exercise the shipped DOM and bridge commands, not a simulated combat result.
            smoke_home_commands(page)
            page.evaluate(r"""async()=>{const ui=BOPCupUI,r='0\tLuffy\tOne Piece\tluffy\n1\tNaruto\tNaruto\tnaruto';ui('homeOpen',r);ui('homeBattleStart','training');const p=document.querySelector('#bop-touch-pad');if(!p||p.hidden)throw Error('Training controls missing');if(!document.querySelector('#bop-match-menu')||document.querySelector('#bop-match-menu').hidden)throw Error('Training exit missing');ui('homeBattleEnd','interrupted');ui('homeOpen',r);ui('homeBattleStart','watch');if(p.hidden)throw Error('Spectator controls missing');ui('homeBattleEnd','completed');ui('homeOpen',r);ui('fight');if(p.hidden)throw Error('Competition controls missing');ui('close');ui('homeOpen',r);const f=[...document.querySelectorAll('#bop-cup-ui button')].find(x=>x.getAttribute('aria-label')==='Spectate');f.click();const q=document.querySelector('#bop-cup-ui');for(const n of ['Luffy','Naruto','More options'])[...q.querySelectorAll('button')].find(x=>x.getAttribute('aria-label')===n||x.textContent===n).click();const trigger=[...q.querySelectorAll('.bop-option-trigger')].find(x=>x.getAttribute('aria-label')==='Round timer');trigger.click();const dialog=document.querySelector('#bop-dialog');if(dialog.hidden)throw Error('Themed picker missing');[...dialog.querySelectorAll('button')].find(x=>x.textContent==='120 seconds').click();await new Promise(r=>setTimeout(r,0));if(!trigger.textContent.includes('120'))throw Error('Themed picker did not update value');ui('homeOpen',r);}""")
            print('Arena navigation, player controls and themed option picker passed')
            print('Responsive home and quick-selection browser protocol passed')
            context.close(); b.close()
            if not run_matches:
                # The CI path ends at the roster on every trigger, including scheduled runs.
                browser_navigation_smoke(p, args, server.server_port, group='menus')
                return
        bopbuild_navigation(args, server.server_port, expansion_ids, universal_ids)
    finally:
        server.shutdown();server.server_close();fixture.unlink(missing_ok=True)


NAV_MORE_OPTIONS = 'More options'
NAV_APPLY_OPTIONS = 'Apply options'
NAV_DOWNLOAD = 'Download'
NAVIGATION_CALLS = 'window.__bopNavSmoke.calls'
WATCH_BATTLE = 'Watch battle'


def smoke_home_commands(page):
    roster = '0\tLuffy\tOne Piece\tluffy\n1\tNaruto\tNaruto\tnaruto'

    def watch_battle(expected):
        # The native loop polls once per frame while selected art loads (up to 8s).
        # homePoll consumes the command, so compare the first response outside the poll.
        page.get_by_role('button', name=WATCH_BATTLE, exact=True).click()
        command = page.wait_for_function("() => BOPCupUI('homePoll')", timeout=15000).json_value()
        if command != expected:
            raise AssertionError(f'Expected battle command {expected!r}, got {command!r}')
        if not page.locator('#bop-cup-ui').evaluate('panel => panel.hidden'):
            raise AssertionError('Battle launch left the home menu open')

    page.evaluate("""roster => {
        const ui = BOPCupUI;
        if (ui('homeOpen', roster) !== 'ok') throw Error('Home bridge missing');
        const p = document.querySelector('#bop-cup-ui');
        const find = t => [...p.querySelectorAll('button')].find(b => b.getAttribute('aria-label') === t || b.textContent === t);
        if (p.querySelectorAll('.home-tile').length !== 5 || p.querySelector('.home-tile img')) throw Error('Unexpected home tiles');
        find('Spectate').click();
        if (!find('Watch battle').disabled) throw Error('Empty quick battle accepted');
        find('Luffy').click();
        if (ui('homePoll') !== '' || !find('Watch battle').disabled) throw Error('First tap launched prematurely');
        find('Naruto').click();
        if (ui('homePoll') !== '' || find('Watch battle').disabled) throw Error('Second tap must only confirm selection');
        find('Edit Fighter 01').click();
        find('Naruto').click();
        if (find('Watch battle').disabled) throw Error('Changing one slot cleared the other');
        find('Luffy').click();
    }""", roster)
    watch_battle('quick|watch|0|1')

    page.evaluate("""roster => {
        const ui = BOPCupUI;
        const p = document.querySelector('#bop-cup-ui');
        const find = t => [...p.querySelectorAll('button')].find(b => b.getAttribute('aria-label') === t || b.textContent === t);
        ui('homeOpen', roster);
        find('Competitions').click();
        if (ui('homePoll') !== 'randomtest') throw Error('Competition dispatch mismatch');
        ui('homeOpen', roster);
        if (find('Classic menu') || find('Classic screen')) throw Error('Classic menu still visible');
        find('Spectate').click();
        find('Luffy').click();
        find('Naruto').click();
        find('More options').click();
        if (!p.textContent.includes('Luffy') || !p.textContent.includes('Naruto')) throw Error('Options lost fighters');
        const timer = [...p.querySelectorAll('label')].find(l => l.textContent.startsWith('Round timer')).querySelector('select');
        timer.value = '60';
        timer.dispatchEvent(new Event('change'));
        find('Apply options').click();
        if (find('Watch battle').disabled) throw Error('Options cleared selection');
    }""", roster)
    watch_battle('match|watch|single|0|1|0|60|0|0|0')
    page.evaluate("BOPCupUI('homeClose')")


def browser_navigation_smoke(playwright, args, port, expansion_ids=(), universal_ids=(), group='all', match_plan=None):
    """Real WASM gate: browser clicks, actual native render/start and actual native exit.
    Never synthesize a native readiness event. Local HTTP uses the restored, verified assets.
    """
    import time
    launch_args=dict(args)
    launch_args['args']=list(args.get('args',[]))+['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader','--disable-dev-shm-usage','--disable-background-timer-throttling','--disable-renderer-backgrounding','--disable-backgrounding-occluded-windows']
    browser=playwright.chromium.launch(**launch_args)
    context=browser.new_context(viewport={'width':900,'height':580},has_touch=True,device_scale_factor=1)
    page=context.new_page();page.set_default_timeout(180000)
    messages=[]
    page.on('pageerror',lambda e: messages.append('pageerror: '+str(e)))
    def navigation_console(message):
        if message.text.startswith('BOPCI MATCH PROGRESS '):
            print(message.text,flush=True)
        elif message.type in ('error','warning'):
            messages.append(message.type+': '+message.text)
    page.on('console',navigation_console)
    try:
        page.goto(f'http://127.0.0.1:{port}/native/index.html',wait_until='domcontentloaded',timeout=180000)
        # Some upstream builds present a start overlay before boot; do not use synthetic native events.
        deadline=time.monotonic()+180
        while not page.get_by_role('button',name='Training',exact=True).is_visible():
            if time.monotonic()>deadline: raise RuntimeError('Native arena did not boot')
            for name in ('Start game','Start Game','Play','Tap to start','Start'):
                candidate=page.get_by_role('button',name=name,exact=True)
                if candidate.count()==1 and candidate.is_visible():
                    candidate.click(timeout=3000);break
            page.wait_for_timeout(500)
        if group=='menus':
            requests=page.evaluate("performance.getEntriesByType('resource').map(e=>e.name)")
            assert not any(url.endswith(('/main.js','/bop-manifest.json')) or '/asset-blobs/' in url for url in requests),requests
        # Record native callbacks in addition to the UI's normal behaviour.
        page.evaluate("""()=>{const ui=window.BOPCupUI,ev=window.BOP29Event;window.__bopNavSmoke={calls:[],events:[]};window.BOPCupUI=(a,b)=>{if(a==='homePoll'){const cmd=ui(a,b);if(cmd)window.__bopNavSmoke.calls.push(['command',cmd]);return cmd;}if(['nativeMatchReady','homeBattleStart','homeBattleEnd','homeRejected','recover','homeOpen'].includes(a))window.__bopNavSmoke.calls.push([a,b]);return ui(a,b);};window.BOP29Event=(k,n,s,v)=>{if(['nativeRules','nativeControllers','nativeStage','heartbeat','nativeIntroTap','flightState','flightTime','flightAnim','flightElem','flightOwn','opponentDamage','foreignLock','heldAnimation','stateCycle','stateLoopLimit','invalidProjectile','expansionRecovery','flightLife','flightLifeMax','flightPower','flightPause','flightHelpers','attackTicks','special','super','form','counter','mobility','charge','eligibleRoute','persistentForm','damageWindow'].includes(k)){const l=window.__bopNavSmoke.events;l.push([k,n,s,v]);if(l.length>16000)l.shift();}return ev(k,n,s,v);};}""")
        def btn(name): return page.get_by_role('button',name=name,exact=True)
        def pick_two():
            cards=page.locator('#bop-cup-ui .home-pick')
            cards.first.wait_for(state='visible')
            # Use the same two real characters repeatedly to keep the gate efficient.
            preferred=[page.get_by_role('button',name=n,exact=True) for n in ('Pain','Dracule Mihawk')]
            assert cards.count()>=2,'Real roster has fewer than two fighters'
            choices=preferred if all(x.count()==1 for x in preferred) else [cards.nth(0),cards.nth(1)]
            for card in choices:
                card.click()
                if btn(NAV_DOWNLOAD).is_visible() or 'needs-download' in card.get_attribute('class'):
                    btn(NAV_DOWNLOAD).click(timeout=30000)
                page.wait_for_function("el=>el.isConnected&&!el.classList.contains('needs-download')",arg=card.element_handle(),timeout=120000)
        if group == 'menus':
            # Exercise the real WASM and roster. Only the explicit local smoke
            # command can continue into training, spectator, fight or cup rounds.
            for mode, launch in [('Training', 'Start training'), ('Spectate', WATCH_BATTLE), ('Fight', 'Start fight')]:
                btn(mode).click()
                if mode=='Training':
                    cards=page.locator('#bop-cup-ui .home-pick')
                    cards.first.click()
                    btn(NAV_DOWNLOAD).wait_for(timeout=30000)
                    btn('Cancel').click()
                    assert 'needs-download' in cards.first.get_attribute('class')
                    assert btn(launch).is_disabled()
                pick_two()
                if mode=='Training':
                    btn(NAV_MORE_OPTIONS).click()
                    btn(NAV_APPLY_OPTIONS).click(timeout=180000)
                assert btn(launch).is_enabled(), mode
                btn('Back').click()
                btn('Training').wait_for(state='visible', timeout=30000)
            calls = page.evaluate(NAVIGATION_CALLS)
            assert not any(c[0] in ('command', 'homeBattleStart', 'nativeMatchReady') for c in calls), calls
            print('Native startup, roster selection and return to home passed without starting a match', flush=True)
            return

        def select_first_stage():
            option=page.locator('#bop-dialog .bop-option').nth(1)
            option.click()
            page.wait_for_function("""()=>document.querySelector('#bop-dialog:not([hidden]) [data-dialog-confirm]')
                ||Number(document.querySelector('.bop-option-trigger[aria-label=Arena]').previousElementSibling.value)>0""")
            if btn(NAV_DOWNLOAD).is_visible():btn(NAV_DOWNLOAD).click()
            page.wait_for_function("()=>Number(document.querySelector('.bop-option-trigger[aria-label=Arena]').previousElementSibling.value)>0",timeout=90000)
        def reset_trace(): page.evaluate('()=>{window.__bopNavSmoke.calls=[];window.__bopNavSmoke.events=[];delete window.__bopNavSmoke.matchWatch;}')
        def wait_native(mode,expected_ai,wins=None,seconds=None,stage_id=None,skip_intro_input=True):
            page.wait_for_function("""()=>window.__bopNavSmoke.calls.some(x=>x[0]==='nativeMatchReady'||x[0]==='homeRejected')""",timeout=180000)
            trace=page.evaluate('window.__bopNavSmoke')
            errors=[x for x in trace['calls'] if x[0]=='homeRejected']
            assert not errors,(mode,trace['calls'])
            assert any(x[0]=='nativeMatchReady' for x in trace['calls']),trace
            page.wait_for_function("""()=>window.__bopNavSmoke.events.some(x=>x[0]==='nativeControllers')""",timeout=30000)
            trace=page.evaluate('window.__bopNavSmoke')
            actual=next(x for x in trace['events'] if x[0]=='nativeControllers')
            assert all(want is None or (value>0)==want for value,want in zip(actual[2:4],expected_ai)),(mode,actual)
            if mode=='training':assert actual[1]=='training',actual
            rule=next(x for x in trace['events'] if x[0]=='nativeRules')
            if mode=='training':assert rule[2]==0 and rule[3]<0,(mode,rule)
            if wins is not None:assert rule[2]==wins,(mode,rule)
            if seconds is not None or stage_id is not None:
                page.wait_for_function("window.__bopNavSmoke.events.some(x=>x[0]==='nativeStage')",timeout=30000)
                stage=next(x for x in page.evaluate('window.__bopNavSmoke.events') if x[0]=='nativeStage')
                if seconds is not None:assert seconds*stage[3]<=rule[3]<(seconds+1)*stage[3],(mode,rule,stage)
                if stage_id is not None:assert stage[2]==stage_id,(mode,stage,stage_id)
            page.locator('#bop-touch-pad').wait_for(state='visible',timeout=30000)
            assert page.locator('#bop-touch-pad').count()==1, 'Duplicate Battle of Power pad'
            assert page.locator('#ikemen-touch').count()==0, 'Upstream duplicate touch overlay mounted'
            assert page.evaluate("typeof window.__ikemenTouch === 'undefined'"), 'Upstream touch listeners loaded'
            assert page.locator('#bop-touch-pad .bop-dpad').count()==1, 'Duplicate movement pad'
            assert page.locator('#bop-touch-pad button').count()==7, 'Unexpected battle button count'
            page.locator('#bop-match-menu').wait_for(state='visible',timeout=30000)
            assert not page.locator('#bop-battle-exit').is_visible()
            # Touch attack button during intro, then wait for a real active-round heartbeat.
            key=page.locator('#bop-touch-pad button[aria-label="A"]')
            page.locator('#bop-transition').wait_for(state='hidden',timeout=30000)
            if skip_intro_input:key.click(timeout=30000)
            page.wait_for_function("""()=>window.__bopNavSmoke.events.some(x=>x[0]==='heartbeat'&&x[2]===2)""",timeout=180000 if skip_intro_input else 45000)
        def exit_to_home():
            page.locator('#bop-match-menu').click(timeout=30000)
            page.locator('#bop-battle-exit').click(timeout=30000)
            page.locator('#bop-dialog [data-dialog-confirm]').click(timeout=30000)
            # A reload or UI-only reset does not pass: native end callback and home return must occur.
            page.wait_for_function("""()=>window.__bopNavSmoke.calls.some(x=>x[0]==='homeBattleEnd'&&x[1]==='interrupted')""",timeout=30000)
            btn('Training').wait_for(state='visible',timeout=30000)
            trace=page.evaluate(NAVIGATION_CALLS)
            assert sum(x[0]=='homeBattleStart' for x in trace)==1,trace
            assert sum(x[0]=='nativeMatchReady' for x in trace)==1,trace
        modes=[('Training','Start training',[False,None],False),('Spectate',WATCH_BATTLE,[True,True],False),('Spectate',WATCH_BATTLE,[True,True],True),('Fight','Start fight',[False,True],False)]
        for mode,launch,ai,custom in (modes[:1] if group in ('universal','expansion','extended') else modes):
            print('REAL WASM navigation testing:',mode,'custom' if custom else 'default',flush=True)
            reset_trace();btn(mode).click();pick_two();stage_id=None
            if custom:
                btn(NAV_MORE_OPTIONS).click()
                for field,value in [('Round timer','60 seconds'),('Rounds to win','1 win')]:
                    page.locator('.bop-option-trigger[aria-label="'+field+'"]').click();page.locator('#bop-dialog').get_by_role('button',name=value,exact=True).click()
                stage=page.locator('.bop-option-trigger[aria-label="Arena"]');stage.click();choices=page.locator('#bop-dialog .bop-option');assert choices.count()>1,'No native selectable arena'
                select_first_stage()
                stage_id=page.evaluate("()=>Number([...document.querySelectorAll('#bop-cup-ui select')].find(s=>s.parentElement.textContent.startsWith('Arena')).value)")
                assert stage_id>0,stage_id
                btn(NAV_APPLY_OPTIONS).click()
            btn(launch).click()
            if mode=='Training':
                page.wait_for_function("""()=>document.querySelector('#bop-dialog:not([hidden]) [data-dialog-confirm]')
                  ||window.__bopNavSmoke.calls.some(x=>x[0]==='command')""",timeout=180000)
                if btn(NAV_DOWNLOAD).is_visible():btn(NAV_DOWNLOAD).click()
            wait_native(mode.lower(),ai,1 if custom else None,60 if custom else None,stage_id);exit_to_home()
            print('REAL WASM navigation passed:',mode,'custom' if custom else 'default',flush=True)
        # Reproduce the actual reported stall: do not touch any attack button.
        if group in ('all','navigation') and 'akuma' in universal_ids and 'sagat' in universal_ids:
            rows=next((x[1] for x in reversed(page.evaluate(NAVIGATION_CALLS)) if x[0]=='homeOpen'),None)
            bykey={f[3]:f[0] for row in rows.splitlines() if len(f:=row.split('\t'))>=4}
            reset_trace();btn('Spectate').click()
            for fighter in ('akuma','sagat'):page.locator('#bop-cup-ui .home-pick[data-id="'+bykey[fighter]+'"]').click()
            btn(WATCH_BATTLE).click();wait_native('watch',[True,True],skip_intro_input=False)
            exit_to_home();print('AKUMA INTRO QUALIFIED: active round without input',flush=True)
        # Each expansion fighter must load in a real CPU battle before publishing.
        # Read the actual native home roster; use stable IDs rather than display-name guesses.
        for offset in range(0,len(expansion_ids) if group in ('all','base','expansion') else 0,2):
            rows=next((x[1] for x in reversed(page.evaluate(NAVIGATION_CALLS)) if x[0]=='homeOpen'),None)
            if not rows:raise RuntimeError('Expansion smoke: native roster callback missing')
            bykey={fields[3]:fields[0] for row in rows.splitlines() if len(fields:=row.split('\t'))>=4}
            missing=set(expansion_ids)-set(bykey)
            if missing:raise RuntimeError('Expansion smoke: missing selectable fighters '+str(sorted(missing)))
            pair=list(expansion_ids[offset:offset+2])
            if len(pair)==1:
                pair.append(next(k for k in ('pain','mihawk','luffy') if k in bykey and k!=pair[0]))
            print('REAL WASM expansion testing:',pair,flush=True)
            reset_trace();btn('Spectate').click()
            for key in pair:
                page.locator('#bop-cup-ui .home-pick[data-id="'+bykey[key]+'"]').click()
            btn(WATCH_BATTLE).click();wait_native('watch',[True,True])
            exit_to_home()
            print('REAL WASM expansion passed:',pair,flush=True)
        # Universal qualification: run each imported fighter against a known baseline
        # with an actual bounded match, not an artificial native-ready signal.
        qualifications={}
        planned=bopci_match_plan(universal_ids) if match_plan is None else match_plan
        for key,requested_opponent in (planned if group in ('all','universal') else []):
            rows=next((x[1] for x in reversed(page.evaluate(NAVIGATION_CALLS)) if x[0]=='homeOpen'),None)
            if not rows:raise RuntimeError('Universal qualification: missing native roster')
            bykey={f[3]:f[0] for row in rows.splitlines() if len(f:=row.split('\t'))>=4}
            assert key in bykey,'Universal qualification: missing '+key
            opponent=requested_opponent or next(k for k in ('zoro','pain','mihawk','luffy') if k in bykey and k!=key)
            print('UNIVERSAL MATCH START:',key,'vs',opponent,flush=True)
            reset_trace();btn('Spectate').click()
            for fighter in (key,opponent):page.locator('#bop-cup-ui .home-pick[data-id="'+bykey[fighter]+'"]').click()
            btn(NAV_MORE_OPTIONS).click()
            for field,value in [('Round timer','120 seconds'),('Rounds to win','1 win')]:
                page.locator('.bop-option-trigger[aria-label="'+field+'"]').click();page.locator('#bop-dialog').get_by_role('button',name=value,exact=True).click()
            btn(NAV_APPLY_OPTIONS).click();btn(WATCH_BATTLE).click();wait_native('watch',[True,True],1,120)
            # Real native match-end callback is mandatory; no manual exit passes.
            bopci_wait_match(page,key+' vs '+opponent)
            trace=page.evaluate('window.__bopNavSmoke');events=trace['events'];result=next(x[1] for x in trace['calls'] if x[0]=='homeBattleEnd')
            assert result in ('completed','draw'),(key,result)
            qualification_key=key+' vs '+opponent if requested_opponent else key
            qualifications[qualification_key]=bop50_match_result(key,events,result)
            for side in (1,2):
                maxima={v for e,_,p,v in events if e=='flightLifeMax' and p==side}
                if maxima!={BOP_ROSTER_HP}:raise ValueError(f'{qualification_key}: side {side} native max HP {maxima}, expected {BOP_ROSTER_HP}')
            if key in BOP_BEN_KEYS or opponent in BOP_BEN_KEYS:
                qualifications[qualification_key]['omnitrixObservation']=bopben_watch_samples(key,opponent,events)
            if key in BOP_BEN_KEYS:
                qualifications[qualification_key]['balanceObservation']=bopben_sample_check(key,events)
            btn('Training').wait_for(state='visible',timeout=30000)
            print('UNIVERSAL MATCH QUALIFIED:',qualification_key,json.dumps(qualifications[qualification_key]),flush=True)
        if qualifications:print('UNIVERSAL QUALIFICATION SUMMARY:',json.dumps(qualifications),flush=True)
        # Run the reported Shanks/Fujitora matchup for a longer interval.
        # Existing smoke still checks all 29 navigation paths; this is a targeted native combat regression.
        if group in ('all','base','extended') and {'shanks','fujitora'} <= set(expansion_ids):
            rows=next((x[1] for x in reversed(page.evaluate(NAVIGATION_CALLS)) if x[0]=='homeOpen'),None)
            if not rows:raise RuntimeError('Extended smoke: native roster callback missing')
            bykey={fields[3]:fields[0] for row in rows.splitlines() if len(fields:=row.split('\t'))>=4}
            assert {'shanks','fujitora'} <= set(bykey), 'Extended smoke: missing fighters'
            reset_trace();btn('Spectate').click()
            for key in ('fujitora','shanks'):
                page.locator('#bop-cup-ui .home-pick[data-id=\"'+bykey[key]+'\"]').click()
            btn(WATCH_BATTLE).click();wait_native('watch',[True,True])
            page.wait_for_function("()=>window.__bopNavSmoke.events.some(x=>x[0]==='heartbeat' && x[2]===2 && x[3]>=2200) || window.__bopNavSmoke.calls.some(x=>x[0]==='homeBattleEnd')",timeout=180000)
            # A foreign-bank 410 is never a valid sustained Fujitora counter.
            # Flight pairs are emitted together each 90 rendered frames.
            events=page.evaluate('window.__bopNavSmoke.events');last_state={};foreign_run={1:0,2:0}
            for event,_,side,value in events:
                if event=='flightState':last_state[side]=value
                elif event=='flightOwn' and side==1:
                    foreign_run[side]=foreign_run[side]+1 if value==0 and last_state.get(side)==410 else 0
                    assert foreign_run[side]<4,'Fujitora foreign-bank state 410 persisted for four flight snapshots'
            if not page.evaluate("()=>window.__bopNavSmoke.calls.some(x=>x[0]==='homeBattleEnd')"):exit_to_home()
            else:btn('Training').wait_for(state='visible',timeout=30000)
            print('REAL WASM extended Shanks/Fujitora matchup completed',flush=True)
        if group in ('all','base','navigation'):
            # Test a genuine Cup launch/exit without awarding a winner, preserving the recovery flow.
            reset_trace();btn('Competitions').click();page.get_by_role('button',name='Start Battle of Power Cup',exact=True).wait_for(state='visible')
            # Cup has an explicit Select all control; use two cards only for the validation fixture.
            page.get_by_role('button',name='Clear',exact=True).click()
            cards=page.locator('#bop-cup-ui .arena-fighter');assert cards.count()>=2;cards.nth(0).click();cards.nth(1).click()
            page.locator('.bop-option-trigger[aria-label="Arena"]').click()
            select_first_stage()
            stage_id=int(page.locator('.competition-arena select').input_value())
            assert stage_id>0
            btn('Start Battle of Power Cup').click();wait_native('cup',[True,True],1,240,stage_id)
            page.locator('#bop-match-menu').click(timeout=30000)
            page.locator('#bop-battle-exit').click();page.locator('#bop-dialog [data-dialog-confirm]').click()
            page.wait_for_function("""()=>window.__bopNavSmoke.calls.some(x=>x[0]==='recover')""",timeout=30000)
            page.get_by_role('button',name='Retry same match',exact=True).wait_for(state='visible',timeout=30000)
            print('REAL WASM navigation passed: Cup interruption and recovery',flush=True)
    except Exception:
        try:print('Native navigation trace (tail):',page.evaluate('()=>{const t=window.__bopNavSmoke;return t?{calls:t.calls.slice(-20),events:t.events.slice(-120)}:null}'),flush=True)
        except Exception:pass
        print('Native navigation browser messages:',messages[-30:],flush=True)
        raise
    finally:
        context.close();browser.close()

# V2.0: lossless build-time conversion of isolated indexed PNG payloads.
import io

def fast_indexed_archive(data):
    from PIL import Image
    report={'converted':0,'pixels':0,'payloadSaved':0}
    if len(data)<512 or data[:12]!=b'ElecbyteSpr\0' or data[15]!=2:return data,report
    so,count,po,pc,lo,ll,to,tl=struct.unpack_from('<8I',data,36)
    if not 0<count<=100000 or pc>100000 or so+28*count>len(data) or po+16*pc>len(data):return data,report
    spans=[(0,512,-1),(so,so+28*count,-1),(po,po+16*pc,-1)];rows=[]
    for i in range(pc):
        off,size=struct.unpack_from('<II',data,po+16*i+8)
        if size:spans.append((lo+off,lo+off+size,-1))
    for i in range(count):
        pos=so+28*i;g,n,w,h,x,y,link,fmt,depth,off,size,pal,flags=struct.unpack_from('<7HBBIIHH',data,pos)
        start=(to if flags&1 else lo)+off;rows.append((pos,w,h,fmt,depth,start,size))
        if size:spans.append((start,start+size,i))
    if any(a<0 or b>len(data) or a>b for a,b,_ in spans):return data,report
    # Do not alter any overlapping payloads, including palette data.
    bad=set();end=-1;prev=-1
    for a,b,i in sorted(spans):
        if a<end:bad.update((i,prev))
        if b>end:end,prev=b,i
    out=bytearray(data)
    for i,(pos,w,h,fmt,depth,start,size) in enumerate(rows):
        if i in bad or fmt!=10 or depth!=8 or not 0<w*h<=16*1024**2 or size<37:continue
        png=data[start+4:start+size]
        if png[:8]!=b'\x89PNG\r\n\x1a\n' or png[24:26]!=b'\x08\x03' or png[28]!=0:continue
        try:
            with Image.open(io.BytesIO(png)) as im:
                if im.mode!='P' or im.size!=(w,h):continue
                im.load();raw=im.tobytes()
            if len(raw)!=w*h:continue
            encoded=b'BOP2'+zlib.compress(raw,6)
            if len(encoded)>size:continue
            if zlib.decompress(encoded[4:])!=raw:raise ValueError('Pixel verification failed')
        except (OSError,ValueError,zlib.error):continue
        out[start:start+size]=encoded+b'\0'*(size-len(encoded));out[pos+14]=20;struct.pack_into('<I',out,pos+20,len(encoded))
        report['converted']+=1;report['pixels']+=len(raw);report['payloadSaved']+=size-len(encoded)
    return (bytes(out) if report['converted'] else data),report

GO_FAST_INDEX=r'''package main
import("bytes";"compress/zlib";"container/list";"crypto/sha256";"encoding/binary";"fmt";"io";"sync")
// One fixed-width read instead of a separate binary.Read call for each field.
func bopHeaderV1(s *Sprite,r io.Reader,ofs,size *uint32,link *uint16)error{
 var b [18]byte;if _,err:=io.ReadFull(r,b[:]);err!=nil{return err};u:=binary.LittleEndian
 *ofs=u.Uint32(b[:]);*size=u.Uint32(b[4:]);s.Offset[0]=int16(u.Uint16(b[8:]));s.Offset[1]=int16(u.Uint16(b[10:]));s.Group=u.Uint16(b[12:]);s.Number=u.Uint16(b[14:]);*link=u.Uint16(b[16:]);return nil
}
func bopHeaderV2(s *Sprite,r io.Reader,ofs,size *uint32,lofs,tofs uint32,link *uint16)error{
 var b [28]byte;if _,err:=io.ReadFull(r,b[:]);err!=nil{return err};u:=binary.LittleEndian
 s.Group=u.Uint16(b[:]);s.Number=u.Uint16(b[2:]);s.Size[0]=u.Uint16(b[4:]);s.Size[1]=u.Uint16(b[6:]);s.Offset[0]=int16(u.Uint16(b[8:]));s.Offset[1]=int16(u.Uint16(b[10:]));*link=u.Uint16(b[12:]);s.rle=-int(b[14]);s.coldepth=b[15];*ofs=u.Uint32(b[16:]);*size=u.Uint32(b[20:]);s.palidx=int(u.Uint16(b[24:]));if u.Uint16(b[26:])&1==0{*ofs+=lofs}else{*ofs+=tofs};return nil
}
type bopFastKey struct {w,h uint16; sum [32]byte; encoded bool}
type bopFastEntry struct {key bopFastKey; tex Texture; size int}
var bopFastMu sync.Mutex
var bopFastList=list.New()
var bopFastMap=map[bopFastKey]*list.Element{}
var bopFastBytes int
const bopFastLimit=48*1024*1024
const bopFastCount=1024
func bopFastFind(k bopFastKey) Texture {bopFastMu.Lock();defer bopFastMu.Unlock();if e:=bopFastMap[k];e!=nil{bopFastList.MoveToFront(e);return e.Value.(bopFastEntry).tex};return nil}
func bopFastInsert(k bopFastKey,t Texture,n int){
 if n<=0||n>256*1024{return};bopFastMu.Lock();defer bopFastMu.Unlock()
 if e:=bopFastMap[k];e!=nil{bopFastList.MoveToFront(e);return}
 for bopFastBytes+n>bopFastLimit||bopFastList.Len()>=bopFastCount{e:=bopFastList.Back();old:=e.Value.(bopFastEntry);delete(bopFastMap,old.key);bopFastList.Remove(e);bopFastBytes-=old.size}
 bopFastMap[k]=bopFastList.PushFront(bopFastEntry{k,t,n});bopFastBytes+=n
}
// Each read owns its inflater until Close; Reset reuses only closed decoders.
var bopInflaters sync.Pool
func bopDecodeIndexed(data []byte,n int)([]byte,error){
 if n<=0||n>16*1024*1024||len(data)<6{return nil,fmt.Errorf("invalid indexed sprite")}
 return bopInflateInto(data,make([]byte,n))
}
func bopInflateInto(data,p []byte)([]byte,error){
 var z io.ReadCloser;var err error
 if old:=bopInflaters.Get();old!=nil{z=old.(io.ReadCloser);err=z.(zlib.Resetter).Reset(bytes.NewReader(data),nil)}else{z,err=zlib.NewReader(bytes.NewReader(data))};if err!=nil{return nil,err}
 defer func(){z.Close();bopInflaters.Put(z)}()
 if _,err=io.ReadFull(z,p);err!=nil{return nil,err};var tail [1]byte
 if m,e:=z.Read(tail[:]);m!=0||e!=io.EOF{return nil,fmt.Errorf("invalid indexed sprite length/checksum")};return p,nil
}
// Existing PCX/RLE and nonconverted PNG data still follow native decoding.
// Reuse only small immutable index textures, never mutable palette textures.
func bopUploadIndexed(s *Sprite,px []byte){
 n:=len(px)
 if n>256*1024{sys.mainThreadTask<-func(){s.Tex=bopManageSpriteTexture(gfx.newTexture(int32(s.Size[0]),int32(s.Size[1]),8,false));s.Tex.SetData(px)};return}
 k:=bopFastKey{s.Size[0],s.Size[1],sha256.Sum256(px),false}
 sys.mainThreadTask<-func(){if t:=bopFastFind(k);t!=nil{s.Tex=t;return};t:=bopManageSpriteTexture(gfx.newTexture(int32(s.Size[0]),int32(s.Size[1]),8,false));t.SetData(px);s.Tex=t;bopFastInsert(k,t,n)}
}
func bopReadIndexed(s *Sprite,f io.Reader,datasize uint32)error{
 if datasize<10||datasize>32*1024*1024||s.coldepth!=8{return fmt.Errorf("invalid indexed record")}
 raw:=make([]byte,int(datasize)-4);if _,err:=io.ReadFull(f,raw);err!=nil{return err}
 n:=int(s.Size[0])*int(s.Size[1]);if n<=0||n>16*1024*1024{return fmt.Errorf("invalid indexed dimensions")}
 s.bopTexturePool=nil
 if bopPageSprite(s,raw,n,0){return nil}
 k:=bopFastKey{s.Size[0],s.Size[1],sha256.Sum256(raw),true}
 if t:=bopFastFind(k);t!=nil{sys.mainThreadTask<-func(){s.Tex=t};return nil}
 px,err:=bopDecodeIndexed(raw,n);if err!=nil{return err}
 sys.mainThreadTask<-func(){if t:=bopFastFind(k);t!=nil{s.Tex=t;return};t:=bopManageSpriteTexture(gfx.newTexture(int32(s.Size[0]),int32(s.Size[1]),8,false));t.SetData(px);s.Tex=t;bopFastInsert(k,t,n)};return nil
}
'''
GO_MANAGE_JS=r'''//go:build js && wasm

package main
import "runtime"
// Only Go-owned sprite textures, not FBOs, render targets or shaders.
// Release through the same ordered main-thread queue used to upload sprites.
func bopManageSpriteTexture(t Texture)Texture{
 if v,ok:=t.(*Texture_WebGL2);ok&&v!=nil{runtime.SetFinalizer(v,func(dead *Texture_WebGL2){h:=dead.handle;if h!=0{sys.mainThreadTask<-func(){glDeleteTexture(h)}}})};return t
}
'''
def bop_palette_shader(source):
    fragment=once(source,'uniform sampler2D tex;\n\tuniform sampler2D pal;',
                  'uniform sampler2D tex;\n    uniform vec4 bopRegion;\n\tuniform sampler2D pal;','indexed atlas uniform')
    fragment=once(fragment,'c = COMPAT_TEXTURE(tex, uv);','''#if __VERSION__ < 450
        if (bopRegion.z > 0.0) {
            // Integer texels preserve palette indices right to the edges.
            vec2 xy = clamp(floor(uv * bopRegion.zw), vec2(0.0), bopRegion.zw - 1.0);
            c = texelFetch(tex, ivec2(bopRegion.xy + xy), 0);
        } else
        #endif
        { c = COMPAT_TEXTURE(tex, uv); }''','indexed atlas sampling')
    helper=(Path(__file__).parent/'engine/palette.glsl').read_text()
    fragment=once(fragment,'void main(void)',helper+'\nvoid main(void)','palette helper')
    rgba='if (isRgba) {'
    fragment=once(fragment,rgba,rgba+'''
            #ifdef GL_ES
            if (bopGrade.x < 0.0) {
                c = bopIllustration(uv);
            } else if (bopGrade.x > 0.0) c = bopRemaster(uv);
            #endif''','true color fighter art')
    lookup='c = COMPAT_TEXTURE(pal, vec2(c.r*0.9966, 0.5));'
    return once(fragment,lookup,'''#ifdef GL_ES
                if (bopGrade.x > 0.0) {
                    c = bopRemaster(uv);
                } else if (bopSmooth && bopRegion.z > 0.0) {
                    c = bopResolve(uv);
                } else
                #endif
                { '''+lookup+' }','palette reconstruction')


def patch_mobile_engine(src,renderer):
    shutil.copyfile(Path(__file__).parent/'engine/bop_mobile.go',src/'bop_mobile.go')
    system=src/SYSTEM_GO
    s=system.read_text()
    s=once(s,'// Loop through first set of boxes','''// Reuse transformed boxes only where the pair count pays for it.
        if angle1==0 && angle2==0 && len(clsn1)>=12 && len(clsn2)>=12 && len(clsn2)<=32 {
            return bopOverlap(clsn1,scl1,pos1,facing1,clsn2,scl2,pos2,facing2)
        }
        // Loop through first set of boxes''','multi-box collision path')
    s=once(s,'func (s *System) runMatch() (reload bool) {','''func (s *System) runMatch() (reload bool) {
        mode:=bopCupBrowser("displayMode","")
        pace:=bopPacer{automatic:mode=="auto", half:mode=="economy"}
        defer func(){
            bopCupBrowser("displayStats",fmt.Sprintf("%d,%d,%d,%d,%s",pace.total,pace.omitted,bopRenderCulls,pace.missed,bopPageStats()))
            bopRenderCulls=0
            bopEndMatch()
        }()''','match display profile')
    s=once(s,'                s.renderFrame()','''                if s.middleOfMatch() && s.netConnection==nil && s.rollback.session==nil && s.gameRenderSpeed()==60 && !s.isTakingScreenshot {
                    s.frameSkip=pace.skip(s.frameSkip)
                }
                s.renderFrame()''','adaptive display pacing')
    system.write_text(s)
    path=src/'render.go'
    s=path.read_text()
    s=once(s,'initRenderSpriteQuad(&rp)','''initRenderSpriteQuad(&rp)
    if rp.customShader.name=="" && rp.rot.IsZero() && rp.projectionMode==0 &&
       rp.tile.xflag==0 && rp.tile.yflag==0 && rp.rxadd==0 && rp.xts==rp.xbs &&
       bopOutside(rp.x,rp.y,rp.xts*float32(rp.size[0]),rp.ys*float32(rp.size[1]),rp.rcy,rp.vs,float32(sys.scrrect[2]),float32(sys.scrrect[3])) {
        bopRenderCulls++
        return
    }''','off-screen sprites')
    s=once(s,'// Draw all quads in one loop','''// A strip is valid only when every tile shares the transform and shader.
    if right-left>1 && rp.customShader.name=="" && rp.rot.IsZero() && rp.projectionMode==0 &&
        topdist==botdist && rp.xts==rp.xbs && x1==x4 && x2==x3 && y1==y2 && y3==y4 {
        if batch,ok:=gfx.(interface{bopDrawTiles(int32,int32,float32,float32,float32,float32,float32)});ok {
            gfx.SetUniformMatrix("modelview",modelview[:])
            batch.bopDrawTiles(left,right,topdist,x1,x2,y1,y3)
            return
        }
    }
    // Draw all quads in one loop''','batch stage tiles')
    path.write_text(s)
    shader=src/'shaders/sprite.frag.glsl'
    shader.write_text(bop_palette_shader(shader.read_text()))
    renderer=once(renderer,'r.spriteShader.RegisterUniforms("modelview",','r.spriteShader.RegisterUniforms("bopRegion", "bopSmooth", "bopGrade", "bopRadiance", "bopCel", "modelview",','atlas registration')
    renderer=once(renderer,'pixels := bopPages.resident(t)','''if name=="tex" && r.spriteShader!=nil && r.program==r.spriteShader.program {
        smooth:=0
        if bopArenaActive && arenaDetail>0 && !bopOriginal && t.depth==8 {smooth=1}
        r.SetUniformI("bopSmooth",smooth)
        if t.page!=nil && t.width<=256 && t.height<=256 {
            sheet,x,y:=bopPages.tile(t)
            r.SetUniformF("bopRegion",float32(x),float32(y),float32(t.width),float32(t.height))
            t=sheet
        } else if smooth!=0 {
            r.SetUniformF("bopRegion",0,0,float32(t.width),float32(t.height))
        } else {r.SetUniformF("bopRegion",0,0,0,0)}
    }
    pixels := bopPages.resident(t)''','indexed atlas binding')
    renderer=once(renderer,'type Renderer_WebGL2 struct {','''type Renderer_WebGL2 struct {
    bopMatrices [2][16]float32
    bopMatrixValid [2]bool
    bopVertices [32*24]float32
    bopBytes [32*96]byte''','renderer scratch')
    renderer=once(renderer,'\t\tglUniformMatrix4fv(loc, value)','''        if r.spriteShader!=nil && r.program==r.spriteShader.program && len(value)==16 && (name=="projection" || name=="modelview") {
            slot:=0
            if name=="modelview" {slot=1}
            m:=[16]float32(value)
            if r.bopMatrixValid[slot] && r.bopMatrices[slot]==m {return}
            r.bopMatrices[slot]=m
            r.bopMatrixValid[slot]=true
        }
        glUniformMatrix4fv(loc, value)''','reuse identical sprite matrices')
    renderer=once(renderer,'// Reset sprite texture cache','r.bopMatrixValid=[2]bool{}\n    // Reset sprite texture cache','reset matrix bindings')
    return renderer+'''
func (r *Renderer_WebGL2) bopDrawTiles(left,right int32,step,x1,x2,y1,y2 float32) {
    for left<right {
        end:=left+min(int32(32),right-left)
        vs:=bopTileStrip(r.bopVertices[:0],left,end,step,x1,x2,y1,y2)
        data:=r.bopBytes[:4*len(vs)]
        for i,v:=range vs {binary.LittleEndian.PutUint32(data[i*4:],math.Float32bits(v))}
        glBindBuffer(gl_ARRAY_BUFFER,r.vertexBuffer)
        glBufferData(gl_ARRAY_BUFFER,data,gl_STATIC_DRAW)
        glDrawArrays(gl_TRIANGLE_STRIP,0,int32(len(vs)/4))
        left=end
    }
}
'''


def patch_webgl_pages(src,rs):
    shutil.copyfile(Path(__file__).parent/'engine/bop_pages_js.go',src/'bop_pages_js.go')
    (src/'bop_pages_native.go').write_text("""//go:build !js || !wasm

package main
func bopPageSprite(*Sprite, []byte, int, int) bool { return false }
func bopPageStats()string{return "0,0,0"}
func bopEndMatch(){}
""")
    rs=once(rs,'type Texture_WebGL2 struct {','type Texture_WebGL2 struct {\n    page *bopPage','sprite page')
    rs=once(rs,'t.height != 0 && t.handle != 0','t.height != 0 && (t.handle != 0 || t.page != nil)','unloaded sprite validity')
    # Share the exact texture format and filtering code with the normal uploader.
    a=rs.index('func (t *Texture_WebGL2) SetData(data []byte) {')
    b=rs.index('var interp int32',a)
    c=rs.index('r := gfx.(*Renderer_WebGL2)',b)
    d=rs.index('glPixelStorei(gl_UNPACK_ALIGNMENT',c)
    rs=rs[:b]+rs[c:d]+"""t.bopWriteBound(data)
}

func (t *Texture_WebGL2) bopWriteBound(data []byte) {
    """+rs[b:c]+rs[d:]
    rs=once(rs,'srcGL := (*src).(*Texture_WebGL2)','srcGL := (*src).(*Texture_WebGL2)\n    if px:=bopPages.resident(srcGL);px!=nil { srcGL.SetData(px) }','page copy source')
    a=rs.index('func (r *Renderer_WebGL2) SetTextureSub(')
    b=rs.index('func (r *Renderer_WebGL2) SetTexture(',a)
    body=once(rs[a:b],'t := tex.(*Texture_WebGL2)','t := tex.(*Texture_WebGL2)\n    pixels := bopPages.resident(t)','page binding')
    bind='glBindTexture(gl_TEXTURE_2D, t.handle)'
    if body.count(bind)!=2:raise ValueError('WebGL texture binding sites changed')
    body=body.replace(bind,bind+'\n    if pixels!=nil { t.bopWriteBound(pixels) }')
    return rs[:a]+body+rs[b:]


def patch_v20_graphics(src):
    p=src/'image.go';s=p.read_text();a=s.index('func (s *Sprite) readV2(');b=s.index('func (s *Sprite) CachePalTex(',a)
    part=once(s[a:b],'case 10:','''case 20:
            var marker [4]byte
            if _,err:=f.Seek(offset,0);err!=nil{return err}
            if _,err:=io.ReadFull(f,marker[:]);err!=nil{return err}
            if string(marker[:])!="BOP2"{return Error("Invalid BOP indexed marker")}
            return bopReadIndexed(s,f,datasize)
        case 10:''','fast indexed sprite')
    s=s[:a]+part+s[b:];a=s.index('func (s *Sprite) SetPxl(');b=s.index('func (s *Sprite) readHeader(',a)
    part=once(s[a:b],'sys.mainThreadTask <- func() {\n\t\ts.Tex = gfx.newTexture(int32(s.Size[0]), int32(s.Size[1]), 8, false)\n\t\ts.Tex.SetData(px)\n\t}', 'bopUploadIndexed(s,px)', 'indexed texture reuse')
    part=once(part,'s.Tex = gfx.newTexture(sprWidth, sprHeight, sprDepth, sys.cfg.Video.RGBSpriteBilinearFilter)','s.Tex = bopManageSpriteTexture(gfx.newTexture(sprWidth, sprHeight, sprDepth, sys.cfg.Video.RGBSpriteBilinearFilter))','RGBA sprite lifetime')
    s=s[:a]+part+s[b:]
    a=s.index('func (s *Sprite) readHeader(');b=s.index('func (s *Sprite) readPcxHeader(',a)
    s=s[:a]+'''func (s *Sprite) readHeader(r io.Reader, ofs, size *uint32, link *uint16) error {
    return bopHeaderV1(s,r,ofs,size,link)
}
'''+s[b:]
    a=s.index('func (s *Sprite) readHeaderV2(');b=s.index('func (s *Sprite) Rle8Decode(',a)
    s=s[:a]+'''func (s *Sprite) readHeaderV2(r io.Reader, ofs,size *uint32,lofs,tofs uint32,link *uint16) error {
    return bopHeaderV2(s,r,ofs,size,lofs,tofs,link)
}
'''+s[b:]
    s=once(s,'s.SetPxl(s.RlePcxDecode(px))','''if s.rle >= int(s.Size[0]) && s.rle > 0 && bopPageSprite(s,px,int(s.Size[0])*int(s.Size[1]),s.rle) {
        s.rle=0
        s.bopTexturePool=nil
        return nil
    }
    s.SetPxl(s.RlePcxDecode(px))''','defer compressed PCX frames')
    p.write_text(s);p=src/'bop_textures.go';s=once(p.read_text(),'s.Tex=gfx.newTexture(int32(s.Size[0]),int32(s.Size[1]),8,false)','s.Tex=bopManageSpriteTexture(gfx.newTexture(int32(s.Size[0]),int32(s.Size[1]),8,false))','shared sprite lifetime');p.write_text(s)
    renderer=src/'render_webgl2.go';rs=patch_mobile_engine(src,patch_webgl_pages(src,renderer.read_text()))
    ra=rs.index('func (r *Renderer_WebGL2) SetVertexData(');rb=rs.index('func (r *Renderer_WebGL2) SetModelVertexData(',ra)
    frag=once(rs[ra:rb],'data := f32.Bytes(binary.LittleEndian, values...)', '''var scratch [64]byte
    var data []byte
    if len(values)<=16 {data=scratch[:len(values)*4]} else {data=make([]byte,len(values)*4)}
    for i,v:=range values {binary.LittleEndian.PutUint32(data[i*4:],math.Float32bits(v))}''','quad vertex encoding');renderer.write_text(rs[:ra]+frag+rs[rb:])
    system=src/SYSTEM_GO;ss=system.read_text()
    a=ss.index('func (s *System) luaFlushDrawQueue()');b=ss.index('func (s *System) luaDiscardDrawQueue()',a)
    body=ss[a:b];body=once(body,'s.luaDrawPreOps = s.luaDrawPreOps[:0]','clear(s.luaDrawPreOps)\n    s.luaDrawPreOps = s.luaDrawPreOps[:0]','release completed pre-draw closures');body=once(body,'s.luaDrawLayerOps[i] = s.luaDrawLayerOps[i][:0]','clear(s.luaDrawLayerOps[i])\n        s.luaDrawLayerOps[i] = s.luaDrawLayerOps[i][:0]','release completed layer draw closures');system.write_text(ss[:a]+body+ss[b:])
    (src/'bop_fast_index.go').write_text(GO_FAST_INDEX);(src/'bop_sprite_lifetime_js.go').write_text(GO_MANAGE_JS)
    (src/'bop_sprite_lifetime_native.go').write_text('//go:build !js || !wasm\n\npackage main\nfunc bopManageSpriteTexture(t Texture)Texture{return t}\n')


def native_selftest(upstream):
    assert fighter_download_limit_mib('goku_dbs') == 160
    assert fighter_download_limit_mib('naruto') == 115
    assert fighter_download_limit_mib('sukuna_shibuya') == 260
    assert fighter_download_limit_mib('gojo') == 220
    assert fighter_download_limit_mib('tanjiro') == 175
    assert fighter_download_limit_mib('gogeta') == 200
    assert fighter_download_limit_mib('vegito') == 135
    assert fighter_download_limit_mib('unreviewed') == 100
    bop30_selftest()
    bop30_path_selftest()
    bop32_selftest()
    bop33_selftest()
    bop40_selftest()
    bop44_selftest()
    bop50_selftest()
    bopben_wall_selftest()
    bopgarou_selftest()
    bopgarou_burst_selftest()
    bop4000_selftest()
    bopitachi_selftest()
    bopci_scope_selftest()
    bopben_collision_selftest()
    bopben_watch_selftest()
    # Run actual generated Go implementation with a small deterministic renderer.
    # Also compile its WebAssembly finalizer path. This is not a full match test.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='bop20-go-') as tmp:
        d=Path(tmp);src=upstream/'engine/src'
        for name in ('bop_tactics.go','bop_tactics_test.go'):
            shutil.copyfile(Path(__file__).parent/'engine'/name,d/name)
        for name in ('bop_mobile.go','bop_buffer.go','bop_fast_index.go','bop_sprite_lifetime_js.go','bop_sprite_lifetime_native.go','bop_menu.go','bop_cup_js.go','bop_cup_native.go'):
            shutil.copyfile(src/name,d/name)
        shutil.copyfile(src/'bop_pages_js.go',d/'bop_pages.go')
        shutil.copyfile(Path(__file__).parent/'engine/bop_pages_test.go',d/'bop_pages_test.go')
        (d/'stall_test.go').write_text('package main\nimport "testing"\n'+BOP_STALL_GO+r'''
func TestCombatProgress(t *testing.T) {
 for _,kind:=range []string{"foreignLock","heldAnimation","stateCycle","free","moving","animated","paused"} {
  var w bopStallWatch
  got:=""
  for i:=int32(0);i<1500;i++ {
   state,elem,x:=int32(500),int32(1),float32(0)
   if kind=="foreignLock" || kind=="stateCycle" {state+=i%2}
   if kind=="animated" {elem+=i%3}
   if kind=="moving" {x=float32(i)}
   if e:=w.sample(kind!="foreignLock",kind=="paused",kind=="free",state,1,elem,x,0);e!="" {got=e;break}
  }
  want:=""
  if kind=="foreignLock" || kind=="heldAnimation" || kind=="stateCycle" {want=kind}
  if got!=want {t.Fatalf("%s: got %q, want %q",kind,got,want)}
 }
}
''')
        (d/'stub.go').write_text(r'''package main
import ("fmt";"os";"io")
var bopTestOpens []string
func OpenFile(path string)(io.ReadSeekCloser,error){bopTestOpens=append(bopTestOpens,path);return os.Open(path)}
type Texture interface { SetData([]byte) }
type Texture_WebGL2 struct {handle uint32; data []byte; width,height,depth int32; page *bopPage; serial uint64}
var textureSerialNumber uint64
var deletes int
func glGenTexture()uint32{return uint32(textureSerialNumber)}
func LogMessage(string,...interface{}){}
func(t *Texture_WebGL2) SetSubData(p []byte,x,y,w,h,stride int32){t.data=append([]byte(nil),p...)}
func(t *Texture_WebGL2) SetData(p []byte){t.data=append([]byte(nil),p...)}
type Sprite struct {Size [2]uint16; coldepth byte; Tex Texture; bopTexturePool *int; Offset [2]int16; palette int; Group,Number uint16; rle,palidx int}
var uploads int
var sys=struct{mainThreadTask chan func()}{make(chan func(),65536)}
type renderer struct{}
var gfx renderer
func(renderer) newTexture(w,h int32,depth int32,filter bool) Texture {uploads++;return &Texture_WebGL2{handle:uint32(uploads)}}
func glDeleteTexture(h uint32) {deletes++;if h==0{panic(fmt.Sprint(h))}}
func main(){}
''')
        (d/'fast_test.go').write_text(r'''package main
import("bytes";"compress/zlib";"crypto/sha256";"encoding/binary";"testing")
func compressed(p []byte)[]byte{var b bytes.Buffer;w:=zlib.NewWriter(&b);w.Write(p);w.Close();return b.Bytes()}
func drain(){for len(sys.mainThreadTask)>0{(<-sys.mainThreadTask)()}}
func TestHeader(t *testing.T){var s Sprite;var a,n uint32;var l uint16;u:=binary.LittleEndian;v:=make([]byte,28);u.PutUint16(v,9000);u.PutUint16(v[2:],4);u.PutUint16(v[4:],640);u.PutUint16(v[6:],480);u.PutUint16(v[8:],65526);u.PutUint16(v[10:],42);u.PutUint16(v[12:],3);v[14]=20;v[15]=8;u.PutUint32(v[16:],123);u.PutUint32(v[20:],567);u.PutUint16(v[24:],9);u.PutUint16(v[26:],1)
 if e:=bopHeaderV2(&s,bytes.NewReader(v),&a,&n,500,1000,&l);e!=nil||a!=1123||n!=567||s.Offset[0]!=-10||s.Group!=9000||s.Size[1]!=480||s.rle!=-20||s.palidx!=9||l!=3{t.Fatal("v2 header",e)}
 if e:=bopHeaderV2(&s,bytes.NewReader(v[:12]),&a,&n,0,0,&l);e==nil{t.Fatal("short header accepted")}
 v=v[:18];u.PutUint32(v,321);u.PutUint32(v[4:],123);u.PutUint16(v[8:],65533);u.PutUint16(v[10:],2);u.PutUint16(v[12:],5);u.PutUint16(v[14:],6);u.PutUint16(v[16:],7)
 if e:=bopHeaderV1(&s,bytes.NewReader(v),&a,&n,&l);e!=nil||a!=321||n!=123||s.Offset[0]!=-3||s.Group!=5||s.Number!=6||l!=7{t.Fatal("v1 header",e)}
}
func TestFast(t *testing.T){
 before:=uploads
 p:=bytes.Repeat([]byte{0,5,19,255},1024);raw:=compressed(p)
 got,e:=bopDecodeIndexed(raw,len(p));if e!=nil||!bytes.Equal(got,p){t.Fatal("decode",e)}
 bad:=append([]byte(nil),raw...);bad[len(bad)-1]^=1
 if _,e=bopDecodeIndexed(bad,len(p));e==nil{t.Fatal("bad checksum")}
 if _,e=bopDecodeIndexed(raw,len(p)-1);e==nil{t.Fatal("short output accepted")}
 if _,e=bopDecodeIndexed(raw,len(p)+1);e==nil{t.Fatal("long output accepted")}
 a:=&Sprite{Size:[2]uint16{64,64},coldepth:8,palette:1};b:=&Sprite{Size:a.Size,coldepth:8,palette:2,Offset:[2]int16{9,5}}
 for _,s:=range []*Sprite{a,b}{if e=bopReadIndexed(s,bytes.NewReader(raw),uint32(len(raw)+4));e!=nil{t.Fatal(e)};drain()}
 if uploads-before!=1||a.Tex!=b.Tex||a.palette==b.palette||b.Offset[0]!=9{t.Fatal("texture reuse/metadata")}
 c:=&Sprite{Size:a.Size,coldepth:8};bopUploadIndexed(c,p);drain();d:=&Sprite{Size:a.Size,coldepth:8};bopUploadIndexed(d,p);drain()
 if uploads-before!=2||c.Tex!=d.Tex{t.Fatal("legacy texture reuse")}
 for i:=0;i<2048;i++{k:=bopFastKey{w:1,h:1,sum:sha256.Sum256([]byte{byte(i),byte(i>>8)})};bopFastInsert(k,a.Tex,256*1024)}
 if bopFastList.Len()>bopFastCount||bopFastBytes>bopFastLimit{t.Fatal("cache bounds")}
 if !bytes.Equal(a.Tex.(*Texture_WebGL2).data,p){t.Fatal("eviction invalidated live sprite")}
}
''')
        (d/'range_test.go').write_text(r'''package main
import("bytes";"encoding/binary";"fmt";"io";"os";"path/filepath";"testing";"strings")
func TestBattleReader(t *testing.T) {
 name:=filepath.Join(t.TempDir(),"large.sff")
 hdr:=make([]byte,20)
 copy(hdr,"BOPRNG01")
 binary.LittleEndian.PutUint64(hdr[8:],240<<20)
 binary.LittleEndian.PutUint32(hdr[16:],2<<20)
 if err:=os.WriteFile(name+".boprange",hdr,0600);err!=nil{t.Fatal(err)}
 f,err:=bopOpenBattle(name)
 if err!=nil{t.Fatal(err)}
 defer f.Close()
 if _,ok:=f.(*bopRangeReader);!ok{t.Fatal("hydrated whole battle archive")}
}
func TestRanges(t *testing.T){
 name:=filepath.Join(t.TempDir(),"fighter.sff");block:=65536;raw:=make([]byte,2*block+137);for i:=range raw{raw[i]=byte(i*7+i/127)}
 hdr:=make([]byte,20);copy(hdr,"BOPRNG01");binary.LittleEndian.PutUint64(hdr[8:],uint64(len(raw)));binary.LittleEndian.PutUint32(hdr[16:],uint32(block));if e:=os.WriteFile(name+".boprange",hdr,0600);e!=nil{t.Fatal(e)}
 if e:=os.Mkdir(name+".bopblock",0700);e!=nil{t.Fatal(e)};for i,off:=0,0;off<len(raw);i,off=i+1,off+block{end:=off+block;if end>len(raw){end=len(raw)};if e:=os.WriteFile(fmt.Sprintf("%s.bopblock/%06d",name,i),raw[off:end],0600);e!=nil{t.Fatal(e)}}
 menu:=make([]byte,24);copy(menu,"BOPMENU1");binary.LittleEndian.PutUint32(menu[8:],uint32(len(raw)));binary.LittleEndian.PutUint32(menu[12:],1);binary.LittleEndian.PutUint32(menu[16:],0);binary.LittleEndian.PutUint32(menu[20:],32);menu=append(menu,raw[:32]...);if e:=os.WriteFile(name+".bopmenu",menu,0600);e!=nil{t.Fatal(e)}
 bopTestOpens=nil;r,e:=bopOpenMenu(name);if e!=nil{t.Fatal(e)};defer r.Close();b:=make([]byte,16);if _,e=io.ReadFull(r,b);e!=nil||!bytes.Equal(b,raw[:16]){t.Fatal("menu span",e)};if len(bopTestOpens)!=1{t.Fatal("menu read fetched a battle block",bopTestOpens)}
 if _,e=r.Seek(int64(block+10),io.SeekStart);e!=nil{t.Fatal(e)};if _,e=io.ReadFull(r,b);e!=nil||!bytes.Equal(b,raw[block+10:block+26]){t.Fatal("menu miss",e)};if len(bopTestOpens)!=3||!strings.HasSuffix(bopTestOpens[2],"000001"){t.Fatal("menu miss opened unrelated block",bopTestOpens)}
 if _,e=r.Seek(int64(block-10),io.SeekStart);e!=nil{t.Fatal(e)};if _,e=io.ReadFull(r,b);e!=nil||!bytes.Equal(b,raw[block-10:block+6]){t.Fatal("cross-block read",e)}
 if _,e=r.Seek(0,io.SeekStart);e!=nil{t.Fatal(e)};got,e:=io.ReadAll(r);if e!=nil||!bytes.Equal(got,raw){t.Fatal("full reconstruction",e)}
 for _,p:=range bopTestOpens{if p==name{t.Fatal("opened whole original archive")}}
}
''')
        env=dict(os.environ,GO111MODULE='off');subprocess.run(['go','test','-count=1','.'],cwd=d,env=env,check=True)
        subprocess.run(['go','test','-c','-o','wasm-test.wasm','.'],cwd=d,env=dict(env,GOOS='js',GOARCH='wasm'),check=True)
        print('V2.0 native decoder, cache bounds, reuse and WebAssembly compile fixture passed')



CUP_LUA = "-- Battle of Power Cup: the engine, not the bracket UI, determines match winners.\nlocal function bopCupRound(players)\n    local cap = 1\n    while cap < #players do cap = cap * 2 end\n    local byes = cap - #players\n    local advance, pairs = {}, {}\n    for i = 1, byes do advance[#advance+1] = players[i] end\n    for i = byes+1, #players, 2 do pairs[#pairs+1] = {players[i], players[i+1]} end\n    return advance, pairs\nend\nlocal function bopCupRun(homeRules)\n    local roster, valid, names = {}, {}, {}\n    for _, ref in ipairs(main.t_randomChars) do\n        local c = start.f_getCharData(ref)\n        if c and c.playable and not valid[ref] and (c.char or ''):lower() ~= 'randomselect' then\n            local name = tostring(c.name or c.char or ref):gsub('[\\r\\n\\t]', ' '):gsub('%s+$','')\n            local path=tostring(c.char or ''):lower():gsub('\\\\','/')\n            if path:match('zoro_d[/%.]') then name='Zoro (Daniel)' elseif path:match('zoro[/%.]') then name='Zoro (Dressrosa)' end\n            for _,v in pairs(names) do if v==name then name=name..' ['..ref..']'; break end end\n            valid[ref], names[ref] = true, name\n            roster[#roster+1] = tostring(ref)..'\\t'..name\n        end\n    end\n    local function ui(action, payload) return bopCupUI(action, payload or '') end\n    local function restore()\n        esc(false)\n        main.f_default()\n        bgReset(motif[main.background].BGDef)\n        playBgm({source='motif.title', interrupt=true})\n        fadeInInit(motif[main.group].fadein.FadeData)\n    end\n    local function waitCommand()\n        while true do\n            local cmd = ui('poll')\n            if cmd ~= '' then return cmd end\n            if shutdown() then esc(false); return 'cancel' end\n            if esc() then esc(false) end\n            refresh()\n        end\n    end\n    local function waitBetween(frames)\n        local elapsed = 0\n        while elapsed < frames do\n            local cmd = ui('poll')\n            if shutdown() or cmd=='cancel' then esc(false); return false end\n            if esc() then esc(false) end\n            if cmd ~= 'hold' then elapsed = elapsed + 1 end\n            refresh()\n        end\n        return true\n    end\n    -- A match that did not produce a winner is not a tournament result.\n    -- Only an explicit browser action may abandon the current bracket.\n    local function recoverMatch(action, reason)\n        esc(false)\n        if ui(action, reason)=='cancel' then return false end\n        while not shutdown() do\n            local cmd=ui('poll')\n            if cmd=='retry' then esc(false); return true end\n            if cmd=='cancel' then esc(false); return false end\n            if esc() then esc(false) end\n            refresh()\n        end\n        return false\n    end\n    local function finish(action, payload)\n        esc(false)\n        if ui(action, payload)~='cancel' then waitCommand() end\n        ui('close')\n        restore()\n    end\n    if #roster < 2 then finish('abort', 'At least two playable fighters are required.'); return end\n    if ui('setup', table.concat(roster,'\\n'))=='cancel' then restore(); return end\n    local cmd = waitCommand()\n    if cmd == 'cancel' then ui('close'); restore(); return end\n    local wins, seconds, level, seed, ids = cmd:match('^start|(%d+)|(%d+)|(%d+)|(%a+)|([%d,]+)$')\n    wins,seconds,level = tonumber(wins),tonumber(seconds),tonumber(level)\n    local players, seen = {}, {}\n    if ids then for n in ids:gmatch('%d+') do\n        local ref=tonumber(n)\n        if not valid[ref] or seen[ref] then finish('abort','Invalid participant selection.'); return end\n        seen[ref]=true; players[#players+1]=ref\n    end end\n    if #players < 2 or #players > #roster or (wins~=1 and wins~=2 and wins~=3) or not seconds or seconds<30 or seconds>240 or not level or level<1 or level>8 then\n        finish('abort','Invalid tournament settings.'); return\n    end\n    if seed=='random' then main.f_tableShuffle(players) end\n    ui('begin',table.concat(players,','))\n    local total, completed, round = #players-1, 0, 0\n    while #players>1 do\n        round=round+1\n        local advance, matches=bopCupRound(players)\n        local description={}\n        for _,ref in ipairs(advance) do description[#description+1]='B,'..ref end\n        for _,pair in ipairs(matches) do description[#description+1]='M,'..pair[1]..','..pair[2] end\n        ui('round',round..'|'..table.concat(description,';'))\n        for _,pair in ipairs(matches) do\n            local left,right=pair[1],pair[2]\n            local winner=nil\n            local attempt=0\n            while winner==nil do\n                attempt=attempt+1\n                ui('match',table.concat({round,completed+1,total,left,right,attempt},','))\n                -- Brief matchup card; no additional roster preload or fake outcome.\n                if not waitBetween(120) then finish('abort','Tournament cancelled.'); return end\n                main.f_default()\n                clearSelected()\n                resetGameParams()\n                setGameMode('watch')\n                setHomeTeam(1)\n                setMatchNo(1)\n                main.cpuSide={true,true}\n                main.pauseMenu=false\n                main.motif.continuescreen=false\n                main.motif.victoryscreen=false\n                main.motif.winscreen=false\n                local palState={}\n                for side,ref in ipairs(pair) do\n                    local p=start.p[side]\n                    p.teamMode=0; p.numChars=1; p.turnsOffset=0\n                    p.t_selected={}; p.t_selTemp={}\n                    setTeamMode(side,0,1)\n                    setCom(side,8)\n                    local data=start.f_getCharData(ref)\n                    local used=palState[ref] or {}; palState[ref]=used; local pal=start.f_bopPalette(ref,used); used[pal]=true\n                    selectChar(side,ref,pal)\n                    p.t_selected[1]={ref=ref,pal=pal,pn=start.f_getPlayerNo(side,1)}\n                end\n                start.f_setRounds(seconds,{wins,wins})\n                start.f_setStage()\n                esc(false)\n                ui('fight')\n                loadStart(start.f_buildLoadStartParams({continue=false,vsscreen=false,victoryscreen=false,winscreen=false}))\n                local nativeWinner=game()\n                refresh()\n                if shutdown() then ui('close'); return end\n                local interrupted=(nativeWinner==-1 or esc())\n                local side=nativeWinner\n                esc(false)\n                if not interrupted and (side==1 or side==2) then winner=pair[side]; break end\n                if interrupted or side==-1 or attempt>=3 then\n                    local reason=(interrupted or side==-1) and 'Match interrupted. Your bracket is preserved.' or 'Three draws. Your bracket is preserved.'\n                    if not recoverMatch('recover',reason) then finish('abort','Tournament ended by user.'); return end\n                    attempt=0\n                else\n                    ui('draw', 'Draw — replaying the same matchup.')\n                    if not waitBetween(90) then finish('abort','Tournament cancelled.'); return end\n                end\n            end\n            completed=completed+1\n            advance[#advance+1]=winner\n            ui('result',table.concat({round,left,right,winner,completed,total},','))\n            if not waitBetween(132) then finish('abort','Tournament cancelled.'); return end\n        end\n        players=advance\n    end\n    finish('champion',tostring(players[1]))\nend\n-- Use the upstream's existing recognised menu key, but replace its debug action.\nmain.t_itemname.randomtest = function() return bopCupRun end\nmain.bopWatchSingle = function(rules) return bopCupRun(rules) end\n"

def apply_cup_balance(upstream):
    # Apply to installed copies only. No sprite, command or state logic changes.
    changes={
        'kaido':{'Size':{'xscale':'0.22','yscale':'0.22'}},
        'law':{'Size':{'xscale':'0.43','yscale':'0.43'}},
        'whitebeard':{'Data':{'life':'1400','power':'3000','attack':'100','defence':'100'},'Size':{'xscale':'0.82','yscale':'0.82'}},
        'sanji':{'Data':{'attack':'120','airjuggle':'12'}}}
    report=[]
    for key,sections in changes.items():
        directory=upstream/'content/chars'/key
        if not directory.is_dir(): continue
        definition=directory/(key+'.def')
        if not definition.is_file():raise ValueError('Missing installed fighter '+str(definition))
        raw=definition.read_bytes()
        m=re.search(rb'(?im)^[ \t]*cns[ \t]*=[ \t]*([^;\r\n]+)',raw)
        if not m:raise ValueError('No CNS reference: '+key)
        name=m.group(1).strip().strip(b'"').decode('latin-1').replace('\\','/')
        cns=directory/name
        if not cns.is_file():raise ValueError('Missing CNS: '+str(cns))
        data=cns.read_bytes()
        for section,fields in sections.items():
            m=re.search(rb'(?im)^\['+section.encode()+rb'\][^\r\n]*',data)
            if not m:raise ValueError('Missing '+section+' in '+key)
            nxt=re.search(rb'(?m)^\[',data[m.end():]);end=m.end()+nxt.start() if nxt else len(data)
            chunk=data[m.end():end]
            for field,value in fields.items():
                rx=re.compile(rb'(?im)^([ \t]*'+re.escape(field.encode())+rb'[ \t]*=[ \t]*)([^;\r\n]*?)([ \t]*)(?![^;\r\n])')
                found=list(rx.finditer(chunk))
                if len(found)!=1:raise ValueError('Ambiguous '+key+' '+section+' '+field)
                old=found[0].group(2).decode('latin-1')
                chunk=rx.sub(lambda m:m[1]+value.encode()+m[3],chunk,count=1)
                report.append({'fighter':key,'section':section,'field':field,'old':old,'new':value})
            data=data[:m.end()]+chunk+data[end:]
        cns.write_bytes(data)
    print('V2.3 balance:',json.dumps(report),flush=True)
    return report

def patch_cup(upstream):
    src=upstream/'engine/src'
    main=upstream/'engine/external/script/main.lua'
    text=main.read_text()
    text=once(text,'main.t_itemname.teamarcade = main.t_itemname.arcade',CUP_LUA+'\nmain.t_itemname.teamarcade = main.t_itemname.arcade','tournament menu action')
    main.write_text(text)
    script=src/'script.go';text=script.read_text()
    anchor='luaRegister(l, "printConsole", func(l *lua.LState) int {'
    text=once(text,anchor,'''luaRegister(l, "bopCupUI", func(l *lua.LState) int {
        action := l.CheckString(1)
        payload := l.OptString(2, "")
        l.Push(lua.LString(bopCupBrowser(action, payload)))
        return 1
    })
    '''+anchor,'cup browser bridge')
    script.write_text(text)
    (src/'bop_cup_js.go').write_text('''//go:build js && wasm

package main
import "syscall/js"
func bopCupBrowser(action, payload string) (out string) {
    defer func(){if recover()!=nil {out="cancel"}}()
    cb:=js.Global().Get("BOPCupUI")
    if cb.Type()!=js.TypeFunction {return "cancel"}
    v:=cb.Invoke(action,payload)
    if v.Type()==js.TypeString {return v.String()}
    return ""
}
''')
    (src/'bop_cup_native.go').write_text('''//go:build !js || !wasm

package main
func bopCupBrowser(action,payload string) string {return "cancel"}
''')
    print('Installed native Cup menu and browser bridge')

# V2.4: native roster-aware select screen. No combat asset changes.
GUARD_EXIT_TRIGGER = re.compile(r'(?im)^([ \t]*trigger1[ \t]*=[ \t]*)(command[ \t]*!=[ \t]*"holdback")([ \t]*)(?![^;\r\n])')


def excluded_from_roster(line):
    return any(re.fullmatch(r'exclude\s*=\s*1', field.strip(), re.IGNORECASE) for field in line.split(','))


def selection_layout(roster):
    section=''; slots=0
    for raw in roster.read_text(encoding='latin-1').splitlines():
        line=raw.split(';',1)[0].strip()
        if not line:continue
        if line.startswith('['): section=line.lower();continue
        if section!='[characters]':continue
        if excluded_from_roster(line):continue
        # BOP's generated select.def contains one character or randomselect per line.
        if re.match(r'(?i)^slot\s*=',line):raise ValueError('Grouped slots require a select layout update')
        slots+=1
    if slots<1:raise ValueError('No selectable roster cells')
    cols=5 if slots<=25 else 8 if slots<=64 else 10
    rows=math.ceil(slots/cols)
    # Keep all entries visible, scale down as the roster expands. No unused 80-slot grid.
    gap=10 if slots<=25 else 6
    cell=min(92,(520-(cols-1)*gap)//cols,(350-(rows-1)*gap)//rows)
    if cell<22:raise ValueError('Roster too large for native select grid; paging required')
    width=cols*cell+(cols-1)*gap;height=rows*cell+(rows-1)*gap
    return dict(slots=slots,cols=cols,rows=rows,cell=cell,gap=gap,x=(1280-width)//2,y=164+(350-height)//2,width=width,height=height)


def selection_background(layout):
    from PIL import Image,ImageDraw,ImageFont
    im=Image.new('RGB',(1280,720));pix=im.load()
    for y in range(720):
        for x in range(1280):
            # Muted blue and amber spotlights, a clean central roster panel.
            l=max(0,1-math.hypot((x-105)/550,(y-260)/650))
            r=max(0,1-math.hypot((x-1175)/530,(y-260)/650))
            pix[x,y]=(int(8+17*l+35*r),int(12+28*l+13*r),int(20+47*l+9*r))
    d=ImageDraw.Draw(im)
    # Static screenpack: no extra animation or web draw loop.
    d.polygon([(0,95),(361,95),(330,574),(0,574)],fill=(15,25,41),outline=(49,81,115))
    d.polygon([(919,95),(1279,95),(1279,574),(950,574)],fill=(39,24,23),outline=(108,68,45))
    for x in range(-300,350,48):d.line((x,94,x+170,574),fill=(21,37,56),width=1)
    for x in range(945,1470,48):d.line((x,94,x-170,574),fill=(51,31,30),width=1)
    d.rounded_rectangle((367,103,913,558),radius=12,fill=(11,16,25),outline=(57,65,81),width=2)
    d.rectangle((0,0,1280,86),fill=(7,11,18));d.line((0,86,1280,86),fill=(143,114,71),width=2)
    d.rectangle((0,580,1280,719),fill=(7,11,18));d.line((0,580,1280,580),fill=(69,78,96),width=1)
    d.rectangle((24,110,29,145),fill=(99,176,242));d.rectangle((1251,110,1256,145),fill=(241,149,91))
    def font(size,bold=False):
        try:return ImageFont.truetype('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf',size)
        except OSError:return ImageFont.load_default()
    d.text((28,18),'BATTLE OF POWER',font=font(23,True),fill=(224,190,129))
    d.text((1252,23),'FIGHTER SELECT',font=font(20,True),fill=(169,180,195),anchor='ra')
    d.text((42,113),'P1',font=font(22,True),fill=(126,198,255))
    d.text((1238,113),'P2',font=font(22,True),fill=(255,181,116),anchor='ra')
    d.text((640,117),'CHOOSE YOUR FIGHTER',font=font(22,True),fill=(226,229,235),anchor='ma')
    d.text((640,145),f"{layout['slots']-1} FIGHTERS + RANDOM" if layout.get('random') else f"{layout['slots']} SELECTION SLOTS",font=font(13),fill=(132,149,170),anchor='ma')
    d.text((640,534),'D-PAD  /  MOVE     A  /  CONFIRM     ESC  /  BACK',font=font(14,True),fill=(182,195,213),anchor='mm')
    # Names and stage labels are still native text, not baked into the graphic.
    d.line((24,627,345,627),fill=(66,130,182),width=2);d.line((935,627,1256,627),fill=(174,100,61),width=2)
    buf=io.BytesIO();im.save(buf,format='PNG',optimize=True);return buf.getvalue()


def redesign_select(motif,roster):
    layout=bop27_layout(roster)
    layout['random']=bool(re.search(r'(?im)^\s*randomselect\s*(?:;[^\n]*)?$',roster.read_text(encoding='latin-1')))
    text=motif.read_bytes()
    info=re.search(rb'(?im)^\[Info\][^\r\n]*',text)
    if info:
        nxt=re.search(rb'(?m)^\[',text[info.end():]);end=info.end()+nxt.start() if nxt else len(text)
        coord=re.search(rb'(?im)^\s*localcoord\s*=\s*(\d+)\s*,\s*(\d+)',text[info.end():end])
        if coord and tuple(map(int,coord.groups()))!=(1280,720):raise ValueError('V2.4 select layout expects 1280x720 motif')
    h=re.search(rb'(?im)^\[Select Info\][^\r\n]*',text)
    if not h:raise ValueError('Native Select Info missing')
    follow=re.search(rb'(?m)^\[',text[h.end():]);end=h.end()+follow.start() if follow else len(text)
    sec=text[h.end():end]
    # Remove row-specific perspective, offsets, spacing and scale. Also remove
    # individual secondary portrait 3D transforms, including loading/random.
    sec=re.sub(rb'(?im)^[ \t]*cell\.[^=\r\n]*-[^=\r\n]*\.[^=\r\n]+=[^\r\n]*(?:\r?\n|$)',b'',sec)
    sec=re.sub(rb'(?im)^[ \t]*p[1-4]\.(?:face2|teammenu)\.[^=\r\n]*?(?:projection|xangle|yangle|focallength)[ \t]*=[^\r\n]*(?:\r?\n|$)',b'',sec)
    cell=layout['cellw'];cellh=layout['cellh'];scale=f'{cell/96:.5f},{cellh/96:.5f}'
    vals={'rows':str(layout['rows']),'columns':str(layout['cols']),'wrapping':'1','pos':f"{layout['x']},{layout['y']}",'showemptyboxes':'0','moveoveremptyboxes':'0','cell.size':f'{cell},{cellh}','cell.spacing':f"{layout['gap']},{layout['gap']}",'cell.bg.scale':'0.001,0.001','cell.random.scale':'0.001,0.001','portrait.scale':'0.001,0.001','portrait.loading.scale':'0.001,0.001','cell.slot.scale':'0.001,0.001','title.offset':'640,77','title.font':'7,0,0,234,237,244','title.scale':'0.65,0.65','title.freebattle.text':'FIGHT','title.watch.text':'SPECTATE','title.training.text':'TRAINING','stage.pos':'640,699','stage.font':'7,0,0,221,227,237','stage.active.font':'7,0,0,240,204,139','stage.active2.font':'7,0,0,240,204,139','stage.done.font':'7,0,0,221,227,237','paletteselect':'0'}
    for n in range(1,5):
        p=f'p{n}.'
        vals.update({p+'cursor.startcell':f'0,{0 if n%2 else min(layout["cols"]-1,layout["slots"]-1)}',p+'cursor.active.scale':scale,p+'cursor.done.scale':scale,p+'cursor.tween.factor':'1,1'})
    for n in (1,2):
        p=f'p{n}.';left=n==1;anchor=1 if left else -1
        window='10,138,255,609' if left else '1025,138,1270,609'
        vals.update({p+'face.offset':f'{133 if left else 1147},562',p+'face.scale':'0.85,0.85',p+'face.window':window,p+'face2.offset':f'{26 if left else 1254},154',p+'face2.scale':'0.58,0.58',p+'face2.window':window,p+'face2.projection':'orthographic',p+'face2.yangle':'0',p+'face2.random.scale':'2,2',p+'face2.random.offset':f'{26 if left else 1254},154',p+'face2.random.window':window,p+'face2.loading.offset':f'{26 if left else 1254},154',p+'face2.loading.window':window,p+'face.random.offset':f'{133 if left else 1147},350',p+'face.loading.offset':f'{133 if left else 1147},350',p+'name.offset':f'{24 if left else 1256},615',p+'name.font':f'7,0,{anchor},235,239,246',p+'name.scale':'0.70,0.70'})
    # Native selection remains in charge of all input, teams and stage choices.
    for key,value in vals.items():
        k=key.encode();v=value.encode();rx=rb'(?im)^[ \t]*'+re.escape(k)+rb'[ \t]*=[^\r\n]*'
        sec,count=re.subn(rx,k+b' = '+v,sec)
        if count>1:raise ValueError('Duplicate select field: '+key)
        if count==0:sec+=b'\n'+k+b' = '+v+b'\n'
    text=text[:h.end()]+sec+text[end:]
    bg=re.search(rb'(?im)^\[SelectBGdef\][^\r\n]*',text)
    if not bg:raise ValueError('Native SelectBGdef missing')
    headers=list(re.finditer(rb'(?m)^\[([^\]\r\n]+)\][^\r\n]*',text[bg.end():]))
    end=next((bg.end()+m.start() for m in headers if not m.group(1).lower().startswith(b'selectbg ')),len(text))
    new=b'[SelectBGdef]\nbgclearcolor = 8,12,20\n\n[SelectBG Battle of Power]\ntype = normal\nspriteno = 29999,2\nlayerno = 0\nstart = -640,0\nmask = 0\n\n'
    text=text[:bg.start()]+new+text[end:]
    sff=motif.parent/'system.sff';png=bop27_select_art(layout)
    updated=append_title_sprite(sff.read_bytes(),png,sprite_number=2)
    sff.write_bytes(updated);motif.write_bytes(text)
    print('V2.7 native select layout:',layout,flush=True)
    return layout


# V2.5: targeted, reversible balance patches applied only to installed copies.
_BOP25_HEADERS=re.compile(r'(?im)^[ \t]*\[(statedef|state)(?:[ \t]+([^\]\r\n]*))?\][^\r\n]*')

def _bop25_blocks(text):
    hits=list(_BOP25_HEADERS.finditer(text));state=None;out=[];last=0
    for i,m in enumerate(hits):
        end=hits[i+1].start() if i+1<len(hits) else len(text)
        if m[1].lower()=='statedef':
            n=re.match(r'\s*(-?\d+)',m[2] or '');state=int(n[1]) if n else None
        out.append((m.start(),end,state,m[1].lower(),m[0],text[m.end():end]))
    return out

def _bop25_field(body,key):
    m=re.search(r'(?im)^[ \t]*'+re.escape(key)+r'[ \t]*=[ \t]*([^;\r\n]+)',body)
    return m[1].strip() if m else ''

FIELD_PREFIX = r'(?im)^([ \t]*'
RANDOM_CONDITION = re.compile(r'(?im)^([ \t]*trigger\w*[ \t]*=[ \t]*random[ \t]*<[ \t]*)([^;\r\n]*)')
AI_THRESHOLD = re.compile(r'(?i)\(ailevel[ \t]*\*[ \t]*\d+\)(?:[ \t]*/[ \t]*[1-9]\d*)?')


def raise_neutral_threshold(body):
    # Keep all original spacing, comments and non-literal conditions intact.
    for hit in RANDOM_CONDITION.finditer(body):
        value = hit[2].rstrip(' \t')
        if AI_THRESHOLD.fullmatch(value):
            start = hit.start(2)
            replacement = 'ifelse(P2MoveType = I && !(enemynear,Ctrl) && ('+value+') < 850,('+value+') + 100,('+value+'))'
            return body[:start]+replacement+body[start+len(value):]
    return body


def _bop25_set(body,key,value):
    rx=re.compile(FIELD_PREFIX+re.escape(key)+r'[ \t]*=[ \t]*)([^;\r\n]*)(?![^;\r\n])')
    if rx.search(body):return rx.sub(lambda m:m[1]+value,body)
    return body.rstrip('\r\n')+'\n'+key+' = '+value+'\n\n'

def _bop25_gate(body,expr):
    # Put triggerall immediately after type, before all trigger groups.
    return re.sub(r'(?im)^([ \t]*type[ \t]*=[^\r\n]*)(\r?\n)',lambda m:m[1]+m[2]+'triggerall = '+expr+m[2],body,count=1)

def _bop25_scripts(directory):
    return sorted(p for p in directory.rglob('*') if p.is_file() and p.suffix.lower() in ('.cns','.st','.cmd'))

def _bop25_modify(path,fn):
    # latin1 round trip preserves original legacy character encodings.
    original=path.read_bytes().decode('latin1');blocks=_bop25_blocks(original);parts=[];pos=0
    for start,end,state,kind,header,body in blocks:
        parts.append(original[pos:start]);parts.append(header+fn(state,kind,header,body));pos=end
    parts.append(original[pos:]);new=''.join(parts)
    if new!=original:path.write_bytes(new.encode('latin1'))

def _bop25_normal(n):
    return n is not None and (200<=n<=499 or 600<=n<=699 or 2200<=n<=2499 or 2600<=n<=2699 or 10011<=n<=10015)

def _bop25_attack_dest(v):
    # Explicit attack destinations; never alter ordinary state completion or recovery.
    if re.fullmatch(r'\d+',v):
        n=int(v);return _bop25_normal(n) or 1000<=n<=1999 or 3000<=n<=3999 or 12000<=n<=12999
    if re.match(r'(?i)(cond|ifelse)\s*\(',v) or re.match(r'^200\s*\+',v):
        return bool(re.search(r'\b(?:200|300|400|600|610|620|640|1000|1400|3000|12000|12400|12898)\b',v))
    return False

_BOP25_SANJI_CONTROL='''
; BOP25: count prolonged hit pressure, then allow a genuine neutral reset.
[State -2, BOP25 reset pressure]
type = VarSet
triggerall = !IsHelper
trigger1 = RoundState != 2 || !Alive
trigger2 = P2MoveType != H && P2StateType != L
v = 55
value = 0

[State -2, BOP25 reset rest]
type = VarSet
triggerall = !IsHelper
trigger1 = RoundState != 2 || !Alive
v = 56
value = 0

[State -2, BOP25 count pressure]
type = VarAdd
triggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive
triggerall = var(56) = 0
trigger1 = P2MoveType = H
v = 55
value = 1

[State -2, BOP25 disengage]
type = VarSet
triggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive
triggerall = var(56) = 0
trigger1 = var(55) >= 105
trigger2 = P2MoveType = H && (enemynear, gethitvar(hitcount)) >= 12
v = 56
value = 54

[State -2, BOP25 release after opponent recovers]
type = VarAdd
triggerall = !IsHelper && RoundState = 2 && var(56) > 0
trigger1 = P2MoveType != H && P2StateType != L
v = 56
value = -1

'''

_BOP25_GUARD='''
; BOP25: bounded, fallible defensive decision before existing attacks.
[State -2, BOP25 tactical guard]
type = SelfState
triggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive
triggerall = Ctrl && MoveType = I && StateType != A && StateType != L
triggerall = StateNo = 0 || StateNo = 10 || StateNo = 11 || StateNo = 20
triggerall = InGuardDist && P2MoveType = A
triggerall = GameTime % 7 = 0
trigger1 = Random < 65 + AILevel * 25
value = ifelse(StateType = C,131,130)
ctrl = 0

'''

def _bop25_prepend(path,code):
    s=path.read_bytes().decode('latin1');m=re.search(r'(?im)^\s*\[statedef\s+-2\][^\r\n]*\r?\n',s)
    if not m:raise ValueError('BOP25 no -2 state: '+str(path))
    if 'BOP25 tactical guard' in s:raise ValueError('BOP25 already applied: '+str(path))
    path.write_bytes((s[:m.end()]+code+s[m.end():]).encode('latin1'))

def apply_bop25_fairness(upstream):
    chars=upstream/'content/chars'; report={}
    wb=chars/'whitebeard';sa=chars/'sanji'
    if wb.is_dir():
        counts={'damage':0,'powerGain':0,'armor':0,'aiCommit':0,'directDamage':0,'fallDamage':0}
        for p in _bop25_scripts(wb):
            def change(n,kind,h,b):
                if kind!='state':return b
                t=_bop25_field(b,'type').lower()
                if t=='hitdef':
                    d=_bop25_field(b,'damage');m=re.fullmatch(r'(\d+)\s*(?:,\s*(\d+))?',d)
                    if m:
                        base=int(m[1]);guard=int(m[2]) if m[2] else None
                        # Extremes are explicit custom boss damage, not base attack multipliers.
                        cap={33500:230,3350:180,3360:120,3811:185,3812:145,3340:95}.get(n,130 if p.name=='Shirohige_Supers.cns' else 115)
                        new=min(base,cap);g=min(guard,12) if guard is not None else None
                        if new!=base or g!=guard:
                            b=_bop25_set(b,'damage',str(new)+((','+str(g)) if g is not None else ''));counts['damage']+=1
                    fall=_bop25_field(b,'fall.damage')
                    if fall.isdigit() and int(fall)>45:
                        b=_bop25_set(b,'fall.damage','45');counts['fallDamage']+=1
                    gains=_bop25_field(b,'getpower');m=re.fullmatch(r'(\d+)(?:\s*,\s*(\d+))?',gains)
                    if m and int(m[1])>200:
                        b=_bop25_set(b,'getpower','0,0' if p.name=='Shirohige_Supers.cns' else '80,20');counts['powerGain']+=1
                if p.name=='Shirohige_IA.cns' and n==-3 and (t=='nothitby' and 'NA,NP,NT' in b or t=='helper' and _bop25_field(b,'stateno')=='22900'):
                    b=_bop25_set(b,'type','Null');counts['armor']+=1
                if t=='lifeadd' and p.name in ('Shirohige_Supers.cns','Shirohige_Specials.cns'):
                    v=_bop25_field(b,'value')
                    if v in ('-200','-100'):
                        b=_bop25_set(b,'value','-100' if v=='-200' else '-65');counts['directDamage']+=1
                if p.name=='Shirohige_IA.cns' and n==-2 and t=='changestate' and _bop25_attack_dest(_bop25_field(b,'value')):
                    b=_bop25_gate(b,'Ctrl || (MoveType = A && MoveHit && P2MoveType = H)');b=_bop25_gate(b,'GameTime % 5 = 0');counts['aiCommit']+=1
                return b
            _bop25_modify(p,change)
        ai=wb/'Shirohige_IA.cns';text=ai.read_bytes();text=re.sub(rb'(?i)\bpower([ \t]*<[ \t]*)7000\b',rb'power\g<1>3000',text);text=re.sub(rb'(?i)\bpower[ \t]*=[ \t]*7000[ \t]*\|\|[ \t]*power[ \t]*=[ \t]*3000',b'power = powermax',text);ai.write_bytes(text)
        assert counts['damage']>=8 and counts['powerGain']>=8 and counts['armor']==2,counts
        report['whitebeard']=counts
    if sa.is_dir():
        # These two integer slots are unused in the supplied scripts. Fail rather than collide with a future pack.
        scripts=_bop25_scripts(sa)
        alltext='\n'.join(p.read_bytes().decode('latin1') for p in scripts)
        if re.search(r'(?i)(?<![a-z])var\s*\(\s*(55|56)\s*\)|(?im:^[ \t]*v[ \t]*=[ \t]*(55|56)\b)',alltext):raise ValueError('BOP25 Sanji pressure variables already in use')
        counts={'juggle':0,'recover':0,'aiGates':0,'random':0,'noJuggleFlag':0}
        for p in scripts:
            def change(n,kind,h,b):
                if kind=='statedef' and _bop25_normal(n) and _bop25_field(b,'movetype').upper()=='A' and _bop25_field(b,'juggle')=='0':
                    b=_bop25_set(b,'juggle','2');counts['juggle']+=1
                if kind!='state':return b
                t=_bop25_field(b,'type').lower()
                if t=='assertspecial' and _bop25_field(b,'flag').lower()=='nojugglecheck' and n==-3:
                    # Keep cinematic/custom special exemptions; ordinary combos consume juggle points.
                    b=_bop25_gate(b,'IsHelper || (StateNo = [3000,4999]) || (StateNo = [12000,12999])');counts['noJuggleFlag']+=1
                if t=='hitdef' and _bop25_normal(n) and not _bop25_field(b,'p2stateno') and not _bop25_field(b,'p1stateno'):
                    if _bop25_field(b,'fall.recover')=='0':
                        b=_bop25_set(b,'fall.recover','1');b=_bop25_set(b,'fall.recovertime','18');counts['recover']+=1
                    # Ordinary repeated hits are suppressed during CPU recovery window; cinematic states untouched.
                    b=_bop25_gate(b,'!AILevel || var(56) = 0')
                if t in ('changestate','selfstate') and _bop25_attack_dest(_bop25_field(b,'value')) and (n is not None and (n<0 or re.search(r'(?im)^[ \t]*trigger\w*[ \t]*=.*\bailevel\b',b))):
                    b=_bop25_gate(b,'!AILevel || (var(56) = 0 && P2StateType != L)');counts['aiGates']+=1
                    # Remove impossible 0..999 random thresholds in discretionary attack transitions.
                    b,nr=re.subn(r'(?i)\(999\s*\*\s*100\)', '(AILevel * 65)',b);counts['random']+=nr
                    if n is not None and n>=0 and re.search(r'(?im)^[ \t]*trigger\w*[ \t]*=.*move(?:contact|hit)',b):
                        b=_bop25_gate(b,'!AILevel || GameTime % 4 = 0')
                # Prevent the unconditional chase controller from immediately consuming the rest window.
                if p.name=='IA.cns' and n==-2 and t=='selfstate' and 'cond(p2bodydist x > 60' in _bop25_field(b,'value'):
                    b=_bop25_gate(b,'var(56) = 0')
                return b
            _bop25_modify(p,change)
        assert counts['noJuggleFlag']==1 and counts['aiGates']>=20 and counts['recover']>=10,counts
        report['sanji']=counts
    # Add a modest, difficulty-scaled defensive reaction to known fighters' existing -2 state.
    for key in ('luffy','zoro','zoro_d','sanji','mihawk','whitebeard','kaido','rayleigh','law'):
        d=chars/key
        if not d.is_dir():continue
        scripts=_bop25_scripts(d)
        candidates=[p for p in scripts if re.search(rb'(?im)^[ \t]*\[statedef\s+-2\]',p.read_bytes())]
        # Daniel's guard is inherited; skip if a pack does not explicitly supply standing guard states.
        explicit=any(re.search(rb'(?im)^[ \t]*\[statedef\s+130\]',p.read_bytes()) for p in scripts)
        if key=='zoro_d' and not explicit:
            common_ref=re.search(rb'(?im)^[ \t]*stcommon[ \t]*=[ \t]*common1\.cns\s*$',(d/(key+'.def')).read_bytes())
            for common in (upstream/'content/data/common1.cns',upstream/'engine/data/common1.cns'):
                if common_ref and common.is_file() and re.search(rb'(?im)^[ \t]*\[statedef\s+130\]',common.read_bytes()):explicit=True;break
        if len(candidates)!=1 or not explicit:
            report.setdefault('defenseSkipped',[]).append(key);continue
        retreat={'zoro':70,'zoro_d':105,'sanji':70,'whitebeard':105,'kaido':105,'law':70}.get(key)
        spacing=''
        if retreat is not None and any(re.search(rb'(?im)^[ \t]*\[statedef\s+'+str(retreat).encode()+rb'\]',p.read_bytes()) for p in scripts):
            spacing='''
; BOP25: evade a committed attack if there is room, without interrupting a move.
[State -2, BOP25 tactical spacing]
type = SelfState
triggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive
triggerall = Ctrl && MoveType = I && StateType = S
triggerall = StateNo = 0 || StateNo = 20
triggerall = P2MoveType = A && P2StateType != L
triggerall = P2BodyDist X = [18,65] && BackEdgeBodyDist > 45
triggerall = !InGuardDist && GameTime % 11 = 0
trigger1 = Random < 60 + AILevel * 18
value = '''+str(retreat)+'\nctrl = 0\n\n'
            report.setdefault('spacing',[]).append(key)
        # CPU guard should not instantly release because no human holds Back.
        # Preserve the existing distance exit and human command behaviour.
        guard_exits=0
        for script_path in scripts:
            def guard_exit(n,kind,h,body):
                nonlocal guard_exits
                if kind!='state' or n not in (130,131,132) or _bop25_field(body,'type').lower()!='changestate' or _bop25_field(body,'value')!='140':return body
                rx=GUARD_EXIT_TRIGGER
                if rx.search(body) and not re.search(r'(?im)^[ \t]*trigger1[ \t]*=.*\bailevel\b',body) and re.search(r'(?im)^[ \t]*trigger2[ \t]*=[ \t]*!inguarddist',body):
                    guard_exits+=1
                    return rx.sub(lambda m:m[1]+'AILevel = 0 && '+m[2]+m[3],body,count=1)
                return body
            _bop25_modify(script_path,guard_exit)
        if guard_exits:report.setdefault('guardExitFixes',{})[key]=guard_exits
        _bop25_prepend(candidates[0],(_BOP25_SANJI_CONTROL if key=='sanji' else '')+_BOP25_GUARD+spacing)
        report.setdefault('defense',[]).append(key)
    print('V2.5 fairness:',json.dumps(report),flush=True)
    return report

# V2.7: installed-copy tuning. Original package files and full combat assets are not modified.
BOP27_NAMES={'luffy':'LUFFY','zoro':'ZORO · DR','zoro_d':'ZORO · V2','sanji':'SANJI','mihawk':'MIHAWK','whitebeard':'WHITEBEARD','kaido':'KAIDO','rayleigh':'RAYLEIGH','law':'LAW','kakashi':'KAKASHI','pain':'PAIN','guy':'MIGHT GUY','obito':'OBITO','itachi':'ITACHI','minato':'MINATO','madara':'MADARA','naruto':'NARUTO','sasuke':'SASUKE','randomselect':'RANDOM'}
BOP27_ONEPIECE={'luffy','zoro','zoro_d','sanji','mihawk','whitebeard','kaido','rayleigh','law'}

def bop27_def(directory):
    p=directory/(directory.name+'.def')
    if not p.is_file():return None
    out={};sec=''
    for line in p.read_text(encoding='latin1').splitlines():
        line=line.split(';',1)[0].strip()
        if line.startswith('['):sec=line.strip('[]').lower();continue
        if sec=='files' and '=' in line:
            k,v=line.split('=',1);out[k.strip().lower()]=v.strip().strip('"').replace('\\','/')
    return out

def bop27_path(directory,ref):
    # Resolve only within this character, with deterministic case-insensitive lookup.
    q=PurePosixPath(ref.replace('\\','/'))
    if not q.parts or q.is_absolute() or '..' in q.parts or ':' in str(q):
        raise ValueError(f'Invalid fighter file ref {directory.name}: {ref!r}')
    path=directory
    for part in q.parts:
        exact=path/part
        if exact.exists():path=exact;continue
        matches=[p for p in path.iterdir() if p.name.casefold()==part.casefold()] if path.is_dir() else []
        if not matches:raise FileNotFoundError(f'{directory.name}: missing {ref!r} (at {part!r})')
        if len(matches)!=1:raise ValueError(f'{directory.name}: ambiguous case-insensitive file ref {ref!r}')
        path=matches[0]
    if not path.is_file():raise FileNotFoundError(f'{directory.name}: not a file: {ref!r}')
    return path

def bop27_data(path,changes):
    raw=path.read_bytes().decode('latin1');m=re.search(r'(?im)^\s*\[data\][^\r\n]*',raw)
    if not m:raise ValueError('Missing fighter data '+str(path))
    n=re.search(r'(?m)^\s*\[',raw[m.end():]);end=m.end()+n.start() if n else len(raw)
    sec=raw[m.end():end];report={}
    for field,fn in changes.items():
        rx=re.compile(FIELD_PREFIX+re.escape(field)+r'[ \t]*=[ \t]*)(\d+)(?=[ \t]*(?:;|\r?$))')
        hit=rx.search(sec)
        if not hit:raise ValueError('No numeric '+field+' in '+str(path))
        old=int(hit[2]);new=fn(old) if callable(fn) else fn
        sec=rx.sub(lambda m:m[1]+str(new),sec,count=1);report[field]=[old,new]
    path.write_bytes((raw[:m.end()]+sec+raw[end:]).encode('latin1'));return report

def apply_bop27(upstream):
    chars=upstream/'content/chars';report={}
    for directory in sorted(chars.iterdir()):
        key=directory.name;refs=bop27_def(directory) if directory.is_dir() else None
        if key=='training' or not refs or not refs.get('cns'):continue
        changes={'life':lambda old:(old*3+1)//2}
        if key=='sanji':changes.update(attack=92,airjuggle=8)
        if key=='guy':changes.update(attack=82,defence=100,airjuggle=9)
        if key=='madara':changes.update(airjuggle=10)
        r={'stats':bop27_data(bop27_path(directory,refs['cns']),changes),'guard':0,'guardRelease':0,'attackCap':0,'power':0,'bossFlags':0,'pressure':0,'aiCommit':0,'regen':0,'punish':0}
        scripts=_bop25_scripts(directory)
        for p in scripts:
            def change(n,kind,h,b):
                if kind!='state':
                    # Ordinary aerial attacks need to consume a finite juggle budget.
                    if key in ('guy','sanji','madara') and kind=='statedef' and _bop25_normal(n) and _bop25_field(b,'movetype').upper()=='A' and _bop25_field(b,'juggle') in ('','0','1'):
                        b=_bop25_set(b,'juggle','3');r['pressure']+=1
                    return b
                t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value');flags=[_bop25_field(b,f).lower() for f in ('flag','flag2','flag3')];neg=n is not None and n<0
                # Upgrade existing injected defensive controller, not duplicate it.
                if 'bop25 tactical guard' in h.lower() or 'bop26 tactical guard' in h.lower():
                    b=b.replace('GameTime % 7 = 0','GameTime % 5 = 0').replace('Random < 65 + AILevel * 25','Random < 110 + AILevel * 40').replace('InGuardDist && P2MoveType = A','InGuardDist && (P2MoveType = A || (enemynear, NumProj) > 0)')
                    # Guard low attacks by crouching when already crouched; preserve native guard state.
                    b=_bop25_set(b,'value','ifelse(StateType = C,131,130)');r['guard']+=1
                if t=='changestate' and n in (130,131,132) and v=='140':
                    rx=GUARD_EXIT_TRIGGER
                    if rx.search(b) and re.search(r'(?im)^\s*trigger2\s*=\s*!inguarddist',b):
                        b=rx.sub(lambda m:m[1]+'AILevel = 0 && '+m[2]+m[3],b,count=1);r['guardRelease']+=1
                # Existing AI-only neutral normal attacks: prefer a safe punish window,
                # never force a state or alter human controls or special combos.
                if key not in ('sanji','guy','madara') and neg and t in ('changestate','selfstate') and v.isdigit() and 200<=int(v)<500 and re.search(r'(?im)^\s*triggerall\s*=.*\bctrl\b',b) and re.search(r'(?im)^\s*triggerall\s*=.*\bailevel\b',b):
                    updated=raise_neutral_threshold(b)
                    if updated!=b:
                        b=updated
                        r['punish']+=1
                if key not in ('sanji','guy','madara'):return b
                if t=='hitdef':
                    d=_bop25_field(b,'damage');m=re.fullmatch(r'(\d+)\s*(?:,\s*(\d+))?',d)
                    if m:
                        base=int(m[1]);guard=int(m[2]) if m[2] else None
                        cap=75 if _bop25_normal(n) else {'sanji':165,'guy':170,'madara':165}[key]
                        scaled= min(cap, round(base*({'sanji':.84,'guy':.78,'madara':.78}[key]))) if base>0 else 0
                        chip=min(guard,12) if guard is not None else None
                        if scaled!=base or chip!=guard:
                            b=_bop25_set(b,'damage',str(scaled)+(','+str(chip) if chip is not None else ''));r['attackCap']+=1
                    if not _bop25_field(b,'p2stateno') and not _bop25_field(b,'p1stateno') and (_bop25_normal(n) or key=='sanji' and n is not None and 1000<=n<3000):
                        if _bop25_field(b,'fall.recover')=='0':
                            b=_bop25_set(b,'fall.recover','1');b=_bop25_set(b,'fall.recovertime','14');r['pressure']+=1
                        if key=='sanji':b=_bop25_gate(b,'cond(IsHelper, !(root,AILevel) || (root,var(56)) = 0, !AILevel || var(56) = 0)')
                    power=_bop25_field(b,'getpower');m=re.fullmatch(r'(\d+)\s*(?:,\s*(\d+))?',power)
                    if m and int(m[1])>100:b=_bop25_set(b,'getpower','100,20');r['power']+=1
                if t=='attackmulset':
                    # Clamp transformation damage multipliers instead of removing the forms.
                    if v and not re.fullmatch(r'0(?:\.0+)?',v):
                        b=_bop25_set(b,'value','ifelse(('+v+') > 1.15,1.15,('+v+'))');r['attackCap']+=1
                if key=='guy' and neg and p.name=='IA.cns':
                    # Remove unconditional no-KO, no-juggle and unblockable flags. Keep animations and scripted supers.
                    if t=='assertspecial' and set(flags)&{'noko','nojugglecheck','unguardable','nostandguard','nocrouchguard','noairguard'}:
                        b=_bop25_set(b,'type','Null');r['bossFlags']+=1
                    if t=='nothitby' and re.search(r'(?im)^\s*trigger2\s*=\s*p2movetype\s*=\s*H',b):
                        b=re.sub(r'(?im)^([ \t]*trigger2[ \t]*=)[^\r\n]*',r'\1 0',b);r['bossFlags']+=1
                    if t=='lifeset' and v=='1':b=_bop25_set(b,'type','Null');r['bossFlags']+=1
                    if t=='powerset' and v.lower()=='powermax':b=_bop25_set(b,'value','0');r['power']+=1
                    if t=='poweradd' and v=='100':b=_bop25_set(b,'value','25');r['power']+=1
                    if t=='poweradd' and v=='3':b=_bop25_gate(b,'GameTime % 6 = 0');r['power']+=1
                    # The custom rush opener teleports directly to the enemy. Require a viable opening.
                    if t=='selfstate' and '15800 *' in v:
                        b=_bop25_gate(b,'P2MoveType != H && P2StateType != L && P2BodyDist X < 105 && GameTime % 7 = 0');r['aiCommit']+=1
                    if t=='selfstate' and 'var(43)' in v:
                        b=re.sub(r'(?im)^([ \t]*trigger2[ \t]*=[ \t]*)(ctrl \|\| stateno = 60 \|\| stateno = 21 \|\| stateno = 49)[^\r\n]*',lambda m:m[1]+'('+m[2]+') && P2StateType != L && P2MoveType != H && GameTime % 4 = 0',b);r['aiCommit']+=1
                    if t=='targetstate' and '70000' in v:
                        # Preserve custom hit reactions for actual cinematic moves only.
                        b=_bop25_gate(b,'StateNo >= 3000 && StateNo != [15000,15999]');r['pressure']+=1
                if key=='guy' and t=='targetlifeadd' and 'target,lifemax' in v.replace(' ','').lower():
                    b=_bop25_set(b,'value','-floor((target,lifemax) * 0.16)');r['attackCap']+=1
                if key=='guy' and t=='targetlifeadd' and '-var(4)' in v:
                    b=_bop25_set(b,'value','-ifelse(var(4)>140,140,var(4)) + 0 * (var(4):= 0)');r['attackCap']+=1
                if key=='madara' and neg and p.name=='IA.cns' and 'var(20) = 1' in b:
                    if t=='nothitby':b=_bop25_set(b,'type','Null');r['bossFlags']+=1
                    if t=='lifeadd' and v=='1':b=_bop25_gate(b,'GameTime % 90 = 0');r['regen']+=1
                    if t=='poweradd' and v=='5':b=_bop25_gate(b,'GameTime % 8 = 0');r['power']+=1
                if key=='sanji':
                    if 'BOP25 disengage' in h:
                        b=b.replace('var(55) >= 105','var(55) >= 65').replace('>= 12','>= 7');b=_bop25_set(b,'value','70');r['pressure']+=1
                    if t=='poweradd' and neg and v=='150':b=_bop25_set(b,'value','45');r['power']+=1
                    if t in ('changestate','selfstate') and neg and _bop25_attack_dest(v) and 'ailevel' in b.lower():
                        b=_bop25_gate(b,'!AILevel || (var(56) = 0 && P2StateType != L && GameTime % 5 = 0)');r['aiCommit']+=1
                    if t in ('hitdef','projectile') and n is not None and 1000<=n<3000 and not _bop25_field(b,'p2stateno'):
                        b=_bop25_gate(b,'cond(IsHelper, !(root,AILevel) || (root,var(56)) = 0, !AILevel || var(56) = 0)');r['pressure']+=1
                return b
            _bop25_modify(p,change)
        report[key]=r
    print('V2.7 tuning:',json.dumps(report),flush=True);return report

# Native roster cards are baked into the menu-only background: no new character SFF
# files, no combat hash changes and no external artwork requests at runtime.
def bop27_roster(roster):
    result=[];section=''
    for line in roster.read_text(encoding='latin1').splitlines():
        line=line.split(';',1)[0].strip()
        if not line:continue
        if line.startswith('['):section=line.lower();continue
        if section!='[characters]' or excluded_from_roster(line):continue
        ref=line.split(',',1)[0].strip().replace('\\','/').removeprefix('chars/');key=ref.split('/')[0].lower();result.append(key)
    return result

def pcx_portrait(payload,palette):
    from PIL import Image, ImageFile
    oldflag=ImageFile.LOAD_TRUNCATED_IMAGES
    try:
        ImageFile.LOAD_TRUNCATED_IMAGES=True
        with Image.open(io.BytesIO(payload)) as im:
            im.load()
            if palette is not None and im.mode in ('L','P'):
                # Shared-palette PCX records omit their own colors.
                # ACT stores the 256 RGB triples in reverse order.
                if len(palette)<768:raise ValueError('Truncated ACT palette')
                im.putpalette(b''.join(palette[j:j+3] for j in range(765,-1,-3)))
            out=im.convert('RGBA')
            if im.mode=='P':out.putalpha(im.point([0]+[255]*255,'L'))
            return out
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES=oldflag


def portrait_v1(data,wanted,palette):
    count,off=struct.unpack_from('<II',data,20)
    for _ in range(count):
        nxt,size,_,_,group,number,_=struct.unpack_from('<IIhhHHH',data,off)
        if size and (group,number) in wanted:
            return pcx_portrait(data[off+32:nxt or off+32+size],palette)
        if not nxt:break
        if nxt<=off:raise ValueError('Invalid sprite directory')
        off=nxt
    raise ValueError('Large portrait missing')


def portrait_palette(data,table,count,base,index):
    for _ in range(12):
        if index>=count:raise ValueError('invalid palette')
        _,_,_,index,off,size=SFF_PALETTE_ENTRY.unpack_from(data,table+index*SFF_PALETTE_ENTRY.size)
        if size:
            colors=data[base+off:base+off+size]
            rgb=bytearray(768)
            for j in range(min(256,len(colors)//4)):
                rgb[j*3:j*3+3]=colors[j*4:j*4+3]
            return bytes(rgb)
    raise ValueError('palette link cycle')


def portrait_rle(raw):
    indices=bytearray()
    pos=4
    while pos<len(raw):
        value=raw[pos]
        pos+=1
        if value&0xc0==0x40:
            if pos>=len(raw):raise ValueError('RLE portrait truncated')
            indices.extend([raw[pos]]*(value&0x3f))
            pos+=1
        else:
            indices.append(value)
    return bytes(indices)


def portrait_pixels(raw,fmt,width,height):
    from PIL import Image
    if fmt in (10,11,12):
        with Image.open(io.BytesIO(raw[4:])) as im:
            im.load()
            if im.mode!='P':return im.convert('RGBA')
            indices=im.tobytes()
    elif fmt==20:indices=zlib.decompress(raw[4:])
    elif fmt==0:indices=raw
    elif fmt==2:indices=portrait_rle(raw)
    elif fmt==4:indices=fighter_art()['lz5_pixels'](raw[4:],width*height)
    else:raise ValueError('Unsupported portrait format '+str(fmt))
    if len(indices)!=width*height:raise ValueError('portrait dimension mismatch')
    return Image.frombytes('P',(width,height),indices)


def portrait_v2(data,wanted):
    sprites,count,palettes,palette_count,local,_,shared,_=struct.unpack_from('<8I',data,36)
    for i in range(count):
        group,number,w,h,_,_,_,fmt,_,off,size,pal,flags=struct.unpack_from('<7HBBIIHH',data,sprites+28*i)
        if not size or (group,number) not in wanted:continue
        start=(shared if flags&1 else local)+off
        im=portrait_pixels(data[start:start+size],fmt,w,h)
        if im.mode!='P':return im
        im.putpalette(portrait_palette(data,palettes,palette_count,local,pal))
        im.info['transparency']=0
        return im.convert('RGBA')
    raise ValueError('Large portrait missing')


def bop27_portrait(data,wanted=None,palette=None):
    if len(data)<16 or data[:12]!=b'ElecbyteSpr\0':raise ValueError('bad portrait archive')
    if data[15]==1:
        return portrait_v1(data,{(9000,1)} if wanted is None else wanted,palette)
    if data[15]==2:
        return portrait_v2(data,{(9000,1),(9000,1010)} if wanted is None else wanted)
    raise ValueError('Unsupported portrait archive')


def bop27_layout(roster):
    keys=bop27_roster(roster);slots=len(keys)
    if slots<1:raise ValueError('No roster')
    cols=5 if slots<=25 else 8 if slots<=64 else 10 if slots<=170 else 20;rows=math.ceil(slots/cols);gap=9 if slots<=25 else 5
    cellw=min(136,(730-(cols-1)*gap)//cols);cellh=min(130,(475-(rows-1)*gap)//rows)
    if min(cellw,cellh)<22:raise ValueError('Roster requires paging')
    width=cols*cellw+(cols-1)*gap;height=rows*cellh+(rows-1)*gap
    return dict(keys=keys,slots=slots,cols=cols,rows=rows,cell=cellw,cellw=cellw,cellh=cellh,gap=gap,x=(1280-width)//2,y=123+(475-height)//2,width=width,height=height,roster=roster)

def bop27_select_art(layout):
    from PIL import Image,ImageDraw,ImageFont,ImageOps,ImageEnhance,ImageFilter
    im=Image.new('RGB',(1280,720),(9,13,23));d=ImageDraw.Draw(im)
    for y in range(720):
        t=y/720;d.line((0,y,1279,y),fill=(int(8+14*t),int(14+10*t),int(25+15*t)))
    # Arena-style diagonal light trails; static artwork, no runtime GPU cost.
    for j in range(17):
        x=j*91-260
        d.line((x,720,x+360,0),fill=(18+j%3*3,28+j%4*2,44+j%5*2),width=2 if j%4 else 5)
    # Modern graphic panels, angular silhouettes, cool/warm player accents.
    d.polygon([(0,87),(265,87),(239,606),(0,606)],fill=(16,32,49),outline=(44,111,157),width=2)
    d.polygon([(1015,87),(1280,87),(1280,606),(1041,606)],fill=(44,22,32),outline=(151,61,77),width=2)
    d.rectangle((0,0,1280,83),fill=(5,10,17));d.polygon([(0,0),(445,0),(402,83),(0,83)],fill=(23,35,51));d.line((0,83,1280,83),fill=(225,184,114),width=2)
    d.rectangle((0,621,1280,719),fill=(5,10,17));d.line((0,621,1280,621),fill=(63,76,97),width=1)
    def f(s,b=True):return ImageFont.truetype('DejaVuSans-Bold.ttf' if b else 'DejaVuSans.ttf',s)
    d.text((30,20),'BATTLE OF POWER',font=f(28),fill=(240,205,146));d.text((1250,25),'CHOOSE YOUR FIGHTER',font=f(22),fill=(224,231,242),anchor='ra')
    d.text((25,100),'PLAYER 01',font=f(20),fill=(113,211,255));d.text((1255,100),'PLAYER 02',font=f(20),fill=(255,136,148),anchor='ra')
    d.text((640,102),'SELECT ROSTER  /  '+str(layout['slots']-('randomselect' in layout['keys']))+' FIGHTERS',font=f(15),fill=(157,175,201),anchor='mm')
    chars=layout['roster'].parent.parent/'chars';w=layout['cellw'];h=layout['cellh'];loaded=[]
    for i,key in enumerate(layout['keys']):
        x=layout['x']+(i%layout['cols'])*(w+layout['gap']);y=layout['y']+(i//layout['cols'])*(h+layout['gap']);name=BOP27_NAMES.get(key,key.replace('_',' ').upper());accent=(87,185,247) if key in BOP27_ONEPIECE else (249,153,88) if key!='randomselect' else (222,193,123)
        d.rounded_rectangle((x,y,x+w-1,y+h-1),radius=5,fill=(23,34,52),outline=accent,width=2)
        d.polygon([(x,y),(x+25,y),(x,y+25)],fill=accent)
        labelh=24 if h>=90 else max(12,h//4);iw=w-6;ih=h-labelh-5
        try:
            if key=='randomselect':raise ValueError('Random slot')
            directory=chars/key;refs=bop27_def(directory)
            art=selection_art(directory,refs)
            if key=='kaido':
                menu=Path(__file__).resolve().parents[1]/'menu-background.png'
                if not menu.is_file():menu=Path(__file__).with_name('menu-background.png')
                if menu.is_file():
                    with Image.open(menu) as original:art=original.crop((560,0,742,160)).convert('RGBA')
            # Crop the high-resolution native face instead of magnifying 25px thumbnails.
            art=ImageOps.fit(art,(iw,ih),method=Image.Resampling.LANCZOS,centering=(.5,.32));base=Image.new('RGBA',art.size,(29,43,65,255));base.alpha_composite(art);im.paste(base.convert('RGB'),(x+3,y+3));loaded.append(key)
        except (ValueError,OSError,KeyError,StopIteration,struct.error,zlib.error,TypeError) as e:
            if key!='randomselect':print('V2.7 portrait fallback',key,str(e))
            d.text((x+w//2,y+ih//2),'?' if key=='randomselect' else name[:2],font=f(max(12,min(36,ih//2))),fill=accent,anchor='mm')
        d.rectangle((x+2,y+h-labelh-1,x+w-3,y+h-3),fill=(7,12,22));size=min(17,max(9,labelh-6))
        while size>8 and d.textlength(name,font=f(size))>w-8:size-=1
        d.text((x+w//2,y+h-labelh//2-2),name,font=f(size),fill=(244,247,252),anchor='mm');d.line((x+3,y+2,x+w-4,y+2),fill=accent,width=2)
    d.text((640,646),'D-PAD  MOVE    /    A  CONFIRM    /    ESC  BACK',font=f(17),fill=(197,209,226),anchor='mm')
    d.text((640,677),'ONE PIECE  •  NARUTO',font=f(13),fill=(133,153,181),anchor='mm')
    print('V2.7 portrait cards:',len(loaded),'/',layout['slots']-('randomselect' in layout['keys']),flush=True)
    buf=io.BytesIO();im.save(buf,format='PNG',optimize=True);return buf.getvalue()

# V2.8: CPU-only tactical priorities, using the pack's own entry states.
# Never grant energy, skip a transformation prerequisite, or force an attack during hitstun.
# Lists are ordered by preference, and are based on the installed V2.7 character definitions.
BOP28_PROFILES = {
 'luffy': {'form':[69999,10350], 'super':[3300,42500,640000,73000,71350,71500,71684], 'charge':[500,4499,6500,70499]},
 'zoro': {'super':[3000,1500], 'charge':[500]},
 'zoro_d': {'super':[3700,3500,3100,3200,3000,3600], 'charge':[265]},
 'sanji': {'form':[900], 'super':[3000], 'charge':[500,2500]},
 'mihawk': {'form':[99671], 'charge':[99605]},
 'rayleigh': {'form':[99671], 'charge':[99605]},
 'whitebeard': {'super':[3300,3100], 'charge':[500]},
 'kaido': {'form':[22200], 'super':[2029,20301], 'charge':[500]},
 'law': {'super':[3200,3100]}, # Law's state 500 is a taunt, not a charge.
 'guy': {'super':[3300,3400], 'charge':[500]}, # already begins in his pack's gated form
 'itachi': {'form':[2000,1600], 'super':[3000,1500], 'charge':[500]},
 'kakashi': {'form':[46000], 'super':[3000,1800,1700], 'charge':[500]},
 'madara': {'super':[3300,1803], 'charge':[500]}, # no disabled boss moves restored
 'minato': {'form':[810], 'super':[3100,3000], 'charge':[500]},
 'naruto': {'form':[40001,33001,900,701,1900,901,800], 'super':[3000,3100,3200,3300,3400,3500,3600,3700,3800,3900], 'charge':[500]},
 'obito': {'form':[3600,900], 'super':[3900,1500,3400,3200], 'charge':[500]},
 'pain': {'super':[1600,1500], 'charge':[500]},
 'sasuke': {'form':[46000], 'super':[3000,1800,1900], 'charge':[500]},
}
# Only these explicitly reviewed command-only entries may be exposed to the CPU.
BOP28_MANUAL={('guy',500),('guy',3300),('guy',3400),('sanji',500),('sanji',2500),('sanji',3000)}

def bop28_triggers(body):
    return [(m[1].lower(),m[2].strip()) for m in re.finditer(r'(?im)^[ \t]*(triggerall|trigger[0-9]+)[ \t]*=[ \t]*([^;\r\n]+)',body)]

def bop30_playable_dirs(upstream):
    # Discovery is for the actual selectable roster, never the training dummy,
    # unused upstream examples, or archived character directories.
    chars=upstream/'content/chars'; select=upstream/'content/data/select.def'
    allowed=set(bop27_roster(select)) if select.is_file() else None
    for directory in sorted(chars.iterdir()):
        key=directory.name.casefold()
        if not directory.is_dir() or key in ('training','randomselect'):continue
        if allowed is not None and key not in allowed:continue
        yield directory


def bop28_scripts(directory,refs,issues=None):
    # Do not import backups or modify shared engine scripts. Missing local paths
    # are explicit diagnostics instead of an unhandled StopIteration.
    files=[]; upstream=directory.parents[2]
    for key,ref in refs.items():
        if not ref or not (key in ('cmd','cns','stcommon','st') or re.fullmatch(r'st\d+',key)):continue
        try:p=bop27_path(directory,ref)
        except FileNotFoundError as e:
            # Stock common states may live outside the fighter and may have a ZSS
            # counterpart. They are intentionally not inputs to local AI patching.
            shared=ref.casefold() in ('common1.cns','common1.cns.zss') and key not in ('cmd','cns')
            if not shared and key not in ('cmd','cns'):
                for root in (upstream/BOP_CONTENT_DATA,upstream/'engine/data',upstream/'content'):
                    for name in (ref,ref+'.zss') if not ref.casefold().endswith('.zss') else (ref,):
                        try:bop27_path(root,name)
                        except FileNotFoundError:continue
                        shared=True;break
                    if shared:break
            if shared:
                print(f'V3.0 shared script left unchanged: {directory.name} [{key}] {ref}',flush=True)
                continue
            message=f'{directory.name} [{key}] {ref}: local script unavailable ({e})'
            if issues is None:raise FileNotFoundError(message) from e
            issues.append(message);print('WARNING: V3.0 '+message,flush=True)
            continue
        if p not in files:files.append(p)
    return files

# V2.9.8: preserve each native predicate except explicit input-only gates and pure RNG.
# Never remove combined command/form expressions that cannot be separated safely.
def bop298_input_parts(value):
    parts=[]; depth=0; quoted=False; begin=0; i=0
    while i<len(value):
        c=value[i]
        if c=='"':quoted=not quoted
        elif not quoted:
            if c=='(':depth+=1
            elif c==')':depth-=1
            elif depth==0 and value[i:i+2]=='||':return None
            elif depth==0 and value[i:i+2]=='&&':
                parts.append(value[begin:i].strip());i+=2;begin=i;continue
        i+=1
    if depth or quoted:return None
    parts.append(value[begin:].strip());return parts

def bop298_gate_parts(values,manual):
    kept=[];commands=0
    for v in values:
        if ':=' in v or re.fullmatch(r'0|false',v,re.I):return None
        if re.search(r'\bcommand\b',v,re.I):
            if not manual:return None
            # A disjunction composed exclusively of positive command checks is
            # input-only too. Never strip OR conditions that involve resources.
            alternatives=v.strip()
            if alternatives.startswith('(') and alternatives.endswith(')'):alternatives=alternatives[1:-1].strip()
            choices=alternatives.split('||')
            if all(re.fullmatch(r'command\s*=\s*"[^"]+"',x.strip(),re.I) for x in choices):
                if any(re.search(r'debug|cheat|testmode',x,re.I) for x in choices):return None
                commands+=1;continue
            parts=bop298_input_parts(v)
            if parts is None:return None
        elif manual and AI_LEVEL_TOKEN.search(v) and '&&' in v:
            parts=bop298_input_parts(v) or [v]
        else:parts=[v]
        for part in parts:
            if re.fullmatch(r'0|false',part,re.I):return None
            if re.fullmatch(r'command\s*=\s*"[^"]+"',part,re.I):
                if not manual or re.search(r'debug|cheat|testmode',part,re.I):return None
                commands+=1;continue
            if re.search(r'\bcommand\b',part,re.I):return None
            if re.fullmatch(r'!\s*ailevel|ailevel\s*(?:=|<=)\s*0|ailevel\s*<\s*1',part,re.I):
                if not manual:return None
                continue
            if re.fullmatch(r'(?i)random\s*(?:<=|>=|<|>|=)\s*\d+',part):continue
            kept.append(part)
    return kept,commands


# V4.1: source-audited route metadata. State numbers are specific to the
# installed character definitions (not interchangeable MUGEN packs).
BOP41_FORMS={'naruto':{701:'Sage Mode',800:'KCM',900:'KCM to Bijuu',901:'Bijuu Mode',1900:'Ashura Mode',1800:'One Tail',1700:'Four Tails',1600:'Six Tails',33001:'Kurama avatar',40001:'Kurama Susanoo avatar'},'luffy':{900:'Boundman',901:'Snakeman',5999:'Nightmare',69999:'Gear 5',13600:'TankMan'}}
BOP41_OVERRIDES={
 'naruto':{**{n:'form' for n in BOP41_FORMS['naruto']},**{n:'super' for n in range(3000,3901,100)}},
 'luffy':{**{n:'form' for n in BOP41_FORMS['luffy']},10350:'unclassified',70070:'mobility',70080:'mobility',70437:'special',3300:'super',73000:'super',43005:'super',66300:'super',66315:'super',66345:'super',1000:'special',1100:'special',1400:'special',1500:'special',1200:'special',1300:'counter',41499:'special',41501:'special',41502:'special',41649:'special',41651:'special',41849:'special',41851:'special',41000:'special',41101:'special',42000:'special',44000:'special',4999:'special'},
 'guy':{3300:'super',3400:'super',18001:'super',1400:'special',19000:'special',1500:'special',17100:'special',17800:'special',173200:'special'},
 'madara':{3300:'super',1600:'super',1803:'super',11700:'super'},
 'zoro':{3000:'super',1500:'super'},
 'zoro_d':{**{n:'special' for n in (2300,1900,1300,1800,2100,2200,2000,1600,1150,1700,1400,1140,1500,1100,1200,1000)},**{n:'super' for n in (3700,3500,3100,3200,3000,3600,3300)}},
 'sanji':{900:'form'},
}
BOP41_NAMES={'madara':{3300:'Tengai Ryusei (meteor)',1600:'Mini Tengai Ryuusei',1803:'Kanseitai Susanoo',11700:'Mugen Tsukuyomi'},'guy':{3300:'Asa Kujaku',3400:'Hirudora',18001:'Yagai (sets life to 1)',1400:'Sekizou Isoku',19000:'Sekizou Gosoku (command label)',1500:'Kage Buyo',17100:'Guillotine Drop',17800:'Omote Renge'},'luffy':{**BOP41_FORMS['luffy'],3300:'King Kong Gun',43005:'King Cobra',73000:'Bajrang Gun',70437:'Gear 5 down-Y attack'},'naruto':{**BOP41_FORMS['naruto'],3000:'Fuuton Rasen Shuriken',3100:'Sempou Cho Oodama Rasengan tarengan',3200:'Enton Rasen Shuriken',3300:'Bijuu Wakusey Rasen Shuriken',3400:'Yoton Rasen Shuriken',3500:'Senpo Cho Bijuu Rasen Shuriken',3600:'Oodama Rasengan 3Tails',3700:'Bijuudama',3800:'8Tails Beam',3900:'Final Rasengan'},'sanji':{900:'O-Soba Mask Mode'}}
# These share one actual technique, not three separate mastery targets.
BOP41_FAMILIES={'luffy':{41501:41499,41502:41499,41651:41649,41851:41849,4999:41101,10350:900},'naruto':{901:900}}

# V4.1.1 roster completion: named, source-verified entry points only. The
# original pack is still the authority on power, forms and helper conditions.
BOP42_REVIEW={
 'pain':{500:'charge',640:'special',1000:'special',1100:'special',1200:'special',1300:'special',1400:'special',1500:'super',1600:'super'},
 'itachi':{550:'form',1600:'form',2000:'form',46000:'form',400:'special',480:'special',1000:'special',1100:'special',1200:'special',1300:'special',1400:'special',1500:'super',1700:'super',3000:'super',3200:'super'},
 'kaido':{22200:'form',2029:'super',20301:'super',1200:'super',1906:'super',2021:'special',2025:'special',2026:'special',2028:'special',2049:'special',4255:'special',4259:'special',161600:'special'},
 'kakashi':{46000:'form',1000:'special',1100:'special',1200:'special',1251:'special',1300:'special',1400:'special',1500:'super',1600:'special',1700:'super',1800:'super',1900:'counter',2000:'special',3000:'super',660:'special',670:'special',12000:'special'},
 'law':{3000:'special',3100:'super',3200:'super'},
 'minato':{810:'form',1000:'special',1100:'special',1102:'mobility',1200:'special',1300:'special',1400:'special',1500:'special',30000:'special',30100:'special',30200:'special',30300:'special',30400:'special',30402:'mobility',30500:'special',3000:'super',3100:'super'},
 'obito':{900:'form',3600:'form',1000:'special',1100:'special',1200:'special',1300:'special',1400:'special',1500:'super',3000:'special',3100:'special',3200:'super',3300:'special',3400:'super',3500:'special',3520:'special',3700:'super',3800:'special',3900:'super'},
 'sasuke':{46000:'form',1000:'special',1100:'special',1200:'special',1300:'special',1400:'special',1500:'special',1600:'special',1680:'mobility',1700:'super',1800:'super',1900:'super',3000:'super'},
 'whitebeard':{1290:'special',1200:'super',1400:'special',1410:'special',1600:'special',1700:'special',3000:'super',3100:'super',3300:'super',3400:'super',33500:'super',11001:'super',33200:'special'},
}
BOP42_NAMES={'pain':{640:'Aerial Shinra Tensei',1000:'Shurado',1100:'Gakido Fujutsu Kyuin',1200:'Ningendo Kyukon no Jutsu',1300:'Jigokudo',1400:'Shinra Tensei',1500:'Chibaku Tensei',1600:'Full Shinra Tensei'},'itachi':{1200:'Katon no Jutsu',46000:'Perfect Susanoo'},'kakashi':{1500:'Suiton Suiryudan',12000:'Katon Gokakyu (alternate entry)'},'minato':{3000:'Shiki Fuujin (base)',3100:'Shiki Fuujin (awakened)'},'law':{3000:'Mess',3100:'Tact',3200:'Big Room'}}
for _k,_routes in BOP42_REVIEW.items():
    BOP41_OVERRIDES.setdefault(_k,{}).update(_routes)
for _k,_names in BOP42_NAMES.items():BOP41_NAMES.setdefault(_k,{}).update(_names)
# Distinct form variants of the same named technique share recency where the
# source labels and execution establish that relationship.
BOP41_FAMILIES.update({'minato':{30000:1000,30200:1200,30300:1300,30400:1100,30402:1102,3100:3000},'kakashi':{12000:1000},'whitebeard':{1410:1400}})
BOP41_ADAPTED=set(BOP41_OVERRIDES)


def bop41_audit_catalog(key,catalog,files):
    names=dict(BOP41_NAMES.get(key,{}))
    for p in files:
        if p.suffix.lower()!='.cmd':continue
        for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')):
            v=_bop25_field(b,'value')
            if k!='state' or n not in (-1,-2,-3) or not v.isdigit() or _bop25_field(b,'type').lower() not in ('changestate','selfstate'):continue
            m=re.match(r'\[state\s+[^,\]]+,\s*([^\]]+)\]',h,re.I)
            if m and re.search(r'\bcommand\b',b,re.I):names.setdefault(int(v),m[1].strip())
    for num,a in catalog.items():
        if num in names:a['name']=names[num]
        if num in BOP41_OVERRIDES.get(key,{}):
            kind=BOP41_OVERRIDES[key][num];a['kind']=kind;a['source']='audited';a['candidate']=kind in BOP30_KINDS
        a['family']=BOP41_FAMILIES.get(key,{}).get(num,num)
        if key=='majin_buu' and num in (400,620):a['family']=400
    return names

def bop41_rng(v):
    # Pure native probability throttles, not random branches that change game state.
    return bool(re.fullmatch(r'(?i)random\s*(?:<=|<)\s*[\d\s.*()/ailevl+\-]+',v.strip()))

def bop41_strip_rng(body):
    # Split only unambiguous ANDs, retaining every other predicate and OR.
    out=[]
    for line in body.splitlines(keepends=True):
        m=re.match(r'^([ \t]*trigger(?:all|\d+)[ \t]*=[ \t]*)([^;\r\n]+)(.*)$',line.rstrip('\r\n'),re.I)
        if not m:out.append(line);continue
        parts=bop298_input_parts(m[2]);kept=[x for x in parts if not bop41_rng(x)] if parts else None
        if kept is not None and len(kept)!=len(parts):out.append(m[1]+(' && '.join(kept) or '1')+'\n')
        else:out.append(line)
    return ''.join(out)

def bop41_reviewed_clone(key,kind,num,body,manual):
    # The human command routes are the authoritative alternative when the original
    # CPU uses a narrow or near-impossible random trigger. Keep actual form, meter,
    # helper, stance, contact and timing gates. Do not enable disabled entries.
    if key in BOP43_ROUTES:return bop43_clone(key,kind,num,body,manual)
    if key not in BOP41_ADAPTED:return None
    if kind not in ('form','super','special','counter','charge'):return None
    if key=='sanji' and kind not in ('form',):return None
    if key in BOP42_REVIEW:
        if num not in BOP42_REVIEW[key] and kind!='charge':return None
        # Prefer intact original CPU route geometry. Command alternatives are
        # considered separately only for the reviewed minato sealing techniques,
        # or when no safe native route exists (see the selector below).
        if key=='minato' and manual:
            spatial={3000:'P2BodyDist X >= 100',3100:'P2BodyDist X >= 100',1000:'P2BodyDist X < 30',1100:'P2BodyDist X = [50,90]',1200:'P2BodyDist X >= 100',1300:'P2BodyDist X >= 100',1400:'P2BodyDist X = [100,200]',1500:'P2BodyDist X < 20',30000:'P2BodyDist X = [75,150]',30100:'P2BodyDist X < 20',30200:'P2BodyDist X >= 150',30300:'P2BodyDist X = [50,150]',30400:'P2BodyDist X = [50,90]',30500:'P2BodyDist X <= 100'}.get(num)
            if spatial:body=_bop25_gate(body,spatial+' && P2BodyDist Y = [-20,10]')
        if key=='whitebeard' and num in (3000,3100,3300) and manual:return None
        if manual and kind in ('super','special') and key not in ('minato',):
            body=_bop25_gate(body,'P2BodyDist X = [-20,220] && P2BodyDist Y = [-65,35]')
    if key=='guy' and num==18001:
        # Actual Yagai unconditionally sets the root to 1 HP. It is a last resort.
        body=_bop25_gate(body,'Life <= LifeMax * 0.25')
    if key=='luffy' and num==5999 and manual:
        # Negative input modifier is only a human command selection discriminator.
        body=re.sub(r'(?im)^([ \t]*triggerall[ \t]*=[ \t]*)command\s*!=\s*"holddown"[^\r\n]*',r'\g<1>1',body)
    if key=='madara' and kind=='charge' and manual:body=_bop25_gate(body,'NumHelper(1220) < 1 && NumHelper(1350) < 1 && NumHelper(16080) < 1')
    if key=='madara' and num in (3300,1600,1803) and manual:return None # preserve native ranged geometry
    if kind=='charge' and not ((key=='zoro_d' and num==265) or (key in ('pain','madara','kakashi','naruto','zoro','whitebeard','minato') and num==500)):return None
    if key=='pain' and manual and kind!='charge':return None
    clone=bop28_clone(key,kind,num,bop41_strip_rng(body),manual,strict_manual=(manual and num not in BOP41_OVERRIDES.get(key,{}) and kind!='charge'),audited=True)
    # IA.cns -3 creates helper 700 only at explicit connection windows. Pain.cns
    # state 700 destroys it after 15 ticks or when root enters a new state.
    # The native specials allow Ctrl OR that helper. Keep its existing gates
    # and recover the legal attack-to-attack branch without inventing cancels.
    if key=='pain' and clone and kind in ('special','super') and num!=640 and re.search(r'(?i)ctrl\s*\|\|\s*numhelper\(700\)\s*>\s*0',body):
        groups={}
        for g,v in bop28_triggers(clone):
            if g!='triggerall':groups.setdefault(g,[]).append(v)
        branch='(StateNo = 200 || StateNo = 210 || StateNo = 220 || StateNo = 230 || StateNo = 300 || StateNo = 310 || StateNo = 320 || StateNo = 330 || StateNo = 400 || StateNo = 410 || StateNo = 420 || StateNo = 430 || StateNo = 1000 || StateNo = 1100 || StateNo = 1200 || StateNo = 1300 || StateNo = 1400)'
        extra=''
        for i,group in enumerate(groups.values(),len(groups)+1):
            if 'Ctrl' not in group or 'MoveType = I' not in group:continue
            vals=[v for v in group if v not in ('Ctrl','MoveType = I')]+['NumHelper(700) > 0',branch,'MoveType = A']
            extra+=''.join(f'trigger{i} = {v}\n' for v in vals)
        if extra:clone=clone.replace('value = '+str(num)+'\n',extra+'value = '+str(num)+'\n',1)
    return clone

def bop41_merge_routes(clones):
    # Branch-local globals: native variants remain separate OR groups, with no
    # crossed prerequisites. Only identical execution attributes may be merged.
    if not clones:return None
    first=clones[0];all_groups=[];commons=[]
    for c in clones:
        if any(_bop25_field(c,f)!=_bop25_field(first,f) for f in ('type','value','ctrl','anim','persistent')):continue
        common=[];groups={}
        for k,v in bop28_triggers(c):
            if k=='triggerall':common.append(v)
            else:groups.setdefault(k,[]).append(v)
        if groups:commons.append(common);all_groups.extend([common+g for g in groups.values()])
    if not all_groups:return None
    shared=[v for v in commons[0] if all(v in g for g in all_groups)]
    groups=[]
    for g in all_groups:
        g=list(dict.fromkeys(v for v in g if v not in shared))
        if g not in groups:groups.append(g)
    out=first[:first.index('\ntype')]+ '\ntype = '+_bop25_field(first,'type')+'\n'
    out+=''.join('triggerall = '+v+'\n' for v in shared)
    out+=''.join(''.join(f'trigger{i} = {v}\n' for v in g or ['1']) for i,g in enumerate(groups,1))
    for f in ('value','ctrl','anim','persistent'):
        v=_bop25_field(first,f)
        if v:out+=f+' = '+v+'\n'
    return out+'\n'

def bop28_clone(key,kind,num,body,manual=False,strict_manual=False,audited=False,universal=False):
    tr=bop28_triggers(body);glob=[];groups={}
    if not tr or _bop25_field(body,'type').lower() not in ('changestate','selfstate'):return None
    # Clones use normal hit-pause semantics even if the source ignores hit-pause.
    for k,v in tr:
        if k=='triggerall':glob.append(v)
        else:groups.setdefault(k,[]).append(v)
    g=bop298_gate_parts(glob,manual)
    if g is None:return None
    common,global_commands=g;viable=[];combo_flags=[]
    for conditions in groups.values():
        # Neutral decisions must not bypass combo-cancel, helper, hit or contact gates.
        combo=bop40_combo_group(common+conditions) and kind in ('super','special','counter')
        if not combo and any(re.search(r'\bmovehit\b|\bmovecontact\b|\bmoveguarded\b|\bnumhelper\(700\)',v,re.I) for v in conditions):continue
        choice=bop298_gate_parts(conditions,manual)
        if choice is None:continue
        kept,commands=choice
        if manual and not (commands+global_commands):continue
        # Only a known profile state with a native resource/form prerequisite can
        # acquire a new command-only CPU route. Reviewed older manual entries retain
        # their existing explicit exception; no new unreviewed states are invented.
        if manual and not universal and (key,num) not in BOP28_MANUAL and not re.search(r'\b(?:power|maxpower|powermax|life|var|fvar|map|stateno|prevstateno|numhelper)\b',' '.join(common+kept),re.I):continue
        if strict_manual and manual:
            # Newly discovered human-only routes must retain real resource/form gates.
            # In particular an unreviewed super must have a native power threshold.
            required=r'\bpower\s*(?:>=|>)' if kind=='super' else r'\b(?:power|life|var|fvar|map|numhelper)\b'
            if not re.search(required,' '.join(common+kept),re.I):continue
        viable.append(kept);combo_flags.append(combo)
    if not viable:return None
    if kind=='charge':
        # Preserve the existing safe downed-opponent charge opening.
        def widen(v):
            m=re.fullmatch(r'(?i)p2bodydist\s*x\s*(?:>=|>)\s*(\d+)',v)
            return '('+v+' || (P2StateType = L && P2BodyDist X >= '+str(max(75,int(m[1])//2))+'))' if m else v
        common=[widen(v) for v in common];viable=[[widen(v) for v in group] for group in viable]
        tactical=['Power < PowerMax','!InGuardDist','(enemynear, NumProj) = 0','P2MoveType != A','(P2BodyDist X >= 85 || (P2StateType = L && P2BodyDist X >= 50))','Random < 45']
    elif kind=='form':
        tactical=['Map(bop298_form_wait) <= 0','(Map(bop298_last_form) != '+str(num)+' || Map(bop298_repeat_form) <= 0)','(enemynear, NumProj) = 0','P2MoveType != A','(!InGuardDist || P2MoveType = H || P2StateType = L)','(P2BodyDist X >= 45 || P2MoveType = H || P2StateType = L || (P2MoveType = I && !InGuardDist && P2BodyDist X >= 25))','Random < ifelse(Life < LifeMax * 0.55,105,70)']
    elif kind=='counter':
        tactical=['(P2MoveType = A || Map(bop29_pressure) > 0.45)','(InGuardDist || P2BodyDist X <= 95)','Random < 45']
    elif kind=='mobility':
        tactical=['(P2MoveType = A || Map(bop29_ranged) > 0.40 || Map(bop29_pressure) > 0.50)','Random < 35']
    elif kind=='special':
        tactical=['P2StateType != L','(P2MoveType != A || P2BodyDist X >= 100)','Random < 38']
    else:
        tactical=['Map(bop298_super_wait) <= 0','(Map(bop298_last_super) != '+str(num)+' || Map(bop298_repeat_super) <= 0)','P2StateType != L','(P2MoveType != A || P2BodyDist X >= 100)','P2BodyDist X >= -10','Random < ifelse(Life < LifeMax * 0.30 || (enemynear, Life) < (enemynear, LifeMax) * 0.35,95,55)']
        if key=='luffy' and num==73000:tactical.remove('(P2MoveType != A || P2BodyDist X >= 100)')
        if manual:tactical+=['P2BodyDist X <= 150','P2BodyDist Y = [-55,35]']
    if key=='sanji' and kind=='charge':tactical+=['var(56) = 0']
    if audited:
        rng=[x for x in tactical if x.startswith('Random <')]
        if kind=='form':
            tactical=['Map(bop298_form_wait) <= 0','(enemynear, NumProj) = 0','(!InGuardDist || P2MoveType = H || P2StateType = L)','(Map(bop41_form) = 0 || Map(bop41_age) >= 420)']+rng
        elif kind in ('super','special'):
            tactical=['Map(bop298_super_wait) <= 0']+rng if kind=='super' else rng
            # Explicit native ranged geometry is preserved. For the Guy command
            # attacks (close-range techniques), avoid empty full-screen whiffs.
            if key=='guy':tactical+=['P2BodyDist X = [-30,300]']
            elif manual and key in ('zoro','zoro_d'):
                tactical+=['P2BodyDist X = [-30,300]']
        elif kind=='charge':
            tactical=['Power < PowerMax','!InGuardDist','(enemynear, NumProj) = 0','P2MoveType != A','(P2BodyDist X >= 100 || (Map(bop33_save) > 0 && P2StateType = L && P2BodyDist X >= 55))']+rng
    else:
        if key=='guy' and kind=='super':tactical+=['P2MoveType != H','P2BodyDist X <= 90']
        if key=='madara':tactical+=['P2MoveType != H','P2BodyDist X <= 220']
    # Use the native controller type, animation and explicit control setting.
    extra=''
    for field in ('anim','ctrl','persistent'):
        v=_bop25_field(body,field)
        if v:
            if ':=' in v:return None
            extra+=field+' = '+v+'\n'
    if not _bop25_field(body,'ctrl'):extra+='ctrl = 0\n'
    airgate=lambda v:bool(re.fullmatch(r'(?i)statetype\s*=\s*A',v.strip()))
    common_air=any(airgate(v) for v in common)
    airborne=common_air or any(airgate(v) for group in viable for v in group)
    if airborne and not common_air:viable=[group if any(airgate(v) for v in group) else group+['StateType != A'] for group in viable]
    neutral=['!IsHelper','AILevel > 0','RoundState = 2','Alive','StateType != L','NumEnemy > 0','StateNo != '+str(num)]
    viable=[group+(['MoveType = A'] if combo else ['Ctrl','MoveType = I']) for group,combo in zip(viable,combo_flags)]
    if not airborne:neutral.append('StateType != A')
    return ('\n[State -2, BOP28 '+kind+' '+str(num)+']\ntype = '+_bop25_field(body,'type')+'\n'+
      '\n'.join('triggerall = '+v for v in neutral+common+tactical)+'\n'+
      ''.join(''.join('trigger'+str(i)+' = '+v+'\n' for v in (group or ['1'])) for i,group in enumerate(viable,1))+
      'value = '+str(num)+'\n'+extra+'\n')


# V3.0: conservative discovery. State numbers are pack-local, not universal.
# Only loaded scripts and literal entry targets are eligible. Labels are hints,
# never proof that a state is safe to enter without its original trigger gates.
BOP30_KINDS=('form','super','charge','counter','mobility','special')
BOP30_PERSONALITIES={
 'luffy':('Improvisation',22,15,0,5,10,20), 'zoro':('Precision',0,27,8,24,0,8),
 'zoro_d':('Precision',0,27,8,24,0,8), 'sanji':('Speed and aerial pressure',8,12,-8,7,28,20),
 'mihawk':('Patient counterplay',6,20,8,32,5,0), 'rayleigh':('Measured efficiency',15,15,17,22,12,8),
 'whitebeard':('Heavy finishers',4,30,10,12,-4,15), 'kaido':('Power escalation',40,34,28,0,4,12),
 'law':('Tactical movement',4,14,10,23,27,15), 'guy':('Close-range risk',12,20,0,12,20,9),
 'itachi':('Defensive deception',12,20,14,30,15,0), 'kakashi':('Adaptable counters',12,19,12,25,16,10),
 'madara':('Battlefield control',20,23,6,15,4,9), 'minato':('Evasive precision',12,14,7,24,35,10),
 'naruto':('Progressive escalation',35,19,13,8,12,10), 'obito':('Evasion and timing',20,20,5,20,30,9),
 'pain':('Spacing and control',8,24,9,21,15,12), 'sasuke':('Opportunistic escalation',28,23,10,18,16,8),
}
BOP30_GENERIC=('Adaptive',12,12,8,12,12,10)

def bop30_discover(directory,files,known,extra_routes=()):
    defs={};blocks={};routes={};catalog={}
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')):
            if n is None:continue
            if k=='statedef' and n>=0:
                defs.setdefault(n,[]).append((h,b))
            elif k=='state' and n>=0:
                blocks.setdefault(n,[]).append((h,b))
            elif k=='state' and n in (-1,-2,-3) and _bop25_field(b,'type').lower() in ('changestate','selfstate'):
                dest=_bop25_field(b,'value')
                if dest.isdigit() and int(dest)>0:
                    routes.setdefault(int(dest),[]).append((p,h,b))
    for n,path,h,b in extra_routes:
        routes.setdefault(n,[]).append((path,h,b))
    names={n:k for k,nums in known.items() for n in nums}
    banned=re.compile(r'\b(?:debug|cheat|test\s*mode|disabled|unused|cancel|exit|revert|detransform|deactivate|intro|winpose|taunt)\b',re.I)
    patterns={
      'form':r'\b(?:transform(?:ation)?|awakening|power[ -]?up|form[ -]?(?:change|shift)|sage[ -]?mode|kurama[ -]?mode|gear[ -]?(?:second|third|fourth|fifth|[2345]))\b',
      'super':r'\b(?:ultimate|super(?:\s+attack|\s+move)?|hyper(?:\s+attack)?|finisher|desperation|ougi)\b',
      'charge':r'\b(?:power|energy|chakra|ki|meter)\s*[-_ ]?\s*charg(?:e|ing)\b|\bcharg(?:e|ing)\s+(?:power|energy|chakra|ki|meter)\b',
      'counter':r'\b(?:counter(?:attack)?|parry|reversal|reflect(?:ion)?)\b',
      'mobility':r'\b(?:teleport(?:ation)?|evade|evasion|dodge|substitution|shunshin|flash[ -]?step)\b',
      'special':r'\b(?:special[ -]?(?:attack|move)|special)\b',
    }
    # Bounded static search of explicitly referenced helper/continuation states.
    # No inference from arbitrary state numbers; helper attacks must reach actual hit logic.
    def indirect_attack(n):
        seen={n}; frontier=[n]
        for depth in range(3):
            nxt=[]
            for state in frontier:
                for _,body in blocks.get(state,[]):
                    typ=_bop25_field(body,'type').lower()
                    if typ in ('hitdef','projectile','reversaldef'):return True
                    dest=_bop25_field(body,'stateno' if typ=='helper' else 'value') if typ in ('helper','changestate') else ''
                    if dest.isdigit() and int(dest)>=200 and int(dest) not in seen and len(seen)<48:
                        seen.add(int(dest));nxt.append(int(dest))
            frontier=nxt
            if not frontier:break
        return False
    # Do not infer that a random state is a form just from its number or artwork.
    for n,rr in sorted(routes.items()):
        if n not in defs:continue
        known_kind=names.get(n); types={_bop25_field(b,'type').lower() for _,b in blocks.get(n,[])}
        attack=any(_bop25_field(b,'movetype').upper()=='A' for _,b in defs[n]) or bool(types&{'hitdef','projectile','reversaldef'})
        has_ai=False;has_cmd=False;safe_labels=[];gates=[]
        for _,h,b in rr:
            tr=bop28_triggers(b); predicates=' '.join(v for _,v in tr)
            if banned.search(h) or not re.search(r'\bailevel\b|\bcommand\b',predicates,re.I):continue
            has_ai|=bool(AI_LEVEL_TOKEN.search(predicates));has_cmd|=bool(re.search(r'\bcommand\b',predicates,re.I))
            # Use names in entry headers/command checks only. Do not mine comments in
            # unrelated states or helper effects for apparent transformation names.
            labels=h+' '+' '.join(re.findall(r'command\s*=\s*"([^"]+)"',predicates,re.I))
            if not banned.search(labels):safe_labels.append(labels.replace('_',' '))
            for _,v in tr:
                if re.search(r'\b(?:power|powermax|maxpower|life|var|fvar|map|numhelper|stateno)\b',v,re.I) and len(v)<180 and v not in gates:gates.append(v)
        text=' '.join(safe_labels)
        # Paid attacks are useful even when the pack uses a technique name rather
        # than the English words 'super' or 'special'. Require local attack evidence,
        # a literal native entry threshold and a matching native state/controller cost.
        thresholds=[int(m[1]) for v in gates if (m:=re.fullmatch(r'(?i)power\s*>=\s*(\d+)',v))]
        costs=[]
        for _,b in defs[n]:
            v=_bop25_field(b,'poweradd')
            if re.fullmatch(r'-[1-9]\d*',v):costs.append(-int(v))
        for _,b in blocks.get(n,[]):
            v=_bop25_field(b,'value')
            if _bop25_field(b,'type').lower()=='poweradd' and re.fullmatch(r'-[1-9]\d*',v):costs.append(-int(v))
        paid=min(max(thresholds,default=0),max(costs,default=0))
        if not attack and paid>=100 and text and not re.search(patterns['form'],text,re.I):
            attack=indirect_attack(n)
        kind=known_kind
        if not kind:
            if not attack and re.search(patterns['form'],text,re.I):kind='form'
            elif attack and re.search(patterns['super'],text,re.I):kind='super'
            elif types&{'poweradd','powerset'} and re.search(patterns['charge'],text,re.I):kind='charge'
            elif re.search(patterns['counter'],text,re.I) and (attack or 'nothitby' in types):kind='counter'
            elif re.search(patterns['mobility'],text,re.I) and not attack:kind='mobility'
            elif attack and re.search(patterns['special'],text,re.I):kind='special'
            elif attack and text and paid>=1000:kind='super'
            elif attack and text and paid>=100:kind='special'
            elif attack:kind='attack'
            else:kind='unclassified'
        # Report ambiguous entries but do not activate them. Multiple definitions
        # may have different prerequisites; do not add new routes for those.
        eligible=bool(known_kind or (n>=200 and len(defs[n])==1 and text and kind in BOP30_KINDS and (has_ai or kind in ('form','super','counter','mobility','special') and has_cmd)))
        if not known_kind and kind in ('form','super') and not gates:eligible=False
        catalog[n]={'state':n,'kind':kind,'source':'profile' if known_kind else 'discovered','candidate':eligible,'nativeAI':has_ai,'command':has_cmd,'requirements':gates[:12],'costEvidence':paid}
    return catalog

def bop30_path_selftest():
    import tempfile
    with tempfile.TemporaryDirectory(prefix='bop30-path-') as td:
        root=Path(td);chars=root/'content/chars';chars.mkdir(parents=True)
        data=root/BOP_CONTENT_DATA;data.mkdir();(data/'shared.cns.zss').write_text('shared untouched')
        (data/'select.def').write_text('[Characters]\nnaruto/naruto.def\nfuture/future.def\ntraining/training.def, exclude=1\nrandomselect\n')
        for key in ('naruto','future','training','unused'):
            d=chars/key;d.mkdir();(d/(key+'.def')).write_text('[Files]\ncmd=Moves.CMD\ncns=Core.cns\nstcommon=shared.cns\n'+('st1=missing/nested.cns\n' if key!='naruto' else 'st2=common1.cns.zss\n'))
            (d/'moves.cmd').write_text('[Statedef -1]\n[State -1, Transformation]\ntype=ChangeState\ntriggerall=!AILevel\ntriggerall=Power >= 1500\ntrigger1=var(3)=1\ntrigger1=command="transform"\nvalue=7700\nctrl=0\n')
            (d/'CORE.CNS').write_text('[Statedef -2]\n[Statedef 7700]\nmovetype=I\n')
        d=chars/'naruto';assert bop27_path(d,'core.cns').name=='CORE.CNS'
        for missing in ('missing.cns','missing/nested.cns','moves.cmd/nested.cns'):
            try:bop27_path(d,missing)
            except FileNotFoundError:pass
            else:raise AssertionError('Missing local path was accepted')
        try:bop27_path(d,'../other.cns')
        except ValueError:pass
        else:raise AssertionError('External path was accepted')
        refs=bop27_def(d);assert len(bop28_scripts(d,refs))==2
        bad=chars/'future';original=(bad/'CORE.CNS').read_bytes()
        report=apply_bop28(root);assert set(report)=={'naruto','future'}
        assert report['naruto']['form']==[7700],report['naruto']
        assert not report['future']['form'] and 'missing/nested.cns' in report['future']['skipped'][0][2]
        adaptive=apply_bop29(root);assert set(adaptive)=={'naruto','future'} and adaptive['future']['skipped']
        assert (bad/'CORE.CNS').read_bytes()==original
        assert (data/'shared.cns.zss').read_text()=='shared untouched'
    print('V3.0 script path, shared state and playable roster regression passed',flush=True)


def bop30_selftest():
    # Run a compact discovery/guard regression during the existing CI selftest.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='bop30-discovery-') as td:
        d=Path(td);cmd=d/'fixture.cmd';cns=d/'fixture.cns'
        cmd.write_text("[Statedef -1]\n[State -1, Transformation]\ntype=ChangeState\ntriggerall=!AILevel\ntriggerall=Power >= 1500\ntrigger1=var(3)=1\ntrigger1=command=\"transform\"\nvalue=7700\nctrl=0\n")
        cns.write_text('[Statedef -2]\n[Statedef 7700]\nmovetype=I\n')
        found=bop30_discover(d,[cmd,cns],{})
        assert found[7700]['kind']=='form' and found[7700]['candidate'], 'V3 ability discovery regression'
        body=next(b for _,_,n,k,h,b in _bop25_blocks(cmd.read_text()) if k=='state')
        a=bop28_clone('fixture','form',7700,body,True,True)
        assert a and 'Power >= 1500' in a and 'var(3)=1' in a and 'command=' not in a, 'V3 prerequisite preservation'
        assert bop28_clone('fixture','form',7700,body.replace('Power >= 1500','0'),True,True) is None, 'V3 disabled route was enabled'
        assert 'Map(bop30_cd_7700)' in bop30_tune_clone(a,'form',7700), 'V3 cooldown missing'
    print('V3.0 ability discovery and original gate selftest passed',flush=True)

def bop30_profile(key,report):
    name,*weights=BOP30_PERSONALITIES.get(key,BOP30_GENERIC)
    return {'personality':name,'weights':dict(zip(BOP30_KINDS,weights)),**report}

def bop30_tune_clone(clone,kind,num):
    # Own per-state recency, not just the previous ability of a given class.
    # All generated routes share the same cooldown table with observed native routes.
    clone=_bop25_gate(clone,'Map(bop30_cd_'+str(num)+') <= 0')
    if kind=='charge':clone=_bop25_gate(clone,'Power < PowerMax && (Power < PowerMax * 0.75 || Map(bop33_save) > 0)')
    return re.sub(r'(?im)(^[ \t]*triggerall[ \t]*=[ \t]*Random[ \t]*<[ \t]*)([^;\r\n]+)',lambda m:m[1]+'('+m[2].strip()+') + Map(bop30_'+kind+'_bias) - 18 * Map(bop30_seen_'+str(num)+')'+(' + 24 * Map(bop32_open)' if kind in ('super','special','counter','mobility','form') else ''),clone,count=1)

# No direct hitpoint, energy, damage, collision or winner modifications.
# All values below are preferences and timers consumed by native entry triggers.
# Pure, bounded observer shared with the native and WASM fixture tests. One
# update per simulation tick, independent of rendering speed or the round clock.
BOP_STALL_GO=r'''
type bopStallWatch struct {
 foreign,held,cycle,changes int32
 last,previous,anim,elem int32
 x,y float32
}

func (w *bopStallWatch) sample(own,paused,free bool,state,anim,elem int32,x,y float32) string {
 if paused {return ""}
 if !own {
  w.foreign++;w.held=0;w.cycle=0;w.changes=0
  if w.foreign==720 {return "foreignLock"}
  return ""
 }
 w.foreign=0
 if free || x!=w.x || y!=w.y {
  *w=bopStallWatch{last:state,previous:state,anim:anim,elem:elem,x:x,y:y}
  return ""
 }
 if state==w.last && anim==w.anim && elem==w.elem {w.held++} else {w.held=0}
 if state!=w.last {
  if state!=w.previous {w.cycle=0;w.changes=0}
  w.previous=w.last;w.last=state;w.changes++
 }
 w.cycle++;w.anim=anim;w.elem=elem
 if w.held==720 {return "heldAnimation"}
 if w.cycle>=720 && w.changes>=12 {w.cycle=0;w.changes=0;return "stateCycle"}
 return ""
}
'''

BOP30_GO=r'''
// Expansion-only: recover verified prolonged foreign-state or extreme-position stalls.
// No HP/meter edits. Native state transitions execute in CNS, not from render code.
func bop44Expansion(c *Char) bool {switch bop30Key(c) {case "shanks","akainu","fujitora","doflamingo","kid","lucci","ace","crocodile","kuma","katakuri","enel":return true};return false}
func bop44Watch(c *Char,m *bop29Memory,own bool) {
 c.mapArray["bop44_recover"]=0
 e:=c.p2();if e==nil || !e.alive() || sys.supertime>0 {m.bop44Stall=0;return}
 dx:=Abs(c.pos[0]*c.localscl-e.pos[0]*e.localscl)
 y:=c.pos[1]*c.localscl
 far:=dx>float32(sys.gameWidth)*2.25 || y < -float32(sys.gameHeight)*1.6 || y>float32(sys.gameHeight)*.5
 suspect:=(!own || far) && !c.bopCinematic()
 if !suspect || c.ss.no!=m.state || c.life!=m.life || (m.bop30Enemy==e.id && m.bop30EnemyLife!=e.life) {m.bop44Stall=0;return}
 m.bop44Stall++
 limit:=int32(720);if far {limit=480}
 if m.bop44Stall<limit {return}
 m.bop44Stall=0;c.mapArray["bop44_recover"]=1
 if far {c.mapArray["bop44_recover"]=2}
 bop29Event("expansionRecovery",c.gi().displayname,c.teamside+1,c.ss.no)
}
func bop30Bound(v,lo,hi float32) float32 {if v<lo{return lo};if v>hi{return hi};return v}
var bop30Sequence uint64 = uint64(time.Now().UnixNano())
func bop30NextStrategy() int {
 bop30Sequence+=0x9e3779b97f4a7c15
 z:=bop30Sequence;z=(z^(z>>30))*0xbf58476d1ce4e5b9;z=(z^(z>>27))*0x94d049bb133111eb
 return int((z^(z>>31))%4)
}
type bop30Ability struct {kind string; cdKey,seenKey string; rest int32}
type bop30ProfileData struct {weights [6]float32; abilities map[int32]bop30Ability}
func bop30Key(c *Char) string {return strings.ToLower(strings.TrimSuffix(path.Base(strings.ReplaceAll(c.gi().def,"\\","/")),".def"))}
// Record actual attacks, including the native AI path that bypasses ranking.
// Refresh until recovery so a slow swing cannot outlive its own repeat guard.
func bopTrackBasic(c *Char,tick int32) {
 // Keep the break between techniques through their multi-state follow-through.
 if c.ss.moveType!=MT_A {c.mapArray["bop_burst_active"]=0}
 if c.mapArray["bop_burst_active"]>0 {
  c.mapArray["bop_burst_until"]=float32(tick+1+90)
 }
 switch c.ss.no {
 case 200,210,230,240,600,610:
  c.mapArray["bop_last_basic"]=float32(c.ss.no)
  wait:=int32(30)
  if c.ss.no==210 || c.ss.no==240 {wait=75}
  c.mapArray["bop_basic_until"]=float32(tick+1+wait)
 }
}
func bop30Tick(c *Char,m *bop29Memory,tick int32) {
 if !m.bop30Ready {
  key:=bop30Key(c)
  m.bop30Ready=true;m.bop30Profile,m.bop30Known=bop30Profiles[key]
  m.bopVaryBasics=key=="whitebeard" || key=="whitebeard_prime"
  if !m.bop30Known {return}
  if c.mapArray==nil {c.mapArray=make(map[string]float32)}
  m.bop30Strategy=bop30NextStrategy();m.bop30Until=make(map[int32]int32);m.bop30Power=c.getPower()
  m.bop41SeenForms=make(map[int32]bool);m.bop41Since=tick;m.bop41Form=-1
  c.mapArray["bop41_form"]=0;c.mapArray["bop41_age"]=0;c.mapArray["bop41_rotate"]=0
  m.bop42LastUse=make(map[int32]int32);m.bop42Recent=make(map[int32]int32);m.bop40Tried=make(map[int32]int32);m.bop40Eligible=make(map[int32]bool);m.bop40Ready=make(map[int32]bool)
  c.mapArray["bop40_goal"]=0;c.mapArray["bop33_save"]=0;c.mapArray["bop40_clock"]=0
  if m.bopVaryBasics {c.mapArray["bop_basic_until"]=0;c.mapArray["bop_burst_until"]=0;c.mapArray["bop_burst_active"]=0}
  for _,r:=range bop33Routes[bop30Key(c)] {c.mapArray[r.eligible]=0;c.mapArray[r.ready]=0;c.mapArray[r.key]=0}
  m.bop31Start=tick;m.bop31Phase=-1;m.bop31LastEntry=-1;m.bop31Form=-1;m.bop31Counts=make(map[int32]int32)
  for _,a:=range m.bop30Profile.abilities {c.mapArray[a.cdKey]=0;c.mapArray[a.seenKey]=0}
  if c.getAILevel()>0 {bop29Event("strategy",c.gi().displayname,c.teamside+1,int32(m.bop30Strategy))}
 }
 if !m.bop30Known {return};profile:=m.bop30Profile
 if c.mapArray==nil {c.mapArray=make(map[string]float32)}
 own:=c.ss.sb.playerNo==c.playerNo
 c.mapArray["bop33_own"]=0;if own {c.mapArray["bop33_own"]=1}
 c.mapArray["bop40_clock"]=float32(tick+1)
 if m.bopVaryBasics && own && c.getAILevel()>0 {bopTrackBasic(c,tick)}
 // Observe only. Never cancel a throw, force an idle state or edit life.
 elem:=int32(-1);if c.anim!=nil {elem=c.anim.curelem}
 paused:=sys.supertime>0 || c.pauseBool || c.pause() || c.hitPause()
 free:=c.ctrl() || c.inGuardState() || c.ss.stateType==ST_L
 if event:=m.bopStall.sample(own,paused,free,c.ss.no,c.animNo,elem,c.pos[0],c.pos[1]);event!="" {
  bop29Event(event,"",c.teamside+1,c.ss.no)
 }
 if bop44Expansion(c) {bop44Watch(c,m,own)}
 if own {
  if a,ok:=profile.abilities[c.ss.no];ok {
   if m.bopVaryBasics && c.getAILevel()>0 && (a.kind=="super" || a.kind=="special") {
    c.mapArray["bop_burst_active"]=1
    c.mapArray["bop_burst_until"]=float32(tick+1+90)
   }
   // Start the recovery window after the active ability finishes, not while it is still animating.
   extra:=int32(0)
   if a.kind!="charge" && (bop41Adapted(c) || a.kind=="special" || a.kind=="super") {
    extra=Min(m.bop42Recent[c.ss.no],int32(4))*35
   }
   m.bop30Until[c.ss.no]=tick+a.rest+extra;c.mapArray[a.cdKey]=1
  }
 }
 for n,until:=range m.bop30Until {if tick>=until {delete(m.bop30Until,n);c.mapArray[profile.abilities[n].cdKey]=0}}
 // Track pressure and life changes; losing momentum changes preferences, not stats.
 e:=c.p2(); ownLoss:=Max(int32(0),m.life-c.life);enemyLoss:=int32(0)
 if e!=nil {
  if m.bop30Enemy==e.id {enemyLoss=Max(int32(0),m.bop30EnemyLife-e.life)}
  m.bop30Enemy=e.id;m.bop30EnemyLife=e.life
  if bop29Kind(e)=="form" {m.bop30Threat=1} else {m.bop30Threat*=.9995}
 }
 m.bop30Momentum=bop30Bound(m.bop30Momentum*.985+float32(enemyLoss-ownLoss)*.006,-1,1)
 if e!=nil && c.getAILevel()>0 && !paused {
  gap:=Abs(c.distX(e,c))
  m.tactics.observe(e.id,e.ss.no,tick,e.ss.moveType==MT_A && e.ss.sb.playerNo==e.playerNo,e.ss.stateType==ST_A,gap>110)
 }
 bop31Observe(c,m,tick,enemyLoss)
 if own && c.ss.no!=m.state {
  if _,ok:=profile.abilities[c.ss.no];ok {
   last,seen:=m.bop42LastUse[c.ss.no]
   if !seen || tick-last>900 {m.bop42Recent[c.ss.no]=0}
   m.bop42Recent[c.ss.no]++
   m.bop42LastUse[c.ss.no]=tick
  }
 }
 bop41Track(c,m,tick)
 bopStrategyTick(c,m,e,tick,own,paused)
 m.bop30Damage+=ownLoss;m.bop30Ticks++
 power:=c.getPower();gain:=Max(int32(0),power-m.bop30Power);spent:=Max(int32(0),m.bop30Power-power);m.bop30Power=power
 m.bop30Gain+=gain;m.bop30Spend+=spent
 if c.ss.moveType==MT_I && bop29Kind(c)!="charge" {m.bop30IdleGain+=gain}
 if c.powerMax>0 {m.bop30MeterSum+=int32(1000*bop30Bound(float32(power)/float32(c.powerMax),0,1));if power>=c.powerMax {m.bop30Full++}}
 if c.ss.moveType==MT_H || c.ss.stateType==ST_L {m.bop30Stun++;m.bop32StunRun++;m.bop32StunPeak=Max(m.bop32StunPeak,m.bop32StunRun)} else {m.bop32StunRun=0}
 if own && c.ss.moveType==MT_A {m.bop30Attack++}
 if m.bop30Ticks>=60 {
  bop29Event("stunPeak","",c.teamside+1,m.bop32StunPeak)
  bop29Event("sampleTicks","",c.teamside+1,m.bop30Ticks);bop29Event("stunTicks","",c.teamside+1,m.bop30Stun);bop29Event("attackTicks","",c.teamside+1,m.bop30Attack);bop29Event("damageTaken","",c.teamside+1,m.bop30Damage)
  bop29Event("energyGain","",c.teamside+1,m.bop30Gain);bop29Event("energySpent","",c.teamside+1,m.bop30Spend);bop29Event("idleGain","",c.teamside+1,m.bop30IdleGain);bop29Event("meterSum","",c.teamside+1,m.bop30MeterSum);bop29Event("fullMeterTicks","",c.teamside+1,m.bop30Full)
  m.bop30Ticks=0;m.bop30Stun=0;m.bop30Attack=0;m.bop30Damage=0;m.bop30Gain=0;m.bop30Spend=0;m.bop30IdleGain=0;m.bop30MeterSum=0;m.bop30Full=0
 }
 // Cheap bounded biases updated at 10Hz; native command predicates remain final.
 if c.getAILevel()<=0 {return}
 if tick%6!=0 && m.state!=-999 && m.plan.reading.recheck!=tick {return}
 w:=profile.weights
 switch m.bop30Strategy {
 case 0:w[0]+=24;w[2]+=12 // escalation
 case 1:w[3]+=27;w[4]+=16 // counterplay
 case 2:w[1]+=25;w[2]+=18 // energy and finishers
 case 3:w[5]+=22;w[4]+=17 // mobility and mixups
 }
 w[0]+=24*m.bop30Threat-24*m.bop30Momentum-18*m.pressure
 w[1]+=30*m.charging-24*m.guarded-13*m.pressure
 if e!=nil && e.ss.moveType==MT_H && e.ss.stateType!=ST_L {w[1]+=22}
 if e!=nil && e.ss.stateType==ST_L {w[1]-=18;w[0]+=18;w[2]+=15}
 w[2]-=32*m.pressure+23*m.ranged
 w[3]+=50*m.pressure+17*m.aerial-16*m.bop30Momentum
 w[4]+=36*m.ranged+24*m.pressure
 w[5]+=20*m.charging-16*m.guarded
 if e!=nil {
  m.tactics.adapt(tick,&w)
  gap:=Abs(c.distX(e,c))
  opening:=e.ss.stateType!=ST_L && (e.ss.moveType==MT_H || (e.ss.moveType==MT_I && !e.ctrl()))
  bopOpportunity(&w,gap,power,c.powerMax,e.ss.moveType==MT_A,opening)
 }
 bop31Preferences(c,m,e,tick,&w)
 opening:=float32(0)
 if e!=nil && (e.ss.moveType==MT_H && e.ss.stateType!=ST_L || tick<m.bop31FollowUntil) {opening=1}
 c.mapArray["bop32_open"]=opening
 for i,k:=range []string{"form","super","charge","counter","mobility","special"} {c.mapArray["bop30_"+k+"_bias"]=bop30Bound(w[i],-35,145)}
 c.mapArray["bop30_defense_bias"]=bop30Bound(w[3]+w[4]*.3,-20,105)
}
'''

BOP31_GO='\n// V3.1: use observed state transitions to bias, never force, legal native abilities.\nfunc bop31Observe(c *Char,m *bop29Memory,tick,enemyLoss int32) {\n own:=c.ss.sb.playerNo==c.playerNo\n if m.bop31LastEntry>=0 && (!own || c.ss.no!=m.bop31LastEntry) {\n  if !own || c.ss.moveType==MT_H {bop29Event("interrupted","",c.teamside+1,m.bop31LastEntry)}\n  // Followup opportunity only after leaving a recognized setup state normally.\n  if own && c.ss.moveType!=MT_H && (m.bop31Settled || m.bop31Damaged || tick-m.bop31EntryAt>=4) && (m.bop31LastKind=="counter" || m.bop31LastKind=="mobility" || m.bop31LastKind=="special") {\n   m.bop31FollowUntil=tick+150;m.bop31FollowKind=m.bop31LastKind;m.bop32FollowState=m.bop31LastEntry;bop29Event("followOpportunity","",c.teamside+1,m.bop31LastEntry)\n  }\n  if !own || c.ss.moveType==MT_H {m.bop31FollowUntil=0}\n  m.bop31LastEntry=-1\n }\n if !own || c.ss.moveType==MT_H {m.bop31FollowUntil=0}\n if own && c.ss.no!=m.state {\n  if c.ss.moveType==MT_A && bop29Kind(c)=="" {bop29Event("unclassifiedAttack","",c.teamside+1,c.ss.no)}\n  if a,ok:=m.bop30Profile.abilities[c.ss.no];ok {\n   if tick<m.bop31FollowUntil && (a.kind=="super" || a.kind=="special" || a.kind=="counter") && c.ss.no!=m.bop32FollowState {\n    bop29Event("sequence","",c.teamside+1,c.ss.no);m.bop31FollowUntil=0\n   }\n   m.bop31LastEntry=c.ss.no;m.bop31LastKind=a.kind;m.bop31EntryAt=tick;m.bop31Settled=false;m.bop31Damaged=false\n   m.bop31Counts[c.ss.no]++\n   c.mapArray[a.seenKey]=float32(Min(m.bop31Counts[c.ss.no],int32(5)))\n   if a.kind=="form" {m.bop31Form=c.ss.no;m.bop31FormAt=tick}\n  }\n }\n if m.bop31LastEntry>=0 && own && c.ss.no==m.bop31LastEntry {\n  if !m.bop31Settled && tick-m.bop31EntryAt>=12 {m.bop31Settled=true;bop29Event("sustained","",c.teamside+1,m.bop31LastEntry)}\n  if !m.bop31Damaged && enemyLoss>0 && (m.bop31LastKind=="super" || m.bop31LastKind=="special" || m.bop31LastKind=="counter") {m.bop31Damaged=true;bop29Event("damageWindow","",c.teamside+1,m.bop31LastEntry)}\n }\n if c.getAILevel()<=0 {return}\n // Sample broad decision blockers once per second; these are not exact native predicates.\n if tick%60==0 {\n  if own && c.ss.moveType==MT_I && c.ss.stateType!=ST_L {bop29Event("neutralSample","",c.teamside+1,1)}\n  if c.ss.moveType!=MT_I || !own {bop29Event("busySample","",c.teamside+1,1)}\n  if c.powerMax>0 && c.getPower()*4<c.powerMax {bop29Event("lowMeterSample","",c.teamside+1,1)}\n  if len(m.bop30Until)>0 {bop29Event("cooldownSample","",c.teamside+1,1)}\n  bop29Event("decisionSample","",c.teamside+1,1)\n }\n}\nfunc bop31Preferences(c *Char,m *bop29Memory,e *Char,tick int32,w *[6]float32) {\n hp:=float32(c.life)/float32(Max(int32(1),c.lifeMax))\n age:=tick-m.bop31Start;phase:=int32(0)\n if age>=480 || hp<.78 {phase=1};if age>=1080 || hp<.50 || m.bop30Threat>.55 {phase=2};if hp<.22 || (age>=1800 && hp<.45) {phase=3}\n // Phases can escalate but never force an attack, grant energy or skip prerequisites.\n if phase>m.bop31Phase {m.bop31Phase=phase;bop29Event("phase",c.gi().displayname,c.teamside+1,phase)}\n phase=m.bop31Phase\n switch phase {case 0:w[3]+=10;w[4]+=9;case 1:w[5]+=22;case 2:w[0]+=34;w[1]+=15;case 3:w[0]+=40;w[1]+=35;w[3]+=30;w[4]+=10}\n // A recently observed transformation is evidence of a form transition, not proof\n // of a persistent form variable. Keep the tactical bias time-bounded.\n if m.bop31Form>=0 && tick-m.bop31FormAt<720 {\n  switch bop30Key(c) {\n  case "kaido":w[4]+=18;w[5]+=10;w[3]+=18\n  case "guy":w[1]+=20;w[3]+=22\n  case "madara":w[5]+=22;w[1]+=18\n  case "luffy":w[4]+=24;w[5]+=18\n  case "naruto","sasuke":w[1]+=25;w[5]+=16\n  default:w[1]+=15;w[5]+=12\n  }\n }\n if tick<m.bop31FollowUntil && e!=nil && e.ss.stateType!=ST_L {\n  if m.bop31FollowKind=="mobility" {w[3]+=18;w[5]+=28}\n  if m.bop31FollowKind=="counter" || e.ss.moveType==MT_H {w[1]+=38;w[5]+=22}\n  if m.bop31FollowKind=="special" && e.ss.moveType==MT_H {w[1]+=28}\n }\n // High meter should favour spending rather than repeated charging; use only native predicates.\n if c.powerMax>0 {\n  meter:=float32(c.getPower())/float32(c.powerMax)\n  if meter>=.72 {w[2]-=55;w[1]+=35;w[0]+=14}\n  if meter>=.92 {w[1]+=30;w[5]+=10}\n }\n switch bop30Key(c) {\n case "luffy","whitebeard","mihawk","zoro","zoro_d","kakashi":w[1]+=22;w[5]+=18\n case "sanji":w[2]-=20;w[1]+=22\n case "guy":w[3]+=18;w[2]-=12\n }\n // Unused routes retain exploration preference via the existing per-state seen map.\n // Avoid spending meter into obvious pressure; preserve native eligibility.\n if e!=nil && e.ss.moveType==MT_A && m.pressure>.65 {w[1]-=22;w[3]+=20}\n if hp<.10 {w[3]+=18;w[1]+=12}\n}\n'


def patch_bop31_audio(src):
    p=src/'sound.go';text=p.read_text()
    # Both native music entry paths use this resampler. If the port changes, keep
    # original audio rather than failing a build for an optional cosmetic feature.
    anchor='bgm.sampleRate, dstFreq, bgm.volctrl)'
    hits=text.count(anchor)
    if hits==2:
        p.write_text(text.replace(anchor,'bgm.sampleRate, dstFreq, &bop31BgmDucker{source: bgm.volctrl, gain: 1})'))
        print('V3.1 native BGM ducking enabled (2 music paths)',flush=True)
    else:
        print(f'WARNING: V3.1 native BGM ducking unavailable; expected 2 music paths, found {hits}',flush=True)
    (src/'bop31_audio.go').write_text('package main\nimport ("sync/atomic"; "time"; "github.com/gopxl/beep/v2")\nvar bop31DuckUntil atomic.Int64\nfunc bop31Ducking(kind string) {\n var ms int64\n switch kind {case "form":ms=650;case "super":ms=470;case "clash":ms=550;case "ko":ms=1000;default:return}\n deadline:=time.Now().UnixMilli()+ms\n for {old:=bop31DuckUntil.Load();if old>=deadline || bop31DuckUntil.CompareAndSwap(old,deadline) {return}}\n}\ntype bop31BgmDucker struct {source beep.Streamer; gain float64}\nfunc (d *bop31BgmDucker) Stream(samples [][2]float64)(int,bool) {\n n,ok:=d.source.Stream(samples)\n target:=1.0;if time.Now().UnixMilli()<bop31DuckUntil.Load(){target=.60}\n // Smooth transition over a short block; no per-sample clock, no locks or extra buffers.\n for i:=0;i<n;i++ {d.gain+=(target-d.gain)*.0015;samples[i][0]*=d.gain;samples[i][1]*=d.gain}\n return n,ok\n}\nfunc (d *bop31BgmDucker) Err() error {return d.source.Err()}\n')


# V3.3: one bounded native decision scan. All eligible routes compete on rank,
# rather than the first matching controller winning. Only generated routes change.
# V4.0: preserve native cancel conditions and keep all modifications confined to
# root CPU entry controllers. No implicit state jumps, synthetic form flags or costs.
def bop40_combo_group(values):
    # Require an actual current-state whitelist AND an explicit contact/time
    # condition. A state buried in an unrelated OR is not a safe cancel gate.
    def unwrap(v):
        v=v.strip()
        while v.startswith('(') and v.endswith(')'):
            depth=0;whole=True
            for i,ch in enumerate(v):
                if ch=='(':depth+=1
                elif ch==')':depth-=1
                if depth==0 and i<len(v)-1:whole=False;break
            if not whole:break
            v=v[1:-1].strip()
        return v
    def split(v):
        v=unwrap(v);parts=bop298_input_parts(v)
        if parts and len(parts)>1:return [q for part in parts for q in split(part)]
        return [v]
    parts=[q for v in values for q in split(v)]
    def state_list(v):
        choices=v.split('||')
        return all((m:=re.fullmatch(r'(?i)stateno\s*=\s*(\d+)',unwrap(x))) and int(m[1])>=200 for x in choices)
    contact=r'(?i)(?:helper\(\s*\d+\s*\)\s*,\s*)?(?:movecontact|movehit|moveguarded)(?:\s*(?:=\s*1|>\s*0|>=\s*1))?'
    timing=r'(?i)time\s*(?:>=|>|=)\s*\d+'
    return any(state_list(q) for q in parts) and any(re.fullmatch(contact,q) or re.fullmatch(timing,q) for q in parts) and not any(':=' in q for q in parts)

def bop40_merge_combo(clone,alt):
    # Native alternatives are combined as DNF only if identical execution fields.
    b=clone; a=alt
    if any(_bop25_field(a,f)!=_bop25_field(b,f) for f in ('type','value','ctrl','anim','persistent')):return b
    def parts(t):
        common=[];groups={}
        for k,v in bop28_triggers(t):
            if k=='triggerall':common.append(v)
            else:groups.setdefault(k,[]).append(v)
        return common,list(groups.values())
    bc,bg=parts(b);ac,ag=parts(a)
    # Merging heterogeneous globals can move a native condition into a different
    # branch. Preserve it verbatim inside that branch; common tactical gates stay global.
    ag=[g for g in ag if 'MoveType = A' in g]
    if not ag:return b
    shared=[v for v in bc if v in ac];bg=[[v for v in bc if v not in shared]+g for g in bg];ag=[[v for v in ac if v not in shared]+g for g in ag]
    for g in ag:
        if g not in bg:bg.append(g)
    first=b[:b.index('\ntype')];out=first+'\ntype = '+_bop25_field(b,'type')+'\n'
    out+=''.join('triggerall = '+v+'\n' for v in shared)
    out+=''.join(''.join(f'trigger{i} = {v}\n' for v in g) for i,g in enumerate(bg,1))
    for f in ('value','ctrl','anim','persistent'):
        v=_bop25_field(b,f)
        if v:out+=f+' = '+v+'\n'
    return out+'\n'

def bop41_family_gate(r,num):
    item=next((a for a in r.get('catalog',[]) if a['state']==num),None)
    if not item or item.get('kind') not in ('super','special'):return ''
    family=item.get('family',num)
    members=[a['state'] for a in r.get('catalog',[]) if a.get('family',a['state'])==family and a['state']!=num and a.get('kind') in ('super','special')]
    return ' && '.join('Map(bop30_cd_'+str(n)+') <= 0' for n in members)

def bop40_native_guards(raw,r):
    kinds={n:k for k in BOP30_KINDS for n in r.get(k,[])}
    paid=set()
    for a in r.get('catalog',[]):
        if a.get('kind') in ('attack','unclassified') and a.get('costEvidence',0)>0 and (a.get('nativeAI') or a.get('command')) and a['state']>=200:paid.add(a['state'])
        if a.get('kind') in BOP30_KINDS and a['kind']!='charge' and (a.get('candidate') or a.get('source')=='profile'):
            kinds.setdefault(a['state'],a['kind'])
    parts=[];pos=0;count=0
    for a,z,n,k,h,b in _bop25_blocks(raw):
        parts.append(raw[pos:a]);pos=z
        v=_bop25_field(b,'value');tr=bop28_triggers(b)
        if (k=='state' and n in (-1,-2,-3) and v.isdigit() and (int(v) in kinds or int(v) in paid) and 'BOP28 ' not in h and not re.search(r'(?i)debug|cheat|testmode|:=',h+b) and _bop25_field(b,'type').lower() in ('changestate','selfstate') and any(re.search(r'(?i)\bailevel\b|\bcommand\b',x) for _,x in tr)):
            # Scope to neutral root CPU initiation only. Human input, custom states,
            # and active combo continuations are not touched. Compatibility mode bypasses new gates.
            kind=kinds.get(int(v),'paid');guard='Map(bop30_cd_'+v+') <= 0' if kind!='paid' else '1'
            family=bop41_family_gate(r,int(v))
            if family:guard+=' && '+family
            if r.get('bleachTuned') and int(v) in r.get('bleachPressureRoutes',[]):
                # Negative-state entry routes only; positive-state authored follow-ups stay intact.
                b=_bop25_gate(b,'!AILevel || IsHelper || RoundState != 2 || Map(bop33_safe) > 0 || ('+guard+')')
            if kind=='charge':guard+=' && Power < PowerMax && (Power < PowerMax * 0.75 || Map(bop33_save) > 0)'
            if kind in ('super','special','form','paid') and int(v) not in r.get('freeMeterRoutes',[]):
                guard+=' && (Map(bop33_save) <= 0 || Map(bop40_goal) = '+v+(' || Life < LifeMax * 0.22)' if int(v) in r.get('auditedRoutes',[]) else ' || InGuardDist || P2MoveType = A || Life < LifeMax * 0.22)')
            b=_bop25_gate(b,'!AILevel || IsHelper || !Ctrl || MoveType != I || RoundState != 2 || Map(bop33_own) <= 0 || Map(bop33_safe) > 0 || ('+guard+')');count+=1
            if r.get('expansionTuned') and kind in ('super','special','form','paid') and int(v) not in r.get('freeMeterRoutes',[]):
                b=_bop25_gate(b,'!AILevel || IsHelper || RoundState != 2 || Map(bop33_safe) > 0 || Map(bop33_save) <= 0 || Map(bop40_goal) = '+v)
        parts.append(h+b)
    parts.append(raw[pos:]);r['nativeGuards']=r.get('nativeGuards',0)+count
    return ''.join(parts)

def bop40_strip_power(v):
    # Split only unambiguous conjunctions. An OR involving meter or a comparison
    # inside a function is never weakened. Return the unchanged predicate if unsure.
    t=v.strip()
    if re.fullmatch(r'(?i)power\s*(?:>=|=|>)\s*\d+',t):
        m=re.fullmatch(r'(?i)power\s*(>=|=|>)\s*(\d+)',t);return '1',int(m[2])+(m[1]=='>')
    if t.startswith('(') and t.endswith(')'):
        depth=0;whole=True
        for i,ch in enumerate(t):
            if ch=='(':depth+=1
            elif ch==')':depth-=1
            if depth==0 and i<len(t)-1:whole=False;break
        if whole:
            new,cost=bop40_strip_power(t[1:-1]);return ('('+new+')',cost) if cost else (v,0)
    parts=bop298_input_parts(t)
    if parts and len(parts)>1:
        xs=[bop40_strip_power(x) for x in parts];cost=max(c for _,c in xs)
        if cost:return ' && '.join('('+x+')' for x,_ in xs),cost
    return v,0

def bop40_form_graph(files,r):
    # Static hints only: direct literal writes by a form state may unlock routes
    # with matching literal var gates. Never assume that a write has executed.
    forms=set(r.get('form',[]));writes={n:{} for n in forms}
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')):
            if n not in forms or k!='state' or _bop25_field(b,'type').lower()!='varset':continue
            v=_bop25_field(b,'v');val=_bop25_field(b,'value');pairs=[]
            if v.isdigit() and re.fullmatch(r'-?\d+',val):pairs.append((int(v),int(val)))
            pairs.extend((int(x),int(y)) for x,y in re.findall(r'(?im)^\s*var\s*\(\s*(\d+)\s*\)\s*=\s*(-?\d+)\s*(?:;[^\r\n]*)?$',b))
            for x,y in pairs:writes[n].setdefault(x,set()).add(y)
    graph={}
    for n,ws in writes.items():
        direct={x:next(iter(ys)) for x,ys in ws.items() if len(ys)==1};unlock=[]
        reviewed=next((a.get('universalForm') for a in r.get('catalog',[]) if a['state']==n and a.get('reviewedDbForm')),None)
        if reviewed:direct={reviewed[0]:reviewed[1]} # verified activation helper writes the root form flag
        for a in r.get('catalog',[]):
            if a['state']==n or a['state'] not in r.get(a['kind'],[]):continue
            if any((m:=re.fullmatch(r'(?i)var\(\s*(\d+)\s*\)\s*=\s*(-?\d+)',q)) and direct.get(int(m[1]))==int(m[2]) for q in a.get('requirements',[])):unlock.append(a['state'])
        graph[n]={'possibleWrites':direct,'possibleUnlocks':sorted(set(unlock))}
    r['formGraph']=graph

def bop40_rank_block(raw,r):
    routes=[]
    def lines(seq):return ''.join(k+' = '+v+'\n' for k,v in seq)
    for a,z,n,k,h,b in _bop25_blocks(raw):
        m=re.search(r'\bBOP28 (form|super|charge|counter|mobility|special) (\d+)\]',h)
        if n!=-2 or k!='state' or not m:continue
        kind,num=m[1],int(m[2]);tr=bop28_triggers(b)
        # The synthetic random gate is replaced by one shared scan; remaining
        # native RNG is evaluated exactly once, in the eligibility controller.
        gates=[(g,v) for g,v in tr if not (g=='triggerall' and re.match(r'(?i)Random\s*<',v) and 'bop30_'+kind+'_bias' in v)]
        if len(gates)==len(tr):continue
        # A different ultimate need not wait on the old category-wide timer.
        # State cooldown, technique-family cooldown and native gates remain.
        if kind=='super':gates=[(g,v) for g,v in gates if v!='Map(bop298_super_wait) <= 0']
        rank=f'Map(bop33_rank_{num})';elig=f'Map(bop40_eligible_{num})';clock='Map(bop40_clock)';stamp='(GameTime + 1)'
        reviewed=num in r.get('auditedRoutes',[])
        expansion=bool(r.get('expansionTuned'))
        common=['!IsHelper','AILevel > 0','RoundState = 2','Alive',('GameTime % 3 = 0' if expansion else ('1' if reviewed else 'GameTime % 4 = 0')),'Map(bop33_scan) > 0','Map(bop33_safe) = 0','Map(bop33_own) > 0',clock+' > 0',rank+' > 0']
        if expansion:common+=['Map(bop44_recover) <= 0']
        if expansion and kind in ('form','special','super') and num not in r.get('freeMeterRoutes',[]):
            common+=['(Map(bop33_save) <= 0 || Map(bop40_goal) = '+str(num)+')']
        elif kind in ('form','special','super') and num not in r.get('freeMeterRoutes',[]):common+=['(Map(bop33_save) <= 0 || Map(bop40_goal) = '+str(num)+(' || MoveType = A || Life < LifeMax * 0.22)' if reviewed else ' || MoveType = A || InGuardDist || P2MoveType = A || Life < LifeMax * 0.22)')]
        if kind=='form':gates=[(g,'('+v+' || (P2MoveType = I && !InGuardDist))' if g=='triggerall' and v.startswith('(P2BodyDist X >= 45 || P2MoveType = H') else v) for g,v in gates]
        # Ben's watch cooldown is also checked at same-pass ranked execution.
        if any('Map(bop_ben_watch_until)' in v for _,v in gates):common+=['GameTime >= Map(bop_ben_watch_until)']
        if r.get('waveBalance') and kind in ('special','super','counter'):
            gates.append(('triggerall','(MoveType = A && MoveContact) || (Map(bop297_rest) <= 0 && P2StateType != L)'))
        first=lines([('triggerall',v) for v in common]);base=lines(gates)
        probe=f'\n[State -2, BOP40 eligible {kind} {num}]\ntype = MapSet\n'+first+base+f'map = "bop40_eligible_{num}"\nvalue = {stamp}\n\n'
        choose=f'\n[State -2, BOP40 rank {kind} {num}]\ntype = MapSet\n'+first+f'triggerall = {elig} = {stamp}\ntrigger1 = {rank} > Map(bop33_pick)\nmap = "bop33_pick"\nvalue = {rank}\n\n'
        # No intervening state-changing controllers between eligibility and commit.
        # The unique rank selects exactly one of the same-pass eligible entries.
        execute=f'\n[State -2, BOP40 execute {kind} {num}]\ntype = '+_bop25_field(b,'type')+'\n'+first+f'triggerall = {elig} = {stamp}\ntrigger1 = Map(bop33_pick) = {rank}\nvalue = {num}\n'
        for f in ('anim','ctrl','persistent'):
            v=_bop25_field(b,f)
            if v:execute+=f+' = '+v+'\n'
        # Objective readiness is checked without only the separable positive meter
        # threshold. All remaining native requirements, including form vars, remain.
        ready='';cost=0
        if kind in ('form','super') or (kind=='special' and reviewed):
            groups={};glob=[]
            for g,v in gates:
                if g=='triggerall':glob.append(v)
                else:groups.setdefault(g,[]).append(v)
            neutral=[group for group in groups.values() if 'MoveType = A' not in group]
            if neutral:
                # Strip generated cooldown and situational range gates only from
                # planning? Keep them, as readiness is a safe observed opening.
                global_pairs=[bop40_strip_power(v) for v in glob]
                group_pairs=[[bop40_strip_power(v) for v in group] for group in neutral]
                cost=max([c for _,c in global_pairs]+[c for group in group_pairs for _,c in group],default=0)
                free_form=bool(r.get('bleachTuned') and kind=='form' and cost==0)
                if free_form or (cost>0 and (kind!='special' or cost>=1500 or expansion)):
                    # Free persistent forms still require the original non-meter predicates.
                    gp=max((c for _,c in global_pairs),default=0)
                    if not free_form:group_pairs=[x for x in group_pairs if max([gp]+[c for _,c in x])>0]
                    if group_pairs:
                        r.setdefault('objectiveCosts',{})[num]=cost
                        interval='GameTime % 4 = 0' if reviewed else 'GameTime % 12 = 0'
                        ready=f'\n[State -2, BOP40 ready {kind} {num}]\ntype = MapSet\ntriggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive && Ctrl && MoveType = I\ntriggerall = {interval} && Map(bop33_safe) = 0 && Map(bop33_own) > 0 && {clock} > 0\n'+lines([('triggerall',v) for v,_ in global_pairs])+lines([(f'trigger{i}',v) for i,group in enumerate(group_pairs,1) for v,_ in group])+f'map = "bop40_ready_{num}"\nvalue = {clock}\n\n'
        if any(g!='triggerall' and v=='MoveType = A' for g,v in gates):r.setdefault('comboRoutes',[]).append(num)
        routes.append((a,z,ready+probe,choose,execute+'\n'))
    if not routes:return raw,0
    prefix='''
[State -2, BOP40 reset ranking]
type = MapSet
triggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive
trigger1 = GameTime % 4 = 0
map = "bop33_pick"
value = 0

[State -2, BOP40 scan]
type = MapSet
triggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive
trigger1 = GameTime % 4 = 0
map = "bop33_scan"
value = ifelse(((Ctrl && MoveType = I) || MoveType = A) && Random < ifelse(Map(bop40_goal) > 0 || Power >= PowerMax * 0.75,920,780),1,0)

'''
    if r.get('expansionTuned'):
        prefix=prefix.replace('GameTime % 4 = 0','GameTime % 3 = 0').replace(' && Random < ifelse(Map(bop40_goal) > 0 || Power >= PowerMax * 0.75,920,780)','')
    elif r.get('auditedRoutes'):
        prefix=prefix.replace('GameTime % 4 = 0','1').replace(' && Random < ifelse(Map(bop40_goal) > 0 || Power >= PowerMax * 0.75,920,780)','')
    out=[];pos=0
    for i,(a,z,*_) in enumerate(routes):
        out.append(raw[pos:a]);pos=z
        if i==0:out.append(prefix+''.join(x[2] for x in routes)+''.join(x[3] for x in routes)+''.join(x[4] for x in routes))
    out.append(raw[pos:]);return ''.join(out),len(routes)

def bop40_selftest():
    b='type=ChangeState\ntriggerall=Power >= 3000\ntriggerall=var(2)=0\ntrigger1=command="ultimate"\ntrigger1=Random < 700\ntrigger2=command="ultimate"\ntrigger2=stateno = 200 && movecontact\nvalue=900\n'
    c=bop28_clone('fixture','super',900,b,True,True);assert c and 'MoveType = A' in c and 'stateno = 200 && movecontact' in c
    out,n=bop40_rank_block('[Statedef -2]\n'+bop30_tune_clone(c,'super',900),r:={});assert n==1 and 900 in r['comboRoutes'] and r['objectiveCosts'][900]==3000
    assert 'BOP40 eligible' in out and 'BOP40 execute' in out and 'var(2)=0' in out
    assert 'var(2)=0' not in out.split('BOP40 execute')[1] and 'Map(bop40_eligible_900) = (GameTime + 1)' in out
    assert bop40_strip_power('((power >= 3000) && (var(2) = 1))')[1]==3000
    assert bop40_strip_power('power >= 3000 || var(2)=1')[1]==0
    assert bop40_combo_group(['movecontact && (stateno = 200||stateno=210)'])
    assert not bop40_combo_group(['stateno=200 || time>=15'])
    assert not bop40_combo_group(['stateno=200 && !movecontact'])
    orig='[Statedef -1]\n[State -1, native]\n'+b
    guarded=bop40_native_guards(orig,{'super':[900]});assert 'Map(bop30_cd_900)' in guarded and '!Ctrl || MoveType != I' in guarded and 'stateno = 200 && movecontact' in guarded
    print('V4.0 native cancel, eligibility snapshot, objective parsing and guard tests passed',flush=True)

def bop33_rank_block(raw):
    blocks=_bop25_blocks(raw); routes=[]
    for a,z,n,k,h,b in blocks:
        m=re.search(r'\bBOP28 (form|super|charge|counter|mobility|special) (\d+)\]',h)
        if n!=-2 or k!='state' or not m:continue
        kind,num=m[1],int(m[2]);tr=bop28_triggers(b)
        # Remove just the generated probability line, not original native random predicates.
        gates=[(g,v) for g,v in tr if not (g=='triggerall' and re.match(r'(?i)Random\s*<',v) and 'bop30_'+kind+'_bias' in v)]
        if len(gates)==len(tr):continue
        rank='Map(bop33_rank_'+str(num)+')'
        common=['GameTime % 3 = 0','Map(bop33_scan) > 0','Map(bop33_safe) = 0','Map(bop33_own) > 0',rank+' > 0']
        if kind in ('special','super'):
            common+=['(Map(bop33_save) <= 0 || Power >= PowerMax || InGuardDist || P2MoveType = A || Life < LifeMax * 0.22)']
        if kind=='form':
            # Keep all native form predicates, only the extra synthetic distance gate
            # is relaxed when the opponent is idle and outside immediate guard range.
            gates=[(g,'('+v+' || (P2MoveType = I && !InGuardDist))' if g=='triggerall' and v.startswith('(P2BodyDist X >= 45 || P2MoveType = H') else v) for g,v in gates]
        def trigger_lines(seq):return ''.join(g+' = '+v+'\n' for g,v in seq)
        original=trigger_lines(gates)
        first=trigger_lines([('triggerall',v) for v in common])
        probe='\n[State -2, BOP33 rank '+kind+' '+str(num)+']\ntype = MapSet\n'+first+'triggerall = '+rank+' > Map(bop33_pick)\n'+original+'map = "bop33_pick"\nvalue = '+rank+'\n\n'
        # Re-evaluate all original native predicates at execution, including power,
        # controller prerequisites and exact state/animation restrictions.
        execute='\n[State -2, BOP33 execute '+kind+' '+str(num)+']\ntype = '+_bop25_field(b,'type')+'\n'+first+'triggerall = Map(bop33_pick) = '+rank+'\n'+original+'value = '+str(num)+'\n'
        for field in ('anim','ctrl','persistent'):
            v=_bop25_field(b,field)
            if v:execute+=field+' = '+v+'\n'
        routes.append((a,z,probe,execute+'\n',num))
    if not routes:return raw,0
    # A single shared random scan gives the native normal AI room to play.
    prefix='''
[State -2, BOP33 reset ranking]
type = MapSet
triggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive
trigger1 = GameTime % 3 = 0
map = "bop33_pick"
value = 0

[State -2, BOP33 scan window]
type = MapSet
triggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive
trigger1 = GameTime % 3 = 0
map = "bop33_scan"
value = ifelse(Ctrl && MoveType = I && Random < ifelse(Power >= PowerMax * 0.75 || Map(bop33_save) > 0,850,650),1,0)

'''
    result=[];pos=0
    for i,(a,z,probe,exe,num) in enumerate(routes):
        result.append(raw[pos:a]);pos=z
        if i==0:result.append(prefix+''.join(x[2] for x in routes)+''.join(x[3] for x in routes))
    result.append(raw[pos:]);return ''.join(result),len(routes)

BOP33_GO=r'''
// The actual state controller evaluates prerequisites. These maps only rank choices.
type bop33Route struct {kind int; cost, ordinal, unlocks int32; key,eligible,ready string}
var bop33KeyCache=map[string]string{}
func bop33Key(def string) string {
 if k,ok:=bop33KeyCache[def];ok{return k}
 k:=strings.ToLower(strings.TrimSuffix(path.Base(strings.ReplaceAll(def,"\\","/")),".def"))
 if len(bop33KeyCache)<2048 {bop33KeyCache[def]=k};return k
}
// Persistent, bounded objective selection. Only native non-energy readiness probes
// nominate objectives; no stats, command predicates or form variables are changed.
func bopBleachTuned(c *Char) bool {
 switch bop30Key(c) {case "aizen","byakuya","ichigo","ikkaku","kenpachi","mayuri","oetsu_nimaiya","renji","shinji","shunsui","tenjiro","toshiro","uryu","yamamoto","yumichika":return true};return false
}
func bop33Rank(c *Char,m *bop29Memory,tick int32,w [6]float32) {
 if m.state==-999 {c.mapArray["bop33_safe"]=0;if bop33Safe(){c.mapArray["bop33_safe"]=1}}
 if tick%12!=0 && m.state!=-999 && m.plan.reading.recheck!=tick {return}
 key:=bop30Key(c)
 routes:=bop33Routes[key];if len(routes)==0{return}
 expansion:=bop44Expansion(c)
 bleach:=bopBleachTuned(c)
 power:=c.getPower();maxPower:=c.powerMax
 for n,r:=range routes {
  el:=int32(c.mapArray[r.eligible]);if el>0 && !m.bop40Eligible[n] {m.bop40Eligible[n]=true;bop29Event("eligibleRoute","",c.teamside+1,n)}
  rd:=int32(c.mapArray[r.ready]);if rd>0 && !m.bop40Ready[n] {m.bop40Ready[n]=true;bop29Event("readyRoute","",c.teamside+1,n)}
 }
 // Track actual energy progress, not just elapsed time. A stalled objective must not monopolize combat.
 if m.bop40Goal>0 && power>=m.bop42GoalPower+100 {m.bop42GoalPower=power;m.bop42GoalProgress=tick}
 stallCost:=bopGoalCost(c,key,m.bop40Goal,routes[m.bop40Goal].cost)
 stallLimit:=int32(360);if expansion {stallLimit=720};if key=="ben_ultimate_alien" {stallLimit=240};goalStalled:=m.bop40Goal>0 && tick-m.bop42GoalProgress>stallLimit && power<stallCost
 // Release a goal when entered, interrupted by danger, or its deadline expires.
 if m.bop40Goal>0 && (m.bop31Counts[m.bop40Goal]>0 || tick>=m.bop40Deadline || goalStalled || bopGoalExpired(c,m,tick,routes[m.bop40Goal]) || c.life*5<c.lifeMax || c.mapArray["bop33_safe"]>0) {
  if m.bop31Counts[m.bop40Goal]>0 {bop29Event("objectiveReached","",c.teamside+1,m.bop40Goal)} else {bop29Event("objectiveEnd","",c.teamside+1,m.bop40Goal)};m.bop40Tried[m.bop40Goal]=tick+540;m.bop40Goal=0;m.bop40RestUntil=tick+120
 }
 if m.bop40Goal==0 && tick>=m.bop40RestUntil && maxPower>0 && c.life*5>=c.lifeMax && c.mapArray["bop33_safe"]==0 {
  var best int32=-1;var goal int32
  for n,r:=range routes {
   r.cost=bopGoalCost(c,key,n,r.cost)
   if (r.kind!=0 && r.kind!=1 && r.kind!=5) || (r.cost<=0 && !(bleach && r.kind==0)) || r.cost>maxPower || m.bop31Counts[n]>0 || tick<m.bop40Tried[n] {continue}
   ready:=int32(c.mapArray[r.ready]);if ready<=0 || tick+1-ready>90 {continue}
   score:=int32(100)+int32(w[r.kind])+r.unlocks*3+m.plan.mix(n,tick)
   if r.kind==0 {score+=180};if r.kind==5 {score-=90};if power>=r.cost {score+=35}
   if expansion && r.kind==1 {score+=r.cost/12;if power>=r.cost {score+=120}}
   if bleach && r.kind==0 {score+=400}
   if r.kind==0 && (key=="hit" || key=="jiraiya" || key=="orochimaru" || key=="kabuto") {score+=200}
   if bleach && r.kind==1 {score+=r.cost/8+100}
   if bleach && r.kind==5 {score-=120}
   score+=bop41Priority(c,m,n,r.kind)+m.plan.evaluate(n,r.kind)/2
   if key=="ben_ultimate_alien" && power>=r.cost {score+=260}
   if score>best || (score==best && n<goal) {best=score;goal=n}
  }
  if goal>0 {m.bop40Goal=goal;m.bop40Started=tick;m.bop42GoalPower=power;m.bop42GoalProgress=tick;m.bop40Deadline=tick+660;if bop41Adapted(c) {m.bop40Deadline=tick+960};if expansion {m.bop40Deadline=tick+1500};bop29Event("objectiveStart","",c.teamside+1,goal)}
 }
 c.mapArray["bop40_goal"]=float32(m.bop40Goal)
 reserve:=m.bop40Goal>0 && c.life*5>=c.lifeMax
 goalCost:=bopGoalCost(c,key,m.bop40Goal,routes[m.bop40Goal].cost)
 save:=reserve && power<goalCost && !m.plan.reading.confirmed && m.plan.reading.deadline<=0 && !m.plan.reading.unsafeCharge
 // A funded move keeps its rank bonus but no longer starves alternative attacks.
 c.mapArray["bop33_save"]=0;if save {c.mapArray["bop33_save"]=1}
 counterplay:=bop297Pressure[key].counterplay
 for n,r:=range routes {
  used:=bop41Uses(c,m,n)
  recent:=m.bop42Recent[n]
  if last,ok:=m.bop42LastUse[n];ok {recent=Max(int32(0),recent-(tick-last)/240)}
  score:=int32(w[r.kind])+180
  if r.kind==1 || r.kind==5 {
   score+=bopVariety(used,recent)
  }
  if bop41Adapted(c) {if used==0 {if r.kind!=2 {score+=265};if r.kind==0 {score+=155+Min(r.unlocks,int32(30))*3};if r.kind==1 {score+=85}} else {score-=Min(used,int32(5))*28+Min(recent,int32(5))*65}} else {if used==0 {score+=90;if r.kind==0 {score+=135+Min(r.unlocks,int32(30))*3};if r.kind==1 {score+=55}} else {score-=Min(used,int32(8))*38}}
  if r.kind==0 && m.bop31Form>=0 && n!=m.bop31Form && used==0 {score+=90}
  score+=bop41Priority(c,m,n,r.kind)
  if expansion && used==0 && r.kind==1 && r.cost>0 && power>=r.cost {score+=200+r.cost/20}
  if bleach {
   if r.kind==0 && used==0 {score+=300}
   if r.kind==1 && used==0 && power>=r.cost {score+=120+r.cost/20}
   if r.kind==3 || r.kind==5 {score-=Min(recent,int32(6))*70}
  }
  if n==m.bop40Goal && !save {score+=550}
  if key=="ben_ultimate_alien" && r.kind==1 && r.cost>0 && power>=r.cost && used==0 {score+=120}
  if counterplay {
   if r.kind==2 && maxPower>0 && power*3<maxPower {score+=280}
   if r.kind==0 && used==0 {score+=220}
   if r.kind==1 || r.kind==5 {score-=Min(recent,int32(4))*90}
  }
  if r.kind==2 {score-=75;if save {score+=470};if maxPower>0 && power*4>=maxPower*3 && !save {score-=180}}
  if r.kind==1 && maxPower>0 && power*4>=maxPower*3 {score+=55}
  if tick<m.bop31FollowUntil && (r.kind==1 || r.kind==5) {score+=45}
  score+=m.plan.bias(n,r.kind,tick)
  rank:=Max(int32(1),score)*1024+r.ordinal
  c.mapArray[r.key]=float32(rank)
 }
}
func bop33Frame(s *System) {
 bop29Event("flightPause","",0,int32(s.supertime))
 for _,group:=range s.chars {
  if len(group)==0 || group[0]==nil {continue};c:=group[0]
  if c.teamside<0 || c.teamside>1 || !c.activelyFighting(){continue}
  side:=c.teamside+1
  bop29Event("flightState","",side,c.ss.no)
  bop29Event("flightTime","",side,c.ss.time)
  bop29Event("flightAnim","",side,c.animNo)
  if c.anim!=nil {bop29Event("flightElem","",side,c.anim.curelem)}
  bop29Event("flightLife","",side,c.life)
  bop29Event("flightLifeMax","",side,c.lifeMax)
  bop29Event("flightPower","",side,c.getPower())
  bop29Event("flightHelpers","",side,int32(len(group)-1))
  own:=int32(0);if c.ss.sb.playerNo==c.playerNo {own=1};bop29Event("flightOwn","",side,own)
 }
}
'''

BOP41_GO=r'''

// Real persistent form variables, as defined in the audited original scripts.
func bop41Adapted(c *Char) bool {switch bop30Key(c) {case "naruto","luffy","guy","madara","zoro","zoro_d","sanji","itachi","kaido","kakashi","law","minato","obito","sasuke","whitebeard","rayleigh","mihawk","pain","shanks","akainu","fujitora","doflamingo","kid","lucci","ace","crocodile","kuma","katakuri","enel":return true};return false}
func bop41Track(c *Char,m *bop29Memory,tick int32) {
 key:=bop30Key(c);var f int32
 switch key {
 case "naruto","minato","mihawk":f=c.varGet(2).ToI()
 case "shanks":f=c.varGet(14).ToI()
 case "obito":f=c.varGet(2).ToI();if f==1 && c.varGet(3).ToI()>0 {f=2}
 case "itachi":if c.varGet(16).ToI()>0 {f=1}
 case "luffy":
  if c.ss.sb.playerNo==c.playerNo && c.ss.no>=13600 && c.ss.no<=13608 {f=5} else if c.varGet(16).ToI()>0 {f=4} else if c.varGet(14).ToI()>0 {f=3} else if c.varGet(13).ToI()>0 {f=2} else if c.varGet(2).ToI()>0 {f=1}
 default:return
 }
 if f!=m.bop41Form {m.bop41Form=f;m.bop41Since=tick;m.bop41Actions=0;if f>0 {m.bop41SeenForms[f]=true};bop29Event("persistentForm","",c.teamside+1,f)}
 if c.ss.no!=m.state && c.ss.sb.playerNo==c.playerNo && (bop29Kind(c)=="special" || bop29Kind(c)=="super") {m.bop41Actions++}
 age:=Max(int32(0),tick-m.bop41Since)
 c.mapArray["bop41_form"]=float32(f);c.mapArray["bop41_age"]=float32(age);c.mapArray["bop41_rotate"]=0
 if key!="naruto" && key!="luffy" {return}
 if f<=0 || c.life*100<c.lifeMax*35 || age<1440 || m.bop41Actions<2 {return}
 if key=="naruto" && (f==2 || f==3 || f==5 || f==6) && age<2100 {return} // permit direct progression before a reset
 limit:=5;if key=="naruto" {limit=7}
 if len(m.bop41SeenForms)<limit {c.mapArray["bop41_rotate"]=1}
}
func bop41Uses(c *Char,m *bop29Memory,n int32) int32 {
 switch bop30Key(c) {
 case "minato":switch n {case 1000,30000:return m.bop31Counts[1000]+m.bop31Counts[30000];case 1200,30200:return m.bop31Counts[1200]+m.bop31Counts[30200];case 1300,30300:return m.bop31Counts[1300]+m.bop31Counts[30300];case 3000,3100:return m.bop31Counts[3000]+m.bop31Counts[3100]}
 case "whitebeard":if n==1400 || n==1410 {return m.bop31Counts[1400]+m.bop31Counts[1410]}
 case "kakashi":if n==1000 || n==12000 {return m.bop31Counts[1000]+m.bop31Counts[12000]}
 }
 if bop30Key(c)!="luffy" {return m.bop31Counts[n]}
 switch n {
 case 41499,41501,41502:return m.bop31Counts[41499]+m.bop31Counts[41501]+m.bop31Counts[41502]
 case 41649,41651:return m.bop31Counts[41649]+m.bop31Counts[41651]
 case 41849,41851:return m.bop31Counts[41849]+m.bop31Counts[41851]
 case 41101,4999:return m.bop31Counts[41101]+m.bop31Counts[4999]
 }
 return m.bop31Counts[n]
}
func bop41Priority(c *Char,m *bop29Memory,n int32,kind int) int32 {
 key:=bop30Key(c);var bias int32
 if kind==0 {
  if key=="naruto" {
   // Deliberate branching: choose one of the real starting paths per round;
   // then choose the actual upgrades from the current persistent form.
   first:=[4]int32{800,1800,701,1900}[m.bop30Strategy%4]
   if m.bop41Form==0 && n==first {bias+=260}
   if (m.bop41Form==2 && n==900)||(m.bop41Form==5 && n==1700)||(m.bop41Form==6 && n==1600)||(m.bop41Form==3 && (n==33001 || n==40001)) {bias+=240}
  }
  if key=="luffy" {
   // Four global strategies, five forms. Rotate the starting choice each round.
   forms:=[...]int32{900,901,5999,69999,13600}
   first:=forms[(m.bop30Strategy+int(sys.round))%len(forms)]
   if m.bop41Form==0 && n==first && m.bop31Counts[n]==0 {bias+=240}
  }
 }
 if kind==0 && key=="obito" && ((m.bop41Form==0 && n==900)||(m.bop41Form==1 && n==3600)) {bias+=260}
 if kind==1 {
  if key=="minato" && (n==3000 || n==3100) && m.bop31Counts[n]==0 {bias+=240}
  if key=="whitebeard" && (n==3300 || n==3100 || n==3000) && m.bop31Counts[n]==0 {bias+=180}
  if key=="madara" && (n==3300 || n==1600) && m.bop31Counts[n]==0 {bias+=320}
  if key=="guy" && (n==3300 || n==3400) && m.bop31Counts[n]==0 {bias+=220}
  if key=="luffy" && (n==3300 || n==43005 || n==73000) && m.bop31Counts[n]==0 {bias+=240}
  if key=="naruto" && n>=3000 && n<=3900 && m.bop31Counts[n]==0 {bias+=200}
  if key=="pain" && (n==1500 || n==1600) && m.bop31Counts[n]==0 {bias+=140}
 }
 return bias
}

'''

# These controllers hand control to a helper or a second state before the
# actual form changes. They cannot be discovered by looking for VarSet in
# the entry alone. Keep the wind-up, even on packs with a separate 552.
BOP8_FORMS = {
    **{k: (550,) for k in (
        'hiruzen_edo', 'kisame_frak20', 'konan_frak20', 'minato_armor_broken',
        'sai_g6', 'sasori_inseph', 'sasuke_the_last_vegetto', 'shikamaru_g6',
        'tobi_frak20', 'zabuza_vovan')},
    'kabuto_cloak_g6': (900,),
    'madara_all_forms': (800, 900, 46000),
    'sasuke_rinnegan_vegetto': (1600,),
    'hashirama': (15000,),
}


def bop8_forms(key, states, candidates, profile):
    routes = []
    for n in BOP8_FORMS.get(key, ()):
        if n not in states or any(n in profile.get(k, ()) for k in BOP30_KINDS):
            continue
        variants = []
        for _, _, body in candidates.get(n, ()):
            if re.search(r'(?i)\bpower\s*=\s*-\d', body):
                continue
            clone = bop28_clone(key, 'form', n, body, manual=True, universal=True)
            if clone:
                variants.append(clone)
        route = bop41_merge_routes(variants)
        if not route:
            continue
        if n == 550:
            route = _bop25_gate(route, 'P2BodyDist X >= 120 || P2StateType = L')
        if key == 'hashirama':
            # This particular activation restores life. Reserve it for an injury.
            route = _bop25_gate(route, 'Life * 2 <= LifeMax && Map(bop30_seen_15000) = 0')
        routes.append(bop30_tune_clone(route, 'form', n))
        profile['form'].append(n)
        profile['commandFallback'].append(['form', n])
        for entry in profile['catalog']:
            if entry['state'] == n:
                entry.update(kind='form', candidate=True)
    return routes


def bop_compile_combat(src, profiles, directories):
    import runpy
    compiler = runpy.run_path(str(Path(__file__).with_name('combat_routes.py')))
    return compiler['compile_roster'](src, profiles, directories, globals())


def patch_bop33(upstream,profiles):
    for directory in bop30_playable_dirs(upstream):
        r=profiles.get(directory.name)
        if not r:continue
        issues=[];files=bop28_scripts(directory,bop27_def(directory),issues)
        if issues:continue
        count=0
        bop40_form_graph(files,r)
        for p in files:
            raw=p.read_bytes().decode('latin1');guarded=bop40_native_guards(raw,r);out,n=bop40_rank_block(guarded,r)
            if out!=raw:p.write_bytes(out.encode('latin1'))
            count+=n
        r['rankedRoutes']=count
    bop_compile_combat(upstream/'engine/src', profiles, bop30_playable_dirs(upstream))
    p=upstream/'engine/src/bop29_director.go';s=p.read_text()
    # Cache path normalization in the hot director path.
    s=re.sub(r'func bop29Profile\(def string,n int32\) string \{[^\n]*\}', 'func bop29Profile(def string,n int32) string {return bopCombatKind(bop33Key(def),n)}',s,count=1)
    s=re.sub(r'func bop30Key\(c \*Char\) string \{[^\n]*\}', 'func bop30Key(c *Char) string {return bop33Key(c.gi().def)}',s,count=1)
    s=once(s,' bop31Preferences(c,m,e,tick,&w)',' bop31Preferences(c,m,e,tick,&w)\n bop33Rank(c,m,tick,w)','V3.3 rank tick')
    s=once(s,'if bop296Frames%45==0 {bop29Event("heartbeat","",int(state),s.matchTime)}','if bop296Frames%45==0 {bop29Event("heartbeat","",int(state),s.matchTime)}\n if bop296Frames%90==0 {bop33Frame(s)}','V3.3 flight snapshot')
    lines=[]
    for key,r in sorted(profiles.items()):
        catalog={a['state']:a for a in r.get('catalog',[])};entries=[]
        routes={n:i for i,k in enumerate(BOP30_KINDS) for n in r.get(k,[])}
        for i,(n,kind) in enumerate(sorted(routes.items()),1):
            a=catalog.get(n,{});cost=max([a.get('costEvidence',0)]+[int(m[1]) for x in a.get('requirements',[]) if (m:=re.fullmatch(r'(?i)power\s*(?:>=|=)\s*(\d+)',x))])
            cost=r.get('objectiveCosts',{}).get(n,0)
            unlocks=len(r.get('formGraph',{}).get(n,{}).get('possibleUnlocks',[]))
            entries.append(f'{n}:{{{kind},{cost},{i},{unlocks},"bop33_rank_{n}","bop40_eligible_{n}","bop40_ready_{n}"}}')
        lines.append(json.dumps(key)+':{'+','.join(entries)+'},')
    s+='\n'+BOP33_GO+'\n'+bop50_go(BOP41_GO,profiles,form=True)+'\nvar bop33Routes=map[string]map[int32]bop33Route{\n'+'\n'.join(lines)+'\n}\n';p.write_text(s)
    for suffix,fn in [('js','func bop33Safe() bool {v:=js.Global().Get("BOP33SafeMode");return v.Type()==js.TypeBoolean && v.Bool()}'),('native','func bop33Safe() bool {return false}')]:
        p=upstream/('engine/src/bop29_event_'+suffix+'.go');p.write_text(p.read_text()+'\n'+fn+'\n')
    patch_bop33_cup(upstream)
    print('V3.3 ranked routes:',{k:v.get('rankedRoutes',0) for k,v in profiles.items()},flush=True)

def patch_bop33_cup(upstream):
    p=upstream/'engine/external/script/main.lua';s=p.read_text()
    s=once(s,"    ui('begin',table.concat(players,','))",'''    -- Checkpoint replay: only previously recorded winners for the exact bracket pair.
    local replay={}
    for row in ui('resumeHistory'):gmatch('[^;]+') do
        local r,a,b,w=row:match('^(%d+),(%d+),(%d+),(%d+)$')
        if r then replay[#replay+1]={tonumber(r),tonumber(a),tonumber(b),tonumber(w)} end
    end
    ui('begin',table.concat(players,','))''','V3.3 replay checkpoint')
    s=once(s,'            local winner=nil\n            local attempt=0', '''            local winner=nil
            local saved=replay[completed+1]
            local restored=false
            if saved and saved[1]==round and saved[2]==left and saved[3]==right and (saved[4]==left or saved[4]==right) then
                winner=saved[4];restored=true
            elseif saved then
                replay={}
                ui('resumeReject','Saved result did not match the current bracket. Remaining fixtures will be played.')
            end
            local attempt=0''','V3.3 validate saved winner')
    s=once(s,"            ui('result',table.concat({round,left,right,winner,completed,total},','))\n            if not waitBetween(132) then finish('abort','Tournament cancelled.'); return end",'''            if restored then
                ui('replay',table.concat({round,left,right,winner,completed,total},','))
            else
                ui('result',table.concat({round,left,right,winner,completed,total},','))
                if not waitBetween(132) then finish('abort','Tournament cancelled.'); return end
            end''','V3.3 restore only completed fixtures')
    p.write_text(s)

def bop33_selftest():
    b='type=ChangeState\ntriggerall=Power >= 3000\ntriggerall=var(2)=0\ntrigger1=AILevel > 0\nvalue=900\n'
    c=bop28_clone('fixture','form',900,b);assert c
    d=bop30_tune_clone(c,'form',900)
    raw='[Statedef -2]\n'+d+'[State -2, native]\ntype=Null\ntrigger1=1\n'
    out,n=bop33_rank_block(raw);assert n==1 and out.count('Power >= 3000')==2 and out.count('var(2)=0')==2
    assert 'Map(bop33_pick) = Map(bop33_rank_900)' in out and 'Map(bop33_safe) = 0' in out
    assert out.index('BOP33 rank form')<out.index('BOP33 execute form')<out.index('State -2, native')
    assert 'Map(bop30_form_bias)' not in out and 'type=Null' in out
    print('V3.3 native ranking and prerequisite selftest passed',flush=True)


def patch_bop30(upstream,profiles):
    char=upstream/'engine/src/char.go'
    apply_damage='c.lifeAdd(-float64(c.ghv.damage), true, true)'
    # Report actual life lost at the native hit/guard application point. Ignore
    # self-costs, helper victims and healing. The GetHitVar owner includes projectiles.
    observed="""before := c.life
                c.lifeAdd(-float64(c.ghv.damage), true, true)
                attacker := c.ghv.playerno
                if before > c.life && c.helperIndex == 0 && c.teamside >= 0 && c.teamside < 2 &&
                    attacker >= 0 && attacker < MaxSimul*2 && attacker&1 != c.teamside && sys.roundState() == 2 {
                    bop29Event("opponentDamage", "", 2-c.teamside, before-c.life)
                }"""
    source=once(char.read_text(),apply_damage,observed,'opponent hit telemetry')
    for anchor,event in (
        ('if sys.changeStateNest >= MaxLoop {','bop29Event("stateLoopLimit", "", c.teamside+1, c.ss.no)'),
        ('if p.anim == nil && c.anim != nil {','if p.animNo >= 0 {bop29Event("invalidProjectile", "", c.teamside+1, p.animNo)}'),
    ):
        source=once(source,anchor,anchor+'\n\t\t'+event,event)
    char.write_text(source)
    p=upstream/'engine/src/bop29_director.go';s=p.read_text()
    s=once(s,'import ("path"; "strings")','import ("path"; "strings"; "time")','V3.0 strategy RNG')
    s=once(s,' maxCombo int32',''' maxCombo int32
 tactics bopTactics
 plan bopStrategy
 bop30Ready,bop30Known,bopVaryBasics bool
 bop30Profile bop30ProfileData
 bop30Strategy int
 bop30Until map[int32]int32
 bop30Momentum,bop30Threat float32
 bop30Enemy,bop30EnemyLife,bop30Damage,bop30Ticks,bop30Stun,bop30Attack int32
 bop30Power,bop30Gain,bop30Spend,bop30IdleGain,bop30MeterSum,bop30Full int32
 bop31Start,bop31Phase,bop31Form,bop31FormAt,bop31LastEntry,bop31EntryAt,bop31FollowUntil int32
 bop31LastKind,bop31FollowKind string
 bop31Settled,bop31Damaged bool
 bop31Counts map[int32]int32
 bop32FollowState,bop32StunRun,bop32StunPeak int32
 bop40Goal,bop40Started,bop40Deadline,bop40RestUntil int32
 bop41Form,bop41Since,bop41Actions int32
 bop41SeenForms map[int32]bool
 bop42LastUse map[int32]int32
 bop42Recent map[int32]int32
 bop42GoalPower,bop42GoalProgress int32
 bop44Stall int32
 bopStall bopStallWatch
 bop40Tried map[int32]int32
 bop40Eligible map[int32]bool
 bop40Ready map[int32]bool''','V3.0 strategy memory')
    # After existing recovery timers but before the director updates last state/life.
    anchor='  if c.ss.no!=m.state {\n   kind:=bop29Kind(c)'
    s=once(s,anchor,'  bop30Tick(c,m,s.matchTime)\n'+anchor,'V3.0 decision tick')
    s=once(s,'bop29Event(kind,c.gi().displayname,c.teamside+1,0)','bop29Event(kind,c.gi().displayname,c.teamside+1,c.ss.no)','V3.0 ability state telemetry')
    lines=[];rest={'form':300,'super':240,'charge':90,'counter':90,'mobility':100,'special':110}
    for key,r in sorted(profiles.items()):
        weights=[r['weights'][k] for k in BOP30_KINDS] if r.get('universal') else BOP30_PERSONALITIES.get(key,BOP30_GENERIC)[1:]
        abilities={n:kind for kind in BOP30_KINDS for n in r.get(kind,[])}
        if key == 'whitebeard':
            abilities[1300] = 'super'
        # Track labelled native entries as well, even when no additional route was safe.
        for item in r.get('catalog',[]):
            if item['kind'] in BOP30_KINDS and item['state'] not in abilities and (item['source']=='profile' or item['candidate']):abilities[item['state']]=item['kind']
        entries=','.join(str(n)+':{'+json.dumps(k)+','+json.dumps('bop30_cd_'+str(n))+','+json.dumps('bop30_seen_'+str(n))+','+str(bopbleach_cooldown(key,n,k,260 if key=='majin_buu' and n in (400,620) else rest[k]))+'}' for n,k in sorted(abilities.items()))
        lines.append(json.dumps(key)+':{[6]float32{'+','.join(map(str,weights))+'},map[int32]bop30Ability{'+entries+'}},')
    s+='\n'+BOP_STALL_GO+'\n'+bop50_go(BOP30_GO,profiles)+'\n'+BOP31_GO+'\nvar bop30Profiles=map[string]bop30ProfileData{\n'+'\n'.join(lines)+'\n}\n'
    p.write_text(s)



def bop41_avatar_adapter(p,r,key="naruto"):
    raw=p.read_bytes().decode('latin1');blocks=_bop25_blocks(raw);parts=[];pos=0
    avatar={33000:{33600,33700,33800,33900,34000,34001,34100,34200},40000:{40600,40650,40700,40750,40800,40850,40900}}
    extra={
      'itachi':{2001:{2500,2510,2600,2650,2700,2750,2800},39001:{39500,39580,39600,39650,39700,39780}},
      'kakashi':{39001:{39500,39600,39700}},
      'sasuke':{35001:{35500,35600,35700},39001:{39500,39600,39700}},
      'kaido':{22201:{222077,222088,224259,22208,22211}}}
    if key!='naruto':avatar=extra.get(key,{})
    candidates={};first={};replacements={}
    for a,z,n,k,h,b in blocks:
        if n not in avatar or k!='state' or _bop25_field(b,'type').lower()!='changestate':continue
        first.setdefault(n,a);v=_bop25_field(b,'value')
        if not v.isdigit() or int(v) not in avatar[n]:continue
        num=int(v);tr=bop28_triggers(bop41_strip_rng(b));glob=[x for g,x in tr if g=='triggerall'];ai=[x for g,x in tr if g=='trigger2']
        if not ai or not any(re.search(r'(?i)ailevel\s*>\s*0',x) for x in ai):continue
        kind='super' if num in (34100,34200,40900,2800,35700,22208,39700) else 'special';name=h.split(',',1)[-1].rstrip(']').strip()
        cost=max([0]+[int(m[1]) for x in glob if (m:=re.fullmatch(r'(?i)power\s*>=\s*(\d+)',x))])
        if not cost:continue
        if key!='naruto' and (any(_bop25_field(b,f) for f in ('ctrl','anim','persistent')) or ':=' in b):continue
        # Native AI predicates kept, except independent probability throttle.
        gates=['!IsHelper','AILevel > 0','RoundState = 2','Alive','Map(bop33_safe) = 0','Map(bop33_own) > 0',f'Map(bop30_cd_{num}) <= 0',f'Map(bop33_rank_{num}) > 0']+glob+ai
        if key!='naruto':
            lifetime={2001:2100,39001:39100,35001:35100,22201:10080}.get(n)
            if lifetime:gates.append(f'NumHelper({lifetime}) > 0')
        candidates.setdefault(n,[]).append((num,gates))
        # Allow human and safe-mode behavior, but prevent native repetition bypass.
        replacements[a]=_bop25_gate(b,f'!AILevel || Map(bop33_safe) > 0 || Map(bop30_cd_{num}) <= 0')
        r.setdefault('avatarRoutes',[]).append(num)
        if num not in r[kind]:r[kind].append(num)
        r['catalog']=[x for x in r['catalog'] if x['state']!=num]+[{'state':num,'kind':kind,'source':'audited','candidate':True,'name':name,'family':num,'requirements':glob+ai,'costEvidence':cost,'nativeAI':True,'command':True}]
    if not candidates:return 0
    inserts={}
    for n,items in candidates.items():
        pre=f'\n[State {n}, BOP41 avatar reset]\ntype = MapSet\ntrigger1 = !IsHelper && AILevel > 0 && Map(bop33_safe) = 0\nmap = "bop41_avatar_pick"\nvalue = 0\n\n';pick=[];execute=[]
        for num,gates in items:
            stamp='(GameTime + 1)';rank=f'Map(bop33_rank_{num})';eligible=f'Map(bop40_eligible_{num})'
            prefix=''.join('triggerall = '+x+'\n' for x in gates)
            pre+=f'[State {n}, BOP41 avatar eligible {num}]\ntype = MapSet\n'+prefix+f'trigger1 = 1\nmap = "bop40_eligible_{num}"\nvalue = {stamp}\n\n'
            common=f'triggerall = !IsHelper && AILevel > 0 && Map(bop33_safe) = 0 && {eligible} = {stamp}\n'
            pick.append(f'[State {n}, BOP41 avatar pick {num}]\ntype = MapSet\n'+common+f'trigger1 = {rank} > Map(bop41_avatar_pick)\nmap = "bop41_avatar_pick"\nvalue = {rank}\n\n')
            execute.append(f'[State {n}, BOP41 avatar execute {num}]\ntype = ChangeState\n'+common+f'trigger1 = {rank} = Map(bop41_avatar_pick) && {rank} > 0\nvalue = {num}\n\n')
        inserts[first[n]]=pre+''.join(pick)+''.join(execute)
    for a,z,n,k,h,b in blocks:
        parts.append(raw[pos:a]);parts.append(inserts.get(a,''));parts.append(h+replacements.get(a,b));pos=z
    parts.append(raw[pos:]);p.write_bytes(''.join(parts).encode('latin1'));return sum(map(len,candidates.values()))


def bop_academy_cooldowns(key,seen,body):
    """Test recovery before writing the native destination variable."""
    def insert(match):
        target=match[2].strip()
        if target.isdecimal() and int(target) in seen:
            cooldown=f'Map(bop30_cd_{target})'
        elif key=='mihawk' and target.lower()=='cond(var(2), 1500, 1600)':
            cooldown='Cond(var(2), Map(bop30_cd_1500), Map(bop30_cd_1600))'
        else:return match[0]
        gate=f'!AILevel || !Ctrl || MoveType != I || Map(bop33_safe) > 0 || Map(bop33_own) <= 0 || {cooldown} <= 0'
        return match[1]+' = '+gate+'\n'+match[0]
    return re.sub(r'(?im)^([ \t]*trigger\d+)[ \t]*=[ \t]*var\(54\)[ \t]*:=([^;\r\n]+)',insert,body)


def bop42_academy(key,files,r):
    # Both Academy packs use an original dynamic ChangeState destination via
    # var(54). Extract ONLY the seven verified command/AI branches. Preserve
    # native separate ultimate meter, power, spatial and helper conditions.
    expected={'mihawk':{3000:'super',1400:'super',1100:'super',1000:'special',1300:'special',1200:'special',1500:'special',1600:'special'},'rayleigh':{3000:'super',1800:'super',1900:'super',1100:'special',1000:'special',1600:'special',1500:'special'}}[key]
    clones=[];seen=set();states={n for p in files for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')) if k=='statedef'}
    for p in files:
        raw=p.read_bytes().decode('latin1')
        for _,_,n,k,h,b in _bop25_blocks(raw):
            if n!=-1 or k!='state' or _bop25_field(b,'type').lower()!='changestate' or _bop25_field(b,'value').strip()!='var(54)':continue
            tr=bop28_triggers(b);glob=[v for g,v in tr if g=='triggerall'];groups={}
            for g,v in tr:
                if g!='triggerall':groups.setdefault(g,[]).append(v)
            for group in groups.values():
                if len(group)!=3:continue
                m=re.fullmatch(r'\(\(\(ailevel\) && (.+) && \(random < \(ailevel \* \d+\)\)\) \|\| \(\(!ailevel\) && \(command = "([^"]+)"\)\)\)',group[0],re.I)
                if not m:continue
                branch=re.fullmatch(r'var\(54\)\s*:=\s*(\d+)',group[2],re.I)
                if branch:targets=[(int(branch[1]),'1')]
                elif key=='mihawk' and re.fullmatch(r'var\(54\)\s*:=\s*cond\(var\(2\), 1500, 1600\)',group[2],re.I):targets=[(1500,'var(2) != 0'),(1600,'var(2) = 0')]
                else:continue
                for num,form in targets:
                    if num not in expected or num not in states or num in seen:continue
                    kind=expected[num];seen.add(num)
                    # The dispatch variable is only used to choose the destination;
                    # no other controller reads it in these reviewed packs. Keep
                    # the original path available (including native combo cancels).
                    gates=glob+[m[1],group[1],form,'!IsHelper','AILevel > 0','Ctrl','MoveType = I','StateNo != '+str(num),'Random < 45']
                    clone=f'\n[State -2, BOP28 {kind} {num}]\ntype = ChangeState\n'+''.join('triggerall = '+v+'\n' for v in gates)+'trigger1 = 1\nvalue = '+str(num)+'\n\n'
                    clones.append(bop30_tune_clone(clone,kind,num))
                    if num not in r[kind]:r[kind].append(num)
                    r.setdefault('auditedRoutes',[]).append(num)
                    r['catalog']=[x for x in r['catalog'] if x['state']!=num]+[{'state':num,'kind':kind,'source':'audited','candidate':True,'name':'Academy '+m[2]+' (native state '+str(num)+')','family':num,'requirements':glob+[m[1],group[1],form],'costEvidence':0,'nativeAI':True,'command':True}]
    if seen!=set(expected):raise ValueError('Academy dispatcher changed for '+key+'; reviewed targets missing '+str(sorted(set(expected)-seen)))
    def guard(n,k,h,b):
        if n!=-1 or k!='state' or _bop25_field(b,'type').lower()!='changestate' or _bop25_field(b,'value')!='var(54)':return b
        return bop_academy_cooldowns(key,seen,b)
    for p in files:_bop25_modify(p,guard)
    r.setdefault('auditRepairs',[]).append(f'{len(seen)} ranked Academy dispatcher entries; original combo/command route retained')
    return clones


# Build 248: Katon (480) remains selected for 1,179 advancing match ticks.
# Keep the native attack/animation and normal exit; bound only a continuous
# own-state lock. The deadline is independent of State Time and hitpause.
BOP_ITACHI_KATON_WATCH = """
[State -2, BOP Itachi clear Katon deadline]
type = MapSet
trigger1 = StateNo != 480 || RoundState != 2 || !Alive
trigger2 = Map(bop33_own) <= 0 || AILevel = 0
map = "bop_itachi_katon_until"
value = 0
ignorehitpause = 1

[State -2, BOP Itachi arm Katon deadline]
type = MapSet
triggerall = !IsHelper && AILevel > 0 && Alive && RoundState = 2
triggerall = StateNo = 480 && Map(bop33_own) > 0
trigger1 = Map(bop_itachi_katon_until) <= 0
map = "bop_itachi_katon_until"
value = GameTime + 240
ignorehitpause = 1

[State -2, BOP Itachi bounded Katon recovery]
type = SelfState
triggerall = !IsHelper && AILevel > 0 && Alive && RoundState = 2
triggerall = StateNo = 480 && Map(bop33_own) > 0
triggerall = Map(bop_itachi_katon_until) > 0
trigger1 = GameTime >= Map(bop_itachi_katon_until)
value = ifelse(Pos Y < -5,50,0)
ctrl = 1
ignorehitpause = 1

"""


def bopitachi_katon_source(files,insertion):
    # Require the observed move in the actual loaded script inventory.
    states=[n for p in files for _,_,n,k,_,_ in _bop25_blocks(p.read_bytes().decode('latin1')) if k=='statedef']
    if states.count(480)!=1:
        raise ValueError('Itachi Katon state 480 missing or ambiguous; inspect character pack')
    raw=insertion.read_bytes().decode('latin1')
    anchor=re.search(r'(?im)^[ \t]*\[statedef\s+-2[ \t]*\][^\r\n]*\r?\n',raw)
    if not anchor or 'BOP Itachi bounded Katon recovery' in raw:
        raise ValueError('Itachi Katon recovery insertion missing or duplicated')
    insertion.write_bytes((raw[:anchor.end()]+BOP_ITACHI_KATON_WATCH+raw[anchor.end():]).encode('latin1'))


def bopitachi_selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as temp:
        d=Path(temp)
        p=d/'test.cns'
        original='[Statedef -2]\n[State -2, Native]\ntype = Null\ntrigger1 = 1\n[Statedef 480]\ntype = A\n[State 480, Native exit]\ntype = ChangeState\ntrigger1 = AnimTime = 0\nvalue = 50\n'
        p.write_bytes(original.encode('latin1'))
        bopitachi_katon_source([p],p)
        patched=p.read_bytes().decode('latin1')
        assert patched.replace(BOP_ITACHI_KATON_WATCH,'')==original
        assert 'GameTime + 240' in patched
        assert 'StateNo = 480 && Map(bop33_own) > 0' in patched
        assert 'value = ifelse(Pos Y < -5,50,0)' in patched
        assert 'trigger1 = GameTime >= Map(bop_itachi_katon_until)' in patched
    print('Itachi Katon state recovery regression passed',flush=True)


def install_tankman(directory, refs, files):
    """Connect the dormant Egghead AIR actions before the CPU scans the fighter."""
    commands = bop27_path(directory, refs['cmd'])
    cpu = bop27_path(directory, 'IA.cns')
    main = bop27_path(directory, refs['cns'])
    air = bop27_path(directory, refs['anim']).read_text(encoding='latin1')
    poses = fighter_art()['air_actions'](air)
    required = {'9900': 2302, '11400': 1845, '11401': 1845, '11402': 1842,
                '11403': 1842, '13100': 1846, '21500': 1843}
    for action, sprite in required.items():
        if (0, sprite) not in poses.get(action, ()):
            raise ValueError('Unexpected TankMan animation ' + action)
    for path in files:
        if re.search(r'(?im)^\s*\[statedef\s+1360[0-8]\s*\]', path.read_text(encoding='latin1')):
            raise ValueError('TankMan state conflict in ' + path.name)

    disabled = b'triggerall = 0 ; BOP: missing target state 13600'
    routes = {path: path.read_bytes() for path in (commands, cpu)}
    if any(raw.count(disabled) != 1 for raw in routes.values()):
        raise ValueError('Review changed TankMan entry conditions')
    script = Path(__file__).with_name('engine') / 'luffy-tankman.cns'
    with main.open('ab') as output:
        output.write(b'\n' + script.read_bytes())
    for path, raw in routes.items():
        # Retain the source meter, control and form gates for each route.
        enabled = raw.replace(disabled, b'triggerall = !IsHelper && Alive && RoundState = 2 && var(2) = 0')
        path.write_bytes(enabled)


def luffy_motion(match):
    """Keep the full roll and accept a short roll sampled without its diagonal."""
    original, name, diagonal, direction, button = match.group(0, 1, 2, 3, 4)
    if diagonal != 'D' + direction:
        raise ValueError('Unexpected Luffy motion for ' + name)
    if name == 'Nightmare':
        original = _bop25_set(original, 'time', '15')
    return (original + '\n\n[Command]\nname = "' + name + '"\n'
            f'command = ~D,{direction},{button}\ntime = 10')


def luffy_player_route(target, body):
    # Plain X and Y supers precede directional moves on the same button.
    if target == '900':
        return _bop25_gate(body, 'command != "Nightmare" && command != "holddown"')
    if target == '66300':
        return _bop25_gate(body, 'command != "Nightmare"')
    if target == '66345':
        return _bop25_gate(body, 'command != "Sword MAX" && command != "Jet Python Left Arm"')
    if target == '66315':
        return body.replace('command = "BoundMan"', 'command = "Nightmare"')
    if target == '70319':
        # The close variant 70318 is ground-only. Cover the gap in air.
        return body.replace('p2dist x >= 175', 'statetype = A || p2dist x >= 175')
    return body


def luffy_commands(path):
    """Repair the installed Egghead player controls after CPU route extraction."""
    text = path.read_text(encoding='latin1')
    if '; BOP Egghead controls' in text:
        return
    pattern = (r'(?im)^\[command\]\nname = "([^"\n]+)"\n'
               r'command = ~D,(D[FB]),([FB]),([abcxyz])\ntime = \d+$')
    text, count = re.subn(pattern, luffy_motion, text)
    if count != 11:
        raise ValueError('Review changed Egghead quarter-circle commands')
    changed = set()
    parts = ['; BOP Egghead controls\n']
    last = 0
    for start, end, state, kind, header, body in _bop25_blocks(text):
        if state != -1 or kind != 'state' or _bop25_field(body, 'type').lower() != 'changestate':
            continue
        target = _bop25_field(body, 'value')
        updated = luffy_player_route(target, body)
        if updated != body:
            changed.add(target)
        parts.extend((text[last:start], header, updated))
        last = end
    if changed != {'900', '66300', '66315', '66345', '70319'}:
        raise ValueError('Review changed Egghead player routes')
    path.write_text(''.join(parts) + text[last:], encoding='latin1')


def bop_command_sections(text):
    """Yield the insertion offset and body of each native command section."""
    starts = [m.start() for m in SECTION_START.finditer(text)]
    for start, stop in zip(starts, starts[1:] + [len(text)]):
        header, _, body = text[start:stop].partition('\n')
        if header.lstrip().casefold().startswith('[command]'):
            yield stop, body


def bop_uses_short_rolls(key):
    # Preserve existing command timing and bindings when installing motion art.
    if key in BOP_NATIVE_INPUT_KEYS:
        return False
    return (fighter_art()['MOTION'] / key / 'atlas.json').is_file()


def bop_short_rolls(path):
    """Keep authored commands first. Accept touch rolls sampled between diagonals."""
    text=path.read_bytes().decode('latin1')
    bindings=set()
    choices={}
    end=0
    for end,body in bop_command_sections(text):
        name=_bop25_field(body,'name')
        motion=re.sub(r'\s+','',_bop25_field(body,'command'))
        # The engine accepts a direction and its following button on the
        # same tick. Treat both notations as one input when testing conflicts.
        bindings.add(re.sub(r'^~?D,([FB])\+',r'D,\1,',motion).lstrip('~'))
        roll=re.fullmatch(r'~?D,D([FB]),(?:\1,)?([abcxyz](?:\+[abcxyz])?)',motion)
        if not roll or not re.fullmatch(r'"[^"]+"',name):continue
        direction,buttons=roll.groups()
        short=f'D,{direction},{buttons}'
        choices.setdefault(short,set()).add(name)
    additions=[]
    for short,names in choices.items():
        if short in bindings or len(names)!=1:continue
        name=next(iter(names))
        additions.append(f'\n[Command]\nname = {name}\ncommand = ~{short}\ntime = 10\n')
    if additions:
        path.write_bytes((text[:end]+''.join(additions)+'\n'+text[end:]).encode('latin1'))
    return len(additions)


def bop_whitebeard_entry(key,body,value,profile=None):
    if profile and value.isdigit() and (int(value) in profile['super'] or int(value) in profile['special']):
        return _bop25_gate(body, '!AILevel || IsHelper || RoundState != 2 || Map(bop33_safe) > 0 || Map(bop33_own) <= 0 || (MoveType = A && MoveContact) || Map(bop40_clock) >= Map(bop_burst_until)')
    if key == 'whitebeard' and re.sub(r'\s+', '', value.lower()) == 'ifelse(random>550,1200,1300)':
        # The legacy dispatcher samples a random destination. Test both
        # cooldowns without evaluating that random expression a second time.
        return _bop25_gate(body, '!AILevel || IsHelper || Map(bop33_safe) > 0 || (Power >= 1000 && Map(bop33_save) <= 0 && Map(bop30_cd_1200) <= 0 && Map(bop30_cd_1300) <= 0 && Map(bop40_clock) >= Map(bop_burst_until))')
    # Close the meterless gap between native melee and run ranges.
    if value=='100' and AI_LEVEL_TOKEN.search(body):
        reach=48 if key=='whitebeard_prime' else 60
        return re.sub(r'(?i)\bp2bodydist\s+x\s*>\s*100\b',f'P2BodyDist X >= {reach}',body)
    if value not in ('200','210','230','240','600','610'):return body
    # Only neutral CPU choices. Preserve human commands, cancels and helpers.
    bypass='!AILevel || IsHelper || !Ctrl || MoveType != I || Map(bop33_safe) > 0 || Map(bop33_own) <= 0'
    if key=='whitebeard_prime' and value in ('200','240'):
        reach=30 if value=='200' else 45
        body=_bop25_gate(body,f'{bypass} || P2BodyDist X < {reach}')
    return _bop25_gate(body,f'{bypass} || Map(bop_last_basic) != {value} || Map(bop40_clock) >= Map(bop_basic_until)')


def bop_genos_charge(state, header, body, target):
    # State 115 is the stationary power-up. The copied aerial AI command
    # otherwise freezes movement in the air and has no timed CPU exit.
    if state in (-1, -2, -3) and target == '115' and 'ai air dash back' in header.lower():
        return _bop25_gate(body, '!AILevel || IsHelper || StateType != A')
    if state == 115 and target == '116':
        return body.rstrip() + """

[State 115, End CPU charge]
type = ChangeState
triggerall = AILevel > 0 && !IsHelper
trigger1 = Time >= 150 || RoundState != 2 || Power >= PowerMax
trigger2 = P2BodyDist X < 55 || InGuardDist || P2MoveType = A
trigger3 = (EnemyNear, NumProj) > 0
value = 116

"""
    return body


def bop_match_controller(key, state, header, body, kind, repairs):
    if (key, state, kind) == ('ace', 3260, 'velset') and (_bop25_field(body, 'x'), _bop25_field(body, 'y')) == ('7', '5'):
        # Relative to the released helper (including its scaled bind offset).
        # Sample only on the existing time-zero tick. Movement can still dodge.
        repairs.append('Entei aims once at release, using actual ticks to impact')
        return _bop25_set(body, 'x', 'Cond(NumEnemy, P2Dist X / Max(1.0, Ceil((-10.0 - Pos Y) / 5.0)), 7)')
    if (key, state, kind) == ('jinbei_pintax', 990, 'changeanim') and _bop25_field(body, 'value').startswith('5030'):
        # Match the Wano version. Physics N otherwise retains the victim's
        # incoming velocity forever, and SelfState requires reaching the floor.
        repairs.append('Haki returns airborne targets to the ground')
        return body.rstrip() + """

[State 990, Haki descent]
type = VelSet
trigger1 = Time = 0 && Pos Y < 0
x = Cond(Vel X > 0, 1, Cond(Vel X < 0, -1, 0))
y = 4

"""
    if kind == 'envshake':
        return bop_limit_quake(body)
    if kind == 'angledraw':
        return bop_stable_scale(key, state, body)
    if (kind, state) == ('palfx', -2) and 'danger mode' in header.lower():
        # Time restarts on every transition, retriggering a 40-tick flash.
        if 'lifemax / 2.5' in body.lower():
            return _bop25_set(body, 'type', 'Null')
    return body


def bop_limit_quake(body):
    amplitude = _bop25_field(body, 'ampl')
    if not re.fullmatch(r'-?\d+', amplitude) or abs(int(amplitude)) <= 12:
        return body
    body = _bop25_set(body, 'ampl', '-9' if amplitude.startswith('-') else '9')
    for field, limit in [('time', 32), ('freq', 120)]:
        value = _bop25_field(body, field)
        if value.isdigit() and int(value) > limit:
            body = _bop25_set(body, field, str(limit))
    return body


BOP_BASE_DRAW_SCALES = {
    ('minato_armor_broken', -2): '.87,.87',
    ('rock_lee_mugenmaker', -2): '.92,.92',
    ('sengoku', -3): '.92,.92',
}


def bop_stable_scale(key, state, body):
    # Remove only the shared transition squash and periodic power-up pulse.
    # Preserve rotation, transformation scales and intentional giant attacks.
    scale = re.sub(r'\s+', '', _bop25_field(body, 'scale')).lower()
    scale = scale.replace('time/50)', 'time/50.0)')
    # The engine already multiplies the hit pose by the CNS size.
    double_hit = (state == -1 and scale.startswith('((const(size.xscale)*')
                  and re.sub(r'\s+', '', _bop25_field(body, 'triggerall')).lower() == 'stateno=5000')
    squash = scale in ('.95,1.05-(sin((time/50.0)*(pi/2))*0.0125)',
                       '1.05-(sin((time/50.0)*(pi/2))*0.0125),.95',
                       '1.0*1.03,1.0*1.03', '1.0*1.02,1.0*1.02')
    if squash or double_hit or scale == BOP_BASE_DRAW_SCALES.get((key, state)):
        return _bop25_set(body, 'scale', '1, 1')
    return body


def bop41_character_repairs(key,files,insertion,r):
    repairs=[]
    if key == 'luffy':
        for path in files:
            if path.name.casefold() == 'luffy egg head.cmd':
                luffy_commands(path)
                repairs.append('Egghead directional inputs, Nightmare, Ultra Slash and airborne down Z')
    if key=='itachi':
        bopitachi_katon_source(files,insertion)
        repairs.append('Katon state 480: bounded own-state CPU recovery after 240 ticks')
    for p in files:
        def adjust(n,k,h,b,script=p):
            if k!='state':return b
            t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
            if key == 'genos' and t == 'changestate':
                return bop_genos_charge(n, h, b, v)
            if t in ('velset','changeanim','envshake','angledraw','palfx'):
                return bop_match_controller(key,n,h,b,t,repairs)
            if key in ('whitebeard','whitebeard_prime') and n in (-1,-2,-3) and t in ('changestate','selfstate'):
                return bop_whitebeard_entry(key,b,v,r)
            if key in ('itachi','kakashi','sasuke') and n in ((550,46000) if key=='itachi' else (46000,)) and t=='changestate' and 'ifelse(time >=' in v.lower() and 'time = 30+random%70' in b.lower():
                # The original target expression and exact timeout stay intact.
                # Gate early random termination only for advanced CPU, not human.
                b=b.rstrip('\r\n')+'\ntrigger2 = Map(bop33_safe) > 0 || P2MoveType = A || InGuardDist\ntrigger3 = Map(bop33_safe) > 0\n'
                if key=='sasuke' and n==46000:
                    b+='trigger5 = AILevel > 0 && Map(bop33_safe) = 0 && Map(bop42_formpath) = 1\ntrigger5 = Time >= 35 && Time < 60\n'
                repairs.append(f'state {n}: deliberate native charge-to-form duration, close threat exit retained');return b+'\n'
            if key=='sanji' and script.name.casefold()=='sobamask.cns' and n==900 and t=='lifeadd' and v=='500' and ('trigger1','Time = 135') in bop28_triggers(b):
                repairs.append('SobaMask state 900: removed +500 HP transformation heal');return _bop25_set(b,'value','0')
            if key=='luffy' and n in (-1,-2,-3) and t in ('changestate','selfstate') and v=='10350' and 'BOP28 ' not in h and {900,901}.issubset(r['form']):
                # 10350 is only the random Boundman/Snakeman dispatcher. The
                # ranked adapter selects the original actual entry states.
                repairs.append('10350 random Gear 4 selector deferred to direct form routes');return _bop25_gate(b,'!AILevel || Map(bop33_safe) > 0')
            if key=='guy' and n==-2 and t=='selfstate' and ('15800 *' in v or 'var(43)' in v):
                # Native rush dispatcher has side effects; never evaluate its
                # destination twice. Defer neutral rush while preparing meter,
                # but preserve committed positive-state follow-up branches.
                repairs.append('Guy neutral rush respects objective preparation');return _bop25_gate(b,'!AILevel || Map(bop33_safe) > 0 || Map(bop40_goal) <= 0 || !Ctrl || MoveType != I || InGuardDist || Power >= PowerMax')
            if key=='luffy' and script.name.casefold()=='gear 5.cns' and n==960 and t=='changestate' and v=='961':
                # The original helper owns Gear 5's lifetime. Use its original
                # exit state, with an earlier optional neutral CPU exit after mastery.
                repairs.append('Gear 5 helper 960 uses native expiry 961 after form mastery');return b.rstrip('\r\n')+'\ntrigger3 = root, AILevel > 0\ntrigger3 = root, Map(bop33_safe) = 0\ntrigger3 = root, Map(bop41_rotate) > 0\ntrigger3 = root, Ctrl\ntrigger3 = root, MoveType = I\ntrigger3 = root, StateType = S\ntrigger3 = Time >= 1200\n\n'
            return b
        _bop25_modify(p,adjust)
    if key=='naruto':
        for p in files:
            if p.name.casefold()=='kurama mode-kurama susanoo.cns':
                count=bop41_avatar_adapter(p,r)
                if count:repairs.append(f'{count} ranked native avatar techniques in states 33000/40000')
    if key in ('itachi','kakashi','sasuke','kaido'):
        count=sum(bop41_avatar_adapter(p,r,key) for p in files)
        if count:repairs.append(f'{count} ranked native transformed-stance attack routes')
    if key in ('naruto','luffy'):
        raw=insertion.read_bytes().decode('latin1');anchor=re.search(r'(?im)^\s*\[statedef\s+-2\][^\r\n]*\r?\n',raw)
        if not anchor:raise ValueError('Missing audited -2 for '+key)
        # Put rotation immediately after the -2 declaration, only when the
        # root is fully neutral, clear of danger, and its actual form is mature.
        exits={2:805,3:905,5:1805,6:1705,7:1605} if key=='naruto' else {1:2905,2:2905}
        states={n for p in files for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')) if k=='statedef'}
        new=[]
        for form,dest in exits.items():
            if dest not in states:continue
            # Naruto's native 805/905/1805/1705/1605 are human-requestable exit commands.
            new.append(f'\n[State -2, BOP41 native form exit {form}]\ntype = ChangeState\ntriggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive && Ctrl && MoveType = I && StateType = S\ntriggerall = Map(bop33_safe) = 0 && Map(bop41_rotate) > 0 && Map(bop41_form) = {form}\ntriggerall = !InGuardDist && P2MoveType != A && (enemynear, NumProj) = 0\ntrigger1 = P2BodyDist X >= 75\nvalue = {dest}\nctrl = 0\n\n')
        if new:insertion.write_bytes((raw[:anchor.end()]+''.join(new)+raw[anchor.end():]).encode('latin1'));repairs.append('native form exits after dwell and unused alternatives')
    if key=='sanji' and not any('removed +500' in x for x in repairs):raise ValueError('Audited Sanji transformation controller changed; inspect pack before building')
    if repairs:r.setdefault('auditRepairs',[]).extend(repairs)


# Expansion 01: source-reviewed, build-time tuning. Existing roster untouched.
BOP43_G6 = ('akainu','fujitora','doflamingo','kid','lucci','ace','crocodile')
BOP43_SCALE = {'shanks':1.0,'akainu':.39,'fujitora':.49,'doflamingo':.48,
               'kid':.48,'lucci':.43,'ace':.50,'crocodile':.42,
               'kuma':.49,'katakuri':.86,'enel':.80}
BOP43_ROUTES = {
    k:{400:'special',410:'counter',450:'special',480:'special',490:'special',
       620:'special',3000:'super',3100:'super',3200:'super',1251125:'unclassified',1251127:'unclassified'}
    for k in BOP43_G6}
BOP43_ROUTES['fujitora'][401]='special'
BOP43_ROUTES.update({
 'shanks':{2600:'form',3000:'super',3100:'super',3200:'super',3300:'super',3305:'super',
           **{i:'special' for i in (2000,2050,2100,2200,2300,2400,2500,2700,1500,1700,1800)}},
 'kuma':{900:'mobility',3000:'counter',1400:'super',3100:'super',3200:'super',
         **{i:'special' for i in (1000,1100,1200,1300,1500,1600,1650,1700)}},
 'katakuri':{500:'charge',1700:'counter',1800:'special',3000:'super',
             **{i:'special' for i in (1000,1100,1300,1400,1500,1600)}},
 'enel':{1500:'super',3000:'super',3050:'super',
         **{i:'special' for i in (1000,1010,1020,1050,1060,1070,1100,1110,1120,1200,1210,1220)}}
})
BOP43_ROUTES['katakuri'].update({n:'special' for n in (250,270,450,630,640,650,1200,1280)})
BOP43_ROUTES['ace'][452]='special'
BOP43_ROUTES['kid'][451]='special'
BOP43_ROUTES['shanks'][220]='special'
BOP43_NAMES = {
 'akainu':('Inugami Guren','Ryusei Kazan','Kazan Bakuhatsu','Magma Eruption'),
 'fujitora':('Jigoku Tabi','Unseen Amusements','Abare Himatsuri','Gravito'),
 'doflamingo':('Black Knight','Torikago','God Thread','Haoshoku no Haki'),
 'kid':('Metal Palm','Junk Ball','Magnetic Camp','Magnetic Barrier'),
 'lucci':('Rankyaku Gaichou','Rankyaku Rendan','Rokuogan','Soru'),
 'ace':('Hiken','Enjomo','Dai Enkai Entei','Kyokaen'),
 'crocodile':('Sables','Pesado / Spada','Ground Seco','Sables counter')}
for _key,_names in BOP43_NAMES.items():
    BOP41_NAMES.setdefault(_key,{}).update(dict(zip((3000,3100,3200,410),_names)))
    BOP41_NAMES[_key].update({400:'Standing special',450:'Down special',480:'Aerial down special',490:'Side special',620:'Aerial special'})
BOP41_NAMES['shanks']={2600:'Busoshoku Haki',3000:'Slave Mutilation',3100:'Drunk Dance',3200:'Katana Explosion',3300:'Pirate Earthquake (air)',3305:'Pirate Earthquake (ground)',2000:'Rage Kick',2050:'Rage Kick (air)',2100:'Flying Rush',2200:'Genei Shiranui',2300:'Katana Geyser',2400:'Katana Slash',2500:'Speed Cut',2700:'Slaves Attack',1500:'Haki Flying Rush',1700:'Haki Katana Geyser',1800:'Haki Katana Slash'}
BOP41_NAMES['kuma']={900:'Teleport',3000:'Paw Guard',1400:'Teleport Attack',3100:'Pacifista Cyborg',3200:'Ursus Shock',1000:'Pad Ho',1100:'Jump Pad Ho',1200:'Tsuppari Pad Ho',1300:'Jump Tsuppari Pad Ho',1500:'Jump Upper Attack',1600:'Laser Beam down',1650:'Laser Beam up',1700:'Jump Laser Beam'}
BOP41_NAMES['katakuri']={1700:'Kenbunshoku Haki',1800:'Haoushoku Haki',3000:'Zan Giri Mochi',500:'Power Charge',1000:'Crushing Mochi',1100:'Mochi Ginchaku',1300:'Yaki Mochi',1400:'Amadare Mochi',1500:'Musou Donuts',1600:'Elephant Combination'}
BOP41_NAMES['enel']={1500:'Super God Palm',3000:'Triple Kung Fu Palm',3050:'Smash Kung Fu Upper',1000:'Light Palm',1010:'Strong Palm',1020:'Fast Palm',1050:'Light Knee',1060:'Strong Knee',1070:'Fast Knee',1100:'Light Upper',1110:'Strong Upper',1120:'Fast Upper',1200:'Light Blow',1210:'Strong Blow',1220:'Fast Blow'}
BOP41_NAMES['katakuri'].update({250:'Nagare Mochi',270:'Nagare Mochi Fin',450:'Mochi Hadan',630:'Kagami Mochi',640:'Yanagi Mochi',650:'Bean Throw',1200:'Mochi Tsuki',1280:'Mochi Tsuki (air)'})
BOP41_NAMES['shanks'][220]='Haoshoku Haki'
BOP41_NAMES['ace'][452]='Down special follow-up'
BOP41_NAMES['kid'][451]='Down special follow-up'
BOP41_FORMS['shanks']={2600:'Busoshoku Haki'}
BOP41_FAMILIES.update({'shanks':{3305:3300,2050:2000,1500:2100,1700:2300,1800:2400},
                       'kuma':{1100:1000,1300:1200,1650:1600,1700:1600},'katakuri':{1280:1200},
                       'enel':{1010:1000,1020:1000,1060:1050,1070:1050,1110:1100,1120:1100,1210:1200,1220:1200}})
for _key,_routes in BOP43_ROUTES.items():
    BOP41_OVERRIDES.setdefault(_key,{}).update(_routes)
    BOP41_ADAPTED.add(_key)
BOP30_PERSONALITIES.update({
 'shanks':('Sword pressure and Haki timing',28,24,0,10,10,22),
 'akainu':('Magma zone pressure',0,29,0,10,0,23),
 'fujitora':('Gravity and range control',0,27,0,12,2,24),
 'doflamingo':('String traps and control',0,26,0,15,8,24),
 'kid':('Magnetic pressure',0,27,0,10,4,24),
 'lucci':('Fast close-range assault',0,24,0,18,22,24),
 'ace':('Fire spacing',0,29,0,10,8,24),
 'crocodile':('Sand zoning',0,28,0,16,5,23),
 'kuma':('Paw defence and beams',0,25,0,24,19,20),
 'katakuri':('Observation Haki and mochi',0,27,17,22,8,24),
 'enel':('Close-range and paid techniques',0,25,0,12,10,24)})
def bop43_resize(path,scale):
    raw=path.read_bytes().decode('latin1')
    m=re.search(r'(?im)^[ \t]*\[size\][^\r\n]*\r?\n',raw)
    if not m:raise ValueError('Expansion: missing Size '+str(path))
    nxt=SECTION_START.search(raw[m.end():]);end=m.end()+nxt.start() if nxt else len(raw)
    sec=raw[m.end():end];old={}
    for field in ('xscale','yscale'):
        old[field]=_bop25_field(sec,field)
        if not re.fullmatch(r'(?:\d+(?:\.\d*)?|\.\d+)',old[field]):raise ValueError('Expansion: nonliteral scale '+str(path))
        sec=_bop25_set(sec,field,str(scale))
    path.write_bytes((raw[:m.end()]+sec+raw[end:]).encode('latin1'))
    return old
def bop43_apply(upstream):
    report={}
    for d in bop30_playable_dirs(upstream):
        key=d.name
        if key not in BOP43_SCALE:continue
        refs=bop27_def(d);files=bop28_scripts(d,refs)
        scale=BOP43_SCALE[key]
        r={'oldScale':bop43_resize(bop27_path(d,refs['cns']),scale),'scale':scale,
           'spacing':0,'counter':0,'haki':0,'charge':0,'duplicateAudio':0}
        # Resize only base fighter scale, not authored explosions, cinematics or helper offsets.
        # For the seven GPC fighters adjust literal short-range CPU geometry, not
        # projectile range, player commands, damage or velocity.
        for p in files:
            def change(n,k,h,b,script=p):
                if k!='state':return b
                t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
                if key in BOP43_G6:
                    if script.name.lower()==AI_SCRIPT_NAME and n==-2 and t=='changestate' and AI_LEVEL_TOKEN.search(b):
                        if v in ('250','350','3280','2280','400','401','490','600','610','620','3200') or 'ifelse(random < 500,200,300)' in v:
                            ratio=scale/.9
                            def distance(m):
                                def val(x):return str(int(round(int(x)*ratio)))
                                return m[1]+('['+val(m[3])+','+val(m[4])+']' if m[3] is not None else val(m[5]))
                            b,count=re.subn(r'(?i)(\bp2bodydist\s*x\s*(?:<=|>=|<|>|=)\s*)(?:(\[)\s*(-?\d+)\s*,\s*(-?\d+)\s*\]|(-?\d+))',distance,b)
                            r['spacing']+=count
                        if 'ifelse(pos y >= 0,60,65)' in v:
                            # Close the original 30--100px neutral dead zone.
                            b,count=re.subn(r'(?i)(p2bodydist\s*x\s*>\s*)100\b',lambda m:m[1]+str(max(32,round(65*scale/.9))),b);r['spacing']+=count
                        if v=='410':
                            # Native hit-only escape; no artificial neutral counter.
                            b,count=re.subn(r'(?i)(random\s*<\s*\(ailevel\s*\*\s*)1(\))',r'\g<1>4\2',b);r['counter']+=count
                            b=_bop25_gate(b,'!IsHelper && Alive && RoundState = 2 && (!AILevel || Map(bop30_cd_410) <= 0)')
                    if script.name.lower()=='common1.cns' and n==60 and t=='changestate':
                        # Native running exit must agree with the resized attack reach.
                        b,count=re.subn(r'(?i)(ailevel\s*>\s*0\s*&&\s*p2bodydist\s*x\s*<\s*)(30|50)\b',lambda m:m[1]+str(max(12,round(int(m[2])*scale/.9))),b);r['spacing']+=count
                if key=='shanks' and script.name.lower()==AI_SCRIPT_NAME and n in (-1,-2,-3):
                    if t in ('changestate','selfstate'):
                        if v=='100' and 'numexplod(2630)=0' in b.lower():
                            # The original run input also exists in Haki mode.
                            b=re.sub(r'(?im)(^[ \t]*triggerall\s*=\s*)numexplod\(2630\)\s*=\s*0',r'\g<1>1',b)

                        b,count=re.subn(r'(?im)(^[ \t]*trigger(?:all|\d+)[ \t]*=[^\r\n;]*?)\bvar\s*\(\s*9\s*\)\s*=\s*1\b',r'\1AILevel > 0',b)
                        # AI recognition in existing planner; the native AI flag is still initialized.
                        r['haki']+=count
                    if t=='varset' and _bop25_field(b,'v')=='14' and v=='0' and 'hold_c' in b:
                        b,count=re.subn(r'(?im)(^[ \t]*trigger1\s*=\s*)(command\s*!=\s*"hold_c")',r'\1AILevel = 0 && \2',b);r['haki']+=count
                if key=='katakuri' and script.name.lower()==AI_SCRIPT_NAME and n in (-1,-2,-3) and t=='changestate' and v=='501' and 'stateno = 500' in b.lower():
                    # Retain native end animation, add threat and duration exits for CPU.
                    b=b.rstrip()+'\ntrigger3 = InGuardDist || P2MoveType = A && P2BodyDist X < 80\ntrigger4 = Time >= 220\n\n';r['charge']+=1
                return b
            _bop25_modify(p,change)
            # Exact repeated audio controllers are redundant: never delete distinct
            # sounds, animation, HitDefs, projectiles, or visual layers.
            raw=p.read_bytes().decode('latin1');parts=[];pos=0;prev=None
            for a,z,n,k,h,b in _bop25_blocks(raw):
                parts.append(raw[pos:a]);pos=z
                ident=(n,tuple(x.strip().lower() for x in b.splitlines() if x.strip() and not x.lstrip().startswith(';'))) if k=='state' and _bop25_field(b,'type').lower()=='playsnd' else None
                if ident and ident==prev:r['duplicateAudio']+=1
                else:parts.append(h+b)
                prev=ident
            parts.append(raw[pos:]);new=''.join(parts)
            if new!=raw:p.write_bytes(new.encode('latin1'))
        if key=='shanks':
            ai=next(p for p in files if p.name.lower()==AI_SCRIPT_NAME)
            raw=ai.read_bytes().decode('latin1')
            anchor=re.search(r'(?im)^[ \t]*\[statedef\s+-2[ \t]*\][^\r\n]*\r?\n',raw)
            if not anchor:raise ValueError('Shanks: no native -2 state')
            # Existing human Haki inputs: 1200 = sword, 1210 = kick.
            # Do not bypass Haki flag or interrupt active moves.
            extra="\n[State -2, BOP43 Haki normal]\ntype = ChangeState\ntriggerall = !IsHelper && AILevel > 0 && Alive && RoundState = 2\ntriggerall = var(14) = 1 && NumExplod(2630) > 0 && Ctrl && MoveType = I && StateType != A\ntriggerall = P2StateType != L && P2BodyDist X = [-5,25] && P2BodyDist Y = [-40,10]\ntrigger1 = Random < 115\nvalue = ifelse(Random < 500,1200,1210)\nctrl = 0\n\n"
            ai.write_bytes((raw[:anchor.end()]+extra+raw[anchor.end():]).encode('latin1'))
            r['hakiNormals']=1
        report[key]=r
    print('Expansion 01 engine tuning:' ,json.dumps(report),flush=True)
    return report

# Expansion stability: corrections applied to installed source copies only.
BOP44_RECOVERY = """
[State -2, BOP44 recovery horizontal]
type = PosSet
triggerall = !IsHelper && Alive && RoundState = 2 && NumEnemy > 0 && !NumPartner
trigger1 = Map(bop44_recover) = 2
trigger1 = Abs(P2Dist X) > 400
x = Pos X + (P2Dist X - ifelse(P2Dist X >= 0,60,-60)) * Facing

[State -2, BOP44 recovery vertical]
type = PosSet
triggerall = !IsHelper && Alive && RoundState = 2 && NumEnemy > 0 && !NumPartner
trigger1 = Map(bop44_recover) = 2
trigger1 = Pos Y > 20 || Pos Y < -300
y = 0

[State -2, BOP44 recovery velocity]
type = VelSet
triggerall = !IsHelper && Alive && RoundState = 2 && NumEnemy > 0 && !NumPartner
trigger1 = Map(bop44_recover) > 0
x = 0
y = 0

[State -2, BOP44 restore native ownership]
type = SelfState
triggerall = !IsHelper && Alive && RoundState = 2 && NumEnemy > 0 && !NumPartner
trigger1 = Map(bop44_recover) > 0
value = ifelse(Pos Y < -5,5050,0)
ctrl = ifelse(Pos Y < -5,0,1)

"""

def bop44_haki_reset(b):
    # CPU does not hold a human button. Make the FX and reset use the exact same condition.
    b=re.sub(r'(?im)^([ \t]*trigger1\s*=\s*)[^;\r\n]+',r'\g<1>AILevel = 0 && command != "hold_c"',b)
    b=re.sub(r'(?im)^([ \t]*trigger2\s*=\s*)[^;\r\n]+',r'\g<1>NumExplod(2630) = 0',b)
    return b.rstrip()+'\ntrigger3 = AILevel > 0 && Ctrl && MoveType = I && (Power <= 0 || (Map(bop41_age) >= 480 && Power >= 2500))\ntrigger4 = RoundState != 2 || !Alive\n\n'

def bop44_shanks_sound(b,channel):
    b=_bop25_set(b,'volume','0')  # legacy volume is an offset; 0 is nominal volume
    b=_bop25_set(b,'channel',str(channel))
    b=_bop25_set(b,'lowpriority','1')
    b=_bop25_set(b,'loop','0')
    return b

def bop44_apply(upstream,report):
    for d in bop30_playable_dirs(upstream):
        key=d.name
        if key not in report:continue
        r=report[key];files=bop28_scripts(d,bop27_def(d));stats={'counterSelfState':0,'tagGuards':0,'nativeOwnerGuards':0,'hakiFixes':0,'splitMochi':0,'recovery':1}
        insertion=None
        for p in files:
            raw=p.read_bytes().decode('latin1')
            if insertion is None and re.search(r'(?im)^\s*\[statedef\s+-2\]',raw):insertion=p
            parts=[];pos=0
            for a,z,n,k,h,b in _bop25_blocks(raw):
                parts.append(raw[pos:a]);pos=z;t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value');tr=' '.join(x for _,x in bop28_triggers(b))
                if k=='state' and n in (-1,-2,-3):
                    if key in BOP43_G6 and t=='changestate' and v=='410' and re.search(r'(?i)movetype\s*=\s*H',tr):
                        # This counter is a legitimate hit escape. ChangeState inherits the attacker's state bank.
                        # SelfState preserves all original cost/hit/stance gates and restores the fighter's own state bank.
                        b=_bop25_set(b,'type','SelfState');stats['counterSelfState']+=1
                    elif key in BOP43_G6 and t in ('changestate','selfstate') and v.isdigit() and 1251100<=int(v)<1251200:
                        b=_bop25_gate(b,'NumPartner > 0');stats['tagGuards']+=1
                    elif t=='changestate' and re.search(r'(?i)\bailevel\b|\bcommand\b',tr):
                        # CPU cannot use an ordinary self-authored attack while in the opponent's state bank.
                        # Do not change native state/animation chains or human inputs.
                        b=_bop25_gate(b,'!AILevel || IsHelper || Map(bop33_own) > 0');stats['nativeOwnerGuards']+=1
                    if key=='katakuri' and t=='changestate' and re.fullmatch(r'(?i)ifelse\(pos y < 0,1280,1200\)',v):
                        ground=_bop25_gate(_bop25_set(b,'value','1200'),'Pos Y >= 0 && StateType != A')
                        air=_bop25_gate(_bop25_set(b,'value','1280'),'Pos Y < 0 && StateType = A')
                        parts.append(h+ground+'\n'+h+air);stats['splitMochi']+=1;continue
                    if key=='shanks' and p.name.lower()==AI_SCRIPT_NAME and n==-2 and 'var(14)' in tr.lower():
                        if t in ('palfx','playsnd','varset') and 'hold_c' in tr:
                            b=bop44_haki_reset(b);stats['hakiFixes']+=1
                            if t=='palfx':
                                # A short coloured flash on actual exit, not every CPU tick.
                                for field,value in [('time','5'),('add','25,25,35'),('mul','256,256,256'),('sinadd','0,0,0,1'),('invertall','0'),('color','256')]:b=_bop25_set(b,field,value)
                            elif t=='playsnd':b=bop44_shanks_sound(b,7)
                            elif t=='varset' and _bop25_field(b,'v')=='14':
                                b=_bop25_set(b,'ignorehitpause','1')
                                # Record re-entry cooldown before clearing the native form flag.
                                stamp='\n[State -2, BOP44 Haki exit cooldown]\ntype = MapSet\n'+''.join(g+' = '+x+'\n' for g,x in bop28_triggers(b))+'map = "bop44_haki_until"\nvalue = GameTime + 240\nignorehitpause = 1\n\n'
                                parts.append(stamp)
                        elif t=='palfx':
                            # Legacy negative multiply/invert on every tick is unsafe in WebGL. Keep a subdued coloured aura.
                            hit='helper(2640)' in tr.lower()
                            for field,value in [('time','2'),('add','12,12,20' if hit else '0,0,0'),('mul','210,210,235' if hit else '185,185,205'),('sinadd','0,0,0,1'),('invertall','0'),('color','256')]:b=_bop25_set(b,field,value)
                            if hit:b=_bop25_gate(b,'NumHelper(2640) > 0')
                            stats['hakiFixes']+=1
                        elif t=='playsnd' and 'helper(2640)' in tr.lower():
                            b=_bop25_gate(b,'NumHelper(2640) > 0 && GameTime >= Map(bop44_haki_sound)')
                            b=bop44_shanks_sound(b,7)
                            # Set the next allowed tick after the exact same sound condition, without a per-frame loop.
                            parts.append(h+b+'\n[State -2, BOP44 Haki impact audio cooldown]\ntype = MapSet\n'+''.join(g+' = '+x+'\n' for g,x in bop28_triggers(b))+'map = "bop44_haki_sound"\nvalue = GameTime + 24\nignorehitpause = 1\n\n');stats['hakiFixes']+=1;continue
                    if key=='shanks' and t in ('changestate','selfstate') and v=='2600':
                        b=_bop25_gate(b,'!AILevel || GameTime >= Map(bop44_haki_until)')
                parts.append(h+b)
            parts.append(raw[pos:]);new=''.join(parts)
            if new!=raw:p.write_bytes(new.encode('latin1'))
        if insertion is None:raise ValueError('BOP44 no recovery insertion for '+key)
        raw=insertion.read_bytes().decode('latin1');anchor=re.search(r'(?im)^[ \t]*\[statedef\s+-2[ \t]*\][^\r\n]*\r?\n',raw)
        extra=BOP44_RECOVERY
        if key=='shanks':
            # Clear only the Haki marker after a genuine exit; base attacks can resume immediately.
            extra+="""
[State -2, BOP44 remove expired Haki marker]
type = RemoveExplod
triggerall = !IsHelper && Var(14) = 0 && StateNo != 2600
trigger1 = NumExplod(2630) > 0
id = 2630
ignorehitpause = 1

"""
            assert stats['hakiFixes']>=6,stats
        if key in BOP43_G6:assert stats['counterSelfState']==2,(key,stats)
        if key=='katakuri':assert stats['splitMochi']==2,stats
        insertion.write_bytes((raw[:anchor.end()]+extra+raw[anchor.end():]).encode('latin1'))
        r['stability']=stats
    print('Expansion stability repairs:',json.dumps({k:v['stability'] for k,v in report.items()}),flush=True)


def bop44_selftest():
    b='\ntype = VarSet\ntriggerall = var(14) = 1\ntrigger1 = AILevel = 0 && command != "hold_c"\ntrigger2 = NumExplod(2630) = 0\nv = 14\nvalue = 0\n'
    fixed=bop44_haki_reset(b)
    assert 'AILevel = 0 && command != "hold_c"' in fixed and 'NumExplod(2630) = 0' in fixed
    assert 'trigger3 = AILevel > 0 && Ctrl' in fixed and 'trigger4 = RoundState != 2' in fixed
    assert 'type = SelfState' in BOP44_RECOVERY and BOP44_RECOVERY.count('!NumPartner')==4
    print('Expansion Haki exit and recovery predicate selftest passed',flush=True)


def bop43_clone(key,kind,num,body,manual):
    # Do not turn combo-only hit escapes into neutral actions.
    if key in BOP43_G6 and num==410:return None
    if kind not in ('form','super','special','counter','charge','mobility'):return None
    if num not in BOP43_ROUTES[key]:return None
    if manual and key not in ('enel','shanks','kuma','katakuri'):return None
    if manual and key=='kuma' and num!=1650:return None
    if manual and key=='katakuri' and num not in (1200,1280,3000,1600):return None
    if manual and key=='shanks' and num not in (1500,1700,1800,3200,2000,3300,3305):return None
    # Source-reviewed command-only entries use the existing command/form/stance
    # prerequisites, plus conservative range; no charge or transformation fabricated.
    if manual:
        if key=='enel':
            reach=70 if num in (1050,1060,1070,1500) else 40
            body=_bop25_gate(body,f'P2BodyDist X = [-10,{reach}] && P2BodyDist Y = [-45,15]')
        elif key=='kuma':body=_bop25_gate(body,'P2StateType = A && P2BodyDist X = [25,170]')
        elif key=='katakuri':body=_bop25_gate(body,'P2BodyDist X = [20,220] && P2BodyDist Y = [-50,30]')
        else:body=_bop25_gate(body,'P2BodyDist X = [-10,85] && P2BodyDist Y = [-45,20]')
    if key=='shanks' and not manual:
        # Only standalone range RNG; do not remove conditionals that select a branch.
        body=re.sub(r'(?im)(^[ \t]*trigger(?:all|\d+)[ \t]*=[ \t]*)random\s*=\s*\[\s*\d+\s*,\s*\d+\s*\]\s*(?=;|$)',r'\g<1>1',body)
        if num==2600:body=_bop25_gate(body,'var(14) = 0 && !InGuardDist')
    return bop28_clone(key,kind,num,bop41_strip_rng(body),manual,False,True)



def bop43_verify_profiles(profiles,tuning):
    for key,info in tuning.items():
        p=profiles.get(key)
        if not p:raise ValueError('Expansion tuning: missing profile '+key)
        expected={n for n,k in BOP43_ROUTES[key].items() if k in BOP30_KINDS}
        actual={n for k in BOP30_KINDS for n in p.get(k,[])}
        missing=expected-actual
        if missing:raise ValueError(f'Expansion tuning: {key} missing reviewed entries {sorted(missing)}')
        ranked=len(actual-set(p.get('nativeOnly',[])))
        if p.get('rankedRoutes')!=ranked:
            raise ValueError(f'Expansion tuning: {key} expected {ranked} ranked routes, got {p.get("rankedRoutes")}')
        info['rankedRoutes']=ranked
        info['nativeOnly']=p.get('nativeOnly',[])
    print('Expansion tuning: reviewed route coverage verified',flush=True)

# The selected packs have no ranked charge. Use each character's own
# standing animation expression so gaining power cannot change costumes.
BOP_CHARGE_IDLE = dict.fromkeys((*BOP43_G6, 'law', 'ben_ultimate_alien'), 'Var(11)')
BOP_CHARGE_IDLE.update(kuma='0', shanks='IfElse(Var(14) = 1, 870, 0)')


def bop_add_charge(directory, files, profile, entries):
    key = directory.name
    if profile['charge']:
        return
    if key == 'genos':
        state = 115
    elif key in BOP_CHARGE_IDLE or profile.get('waveBalance'):
        state = bopstreet_charge(directory, files, ranked_only=True, animation=BOP_CHARGE_IDLE.get(key, '0'))
        profile['fallbackCharge'] = state
    else:
        return
    body = f'type = ChangeState\ntriggerall = StateType = S\ntrigger1 = Ctrl\nvalue = {state}\n'
    clone = bop28_clone(key, 'charge', state, body, universal=True)
    if not clone:
        raise ValueError(f'{key}: missing charge eligibility')
    entries.append(bop30_tune_clone(clone, 'charge', state))
    profile['charge'].append(state)


# Keep the roster explicit. Variants use unrelated state and animation tables.
BOP_NARUTO_KEYS = frozenset("""
borushiki_mf boruto_sage deidara_ugh gaara_g6 gaara_kimisei gaara_stardust goruto guy hashirama
hiruzen_edo itachi itachi_salah itachi_stardust jiraiya juugo_kamui kabuto kabuto_cloak_g6
kaguya_babydesu kakashi killer_bee_salah kimimaro_mikel kisame_frak20 konan_frak20 madara
madara_all_forms minato minato_armor_broken nagato naruto naruto_hokage neji_babydesu
neji_gabrieldra obito obito_blood_night orochimaru pain raikage_a_konn12 raikage_ay rock_lee
rock_lee_lucas rock_lee_mugenmaker rock_lee_stardust sai_g6 sakura_damaylor sasori_inseph
sasuke sasuke_akatsuki_kimisei sasuke_fms sasuke_rinnegan_vegetto sasuke_the_last_vegetto
shikamaru_g6 shisui_salah tobi_frak20 tsunade_babydesu yamato_wood zabuza_vovan
""".split())

# Literal destinations only. Match CPU and combo branches to the installed
# command for that form. A present destination always takes precedence.
BOP_REPAIR_ROUTES = {
    'janemba_knightmare': {(5900, 1): 0},  # subsequent rounds start in idle
    # SS1 Trunks uses the same airborne B controller as base. His SS2
    # combo has its own controller and is intentionally left alone.
    'trunks': {(-1, 2610): 610},
    'beerus': {**{(n, 19300): 300 for n in (19230, 19240)},
               **{(n, 21300): 300 for n in (21220, 21230, 21240, 21250)},
               **{(n, old): new for n in (19330, 19340) for old, new in ((19600, 600), (19620, 620))}},
    'gohan': {(12205, 12315): 12300, (12206, 12313): 12300,
              (12207, 12318): 12300, (12208, 12318): 12300},
    'goku_gt_rafamugen': {**{(n, 15400): 400 for n in (15200, 15210, 15230, 15240, 15300, 15310)},
                          **{(n, 15620): 620 for n in (15330, 15600, 15605, 15610, 15615)}},
    'vegeta_majin_doly': {(190, 192): 191, (8470, 8471): 8474},
    'vegeta_omni_god': {**{(n, 21300): 300 for n in (21200, 21220, 21230)},
                        **{(n, 21400): 400 for n in (21200, 21210, 21220, 21230)}},
    'ichigo': {(-2, 470): 450, (-2, 640): 650, (60, 2450): 2400, (70, 2450): 2400,
               (62, 615): 610, (72, 615): 610, (503, 1800): 501, (2503, 21800): 506},
    'mayuri': {(-2, 220): 300},
    'merged_zangetsu': {(600, 17610): 610},
    'zangetsu_kuro_v2': {(50600, 17610): 50610},
    'oetsu_nimaiya': {(130, 1361): 131, (131, 161): 130},
    'tenjiro': {(600, 610): 640},
    'toshiro': {(600, 615): 620, (610, 615): 620, (2070, 1620): 11620,
                (13240, 410): 13410, (13240, 1340): 13340},
    'urahara_shikai_bankai': {(1111900, 192): 191},
    'borushiki_mf': {(1600, 5): 0},
    'boruto_sage': {(60, 2200): 200, (70, 2200): 200},
    'deidara_ugh': {(60, 2200): 200, (105, 106): 52, (15221, 15040): 15000},
    'goruto': {(n, 620): 610 for n in (310, 350, 705)},
    'hashirama': {(60, 2200): 200},
    'itachi': {(39501, 33000): 39001},
    'juugo_kamui': {(400, 220): 410, (600, 610): 50, (600, 620): 50},
    'kabuto_cloak_g6': {(2090, 1095): 2095},
    'kakashi': {(39501, 33000): 39001, (9755, 9760): 0},
    'kimimaro_mikel': {(1880, 332): 50},
    'naruto': {(-2, 29900): 25900},  # Sage summon, same form gate as the human input
    'neji_gabrieldra': {(5110, 12050): 5150},
    'obito_blood_night': {(400, 1): 0},
    'sasori_inseph': {(9198, 4195): 9195, (9398, 4395): 9395},
    'rock_lee_lucas': {(-2, 105): 102, (405, 410): 409},
    'rock_lee_mugenmaker': {(405, 410): 407},
    'sasuke': {(2060, n + 2000): n for n in (200, 300, 400, 600)},
    'sasuke_rinnegan_vegetto': {(2060, n + 2000): n for n in (300, 400, 600)},
}
BOP_REPAIR_HIT_ROUTES = {
    'kabuto_cloak_g6': {(2050, 1055): 2055, (2150, 1160): 2160, (4250, 3255): 4255},
    'deidara_ugh': {(415, 306): 406, (416, 306): 406, (2601, 206): 1160,
                    (2621, 206): 1161, (2631, 2061): 1160},
    'kimimaro_mikel': {(1890, 15001): 1891},
    'guy': {(63580, 3585): 63585, (63585, 3585): 63585},
}
BOP_SUSANOO = {'kakashi', 'itachi', 'sasuke', 'sasuke_rinnegan_vegetto', 'madara_all_forms'}
BOP_REPAIR_FX = {
    'aizen_akashi': {580},  # teleport
    'gaara_stardust': {452, 454, 458}, 'goruto': {1670, 6080, 6081, 6082, 6083},
    'hiruzen_edo': {760}, 'itachi_stardust': {1280},
    'konan_frak20': {1670}, 'sasori_inseph': {1650},
}
BOP_HELPER_LINKS = {
    ('toshiro', 1650): 131650,  # small ice pillar, separate from the large 1655
    ('itachi', 1280): 1080, ('itachi', 38620): 3221, ('minato', 590): 593,
    ('rock_lee_mugenmaker', 444): 440, ('rock_lee_mugenmaker', 1562): 440,
    ('sasori_inseph', 1680): 1780,
}
BOP_HELPER_FINISH = {
    'frieza': {(11580, 3355)},
    'goku_dbs': {(21185, 21551)},
    'gotenks_mikel': {(751550, 555)},
    'ichigo_fullbring_kamisei': {(29150, 1251)},
    'kimimaro_mikel': {(0, 227), (335, 227), (425, 227), (426, 227), (1820, 15001)},
    'konan_frak20': {(1505, 1004)}, 'minato': {(2416, 102)},
}
# These portrait spawners have no body or exit. Their own finite effects
# and sounds start on tick zero. Keep a generous tail for the cut-in.
BOP_PORTRAITS = {
    'byakuya': {3070, 3071},
    'kenpachi': {1370, 1373, 3070, 3072, 3073, 3074},
}
BOP_HELPER_END = {
    # Release Sun 2 on tick 69. A missed grab by Majin Vegeta has no
    # hit transition to 1155, so retire it after it passes the camera.
    ('jiren_full_power', 3241): 'Time > 69 && (Pos Y > 80 || FrontEdgeDist < -160 || Time >= 240)',
    ('vegeta_majin_doly', 1115): 'FrontEdgeDist < -80 || Time >= 120',
    **{(k, n): 'Time >= 120' for k, nums in BOP_PORTRAITS.items() for n in nums},
    ('tenjiro', 8000): 'Time >= 180',  # second portrait starts at tick 72
    ('boruto_sage', 3525): 'Root, StateNo != [3500,3510]',
    ('guy', 32200): 'Time >= 2',
    ('jiraiya', 1611): 'Time >= 30 && !NumTarget',
    ('hashirama', 3011): 'Time >= 2 && (Root, Ctrl) && (Root, MoveType = I)',
}


BOP_DRAGON_ANIM = {
    # The two Jiren scripts select 400 or 401 again on tick zero.
    ('jiren', 620, 620): 400, ('jiren_full_power', 620, 620): 400,
    ('majin_buu', 1201, 1201): 50,  # airborne escape after the smoke
    ('vegeta', 12200, 12222): 12200,
    ('vegito', 12675, 12675): 12655,  # SSJ aerial A+B follow-up
}

BOP_BLEACH_ANIM = {
    ('aizen', 205, 7250): 205,
    ('tenjiro', 420, 320): 420,
    ('toshiro', 13340, 340): 13340,
    # The adult casting action holds through the large pillar at tick 50.
    ('toshiro', 131600, 131600): 131800,
    ('toshiro', 131650, 131650): 1650,
}


def bop_repair_anim(key, n, old):
    if key in BOP_DRAGON_KEYS:
        return BOP_DRAGON_ANIM.get((key, n, old))
    if key in BOP_BLEACH_KEYS:
        return BOP_BLEACH_ANIM.get((key, n, old))
    if key in BOP_SUSANOO and n == old and n in (33085, 35085, 37085, 39085, 39086):
        return n - 5  # reuse the invisible shield's collision action during hit pause
    if key in ('sasuke', 'sasuke_rinnegan_vegetto'):
        return {(2060, 2100): 100, (2061, 2101): 102, (2070, 2105): 105, (2071, 2106): 102}.get((n, old))
    if key == 'rock_lee_lucas' and (n, old) == (8600, 5060):
        return 5050
    if key == 'kakashi':
        return {(2060, 110): 100, (2070, 115): 105, (1258, 1256): 1255, (1259, 1257): 1254}.get((n, old))
    if key == 'naruto' and (n, old) == (42085, 33085):
        return 42080
    return None


# Native AIR numbers with a costume offset. Prefer the real transformation
# when present and use the corresponding base pose for a missing action.
BOP_REPAIR_DYNAMIC = {
    ('ichigo', 62): (102, 110), ('ichigo', 72): (107, 115),
    ('kabuto_cloak_g6', 65): (102, 110),  # forward air dash
    ('gaara_kimisei', 50050): (910, 150),  # guard recoil
    ('gaara_kimisei', 50250): (911, 130),  # clash hold
    ('gaara_kimisei', 50251): (912, 140),  # release
}


# These helpers are short timers, with no drawable content of their own.
BOP_REPAIR_TIMERS = {('ichigo_mugetsu', 3070), ('sasuke_fms', 9999), ('kaguya_babydesu', 9999), ('tsunade_babydesu', 99999)}


def bop_variant_action(key, old, fallback):
    # Ichigo has separate aerial dashes for Horn of Salvation and Bankai.
    if key == 'ichigo':
        variant = f'{fallback}+var(11)'
        fallback = f'Cond(SelfAnimExist({variant}), {variant}, {fallback})'
    return f'Cond(SelfAnimExist({old}), {old}, {fallback})'


def bop_repair_definition(key, n, body, actions):
    if key in BOP_DRAGON_KEYS:
        body = bop_dragon_animation(key, n, body, 'anim')
    old = _bop25_field(body, 'anim')
    if not old and ((key, n) in BOP_REPAIR_TIMERS or n in BOP_PORTRAITS.get(key, ())):
        body = _bop25_set(body, 'anim', '-2')
    base, fallback = BOP_REPAIR_DYNAMIC.get((key, n), (None, None))
    if fallback in actions and old.replace(' ', '').lower() == f'{base}+var(11)':
        body = _bop25_set(body, 'anim', bop_variant_action(key, old, fallback))
    if old.isdigit() and int(old) not in actions:
        fixed = bop_repair_anim(key, n, int(old))
        if fixed in actions:
            body = _bop25_set(body, 'anim', str(fixed))
    end = BOP_HELPER_END.get((key, n))
    if end:
        body += bop6_controller_text(n, 'spent helper', 'DestroySelf', [
            ('triggerall', 'IsHelper'), ('trigger1', end), ('removeexplods', '1')])
    return body


def bop_optional_target(body, old):
    guard = f'SelfStateNoExist({old})'
    return body if guard in body else _bop25_gate(body, guard)


def bop_repair_exit(key, n, old, body):
    if (n, old) in BOP_HELPER_FINISH.get(key, ()):
        # Only helpers should enter these endings. Let a root recover if
        # an external script also calls one of these states.
        end = _bop25_gate(_bop25_set(bop_repair_destroy(body), 'removeexplods', '1'), 'IsHelper')
        if n == 0:
            return end
        root = _bop25_gate(_bop25_set(body, 'value', 'ifelse(Pos Y < 0,50,0)'), '!IsHelper')
        return end.rstrip() + f'\n\n[State {n}, Recovery]\n' + _bop25_set(root, 'ctrl', '1')
    if (key, n, old) == ('nnoitra', 8100, 8001):
        # Match the victim's normal release when the attacker reaches 3507.
        return _bop25_set(_bop25_set(body, 'type', 'SelfState'), 'value', '5050')
    if old >= 100 and (key in BOP_BLEACH_KEYS or key in BOP_DRAGON_KEYS):
        # Optional alternate endings, crossover reactions and incomplete
        # cancels. Leave the native recovery controller reachable.
        return bop_optional_target(body, old)
    if key == 'rock_lee_lucas' and (n, old) in ((322, 311), (8600, 8601)):
        # The opponent may still be using Lee's states on landing.
        target = '5110' if n == 8600 else 'ifelse(Pos Y < 0,50,0)'
        return _bop25_set(_bop25_set(body, 'type', 'SelfState'), 'value', target)
    if key == 'sasuke' and (n, old) == (170, 2170):
        # Time-over already plays 170. No alternate loss pose exists.
        return _bop25_set(body, 'type', 'Null')
    return body


def bop_repair_destroy(body):
    return re.sub(r'(?im)^[ \t]*value[ \t]*=[^\r\n]*', '', _bop25_set(body, 'type', 'DestroySelf'))


def bop_repair_helper(key, old, body):
    if key == 'sasuke_akatsuki_kimisei' and old == 8050:
        return {'"thrown"': 8250, '"polvo en p2"': 465}.get(_bop25_field(body, 'name').casefold())
    return BOP_HELPER_LINKS.get((key, old))


def bop_repair_target(key, n, controller, old, body):
    if controller == 'helper':
        return bop_repair_helper(key, old, body)
    if controller == 'hitoverride':
        return BOP_REPAIR_HIT_ROUTES.get(key, {}).get((n, old))
    if controller == 'hitdef':
        return {('rock_lee', 3106, 105054): 105053,
                ('toshiro', 13721, 723): 13723,  # second freeze
                ('yamamoto', 1020, 1040): 2600}.get((key, n, old))
    if controller == 'selfstate' and (key, old) == ('hiruzen_edo', 5950):
        return 5150
    if controller == 'changestate':
        return BOP_REPAIR_ROUTES.get(key, {}).get((n, old))
    return None


def bop_repair_effect(key, n, body):
    effect = _bop25_field(body, 'id')
    if n == -3 and key in BOP_SUSANOO and effect == '3400001':
        return _bop25_set(body, 'ontop', '0')
    if (key, n, effect) == ('nnoitra', 3506, '7045') and _bop25_field(body, 'removetime') == '-1':
        return _bop25_set(body, 'removeonchangestate', '1')
    return body


def bop_dragon_controller(key, n, controller, body, states):
    if controller == 'changeanim':
        return bop_dragon_animation(key, n, body, 'value')
    if controller == 'targetstate':
        value = _bop25_field(body, 'value')
        if value.isdigit() and int(value) not in states:
            return bop_optional_target(body, int(value))
    if (key, n, controller) == ('beerus', 37470, 'hitdef'):
        # Preserve the hit, knockback and damage if the custom victim state
        # is unavailable. -1 leaves the normal engine hit reaction in place.
        if _bop25_field(body, 'p2stateno') == '1005' and 1005 not in states:
            return _bop25_set(body, 'p2stateno', 'IfElse(SelfStateNoExist(1005),1005,-1)')
    if (key, n, controller) == ('master_roshi_definitive', 1310, 'selfstate'):
        if _bop25_field(body, 'value') == '5090':
            return _bop25_set(body, 'value', 'IfElse(SelfStateNoExist(5090),5090,5050)')
    return body


def bop_dragon_animation(key, n, body, field):
    anim = _bop25_field(body, field)
    if key == 'vegeta' and n == 12200 and anim == '12201':
        return _bop25_set(body, field, bop_variant_action(key, anim, 12200))
    # Gotenks only supplies the Super Saiyan variants of the spirit bomb.
    # Preserve their offsets. His base casting action also has a release at 3.
    if key == 'gotenks_mikel' and n == 1700 and anim.replace(' ', '').lower() == '1700+var(14)':
        return _bop25_set(body, field, bop_variant_action(key, anim, 1400))
    return body


def bop_toshiro_adult_gate(body):
    # !Var(2) produces 0 or 1, so comparing it to 2 can never succeed.
    # Use the human command's Bankai prerequisite and 2,000 power price.
    fixed = re.sub(r'(?im)^([ \t]*triggerall\s*=\s*)!var\(2\)=2[ \t]*(?=\r?$)',
                   r'\g<1>Var(2) = 1', body)
    if fixed != body:
        fixed = re.sub(r'(?im)^([ \t]*triggerall\s*=\s*)power\s*>=\s*1500[ \t]*(?=\r?$)',
                       r'\g<1>Power >= 2000', fixed)
    return fixed


def bop_repair_controller(key, n, body, states):
    controller = _bop25_field(body, 'type').lower()
    if controller == 'explod':
        return bop_repair_effect(key, n, body)
    if key == 'toshiro' and n == -2 and controller == 'changestate' and _bop25_field(body, 'value') == '190000':
        return bop_toshiro_adult_gate(body)
    if key in BOP_DRAGON_KEYS:
        body = bop_dragon_controller(key, n, controller, body, states)
    field = {'changestate': 'value', 'selfstate': 'value', 'hitoverride': 'stateno',
             'helper': 'stateno', 'hitdef': 'p2stateno'}.get(controller)
    if not field:
        return body
    value = _bop25_field(body, field)
    if not value.isdigit() or int(value) in states:
        return body
    old = int(value)
    target = bop_repair_target(key, n, controller, old, body)
    if target in states:
        return _bop25_set(body, field, str(target))
    if controller == 'changestate':
        return bop_repair_exit(key, n, old, body)
    # Optional controller from another version of the fighter. Check the
    # compiled table (including shared states) before allocating a helper or
    # replacing a real hit reaction. A later pack can supply the missing state.
    if controller in ('helper', 'hitoverride') and old >= 100:
        return bop_optional_target(body, old)
    return body


# These scripts reuse a state number for unrelated attacks. Move only the
# identified helper definition and its callers. IDs stay native for NumHelper.
# The key is (file, old number, animation, state type).
BOP_REPAIR_SPLITS = {
    'gotenks_mikel': {('ss1.cns', 1550, '551', 'a'): (751550, {1115})},
    'vegeta': {('specials.cns', 1350, 'ifelse(root,var(2) = 0,550,2550)', 'a'): (751350, {1300})},
    'vegeta_omni_god': {('vegeta.cns', 581, '5800', 's'): (750581, {1000})},
    'aizen_akashi': {('aizen.cns', 460, '9999', 's'): (750460, {-3})},
    'ginjo': {('specials.cns', 582, '7100', 's'): (750582, {1904})},
    'zangetsu_kuro_v2': {('merged.cns', 27350, '50360', 's'): (777350, {51225})},
    'kakashi': {
        ('specials.cns', 1280, '7056', 's'): (751280, {1259}),
        ('supers.cns', 1213, '9999', 'a'): (751213, {1803, 1850}),
    },
    'sasuke_the_last_vegetto': {
        ('especiales.cns', 1980, '197', 's'): (751980, {1901, 1902, 3100}),
        ('susanoolv3.cns', 2350, '2350', 's'): (752350, {2300}),
        ('supers.cns', 3060, '3060', 'a'): (753060, {1980}),
    },
}


def bop_split_helpers(key, files, states, duplicates):
    if key not in BOP_REPAIR_SPLITS:
        return {}
    calls = {}
    for path in files:
        original = text = path.read_bytes().decode('latin1')
        blocks = _bop25_blocks(text)
        for start, _, n, kind, header, body in reversed(blocks):
            if kind != 'statedef' or n not in duplicates:
                continue
            signature = (path.name.lower(), n, _bop25_field(body, 'anim'), _bop25_field(body, 'type').lower())
            match = BOP_REPAIR_SPLITS[key].get(signature)
            if not match or match[0] in states:
                continue
            new, sources = match
            text = text[:start] + header.replace(str(n), str(new), 1) + text[start + len(header):]
            states.add(new)
            calls.update({(source, str(n)): str(new) for source in sources})
        if original != text:
            path.write_bytes(text.encode('latin1'))
    return calls


def bop_repair_destinations(files):
    states = set()
    duplicates = set()
    helpers = set()
    for path in files:
        for _, _, n, kind, _, body in _bop25_blocks(path.read_bytes().decode('latin1')):
            if kind == 'statedef':
                if n in states:
                    duplicates.add(n)
                states.add(n)
            elif _bop25_field(body, 'type').lower() == 'helper':
                value = _bop25_field(body, 'stateno')
                if value.isdigit():
                    helpers.add(int(value))
    return states, helpers, duplicates


# Majin Buu has three bound inputs with no corresponding CNS states. His
# unused 1700/1750 actions also point entirely at absent sprite numbers.
# Use his existing attack actions and their authored collision boxes.
BOP_BUU_SPECIALS = {
    1600: (1000, 500, {1650, 1660}, """
[State 1600, Voice ring]
type = Explod
trigger1 = Time = 20
anim = 1650
pos = 15,-32
removetime = -2
removeongethit = 1

[State 1600, Sonic wave]
type = Projectile
trigger1 = Time = 20
projid = 1670
projanim = 1660
projremovetime = 10
projhits = 1
offset = 15,-32
velocity = 6,0
attr = S, SP
hitflag = MAF
guardflag = MA
damage = 48,4
pausetime = 0,7
ground.type = High
ground.slidetime = 10
ground.hittime = 15
ground.velocity = -5,-3
air.velocity = -5,-3
"""),
    1700: (605, 500, set(), """
[State 1700, Approach]
type = VelSet
trigger1 = Time < 5
x = Min(7,Max(0,P2BodyDist X))

[State 1700, Stop]
type = VelSet
trigger1 = Time = 5
x = 0

[State 1700, Evil kick]
type = HitDef
trigger1 = AnimElem = 3
attr = S, SA
hitflag = MAF
guardflag = MA
damage = 45,3
pausetime = 6,8
ground.type = High
ground.slidetime = 8
ground.hittime = 12
ground.velocity = -4,-5
air.velocity = -4,-5
"""),
    1800: (1800, 1500, {1850}, """
[State 1800, Falling grenades]
type = Projectile
trigger1 = Time = 30 || Time = 36 || Time = 42
projid = 1850
projanim = 1850
projremovetime = 28
projhits = 1
offset = P2Dist X + (Time - 36) * 4,-150
velocity = 0,8
attr = S, SP
hitflag = MAF
guardflag = MA
damage = 32,3
pausetime = 0,4
ground.type = High
ground.slidetime = 6
ground.hittime = 10
ground.velocity = -2,0
air.velocity = -2,1
"""),
}


def bop_buu_specials(states, actions):
    for n, (anim, cost, fx, attack) in BOP_BUU_SPECIALS.items():
        if n in states or anim not in actions or not fx <= actions:
            continue
        yield n, f"""
[Statedef {n}]
type = S
movetype = A
physics = S
anim = {anim}
poweradd = -{cost}
ctrl = 0
velset = 0,0
{attack}
[State {n}, Recover]
type = ChangeState
trigger1 = AnimTime = 0 || Time >= 90
value = 0
ctrl = 1
"""


def bop_repair_scripts(key, files, air):
    states, helpers, duplicates = bop_repair_destinations(files)
    calls = bop_split_helpers(key, files, states, duplicates)
    actions = set(map(int, re.findall(r'(?im)^\s*\[begin\s+action\s+(\d+)\s*\]', air)))

    effects = (BOP_REPAIR_FX.get(key, set()) & actions & helpers) - states
    installed = states | effects
    additions = []
    if key == 'majin_buu':
        for number, special in bop_buu_specials(states, actions):
            installed.add(number)
            additions.append(special)
    # The three petal layers watch their parent enter 716. Give them two
    # ticks to close without interrupting swords already in flight.
    close_petals = key == 'byakuya' and 715 in helpers and 716 not in states
    if close_petals:
        installed.add(716)

    def adjust(n, kind, _header, body):
        if kind == 'statedef':
            return bop_repair_definition(key, n, body, actions)
        if calls and _bop25_field(body, 'type').lower() == 'helper':
            target = calls.get((n, _bop25_field(body, 'stateno')))
            if target:
                return _bop25_set(body, 'stateno', target)
        return bop_repair_controller(key, n, body, installed)

    for path in files:
        _bop25_modify(path, adjust)
    # A few ports provide the effect animation but omit its helper script.
    # Never give these graphics a new hitbox, damage or command.
    for n in sorted(effects):
        additions.append(f"""
[Statedef {n}]
type = A
movetype = I
physics = N
anim = {n}
ctrl = 0
[State {n}, finish effect]
type = DestroySelf
trigger1 = AnimTime = 0 || Time >= 90
""")
    if close_petals:
        additions.append('''
[Statedef 716]
type = S
movetype = I
physics = N
anim = -2
ctrl = 0
[State 716, end petals]
type = DestroySelf
trigger1 = Time >= 2
removeexplods = 1
''')
    if key == 'kabuto_cloak_g6' and 80 not in states and {40, 50} <= states and 40 in actions:
        additions.append("""
[Statedef 80]
type = S
physics = S
anim = 40
ctrl = 0
[State 80, Super Jump]
type = VelSet
trigger1 = AnimTime = 0
x = Cond(Command = "holdfwd", Const(velocity.jump.fwd.x), Cond(Command = "holdback", Const(velocity.jump.back.x), 0))
y = Const(velocity.jump.y) * 1.25
[State 80, Air]
type = ChangeState
trigger1 = AnimTime = 0
value = 50
ctrl = 1
""")
    if additions:
        with files[0].open('ab') as out:
            out.write(('\n' + '\n'.join(additions)).encode('ascii'))


def bop_vegito_actions(path, air):
    # The SSJ pack labels its second kick spark and A+B combo as copies
    # of the earlier swing and C attack. Retain both original sequences.
    for label, old, new in (('Kick - FX', 12647, 12667), ('A + B (Aire) - Combo', 12650, 12670)):
        header = rf'(?im)^\[begin action {old}\]'
        if len(re.findall(header, air)) != 2 or re.search(rf'(?im)^\[begin action {new}\]', air):
            continue
        pattern = rf'(?im)^(; {re.escape(label)}[ \t]*\r?\n)\[begin action {old}\]'
        air = re.sub(pattern, rf'\g<1>[Begin Action {new}]', air, count=1)
    if path.read_bytes() != air.encode('latin1'):
        path.write_bytes(air.encode('latin1'))
    return air


def apply_bop28(upstream):
    report={}
    for directory in bop30_playable_dirs(upstream):
        key=directory.name
        refs=bop27_def(directory)
        if not refs:continue
        issues=[];files=bop28_scripts(directory,refs,issues)
        if issues:
            # Do not generate new state entries using an incomplete local script graph.
            # Keep the native fighter and report the specific references for inspection.
            report[key]=bop30_profile(key,{**{kind:[] for kind in BOP30_KINDS},'reserve':0,'chargeExit':0,'commandFallback':[],'skipped':[['all',None,'incomplete local script set: '+issue] for issue in issues],'catalog':[]})
            print('WARNING: V3.0 additional AI routes skipped for '+key+'; native scripts retained',flush=True)
            continue
        if key == 'luffy' and refs['cmd'].casefold() == 'luffy egg head.cmd':
            install_tankman(directory, refs, files)
        if key in BOP_RECOVERY_KEYS and refs.get('anim'):
            anim_path = bop27_path(directory, refs['anim'])
            air = anim_path.read_bytes().decode('latin1')
            if key == 'vegito':
                air = bop_vegito_actions(anim_path, air)
            bop_repair_scripts(key, files, air)
        known={k:list(v) for k,v in BOP28_PROFILES.get(key,{}).items()}
        for n,kind in BOP41_OVERRIDES.get(key,{}).items():
            for seq in known.values():
                if n in seq:seq.remove(n)
            if kind in BOP30_KINDS:known.setdefault(kind,[]).append(n)
        mega_routes=bop_mega_sakura_routes(key,files) if key in BOP50_KEYS else []
        if key in BOP_STARDUST:mega_routes.extend(bop_stardust_routes(files))
        catalog=bop30_discover(directory,files,known,mega_routes)
        if key in BOP50_KEYS:
            catalog=bop50_discover(files,catalog,mega_routes)
            bop_mega_catalog(key,catalog)
            if key in BOP_WAVE_KEYS:bop_wave_catalog(key,catalog)
            bopdb_forms(key,files,catalog)
            bopbleach_hints(key,files,catalog)
        if key in BOP_BEN_FORMS:
            for n in BOP_BEN_FORMS[key]:
                if n not in catalog:raise ValueError(key+': missing reviewed transformation '+str(n))
                cost=BOP_BEN_COSTS[key][n]
                catalog[n].update(kind='form',candidate=True,source='profile',costEvidence=cost)
                catalog[n].setdefault('universalEvidence',{}).update(literalCost=cost,threshold=cost)
            if key=='ben_master_control':
                if 6010 not in catalog:raise ValueError('Ben: missing native charge')
                catalog[6010].update(kind='charge',candidate=True,source='profile',costEvidence=0)
                catalog[6010].setdefault('universalEvidence',{}).update(literalCost=0,threshold=0,positiveMeter=True)

        names=bop41_audit_catalog(key,catalog,files)
        if key in BOP_BLEACH_CHARGE:
            bopbleach_catalog(key,catalog,known)
        bop_hokage_genos_catalog(key,catalog,known)
        bop_crossover_catalog(key,catalog,known)
        bop_legends_hints(key,files,catalog,known)
        profile={kind:list(known.get(kind,[])) for kind in BOP30_KINDS}
        for n,item in catalog.items():
            if item['candidate'] and n not in profile[item['kind']] and len(profile[item['kind']])<96:profile[item['kind']].append(n)
        states=set(); candidates={}; insertion=None
        for path in files:
            raw=path.read_bytes().decode('latin1')
            for _,_,n,k,h,b in _bop25_blocks(raw):
                if k=='statedef':
                    states.add(n)
                    if n==-2 and insertion is None:insertion=path
                    continue
                if n not in (-1,-2,-3) or _bop25_field(b,'type').lower() not in ('changestate','selfstate'):continue
                v=_bop25_field(b,'value');
                if not v.isdigit():continue
                tr=bop28_triggers(b);txt=' '.join(x for _,x in tr)
                if not re.search(r'\bailevel\b|\bcommand\b',txt,re.I):continue
                candidates.setdefault(int(v),[]).append((path,h,b))
        for n,path,h,b in mega_routes:
            candidates.setdefault(n,[]).append((path,h,b))
        r=bop30_profile(key,{**{kind:[] for kind in BOP30_KINDS},'reserve':0,'chargeExit':0,'commandFallback':[],'skipped':[],'catalog':list(catalog.values())}); new=[]
        if key in BOP43_ROUTES:r['expansionTuned']=True
        if key in BOP50_KEYS:
            r['universal']=True;r['expansionTuned']=True
            r['freeMeterRoutes']=[n for n,a in catalog.items() if a.get('universalEvidence',{}).get('literalCost')==0 and a.get('universalEvidence',{}).get('threshold')==0]
            counts={k:sum(a['kind']==k and a['candidate'] for a in catalog.values()) for k in BOP30_KINDS}
            dominant=max(counts,key=counts.get);r['personality']='Adaptive '+{'form':'form specialist','super':'power specialist','charge':'energy specialist','counter':'counter specialist','mobility':'mobility specialist','special':'technique specialist'}[dominant]
            r['weights']={k: min(26,8+counts[k]*2) for k in BOP30_KINDS}
            if key in BOP_DB_FORMS or key in BOP_BLEACH_FORMS:r['weights']['form']=32
            if key in BOP_BLEACH_CHARGE:
                r['bleachTuned']=True
                r['weights'].update(form=40 if key in BOP_BLEACH_FORMS else 8,super=34,charge=18,special=16,counter=14)
            if key=='majin_buu':r['weights'].update(super=32,charge=28,special=12)
            if key in BOP_WAVE_KEYS:
                r['waveBalance']=True
                r['weights'].update(charge=32,form=40,special=18,super=26)
            if key in BOP_STREET_KEYS:r['weights'].update(charge=34,super=27,special=14)
            if key in BOP_CROSSOVER_DAMAGE:r['weights'].update(charge=38,form=40,super=28,special=12)
            if key in BOP_LEGENDS_CHARGE:r['weights'].update(charge=36,form=42 if key in BOP_LEGENDS_FORMS else 0,super=30,special=14)
            if key in BOP_BEN_KEYS:r['weights'].update(charge=30,form=44,super=24,special=13)
        if key=='byakuya':r['bleachPressureRoutes']=[800,810,820]
        if key in BOP43_G6:r['freeMeterRoutes']=[400,401,450,451,452,480,490,620]
        if key=='katakuri':r['freeMeterRoutes']=[250,270,450,630,640,650]
        if key=='enel':r['freeMeterRoutes']=[1000,1010,1050,1060,1100,1110,1200,1210]
        if key=='kuma':r['freeMeterRoutes']=[1000,1100,1200,1300,1500,1600,1650,1700]
        if key=='shanks':r['freeMeterRoutes']=[220,2000,2050,2100,2200,2300,2400,2500,2700,1500,1700,1800]
        if key=='pain':r['freeMeterRoutes']=[640] # audited StateDef 640 grants +100 Power
        if insertion is None:
            r['skipped'].append(['all',None,'no loaded -2 insertion point']);report[key]=r;continue
        for kind in ('form','super','counter','mobility','special','charge'):
            for num in profile[kind]:
                if num not in states:r['skipped'].append([kind,num,'missing state']);continue
                clone=None;used_command=False
                if key in BOP50_KEYS:
                    variants=[c for path,h,body in candidates.get(num,[]) if not re.search(r'(?i)debug|cheat|testmode',h) and (c:=bop50_clone(key,kind,num,body,catalog.get(num,{})))]
                    clone=bop41_merge_routes(variants)
                    if key in BOP_CROSSOVER_DAMAGE and kind in ('charge','form'):
                        clone=bop61_preparation(key,kind,num,clone)
                    if clone:r.setdefault('auditedRoutes',[]).append(num)
                elif key in BOP41_ADAPTED:
                    variants=[];native_variants=[];manual_variants=[]
                    for path,h,body in candidates.get(num,[]):
                        if re.search(r'\b(?:debug|cheat|testmode)\b',h,re.I):continue
                        predicate_text=' '.join(x for _,x in bop28_triggers(body)) if key in BOP43_ROUTES else body
                        command=bool(re.search(r'\bcommand\b',predicate_text,re.I));ai=bool(AI_LEVEL_TOKEN.search(predicate_text))
                        if not (command or ai):continue
                        if key=='sanji' and num!=900:continue
                        # Prefer native spatial conditions for attacks; preserve
                        # human form alternatives, and merge valid command-only
                        # variants when they do not conflict with native execution.
                        c=bop41_reviewed_clone(key,kind,num,body,command)
                        if c:
                            variants.append(c);used_command|=command
                            (manual_variants if command else native_variants).append(c)
                    if key in BOP42_REVIEW and native_variants and kind!='charge' and not (key=='minato' and num in (3000,3100,30000)):
                        variants=native_variants;used_command=False
                    if key in BOP43_ROUTES and native_variants and not ((key=='kuma' and num==1650) or (key=='katakuri' and num in (1200,1280,3000,1600)) or (key=='shanks' and num in (3300,3305))):variants=native_variants;used_command=False
                    clone=bop41_merge_routes(variants)
                    if clone:r.setdefault('auditedRoutes',[]).append(num)
                for path,h,body in candidates.get(num,[]):
                    if clone or key in BOP43_ROUTES or key in BOP50_KEYS:break
                    if re.search(r'\b(?:debug|cheat|testmode)\b',h,re.I):continue
                    if key=='sanji' and num==3000 and 'hell memories' not in h.lower():continue
                    if not AI_LEVEL_TOKEN.search(body):continue
                    clone=bop28_clone(key,kind,num,body)
                    if clone:break
                if not clone and key not in BOP43_ROUTES and key not in BOP50_KEYS:
                    for path,h,body in candidates.get(num,[]):
                        if re.search(r'\b(?:debug|cheat|testmode)\b',h,re.I):continue
                        if not re.search(r'\bcommand\b',body,re.I):continue
                        if (key,num) in BOP28_MANUAL and path.suffix.lower()!='.cmd':continue
                        if key=='sanji' and num==3000 and 'hell memories' not in h.lower():continue
                        # Command-only charge fallback stays limited to previously reviewed entries.
                        if kind=='charge' and (key,num) not in BOP28_MANUAL:continue
                        clone=bop28_clone(key,kind,num,body,True,strict_manual=num not in known.get(kind,[]) or kind in ('counter','mobility','special'))
                        if clone:used_command=True;break
                if clone:
                    # Recover legitimate human-command cancel groups even when a native neutral clone exists.
                    for path,h,body in candidates.get(num,[]):
                        if num in r.get('auditedRoutes',[]) or key in BOP50_KEYS:break
                        if re.search(r'\b(?:debug|cheat|testmode)\b',h,re.I) or not re.search(r'\bcommand\b',body,re.I):continue
                        if key=='sanji' and num==3000 and 'hell memories' not in h.lower():continue
                        alt=bop28_clone(key,kind,num,body,True,strict_manual=True)
                        if alt:clone=bop40_merge_combo(clone,alt)
                    clone=bop30_tune_clone(clone,kind,num)
                    family=bop41_family_gate(r,num)
                    if family:clone=_bop25_gate(clone,family)
                    new.append(clone);r[kind].append(num)
                    if used_command:r['commandFallback'].append([kind,num])
                elif key in BOP43_G6 and num==410 and kind=='counter':
                    r['counter'].append(num);r.setdefault('nativeOnly',[]).append(num)
                else:r['skipped'].append([kind,num,'no safe neutral entry'])
        new.extend(bop8_forms(key, states, candidates, r))
        bop_add_charge(directory, files, r, new)
        if key in ('mihawk','rayleigh'):new.extend(bop42_academy(key,files,r))
        # Repair actual charge-state bugs: Guy and Sanji's charge ended whenever an opponent
        # stood upright. Sanji's base charge also immediately jumped to his armoured charge.
        for p in files:
            def adjust(n,k,h,b):
                if k!='state':return b
                t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value');tr=bop28_triggers(b)
                if key in ('guy','sanji') and n in (500,2500) and t=='changestate':
                    if key=='sanji' and n==500 and v=='2500' and any(x.lower()=='ailevel' for _,x in tr):
                        r['chargeExit']+=1;return _bop25_set(b,'type','Null')
                    if v=='0' and any(x.lower()=='ailevel' for _,x in tr):
                        # Retain round end, full meter, and genuine nearby attack threats.
                        b=re.sub(r'(?im)^([ \t]*trigger2[ \t]*=)[^;\r\n]+',r'\1 P2MoveType = A && (InGuardDist || P2BodyDist X < 70)',b)
                        b=re.sub(r'(?im)^([ \t]*trigger5[ \t]*=)[^;\r\n]+',r'\1 P2BodyDist X < 55 || (enemynear, NumProj) > 0 || Time >= 240',b)
                        r['chargeExit']+=1
                if key=='whitebeard' and n in (-1,-2,-3) and t in ('changestate','selfstate') and v=='500' and AI_LEVEL_TOKEN.search(b):
                    b=re.sub(r'(?im)(^\s*triggerall\s*=\s*)power\s*<\s*7000(?=\s*(?:;|$))',r'\g<1>Power < PowerMax',b)
                # Minato's original C dispatcher branches to the aerial Rasengan even without its human command's 500-power threshold.
                # Guard that branch only; the native ground C remains available, and native compatibility stays unchanged.
                if key=='minato' and n in (-1,-2,-3) and t in ('changestate','selfstate') and re.fullmatch(r'(?i)cond\(\s*pos\s*y\s*!=\s*0\s*,\s*620\s*,\s*401\s*\)',v):
                    b=_bop25_gate(b,'!AILevel || Pos Y = 0 || (Power >= 500 && (Map(bop33_safe) > 0 || (Map(bop30_cd_620) <= 0 && (Map(bop33_save) <= 0 || Life < LifeMax * 0.22))))')
                    r.setdefault('auditRepairs',[]).append('Minato air Rasengan dispatcher preserves 500 Power and individual cooldown; ground C unaffected')
                if key in ('minato','pain') and n==500 and t=='changestate' and v=='501':
                    # Preserve native threat/full/round-end exits. Only a voluntary random charge exit is held during active preparation.
                    b=re.sub(r'(?im)^([ \t]*trigger\d+\s*=\s*)([^;\r\n]*time\s*=\s*100\s*\+\s*random\s*%[^;\r\n]*)',lambda m:m[1]+'('+m[2]+') && (!AILevel || Map(bop33_safe) > 0 || Map(bop33_save) <= 0)',b)
                if key=='sanji' and n in (500,2500) and t=='nothitby':
                    b=_bop25_gate(b,'AILevel = 0');r['chargeExit']+=1
                # V4.2.0: native entry restrictions are applied once in
                # bop40_native_guards. The old periodic energy reservation and
                # duplicate global cooldown gates compete with the current planner
                # and do not respect compatibility mode. Do not add them again.
                return b
            _bop25_modify(p,adjust)
        # Insert after the statedef, before offensive AI; no threat -> only then charge/transform.
        raw=insertion.read_bytes().decode('latin1');m=re.search(r'(?im)^[ \t]*\[statedef\s+-2[ \t]*\][^\r\n]*\r?\n',raw)
        if not m:raise ValueError('Missing -2 for '+key)
        if 'BOP28 ' in raw:raise ValueError('BOP28 already applied '+key)
        # Character-specific charge bugs were repaired above; academy system can also exit
        # its charge when threatened or full, without skipping its native exit animation.
        if key in ('mihawk','rayleigh') and 99605 in r['charge'] and 99606 in states:
            new.insert(0,'\n[State -2, BOP28 charge exit]\ntype = ChangeState\ntriggerall = !IsHelper && AILevel > 0 && StateNo = 99605 && Time >= 20\ntrigger1 = Power >= PowerMax\ntrigger2 = P2BodyDist X < 55 || InGuardDist || (enemynear, NumProj) > 0\ntrigger3 = Time >= 240\nvalue = 99606\n\n');r['chargeExit']+=1
        insertion.write_bytes((raw[:m.end()]+''.join(new)+raw[m.end():]).encode('latin1'))
        bop41_character_repairs(key,files,insertion,r)
        # Egghead has its own command corrections. Extract CPU routes before
        # adding input variants, so aliases never become extra AI choices.
        if bop_uses_short_rolls(key):
            r['shortRolls']=bop_short_rolls(bop27_path(directory,refs['cmd']))
        if key in BOP_STREET_KEYS or key=='kratos' or r.get('fallbackCharge'):bopstreet_protect_charge(files)
        report[key]=r
    print('V3.0 ability availability summary:',json.dumps({k:{'personality':v['personality'],'additionalRoutes':{kind:len(v[kind]) for kind in BOP30_KINDS},'catalogStates':len(v['catalog']),'skipped':v['skipped']} for k,v in report.items()}),flush=True)
    return report

def patch_bop28_max_cpu(script):
    source=script.read_text()
    anchor='sys.aiLevel[pn-1] = Clamp(float32(numArg(l, 2)), 0, 8)'
    replacement='''// Battle of Power: all CPU-controlled slots use the unified maximum profile.
        // Zero still means human control, including a passive training dummy.
        if numArg(l, 2) > 0 {
            sys.aiLevel[pn-1] = 8
        } else {
            sys.aiLevel[pn-1] = 0
        }'''
    script.write_text(once(source,anchor,replacement,'V2.8 maximum CPU level'))


BOP29_GO='package main\n\n// Match telemetry, camera cues and CPU decisions. Both fighters sample\n// the same collision result before the movement step can spend meter.\ntype bop29Memory struct {\n id int32\n state int32\n life int32\n pressure, ranged, aerial, guarded, charging float32\n maxCombo int32\n}\nvar bop29Memo [MaxPlayerNo]bop29Memory\nvar bop29LastTick int32 = -1\nvar bop29LastRound int32 = -1\nvar bop29WideUntil int32\nvar bop29LastClash int32 = -1000\nvar bop29LastKO bool\nvar bop32DualActive bool\nvar bop29WideMix float32\n\nfunc bop29Reset() {\n bop29Memo = [MaxPlayerNo]bop29Memory{}\n bop29LastTick = -1; bop29LastRound = -1; bop29WideUntil = 0\n bop29LastClash = -1000; bop29LastKO = false; bop32DualActive=false; bop29WideMix = 0\n}\nfunc bop29Kind(c *Char) string {\n if c == nil || c.ss.sb.playerNo != c.playerNo { return "" }\n return bop29Profile(c.gi().def, c.ss.no)\n}\nfunc bop29Decay(old float32, yes bool) float32 {\n v:=old*.88; if yes {v+=.12}; return v\n}\nfunc bop29Tick(s *System) {\n if s.matchTime < bop29LastTick {bop29Reset()}\n if s.round != bop29LastRound {bop29Memo=[MaxPlayerNo]bop29Memory{}; bop29LastRound=s.round; bop29LastKO=false; bop32DualActive=false; bop29WideUntil=0}\n if s.matchTime==bop29LastTick {return}; bop29LastTick=s.matchTime\n if s.roundState()!=2 {\n  if s.getSlowtime()>0 && !bop29LastKO {bop29LastKO=true;bop29WideUntil=s.matchTime+70;bop29Event("ko", "", 0,0)}\n  return\n }\n for pn, group := range s.chars {\n  if len(group)==0 || group[0]==nil {continue}; c:=group[0]\n  if c.teamside<0 || !c.activelyFighting() || !c.alive() {continue}\n  m:=&bop29Memo[pn]; if m.id!=c.id { *m=bop29Memory{id:c.id,state:-999,life:c.life} }\n  if c.ss.no!=m.state {\n   kind:=bop29Kind(c)\n   if kind!="" {bop29Event(kind,c.gi().displayname,c.teamside+1,0); if kind=="form" || kind=="super" {bop29WideUntil=s.matchTime+90}}\n   m.state=c.ss.no\n  }\n  if n:=c.comboCount();n>m.maxCombo {m.maxCombo=n}\n  if s.matchTime%6==0 && c.getAILevel()>0 {\n   e:=c.p2(); if e!=nil && e.alive() {\n    dx:=Abs(c.pos[0]*c.localscl-e.pos[0]*e.localscl)\n    m.pressure=bop29Decay(m.pressure,e.ss.moveType==MT_A && dx<110)\n    m.ranged=bop29Decay(m.ranged,e.ss.moveType==MT_A && dx>=110)\n    m.aerial=bop29Decay(m.aerial,e.ss.stateType==ST_A)\n    m.guarded=bop29Decay(m.guarded,e.inGuardState())\n    m.charging=bop29Decay(m.charging,bop29Kind(e)=="charge")\n    if c.mapArray==nil {c.mapArray=make(map[string]float32)}\n    c.mapArray["bop29_pressure"]=m.pressure; c.mapArray["bop29_ranged"]=m.ranged\n    c.mapArray["bop29_aerial"]=m.aerial; c.mapArray["bop29_guard"]=m.guarded\n    c.mapArray["bop29_charge"]=m.charging\n   }\n  }\n  if s.matchTime%60==0 {bop29Event("combo", "",c.teamside+1,m.maxCombo)}\n  m.life=c.life\n }\n // Distinguish simultaneous observed ultimate states from actual projectile contact.\n sides:=[2]bool{}\n for _,group:=range s.chars {if len(group)>0 && group[0]!=nil {c:=group[0];if c.teamside>=0 && c.teamside<2 && c.alive() && c.activelyFighting() && bop29Kind(c)=="super" {sides[c.teamside]=true}}}\n dual:=sides[0] && sides[1]\n if dual && !bop32DualActive {bop29Event("dualSuper","",0,0);bop29WideUntil=Max(bop29WideUntil,s.matchTime+75)}\n bop32DualActive=dual\n bopResolveDuels(s)\n // Extend the wide shot during long native supers, without adding pauses.\n if s.supertime>0 {bop29WideUntil=Max(bop29WideUntil,s.matchTime+18)}\n}\nfunc bop29Clash() {\n if sys.roundState()!=2 || sys.matchTime-bop29LastClash<25 {return}\n bop29LastClash=sys.matchTime; bop29WideUntil=Max(bop29WideUntil,sys.matchTime+60)\n bop29Event("clash","",0,0)\n}\n// Render-only framing. Never alter simulation camera, collisions or move timing.\nvar bop296Frames int32\nvar bop31PrevSpan float32\nvar bop31PrevCenter float32\nvar bop31CameraValid bool\nfunc bop29Camera(s *System,x,y,scl,dx,dy,dscl float32)(float32,float32,float32) {\n if s.stage==nil || scl<=0 {return dx,dy,dscl}\n state:=s.roundState()\n // Record real rendered battle frames independently of match time (which can pause).\n bop296Frames++\n if bop296Frames%45==0 {bop29Event("heartbeat","",int(state),s.matchTime)}\n intro:=state==0 || state==1\n if s.postMatchFlg {intro=false}\n active:=intro || state==2 || s.getSlowtime()>0\n if !active {bop29WideMix=0;bop31CameraValid=false;return dx,dy,dscl}\n // Determine root positions and estimate oversized on-screen sprite dimensions.\n // Read only current metadata, never decode or upload textures in the director.\n var lo,hi,largest,airHeight float32\n supers:=0\n count:=0\n for _,group:=range s.chars {\n  if len(group)==0 || group[0]==nil {continue}\n  root:=group[0]\n  if root.teamside<0 || !root.activelyFighting() {continue}\n  px:=root.pos[0]*root.localscl\n  if count==0 {lo=px;hi=px} else {lo=Min(lo,px);hi=Max(hi,px)}\n  count++\n  airHeight=Max(airHeight,Abs(root.pos[1]*root.localscl))\n  if bop29Kind(root)=="super" {supers++}\n  for i,c:=range group {\n   if i>=48 {break}\n   if c==nil || c.anim==nil || c.anim.spr==nil {continue}\n   sp:=c.anim.spr\n   w:=float32(sp.Size[0])*Abs(c.size.xscale*c.localscl)\n   h:=float32(sp.Size[1])*Abs(c.size.yscale*c.localscl)\n   // Normalised occupancy; helper sprites count too (dragon/susanoo, etc.).\n   largest=Max(largest,Max(w/float32(s.gameWidth),h/float32(s.gameHeight)))\n  }\n }\n span:=hi-lo;center:=(lo+hi)*.5\n predicted:=span\n if bop31CameraValid && !intro {predicted+=Min(float32(s.gameWidth)*.40,Max(float32(0),(span-bop31PrevSpan)*8));predicted+=Min(float32(s.gameWidth)*.12,Abs(center-bop31PrevCenter)*3)}\n bop31PrevSpan=span;bop31PrevCenter=center;bop31CameraValid=count>=2\n aerial:=airHeight>float32(s.gameHeight)*.34\n oversized:=largest>.58\n if oversized {bop29WideUntil=Max(bop29WideUntil,s.matchTime+36)}\n wide:=intro || oversized || aerial || supers>=2 || predicted>float32(s.gameWidth)*.67 || s.supertime>0 || s.matchTime<=bop29WideUntil\n if !s.cam.ZoomEnable {\n  // Even a fixed-camera stage should not show only one intro participant.\n  if intro {return x,y,scl};return dx,dy,dscl\n }\n goal:=float32(0);if wide {goal=1}\n speed:=float32(.30);if !wide {speed=.035}\n if intro {bop29WideMix=1} else {bop29WideMix+=(goal-bop29WideMix)*speed}\n if bop29WideMix<.005 {return dx,dy,dscl}\n target:=Min(scl,float32(.70))\n if intro {target=Min(scl,float32(.84))}\n if oversized {target=Min(target,Max(float32(.30),float32(.68)/largest))}\n if aerial {target=Min(target,float32(s.gameHeight)/(airHeight+float32(s.gameHeight)*.8))}\n if supers>=2 {target=Min(target,float32(.56))}\n if count>=2 && predicted>0 {target=Min(target,float32(s.gameWidth)/(predicted+float32(s.gameWidth)*.42))}\n target=Max(s.cam.MinScale,target)\n // Never zoom in on an already wider shot. Suppress one-sided scripted intro zooms.\n if !intro {target=Min(target,dscl)}\n scale:=Max(s.cam.MinScale,dscl+(target-dscl)*bop29WideMix)\n cx:=x;if count>=2 {cx=(lo+hi)*.5}\n cy:=y\n return s.cam.XBound(scale,dx+(cx-dx)*bop29WideMix),dy+(cy-dy)*bop29WideMix,scale\n}\n'
BOP29_LUA = "    -- Native multi-fighter competition runner. Only engine results advance competitors.\n    local function battle(left,right,wins,seconds,homeRules)\n        main.f_default()\n        clearSelected(); resetGameParams()\n        local mode=homeRules and homeRules.mode or 'watch'\n        local training=mode=='training'\n        local watching=mode=='watch'\n        -- The original handler sets mode-specific Lua flags. Its returned selection\n        -- callback must not run: the fighters have already been chosen in the browser.\n        if homeRules and not watching and type(homeRules.initialize)=='function' then\n            local ok,err=pcall(homeRules.initialize)\n            if not ok then\n                print('BOP navigation: optional native menu initialization failed: '..tostring(err))\n                main.f_default(); clearSelected(); resetGameParams()\n            end\n        end\n        setGameMode(mode); setHomeTeam(1); setMatchNo(1)\n        main.cpuSide={watching,not training}; main.pauseMenu=not watching\n        main.motif.continuescreen=false; main.motif.victoryscreen=false; main.motif.winscreen=false\n        local palState={}\n        for side,team in ipairs({left,right}) do\n            local p=start.p[side]; local mode=#team>1 and 1 or 0\n            p.teamMode=mode; p.numChars=#team; p.turnsOffset=0; p.t_selected={}; p.t_selTemp={}\n            setTeamMode(side,mode,#team)\n            for member,ref in ipairs(team) do\n                local pn=start.f_getPlayerNo(side,member)\n                setCom(pn,main.cpuSide[side] and 8 or 0)\n                local data=start.f_getCharData(ref)\n                local used=palState[ref] or {}; palState[ref]=used; local pal=start.f_bopPalette(ref,used); used[pal]=true\n                selectChar(side,ref,pal)\n                p.t_selected[member]={ref=ref,pal=pal,pn=pn}\n            end\n        end\n        start.f_setRounds(seconds,{wins,wins})\n        if homeRules and homeRules.stage>0 then start.f_setStage(homeRules.stage,true) else start.f_setStage() end\n        if training then setRoundTime(-1); setMatchWins(1,0); setMatchWins(2,0) end\n        esc(false); if not homeRules then ui('fight') end\n        loadStart(start.f_buildLoadStartParams({continue=false,vsscreen=false,victoryscreen=false,winscreen=false}))\n        local nativeWinner=game(); refresh()\n        local interrupted=(nativeWinner==-1 or esc()); esc(false)\n        if shutdown() then return -2 end\n        if interrupted then return -1 end\n        return nativeWinner\n    end\n    local function runExtra(mode,players,wins,seconds,repeats)\n        local completed=0\n        local function contest(left,right,total)\n            local attempt=0\n            while true do\n                attempt=attempt+1\n                ui('extraMatch',table.concat({table.concat(left,','),table.concat(right,','),completed+1,total,attempt},'|'))\n                if not waitBetween(100) then return -1 end\n                local side=battle(left,right,wins,seconds)\n                if side==1 or side==2 then\n                    completed=completed+1\n                    ui('extraResult',table.concat({table.concat(left,','),table.concat(right,','),side,completed,total},'|'))\n                    if not waitBetween(100) then return -1 end\n                    return side\n                end\n                if side==-2 then return -1 end\n                if side==-1 or attempt>=3 then\n                    local reason=side==-1 and 'Match interrupted. Completed fixtures are preserved.' or 'Three draws. Completed fixtures are preserved.'\n                    if not recoverMatch('extraRecover',reason) then return -1 end\n                    attempt=0\n                else\n                    ui('extraDraw','Draw — replaying the same matchup.'); if not waitBetween(60) then return -1 end\n                end\n            end\n        end\n        if mode=='power' then\n            ui('extraBegin','power|0')\n            while #players>1 do\n                local left,right={},{}\n                if #players>=4 then\n                    left={table.remove(players,1),table.remove(players,1)}\n                    right={table.remove(players,1),table.remove(players,1)}\n                else left={table.remove(players,1)};right={table.remove(players,1)} end\n                local side=contest(left,right,0)\n                if side~=1 and side~=2 then finish('extraAbort','Arena ended without a decisive result.'); return end\n                for _,id in ipairs(side==1 and left or right) do players[#players+1]=id end\n                ui('extraSurvivors',table.concat(players,','))\n                if not waitBetween(90) then finish('extraAbort','Arena cancelled.');return end\n            end\n            finish('extraChampion',tostring(players[1])); return\n        end\n        local fixtures={}\n        for i=1,#players-1 do for j=i+1,#players do\n            local a,b=players[i],players[j]\n            if mode=='lab' or (universes[a]~='Unassigned' and universes[b]~='Unassigned' and universes[a]~=universes[b]) then\n                for k=1,repeats do\n                    fixtures[#fixtures+1]= k%2==1 and {a,b} or {b,a}\n                end\n            end\n        end end\n        if #fixtures==0 then finish('extraAbort','Select fighters from at least two assigned universes.');return end\n        ui('extraBegin',mode..'|'..#fixtures)\n        -- Real round-robin outcomes, with home/away order alternated in the lab.\n        for _,p in ipairs(fixtures) do\n            local side=contest({p[1]},{p[2]},#fixtures)\n            if side~=1 and side~=2 then finish('extraAbort','Session stopped before all fixtures completed. Completed results are retained.');return end\n        end\n        finish('extraComplete',mode)\n    end\n\n    if type(homeRules)=='table' and homeRules.team=='single' then\n        local seconds=homeRules.timer>0 and homeRules.timer or (tonumber(main.roundTime) or 99)\n        local wins=homeRules.wins>0 and homeRules.wins or (main.matchWins and main.matchWins.single and tonumber(main.matchWins.single[1]) or 2)\n        return battle(homeRules.teams[1],homeRules.teams[2],wins,seconds,homeRules)\n    end\n"
# V2.9: competition suite, camera director and adaptive CPU memory.
BOP29_UNIVERSES={**{k:'One Piece' for k in BOP27_ONEPIECE},**{k:'Naruto' for k in ('naruto','sasuke','madara','itachi','minato','guy','obito','kakashi','pain')}}

def bop29_universes(upstream):
    result=dict(BOP29_UNIVERSES)
    path=upstream/'roster-status.json'
    if path.exists():
        for row in json.loads(path.read_text()).get('expansion',[]):
            if isinstance(row.get('universe'),str) and row['universe'].strip():result[row['id']]=row['universe'].strip()
    return result

def apply_bop29(upstream):
    report={}
    for d in bop30_playable_dirs(upstream):
        refs=bop27_def(d)
        if not refs:continue
        counts={'guard':0,'charge':0,'super':0,'form':0,'spacing':0}
        issues=[];files=bop28_scripts(d,refs,issues)
        if issues:
            counts['skipped']=issues;report[d.name]=counts;continue
        for p in files:
            def change(n,k,h,b):
                if k!='state' or n!=-2:return b
                if 'tactical guard' in h.lower() and ('bop25' in h.lower() or 'bop26' in h.lower() or 'bop27' in h.lower()):
                    b=re.sub(r'(?im)(^[ \t]*trigger\d+[ \t]*=[ \t]*Random[ \t]*<[ \t]*)([^;\r\n]+)',lambda m:m[1]+'('+m[2].strip()+') + 180 * Map(bop29_pressure) + 90 * Map(bop29_aerial) + Map(bop30_defense_bias)',b,count=1);counts['guard']+=1
                if 'BOP25 tactical spacing' in h:
                    b=re.sub(r'(?im)(^[ \t]*trigger\d+[ \t]*=[ \t]*Random[ \t]*<[ \t]*)([^;\r\n]+)',lambda m:m[1]+'('+m[2].strip()+') + 160 * Map(bop29_pressure) + Map(bop30_mobility_bias)',b,count=1);counts['spacing']+=1
                for kind in ('charge','super','form'):
                    if 'BOP28 '+kind+' ' not in h or 'charge exit' in h:continue
                    if kind=='charge':b=_bop25_gate(b,'Map(bop29_charge) < 0.80 && Map(bop29_ranged) < 0.85')
                    elif kind=='super':
                        b=re.sub(r'(?im)(^[ \t]*triggerall[ \t]*=[ \t]*Random[ \t]*<[ \t]*)([^;\r\n]+)',lambda m:m[1]+'('+m[2].strip()+') + 35 * Map(bop29_charge) - 20 * Map(bop29_guard)',b,count=1)
                    else:pass # V2.9.8: safe native form openings already checked; no extra pressure veto.
                    counts[kind]+=1
                return b
            _bop25_modify(p,change)
        report[d.name]=counts
    print('V2.9 adaptive CPU:',json.dumps(report),flush=True);return report

BOP42_CAMERA='package main\n\n// V4.2 render-only subject framing. World-space draw metadata is already available;\n// no texture decoding, new allocations or simulation-camera mutation.\ntype bop42Bounds struct {left,right,top,bottom float32; valid bool}\nfunc (b *bop42Bounds) add(l,r,t,bot float32) {\n if !b.valid {*b=bop42Bounds{l,r,t,bot,true};return}\n b.left=Min(b.left,l);b.right=Max(b.right,r);b.top=Min(b.top,t);b.bottom=Max(b.bottom,bot)\n}\nfunc bop42FitAxis(want,low,high float32) float32 {\n if low>high {return (low+high)*.5};return Max(low,Min(high,want))\n}\nvar bop42FrameValid bool\nvar bop42PrevScale,bop42PrevX,bop42PrevY float32\nvar bop42PrevTick int32\nvar bop421WideHold int32\nfunc bop421Ease(old,want,dead,limit,rate float32) float32 {\n delta:=want-old; if Abs(delta)<=dead {return old};return old+Max(-limit,Min(limit,delta*rate))\n}\nfunc bop42Camera(s *System,dx,dy,dscl float32)(float32,float32,float32) {\n if s.stage==nil || dscl<=0 || s.postMatchFlg || (s.roundState()!=2 && s.getSlowtime()<=0) {bop42FrameValid=false;return dx,dy,dscl}\n w,h:=float32(s.gameWidth),float32(s.gameHeight);base:=s.cam.BaseScale()\n if w<=0 || h<=0 || base<=0 {return dx,dy,dscl}\n var roots bop42Bounds;count:=0;cinema:=s.zoom.active || s.supertime>0 || s.matchTime<=bop29WideUntil\n for _,g:=range s.chars {if len(g)==0 || g[0]==nil {continue};c:=g[0];if c.teamside<0 || !c.activelyFighting(){continue}\n  x,y:=c.pos[0]*c.localscl,c.pos[1]*c.localscl\n  // Respect ScreenBound movecamera = 1,0 during off-stage throws.\n  if !c.csf(CSF_movecamera_y) && Abs(y)>h*.85 {continue}\n  roots.add(x-w*.055,x+w*.055,y-h*.22,y+h*.045);count++\n  if bop29Kind(c)=="super" {cinema=true}\n }\n if count<2 || !roots.valid {bop42FrameValid=false;return dx,dy,dscl}\n if s.matchTime<bop42PrevTick || s.matchTime-bop42PrevTick>60 {bop42FrameValid=false}\n if !bop42FrameValid {bop421WideHold=0}\n all:=roots\n // Large non-screen sprites (including world-space explods and projectiles) can\n // extend far beyond a root\'s origin. Keep their AIR offsets and sprite axes.\n // Reject tiled backdrops, tiny particles and remote decorative objects.\n for _,sd:=range s.spriteList {\n  if sd==nil || sd.screen || sd.anim==nil || sd.anim.spr==nil {continue}\n  a:=sd.anim;sp:=a.spr\n  if a.isVideo || a.tile.xflag!=0 || a.tile.yflag!=0 || a.drawidx<0 || int(a.drawidx)>=len(a.frames) {continue}\n  sx,sy,_:=a.drawSub1(sd.rot.angle,sd.facing);sx*=sd.scl[0];sy*=sd.scl[1]\n  if Abs(sx)<.001 || Abs(sy)<.001 {continue}\n  sw,sh:=float32(sp.Size[0])*Abs(sx),float32(sp.Size[1])*Abs(sy)\n  if sw<w*.30 && sh<h*.28 {continue}\n  if sw>w*3 || sh>h*3 {continue}\n  f:=a.frames[a.drawidx];px,py:=sd.pos[0],sd.pos[1]\n  if Abs(a.scale_x)>.001 {px+=sx*sd.airOffsetFix[0]*(float32(f.Xoffset)+a.interpolate_offset_x)*a.start_scale[0]/a.scale_x}\n  if Abs(a.scale_y)>.001 {py+=sy*sd.airOffsetFix[1]*(float32(f.Yoffset)+a.interpolate_offset_y)*a.start_scale[1]/a.scale_y}\n  if px<roots.left-w*.65 || px>roots.right+w*.65 || py<roots.top-h*1.8 || py>roots.bottom+h*.55 {continue}\n  l,r:=px-sx*float32(sp.Offset[0]),px+sx*(float32(sp.Size[0])-float32(sp.Offset[0]))\n  t,b:=py-sy*float32(sp.Offset[1]),py+sy*(float32(sp.Size[1])-float32(sp.Offset[1]))\n  if Abs(sd.rot.angle)>8 || sd.rot.xangle!=0 || sd.rot.yangle!=0 { // Ignore slight breathing and recoil tilts.\n   radius:=Max(sw,sh);l=px-radius;r=px+radius;t=py-radius;b=py+radius\n  }\n  all.add(Min(l,r),Max(l,r),Min(t,b),Max(t,b))\n  cinema=true\n }\n // Respect the stage\'s minimum scale. If all effects cannot fit, never trade\n // away fighter visibility to frame an oversized effect.\n target:=roots\n if cinema {target=all}\n fit:=Min(w*.89/Max(float32(1),target.right-target.left),h*.84/Max(float32(1),target.bottom-target.top))/base\n scale:=dscl\n if s.cam.ZoomEnable {\n  scale=Min(dscl,Max(s.cam.MinScale,fit))\n  if bop42FrameValid {\n   // Hold a wide view through intermittent attack sprites; widen promptly for roots.\n   if scale<bop42PrevScale-.015 {bop421WideHold=28}\n   if scale>bop42PrevScale && bop421WideHold>0 {scale=bop42PrevScale;bop421WideHold--} else {\n    if scale<bop42PrevScale {scale=bop421Ease(bop42PrevScale,scale,.004,.055,.24)} else {scale=bop421Ease(bop42PrevScale,scale,.008,.018,.06)}\n   }\n   rootFit:=Min(w*.94/Max(float32(1),roots.right-roots.left),h*.94/Max(float32(1),roots.bottom-roots.top))/base\n   scale=Max(s.cam.MinScale,Min(scale,rootFit))\n  }\n }\n cs:=scale*base\n if (target.right-target.left)*cs>w*.94 || (target.bottom-target.top)*cs>h*.91 {target=roots}\n ox:=s.cam.Offset[0];oy:=s.cam.GroundLevel()+s.cam.Offset[1]\n xl:=target.right-(w*.46-ox)/cs;xh:=target.left+(w*.46+ox)/cs\n yl:=oy+target.bottom*cs-h*.96;yh:=oy+target.top*cs-h*.04\n // Prefer the native view when the subjects already fit; do not chase every effect.\n dx=bop42FitAxis(dx,xl,xh);dy=bop42FitAxis(dy,yl,yh)\n if bop42FrameValid {\n  dx=bop421Ease(bop42PrevX,dx,w*.018,w*.035,.16)\n  dy=bop421Ease(bop42PrevY,dy,h*.022,h*.030,.14)\n }\n // Emergency root-only correction, with a wider dead zone than effect framing.\n dx=bop42FitAxis(dx,roots.right-(w*.495-ox)/cs,roots.left+(w*.495+ox)/cs)\n dy=bop42FitAxis(dy,oy+roots.bottom*cs-h*.995,oy+roots.top*cs-h*.005)\n // Native stage horizontal limits win over cosmetic composition; fixed stages\n // retain the original scale. Large effects may be cropped rather than showing void.\n dx=s.cam.XBound(scale,dx)\n bop42FrameValid=true;bop42PrevScale=scale;bop42PrevX=dx;bop42PrevY=dy;bop42PrevTick=s.matchTime\n if bop296Frames%90==0 {\n  bop29Event("flightCamX","",0,int32(dx));bop29Event("flightCamY","",0,int32(dy));bop29Event("flightCamScale","",0,int32(scale*1000))\n  fits:=int32(0);if (all.right-all.left)*cs<=w*.94 && (all.bottom-all.top)*cs<=h*.91 {fits=1}\n  bop29Event("flightCamFit","",0,fits)\n }\n return dx,dy,scale\n}\n'

def competition_arenas(s):
    # The first ID is the tournament default. Optional Cup overrides are indexed
    # by bracket round so draws, retries and checkpoint replays stay on the same stage.
    s=once(s,'    local function battle(left,right,wins,seconds,homeRules)',
           '''    local competitionStage,roundStages = 0,{}
    local function battle(left,right,wins,seconds,homeRules)''','competition arena scope')
    anchor="    if cmd == 'cancel' then ui('close'); restore(); return end"
    s=once(s,anchor,anchor+'''
    local base,arena=cmd:match('^(.+)|arena=([%d,]+)$')
    if base then
        local slot=0
        for item in (arena..','):gmatch('([^,]*),') do
            local id=tonumber(item)
            local ok=id==0 and arena:find(',',1,true)
            for _,candidate in ipairs(main.t_selectableStages or {}) do
                if tonumber(candidate)==id and id and id>0 then ok=true; break end
            end
            if not ok or slot>10 then finish('abort','Arena is not selectable.'); return end
            if slot==0 then competitionStage=id else roundStages[slot]=id end
            slot=slot+1
        end
        cmd=base
    end''','validate selected competition arena')
    s=once(s,'                start.f_setStage()',
           '''                local arenaId=roundStages[round] or competitionStage
                if arenaId>0 then start.f_setStage(arenaId,true) else start.f_setStage() end''',
           'Cup arena')
    return once(s,'        if homeRules and homeRules.stage>0 then start.f_setStage(homeRules.stage,true) else start.f_setStage() end',
                '''        local stage=homeRules and homeRules.stage or competitionStage
        if stage>0 then start.f_setStage(stage,true) else start.f_setStage() end''','extra competition arena')


def bop_standing_camera(source):
    # The coarse occupancy test can hold a wide shot indefinitely when a
    # standing fighter carries a polearm. The precise sprite fit still runs.
    source = once(source, '  airHeight=Max(airHeight,Abs(root.pos[1]*root.localscl))',
                  '  if root.csf(CSF_movecamera_y) {airHeight=Max(airHeight,Abs(root.pos[1]*root.localscl))}',
                  'respect vertical camera binding')
    return once(source, '   sp:=c.anim.spr', '''   if c==root && c.ss.no==0 && c.animNo==0 {continue}
   if c==root && !root.csf(CSF_movecamera_y) && Abs(root.pos[1]*root.localscl)>float32(s.gameHeight)*.85 {continue}
   sp:=c.anim.spr
   // Huge storage rectangles (Genos walk frames contain remote stray pixels)
   // must not pull the camera away from the actual fighters.
   if float32(sp.Size[1])*Abs(c.size.yscale*c.localscl)>float32(s.gameHeight)*3 {continue}''', 'standing camera occupancy')


def patch_combat_poses(src):
    # AnimationTable.get returns a per-playback copy. Register the sprite
    # owner only after the per-character remapping table has been installed.
    path = src / 'char.go'
    anchor = 'c.anim.remap = c.remapSpr'
    body = '''
    if c.helperIndex == 0 && spritePlayerNo == c.playerNo && (ffx == "" || ffx == "s") {
        if animPlayerNo != c.playerNo && bopRecoveryOwner(c.playerNo) {
            a.bopReactions = &c.gi().animTable
        } else if animPlayerNo == c.playerNo && animNo == 1205 && bop33Key(c.gi().def) == "akuma" {
            a.bopSpinStart()
        }
    }'''
    path.write_text(once(path.read_text(), anchor, anchor + body, 'fighter pose source'))
    path = src / 'anim.go'
    anchor = 'type Animation struct {'
    text = once(path.read_text(), anchor, anchor + '\n\tbopReactions *AnimationTable', 'reaction context')
    anchor = 'a.spr = a.sff.GetSprite(uint16(group), uint16(number))'
    body = '''
            if a.spr == nil && a.bopReactions != nil {
                a.spr = a.bopReactionSprite(group, number)
            }'''
    path.write_text(once(text, anchor, anchor + body, 'borrowed hit drawing'))


def patch_recovery_engine(src, roster):
    patch_combat_poses(src)
    path = src / 'char.go'
    source = path.read_text()
    changes = [
        ('type Char struct {', '\n\tbopRecovery bopRecoveryClock'),
        ('func (c *Char) clearState() {', '\n\tc.bopRecovery = bopRecoveryClock{}'),
        ('func (c *Char) stateChange1(no int32, pn int) bool {', """
    if no > 0 && bopRecoveryOwner(pn) && !bopStateExists(pn, no) {
        if c.helperIndex > 0 {
            c.destroySelf(false, true, false)
            return false
        }
        no, pn = c.bopReturnState(), c.playerNo
    }"""),
        ('a := c.getAnimSprite(animNo, animPlayerNo, spritePlayerNo, ffx, c.ownpal)', """
    if a == nil && c.helperIndex > 0 && c.animNo == 0 && bopRecoveryOwner(c.playerNo) {
        // Never substitute a full fighter for a missing FX action.
        a = &Animation{}
        animNo = -2
    }"""),
        ('if !c.pauseBool {\n\t\t// Run state -3', '\n\t\tc.bopRecoveryTick()'),
    ]
    for anchor, addition in changes:
        source = once(source, anchor, anchor + addition, 'fighter recovery ' + anchor)
    anchor = 'if sys.tickNextFrame() && e.removeonchangestate && e.statehaschanged {'
    source = once(source, anchor, anchor.replace('e.removeonchangestate && e.statehaschanged',
                  '(e.removeonchangestate && e.statehaschanged || e.bopOrphaned(parent))'), 'orphan effects')
    path.write_text(source)
    keys = ',\n'.join(json.dumps(k) + ': true' for k in sorted(roster))
    script = (Path(__file__).parent / 'engine/bop_recovery.go').read_text()
    (src / 'bop_recovery.go').write_text(script + '\nvar bopRecoveryKeys = map[string]bool{\n' + keys + ',\n}\n')


def patch_exchange(src):
    # Hook only self-directed command choices, before ChangeState mutates
    # ctrl, animations or state ownership. Leave redirects untouched.
    hooks = [
        ('input.go', 'buttons = sys.aiInput[idx].Buttons()', '\n\t\t\t\tbopFootwork(char, &buttons)'),
        ('bytecode.go', 'crun.changeState(v, a, ctrl, ffx)', ''),
        ('bytecode.go', 'crun.selfState(v, a, r, ctrl, ffx)', ''),
    ]
    for filename, anchor, suffix in hooks:
        path = src / filename
        condition = 'crun == c' + (' && r < 0' if 'selfState' in anchor else '')
        replacement = anchor + suffix if suffix else f'if {condition} && bopDeferOpener(c, v) {{ return false }}\n\t' + anchor
        path.write_text(once(path.read_text(), anchor, replacement, 'combat input ' + anchor))
    for name in ('bop_exchange.go', 'bop_duel.go', 'bop_momentum.go', 'bop_profile.go', 'bop_decisions.go', 'bop_learning.go'):
        shutil.copyfile(Path(__file__).parent / 'engine' / name, src / name)


def patch_bop29(upstream,profiles):
    src=upstream/'engine/src'
    # Native entry-point anchors verified against the browser port, fail closed if they drift.
    p=src/SYSTEM_GO;s=p.read_text()
    s=once(s,'// Run camera\n','bop29Tick(s)\n\t// Run camera\n','V4.2.3 director and explicit battle exit')
    s=once(s,'for !s.endMatch {','bop423FrameReady := false\n        for !s.endMatch {\n            if bopCupBrowser("battleExitPoll","")=="exit" {s.esc=true;s.endMatch=true;return false}','V4.2.3 explicit exit from native match loop')
    s=once(s,'// Render frame\n                s.renderFrame()','// Render frame\n                s.renderFrame()\n                if !bop423FrameReady && !s.frameSkip {bop423FrameReady=true; bopCupBrowser("nativeMatchReady",s.gameMode); bop29Event("nativeRules",s.gameMode,int(s.matchWins[0]),s.maxRoundTime); bop29Event("nativeControllers",s.gameMode,int(s.aiLevel[0]),int32(s.aiLevel[1])); bop29Event("nativeStage",s.gameMode,s.sel.selectedStageNo,s.curFramesPerCount)}','V4.2.3 first real rendered match frame')
    s=once(s,'dx, dy, dscl := s.zoom.apply(x, y, scl)','dx, dy, dscl := s.zoom.apply(x, y, scl)\n\t\tdx, dy, dscl = bop29Camera(s,x,y,scl,dx,dy,dscl)\n\t\tdx, dy, dscl = bop42Camera(s,dx,dy,dscl)','V4.2 subject framing')
    s=once(s,'return es.curOffset','return [2]float32{Max(float32(-4),Min(float32(4),es.curOffset[0]*.30)),Max(float32(-4),Min(float32(4),es.curOffset[1]*.30))}','V4.2.3 restrained rendered impact shake')
    # Preserve native KO end conditions; extend the existing slowdown only while active.
    s=once(s,'base := s.fightScreen.round.slow_speed','base := Min(s.fightScreen.round.slow_speed, float32(0.35))','V2.9 KO speed')
    p.write_text(s)
    p=src/'char.go';s=p.read_text();s=once(s,'p.cancelHits(pr)\n\t\t\t\t\tpr.cancelHits(p)','bop29Clash()\n\t\t\t\t\tp.cancelHits(pr)\n\t\t\t\t\tpr.cancelHits(p)','V2.9 real projectile collision');p.write_text(s)
    table=[]
    for key,profile in profiles.items():
        entries={}
        for item in profile.get('catalog',[]):
            if item['kind'] in BOP30_KINDS and item['candidate']:entries[item['state']]=item['kind']
        for kind in BOP30_KINDS:
            for n in profile.get(kind,[]):entries[n]=kind
        table.append(json.dumps(key)+': {'+','.join(str(n)+':'+json.dumps(k) for n,k in entries.items())+'},')
    patch_recovery_engine(src, profiles)
    patch_exchange(src)
    (src/'bop42_camera.go').write_text(BOP42_CAMERA)
    (src/'bop29_director.go').write_text(bop_standing_camera(BOP29_GO).replace('package main\n','package main\nimport ("path"; "strings")\n')+'\nvar bop29Profiles=map[string]map[int32]string{\n'+'\n'.join(table)+'\n}\nfunc bop29Profile(def string,n int32) string {key:=strings.TrimSuffix(path.Base(strings.ReplaceAll(strings.ToLower(def),"\\\\","/")),".def");return bop29Profiles[key][n]}\n')
    (src/'bop29_event_js.go').write_text('''//go:build js && wasm
package main
import "syscall/js"
func bop29Event(kind,name string,side int,value int32) {defer func(){_=recover()}();if kind=="form" || kind=="super" || kind=="clash" || kind=="ko" {if enabled:=js.Global().Get("BOP31DuckEnabled");enabled.Type()==js.TypeBoolean && enabled.Bool() {bop31Ducking(kind)}};f:=js.Global().Get("BOP29Event");if f.Type()==js.TypeFunction {f.Invoke(kind,name,side,value)}}
''')
    (src/'bop29_event_native.go').write_text('''//go:build !js || !wasm
package main
func bop29Event(kind,name string,side int,value int32) {}
''')
    # Browser competition options reuse the existing native Cup menu and bridge.
    main=upstream/'engine/external/script/main.lua';s=main.read_text()
    table='{'+','.join('['+json.dumps(k)+']='+json.dumps(v,ensure_ascii=False) for k,v in sorted(bop29_universes(upstream).items()))+'}'
    s=once(s,'local roster, valid, names = {}, {}, {}','local roster, valid, names, universes = {}, {}, {}, {}\n    local universeById='+table,'V2.9 universe metadata')
    s=once(s,"roster[#roster+1] = tostring(ref)..'\\t'..name","local key=path:match('([^/]+)%.def$') or path:match('([^/]+)$') or path\n            universes[ref]=universeById[key] or 'Unassigned'\n            roster[#roster+1] = tostring(ref)..'\\t'..name..'\\t'..universes[ref]..'\\t'..key",'V2.9 roster data')
    s=once(s,"    if #roster < 2 then finish",BOP29_LUA+'\n    if #roster < 2 then finish','V2.9 native competition')
    s=competition_arenas(s)
    anchor="local wins, seconds, level, seed, ids = cmd:match('^start|(%d+)|(%d+)|(%d+)|(%a+)|([%d,]+)$')"
    s=once(s,anchor,"local mode, extraWins, extraSeconds, repeats, extraIds = cmd:match('^extra|(%a+)|(%d+)|(%d+)|(%d+)|([%d,]+)$')\n    "+anchor+"\n    if mode then wins,seconds,level,seed,ids=extraWins,extraSeconds,8,'manual',extraIds end",'V2.9 competition parser')
    s=once(s,"    if seed=='random' then main.f_tableShuffle(players) end","    if mode then\n        repeats=tonumber(repeats)\n        if (mode~='power' and mode~='wars' and mode~='lab') or not repeats or repeats<1 or repeats>4 then finish('extraAbort','Invalid competition.');return end\n        if mode=='power' and #players<4 then finish('extraAbort','At least four participants are required.');return end\n        if mode=='lab' and repeats~=2 and repeats~=4 then finish('extraAbort','Choose two or four repeats.');return end\n        if mode=='wars' then for _,id in ipairs(players) do if universes[id]=='Unassigned' then finish('extraAbort','Assign every selected fighter to a universe first.');return end end end\n        if mode=='power' then main.f_tableShuffle(players) end\n        runExtra(mode,players,wins,seconds,repeats);return\n    end\n    if seed=='random' then main.f_tableShuffle(players) end",'V2.9 dispatch')
    main.write_text(s)




# V2.9.2: Kaido pressure limiter. Discover attack entries from loaded state definitions,
# not guessed dragon state numbers. Existing native animations and human inputs are untouched.
def apply_bop292_kaido(upstream):
    d=upstream/'content/chars/kaido'
    if not d.is_dir(): return {'entries':0,'states':[]}
    files=bop28_scripts(d,bop27_def(d)); attack={2029,20301}; excluded={22200,500}
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')):
            if n is None or n<0 or n in excluded:continue
            if (k=='statedef' and _bop25_field(b,'movetype').upper()=='A') or (k=='state' and _bop25_field(b,'type').lower() in ('hitdef','projectile')):
                attack.add(n)
    attack-=excluded
    entries=set(); count=0; dynamic=0
    for p in files:
        def change(n,k,h,b):
            nonlocal count,dynamic
            if k!='state' or n not in (-1,-2,-3) or _bop25_field(b,'type').lower() not in ('changestate','selfstate'):return b
            dest=_bop25_field(b,'value')
            if 'BOP28 ' in h and dest.isdigit() and int(dest) in attack:
                count+=1;entries.add(int(dest));return _bop25_gate(b,'IsHelper || !AILevel || Map(bop33_safe) > 0 || Map(bop292_rest) <= 0 || (P2MoveType != H && P2StateType != L && Map(bop30_seen_'+dest+') = 0)')
            if dest.isdigit():
                if int(dest) not in attack:return b
                entries.add(int(dest))
            elif re.match(r'(?i)(?:cond|ifelse)\s*\(',dest):
                # Mixed attack/defensive branches must not block defensive exits.
                # Gate only the branches whose resolved destination is an attack.
                values={int(x) for x in re.findall(r'(?<![\w.])\d+(?![\w.])',dest)} & attack
                if not values:return b
                if ':=' in dest:return b
                entries.update(values);dynamic+=1
                test=' && '.join('('+dest+') != '+str(x) for x in sorted(values))
                count+=1
                return _bop25_gate(b,'IsHelper || !AILevel || Map(bop33_safe) > 0 || Map(bop292_rest) <= 0 || ('+test+')')
            else:return b
            count+=1
            return _bop25_gate(b,'IsHelper || !AILevel || Map(bop33_safe) > 0 || Map(bop292_rest) <= 0')
        _bop25_modify(p,change)
    if not count:raise ValueError('Kaido installed but no offensive entry controllers found')
    result={'entries':count,'dynamic':dynamic,'states':sorted(entries),'restTicks':18}
    print('V2.9.2 Kaido pressure:',json.dumps(result),flush=True);return result

def patch_bop292_kaido(upstream,report):
    p=upstream/'engine/src/bop29_director.go';s=p.read_text()
    states=','.join(str(n)+':true' for n in report['states'])
    s=once(s,' maxCombo int32',' maxCombo int32\n kaidoRest int32','Kaido memory fields')
    # Tick on the same engine timebase as adaptive intelligence; no JS timer or fake battle stats.
    anchor='  if c.ss.no!=m.state {'
    s=once(s,anchor,'''  if bop292IsKaido(c) && c.getAILevel()>0 {
   if c.mapArray==nil {c.mapArray=make(map[string]float32)}
   // During an attack, keep the recovery budget full. Once neutral, allow the
   // opponent 30 eligible game ticks to respond. Guard/movement remain usable.
   if c.ss.moveType==MT_A || bop292KaidoAttacks[c.ss.no] {
    m.kaidoRest=18
   } else if m.kaidoRest>0 {
    e:=c.p2()
    if e==nil || e.ss.moveType!=MT_H {m.kaidoRest--}
   }
   c.mapArray["bop292_rest"]=float32(m.kaidoRest)
  }
'''+anchor,'Kaido pressure clock')
    s+='\nvar bop292KaidoAttacks=map[int32]bool{'+states+'}\nfunc bop292IsKaido(c *Char) bool {return strings.EqualFold(path.Base(strings.ReplaceAll(c.gi().def,"\\\\","/")),"kaido.def")}\n'
    p.write_text(s)


# V2.9.7: targeted pressure and meter tuning, applied to installed script copies.
# Never interrupt a positive-state combo/transform or alter a negative power cost.
BOP297_REST={'guy':54,'madara':24}

def bop32_selftest():
    import tempfile
    b='type=PowerAdd\ntrigger1=1\nvalue=25\n';r={}
    assert 'ifelse(AILevel > 0 && RoundState = 2, 1, 25)' in bop32_meter_controller(12000,b,{500},{900},r)
    assert 'ifelse(AILevel > 0 && RoundState = 2, 4, 25)' in bop32_meter_controller(500,b,{500},{900},r)
    assert bop32_meter_controller(900,b,{500},{900},r)==b
    for value in ('-100','0'):
        x=b.replace('25',value);assert bop32_meter_controller(0,x,{500},{900},r)==x
    for gate in ('Time = 0','!Time','AnimElem = 3','MoveHit','StateNo = 900'):
        x=b.replace('trigger1=1','trigger1='+gate);assert bop32_meter_controller(-2,x,{500},{900},r)==x
    x='type=PowerSet\ntrigger1=1\nvalue=PowerMax\n';assert 'Power + 1' in bop32_meter_controller(-2,x,{500},{900},r)
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);p=d/'f.cmd';q=d/'f.cns'
        p.write_text('[Statedef -1]\n[State -1, Named technique]\ntype=ChangeState\ntriggerall=Power >= 1500\ntrigger1=command="technique"\nvalue=7200\n')
        q.write_text('[Statedef -2]\n[Statedef 7200]\nmovetype=A\npoweradd=-1500\n[State 7200, hit]\ntype=HitDef\ntrigger1=1\n')
        a=bop30_discover(d,[p,q],{})[7200];assert a['kind']=='super' and a['candidate'] and a['costEvidence']==1500
        body=next(b for _,_,n,k,h,b in _bop25_blocks(p.read_text()) if k=='state')
        c=bop28_clone('fixture','super',7200,body,True,True);assert c and 'Power >= 1500' in c
        assert 'bop32_open' in bop30_tune_clone(c,'super',7200)
        assert bop298_gate_parts(['Random < Var(4)'],False)==(['Random < Var(4)'],0)
    print('V3.2 meter, paid attack discovery and native gate selftests passed',flush=True)


def bop32_meter_controller(n,b,charge,forms,report):
    t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value');tr=' '.join(x for _,x in bop28_triggers(b))
    if t not in ('poweradd','powerset') or n in forms or _bop25_field(b,'persistent')=='0':return b
    # Explicit once-per-animation and hit/contact awards are not passive regen.
    if re.search(r'(?i)(?:!\s*time\b|\btime\s*(?:=|<=)\s*\d+\b|\banimelem(?:time|no)?\b|\b(?:movehit|movecontact|moveguarded|hitcount|prevstateno)\b)',tr):return b
    if forms and n in (-1,-2,-3) and re.search(r'(?i)\bstateno\s*=\s*(?:'+ '|'.join(str(x) for x in sorted(forms)) +r')\b',tr):return b
    if t=='poweradd' and re.fullmatch(r'\+?\d+',v) and int(v)>0:
        cap=4 if n in charge else 1
        if int(v)>cap:
            # Only change CPU during actual combat; human behaviour and other phases remain native.
            b=_bop25_set(b,'value',f'ifelse(AILevel > 0 && RoundState = 2, {cap}, {v})')
            if n in (-1,-2,-3) and charge:
                b=_bop25_gate(b,'!AILevel || ('+' && '.join('StateNo != '+str(x) for x in sorted(charge))+')')
            report['v32MeterCaps']=report.get('v32MeterCaps',0)+1
    elif t=='powerset' and re.fullmatch(r'(?i)powermax|[1-9]\d{3,}',v):
        # Repeated set-to-full on an unambiguously idle/global controller only.
        # Preserve the original value outside CPU fights; advance by at most one unit in a fight.
        if n in (-1,-2,-3,0,10,11,20,21,40,52,100,105) and not re.search(r'(?i)\b(?:var|fvar|map|stateno|numhelper|time|animelem)\b',tr):
            b=_bop25_set(b,'value',f'ifelse(AILevel > 0 && RoundState = 2, ifelse(Power < PowerMax, Power + 1, Power), {v})')
            report['v32RefillGates']=report.get('v32RefillGates',0)+1
    return b


def apply_bop297_balance(upstream,profiles=None):
    report={}
    for key in ('sanji','guy','madara'):
        d=upstream/'content/chars'/key
        if not d.is_dir():continue
        refs=bop27_def(d)
        if not refs:raise ValueError('V2.9.7 missing character definition: '+key)
        files=bop28_scripts(d,refs)
        forms=set(BOP28_PROFILES[key].get('form',[]));charge=set(BOP28_PROFILES[key].get('charge',[]))
        attack=set(BOP28_PROFILES[key].get('super',[]))
        if profiles:
            forms.update(profiles.get(key,{}).get('form',[]));charge.update(profiles.get(key,{}).get('charge',[]));attack.update(profiles.get(key,{}).get('super',[]))
        for p in files:
            for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')):
                if n is None or n<0:continue
                if (k=='statedef' and _bop25_field(b,'movetype').upper()=='A') or (k=='state' and _bop25_field(b,'type').lower() in ('hitdef','projectile')):attack.add(n)
        attack-=forms|charge
        r={'states':sorted(attack),'entries':0,'dynamic':0,'passiveMeter':0,'chargeMeter':0,'meterReset':0,'hitMeter':0,'chargeEntry':0,'unreviewedMeterExpressions':0,'restTicks':BOP297_REST.get(key,0)}
        for p in files:
            def change(n,k,h,b,script=p):
                if k!='state':return b
                t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value');neg=n in (-1,-2,-3)
                if key=='sanji':
                    b=bop32_meter_controller(n,b,charge,forms,r)
                    t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
                    # Negative states execute continuously; cap sustained positive literal gains.
                    # Leave explicit transformation and cinematic state grants and all costs intact.
                    if t=='poweradd' and (neg or n in charge or n in (0,10,11,20,21,40,52,100,105)):
                        if _bop25_field(b,'persistent')=='0' or (neg and re.search(r'(?i)\b(?:state|prevstate)no\s*=\s*900\b',b)):return b
                        if re.fullmatch(r'\+?\d+',v) and int(v)>0:
                            cap=6 if n in charge else 2
                            if int(v)>cap:b=_bop25_set(b,'value',str(cap));r['chargeMeter' if n in charge else 'passiveMeter']+=1
                            # A negative-state passive controller must not stack during active charging.
                            # Preserve conditional one-shot awards (Time / AnimElem / MoveHit, etc.).
                            if neg and not re.search(r'(?i)\b(?:time|animelem(?:time|no)?|movehit|movecontact|moveguarded|hitcount|var|map)\b', ' '.join(x for _,x in bop28_triggers(b))):
                                b=_bop25_gate(b,'StateNo != 500 && StateNo != 2500 && StateNo != 900 && RoundState = 2');r['passiveMeter']+=1
                        elif not re.fullmatch(r'-\d+|0',v):r['unreviewedMeterExpressions']+=1
                    if t=='powerset' and (neg or n in (0,10,11,20,21,40,52,100,105)) and _bop25_field(b,'persistent')!='0' and re.fullmatch(r'(?i)powermax|(?:3000|5000|6000|9000)',v):
                        # Replace repeated full-bar refills, but preserve explicit one-shot / form logic.
                        tr=' '.join(x for _,x in bop28_triggers(b))
                        if not re.search(r'(?i)\b(?:time|animelem(?:time|no)?|var|map|stateno|prevstateno|movehit|movecontact)\b',tr):
                            b=_bop25_set(b,'type','PowerAdd');b=_bop25_set(b,'value','1');b=_bop25_gate(b,'RoundState = 2 && StateNo != 500 && StateNo != 2500 && StateNo != 900');r['meterReset']+=1
                        else:r['unreviewedMeterExpressions']+=1
                    if neg and t in ('changestate','selfstate') and v.isdigit() and int(v) in charge and AI_LEVEL_TOKEN.search(b):
                        b=_bop25_gate(b,'IsHelper || !AILevel || Power < PowerMax * 0.70 || (Map(bop33_safe) = 0 && Map(bop33_save) > 0 && Power < PowerMax)');r['chargeEntry']+=1
                    if t=='hitdef' and _bop25_normal(n):
                        m=re.fullmatch(r'(\d+)\s*(?:,\s*(\d+))?',_bop25_field(b,'getpower'))
                        if m:
                            hit=min(55,int(m[1]));guard=min(15,int(m[2])) if m[2] is not None else None
                            if hit!=int(m[1]) or guard is not None and guard!=int(m[2]):
                                b=_bop25_set(b,'getpower',str(hit)+((','+str(guard)) if guard is not None else ''));r['hitMeter']+=1
                if key not in BOP297_REST or not neg or t not in ('changestate','selfstate'):return b
                # Discretionary root AI entries only. Positive-state transitions are never gated.
                if not AI_LEVEL_TOKEN.search(b) and not ('BOP28 ' in h or key=='guy' and script.name.lower()==AI_SCRIPT_NAME):return b
                gate='IsHelper || !AILevel || Map(bop33_safe) > 0 || Map(bop297_rest) <= 0'
                if 'BOP28 ' in h and v.isdigit() and profiles and int(v) in profiles.get(key,{}).get('auditedRoutes',[]):
                    return _bop25_gate(b,gate+' || (P2MoveType != H && P2StateType != L && Map(bop30_seen_'+v+') = 0)')
                if v.isdigit() and int(v) in attack:
                    r['entries']+=1;return _bop25_gate(b,gate)
                # Reviewed Guy rush/chain dispatchers in his IA file. Do not evaluate the
                # destination twice or alter its expression (it may assign pack variables).
                if key=='guy' and script.name.lower()==AI_SCRIPT_NAME and t=='selfstate' and ('15800 *' in v or 'var(43)' in v):
                    r['dynamic']+=1;return _bop25_gate(b,gate)
                if re.match(r'(?i)(?:cond|ifelse)\s*\(',v) and not re.search(r'(?i):=|\brandom\b',v):
                    values={int(x) for x in re.findall(r'(?<![\w.])\d+(?![\w.])',v)} & attack
                    if values:
                        r['dynamic']+=1;test=' && '.join('('+v+') != '+str(x) for x in sorted(values));return _bop25_gate(b,gate+' || ('+test+')')
                return b
            _bop25_modify(p,change)
        report[key]=r
        if key in BOP297_REST and not r['entries']+r['dynamic']:print('WARNING: V2.9.7 no discretionary attack entries found for '+key,flush=True)
    for key in sorted(BOP_WAVE_KEYS):
        directory=upstream/'content/chars'/key
        if profiles and key in profiles:
            report[key]=bop_wave_balance(key,bop28_scripts(directory,bop27_def(directory)),profiles[key])
    for key in BOP61_REST:
        directory=upstream/'content/chars'/key
        if directory.is_dir() and profiles and key in profiles:
            report[key]=bop61_pressure(key,bop28_scripts(directory,bop27_def(directory)),profiles[key])
    print('V2.9.7 balance:',json.dumps(report),flush=True)
    return report

def patch_bop298_abilities(upstream):
    p=upstream/'engine/src/bop29_director.go';s=p.read_text()
    s=once(s,' bop297Rest int32',' bop297Rest int32\n abilityForm, abilitySuper, repeatForm, repeatSuper, lastForm, lastSuper int32','V2.9.8 ability memory')
    anchor='  if c.ss.no!=m.state {'
    s=once(s,anchor,'''  if c.getAILevel()>0 {
   if m.abilityForm>0 {m.abilityForm--}; if m.abilitySuper>0 {m.abilitySuper--}
   if m.repeatForm>0 {m.repeatForm--}; if m.repeatSuper>0 {m.repeatSuper--}
   if c.ss.no!=m.state {
    switch bop29Kind(c) {
    case "form": m.abilityForm=90; m.repeatForm=300; m.lastForm=c.ss.no
    case "super": m.abilitySuper=100; m.repeatSuper=240; m.lastSuper=c.ss.no
    }
   }
   if c.mapArray==nil {c.mapArray=make(map[string]float32)}
   c.mapArray["bop298_form_wait"]=float32(m.abilityForm)
   c.mapArray["bop298_super_wait"]=float32(m.abilitySuper)
   c.mapArray["bop298_last_form"]=float32(m.lastForm)
   c.mapArray["bop298_last_super"]=float32(m.lastSuper)
   c.mapArray["bop298_repeat_form"]=float32(m.repeatForm)
   c.mapArray["bop298_repeat_super"]=float32(m.repeatSuper)
  }
'''+anchor,'V2.9.8 ability cooldown tick')
    p.write_text(s)

def patch_bop297_pressure(upstream,report):
    p=upstream/'engine/src/bop29_director.go';s=p.read_text()
    s=once(s,' kaidoRest int32',' kaidoRest int32\n bop297Rest int32\n bop32EnemyStun int32','V2.9.7 recovery memory')
    anchor='  if c.ss.no!=m.state {'
    s=once(s,anchor,'''  if c.getAILevel()>0 {
   key:=strings.ToLower(strings.TrimSuffix(path.Base(strings.ReplaceAll(c.gi().def,"\\\\","/")),".def"))
   if profile,ok:=bop297Pressure[key];ok {
    if c.mapArray==nil {c.mapArray=make(map[string]float32)}
    // Hold recovery during own attacks, but do not count opponent-owned custom states.
    own:=c.ss.sb.playerNo==c.playerNo
    e:=c.p2()
    if e!=nil && e.alive() && (e.ss.moveType==MT_H || e.ss.stateType==ST_L) {m.bop32EnemyStun=Min(m.bop32EnemyStun+1,int32(600))} else {m.bop32EnemyStun=0}
    hold:=profile.counterplay && (c.hitPause() || sys.supertime>0 || c.pauseBool || c.pause())
    if own && (c.ss.moveType==MT_A || profile.states[c.ss.no]) {
     rest:=profile.rest
     if key=="guy" && m.bop32EnemyStun>=120 {rest+=18}
     m.bop297Rest=Max(m.bop297Rest,rest)
    } else if m.bop297Rest>0 && !hold {
     // Ordinary guard remains available. Guard stun and hit pause do not
     // consume the opponent's opportunity to respond.
     locked:=e!=nil && e.alive() && (e.ss.moveType==MT_H || e.ss.stateType==ST_L ||
      (profile.counterplay && (e.hitPause() || (e.ss.no>=150 && e.ss.no<=159))))
     if !locked {m.bop297Rest--}
    }
    c.mapArray["bop297_rest"]=float32(m.bop297Rest)
   }
  }
'''+anchor,'V2.9.7 recovery tick')
    # Use definition basenames, not display names, to match the installed roster.
    rows=[]
    rests={k:report[k]['restTicks'] for k in sorted(BOP_WAVE_KEYS) if k in report}
    for key,ticks in {**BOP297_REST,**BOP61_REST,**rests}.items():
        if key in report:
            states=','.join(str(n)+':true' for n in report[key]['states'])
            rows.append(json.dumps(key)+':{'+str(ticks)+',map[int32]bool{'+states+'},'+str(key in BOP61_REST or key in rests).lower()+'},')
    s+='\ntype bop297PressureProfile struct {rest int32;states map[int32]bool;counterplay bool}\nvar bop297Pressure=map[string]bop297PressureProfile{\n'+'\n'.join(rows)+'\n}\n'
    p.write_text(s)


def arena_title_cards(png,ui):
    """Paint behind native title entries; native navigation and active label remain live."""
    from PIL import Image,ImageDraw,ImageOps
    with Image.open(io.BytesIO(png)) as src: im=src.convert('RGBA')
    cards=Image.new('RGBA',im.size);d=ImageDraw.Draw(cards)
    # Existing native title menu at 72,322 with 58-pixel row spacing.
    for i in range(5):
        y=300+i*58
        points=[(42,y),(418,y),(442,y+25),(418,y+52),(42,y+52)]
        d.polygon(points,fill=(10,19,33,235),outline=(83,104,138,230),width=1)
        d.line((42,y+1,42,y+51),fill=(242,186,102,255),width=4)
        # Native fallback uses a neutral arrow, not arbitrary fighter portraits.
        d.line((405,y+18,416,y+26,405,y+34),fill=(230,197,144,235),width=3)
    im.alpha_composite(cards);b=io.BytesIO();im.convert('RGB').save(b,format='PNG',optimize=True);return b.getvalue()


def bop_crossover_portrait(folder,refs,art):
    # Both Royal Guard entries and Jinwoo use their own SFF, never a generic
    # image. Prefer a real transparent portrait, trim empty borders, and
    # fall back to a real standing frame when the supplied portrait is a
    # flat landscape/menu card. No changes to combat sprites.
    from PIL import Image,ImageDraw
    data=bop27_path(folder,refs['sprite']).read_bytes()
    def normalize(im):
        im=im.convert('RGBA')
        alpha=im.getchannel('A');box=alpha.getbbox()
        if box and alpha.getextrema()[0]==0:im=im.crop(box)
        return im
    candidates=[normalize(art)]
    for pair in ({(9000,1)},{(9000,1010)}):
        try:candidates.append(normalize(bop27_portrait(data,pair)))
        except (ValueError,OSError,struct.error,zlib.error):pass
    air=bop27_path(folder,refs['anim']).read_text(encoding='latin1')
    section=bop50_section(air,'Begin Action 0')
    if section:
        m=re.search(r'(?m)^\s*(\d+)\s*,\s*(\d+)\s*,',section[2])
        if m:
            try:candidates.append(normalize(bop27_portrait(data,{(int(m[1]),int(m[2]))})))
            except (ValueError,OSError,struct.error,zlib.error):pass
    def quality(im):
        w,h=im.size;transparent=im.getchannel('A').getextrema()[0]==0
        return (int(transparent and .30<=w/max(1,h)<=1.3),min(w,h)>=80,int(transparent),min(w,h))
    selected=max(candidates,key=quality)
    # Crop and center with no opaque background, consistent with the roster CSS.
    return selected



# Only the four explicitly reported cards use these menu-only overrides.
# No external image requests, combat SFF writes, or roster-wide crop changes.
BOP_ALIGNED_PORTRAITS={'shanks','oetsu_nimaiya','sung_jinwoo','jiren_full_power'}

def bop_portrait_trim(art):
    art=art.convert('RGBA')
    box=art.getchannel('A').getbbox()
    if not box:raise ValueError('Empty portrait')
    return art.crop(box)

def bop_portrait_closeup(art,center=.5,top=0.,height=.65):
    from PIL import Image,ImageOps
    art=bop_portrait_trim(art)
    w,h=art.size
    # Square face/upper-body composition, filled to the existing image area.
    # Clamp inside source coordinates rather than introducing blank padding.
    side=max(1,min(w,h,round(h*height)))
    x=max(0,min(w-side,round(w*center-side/2)))
    y=max(0,min(h-side,round(h*top)))
    return art.crop((x,y,x+side,y+side)).resize((384,384),Image.Resampling.LANCZOS)

def bop_portrait_visible_color(art):
    # Reject nearly monochrome white silhouette/effect assets.
    from PIL import Image
    probe=art.convert('RGBA')
    probe.thumbnail((96,96),Image.Resampling.LANCZOS)
    visible=[(r,g,b) for r,g,b,a in probe.getdata() if a>=128]
    return bool(visible) and sum(max(p)-min(p)>22 for p in visible)/len(visible)>.08

def bop_portrait_split_sheet(art):
    # A 2x2 source sheet is not one character portrait. In Oetsu's supplied
    # sheet the lower-left pose faces forward; isolate it before cropping.
    w,h=art.size
    return bop_portrait_trim(art.crop((0,h//2,w//2,h)))

def bop_portrait_shanks(art):
    from PIL import Image
    art=bop_portrait_trim(art)
    w,h=art.size
    probe=art.copy();probe.thumbnail((256,256),Image.Resampling.LANCZOS)
    pw,ph=probe.size
    # His red hair sits to the left of the cape in the supplied portrait.
    # Locate the upper red region to center the crop on his face, not the cape.
    red=[(i%pw,i//pw) for i,(r,g,b,a) in enumerate(probe.getdata())
         if i//pw<ph*.58 and a>180 and r>80 and r>g*1.40 and r>b*1.35]
    if len(red)>5:
        cx=sum(x for x,y in red)/len(red)/pw
        cy=sum(y for x,y in red)/len(red)/ph
        return bop_portrait_closeup(art,cx,max(0.,cy-.09),.40)
    return bop_portrait_closeup(art,.32,.10,.50)

def bop_aligned_portrait(folder,refs,art=None):
    from PIL import Image
    key=folder.name
    data=bop27_path(folder,refs['sprite']).read_bytes()
    def read(pair):
        try:return bop_portrait_trim(bop27_portrait(data,{pair}))
        except (ValueError,OSError,struct.error,zlib.error,TypeError):return None
    if key=='sung_jinwoo':
        # Verified in the original Crossover pack: 17000,0 is actual
        # 720x576 anime artwork with a 238x325 visible head/torso.
        # 9000,1 is only a 23x60 gameplay sprite; 9000,2 is another character.
        selected=read((17000,0))
        if selected is None:raise ValueError('Jinwoo reviewed portrait 17000,0 missing')
        print('Aligned portrait:',key,'SFF 17000,0',flush=True)
        return bop_portrait_closeup(selected,.50,0.,.70)
    if key=='shanks':
        selected=art if art is not None else read((9000,1))
        if selected is None:selected=read((9000,1010))
        if selected is None:raise ValueError('Shanks portrait missing')
        print('Aligned portrait:',key,'face crop',flush=True)
        return bop_portrait_shanks(selected)
    if key=='oetsu_nimaiya':
        # Look for a distinct, authored large portrait. Do not accept the
        # default sheet, tiny thumbnails or another generic gameplay frame.
        default=art if art is not None else read((9000,1))
        for pair in ((9000,1010),(9000,2),(9000,3)):
            candidate=read(pair)
            if candidate is None or min(candidate.size)<120 or not bop_portrait_visible_color(candidate):continue
            if default is not None and candidate.size==bop_portrait_trim(default).size and candidate.tobytes()==bop_portrait_trim(default).tobytes():continue
            print('Aligned portrait:',key,'alternate',pair,flush=True)
            return bop_portrait_closeup(candidate,.50,0.,.65)
        if default is None:raise ValueError('Oetsu portrait missing')
        print('Aligned portrait:',key,'isolated lower-left pose (sheet fallback)',flush=True)
        return bop_portrait_closeup(bop_portrait_split_sheet(default),.50,0.,.66)
    if key=='jiren_full_power':
        # Prefer an authored visible Full Power portrait; the existing
        # white silhouette must never be used as the card art.
        for pair in ((9000,1010),(9000,2),(9000,3)):
            candidate=read(pair)
            if candidate is not None and min(candidate.size)>=100 and bop_portrait_visible_color(candidate):
                print('Aligned portrait:',key,'alternate',pair,flush=True)
                return bop_portrait_closeup(candidate,.50,0.,.70)
        # Same character, known good existing roster portrait. This is a
        # display-only fallback, not a substitution of the fighter or form.
        normal=folder.parent/'jiren';normal_refs=bop27_def(normal)
        candidate=bop27_portrait(bop27_path(normal,normal_refs['sprite']).read_bytes())
        print('Aligned portrait:',key,'base Jiren artwork fallback',flush=True)
        return bop_portrait_closeup(candidate,.50,0.,1.)
    return art

def bop_aligned_portrait_selftest():
    from PIL import Image,ImageDraw
    # A synthetic fixture checks geometry and silhouette rejection only;
    # it is not a gameplay test and adds no fight to CI.
    sheet=Image.new('RGBA',(400,400),(0,0,0,0));d=ImageDraw.Draw(sheet)
    for x,y,c in ((0,0,'red'),(200,0,'green'),(0,200,'blue'),(200,200,'yellow')):
        d.rectangle((x+20,y+20,x+180,y+180),fill=c)
    isolated=bop_portrait_split_sheet(sheet)
    assert isolated.size==(161,161) and isolated.getpixel((80,80))==(0,0,255,255)
    assert bop_portrait_closeup(isolated).size==(384,384)
    assert not bop_portrait_visible_color(Image.new('RGBA',(200,200),'white'))
    assert bop_portrait_visible_color(isolated)
    assert bop_portrait_shanks(sheet.crop((0,0,200,200))).size==(384,384)
    print('Targeted portrait crop and silhouette static regression passed',flush=True)


# Selected from the original packs. Some 9000,1 entries are blank,
# monochrome or missing, and some 9000,3 banners show a different fighter.
# Values are sprite number, horizontal focus, top and crop height.
SELECTION_CROPS={
    'nami_onigashima':(3,.48,0,1), 'gotenks_mikel':(3,.44,0,.97),
    'jinbei_pintax':(2000,.5,0,1), 'itachi_salah':(2,.48,0,1),
    'borushiki_mf':(3,.56,0,.71), 'smoker_kaiser':(1234,.5,0,1),
    'goruto':(1,.5,0,1),
    'jiraiya':(1,.54,0,.44), 'kabuto':(1,.35,0,.4),
    'orochimaru':(1,.69,0,.43), 'raikage_ay':(1,.5,0,.45),
    'rock_lee':(1,.47,0,.42), 'yamato_wood':(1,.43,0,.46),
    'neji_gabrieldra':(1,.32,0,.47), 'neji_babydesu':(1,.5,0,.42),
    'shikamaru_g6':(1,.5,0,.45), 'ben_master_control':(1,.5,0,.53),
}

def selection_art(folder,refs):
    key=folder.name
    if key in BOP_ALIGNED_PORTRAITS:return bop_aligned_portrait(folder,refs)
    data=bop27_path(folder,refs['sprite']).read_bytes()
    if key=='buutenks_ismael':
        from PIL import Image
        idle=bop_portrait_trim(bop27_portrait(data,{(0,0)}))
        return idle.crop((0,0,idle.width,idle.width)).resize((384,384),Image.Resampling.NEAREST)
    if key in ('zoro_wano','abyss_rugal'):
        palette=bop27_path(folder,refs['pal1']).read_bytes()
        art=bop27_portrait(data,{(9000,1)},palette)
        return bop_portrait_closeup(art,.31 if key=='abyss_rugal' else .65,0,.55)
    if key in SELECTION_CROPS:
        number,center,top,height=SELECTION_CROPS[key]
        art=bop27_portrait(data,{(9000,number)})
        return bop_portrait_closeup(art,center,top,height)
    try:
        art=bop27_portrait(data)
    except ValueError:
        if key in ('kaido','kuma'):raise
        # A standing frame is preferable to a missing card on future imports.
        art=bop27_portrait(data,{(0,0)})
        return bop_portrait_closeup(art)
    return bop_crossover_portrait(folder,refs,art) if key=='tenjiro' else art


def build_arena_ui(upstream):
    from PIL import Image, ImageOps, ImageDraw
    root=upstream/'bop-ui'; root.mkdir(exist_ok=True)
    keys=bop27_roster(upstream/'content/data/select.def')
    found=[]; missing=[]
    for key in dict.fromkeys(keys):
        if key=='randomselect' or not re.fullmatch(r'[a-z0-9_-]+',key): continue
        folder=upstream/'content/chars'/key
        try:
            refs=bop27_def(folder)
            if not refs or 'sprite' not in refs: raise ValueError('Missing sprite definition')
            art=selection_art(folder,refs)
            # Keep transparency and full artwork; CSS handles cinematic crops.
            art.thumbnail((512,512),Image.Resampling.LANCZOS)
            art.save(root/(key+'.webp'),'WEBP',quality=87,method=5)
            found.append(key)
        except (ValueError,OSError,KeyError,StopIteration,struct.error,zlib.error,TypeError) as e:
            fallback=Path(__file__).resolve().parents[1]/'menu-background.png'
            if key=='kaido' and fallback.is_file():
                with Image.open(fallback) as src: art=src.crop((560,0,742,160)).convert('RGBA')
                art.save(root/(key+'.webp'),'WEBP',quality=87,method=5);found.append(key)
            elif key=='kuma' and (folder/'images/big.png').is_file():
                # HKchunho supplies this exact portrait in the original archive.
                # Its SFF2 format-4 portrait is not supported by the custom UI decoder.
                with Image.open(folder/'images/big.png') as src:
                    art=src.convert('RGBA').crop((18,21,150,200))
                art.save(root/(key+'.webp'),'WEBP',quality=87,method=5);found.append(key)
            else: missing.append(key);print('Arena portrait unavailable:',key,str(e))
    for name,src in [('arena','menu-background.png'),('versus','versus-background.png')]:
        path=Path(__file__).resolve().parents[1]/src
        if path.is_file():
            with Image.open(path) as im:
                im=im.convert('RGB');im.thumbnail((1280,720));im.save(root/(name+'.webp'),'WEBP',quality=79,method=5)
                if name=='arena':
                    # The original title image has a logo and native menu on the left.
                    # Crop the crossover artwork on the right so the responsive hero has no duplicate text.
                    hero=im.crop((int(im.width*.34),0,im.width,im.height));hero.thumbnail((900,720));hero.save(root/'home-hero.webp','WEBP',quality=82,method=5)
    (root/'portraits.json').write_text(json.dumps({'available':found,'missing':missing},separators=(',',':')))
    print('Arena UI:',len(found),'real portraits;',len(missing),'fallbacks;',sum(x.stat().st_size for x in root.iterdir()),'bytes')


# V2.9.3: native menu remains the authority for game-mode dispatch. The browser
# renders only the home/quick-selection UI, and passes validated fighter refs.
def patch_bop_default_palettes(source):
    anchor='function start.f_selectPal(ref, palno)'
    if source.count(anchor)!=1:raise ValueError('Upstream changed: palette selection')
    i=source.index(anchor)
    end=source.index('\nfunction start.f_getPlayerNo',i)
    # The default is palette 1 when actually defined; fall back to the first
    # valid authored default, then lowest existing palette. Mirror matches
    # select the first unused palette without randomizing distinct fighters.
    policy='''function start.f_bopPalette(ref, used)
    local data=start.f_getCharData(ref)
    local available,seen={},{}
    for _,p in ipairs(data.pal or {}) do
        if type(p)=='number' and p>0 and not seen[p] then available[#available+1]=p;seen[p]=true end
    end
    table.sort(available)
    local primary=seen[1] and 1 or nil
    if not primary then
        for _,p in ipairs(data.pal_defaults or {}) do if seen[p] then primary=p;break end end
    end
    primary=primary or available[1] or 1
    if not used[primary] then return primary end
    for _,p in ipairs(available) do if not used[p] then return p end end
    return primary
end

function start.f_selectPal(ref, palno)
    local assigned={}
    start.f_setAssignedPal(ref,assigned)
    return start.f_bopPalette(ref,assigned)
end

'''
    return source[:i]+policy+source[end:]


def patch_home_selected_palette(source):
    # The upstream file uses the same palette assignment for generated opponents
    # and for the explicitly selected fighters. Restrict the patch to the latter.
    label = 'V2.9.5 selected palette (predefined fighter selection)'
    signature = list(re.finditer(r'(?m)^function[ \t]+start\.f_selectMenu[ \t]*\(', source))
    if len(signature) != 1:
        raise ValueError('Upstream changed: '+label+'; expected one selection function')
    begin = signature[0].start()
    following = re.search(r'(?m)^(?:local[ \t]+)?function[ \t]+', source[signature[0].end():])
    end = signature[0].end()+following.start() if following else len(source)
    function = source[begin:end]
    forced = list(re.finditer(r'(?m)^[ \t]*if[ \t]+main\.forceChar\[side\][ \t]*~=[ \t]*nil[ \t]+then[ \t]*$', function))
    if len(forced) != 1:
        raise ValueError('Upstream changed: '+label+'; expected one forced-selection branch')
    tail = function[forced[0].end():]
    manual = re.search(r'(?m)^[ \t]*elseif[ \t]+not[ \t]+start\.p\[side\]\.selEnd[ \t]+then[ \t]*$', tail)
    if manual is None:
        raise ValueError('Upstream changed: '+label+'; manual selection boundary missing')
    branch = tail[:manual.start()]
    pattern = r'(?m)^([ \t]*pal[ \t]*=[ \t]*)start\.f_selectPal[ \t]*\([ \t]*v[ \t]*\)([ \t]*,)'
    matches = list(re.finditer(pattern, branch))
    if len(matches) != 1:
        raise ValueError('Upstream changed: '+label+'; expected one palette assignment, found '+str(len(matches)))
    choice = '(main.bopMatchRules and #start.p[side].t_selected==0 and main.bopMatchRules.pals[side]>0) and main.bopMatchRules.pals[side] or start.f_selectPal(v)'
    m = matches[0]
    replacement = m.group(1)+choice+m.group(2)
    offset = begin+forced[0].end()
    print('Patched palette for predefined fighters only; generated opponents untouched', flush=True)
    return source[:offset+m.start()]+replacement+source[offset+m.end():]


def patch_bop296_input(upstream):
    p=upstream/'engine/external/script/main.lua'
    s=p.read_text()
    pattern=r'(?m)^([ \t]*)remapInput\(1, getLastInputController\(\)\)[ \t]*\n[ \t]*remapInput\(getLastInputController\(\), 1\)'
    def safe(m):
        t=m[1]
        return t+'local bopController = getLastInputController()\n'+t+"if type(bopController) ~= 'number' or bopController < 1 or bopController > gameOption('Config.Players') then bopController = 1 end\n"+t+'remapInput(1, bopController)\n'+t+'remapInput(bopController, 1)'
    s,n=re.subn(pattern,safe,s)
    if n<3: raise ValueError('Upstream changed: expected native input remap pairs, found '+str(n))
    p.write_text(s)
    print('Safe controller fallback installed in',n,'native mode dispatches',flush=True)

def patch_bop422_touch(upstream):
    src=upstream/'engine/src'; p=src/'input.go'; text=p.read_text()
    text=once(text,'// Joystick\n\tvar joyIn [14]bool','if len(sys.inputRemap)>0 && in==sys.inputRemap[0] && sys.gameRunning {mask:=bop422TouchMask(); for i:=range keyIn {if mask & (1<<uint(i))!=0 {keyIn[i]=true}}}\n\t// Joystick\n\tvar joyIn [14]bool','V4.2.3 mobile logical inputs')
    p.write_text(text)
    system=src/SYSTEM_GO; st=system.read_text()
    st=once(st,'func (s *System) anyHardButton() bool {\n        // Button indices','func (s *System) anyHardButton() bool {\n        if s.gameRunning && bop423IntroTap() {bop29Event("nativeIntroTap","",0,0);return true}\n        // Button indices','V4.2.3 native intro skip from touch buttons')
    system.write_text(st)
    (src/'bop422_touch_js.go').write_text('''//go:build js && wasm
package main
import "syscall/js"
func bop422TouchMask() (mask int) {defer func(){_=recover()}(); v:=js.Global().Get("BOP422TouchMask"); if v.Type()==js.TypeNumber {return v.Int()};return 0}
func bop423IntroTap() (pressed bool) {defer func(){_=recover()}(); f:=js.Global().Get("BOP423IntroTap"); if f.Type()==js.TypeFunction {v:=f.Invoke();return v.Type()==js.TypeBoolean && v.Bool()};return false}
''')
    (src/'bop422_touch_native.go').write_text('''//go:build !js || !wasm
package main
func bop422TouchMask() int {return 0}
func bop423IntroTap() bool {return false}
''')

def patch_home_ui(upstream):
    p=upstream/'engine/external/script/main.lua';s=p.read_text()
    universes='{'+','.join('['+json.dumps(k)+']='+json.dumps(v,ensure_ascii=False) for k,v in sorted(bop29_universes(upstream).items()))+'}'
    helper=r'''
local bopHomeUniverses = __UNIVERSES__
local function bopHomeRoster()
    local rows,valid={},{}
    for _,raw in ipairs(main.t_randomChars) do
        local ref=tonumber(raw)
        local c=ref and start.f_getCharData(ref)
        if c and c.playable and not valid[ref] and (c.char or ''):lower()~='randomselect' then
            local name=tostring(c.name or c.char or ref):gsub('[\r\n\t]',' '):gsub('%s+$','')
            local path=tostring(c.char or ''):lower():gsub('\\','/')
            local key=path:match('([^/]+)%.def$') or path:match('([^/]+)$') or path
            if key=='zoro_d' then name='Zoro (Daniel)' elseif key=='zoro' then name='Zoro (Dressrosa)' end
            valid[ref]=true
            local pals={}
            for _,pal in ipairs(c.pal or {}) do if type(pal)=='number' and pal>0 then pals[#pals+1]=tostring(pal) end end
            rows[#rows+1]=tostring(ref)..'\t'..name..'\t'..(bopHomeUniverses[key] or 'Unassigned')..'\t'..key..'\t'..table.concat(pals,',')
        end
    end
    for _,id in ipairs(main.t_selectableStages or {}) do
        local stage=(main.t_selStages or {})[id]
        if stage then rows[#rows+1]='@stage\t'..id..'\t'..tostring(stage.name or stage.def or id):gsub('[\r\n\t]',' ') end
    end
    return table.concat(rows,'\n'),valid
end
-- The native title menu owns the mode transition. Run its real training/fight callback,
-- or the existing Cup battle routine for spectator singles. Never run game() inline in homePoll.
-- A scoped game wrapper returns to the arena after one match, including training exits;
-- the native engine reports -1 on exit even though its ESC flag is cleared before returning.
local function bopHomeRun(launch,mode)
    local nativeGame=game
    local finished=false
    local result=nil
    local marker='BOP423_MATCH_RETURN'
    game=function(...)
        bopCupUI('homeBattleStart',mode)
        result=nativeGame(...)
        finished=true
        bopCupUI('homeBattleEnd',result==-1 and 'interrupted' or ((result==1 or result==2) and 'completed' or 'draw'))
        -- Do not return to the native training/replay loop or its classic results screen.
        error(marker,0)
    end
    local ok,err=pcall(launch)
    game=nativeGame
    if not finished then
        if type(loadCancel)=='function' then pcall(loadCancel) end
        local detail=ok and 'Native mode returned before starting a match.' or tostring(err)
        bopCupUI('homeBattleEnd','launch-error')
        bopCupUI('homeRejected','Unable to launch '..mode..': '..detail)
        print('BOP navigation: '..detail)
    elseif not ok and not tostring(err):find(marker,1,true) then
        print('BOP navigation return: '..tostring(err))
    end
    esc(false); main.bopMatchRules=nil
    main.f_default(); bgReset(motif[main.background].BGDef); playBgm({source='motif.title',interrupt=true}); fadeInInit(motif[main.group].fadein.FadeData)
end
local function bopHomeSplit(raw,sep)
    local values,from={},1
    while true do
        local i=raw:find(sep,from,true)
        if not i then values[#values+1]=raw:sub(from);return values end
        values[#values+1]=raw:sub(from,i-1);from=i+#sep
    end
end
local function bopHomeInt(raw)
    if type(raw)~='string' or not raw:match('^%d+$') then return nil end
    local n=tonumber(raw)
    if not n or n<0 or n>2147483647 or n~=math.floor(n) then return nil end
    return n
end
local function bopHomeChoice(cmd,t,valid)
    local function reject(reason) return nil,nil,nil,reason end
    if type(cmd)~='string' then return reject('Invalid command type') end
    local f=bopHomeSplit(cmd,'|')
    local key=f[2]
    local rules=nil
    local function known(id) return id~=nil and (valid[id] or valid[tostring(id)]) end
    if f[1]=='quick' then
        if #f~=4 then return reject('Quick match requires exactly two fighters') end
        local a,b=bopHomeInt(f[3]),bopHomeInt(f[4])
        if not known(a) or not known(b) then return reject('Unknown fighter reference: '..f[3]..' / '..f[4]) end
        rules={team='single',teams={{a},{b}},stage=0,timer=0,wins=0,pals={0,0}}
    elseif f[1]=='match' then
        if #f~=10 then return reject('Configured match requires ten fields') end
        local team,left,right=f[3],f[4],f[5]
        local stage,timer,wins,pa,pb=bopHomeInt(f[6]),bopHomeInt(f[7]),bopHomeInt(f[8]),bopHomeInt(f[9]),bopHomeInt(f[10])
        if not stage or not timer or not wins or not pa or not pb then return reject('Non-integer arena, timer, rounds or palette') end
        if team~='single' and team~='simul' and team~='tag' and team~='turns' then return reject('Unknown team format: '..team) end
        if key=='training' and (team~='single' or timer~=0 or wins~=0) then return reject('Training requires single teams and unlimited native rules') end
        if timer~=0 and timer~=60 and timer~=99 and timer~=120 and timer~=240 then return reject('Unsupported round timer: '..timer) end
        if wins>3 then return reject('Unsupported rounds to win: '..wins) end
        if stage~=0 then
            local found=false
            for _,id in pairs(main.t_selectableStages or {}) do if tonumber(id)==stage then found=true;break end end
            if not found then return reject('Arena is not selectable: '..stage) end
        end
        local teams={{},{}};local count=team=='single' and 1 or 2
        for side,raw in ipairs({left,right}) do
            local ids=bopHomeSplit(raw,',')
            if #ids~=count then return reject('Incorrect number of fighters on side '..side) end
            for _,v in ipairs(ids) do
                local id=bopHomeInt(v)
                if not known(id) then return reject('Unknown fighter reference on side '..side..': '..v) end
                teams[side][#teams[side]+1]=id
            end
        end
        for side,pal in ipairs({pa,pb}) do
            if pal~=0 then
                local data=start.f_getCharData(teams[side][1])
                local found=false
                for _,v in pairs(data and data.pal or {}) do if tonumber(v)==pal then found=true;break end end
                if not found then return reject('Palette '..pal..' is unavailable on side '..side) end
            end
        end
        rules={team=team,teams=teams,stage=stage,timer=timer,wins=wins,pals={pa,pb}}
    else
        if #f~=1 then return reject('Unknown match command') end
        key=cmd
    end
    if rules then
        if key~='watch' and key~='training' and key~='freebattle' then return reject('Unknown battle mode: '..tostring(key)) end
        rules.mode=key
        -- Match validation is independent of a screenpack's displayed menu items.
        if rules.team=='single' then return 0,key,rules end
    elseif key~='randomtest' and key~='options' then return reject('Unknown arena action: '..tostring(key)) end
    for i,v in ipairs(t or {}) do
        if v.itemname==key and type(main.t_itemname[key])=='function' then return i,key,rules end
    end
    return reject('Native menu action is unavailable: '..tostring(key))
end
local function bopHomeInitializer(key,t)
    -- Use the genuine native setup callback when present. Some screenpacks do
    -- not expose this mode as a direct title entry, even though its handler exists.
    return function()
        local handler=main.t_itemname and main.t_itemname[key]
        if type(handler)~='function' then
            print('BOP navigation: direct native setup for '..key..' (no menu handler)')
            return
        end
        for i,v in ipairs(t or {}) do
            if v.itemname==key then handler(t,i);return end
        end
        local title=key=='training' and 'Training' or 'Fight'
        handler({{itemname=key,displayname=title,selectname=title}},1)
    end
end
'''.replace('__UNIVERSES__',universes)
    anchor='function main.f_createMenu(tbl, bool_bgreset, bool_main, bool_f1, bool_del)'
    s=once(s,anchor,helper+'\n'+anchor,'V2.9.3 native home bridge')
    start=s.index(anchor);end=s.index('\nfunction main.f_pruneMenu',start);part=s[start:end]
    anchor='local call_item_override = nil'
    part=once(part,anchor,anchor+'''\n        local bopHomeShown,bopHomeFallback=false,false\n        local bopHomeValid={}''','V2.9.3 home lifecycle')
    anchor='''\t\t\telse
\t\t\t\tif bool_main then
\t\t\t\t\tmain.f_demo()'''
    branch=r'''            elseif bool_main and not bopHomeFallback then
                -- Don't run the native menu's demo or navigation behind the touch UI.
                if shutdown() then bopCupUI('homeClose'); return end
                if esc() then esc(false) end
                if not bopHomeShown then
                    local roster
                    roster,bopHomeValid=bopHomeRoster()
                    if bopCupUI('homeOpen',roster)=='ok' then bopHomeShown=true
                    else bopHomeFallback=true; bopCupUI('homeClose') end
                else
                    local cmd=bopCupUI('homePoll')
                    if cmd=='native' or cmd=='cancel' then
                        bopCupUI('homeClose'); bopHomeFallback=true; bopHomeShown=false
                    elseif cmd~='' then
                        local selected,key,rules,reason=bopHomeChoice(cmd,t,bopHomeValid)
                        if selected==0 and rules then
                            print('BOP navigation accepted: '..cmd)
                            bopCupUI('homeClose'); bopHomeShown=false
                            main.f_default()
                            if key~='watch' then rules.initialize=bopHomeInitializer(key,t) end
                            main.menu.f=function() bopHomeRun(function() main.bopWatchSingle(rules) end,key) end
                            fadeOutInit(motif[main.group].fadeout.FadeData)
                        elseif selected then
                            bopCupUI('homeClose'); bopHomeShown=false
                            item=selected
                            main.f_default()
                            main.menu.f=main.t_itemname[key](t,item)
                            if rules and main.menu.f~=nil then
                                main.bopMatchRules=rules
                                main.forceChar[1]=rules.teams[1]; main.forceChar[2]=rules.teams[2]
                                for side=1,2 do
                                    for _,mode in ipairs({'single','simul','tag','turns'}) do main.teamMenu[side][mode]=(mode==rules.team) end
                                    main.selectMenu[side]=true
                                end
                                main.stageMenu=false
                                if rules.timer>0 then main.roundTime=rules.timer end
                                if rules.wins>0 then
                                    for _,mode in ipairs({'single','simul','tag'}) do main.matchWins[mode]={rules.wins,rules.wins} end
                                end
                            end
                            if main.menu.f~=nil then
                                if rules then
                                    local launch=main.menu.f
                                    main.menu.f=function() bopHomeRun(launch,key) end
                                end
                                local doneSnd=motif[main.group].cursor.done.snd[key] or motif[main.group].cursor.done.snd.default
                                sndPlay(motif.Snd,doneSnd[1],doneSnd[2])
                                fadeOutInit(motif[main.group].fadeout.FadeData)
                            elseif rules then
                                bopCupUI('homeRejected','The native team mode did not return a match launcher.'); bopHomeShown=true
                            end
                        else
                            -- Invalid or stale command must never enter a fight.
                            local detail=tostring(reason or 'Invalid match command')..' ['..cmd..']'
                            print('BOP navigation rejected: '..detail)
                            bopCupUI('homeRejected',detail); bopHomeShown=true
                        end
                    end
                end
'''
    part=once(part,anchor,branch+anchor,'V2.9.3 title menu dispatch')
    # Return to the tile menu following any native mode, even after Classic menu use.
    anchor='\t\t\t\tmain.menu.f = nil\n'+ '            elseif bool_main'
    part=once(part,anchor,'\t\t\t\tmain.menu.f = nil\n                main.bopMatchRules=nil; bopHomeShown=false; bopHomeFallback=false\n            elseif bool_main','V2.9.3 return to home')
    p.write_text(s[:start]+part+s[end:])
    start_path=upstream/'engine/external/script/start.lua'
    st=start_path.read_text()
    st=once(st,'function start.f_teamMenu(side, t)', '''function start.f_teamMenu(side, t)
    local rules=main.bopMatchRules
    if rules then
        local p=start.p[side]
        p.teamMode=start.f_stringToTeamMode(rules.team)
        p.numChars=#rules.teams[side]
        p.teamEnd=true
        if #p.t_selCmd==0 then
            table.insert(p.t_selCmd,{cmd=start.f_menuCmd(side),player=start.f_getPlayerNo(side,1),selectState=0})
        end
        return
    end''','V2.9.5 preset team selection')
    st=once(st,'function start.f_setStage(num, assigned)', '''function start.f_setStage(num, assigned)
    local rules=main.bopMatchRules
    if rules and rules.stage>0 then
        num=rules.stage; assigned=true
    elseif not assigned or rules and rules.stage==0 then
        local saved=tonumber(bopCupUI('autoArena',''))
        if saved and saved>0 and main.t_selStages[saved] then num=saved; assigned=true end
    end''','V2.9.5 assigned stage')
    st=once(st,'function start.f_setRounds(roundTime, t_rounds)', '''function start.f_setRounds(roundTime, t_rounds)
    local rules=main.bopMatchRules
    if rules then
        if rules.timer>0 then roundTime=rules.timer end
        if rules.wins>0 then t_rounds={rules.wins,rules.wins} end
    end''','V2.9.5 match rules')
    st=patch_bop_default_palettes(st)
    # Explicit palette picks no longer override the canonical/mirror policy.
    start_path.write_text(st)
    print('Installed responsive home bridge and preserved match options')


# Universal import compiler (schema 1). Existing 29 reviewed profiles remain overrides.
# The registry is populated from the actual installed roster, never guessed from names.
BOP50_KEYS=set()
BOP50_REVIEWED=set(BOP28_PROFILES)|set(BOP41_OVERRIDES)|set(BOP43_ROUTES)|{'mihawk','rayleigh','law','zoro','zoro_d','kaido','whitebeard','sanji','luffy','naruto','sasuke','madara','itachi','minato','guy','obito','kakashi','pain'}


def bop50_sprite_sizes(data):
    if len(data)<64 or data[:12]!=b'ElecbyteSpr\0':raise ValueError('SFF signature')
    sizes={}; ordered={}
    if data[15]==1:
        count,off=struct.unpack_from('<II',data,20)
        if not 0<count<=100000:raise ValueError('SFF1 count')
        for i in range(count):
            if off<32 or off+32>len(data):raise ValueError('SFF1 header')
            nxt,size,x,y,g,n,link=struct.unpack_from('<IIhhHHH',data,off)
            if size:
                if off+32+128>len(data):raise ValueError('PCX header')
                hdr=data[off+32:off+160]
                if hdr[0]!=10: raise ValueError('Unsupported SFF1 image')
                x1,y1,x2,y2=struct.unpack_from('<4H',hdr,4);dim=(x2-x1+1,y2-y1+1)
            else:dim=ordered.get(link)
            ordered[i]=dim;sizes.setdefault((g,n),dim) # first sprite ID wins; do not measure later duplicate payloads
            if i+1<count and nxt<=off:raise ValueError('SFF1 chain')
            off=nxt
    elif data[15]==2:
        off,count=struct.unpack_from('<II',data,36)
        if not 0<count<=100000 or off+28*count>len(data):raise ValueError('SFF2 directory')
        for i in range(count):
            g,n,w,h,x,y,link,fmt,depth,offset,size,pal,flags=struct.unpack_from('<7HBBIIHH',data,off+i*28)
            dim=(w,h) if size and w and h else (ordered.get(link))
            ordered[i]=dim;sizes.setdefault((g,n),dim) # first sprite ID wins; do not measure later duplicate payloads
    else:raise ValueError('Unsupported SFF version')
    return sizes


def bop50_section(raw,name):
    # AIR action IDs are integers: [Begin Action 000] is action 0, not a
    # different animation. Match numeric aliases without changing the assets.
    action=re.fullmatch(r'(?i)Begin Action (\d+)',name)
    pattern=r'Begin[ \t]+Action[ \t]+0*'+str(int(action[1])) if action else re.escape(name)
    m=re.search(r'(?im)^[ \t]*\['+pattern+r'\][^\r\n]*\r?\n',raw)
    if not m:return None
    nxt=SECTION_START.search(raw[m.end():]);end=m.end()+nxt.start() if nxt else len(raw)
    return m.end(),end,raw[m.end():end]


# Measure visible pixels, not transparent sprite storage canvases. Decode only
# the few unique idle frames; do not decode every attack or cinematic sprite.
def bop_idle_visible_heights(data,wanted,boxes=None):
    from PIL import Image
    result={};records=[];indices={}
    if data[15]==1:
        count,off=struct.unpack_from('<II',data,20)
        for i in range(count):
            nxt,size,x,y,g,n,link=struct.unpack_from('<IIhhHHH',data,off)
            records.append((off,size,nxt,link));indices.setdefault((g,n),i)
            off=nxt
        def decode(i):
            off,size,nxt,link=records[i]
            if not size:return None
            raw=data[off+32:nxt or off+32+size];hdr=raw[:128]
            if len(hdr)<128 or hdr[0]!=10 or hdr[3]!=8 or hdr[65]!=1:return None
            x1,y1,x2,y2=struct.unpack_from('<4H',hdr,4);w,h=x2-x1+1,y2-y1+1
            stride=struct.unpack_from('<H',hdr,66)[0]
            if not 0<w<=stride<=8192 or not 0<h<=8192 or stride*h>16*1024**2:return None
            # Legacy SFF PCX frames frequently omit their palette. Decoding
            # indices directly preserves transparency index 0 for shared palettes.
            total=stride*h;pos=128;out=bytearray()
            while len(out)<total and pos<len(raw):
                v=raw[pos];pos+=1;count=1
                if hdr[2]==1 and v>=192:
                    count=v&63
                    if not count or pos>=len(raw):return None
                    v=raw[pos];pos+=1
                if len(out)+count>total:return None
                out.extend(bytes((v,))*count)
            if len(out)!=total:return None
            box=Image.frombytes('L',(stride,h),bytes(out)).crop((0,0,w,h)).getbbox()
            return box
    else:
        so,count,po,pc,lo,ll,to,tl=struct.unpack_from('<8I',data,36)
        for i in range(count):
            g,n,w,h,x,y,link,fmt,depth,off,size,pal,flags=struct.unpack_from('<4H2hHBBIIHH',data,so+28*i)
            records.append((w,h,link,fmt,depth,off,size,flags));indices.setdefault((g,n),i)
        def decode(i):
            w,h,link,fmt,depth,off,size,flags=records[i]
            if not size or not 0<w*h<=16*1024**2:return None
            start=(to if flags&1 else lo)+off
            if start<0 or start+size>len(data):return None
            raw=data[start:start+size]
            if fmt in (10,11,12):
                with Image.open(io.BytesIO(raw[4:])) as im:
                    if im.size!=(w,h):return None
                    im.load()
                    mask=im.point([0]+[255]*255,'L') if im.mode=='P' else im.convert('RGBA').getchannel('A')
            elif fmt == 4 and depth in (5, 8) and w*h <= 1024**2:
                mask = Image.frombytes('L', (w,h), fighter_art()['lz5_pixels'](raw[4:], w*h))
            elif fmt in (0,2,20) and depth==8:
                if fmt==0:pix=raw
                elif fmt==20:pix=zlib.decompress(raw[4:])
                else:
                    pix=bytearray();pos=4
                    while pos<len(raw) and len(pix)<w*h:
                        v=raw[pos];pos+=1
                        if v&0xc0==0x40:
                            if pos>=len(raw):return None
                            pix.extend(bytes((raw[pos],))*(v&0x3f));pos+=1
                        else:pix.append(v)
                if len(pix)!=w*h:return None
                mask=Image.frombytes('L',(w,h),bytes(pix))
            else:return None # RLE5: use authored body collision evidence.
            box=mask.getbbox()
            return box
    for key in wanted:
        i=indices.get(key);seen=set()
        while i is not None and 0<=i<len(records) and i not in seen:
            seen.add(i)
            record=records[i]
            size=record[1] if data[15]==1 else record[6]
            if size:
                try:box=decode(i)
                except (OSError,ValueError,IndexError,struct.error,zlib.error):box=None
                if box and box[3]-box[1]>=4:
                    result[key]=box[3]-box[1]
                    if boxes is not None:boxes[key]=box
                break
            i=record[3] if data[15]==1 else record[2]
    return result


def bop_idle_body_height(boxes):
    # Clsn2 often splits the head, torso and legs across several rectangles.
    # Merge touching vertical spans, ignoring detached aura/effect boxes.
    spans=[]
    for top,bottom in sorted(boxes):
        if spans and top<=spans[-1][1]+1:
            spans[-1]=(spans[-1][0],max(bottom,spans[-1][1]))
        else:spans.append((top,bottom))
    return max((b-a for a,b in spans if 8<=b-a<=8192),default=None)


def bop_idle_box(line):
    header,_,coordinates=line.partition('=')
    if not re.fullmatch(r'(?i)clsn2\s*\[\s*\d+\s*\]',header.strip()):
        return None
    values=[value.strip() for value in coordinates.split(',')]
    if len(values)!=4 or not all(re.fullmatch(r'-?\d+',v) for v in values):
        return None
    return tuple(sorted((int(values[1]),int(values[3]))))


# One standing height in the engine's 320-wide coordinate space. The first
# measurement includes the entire silhouette. For these particular idle poses
# the second is the measured hair/hat-to-sole span in source pixels. Check the
# sprite group and median on import so replacement art needs a fresh review.
BOP_REFERENCE_HEIGHT = 76.0
BOP_IDLE_LANDMARKS = {
    # fighter: (group, silhouette, body)
    'aizen': (2, 75, 61),                 # wings
    'arlong': (0, 94, 76),               # saw handle
    'captain_morgan': (0, 67, 58),       # axe
    'kisame_frak20': (0, 72, 61),        # sword
    'mihawk': (0, 72, 64),               # sword
    'nnoitra': (2, 128, 78),             # crescent blades
    'obito': (2000, 83, 72),             # floating orbs
    'sengoku': (0, 89, 77),              # bird
    'tenjiro': (0, 48.5, 40.5),          # pole
    'whitebeard': (1, 110.5, 89),        # polearm
    'whitebeard_prime': (1, 110.5, 91),  # polearm
    'zabuza_vovan': (0, 59, 56),         # sword
}


def bop_idle_y_scale(line):
    fields = line.split(',')
    if len(fields) < 9 or not fields[8].strip():
        return 1.0
    scale = abs(float(fields[8]))
    if not math.isfinite(scale):
        raise ValueError('Non-finite idle frame scale')
    return scale


def bop_idle_frames(body):
    default=[];local=None;active=None;remaining=0
    for line in body.splitlines():
        line=line.split(';',1)[0].strip()
        decl=re.fullmatch(r'(?i)clsn2(default)?\s*:\s*(\d+)',line)
        if decl:
            active=[];remaining=int(decl[2])
            if decl[1]:default=active
            else:local=active
            continue
        if remaining and (box:=bop_idle_box(line)):
            active.append(box)
            remaining-=1
        frame=re.match(r'^(-?\d+)\s*,\s*(-?\d+)\s*,\s*-?\d+\s*,\s*-?\d+\s*,\s*-?\d+',line)
        if frame:
            key = int(frame[1]), int(frame[2])
            yield key, bop_idle_body_height(default if local is None else local), bop_idle_y_scale(line)
            local=None;remaining=0


def bop_idle_measurements(keys,sizes,visible_heights,visible):
    frames=[];canvases=[];sources={'pixels':0,'body':0,'canvas':0};disagreements=0
    for key,body,scale in keys:
        canvas=sizes[key][1];canvases.append(canvas * scale)
        height=visible_heights.get(key)
        if height is not None and height<=canvas:
            sources['pixels']+=1
            if body and abs(body-height)>.25*height:disagreements+=1
        elif visible and body and .35*canvas<=body<=1.15*canvas:
            height=body;sources['body']+=1
        else:
            height=canvas;sources['canvas']+=1
        frames.append(height)
    return frames,canvases,sources,disagreements


def bop_standing_height(name, keys, heights):
    from statistics import median
    silhouette = median(heights)
    landmark = BOP_IDLE_LANDMARKS.get(name)
    trim = 0
    if landmark:
        group, expected, body = landmark
        if silhouette != expected or any(key[0] != group for key, _, _ in keys):
            raise ValueError(f'{name}: review standing landmarks for changed idle art')
        trim = expected - body
    # A breathing cycle may reuse a single sprite with different AIR scales.
    # Take the median of the actual poses, then scale the fighter only once.
    return median((h - trim) * scale for h, (_, _, scale) in zip(heights, keys))


def bop50_scalar_scale(key, field, value):
    # Reviewed source typo in The Last Sasuke: both scalar fields contain
    # an extra comma-separated 7. Retain the authored leading 0.7 scale.
    if key == 'sasuke_the_last_vegetto' and field in ('xscale', 'yscale') and value == '.7,7':
        value = '0.7'
    try:
        scale = float(value)
    except ValueError as exc:
        raise ValueError(f'{key}: invalid {field}={value!r}') from exc
    if not 0.01 <= scale <= 10:
        raise ValueError(f'{key}: unsafe {field}={value!r}')
    return scale


@lru_cache(maxsize=1)
def fighter_art():
    # Navigation workers ship only this module. Load the compiler at build time.
    import runpy
    return runpy.run_path(str(Path(__file__).with_name('fighter_art.py')))


def sample_costume(d, refs, data, wanted):
    try:
        palette = None
        if data[15] == 1 and refs.get('pal1'):
            source = bop27_path(d, refs['pal1'])
            if source.stat().st_size == 768:
                palette = source.read_bytes()
        image = bop27_portrait(data, wanted, palette)
        return fighter_art()['palette_metrics'](image)
    except (ValueError, IndexError, OSError, struct.error, zlib.error) as exc:
        # Linked-only idle frames can still be profiled from measured dimensions.
        print('Fighter art sample unavailable:', d.name, str(exc), flush=True)
        return None


def bop50_measure(d,refs,visible=True,details=None):
    import statistics
    data=bop27_path(d,refs['sprite']).read_bytes();sizes=bop50_sprite_sizes(data)
    air=bop27_path(d,refs['anim']).read_text(encoding='latin1')
    idle=bop50_section(air,'Begin Action 0')
    if not idle:raise ValueError(f'{d.name}: no idle AIR action 0 in {refs["anim"]}')
    keys = [(key, body, scale) for key, body, scale in bop_idle_frames(idle[2])
            if scale and key in sizes and 4 <= sizes[key][1] <= 8192]
    # Blackbeard interleaves a lengthy crouching taunt (191) with his stand.
    if d.name == 'blackbeard_kuro':
        keys = [frame for frame in keys if frame[0][0] != 191]
    boxes = {}
    visible_heights=bop_idle_visible_heights(data,{key for key,_,_ in keys},boxes) if visible else {}
    frames,canvases,sources,disagreements=bop_idle_measurements(keys,sizes,visible_heights,visible)
    if not frames:raise ValueError(f'{d.name}: idle sprites unresolved in {refs["anim"]}')
    p=bop27_path(d,refs['cns']);raw=p.read_text(encoding='latin1');sec=bop50_section(raw,'size')
    if not sec:raise ValueError('No CNS Size section')
    def scale(k):
        return bop50_scalar_scale(d.name, k, _bop25_field(sec[2],k) or '1')
    sx,sy=scale('xscale'),scale('yscale')
    definition=(d/(d.name+'.def')).read_text(encoding='latin1');info=bop50_section(definition,'info')
    coord=_bop25_field(info[2],'localcoord') if info else ''
    width=float(coord.split(',')[0]) if coord else 320.
    if not 80<=width<=4096:raise ValueError('Unsupported localcoord')
    standing = bop_standing_height(d.name, keys, frames) if visible else statistics.median(canvases)
    h = standing * sy * 320 / width
    if details is not None:
        wanted = {key for key, _, _ in keys if math.prod(sizes[key]) <= 4 * 1024**2}
        sample = sample_costume(d, refs, data, wanted) if wanted else None
        actions = fighter_art()['measure_actions'](
            d.name, air, sizes, boxes, lambda pairs: bop_idle_visible_heights(data, pairs, boxes))
        details['art'] = dict(height=statistics.median(frames), sprites=len(sizes),
                              format=data[15], sample=sample, **actions)
        if (Path(__file__).parent/'engine/motion'/d.name/'atlas.json').is_file():
            details['art']['sourceDigest'] = hashlib.sha256(data).hexdigest()
        details.update(heightSources=sources,bodyDisagreements=disagreements,standingPixels=standing,
                       canvasHeight320=round(statistics.median(canvases)*sy*320/width,2))
    return p,raw,sec,sx,sy,h,len(frames)


def bop50_scale(d,refs,target,exact=False):
    details={}
    p,raw,sec,sx,sy,h,frames=bop50_measure(d,refs,details=details)
    # Never squash a fighter's aspect ratio. Keep sensible existing proportions;
    # extreme outliers are flagged for review rather than arbitrarily multiplied.
    ratio = target / h if exact or not target * .85 <= h <= target * 1.15 else 1.0
    if not .20<=ratio<=3.:raise ValueError(f'{d.name}: idle height {h:.1f} requires unsupported {ratio:.2f}x scale')
    repaired_scale = d.name == 'sasuke_the_last_vegetto' and any(_bop25_field(sec[2], field) == '.7,7' for field in ('xscale', 'yscale'))
    if ratio!=1 or repaired_scale:
        body=_bop25_set(_bop25_set(sec[2],'xscale',f'{sx*ratio:.5f}'),'yscale',f'{sy*ratio:.5f}')
        # Engine reads head/mid/draw anchors as world coordinates; unlike AIR
        # collision boxes it does not multiply these by CNS sprite scale.
        for field in ('head.pos','mid.pos','draw.offset'):
            old=_bop25_field(body,field);new=bopscale_pair(old,ratio)
            if new is not None:body=_bop25_set(body,field,new)
        p.write_bytes((raw[:sec[0]]+body+raw[sec[1]:]).encode('latin1'))
    # Re-read the actual serialized CNS scale, including rounding and defaults.
    written = bop50_section(p.read_text(encoding='latin1'), 'size')[2]
    written_y = bop50_scalar_scale(d.name, 'yscale', _bop25_field(written, 'yscale') or '1')
    after = h * written_y / sy
    if exact and not math.isclose(after, target, abs_tol=.01):
        raise ValueError(f'{d.name}: written height {after:.3f} misses reference {target:.3f}')
    return {**details,'idleHeight320':round(h,2),'target':round(target,2),'after':round(after,2),'factor':round(ratio,5),'idleFrames':frames,'originalScale':[sx,sy],'newScale':[round(sx*ratio,5),round(sy*ratio,5)]}


BOP50_TEST = re.compile(
    r'(?:pos [xy]|vel [xy]|statetype|movetype|stateno|power|life|f?var\(\d+\)|ctrl)'
    r'(?:\s*[!<>=]+\s*(?:-?\d+(?:\.\d+)?|[SCAHIL]))?', re.IGNORECASE
)


def bop50_predicate(term):
    # Grouping may span terms. Leave the native expression unchanged.
    term = term.strip().removeprefix('(').lstrip()
    return bool(BOP50_TEST.fullmatch(term) or BOP50_TEST.fullmatch(term.removesuffix(')').rstrip()))


def bop50_split(b,states):
    # Split only the two literal branch targets, without backtracking across predicates.
    value = _bop25_field(b, 'value')
    call = re.fullmatch(r'(?is)(?:ifelse|cond)\((.*)\)', value)
    if not call:
        return None
    fields = [field.strip() for field in call[1].rsplit(',', 2)]
    if len(fields) != 3 or not all(x.isdecimal() and len(x) <= 10 for x in fields[1:]):
        return None
    expr = fields[0]
    a, z = map(int, fields[1:])
    if a == z or a not in states or z not in states:
        return None
    if not all(bop50_predicate(term) for term in re.split(r'&&|\|\|', expr)):
        return None
    return [_bop25_gate(_bop25_set(b,'value',str(a)),'('+expr+')'),_bop25_gate(_bop25_set(b,'value',str(z)),'!('+expr+')')]


def bop50_literals(b):
    out=[];v=_bop25_field(b,'v');val=_bop25_field(b,'value')
    if v.isdigit() and re.fullmatch(r'-?\d+',val):out.append((int(v),int(val)))
    out.extend((int(x),int(y)) for x,y in re.findall(r'(?im)^\s*var\(\s*(\d+)\s*\)\s*=\s*(-?\d+)\s*(?:;[^\r\n]*)?$',b))
    return [(x,y) for x,y in out if 0<=x<60]


def bop50_source_features(files):
    flags=set();forms=set();write_routes={};reads=set();labels={}
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_text(encoding='latin1')):
            if k!='state' or n is None:continue
            t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value');txt=' '.join(x for _,x in bop28_triggers(b))
            if n<0 and t=='varset' and re.search(r'(?i)command\s*=\s*"ai(?:[ _-]*\d+|[ _-]+(?:on|start|activate))"',txt):flags.update(x for x,y in bop50_literals(b) if y==1)
            if n>=200 and t=='varset':write_routes.setdefault(n,set()).update((x,y) for x,y in bop50_literals(b) if y>0)
            if n<0 and t in ('changestate','selfstate') and v.isdigit():
                reads.update((int(x),int(y)) for x,y in re.findall(r'(?i)\bvar\(\s*(\d+)\s*\)\s*=\s*(\d+)(?!\d)',txt))
                labels.setdefault(int(v),[]).append(h+' '+txt)
    for n,pairs in write_routes.items():
        if re.search(r'(?i)transform|awakening|haki|mode|forma|henshin|ascen|evolu',' '.join(labels.get(n,[]))):forms.update(pairs&reads)
    return flags,forms


def bop50_normalize(d,files,ratio=1.):
    states={n for p in files for _,_,n,k,h,b in _bop25_blocks(p.read_text(encoding='latin1')) if k=='statedef' and n is not None}
    if 0 not in states and bop27_def(d).get('stcommon','').casefold() not in ('common1.cns','common1.cns.zss'):raise ValueError(d.name+': missing idle state and stock common state reference')
    r={'conditionalDispatchers':0,'counterSelfState':0,'ownerGuards':0,'audioGuards':0,'duplicateAudio':0,'legacyAIGates':0,'formReleaseGuards':0,'paletteGuards':0,'spacingGuards':0,'warnings':[]}
    legacy,forms=bop50_source_features(files);r['legacyAIFlags']=sorted(legacy);r['formVariables']=[list(x) for x in sorted(forms)]
    normal_states=set();complex_states=set()
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_text(encoding='latin1')):
            if k!='state' or n is None or n<200:continue
            t=_bop25_field(b,'type').lower()
            if t=='hitdef' and re.search(r'(?i),\s*NA\b',_bop25_field(b,'attr')):normal_states.add(n)
            if t in ('helper','projectile','targetbind','targetstate','superpause'):complex_states.add(n)
    normal_states-=complex_states
    # Find exact shared release predicates from actual persistent form resets.
    releases=set()
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_text(encoding='latin1')):
            if k!='state' or n not in (-1,-2,-3) or _bop25_field(b,'type').lower()!='varset':continue
            tr=bop28_triggers(b);txt=' '.join(x for _,x in tr)
            if not re.search(r'(?i)command\s*!=\s*"hold[^"]*"',txt):continue
            for var,val in forms:
                if (var,0) in bop50_literals(b) and any(re.fullmatch(r'(?i)var\(\s*'+str(var)+r'\s*\)\s*=\s*'+str(val),x) for g,x in tr if g=='triggerall'):
                    releases.add(tuple(tr))
    insertion=None
    for p in files:
        raw=p.read_bytes().decode('latin1');parts=[];pos=0;prev=None
        for a,z,n,k,h,b in _bop25_blocks(raw):
            parts.append(raw[pos:a]);pos=z
            if k=='statedef':
                prev=None
                if n==-2 and insertion is None:insertion=p
            if k!='state':parts.append(h+b);prev=None;continue
            t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value');tr=bop28_triggers(b);txt=' '.join(x for _,x in tr)
            if n in (-1,-2,-3) and t in ('changestate','selfstate') and legacy:
                def ai_gate(m):
                    var=int(m[2]);op=m[3];val=int(m[4]);raw=m[0]
                    if var not in legacy:return raw
                    if (op,val) in (('=',1),('>',0),('>=',1)):
                        r['legacyAIGates']+=1;return m[1]+'AILevel > 0'
                    if (op,val) in (('=',0),('!=',1),('<',1)) and re.search(r'(?i)\bcommand\b',txt):
                        r['legacyAIGates']+=1;return m[1]+'AILevel = 0'
                    return raw
                b=re.sub(r'(?im)^([ \t]*trigger(?:all|\d+)[ \t]*=[ \t]*)var\(\s*(\d+)\s*\)\s*(>=|!=|=|>|<)\s*(\d+)(?=\s*(?:;|$))',ai_gate,b)
                tr=bop28_triggers(b);txt=' '.join(x for _,x in tr)
            if n in (-1,-2,-3) and t in ('varset','palfx','playsnd') and tuple(tr) in releases:
                # A CPU does not hold human buttons. Keep the same release conditions
                # for reset and accompanying sound/FX, never write the form flag ourselves.
                b,count=re.subn(r'(?im)^([ \t]*trigger\d+\s*=\s*)(command\s*!=\s*"hold[^"]*")(?=\s*(?:;|$))',r'\1AILevel = 0 && \2',b)
                if count:
                    r['formReleaseGuards']+=count
                    tr=bop28_triggers(b);txt=' '.join(x for _,x in tr)
                    # Native non-input exits remain intact. If none, add a bounded CPU exit
                    # only for this explicit hold-to-maintain form reset and matching FX.
                    if not any(g!='triggerall' and not re.search(r'(?i)\bcommand\b',x) for g,x in tr):
                        i=max([int(g[7:]) for g,x in tr if g!='triggerall'],default=0)+1
                        b=b.rstrip()+f'\ntrigger{i} = AILevel > 0 && Ctrl && MoveType = I && (Power <= 0 || Map(bop41_age) >= 900)\n\n'
            if n in (-1,-2,-3) and t in ('changestate','selfstate') and re.search(r'(?i)\b(?:ailevel|command)\b',txt):
                hit=any(re.fullmatch(r'(?i)movetype\s*=\s*H',x.strip()) for g,x in tr if g=='triggerall') or (bool([x for g,x in tr if g!='triggerall']) and all(any(re.fullmatch(r'(?i)movetype\s*=\s*H',x.strip()) for g,x in tr if g==group) for group in {g for g,x in tr if g!='triggerall'}))
                if t=='changestate' and hit and v.isdigit() and int(v) in states:
                    b=_bop25_set(b,'type','SelfState');r['counterSelfState']+=1
                elif t=='changestate':
                    b=_bop25_gate(b,'!AILevel || IsHelper || Map(bop33_own) > 0');r['ownerGuards']+=1
                if v.isdigit() and int(v) in normal_states and abs(ratio-1)>.15 and AI_LEVEL_TOKEN.search(txt):
                    def adjust_distance(m):
                        x=int(m[2]);return m[1]+str(max(8,round(x*ratio))) if 8<=x<=100 else m[0]
                    b,count=re.subn(r'(?i)(\bp2bodydist\s*x\s*(?:<=|<)\s*)(\d+)(?![\d.])',adjust_distance,b);r['spacingGuards']+=count
                if ':=' not in txt and (split:=bop50_split(b,states)):
                    parts.append(h+split[0]+'\n'+h+split[1]);r['conditionalDispatchers']+=1;continue
                if not v.isdigit() and re.match(r'(?i)(ifelse|cond)\(',v):r['warnings'].append(f'{p.name}: unresolved dispatcher {v}')
            if t=='playsnd':
                sig=(n,re.sub(r'(?m);[^\n]*','',b).strip())
                if sig==prev and ':=' not in b and not re.search(r'(?i)\brandom\b',b):
                    r['duplicateAudio']+=1;continue
                prev=sig
                if n in (-1,-2,-3) and not re.search(r'(?i)\b(?:time|animelem(?:time|no)?|gametime|random|movehit|movecontact|map)\b',txt) and re.fullmatch(r'(?i)s?\s*\d+\s*,\s*\d+',v):
                    if _bop25_field(b,'loop') not in ('','0'):
                        r['warnings'].append(f'{p.name}: persistent loop sound {v}')
                    else:
                        # Preserve an explicitly authored channel; otherwise bound voice count.
                        if _bop25_field(b,'channel') in ('','-1'):b=_bop25_set(b,'channel','7')
                        b=_bop25_set(b,'lowpriority','1')
                        vol=_bop25_field(b,'volume')
                        if vol.isdigit() and int(vol)>100:b=_bop25_set(b,'volume','0')
                        # Avoid repetitive per-tick non-random sound events. The cooldown is
                        # state-local data, not a forced game state or a change to sound assets.
                        if not re.search(r'(?i):=|\brandom\b',txt):
                            mapkey='bop50_snd_'+hashlib.sha256((p.name+str(a)).encode()).hexdigest()[:12]
                            b=_bop25_gate(b,'GameTime >= Map('+mapkey+')')
                            stamp='\n[State '+str(n)+', BOP50 sound throttle]\ntype = MapSet\n'+''.join(g+' = '+x+'\n' for g,x in bop28_triggers(b))+'map = "'+mapkey+'"\nvalue = GameTime + 45\nignorehitpause = '+(_bop25_field(b,'ignorehitpause') or '0')+'\n\n'
                            parts.append(h+b+stamp);r['audioGuards']+=1;continue
                        r['audioGuards']+=1
            else:prev=None
            if n in (-1,-2,-3) and t in ('palfx','allpalfx') and not re.search(r'(?i)\b(?:time|animelem|gametime)\b',txt) and (_bop25_field(b,'invertall')=='1' or '-' in _bop25_field(b,'mul')):
                known_form=any(re.search(r'(?i)\bvar\(\s*'+str(x)+r'\s*\)\s*=\s*'+str(y)+r'(?!\d)',txt) for x,y in forms)
                if known_form and t=='palfx':
                    for field,value in [('add','25,25,35'),('mul','256,256,256'),('sinadd','0,0,0,1'),('invertall','0'),('color','256')]:b=_bop25_set(b,field,value)
                    r['paletteGuards']+=1
                else:r['warnings'].append(f'{p.name}: persistent palette effect requires visual review')
            parts.append(h+b)
        parts.append(raw[pos:]);out=''.join(parts)
        if out!=raw:p.write_bytes(out.encode('latin1'))
    if insertion is None:
        # CMD is always loaded. A new negative state does not invent positive states.
        insertion=bop27_path(d,bop27_def(d)['cmd']);raw=insertion.read_bytes().decode('latin1');insertion.write_bytes((raw+'\n[Statedef -2]\n').encode('latin1'));r['createdMinus2']=True
    raw=insertion.read_bytes().decode('latin1');anchor=re.search(r'(?im)^[ \t]*\[statedef\s+-2[ \t]*\][^\r\n]*\r?\n',raw)
    if not anchor:raise ValueError(d.name+': no recovery insertion')
    insertion.write_bytes((raw[:anchor.end()]+BOP44_RECOVERY+raw[anchor.end():]).encode('latin1'))
    r['warnings']=sorted(set(r['warnings']));return r




BOP_ROSTER_HP=4000
BOP_GAROU_HIT_FIXTURE='\ntype = HitDef\nattr = S, SA\ndamage = 400, 70\n'


def bop4000_health(upstream):
    # Last character-stat pass: imported packs and previously reviewed fighters
    # use one absolute maximum, not an additional multiplicative life bonus.
    roster=set(bop27_roster(upstream/'content/data/select.def'))-{'randomselect','training'}
    report={}
    for d in bop30_playable_dirs(upstream):
        refs=bop27_def(d)
        if not refs or not refs.get('cns'):raise ValueError(d.name+': missing roster CNS')
        p=bop27_path(d,refs['cns'])
        report[d.name.casefold()]=bop27_data(p,{'life':BOP_ROSTER_HP})
        section=bop50_section(p.read_bytes().decode('latin1'),'Data')
        if not section or _bop25_field(section[2],'life')!=str(BOP_ROSTER_HP):
            raise ValueError(d.name+': roster HP normalization failed')
    if not report or roster!=set(report):
        raise ValueError('Roster HP coverage mismatch: '+str(sorted(roster^set(report))))
    print('Uniform roster health:',json.dumps(report),flush=True)
    return report


def bop4000_selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);chars=root/'content/chars';data=root/BOP_CONTENT_DATA
        data.mkdir(parents=True)
        (data/'select.def').write_text('[Characters]\na/a.def\nb/b.def\nrandomselect\ntraining/training.def\n')
        for key,life in [('a',1500),('b',2100),('training',1000)]:
            d=chars/key;d.mkdir(parents=True)
            (d/(key+'.def')).write_text('[Files]\ncns = stats.cns\n')
            (d/'stats.cns').write_text('[Data]\nlife = '+str(life)+'\nattack = 100\n')
        assert set(bop4000_health(root))=={'a','b'}
        assert '[Data]\nlife = 4000\nattack = 100' in (chars/'a/stats.cns').read_text()
        assert 'life = 1000' in (chars/'training/stats.cns').read_text()
        assert bop4000_health(root)['b']['life']==[4000,4000]


# Build 244: 386 + 383 sampled HP loss around Cosmic-mode follow-up;
# 252 around 210/415; 221 around 380/430; 159 around 1300/410.
# Samples are correlation, not proof of individual attack damage.
def bopgarou_burst_state(n):
    return n is not None and (210<=n<=219 or 380<=n<=439 or 1300<=n<=1399 or n==3001 or 11200<=n<=11499)


BOP_GAROU_ROUTE_FIELDS = {
    'helper': 'stateno',
    'hitdef': 'p2stateno',
    'projectile': 'p2stateno',
    'reversaldef': 'p2stateno',
    'targetstate': 'value',
    'changestate': 'value',
    'selfstate': 'value',
}


def bopgarou_route_destination(n,k,b):
    if k!='state' or n is None or n<200:
        return None
    t=_bop25_field(b,'type').lower()
    field=BOP_GAROU_ROUTE_FIELDS.get(t)
    if not field:
        return None
    v=_bop25_field(b,field)
    if not v.isdigit():
        return None
    dest=int(v)
    if dest<200 or 5000<=dest<=5999:
        return None
    if t in ('changestate','selfstate') and dest//100!=n//100:
        return None
    return dest


def bopgarou_burst_routes(files):
    # Include literal attack-spawned helpers and victim states, plus local
    # continuation states. Never walk the generic idle/hit/AI dispatcher graph.
    edges={}
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')):
            dest=bopgarou_route_destination(n,k,b)
            if dest is not None:
                edges.setdefault(n,set()).add(dest)
    found={n for n in edges if bopgarou_burst_state(n)}
    for _ in range(4):
        found|={dest for n in found for dest in edges.get(n,())}
    return found


def bopgarou_burst_selftest():
    assert bopgarou_burst_state(11300) and bopgarou_burst_state(415) and not bopgarou_burst_state(2500)
    assert bopgarou_route_destination(11300,'state','\ntype = Helper\nstateno = 1600\n')==1600
    assert bopgarou_route_destination(11300,'state','\ntype = ChangeState\nvalue = 1600\n') is None
    assert bopgarou_route_destination(11300,'state','\ntype = ChangeState\nvalue = 11301\n')==11301
    assert bopgarou_route_destination(11300,'state','\ntype = TargetState\nvalue = 5050\n') is None
    r={}
    b=bopgarou_controller(11300,'state',BOP_GAROU_HIT_FIXTURE,r)
    assert _bop25_field(b,'damage')=='30, 4'
    b=bopgarou_controller(1301,'state','\ntype = TargetLifeAdd\nvalue = -900\n',r)
    assert _bop25_field(b,'value')=='-35'
    b=bopgarou_controller(1400,'state',BOP_GAROU_HIT_FIXTURE,r,{1400})
    assert _bop25_field(b,'damage')=='30, 4'


def bopgarou_damage_parts(value):
    # Top-level commas separate hit/chip except CNS redirection commas.
    parts=[];start=0;depth=0
    for i,ch in enumerate(value):
        if ch in '([':depth+=1
        elif ch in ')]':depth-=1
        elif ch==',' and depth==0:
            left=value[start:i].strip()
            if re.search(r'(?i)\b(?:root|parent|partner|enemynear|enemy|target|playerid|helper|p2)(?:\s*\([^()]*\))?\s*$',left):continue
            parts.append(left);start=i+1
    return parts+[value[start:].strip()]


def bopgarou_scaled(value,factor,cap):
    if re.fullmatch(r'-?\d+',value):
        n=int(value)
        return str(min(cap,max(1,round(n*factor)))) if n>0 else value
    if ':=' in value:raise ValueError('Garou damage expression has side effects: '+value)
    expr='floor(('+value+') * '+str(factor)+')'
    if re.search(r'(?i)\brandom\b',value):return expr
    return 'ifelse(('+expr+') > '+str(cap)+', '+str(cap)+', '+expr+')'


# Exact V3 balance parameters: (damage scale, per-controller cap).
BOP_GAROU_HIT_LIMITS = {
    (False,False): (.55,52),
    (False,True): (.48,85),
    (True,False): (.30,30),
    (True,True): (.26,45),
}


def bopgarou_mark(report,key):
    report[key]=report.get(key,0)+1


def bopgarou_hit_damage(n,b,burst,report):
    damage=_bop25_field(b,'damage')
    if not damage:
        return b
    parts=bopgarou_damage_parts(damage)
    if len(parts) not in (1,2) or any(not p for p in parts):
        raise ValueError('Garou damage expression needs review: '+damage)
    hyper=bool(re.search(r'(?i),\s*H[APT]\b',_bop25_field(b,'attr'))) or n in (2300,2400,2500)
    factor,cap=BOP_GAROU_HIT_LIMITS[burst,hyper]
    result=[bopgarou_scaled(parts[0],factor,cap)]
    if len(parts)==2:
        result.append(bopgarou_scaled(parts[1],.3 if burst else .5,4 if burst else 8))
    if burst:
        bopgarou_mark(report,'burstHitDamage')
    bopgarou_mark(report,'hitDamage')
    return _bop25_set(b,'damage',', '.join(result))


def bopgarou_hit_controller(n,b,burst,report):
    b=bopgarou_hit_damage(n,b,burst,report)
    fall=_bop25_field(b,'fall.damage')
    if fall:
        b=_bop25_set(b,'fall.damage',bopgarou_scaled(fall,.3 if burst else .5,15 if burst else 30))
        bopgarou_mark(report,'fallDamage')
    return b


def bopgarou_direct_cap(n,burst):
    if n is None or n<0:
        return 3
    return 35 if burst else 70


def bopgarou_literal_life(n,b,v,burst,report):
    amount=int(v[1:])
    if amount==0:
        return b
    cap=bopgarou_direct_cap(n,burst)
    factor=.22 if burst else .4
    b=_bop25_set(b,'value',str(-min(cap,max(1,round(amount*factor)))))
    if n is not None and n>=0 and amount>=15:
        b=_bop25_set(b,'persistent','0')
    bopgarou_mark(report,'directDamage')
    return b


def bopgarou_dynamic_life(n,b,v,burst,report):
    expr='ceil(('+v+') * '+('0.22' if burst else '0.4')+')'
    cap=bopgarou_direct_cap(n,burst)
    if re.search(r'(?i)\brandom\b',v):
        result=expr
    else:
        result='ifelse(('+expr+') < -'+str(cap)+', -'+str(cap)+', '+expr+')'
    b=_bop25_set(b,'value',result)
    if n is not None and n>=0:
        b=_bop25_set(b,'persistent','0')
    bopgarou_mark(report,'dynamicDirectDamage')
    return b


def bopgarou_life_controller(n,b,t,v,burst,report):
    if re.fullmatch(r'-\d+',v):
        return bopgarou_literal_life(n,b,v,burst,report)
    if v.startswith('-') and ':=' not in v:
        return bopgarou_dynamic_life(n,b,v,burst,report)
    if t=='lifeadd' and re.fullmatch(r'\d+',v) and int(v)>0 and n in (-1,-2,-3):
        bopgarou_mark(report,'passiveHealing')
        return _bop25_set(b,'type','Null')
    if t=='targetlifeadd' and not re.fullmatch(r'\d+',v):
        report.setdefault('unreviewed',[]).append([n,t,v])
    return b


def bopgarou_controller(n,k,b,report,burst_routes=()):
    if k!='state':
        return b
    t=_bop25_field(b,'type').lower()
    v=_bop25_field(b,'value')
    burst=bopgarou_burst_state(n) or n in burst_routes
    if t in ('hitdef','projectile'):
        return bopgarou_hit_controller(n,b,burst,report)
    if t in ('attackmulset','defencemulset','defensemulset') and v:
        # Bound form bonuses rather than removing transformation routes.
        value='ifelse(Var(2) = 1, 1.05, 0.95)' if t=='attackmulset' else '1.0'
        bopgarou_mark(report,'multipliers')
        return _bop25_set(b,'value',value)
    if t in ('targetlifeadd','lifeadd') and v:
        return bopgarou_life_controller(n,b,t,v,burst,report)
    return b


def bopgarou_balance(d,files):
    routes=bopgarou_burst_routes(files)
    report={'burstRoutes':sorted(routes)}
    for p in files:
        _bop25_modify(p,lambda n,k,h,b:bopgarou_controller(n,k,b,report,routes))
    if not report.get('hitDamage'):
        raise ValueError('Garou damage balance found no attack controllers')
    print('Garou damage audit:',json.dumps(report),flush=True)
    return report


def bopgarou_selftest():
    assert bopgarou_damage_parts('ifelse(var(2),200,100), 20')==['ifelse(var(2),200,100)','20']
    assert bopgarou_damage_parts('enemy, LifeMax/2, 40')==['enemy, LifeMax/2','40']
    r={}
    b=bopgarou_controller(1400,'state',BOP_GAROU_HIT_FIXTURE,r)
    assert _bop25_field(b,'damage')=='52, 8'
    b=bopgarou_controller(2400,'state','\ntype = Projectile\nattr = S, HP\ndamage = 400, 70\n',r)
    assert _bop25_field(b,'damage')=='85, 8'
    b=bopgarou_controller(435,'state','\ntype = TargetLifeAdd\nvalue = -900\n',r)
    assert _bop25_field(b,'value')=='-35' and _bop25_field(b,'persistent')=='0'
    b=bopgarou_controller(-2,'state','\ntype = LifeAdd\nvalue = 10\n',r)
    assert _bop25_field(b,'type')=='Null'
    print('Garou damage balance regression passed',flush=True)


# Source-reviewed Dragon Ball transformations from the immutable v1 release.
# Each tuple is (persistent root variable, resulting value, native activation helper).
# The helper and native form gates remain authoritative; never set the form flag here.
BOP_DB_FORMS={
    'goku_dbs':{700:(2,1,760),800:(2,2,860),900:(2,3,960),1900:(2,4,1960),1901:(2,5,1962),1903:(2,6,1964),1906:(2,7,1966)},
    'gohan':{700:(2,1,720),800:(2,2,820),900:(2,3,920),1900:(2,4,1920)},
    'vegeta':{700:(2,1,760),800:(2,2,860),1900:(2,4,1960),1800:(2,5,1860),1700:(2,6,1760)},
    'broly':{700:(4,1,4648),800:(4,2,4650)},
    'trunks':{900:(2,2,960)},
    'frieza':{701:(2,1,760)},
    'cell':{1700:(3,1,1760)},
}
BOP_DB_KEYS=set(BOP_DB_FORMS)|{'majin_buu','kid_buu','jiren','jiren_full_power','beerus'}
BOP_DB_DAMAGE={'broly':0.80,'vegeta':0.88}
BOP_DB_VEGETA_FORM_COST={700:500,800:1000,1900:1500,1800:2000,1700:2000}


BOP_BLEACH_KEYS = frozenset("""
aizen aizen_akashi aizen_mounir aizen_stardust as_nodt byakuya gin_ichimaru_sweet ginjo
grimmjow_petamynx halibel_mounir hiyori ichigo ichigo_fullbring_bankai ichigo_fullbring_kamisei
ichigo_mugetsu ikkaku isshin kenpachi komamura mayuri merged_zangetsu nnoitra oetsu_nimaiya renji
sado_inseph sado_vegetto shinji shunsui tenjiro tosen toshiro ukitake ulquiorra_petamynx
urahara_captain urahara_shikai_bankai uryu yamamoto yammy yhwach_joey yoruichi_mee4
yoruichi_tybw_mounir yumichika zangetsu_kuro_v2
""".split())
# All Dragon Ball releases, including later packs with their own command and form logic.
# Leave BOP_DB_KEYS scoped to the original balance pass.
BOP_DRAGON_KEYS = frozenset("""
android_17 beerus broly buutenks_ismael cell champa_micheal dyspo_saxcreed frieza
fused_zamasu_micheal gogeta gohan goku_dbs goku_gt_rafamugen goku_majin_projectex
gotenks_mikel hit janemba_knightmare jiren jiren_full_power kefla_doly kid_buu majin_buu
master_roshi_definitive piccolo_planeptune toppo_salah trunks vegeta vegeta_majin_doly
vegeta_omni_god vegito
""".split())
BOP_REMAINING_KEYS = frozenset("""
abyss_rugal akuma baki_hanma bang ben_master_control ben_ultimate_alien deadpool edward_elric
furnace_sonic garou garou_cosmic genos gojo gouken jay_garrick ken kratos m_bison orochi_bluerose
reverse_flash_kimisei ryu sagat saitama sonic_2017x sukuna_heian sukuna_shibuya sun_wukong_htdd
sung_jinwoo tanjiro tatsumaki_kuro
""".split())
BOP_NATIVE_INPUT_KEYS = BOP_BLEACH_KEYS | BOP_DRAGON_KEYS | BOP_REMAINING_KEYS | {'luffy'}
BOP_RECOVERY_KEYS = BOP_NARUTO_KEYS | BOP_BLEACH_KEYS | BOP_DRAGON_KEYS

# Source-reviewed Bleach form hints from the prepared v1 release.
# (activation state, helper ID or None, root variable or None, form value or None)
# Only register existing routes with real helper or literal-write evidence.
BOP_BLEACH_FORMS={
    'ichigo':{800:(800,860,2,1),814:(815,15860,2,4),15800:(15800,2860,2,2),2800:(2800,2860,2,2)},
    'byakuya':{700:(700,705,None,None)},
    'ikkaku':{800:(800,860,2,1)},
    'kenpachi':{2700:(2700,2760,2,1),3700:(3700,3760,2,2),4700:(4700,4760,2,3),4710:(4710,4760,2,3)},
    'toshiro':{800:(800,860,2,1),190000:(190000,None,2,2)},
    'shunsui':{2000:(2000,None,2,1)},
    'renji':{3500:(3500,None,23,1)},
}
BOP_BLEACH_CHARGE={'ichigo':{500,11500},'yamamoto':{195},'oetsu_nimaiya':{195},'kenpachi':{500},
    'aizen':{500},'byakuya':{500},'ikkaku':{500},'mayuri':{500},'renji':{500},
    'shinji':{500},'shunsui':{500},'tenjiro':{500},'toshiro':{500},'yumichika':{500},'uryu':{115}}


def bopbleach_hints(key,files,catalog):
    if key not in BOP_BLEACH_FORMS and key not in BOP_BLEACH_CHARGE:return
    helpers=set();writes=set();links=set();charge=set();definitions=set()
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')):
            if k=='statedef':definitions.add(n);continue
            if k!='state':continue
            t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
            if t=='helper' and _bop25_field(b,'id').isdigit():helpers.add((n,int(_bop25_field(b,'id'))))
            if t=='changestate' and v.isdigit() and n is not None and n>=0:links.add((n,int(v)))
            if t=='varset':
                for a,bv in bop50_literals(b):
                    writes.add((n,a,bv,None))
                    if n in (-1,-2,-3):
                        for _,tr in bop28_triggers(b):
                            m=re.fullmatch(r'(?i)\(?\s*numhelper\(\s*(\d+)\s*\)\s*=\s*1\s*\)?',tr)
                            if m:writes.add((n,a,bv,int(m[1])))
            if t=='poweradd' and (re.fullmatch(r'\+?[1-9]\d*',v) or (key,n) in (('ichigo',500),('oetsu_nimaiya',195)) or (key=='uryu' and n==115 and re.fullmatch(r'(?i)floor\(cond\(.*powermax / 280.*powermax / 270.*powermax / 260.*powermax / 250.*\)\)',v))):
                charge.add(n)
    accepted=[]
    for n,(activation,helper,var,value) in BOP_BLEACH_FORMS.get(key,{}).items():
        ok=n in catalog and n in definitions and (n==activation or (n,activation) in links)
        if helper is not None:
            ok=ok and (activation,helper) in helpers
            if var is not None:ok=ok and any((i,var,value,helper) in writes for i in (-1,-2,-3))
        else:ok=ok and (activation,var,value,None) in writes
        if not ok:
            print('WARNING Bleach form evidence unresolved:',key,n,flush=True);continue
        a=catalog[n];a.update(kind='form',candidate=True,source='profile',reviewedDbForm=True)
        if var is not None:
            a['universalForm']=(var,value);a.setdefault('universalEvidence',{})['formWrites']=[(var,value)]
        accepted.append(n)
    for n in sorted(BOP_BLEACH_CHARGE.get(key,set()) & charge & definitions & catalog.keys()):
        a=catalog[n];a.update(kind='charge',candidate=True,source='profile')
        a.setdefault('universalEvidence',{})['positiveMeter']=True
    print('Bleach native hints:',key,'forms',accepted,'charge',sorted(BOP_BLEACH_CHARGE.get(key,set()) & charge & definitions & catalog.keys()),flush=True)


# Targeted corrections from build 267's Bleach tournament telemetry.
# Only touch known source routes; do not synthesize form variables or animations.
BOP_BLEACH_SUPERS={'aizen':{1200,2200,3000},'byakuya':{720}}
BOP_BLEACH_DAMAGE={'byakuya':.90,'kenpachi':.90,'renji':.90,'mayuri':.94}

def bopbleach_catalog(key,catalog,known):
    for n in BOP_BLEACH_SUPERS.get(key,set()):
        if n in catalog:
            a=catalog[n]
            if a.get('candidate') and a.get('universalEvidence',{}).get('attack'):
                a['kind']='super'
                for kind in known:
                    if n in known[kind]:known[kind].remove(n)
    if key=='byakuya':
        for n in (800,810,820):
            if n in catalog:catalog[n]['family']=800

def bopbleach_cooldown(key,n,kind,default):
    if n in BOP_DOMAIN_ENTRIES.get(key,set()):return max(default,1080)
    if key=='gojo' and n in (2929,2935):return 600
    if key in BOP_CROSSOVER_DAMAGE and kind=='counter':return max(default,260)
    if key in BOP_CROSSOVER_DAMAGE and kind=='special':return max(default,160)
    if key=='hiruzen_edo':return max(default,BOP_HIRUZEN_COOLDOWNS.get(n,default))
    if key=='android_17' and kind=='special':return max(default,150)
    if key not in BOP_BLEACH_CHARGE:return default
    if key=='byakuya' and n in (800,810,820):return 240
    if key=='shinji' and n in (400,1100):return 210
    if key=='oetsu_nimaiya' and kind=='super':return 300
    if key=='yamamoto' and n==3000:return 480
    if kind=='special':return max(default,145)
    if kind=='counter':return max(default,130)
    return default

# State, helper and spawn tick for Orihime's shield activation and Shikai assist.
ORIHIME_SUMMONS = {27300: (27360, 220), 31100: (31101, 30)}

def bop_orihime_assist(state, body, report):
    helper, tick = ORIHIME_SUMMONS[state]
    if _bop25_field(body,'id') != str(helper) or _bop25_field(body,'stateno') != str(helper):
        return body
    if re.sub(r'\s+', '', _bop25_field(body,'trigger1')).lower() != f'time={tick}':
        return body
    # Credit the summoner once after the helper actually appears. The attack
    # and shield have their own repeated hit and maintenance controllers.
    report.setdefault('orihimeHeals', []).append(state)
    return body.rstrip() + f"""

[State {state}, BOP Orihime recovery]
type = LifeAdd
triggerall = !IsHelper && RoundState = 2 && Alive && Life < LifeMax
trigger1 = Time = {tick + 1} && NumHelper({helper}) > 0
value = min(LifeMax - Life, ceil(LifeMax * 0.025))
absolute = 1
persistent = 0

"""

def bop_renji_finisher(body, report):
    # Final Hikotsu Taiho requires the opponent to be at or below one
    # third life. State 5150 is only a pose in Renji's common script.
    if re.sub(r'\s+', '', _bop25_field(body,'trigger1')).lower() != 'time=200':
        return body
    report['finalHikotsu'] = report.get('finalHikotsu', 0) + 1
    return """
type = LifeAdd
triggerall = !IsHelper && RoundState = 2 && Alive
triggerall = StateOwner, StateNo = 3001
trigger1 = Time = 200
value = -floor(LifeMax / 3.0)
absolute = 1
persistent = 0

[State 3021, BOP end finisher tint]
type = PalFX
trigger1 = Time >= 200
trigger2 = StateOwner, StateNo != 3001
time = 0

[State 3021, BOP return to defender]
type = SelfState
trigger1 = Time >= 200
value = ifelse(Alive, 5050, 5150)
ctrl = 0

"""

def bopbleach_controller(key,n,k,b,report):
    if k!='state':return b
    t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
    if key=='ichigo' and n in ORIHIME_SUMMONS and t=='helper':
        return bop_orihime_assist(n,b,report)
    if key=='renji' and n==3021 and t=='changestate' and v=='5150':
        return bop_renji_finisher(b,report)
    if key=='yamamoto' and n in (3000,3001,3002,3003):
        # Flight recorder places the near-total HP loss in Sacrificio's 3003->3002
        # sequence. Rewrite only an identifiable near-total SELF cost, not hits,
        # target damage, helper life, or the native entry / power prerequisites.
        expr=re.sub(r'[\s()]','',v).lower()
        full_set=t=='lifeset' and expr in ('0','1')
        full_add=t=='lifeadd' and (expr in ('-life','1-life','-life+1','-lifemax','-lifemax+1','1-lifemax') or bool(re.fullmatch(r'-[0-9]+',expr) and int(expr)<=-1000))
        if full_set or full_add:
            cost='ceil(Life * 0.20)'
            # LifeSet is absolute and bypasses defence multipliers. Keep at least
            # 1 HP without healing, and charge only once on this state's entry.
            remaining='ifelse(Life > 0, max(1, Life - '+cost+'), 0)'
            if full_add:
                # Preserve the controller type and authored helper behavior.
                value='ifelse(IsHelper, ('+v+'), -min(max(0, Life - 1), '+cost+'))'
                b=_bop25_set(b,'kill','0')
                b=_bop25_set(b,'absolute','1')
            else:
                value='ifelse(IsHelper, ('+v+'), '+remaining+')'
            b=_bop25_set(b,'persistent','0')
            report['sacrificeCost']+=1
            report.setdefault('sacrificeStates',[]).append(n)
            return _bop25_set(b,'value',value)
    if key in BOP_BLEACH_DAMAGE and t in ('hitdef','projectile'):
        damage=_bop25_field(b,'damage')
        if damage:
            scaled=bopdb_scaled_damage(damage,BOP_BLEACH_DAMAGE[key])
            if scaled!=damage:
                report['damage']+=1
                return _bop25_set(b,'damage',scaled)
    return b

def bopbleach_balance(d,files):
    report={'sacrificeCost':0,'damage':0}
    for p in files:
        _bop25_modify(p,lambda n,k,h,b:bopbleach_controller(d.name,n,k,b,report))
    if d.name=='ichigo' and sorted(report.get('orihimeHeals',[]))!=sorted(ORIHIME_SUMMONS):
        raise ValueError('Ichigo: expected a single Orihime assist in each form')
    if d.name=='renji' and report.get('finalHikotsu')!=1:
        raise ValueError('Renji: expected one Final Hikotsu Taiho impact')
    if d.name=='yamamoto' and report['sacrificeCost']!=1:
        raise ValueError('Yamamoto: expected exactly one near-total Sacrificio self-life controller in states 3000-3003; inspect source before deployment: '+json.dumps(report))
    print('Bleach targeted balance:',d.name,json.dumps(report),flush=True)
    return report

def bopbleach_selftest():
    r={'sacrificeCost':0,'damage':0}
    b='type = ChangeState\ntrigger1 = AILevel > 0\nvalue = 3000\n'
    assert bopbleach_controller('yamamoto',-1,'state',b,r)==b
    assert bopbleach_controller('yamamoto',3003,'state',b,r)==b
    assert bopbleach_controller('aizen',-1,'state',b,r)==b
    life='type = LifeSet\ntrigger1 = AnimTime = 0\nvalue = 1\n'
    patched=bopbleach_controller('yamamoto',3003,'state',life,r)
    assert 'Life * 0.20' in patched and 'persistent = 0' in patched and 'max(1, Life -' in patched and 'IsHelper' in patched
    assert bopbleach_controller('yamamoto',200,'state',life,r)==life
    assert bopbleach_controller('aizen',3003,'state',life,r)==life
    extra={'sacrificeCost':0,'damage':0}
    add=bopbleach_controller('yamamoto',3002,'state','type = LifeAdd\ntrigger1 = Time = 0\nvalue = -Life+1\n',extra)
    assert 'Life * 0.20' in add and 'kill = 0' in add and 'absolute = 1' in add
    assert bopbleach_cooldown('yamamoto',3000,'super',240)==480
    hit='type = HitDef\ndamage = 100, 20\n'
    assert '90, 18' in bopbleach_controller('kenpachi',200,'state',hit,r)
    assert bopbleach_controller('ichigo',200,'state',hit,r)==hit
    assert bopbleach_cooldown('byakuya',810,'special',110)==240
    assert bopbleach_cooldown('naruto',810,'special',110)==110
    assert r=={'sacrificeCost':1,'sacrificeStates':[3003],'damage':1}
    print('Bleach targeted combat regression passed',flush=True)

def bopdb_forms(key,files,catalog):
    if key not in BOP_DB_FORMS:return
    helpers=set();definitions=set();writes=set()
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')):
            if k=='statedef':definitions.add(n);continue
            if k!='state':continue
            t=_bop25_field(b,'type').lower()
            helper=_bop25_field(b,'id')
            if t=='helper' and helper.isdigit():helpers.add((n,int(helper)))
            if t in ('varset','parentvarset'):
                v=_bop25_field(b,'v');value=_bop25_field(b,'value')
                if v.isdigit() and value.isdigit():
                    for _,tr in bop28_triggers(b):
                        m=re.fullmatch(r'(?i)numhelper\(\s*(\d+)\s*\)\s*=\s*1',tr)
                        if n in (-1,-2,-3) and m and t=='varset':writes.add((int(v),int(value),int(m[1])))
                    if t=='parentvarset' and n is not None:writes.add((int(v),int(value),n))
    for n,(var,value,helper) in BOP_DB_FORMS[key].items():
        if n not in catalog or n not in definitions or (n,helper) not in helpers or (var,value,helper) not in writes:
            raise ValueError(f'{key}: reviewed native form evidence changed for {n}')
        item=catalog[n]
        item.update(kind='form',candidate=True,source='profile',universalForm=(var,value),reviewedDbForm=True)
        # Keep a paid literal floor if the native state actually spends energy.
        item.setdefault('universalEvidence',{})['formWrites']=[(var,value)]
    print('Dragon Ball reviewed forms:',key,sorted(BOP_DB_FORMS[key]),flush=True)


def bopdb_scaled_damage(value,factor):
    # Preserve native expressions; avoid rewriting assignments or malformed syntax.
    parts=bopgarou_damage_parts(value)
    if not parts or len(parts)>2 or any(not x.strip() or ':=' in x for x in parts):return value
    out=[]
    for x in parts:
        if re.fullmatch(r'\d+',x):out.append(str(max(1,round(int(x)*factor))) if int(x)>0 else '0')
        elif re.fullmatch(r'-\d+',x):out.append(x)
        else:out.append('ceil(('+x+') * '+str(factor)+')')
    return ', '.join(out)


def bopdb_balance(d,files):
    key=d.name;report={'damage':0,'hitstun':0,'charge':0,'formCost':0,'buuEntry':0,'chargeOpening':0}
    for p in files:
        def change(n,k,h,b):
            if k=='statedef' and key=='vegeta' and n in BOP_DB_VEGETA_FORM_COST:
                v=_bop25_field(b,'poweradd')
                if re.fullmatch(r'\+?\d+',v) and int(v)>0:
                    report['formCost']+=1
                    return _bop25_set(b,'poweradd',str(-BOP_DB_VEGETA_FORM_COST[n]))
            if k!='state':return b
            t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value');neg=n in (-1,-2,-3)
            if key in BOP_DB_DAMAGE and t in ('hitdef','projectile'):
                damage=_bop25_field(b,'damage')
                if damage:
                    scaled=bopdb_scaled_damage(damage,BOP_DB_DAMAGE[key])
                    if scaled!=damage:b=_bop25_set(b,'damage',scaled);report['damage']+=1
                # Reduce the longest literal hit locks, not authored cinematic transitions.
                if key=='broly':
                    for field in ('ground.hittime','air.hittime'):
                        x=_bop25_field(b,field)
                        if x.isdigit() and int(x)>32:
                            b=_bop25_set(b,field,str(max(26,round(int(x)*.75))));report['hitstun']+=1
            if key=='vegeta' and n==500 and t=='poweradd' and v.isdigit() and int(v)>12:
                b=_bop25_set(b,'value','12');report['charge']+=1
            if neg and t in ('changestate','selfstate') and v=='500' and AI_LEVEL_TOKEN.search(b):
                # Safe charge opportunities after knockdowns, while keeping all other native conditions.
                b,count=re.subn(r'(?im)^([ \t]*triggerall[ \t]*=[ \t]*)p2bodydist\s*x\s*>\s*100(?=\s*(?:;|$))',r'\1(P2BodyDist X > 100 || (P2StateType = L && P2BodyDist X >= 55 && Map(bop33_save) > 0))',b)
                report['chargeOpening']+=count
            if key=='majin_buu' and t in ('changestate','selfstate') and v in ('400','620') and n not in (400,620) and AI_LEVEL_TOKEN.search(b):
                # Cover native neutral and combo entry paths, not internal move continuations.
                # Keep human controls, helpers, and compatibility mode untouched.
                b=_bop25_gate(b,'!AILevel || IsHelper || Map(bop33_safe) > 0 || (Map(bop30_cd_400) <= 0 && Map(bop30_cd_620) <= 0 && (Map(bop33_save) <= 0 || Map(bop40_goal) = '+v+'))')
                report['buuEntry']+=1
            return b
        _bop25_modify(p,change)
    print('Dragon Ball targeted balance:',key,json.dumps(report),flush=True)
    return report


def bopdb_selftest():
    assert bopdb_scaled_damage('100, 20',.8)=='80, 16'
    assert bopdb_scaled_damage('0, 0',.8)=='0, 0'
    assert bopdb_scaled_damage('ifelse(var(2),100,50), 20',.8)=='ceil((ifelse(var(2),100,50)) * 0.8), 16'
    assert not ({'goku_tta','black_frieza'} & BOP_DB_KEYS)
    print('Dragon Ball balance and form metadata regression passed',flush=True)


# Uryu Academy uses a private scratch variable as a seven-way command
# dispatcher. Convert only the audited source shape, not arbitrary assignments.
BOP_URYU_ROUTES={3000:('ultimate','super',35,130,11,1000,0),
    1400:('super_1','super',50,200,7,1500,1450),
    1500:('super_2','super',25,120,7,1500,1550),
    1000:('skill_1','special',10,230,3,1000,1050),
    1100:('skill_2','special',60,200,3,1000,1150),
    1200:('skill_3','special',0,65,3,1000,1250),
    1300:('skill_4','special',15,225,3,1000,1350)}


def bopuryu_dispatch(files):
    # var(54) is used only by this dispatcher. Refuse to rewrite if that changes.
    count=sum(len(re.findall(r'(?i)\bvar\s*\(\s*54\s*\)',p.read_text(encoding='latin1'))) for p in files)
    if count!=8:raise ValueError('uryu: dispatcher scratch variable usage changed')
    changed=0;charge=0
    for p in files:
        raw=p.read_bytes().decode('latin1');parts=[];pos=0
        for a,z,n,k,h,b in _bop25_blocks(raw):
            if k!='state' or n not in (-1,-2) or _bop25_field(b,'type').lower()!='changestate':continue
            v=_bop25_field(b,'value');tr=bop28_triggers(b)
            common=[x for g,x in tr if g=='triggerall']
            def route(label,num,gates,conditions):
                return ('\n[State '+str(n)+', '+label+']\ntype = ChangeState\n'+
                    ''.join('triggerall = '+x+'\n' for x in gates)+
                    ''.join('trigger1 = '+x+'\n' for x in conditions)+
                    'value = '+str(num)+'\n'+
                    ''.join(f+' = '+_bop25_field(b,f)+'\n' for f in ('ctrl','anim','persistent','ignorehitpause') if _bop25_field(b,f))+'\n')
            if n==-1 and re.fullmatch(r'(?i)var\s*\(\s*54\s*\)',v):
                groups=[[x for g,x in tr if g=='trigger'+str(i)] for i in range(1,8)]
                if len(tr)!=len(common)+21:raise ValueError('uryu: dispatcher group count changed')
                replacements=[]
                for (num,(cmd,kind,lo,hi,prob,cost,helper)),group in zip(BOP_URYU_ROUTES.items(),groups):
                    expected=f'(((ailevel) && (p2bodydist x = [{lo}, {hi}]) && (p2bodydist y = [-45, 5]) && (random < (ailevel * {prob}))) || ((!ailevel) && (command = "{cmd}")))'
                    predicate=('((pos y = 0) && (power >= 0) && (helper(30900), fvar(21) = 1))' if num==3000 else
                        f'((pos y = 0) && (power >= '+('(powermax / 2)' if kind=='super' else '1000')+f') && (numhelper({helper}) = 0))')
                    normalize=lambda x:re.sub(r'\s+','',x).lower()
                    if [normalize(x) for x in group]!=[normalize(expected),normalize(predicate),normalize('var(54) := '+str(num))]:
                        raise ValueError('uryu: reviewed dispatcher predicates changed for '+str(num))
                    # Human route retains original resource and helper conditions.
                    replacements.append(route('Uryu human '+kind,num,common,['AILevel = 0','command = "'+cmd+'"',group[1]]))
                    # CPU route retains native geometry and meter checks; expose
                    # the known paid floor and remove only redundant RNG on clones.
                    replacements.append(route('Uryu CPU '+kind,num,common+['AILevel > 0','Power >= '+str(cost)],
                        [f'P2BodyDist X = [{lo},{hi}]','P2BodyDist Y = [-45,5]',f'Random < (AILevel * {prob})',group[1]]))
                parts.extend([raw[pos:a],''.join(replacements)]);pos=z;changed+=1
            elif n==-2 and v=='115' and any('command = "s"' in x.lower() for _,x in tr):
                human=[x for g,x in tr if g=='trigger1'];cpu=[x for g,x in tr if g=='trigger2']
                if len(human)!=1 or len(cpu)!=2 or not any('ailevel' in x.lower() for x in cpu) or not any('numhelper(30900)' in x.lower() for x in common):
                    raise ValueError('uryu: reviewed charge predicates changed')
                parts.extend([raw[pos:a],route('Uryu human energy charge',115,common,human)+route('Uryu CPU energy charge',115,common,cpu)]);pos=z;charge+=1
        if pos:
            parts.append(raw[pos:]);p.write_bytes(''.join(parts).encode('latin1'))
    if changed!=1 or charge!=1:raise ValueError('uryu: reviewed dispatcher or charge missing')
    print('Uryu: split seven native techniques and charge into explicit human/CPU routes',flush=True)


BOP_STREET_KEYS={'ryu','ken','akuma','sagat','gouken','m_bison'}
BOP_STREET_CHARGE=889990


def bopscale_pair(value,ratio):
    # World-relative literal offsets only. A Const(size.*scale), target redirect
    # or compound expression may already account for scaling: do not double it.
    match=re.fullmatch(r'\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*,\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*',value)
    if not match:return None
    return ', '.join(f'{float(x)*ratio:.5f}'.rstrip('0').rstrip('.') or '0' for x in match.groups())


def bopscale_expr_pair(value,ratio,key=''):
    # Top-level tuple separators must not split MUGEN redirects such as
    # Helper(999999),Fvar(16), which are a single expression.
    parts=[];start=0;depth=0
    for i,ch in enumerate(value):
        if ch in '([':depth+=1
        elif ch in ')]':depth-=1
        elif ch==',' and depth==0:
            if re.search(r'(?i)\b(?:helper|root|parent|target|enemynear|enemy|partner|playerid|p2)(?:\([^()]*\))?\s*$',value[start:i]):continue
            parts.append(value[start:i].strip());start=i+1
    parts.append(value[start:].strip())
    if depth or len(parts)!=2 or any(not x or ':=' in x or '"' in x for x in parts):return None
    def axis(x):
        if re.search(r'(?i)\b(?:const\s*\(\s*size\.|pos\s+[xy]|screenpos|p2bodydist|p2dist|frontedgedist|backedgedist|rootdist|parentdist|targetdist|stagevar|enemynear|enemy|target|playerid|partner)\b',x):return x
        if key=='beerus' and re.search(r'(?i)helper\s*\(\s*999999\s*\)\s*,\s*fvar\s*\(\s*16\s*\)',x):return x
        if re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)',x):
            return f'{float(x)*ratio:.5f}'.rstrip('0').rstrip('.') or '0'
        # Restrict changes to pure, known arithmetic functions and local
        # variables. Unknown engine/world expressions remain explicitly logged.
        if not re.fullmatch(r'[\w\s.,()+*/%\-]+',x):return x
        names=set(re.findall(r'[A-Za-z_]\w*',x.lower()))
        if names-{'var','fvar','sysvar','sysfvar','helper','root','parent','random','floor','ceil','abs','sin','cos','tan','time','animelemno','animelemtime','facing'}:return x
        return '('+x+') * '+f'{ratio:.5f}'
    out=[axis(x) for x in parts]
    return ', '.join(out) if out!=parts else None


def bopbeerus_scale_helper(files,ratio):
    # The uploaded Beerus archive uses helper 999999's fvar(16) as the
    # author-defined common multiplier for projectile positions AND effect size.
    # Change that actual multiplier once, rather than rescaling each use.
    changed=0
    for p in files:
        def adjust(n,k,h,b):
            nonlocal changed
            if n==999999 and k=='state' and _bop25_field(b,'type').lower()=='varset' and _bop25_field(b,'fv')=='16' and _bop25_field(b,'value')=='1':
                changed+=1;return _bop25_set(b,'value',f'{ratio:.5f}')
            return b
        _bop25_modify(p,adjust)
    if changed!=1:raise ValueError('beerus: reviewed geometry multiplier missing or ambiguous')
    return changed


# Only these reviewed projectile actions use literal drawing scales, with
# proj.doscale=0. The engine otherwise inherits the root's Clsn scale even
# when the projectile has its own authored size. Do not touch dynamic formulas.
BOP_BEN_PROJECTILES={1251:'1405',1400:'1405',1500:'1405',38401:'38402'}


def bop_ben_projectile(n,body,ratio,seen):
    if n not in BOP_BEN_PROJECTILES or _bop25_field(body,'type').lower()!='projectile':
        return body
    pair=bopscale_pair(_bop25_field(body,'projscale'),ratio)
    if (not pair or _bop25_field(body,'projanim')!=BOP_BEN_PROJECTILES[n]
        or _bop25_field(body,'projclsnscale') or n in seen):
        raise ValueError(f'ben_ultimate_alien: unexpected projectile contract in {n}')
    seen.add(n)
    return _bop25_set(_bop25_set(body,'projscale',pair),'projclsnscale',pair)


def bop_beerus_collision(n,body,report):
    kind=_bop25_field(body,'type').lower()
    if n==1000 and kind=='helper' and _bop25_field(body,'stateno')=='1030':
        # Hakai Ball already derives both sizes from helper 999999.
        if not all(_bop25_field(body,'size.'+axis) for axis in ('xscale','yscale')):
            raise ValueError('beerus: Hakai Ball size missing')
        report['helperScales']+=1
        return _bop25_set(body,'ownclsnscale','1')
    if n!=1030:return body
    if kind=='transformclsn':raise ValueError('beerus: duplicate Hakai Ball transform')
    if kind!='angledraw':return body
    scale=_bop25_field(body,'scale')
    triggers=bop28_triggers(body)
    if not scale or not triggers:raise ValueError('beerus: missing Hakai Ball scale or timing')
    report['helperTransforms']+=1
    # TransformClsn resets each tick. Match each AngleDraw window,
    # leaving the authored idle gap and the visual spin alone.
    return (body.rstrip()+'\n\n[State 1030, BOP Hakai Ball collision]\ntype = TransformClsn\n'
            +''.join(f'{g} = {v}\n' for g,v in triggers)+'scale = '+scale+'\n\n')


def bop_kurama_armor(n, body, report):
    # Naruto's dark base uses AngleDraw at 65% of his normalized CNS size.
    # The additive armor has absolute helper dimensions. Read both axes from
    # the spawning fighter so the two layers share the same drawing scale.
    if n != -3 or _bop25_field(body, 'type').lower() != 'helper':
        return body
    if _bop25_field(body, 'stateno') != '40005' or _bop25_field(body, 'id') != '40005':
        return body
    for field in ('size.xscale', 'size.yscale'):
        if _bop25_field(body, field).lower() != '.65*helper(999999),fvar(16)':
            raise ValueError('naruto: unexpected Kurama armor scale')
        body = _bop25_set(body, field, f'.65*Const({field})')
    report['helperScales'] += 1
    return body


def bop_attack_scales(files,ratio,key):
    report={'projectiles':0,'helperScales':0,'helperTransforms':0}
    if key not in ('ben_ultimate_alien','beerus','naruto'):return report
    seen=set()
    def adjust(n,k,h,b):
        if k!='state':return b
        if key=='naruto':return bop_kurama_armor(n,b,report)
        if key=='ben_ultimate_alien':return bop_ben_projectile(n,b,ratio,seen)
        return bop_beerus_collision(n,b,report)
    for p in files:_bop25_modify(p,adjust)
    report['projectiles']=len(seen)
    if key=='naruto' and report['helperScales']!=1:
        raise ValueError('naruto: expected a single Kurama armor helper')
    if key=='ben_ultimate_alien' and seen!=BOP_BEN_PROJECTILES.keys():
        raise ValueError(key+': missing reviewed projectile states')
    if key=='beerus' and (report['helperScales'],report['helperTransforms'])!=(1,2):
        raise ValueError('beerus: unexpected Hakai Ball geometry')
    return report


def bopscale_geometry(files,ratio,key=''):
    report={'spawnOffsets':0,'rootBindings':0,'expressionOffsetsUnchanged':0,'nativeMultiplier':0}
    report.update(bop_attack_scales(files,ratio,key))
    if abs(ratio-1)<.0001:return report
    if key=='beerus':report['nativeMultiplier']=bopbeerus_scale_helper(files,ratio)
    # Follow helper-only states through literal continuations; don't adjust their
    # child offsets as if they were attached directly to the root fighter.
    helpers=set();edges={};attacks=set();roots={0,20,21,40,45,50,100,105,120,130,140,150,190,191,195}
    for path in files:
        for _,_,n,k,h,b in _bop25_blocks(path.read_text(encoding='latin1')):
            if k=='statedef' and n is not None and n>=200 and _bop25_field(b,'movetype').upper()=='A':attacks.add(n)
            if k!='state':continue
            t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
            if t=='helper' and _bop25_field(b,'stateno').isdigit():helpers.add(int(_bop25_field(b,'stateno')))
            if t in ('changestate','selfstate') and v.isdigit():
                if n in (-1,-2,-3):roots.add(int(v))
                elif n is not None and n>=0:edges.setdefault(n,set()).add(int(v))
    def closure(seen):
        pending=list(seen)
        while pending:
            for n in edges.get(pending.pop(),()):
                if n not in seen:seen.add(n);pending.append(n)
        return seen
    helper_states=closure(helpers.copy());root_states=closure(roots|attacks)-helper_states
    for path in files:
        def adjust(n,k,h,b):
            if k!='state':return b
            t=_bop25_field(b,'type').lower()
            # BindToRoot always addresses the fighter, even from helper states.
            root_binding=t=='bindtoroot' and n in helper_states
            if not root_binding and (n not in root_states or t not in ('helper','projectile','explod')):return b
            if _bop25_field(b,'postype').lower() not in ('','p1'):return b
            if _bop25_field(b,'space').lower() in ('screen','stage'):return b
            if t=='explod' and _bop25_field(b,'ontop')=='1':return b
            if _bop25_field(b,'redirectid'):return b
            # The invisible root stages fixed-size giants in world coordinates.
            # Their velocities, collision windows and ground effects are unscaled.
            if key == 'luffy' and n in (71151, 71505):return b
            field='offset' if t=='projectile' else 'pos'
            value=_bop25_field(b,field)
            if not value:return b
            scaled=bopscale_expr_pair(value,ratio,key)
            if scaled is None:report['expressionOffsetsUnchanged']+=1;return b
            if scaled!=value:
                report['rootBindings' if root_binding else 'spawnOffsets']+=1
                return _bop25_set(b,field,scaled)
            return b
        _bop25_modify(path,adjust)
    return report


def bopakuma_visuals(files):
    r={'backgroundFlags':0,'darkPaletteEffects':0,'persistentScreenOverlays':0}
    for p in files:
        def adjust(n,k,h,b):
            if k!='state':return b
            t=_bop25_field(b,'type').lower()
            if t=='assertspecial':
                # NoBG/NoFG deliberately hide the entire arena. Remove only
                # these flags, not NoShadow, NoGuard, timing or combat flags.
                flags=[(f,_bop25_field(b,f)) for f in ('flag','flag2','flag3')]
                bad=[f for f,v in flags if v.lower() in ('nobg','nofg')]
                if bad:
                    r['backgroundFlags']+=len(bad)
                    keep=[v for f,v in flags if v and f not in bad]
                    if not keep:return _bop25_set(b,'type','Null')
                    b=re.sub(r'(?im)^[ \t]*flag[23]?[ \t]*=[^\r\n]*(?:\r?\n|$)','',b)
                    for i,v in enumerate(keep):b=_bop25_set(b,'flag' if i==0 else 'flag'+str(i+1),v)
            if t in ('allpalfx','bgpalfx'):
                # Preserve short impact flashes; prevent persistent/long global
                # darkening and intro-driven palette overlays.
                time=_bop25_field(b,'time');mul=_bop25_field(b,'mul')
                dark=bool(re.fullmatch(r'\s*\d+\s*,\s*\d+\s*,\s*\d+\s*',mul) and max(map(int,mul.split(',')))<128) or _bop25_field(b,'invertall')=='1'
                if time=='-1' or (dark and time.isdigit() and int(time)>30):
                    b=_bop25_set(b,'time','20');b=_bop25_gate(b,'RoundState = 2 && MoveType = A');r['darkPaletteEffects']+=1
            if t=='explod' and _bop25_field(b,'ontop')=='1' and (_bop25_field(b,'space').lower()=='screen' or _bop25_field(b,'postype').lower() in ('left','right','front','back')) and _bop25_field(b,'removetime')=='-1':
                b=_bop25_set(b,'removetime','45');b=_bop25_gate(b,'RoundState = 2');r['persistentScreenOverlays']+=1
            return b
        _bop25_modify(p,adjust)
    print('Akuma arena visibility:',json.dumps(r),flush=True);return r


def bopstreet_protect_charge(files):
    # Compile from the author's predicates first. This guard contains a hit-stun
    # exception, not a requirement to be hit. Apply it to both native entries and
    # the synthesized entries before their eligibility checks are generated.
    state=BOP_STREET_CHARGE
    for p in files:
        def guard(n,k,h,b):
            if k=='state' and n in (-1,-2,-3) and _bop25_field(b,'type').lower() in ('changestate','selfstate') and re.search(r'(?i)\b(?:ailevel|command)\b',' '.join(v for _,v in bop28_triggers(b))):
                return _bop25_gate(b,f'!AILevel || IsHelper || StateNo != {state} || MoveType = H || RoundState != 2 || !Alive')
            return b
        _bop25_modify(p,guard)


def bopstreet_charge(d,files,*,condition=None,animation='0',ranked_only=False):
    # Interruptible CPU-only meter charge for move sets without one.
    state=BOP_STREET_CHARGE
    if any(n==state for p in files for _,_,n,k,h,b in _bop25_blocks(p.read_text(encoding='latin1'))):raise ValueError(d.name+': charge state collision')
    target=next((p for p in files if any(k=='statedef' and n==-2 for _,_,n,k,h,b in _bop25_blocks(p.read_text(encoding='latin1')))),None)
    if target is None:raise ValueError(d.name+': missing negative state for charge')
    raw=target.read_text(encoding='latin1')
    anchor=re.search(r'(?im)^[ \t]*\[statedef\s+-2[ \t]*\][^\r\n]*\r?\n',raw)
    if not anchor:raise ValueError(d.name+': missing charge insertion anchor')
    selection='triggerall = '+condition+'\n' if condition else ''
    label='BOP energy charge' if condition else 'BOP Street energy charge'
    entry=f'''
[State -2, {label}]
type = ChangeState
{selection}triggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive
triggerall = Ctrl && StateType = S && MoveType = I
triggerall = Power < PowerMax * 0.85
triggerall = Map(bop30_cd_{state}) <= 0
triggerall = !InGuardDist && P2MoveType != A && (enemynear, NumProj) = 0
triggerall = (P2BodyDist X >= 110 || (P2StateType = L && P2BodyDist X >= 55))
trigger1 = Map(bop33_save) > 0
trigger2 = Random < 90
value = {state}
ctrl = 0

'''
    body=f'''
[Statedef {state}]
type = S
movetype = I
physics = S
anim = {animation}
ctrl = 0
velset = 0,0

[State {state}, BOP energy]
type = PowerAdd
triggerall = !IsHelper && AILevel > 0 && Alive && RoundState = 2
trigger1 = Power < PowerMax
value = 12

[State {state}, BOP release]
type = ChangeState
trigger1 = Time >= 150
trigger2 = Power >= PowerMax
trigger3 = RoundState != 2
trigger4 = P2MoveType = A && (InGuardDist || P2BodyDist X < 85)
trigger5 = (enemynear, NumProj) > 0
trigger6 = P2BodyDist X < 40
trigger7 = AILevel = 0
value = 0
ctrl = 1

'''
    if ranked_only:entry=''
    target.write_bytes((raw[:anchor.end()]+entry+raw[anchor.end():]+body).encode('latin1'))
    return state



# Targeted fixes from the December 14 flight recorder and original Hokage scripts.
# Applied to installed copies only, never to immutable source packs.
BOP_HOKAGE_FAMILIES={1080:1000,1280:1200}
BOP_HIRUZEN_COOLDOWNS={300:135,1000:300,1080:300,1100:180,1200:300,1280:300,
    1300:180,1400:285,1500:285,1600:180,1800:300,1900:300,3000:360,3100:360,3200:360}

def bop_hokage_genos_catalog(key,catalog,known):
    if key=='hiruzen_edo':
        for state,family in BOP_HOKAGE_FAMILIES.items():
            if state in catalog:catalog[state]['family']=family
    if key=='genos':
        # Free basic entry attacks were counted as supers, repeatedly attracting
        # the objective planner. Retain native AI and all state/command scripts.
        for state in (200,300,600,610,620):
            a=catalog.get(state)
            if a and a.get('kind')=='super' and not a.get('costEvidence'):
                a.update(kind='attack',candidate=False)
                for routes in known.values():
                    if state in routes:routes.remove(state)

def bop_hokage_genos_controller(key,n,k,b,report):
    if k!='state':return b
    t=_bop25_field(b,'type').lower()
    if key=='hashirama':
        v=_bop25_field(b,'value')
        if n==3035 and t=='lifeadd' and re.sub(r'\s+','',v).lower()=='-lifemax*2':
            # Opponent custom state: original forced KO ran every tick.
            # Preserve cinematic and release state; damage once, not a guaranteed KO.
            b=_bop25_set(b,'value','-ceil(LifeMax * 0.25)')
            b=_bop25_set(b,'persistent','0')
            report['cinematicDamage']+=1
            return b
        if n==3005 and t=='lifeadd' and 'lifemax' in v.lower() and ':=' not in v:
            b=_bop25_set(b,'value','ceil(('+v+') * 0.75)')
            report['customDamage']+=1
            return b
        if t in ('hitdef','projectile'):
            damage=_bop25_field(b,'damage')
            if damage:
                scaled=bopdb_scaled_damage(damage,.75)
                if scaled!=damage:
                    b=_bop25_set(b,'damage',scaled);report['hitDamage']+=1
            fall=_bop25_field(b,'fall.damage')
            if fall and re.fullmatch(r'\d+',fall) and int(fall)>0:
                b=_bop25_set(b,'fall.damage',str(max(1,round(int(fall)*.75))))
                report['fallDamage']+=1
        # Never change forms, healing, power costs, animations or state transitions.
    if key=='genos':
        # Fix the two exact duplicate fields reported by Ikemen on build 294.
        # Keep the first parsed value; leave other controller fields untouched.
        field={451:'ctrl',1650:'sparkxy'}.get(n)
        if field and ((field=='ctrl' and t in ('changestate','selfstate','ctrlset')) or
                      (field=='sparkxy' and t in ('hitdef','projectile','reversaldef'))):
            rx=re.compile(r'(?im)^[ \t]*'+field+r'[ \t]*=[^\r\n]*(?:\r?\n|$)')
            hits=list(rx.finditer(b))
            if len(hits)>1:
                for m in reversed(hits[1:]):b=b[:m.start()]+b[m.end():]
                report['duplicateParameters']+=len(hits)-1
    return b

def bop_hokage_genos_balance(d,files):
    report={'cinematicDamage':0,'customDamage':0,'hitDamage':0,'fallDamage':0,'duplicateParameters':0}
    for p in files:
        _bop25_modify(p,lambda n,k,h,b:bop_hokage_genos_controller(d.name,n,k,b,report))
    if d.name=='hashirama' and (report['cinematicDamage']!=1 or not report['hitDamage']):
        raise ValueError('Hashirama: expected original cinematic and hit damage controllers; review source')
    print('Hokage/Genos static balance:',d.name,json.dumps(report),flush=True)
    return report

def bop_hokage_genos_selftest():
    r={'cinematicDamage':0,'customDamage':0,'hitDamage':0,'fallDamage':0,'duplicateParameters':0}
    b='type = LifeAdd\ntrigger1 = 1\nvalue = -lifemax * 2\nabsolute = 1\nkill = 1\n'
    out=bop_hokage_genos_controller('hashirama',3035,'state',b,r)
    assert _bop25_field(out,'value')=='-ceil(LifeMax * 0.25)'
    assert _bop25_field(out,'persistent')=='0' and _bop25_field(out,'kill')=='1'
    b='type = HitDef\ndamage = 100, 20\nfall.damage = 40\n'
    out=bop_hokage_genos_controller('hashirama',1400,'state',b,r)
    assert _bop25_field(out,'damage')=='75, 15' and _bop25_field(out,'fall.damage')=='30'
    for b in ('type = ChangeState\nvalue = 39000\n','type = LifeAdd\nvalue = 900\n','type = AttackMulSet\nvalue = 1.2\n'):
        assert bop_hokage_genos_controller('hashirama',15000,'state',b,r)==b
    b='type = ChangeState\nvalue = 0\nctrl = 1\nctrl = 0\n'
    out=bop_hokage_genos_controller('genos',451,'state',b,r)
    assert out.count('ctrl =')==1 and _bop25_field(out,'ctrl')=='1'
    assert bop_hokage_genos_controller('naruto',451,'state',b,r)==b
    cat={1000:{'state':1000,'kind':'super'},1080:{'state':1080,'kind':'super'}}
    bop_hokage_genos_catalog('hiruzen_edo',cat,{})
    assert bop41_family_gate({'catalog':list(cat.values())},1000)=='Map(bop30_cd_1080) <= 0'
    cat={200:{'kind':'super','costEvidence':0,'candidate':True},1000:{'kind':'super','costEvidence':1000,'candidate':True}}
    known={'super':[200,1000]}
    bop_hokage_genos_catalog('genos',cat,known)
    assert cat[200]['kind']=='attack' and known['super']==[1000]
    assert bopbleach_cooldown('hiruzen_edo',1200,'special',110)==300
    assert bopbleach_cooldown('hiruzen_edo',1280,'super',240)==300
    print('Hokage/Genos static balance regression passed',flush=True)



# Modest Saitama buff: improve authored hit damage without boosting chip,
# direct-life scripted finishers, meter, speed, health or attack frequency.
def bopsaitama_hit_damage(value):
    parts=bopgarou_damage_parts(value)
    if len(parts) not in (1,2) or any(not p or ':=' in p for p in parts):return value
    hit=parts[0]
    if re.fullmatch(r'\d+',hit):
        damage=int(hit)
        # Preserve large cinematic hits and limit the added damage per hit.
        if damage>0:parts[0]=str(damage+min(30,round(damage*.12)))
    elif not re.fullmatch(r'-\d+',hit):
        # Do not amplify life-dependent or random damage expressions, which
        # may encode a finisher or have nondeterministic results.
        if re.search(r'(?i)\b(?:life|lifemax|random)\b',hit):return value
        parts[0]='('+hit+') + min(30, max(0, floor(('+hit+') * 0.12)))'
    return ', '.join(parts)

def bopsaitama_balance(d,files):
    report={'hitDamage':0}
    for p in files:
        def change(n,k,h,b):
            if k!='state' or _bop25_field(b,'type').lower() not in ('hitdef','projectile'):return b
            damage=_bop25_field(b,'damage')
            if not damage:return b
            new=bopsaitama_hit_damage(damage)
            if new==damage:return b
            report['hitDamage']+=1
            return _bop25_set(b,'damage',new)
        _bop25_modify(p,change)
    print('Saitama modest hit damage buff:',json.dumps(report),flush=True)
    return report

def bopsaitama_selftest():
    assert bopsaitama_hit_damage('100, 20')=='112, 20'
    assert bopsaitama_hit_damage('500, 40')=='530, 40'
    assert bopsaitama_hit_damage('0, 0')=='0, 0'
    assert bopsaitama_hit_damage('-10, 0')=='-10, 0'
    assert bopsaitama_hit_damage('enemy, LifeMax, 0')=='enemy, LifeMax, 0'
    assert bopsaitama_hit_damage('random, 0')=='random, 0'
    assert bopsaitama_hit_damage('var(2) := 100, 0')=='var(2) := 100, 0'
    assert bopsaitama_hit_damage('ifelse(var(2),100,50), 5')=='(ifelse(var(2),100,50)) + min(30, max(0, floor((ifelse(var(2),100,50)) * 0.12))), 5'
    print('Saitama damage buff static regression passed',flush=True)



# Build 301 flight recorder: Shibuya 3.5-4.0 GB WASM, 56 helpers,
# and stalls up to 28.7 seconds. Scope patches to the six active crossover packs.
# Absolute multipliers on original scripts, applied once after normalizing base stats.
BOP_CROSSOVER_DAMAGE={'kratos':.58,'sung_jinwoo':.52,'sukuna_heian':.55,
    'sukuna_shibuya':.48,'gojo':.58,'tanjiro':.52}
BOP_DOMAIN_ENTRIES={'gojo':{3000,3059,3075},'sukuna_heian':{29000,29001,40000,41000},
    'sukuna_shibuya':{13000,40000}}
BOP_CROSSOVER_BASIC={'gojo':{200,214,600},'sukuna_shibuya':{610,650},
    'kratos':{310,320}}

# The pack IDs are local. The two Sukunas arrive in separate incarnations
# and Kratos selects his move set at intro. Never change their costume vars.
BOP61_FORMS={
    # The timed giant form uses helper 161550 rather than a persistent var.
    'kratos':(161500,None,'Var(12) = 3 && NumHelper(161550) = 0',3000),
    'gojo':(2800,50,'Var(50) = 0 && NumHelper(2801) = 0',1000),
    'sung_jinwoo':(80231,3,'Var(3) = 0 && NumHelper(860) = 0',1000),
    'tanjiro':(9000,29,'Var(39) = 0 && Var(11) = 0 && Var(22) = 0 && Var(29) = 0 && Var(30) = 0 && NumHelper(761) = 0',1000),
}
BOP61_REST={'gojo':18,'tanjiro':24,'sukuna_shibuya':16,'sukuna_heian':14,'kratos':14,'sung_jinwoo':16}

# Only reviewed body animations with no hurtboxes at all. Coordinates are
# in the pack's own AIR space, taken from nearby standing/attacking frames.
# Leave blank frames, effects, custom victims and existing overrides alone.
BOP61_BOXES={
    'smoker_kaiser':({0},(-13,-65,12,2)),
    'gojo':({503},(-11,-48,11,-3)),
    'sukuna_shibuya':({120,220,310,41300,41301,4800,4501},(-11,-49,10,-2)),
    'sukuna_heian':({3599,21999},(-12,-53,12,-3)),
    'sung_jinwoo':({1003,1600,16002,1900,30300},(-11,-47,11,-1)),
    'kratos':({161500,161520,161521,161522,161523,161524,161525},(-67,-260,70,9)),
    'tanjiro':({1800,1801,1900,130004},(-12,-40,12,-2)),
}

def bop61_hurtboxes(key,path):
    actions,box=BOP61_BOXES.get(key,(set(),()))
    if not actions:return []
    raw=path.read_bytes().decode('latin1')
    fixed=[]
    def repair(section):
        header,newline,body=section.partition('\n')
        match=re.match(r'(?i)[ \t]*\[begin[ \t]+action[ \t]+(-?\d+)[ \t]*\]',header)
        if not match:return section
        n=int(match[1])
        if n not in actions or re.search(r'(?im)^\s*clsn2',body):return section
        # Kratos is normal sized during entry and exit. The active giant
        # uses the original proxy's bounds directly on his visible body.
        bounds=(-16,-60,15,2) if key=='kratos' and n==161500 else box
        def frame(f):
            return 'Clsn2: 1\n  Clsn2[0] = '+', '.join(map(str,bounds))+'\n'+f[0]
        out=re.sub(r'(?m)^[ \t]*\d+[ \t]*,[ \t]*\d+[ \t]*,',frame,body)
        if out!=body:fixed.append(n)
        return header+newline+out
    sections=re.split(r'(?m)^(?=[ \t]*\[)',raw)
    updated=''.join(repair(section) for section in sections)
    if fixed:path.write_bytes(updated.encode('latin1'))
    return fixed

def bop61_hit(body,mark):
    # Throws/custom victims have a separate release schedule. Ordinary hits
    # with 900 ticks of victim-only pause or 999 ticks of stun do not.
    if _bop25_field(body,'p2stateno') or re.search(r'(?i),\s*[NSH]T\b',_bop25_field(body,'attr')):return body
    for field,limit in [('ground.hittime',22),('air.hittime',25),('guard.hittime',12),
                        ('ground.slidetime',20),('guard.slidetime',12),('airguard.ctrltime',12)]:
        value=_bop25_field(body,field)
        if value.isdigit() and int(value)>limit:
            body=_bop25_set(body,field,str(limit));mark('stun')
    for field in ('pausetime','guard.pausetime'):
        m=re.fullmatch(r'(\d+)\s*,\s*(\d+)',_bop25_field(body,field))
        if m:
            own,other=map(int,m.groups())
            limit=min(12,own+5)
            if other>limit:
                body=_bop25_set(body,field,f'{min(own,12)}, {limit}');mark('hitPause')
    return body

def bop61_protection(key,n,t,v,b,mark):
    def tune(field,value):
        mark(t)
        return _bop25_set(b,field,value)
    if t=='nothitby' and n>=200 and not 5000<=n<6000:
        # Recurring Time=1 immunity is refreshed on every tick. Keep a
        # short startup, never carry a 9999-tick shield out of the attack.
        # Helpers and captured players running a foreign state are excluded.
        duration=_bop25_field(b,'time')
        if duration.lstrip('-').isdigit() and (int(duration)>6 or int(duration)<0):
            b=tune('time','ifelse(IsHelper || MoveType = H, '+duration+', 4)')
        b=_bop25_gate(b,'IsHelper || MoveType = H || RoundState != 2 || Time < 5')
    if n<0 and t=='hitoverride' and key in ('tanjiro','sukuna_shibuya','sung_jinwoo'):
        # Passive automatic counters must not break hitstun, charge or an
        # existing attack. Stamp actual successes, not failed random rolls.
        mark('autoCounter')
        b=_bop25_gate(b,'IsHelper || (Alive && RoundState = 2 && Ctrl && MoveType = I && InGuardDist && P2MoveType = A && GameTime >= Map(bop61_counter))')
        if key=='sung_jinwoo':b=tune('time','1')
    if key=='gojo':
        # These four damage reactions rolled an escape every tick before
        # HitOver. Neutral 503 is still a defensive option.
        if n in (5000,5001,5010,5011) and t=='changestate' and v=='503':
            return _bop25_gate(b,'!AILevel || Map(bop33_safe) > 0 || HitOver')
        if n==503 and t=='changestate' and v=='2929':
            return _bop25_gate(b,'!AILevel || Map(bop33_safe) > 0 || GameTime >= Map(bop61_move_2929)')
        if n==-2 and t=='varset' and _bop25_field(b,'v')=='4' and v=='0':
            b=b.rstrip()+'\ntrigger2 = Var(4) > 0 && NumHelper(2931) = 0\n\n'
        if n==-2 and t in ('nothitby','reversaldef'):
            b=_bop25_gate(b,'NumHelper(2931) > 0 && MoveType = I && Ctrl')
            if t=='nothitby':b=tune('time','1')
        if n==2931:
            # Infinity originally re-captured the opponent every 50 ticks
            # for 100 ticks, even if the opponent never attacked.
            if t=='projectile':return tune('type','Null')
            if t=='reversaldef':b=_bop25_gate(b,'Time < 18 && (Root, MoveType = I)')
            if t in ('helper','destroyself'):
                b=bop_crossover_timer(b,600,48)
        if n==2934 and t=='selfstate':b=bop_crossover_timer(b,100,16)
        if n==2934 and t=='changeanim' and v.lower()=='anim':return tune('type','Null')
        if n==500 and t=='changestate' and v not in ('501','ifelse(pos y < 0,50,0)'):
            # The charge itself contained a second AI dispatcher.
            b=_bop25_gate(b,'!AILevel || IsHelper || Map(bop33_safe) > 0')
        if n==-2 and t=='defencemulset':return tune('value','0.85')
    if key=='sung_jinwoo':
        if n in (7500,75011,4200) and t=='lifeadd' and v in ('100','1000'):
            if n==75011:return tune('type','Null')
            b=tune('value','360' if n==7500 else '160')
            return tune('persistent','0')
        if n==500 and t=='poweradd' and v=='70':return tune('value','20')
        if n==-3 and t=='varset' and _bop25_field(b,'v')=='3' and v=='0':
            b=b.rstrip()+'\ntrigger2 = AILevel > 0 && Var(3) = 1 && NumHelper(860) = 0\n\n'
    if key=='kratos':
        # The invisible proxy checked helper 10080 but spawned 161580 on
        # every tick. Damage now lands directly on the body's Clsn2 boxes.
        if n==-3 and t=='helper' and _bop25_field(b,'stateno')=='161580':return tune('type','Null')
        if n==-3 and t=='lifeadd' and v.lower()=='-var(16)':return tune('type','Null')
        if n in (161500,161549) and t=='changestate':b=bop_crossover_timer(b,400,68)
        if n==161550 and t=='destroyself':
            b=bop_crossover_timer(b,1000,300).rstrip()+'\ntrigger2 = Root, StateNo != [161501,161507]\n\n'
        if n==161501 and t=='changestate' and v=='161505':
            b=_bop25_gate(b,'!AILevel || (NumHelper(161550) && Time >= 16 && P2MoveType != H && P2StateType != L)')
        if n==20335 and t=='changestate' and v=='20350':b=bop_crossover_timer(b,395,65)
        if n in (2420,2422) and t=='changeanim':b=_bop25_gate(b,'Time = 0')
    if key=='sukuna_shibuya' and t=='hitdef' and n in (2505,14005,4700,4809):
        if _bop25_field(b,'p2stateno') in ('2507','340','4701','4812'):
            b=tune('pausetime','4, 8')
    if key in ('sukuna_heian','sukuna_shibuya'):
        if n==-2 and t=='nothitby' and v.upper().startswith('SCA'):
            b=_bop25_gate(b,'!Ctrl && MoveType != H && Time < 6')
        if n==397 and t=='hitoverride':b=_bop25_gate(b,'Time < 16')
        if n==397 and t=='changestate' and v=='398':
            b=bop_crossover_timer(b,100,32)
        if key=='sukuna_heian' and n==490 and t=='lifeadd':return tune('value','4')
    if key=='tanjiro':
        # 1810 repeatedly sent the opponent into two-tick victim state
        # 54755 every other tick. Leave a real gap between pulses.
        if n==1810 and t=='hitdef' and _bop25_field(b,'p2stateno')=='54755':
            b=tune('trigger1','TimeMod = 10, 1')
        if n==1810 and t=='destroyself':b=bop_crossover_timer(b,200,120)
        # The water combo kept the opponent in 54756 for ten repeats,
        # then subtracted another 35% of max HP across four victim states.
        if 30200<=n<=30420 and t=='changestate' and v=='3001':
            b=tune('trigger1','Var(26) >= 4')
        if n==54756 and t=='selfstate':b=bop_crossover_timer(b,60,22)
        if n in (7583005,7583006,7583007,7583008,4031,583009) and t=='lifeadd':
            if v.lower()=='-lifemax/5':b=tune('value','-LifeMax / 12')
            if v.lower()=='-lifemax/20':b=tune('value','-LifeMax / 50')
        # The visual helpers last 1200 ticks. A persistent ReversalDef on
        # them caught attacks for that entire duration, even during stun.
        if n in (13805,13951) and t=='reversaldef':return tune('type','Null')
        if n==-2 and t=='selfstate' and v=='900':
            b=_bop25_gate(b,'Ctrl && MoveType = I && InGuardDist && GameTime >= Map(bop61_counter)')
        if n==-3 and t=='attackmulset':return tune('value','1.10')
        if n==-3 and t=='defencemulset':return tune('value','0.9')
        if n==-3 and t=='nothitby':b=_bop25_gate(b,'StateNo = 3000 || StateNo = 43000')
        if n==-2 and t=='powerset' and v.lower()=='powermax':
            b=tune('type','PowerAdd')
            return tune('value','1')
        if n==9300 and t=='lifeset':return tune('value','LifeMax / 10')
        if n in (1720,45633):
            if t=='lifeset' and v=='0':return tune('value','Life - ceil(LifeMax * 0.06)')
            if t in ('changestate','selfstate') and v=='5150':
                b=tune('type','SelfState')
                if n==45633:b=b.rstrip()+'\ntrigger2 = Time >= 2\n'
                return tune('value','ifelse(Alive,5050,5150)')
    return b


def bop61_preparation(key,kind,num,original):
    if kind=='form' and key in BOP61_FORMS and num==BOP61_FORMS[key][0]:
        _,_,conditions,cost=BOP61_FORMS[key]
        gates=[conditions,'Power >= '+str(cost),'StateType = S','!InGuardDist','P2BodyDist X > 65']
    elif kind=='charge' and num==(20500 if key=='kratos' else 500):
        gates=['StateType = S','Power < PowerMax','P2BodyDist X >= 75']
        if key=='kratos':gates+=['Var(12) = 2']
        if key=='gojo':gates+=['Var(2) = 0']
        if key=='tanjiro':gates+=['Var(22) = 0','NumHelper(560) = 0']
    else:return original
    body='type = ChangeState\n'+''.join('triggerall = '+g+'\n' for g in gates)+'trigger1 = Ctrl\nvalue = '+str(num)+'\n'
    return bop28_clone(key,kind,num,body,audited=False,universal=True)


# Shared cooldowns include the conditional ground/air dispatchers which the
# literal-only catalog cannot see. Use actual state starts, never AI attempts.
BOP61_FAMILIES={
    'gojo':[(840,(2929,2935)),(360,(503,)),(180,(250,254,255)),(100,(200,209,214)),(100,(600,601,602)),(210,(2900,29000))],
    'sukuna_shibuya':[(225,(220,10200)),(120,(10060,10500)),(300,(4900,)),(240,(11200,))],
    'sukuna_heian':[(210,(600,615)),(110,(300,320))],
    'kratos':[(330,(1050,1460)),(105,(20200,20300,20400)),(120,(20600,)),(480,(201100,20330,20430))],
    'tanjiro':[(100,(200,30200,40200)),(100,(300,30300,40300)),(120,(600,610,630))],
    'sung_jinwoo':[(110,(200,100200)),(110,(400,100400)),(240,(1600,16002)),(180,(1400,14002))],
}
BOP61_COUNTERS={'sukuna_heian':(397,),'sukuna_shibuya':(397,60,10060,65,10065),
                'tanjiro':(1503,113350,900,41500,41504),'sung_jinwoo':(600010,)}

def bop61_pressure(key,files,profile):
    families={n:('bop61_move_'+str(group[0]),delay) for delay,group in BOP61_FAMILIES[key] for n in group}
    counters=BOP61_COUNTERS.get(key,())
    charges=set(profile['charge'])
    forms=set(profile['form'])
    attacks={n for kind in ('super','special','counter') for n in profile[kind]}
    entries=0
    def adjust(n,k,h,b):
        nonlocal entries
        if k=='statedef':
            stamps=[]
            if n in families:stamps.append(families[n])
            if n in counters:stamps.append(('bop61_counter',210))
            for name,delay in stamps:
                b=b.rstrip()+'\n'+bop6_controller_text(n,'entry cooldown','MapSet',[
                    ('triggerall','!IsHelper && RoundState = 2'),('trigger1','Time = 0'),
                    ('map','"'+name+'"'),('value','GameTime + '+str(delay)),('ignorehitpause','1'),('persistent','0')])
            return b
        if n not in (-1,-2,-3) or _bop25_field(b,'type').lower() not in ('changestate','selfstate'):return b
        tr=' '.join(x for _,x in bop28_triggers(b))
        if not re.search(r'(?i)\bctrl\b',tr) and not (key=='sukuna_shibuya' and _bop25_field(b,'value')=='11200'):return b
        value=_bop25_field(b,'value')
        generated='BOP28 ' in h
        # Leave guarding, jumps, dashes, landing, knockdown recovery and
        # foreign state exits alone. No re-evaluation of random expressions.
        if value.isdigit():
            dest=int(value)
            if dest in charges or dest in forms:
                if generated:return b
                # Use the ranked route for CPU preparation. Native keyboard
                # and compatibility routes remain available.
                return _bop25_gate(b,'IsHelper || !AILevel || Map(bop33_safe) > 0')
            if dest<200 or dest in (501,20501,20060,20065,20070,2060,2070,232360,232370) or 5000<=dest<6000:return b
            if not generated and not re.search(r'(?i)\b(?:ailevel|command)\b',tr):return b
            attacks.add(dest)
            targets={dest}
        else:
            if ':=' in value:return b
            targets={int(x) for x in re.findall(r'\b\d+\b',value) if int(x)>=200}
            targets-={2060,2070,20060,20065,20070,232360,232370,5200,5210}
            if not targets:return b
        gates=['MoveType != H','Map(bop297_rest) <= 0','P2StateType != L']
        if key=='tanjiro' and re.search(r'(?i)numhelper\(700\)',tr):gates+=['Ctrl || (MoveType = A && MoveContact)']
        if key=='sukuna_shibuya' and value=='11200':gates+=['Ctrl','Power >= 1000','NumHelper(11204) = 0']
        if targets.intersection(counters):gates.append('GameTime >= Map(bop61_counter)')
        gates.extend('GameTime >= Map('+name+')' for name in sorted({families[x][0] for x in targets if x in families}))
        if not generated:
            # Some imported AI rolls exceed 999 at max skill. Give ranking
            # the first opportunity and sample native fallbacks independently.
            gates+=['Random < 175','(Map(bop33_save) <= 0 || Power >= PowerMax * 0.75 || P2BodyDist X < 55 || InGuardDist)']
        bypass='IsHelper || !AILevel || RoundState != 2 || Map(bop33_safe) > 0'
        if re.search(r'(?i)\bmove(?:hit|contact|guarded)\b',tr):
            bypass+=' || (MoveType = A && MoveContact)'
        entries+=1
        return _bop25_gate(b,bypass+' || ('+' && '.join(gates)+')')
    for p in files:_bop25_modify(p,adjust)
    if entries==0:raise ValueError(key+': no CPU entry guards')
    return {'states':sorted(attacks-forms-charges),'entries':entries,'restTicks':BOP61_REST[key]}


def bop_crossover_catalog(key,catalog,known):
    if key in BOP61_FORMS:
        n,var,_,cost=BOP61_FORMS[key]
        catalog[n].update(kind='form',candidate=True,source='profile',costEvidence=cost,universalForm=[var,1] if var is not None else None)
    for n in BOP_CROSSOVER_BASIC.get(key,set()):
        item=catalog.get(n)
        if item and item.get('kind')=='super' and not item.get('costEvidence'):
            item.update(kind='attack',candidate=False)
            for seq in known.values():
                if n in seq:seq.remove(n)

def bop_crossover_timer(body,old,new):
    # Replace only literal Time predicates, not damage, animation IDs or power.
    return re.sub(r'(?im)^([ \t]*trigger(?:all|\d+)[ \t]*=[ \t]*time\s*(?:>=|<=|=|>|<)\s*)'+str(old)+r'(?=[ \t]*(?:;|\r?$))',lambda m:m[1]+str(new),body)

GOJO_CAPTURES = {3007: 3004, 3062: 3060}

def bop_gojo_domain_damage(state):
    # The projectile only captures. Pay the first pulse on confirmed capture,
    # then keep the cooldown on the victim across exits and repeat captures.
    # The helper keeps its ID while fading, so check its state as well.
    helper = GOJO_CAPTURES[state]
    pulse = f"""triggerall = !IsHelper && RoundState = 2
triggerall = enemy, NumHelper({helper}) > 0
triggerall = enemy, Helper({helper}), StateNo = {helper}
trigger1 = GameTime >= Map(bop_void_next)"""
    return f"""
[State {state}, BOP bounded domain damage]
type = LifeAdd
triggerall = Life > 1
{pulse}
value = -30
kill = 0
absolute = 1

[State {state}, BOP domain pulse cooldown]
type = MapSet
{pulse}
map = "bop_void_next"
value = GameTime + 45

"""

def bop_crossover_controller(key,n,k,h,b,report):
    if n is None:return b
    domain=BOP_DOMAIN_ENTRIES.get(key,set())
    def mark(label):report[label]=report.get(label,0)+1
    if k=='statedef':
        extra=''
        if key=='kratos' and n==161549:
            # The transformation already paid three bars on entry.
            b=_bop25_set(b,'poweradd','0')
        if n in domain:
            extra+='\n[State %d, BOP domain recovery stamp]\ntype = MapSet\ntriggerall = !IsHelper && RoundState = 2\ntrigger1 = Time = 0\nmap = "bop_domain_until"\nvalue = GameTime + 1080\nignorehitpause = 1\npersistent = 0\n\n'%n
        # Preserve authored transition/cleanup paths, with a bounded fallback
        # even if an HP-dependent condition or animation never completes.
        exits={'sukuna_heian':{40010:40015,20011:20012,20015:20012},
               'sukuna_shibuya':{40010:40015,50010:50015}}
        dest=exits.get(key,{}).get(n)
        if dest is not None:
            extra+='\n[State %d, BOP bounded domain cleanup]\ntype = ChangeState\ntriggerall = IsHelper\ntrigger1 = Time >= 360\ntrigger2 = RoundState != 2\nvalue = %d\nignorehitpause = 1\n\n'%(n,dest);mark('domainCleanup')
        drain={'sukuna_heian':{40012,30000},'sukuna_shibuya':{40012,30005}}
        if n in drain.get(key,set()):
            extra+='\n[State %d, BOP bounded domain child]\ntype = DestroySelf\ntriggerall = IsHelper\ntrigger1 = Time >= 420\ntrigger2 = RoundState != 2\nignorehitpause = 1\n\n'%n;mark('domainChild')
        if key=='gojo' and n in GOJO_CAPTURES:
            extra+=bop_gojo_domain_damage(n);mark('domainPulse')
        return b.rstrip()+'\n'+extra if extra else b
    if k!='state':return b
    t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
    tr=' '.join(x for _,x in bop28_triggers(b))
    b=bop61_protection(key,n,t,v,b,mark)
    v=_bop25_field(b,'value')
    if key=='gojo' and n in GOJO_CAPTURES and t=='selfstate':
        helper=GOJO_CAPTURES[n]
        if re.sub(r'\s+','',_bop25_field(b,'trigger1')).lower()==f'enemy,numhelper({helper})=0' and not _bop25_field(b,'trigger2'):
            b=_bop25_set(b,'trigger2',f'enemy, Helper({helper}), StateNo != {helper}')
            mark('domainRelease')
    factor=BOP_CROSSOVER_DAMAGE[key]
    if n in (-1,-2,-3) and t in ('changestate','selfstate') and v.isdigit() and int(v) in domain:
        b=_bop25_gate(b,'IsHelper || GameTime >= Map(bop_domain_until)');mark('domainEntry')
    # Keep all normal techniques, cinematic animations, and original form gates.
    if t in ('hitdef','projectile'):
        damage=_bop25_field(b,'damage')
        if damage:
            scaled=bopdb_scaled_damage(damage,factor)
            parts=bopgarou_damage_parts(scaled)
            if parts and re.fullmatch(r'\d+',parts[0]) and int(parts[0])>140:
                parts[0]='140';scaled=', '.join(parts)
            if key=='sukuna_shibuya' and n==13055 and parts and parts[0].isdigit() and int(parts[0])>5:
                scaled='5, 1'
            if scaled!=damage:b=_bop25_set(b,'damage',scaled);mark('hitDamage')
        b=bop61_hit(b,mark)
        if key=='gojo' and n in (3004,3060) and t=='projectile':
            b=_bop25_gate(b,'Time % 6 = 0')
            b=_bop25_set(b,'projremovetime','2');mark('domainCaptureThrottle')
    # Reviewed instant-KO expressions; avoid touching positive healing or
    # arbitrary LifeSet used to restore a saved victim HP value.
    if t in ('targetlifeadd','lifeadd') and v:
        expr=re.sub(r'\s+','',v).lower()
        if t=='targetlifeadd' and expr in ('-lifemax','-target,lifemax','-enemy,life'):
            b=_bop25_gate(b,'NumTarget > 0')
            b=_bop25_set(b,'value','-ceil((target,LifeMax) * 0.08)')
            b=_bop25_set(b,'persistent','0');mark('instantKO');return b
        if t=='lifeadd' and expr=='-lifemax':
            b=_bop25_set(b,'value','-ceil(LifeMax * 0.08)')
            b=_bop25_set(b,'persistent','0');mark('instantKO');return b
        if re.fullmatch(r'-\d+',v) and (int(v)<-15 or t=='targetlifeadd' and int(v)<0):
            b=_bop25_set(b,'value',str(-max(1,min(180,round(-int(v)*factor)))));mark('directDamage')
        elif v.startswith('-') and ':=' not in v and ('lifemax' in expr or 'random' in expr):
            b=_bop25_set(b,'value','ceil(('+v+') * '+str(factor)+')');mark('dynamicDamage')
        elif key=='kratos' and t=='targetlifeadd' and re.fullmatch(r'(?i)floor\(-\d+\*fvar\(10\)\)',expr):
            b=_bop25_set(b,'value','ceil(('+v+') * '+str(factor)+')');mark('dynamicDamage')
    if key=='tanjiro' and t=='lifeset' and re.fullmatch(r'(?i)life\s*-\s*\(\s*lifemax\s*/\s*\d+(?:\.\d+)?\s*\)',v):
        b=_bop25_set(b,'value','Life - ceil((Life - ('+v+')) * '+str(factor)+')');mark('victimDamage')
    if key=='gojo' and n in (3004,30004):
        b=bop_crossover_timer(b,2000,360)
    if key=='gojo' and n in (3004,3060) and t=='assertspecial':
        b,count=re.subn(r'(?im)^[ \t]*flag(?:\d+)?\s*=\s*timerfreeze[ \t]*(?:;[^\r\n]*)?(?:\r?\n|$)','',b)
        if count:mark('domainTimerFreeze')
    if key.startswith('sukuna_') and n in domain and t in ('pause','superpause'):
        old=_bop25_field(b,'time')
        if old.isdigit() and int(old)>120:
            b=_bop25_set(b,'time','120')
            move=_bop25_field(b,'movetime')
            if move.isdigit() and int(move)>120:b=_bop25_set(b,'movetime','120')
            b=_bop25_set(b,'persistent','0');mark('domainPause')
    if key=='sukuna_shibuya' and n==13000:
        # Compress the source's 1500-tick sequence without skipping its
        # shrine onset, repeated slash phase, final slash or authored exit.
        for old,new in ((1485,645),(1490,650),(1495,655),(1499,659),(1500,660)):
            b=bop_crossover_timer(b,old,new)
        b=re.sub(r'(?im)(time\s*=\s*\[)\s*500\s*,\s*1485\s*\]',r'\g<1>310,645]',b)
        if t=='helper' and _bop25_field(b,'id') in ('13003','13004'):
            b=re.sub(r'(?im)(timemod\s*=\s*)[38]\s*,\s*0',r'\g<1>10,0',b);mark('slashThrottle')
    if key=='sukuna_shibuya' and n==13003 and t=='helper' and _bop25_field(b,'stateno')=='998':
        b=_bop25_gate(b,'NumHelper(1) < 2')
        b=re.sub(r'(?i)time\s*%\s*4\s*=\s*0','Time % 10 = 0',b);mark('slashFX')
    # Bound repetitive spawn controllers only; never cap one-shot transforms,
    # summons or finite cinematic entry helpers.
    if t=='helper' and _bop25_field(b,'persistent')!='0':
        hid=_bop25_field(b,'id')
        if hid.isdigit() and re.search(r'(?i)\b(?:gametime|time)\s*%|\btimemod\b',tr):
            cap=2 if key in BOP_DOMAIN_ENTRIES else 3
            b=_bop25_gate(b,'NumHelper('+str(int(hid))+') < '+str(cap));mark('repeatHelper')
    # A neutral CPU can bank meter rather than immediately spending it on
    # another free basic attack; humans, defence, hit cancels and helpers stay intact.
    if n in (-1,-2,-3) and t in ('changestate','selfstate') and v.isdigit() and 200<=int(v)<500 and int(v) not in domain:
        b=_bop25_gate(b,'!AILevel || IsHelper || !Ctrl || MoveType != I || InGuardDist || P2MoveType = A || Map(bop33_safe) > 0 || Power >= PowerMax * 0.55 || GameTime % 4 = 0');mark('meterOpening')
    return b

def bop_crossover_balance(d,files):
    refs=bop27_def(d)
    stats=bop27_data(bop27_path(d,refs['cns']),{'attack':lambda x:min(x,100),'defence':lambda x:min(x,100)})
    report={'stats':stats,'hurtboxes':bop61_hurtboxes(d.name,bop27_path(d,refs['anim']))}
    for p in files:
        _bop25_modify(p,lambda n,k,h,b:bop_crossover_controller(d.name,n,k,h,b,report))
    if d.name=='kratos':
        # Only the JUS move set authors state 20500. Keep every other
        # intro selection in its own idle animation while building power.
        report['alternateCharge']=bopstreet_charge(d,files,condition='Var(12) != 2',animation='Var(11)')
    if d.name in ('gojo','sung_jinwoo'):
        # Leave native Name intact: Gojo's domain clash compares it.
        p=d/(d.name+'.def');raw=p.read_text(encoding='latin1')
        label={'gojo':'Satoru Gojo','sung_jinwoo':'Sung Jinwoo'}[d.name]
        raw,count=re.subn(r'(?im)^([ \t]*displayname[ \t]*=)[^\r\n]*',lambda m:m[1]+' "'+label+'"',raw,count=1)
        if count:p.write_bytes(raw.encode('latin1'))
    print('Crossover source audit:',d.name,json.dumps(report),flush=True)
    return report

def bop_crossover_selftest():
    r={}
    hit='type = HitDef\ndamage = 100, 20\n'
    assert _bop25_field(bop_crossover_controller('kratos',1000,'state','',hit,r),'damage')=='58, 12'
    instant='type = TargetLifeAdd\ntrigger1 = MoveHit\nvalue = -enemy,life\n'
    out=bop_crossover_controller('sung_jinwoo',4102,'state','',instant,r)
    assert _bop25_field(out,'persistent')=='0' and '0.08' in out and 'NumTarget > 0' in out
    out=bop_crossover_controller('gojo',3004,'state','','type = ChangeState\ntrigger1 = time >= 2000\nvalue = 3005\n',r)
    assert 'time >= 360' in out and 'value = 3005' in out
    out=bop_crossover_controller('gojo',3007,'statedef','','type = S\n',r)
    assert 'NumHelper(3004)' in out and 'kill = 0' in out
    out=bop_crossover_controller('sukuna_shibuya',13000,'state','','type = Helper\ntrigger1 = time =[500,1485]\ntrigger1 = timemod = 3,0\nid = 13004\nstateno = 13004\n',r)
    assert '[310,645]' in out and 'NumHelper(13004) < 2' in out
    assert bop_crossover_controller('kratos',200,'state','','type = LifeAdd\nvalue = 100\n',r)=='type = LifeAdd\nvalue = 100\n'
    print('Crossover static damage, domain and spawn regression passed',flush=True)

# The original Shibuya SFF has ~2.4 GiB of decoded sprite pixels. Crop only
# fully transparent indexed margins of large, unlinked, non-overlapping PNG
# records. BOP2 stores identical remaining palette indices, with the origin
# moved by the exact crop offset. No visible pixels/animation frames removed.
def bop_crossover_trim(raw):
    from PIL import Image
    report={'trimmed':0,'savedDecodedBytes':0}
    if len(raw)<512 or raw[:12]!=b'ElecbyteSpr\0' or raw[15]!=2:return raw,report
    so,count,po,pc,lo,ll,to,tl=struct.unpack_from('<8I',raw,36)
    if not 0<count<=100000 or pc>100000 or so+28*count>len(raw) or po+16*pc>len(raw):return raw,report
    rows=[struct.unpack_from('<4H2hHBBIIHH',raw,so+28*i) for i in range(count)]
    linked={r[6] for r in rows if not r[10]}
    spans=[(0,512,-1),(so,so+28*count,-1),(po,po+16*pc,-1)]
    for i in range(pc):
        off,size=struct.unpack_from('<II',raw,po+16*i+8)
        if size:spans.append((lo+off,lo+off+size,-1))
    for i,r in enumerate(rows):
        off,size,flags=r[9],r[10],r[12]
        start=(to if flags&1 else lo)+off
        if size:spans.append((start,start+size,i))
    if any(a<0 or b>len(raw) or a>b for a,b,_ in spans):return raw,report
    bad=set();end=-1;prev=-1
    for a,b,i in sorted(spans):
        if a<end:bad.update((i,prev))
        if b>end:end,prev=b,i
    out=None
    for i,(g,n,w,h,x,y,link,fmt,depth,off,size,pal,flags) in enumerate(rows):
        if i in linked or i in bad or g==9000 or fmt!=10 or depth!=8 or not 100000<=w*h<=16*1024**2 or size<37:continue
        start=(to if flags&1 else lo)+off;png=raw[start+4:start+size]
        if png[:8]!=b'\x89PNG\r\n\x1a\n' or png[24:26]!=b'\x08\x03':continue
        try:
            with Image.open(io.BytesIO(png)) as im:
                if im.mode!='P' or im.size!=(w,h):continue
                im.load()
                box=im.point([0]+[255]*255,'L').getbbox()
                if not box:continue
                a,b,c,d=box;nw,nh=c-a,d-b
                if nw*nh>w*h*.75 or not(-32768<=x-a<=32767 and -32768<=y-b<=32767):continue
                cropped=im.crop(box).tobytes()
                encoded=b'BOP2'+zlib.compress(cropped,6)
                if len(encoded)>size:continue
                # Exact reconstruction of the original indexed image.
                restored=Image.new('P',(w,h),0);restored.paste(Image.frombytes('P',(nw,nh),cropped),(a,b))
                if restored.tobytes()!=im.tobytes():continue
        except (OSError,ValueError,zlib.error):continue
        if out is None:out=bytearray(raw)
        pos=so+28*i
        struct.pack_into('<2H2h',out,pos+4,nw,nh,x-a,y-b)
        out[pos+14]=20;struct.pack_into('<I',out,pos+20,len(encoded))
        out[start:start+size]=encoded+b'\0'*(size-len(encoded))
        report['trimmed']+=1;report['savedDecodedBytes']+=w*h-nw*nh
    return (bytes(out) if out is not None else raw),report

def bop_crossover_trim_selftest():
    from PIL import Image
    im=Image.new('P',(512,256),0);im.putpalette([0,0,0,255,0,0]+[0]*762)
    im.paste(1,(200,100,300,200));buf=io.BytesIO();im.save(buf,format='PNG')
    payload=b'\0'*4+buf.getvalue()
    raw=bytearray(540+len(payload));raw[:12]=b'ElecbyteSpr\0';raw[15]=2
    struct.pack_into('<8I',raw,36,512,1,540,0,540,len(payload),540+len(payload),0)
    struct.pack_into('<4H2hHBBIIHH',raw,512,123,0,512,256,256,200,0,10,8,0,len(payload),0,0)
    raw[540:]=payload
    out,r=bop_crossover_trim(bytes(raw))
    assert r['trimmed']==1 and r['savedDecodedBytes']==512*256-10000
    assert struct.unpack_from('<2H2h',out,516)==(100,100,56,100)
    assert zlib.decompress(out[544:540+struct.unpack_from('<I',out,532)[0]])==bytes([1])*10000
    print('Lossless indexed margin trim regression passed',flush=True)



# V6 source rehabilitation: inspect the actual loaded CNS/CMD/AIR/SFF inputs,
# not sampled fight states or guesses from character names. This pass is
# restricted to the six active checksum-locked crossover packs.
BOP6_MISSING_LOCAL={
    'sukuna_shibuya':{200,299,1000,1050,1100,1102,1150,1400,1402,1500,3100,3200,10401,11998,11999,98100,21999,30191,98000,1170,1701,1702,17020,17021,112004,130050,21301},
    'sung_jinwoo':{601,603,351,1515,591},
    'tanjiro':{1313,1960,1965,13801},
    'kratos':{8021,8022,8023,8014,8024,15110,15101,7031,7032,2430},
    'gojo':{15000},
    'sukuna_heian':{9935,750,790,15600,33001,27000,290001},
}
# Exact root states with broken or excessively long lifecycles in the original
# source. A finite recovery is appended BEFORE native controllers, but only
# fires after the authored sequence has had ample time to finish.
BOP6_ROOT_EXITS={
    'sukuna_shibuya':{398:(24,0),399:(160,50),13000:(720,50),13055:(340,50),40000:(540,0)},
    'sukuna_heian':{397:(105,398),398:(24,0),399:(160,50),41000:(540,0),40000:(600,0),3910:(240,0)},
    'tanjiro':{1503:(180,0),41501:(240,0)},
    'kratos':{1600:(240,0),20500:(420,20501)},
    'sung_jinwoo':{4100:(170,0),4101:(180,4102),4102:(230,50),7500:(240,0)},
}
BOP6_CAPTURE_EXITS={'gojo':{3007:360,3062:250},
                    'kratos':{2420:42,2422:24},
                    'sukuna_shibuya':{2507:75,340:60,4701:35,4702:85,4812:90},
                    'sung_jinwoo':{4104:185,4103:85},
                    'tanjiro':{41502:80,41503:195,41505:80}}
# These helper families are referenced by the reviewed root sequences. Their
# original cleanup remains authoritative; this is an upper bound if that
# cleanup depends on an animation/parent which no longer exists.
BOP6_HELPER_EXITS={
    'sukuna_shibuya':{13003:120,13004:120,13005:70,11202:420},
    'sukuna_heian':{41002:420,41003:420,40015:180},
    'tanjiro':{1550:120,1555:120,23451550:190},
    'kratos':{20505:90},
    'sung_jinwoo':{4130:210,8100:180},
    'gojo':{3005:150,3061:150},
}

def bop6_controller_text(n,label,typ,fields):
    return '\n[State %d, BOP6 %s]\ntype = %s\n%s\n\n'%(n,label,typ,'\n'.join(k+' = '+v for k,v in fields))

def bop6_prepare_source(d,refs,files):
    report={}
    def mark(k):report[k]=report.get(k,0)+1
    key=d.name
    # Gojo's original CMD has >40 ChangeState controllers with a second
    # type=PlaySnd but NO separate sound parameters. They are not two valid
    # controllers. Preserve the genuine ChangeState, value and every trigger.
    if key=='gojo':
        def fix(n,k,h,b):
            if k!='state' or n!=-1 or _bop25_field(b,'type').lower()!='changestate':return b
            if not _bop25_field(b,'value').isdigit():return b
            if len(re.findall(r'(?im)^[ \t]*type[ \t]*=',b))!=2:return b
            b,c=re.subn(r'(?im)^[ \t]*type[ \t]*=[ \t]*playsnd[ \t]*(?:;[^\r\n]*)?(?:\r?\n|$)','',b)
            if c:mark('duplicateCommandType')
            return b
        _bop25_modify(bop27_path(d,refs['cmd']),fix)
    defs={n for p in files for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')) if k=='statedef'}
    if key=='sukuna_shibuya' and 397 not in defs:
        # The source CMD and IA both enter 397, but the author omitted the
        # StateDef. Actions 398 and the counter 399 exist in this exact pack.
        # Restore the missing defensive stance using its own sprites and
        # counter route, not an imported copy of Heian's character variables.
        if not {398,399}<=defs:raise ValueError('Shibuya counter dependencies missing')
        air=bop27_path(d,refs['anim']).read_bytes().decode('latin1')
        if not bop50_section(air,'Begin Action 398'):raise ValueError('Shibuya counter animation missing')
        p=next(p for p in files if any(n==398 and k=='statedef' for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1'))))
        stance=r'''
[Statedef 397]
type = S
movetype = I
physics = S
ctrl = 0
anim = 398
velset = 0,0
facep2 = 1

[State 397, BOP6 finite counter window]
type = HitOverride
triggerall = !IsHelper && RoundState = 2 && Alive
trigger1 = Time < 36
attr = SCA, NA, SA, HA, NP, SP, HP, NT, ST, HT
slot = 0
stateno = 399
time = 1
forceair = 0

[State 397, BOP6 counter recovery]
type = ChangeState
trigger1 = Time >= 42
trigger2 = RoundState != 2
value = 398
ctrl = 0

'''
        p.write_bytes(p.read_bytes()+stance.encode('latin1'));defs.add(397);mark('restoredCounter')
    # The input inventory is taken from the DEF-loaded files; unresolved
    # shared/engine references are not assumed to be local. Only the reviewed
    # missing literal IDs are eligible for a fallback.
    missing=BOP6_MISSING_LOCAL[key]-defs
    def adjust(n,k,h,b):
        if k!='state':return b
        t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
        dest=_bop25_field(b,'stateno') if t in ('helper','hitoverride') else v
        if t in ('helper','hitoverride','changestate','selfstate') and dest.isdigit() and int(dest) in missing:
            mark('missingLocalRoute')
            if t in ('helper','hitoverride') or n in (-1,-2,-3):
                # The asset/state never existed. Do not create an undefined
                # helper or send a CPU/player into an empty root state.
                return _bop25_set(b,'type','Null')
            if n is not None and n>=0:
                # Existing positive-state transition was supposed to exit
                # here. Use separate root and helper recovery with the same
                # trigger conditions; never strand a helper in standing 0.
                cleanup=_bop25_gate(_bop25_set(b,'type','DestroySelf'),'IsHelper')
                root=_bop25_gate(_bop25_set(_bop25_set(_bop25_set(b,'type','SelfState'),'value','ifelse(StateType = A,50,0)'),'ctrl','1'),'!IsHelper')
                return cleanup+'\n[State %d, BOP6 missing destination recovery]\n'%n+root
        if key=='sukuna_shibuya' and n in (-1,-2,-3) and t in ('changestate','selfstate') and v=='397':
            # The copied IA route used to interrupt any state on any enemy
            # attack, even while already executing a cinematic or being hit.
            b=_bop25_gate(b,'!IsHelper && Alive && RoundState = 2 && Ctrl && StateType != A && MoveType = I && Power >= 500')
            b=_bop25_gate(b,'InGuardDist && P2BodyDist X < 90 && GameTime >= Map(bop6_counter_until)')
            mark('counterEntry')
        return b
    for p in files:_bop25_modify(p,adjust)
    # Use only the authored activation states. Their native helpers/variables
    # own the mode, and the planner observes the same flag to avoid toggling off.
    if key in BOP61_FORMS:
        dest,_,conditions,cost=BOP61_FORMS[key]
        if dest not in defs:raise ValueError(key+': reviewed mode destination absent')
        insertion=next((p for p in files if any(n==-2 and k=='statedef' for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')))),None)
        if insertion:
            def mode(n,k,h,b):
                if n!=-2 or k!='statedef':return b
                return b.rstrip()+'\n'+bop6_controller_text(n,'native mode entry','ChangeState',[
                    ('triggerall','!IsHelper && AILevel > 0 && Alive && RoundState = 2 && Ctrl && MoveType = I && StateType = S'),
                    ('triggerall',conditions),('triggerall','Power >= '+str(cost)),
                    ('trigger1','!InGuardDist && P2MoveType != A && P2BodyDist X > 65 && Random < 28'),
                    ('value',str(dest)),('ctrl','0')])
            _bop25_modify(insertion,mode);mark('nativeModeEntry')
    return report

def bop6_air_repair(raw,keys):
    # Reconcile every AIR frame against the actual SFF directory. Keep
    # collision declarations, offsets, flips, durations, LoopStart, comments
    # and intentional negative-group blank frames byte-for-byte.
    from collections import defaultdict
    groups=defaultdict(list)
    for g,i in keys:groups[g].append(i)
    for a in groups.values():a.sort()
    rx=re.compile(r'(?m)^([ \t]*)(-?\d+)([ \t]*,[ \t]*)(-?\d+)([ \t]*,)')
    header=re.compile(r'(?im)^[ \t]*\[Begin[ \t]+Action[ \t]+(-?\d+)[ \t]*\][^\r\n]*')
    report={'missingFrames':0,'sameGroup':0,'sameAction':0,'unavailableArt':0,'affectedActions':0,'unavailableActions':[]}
    chunks=[];pos=0
    hits=list(header.finditer(raw))
    for idx,m in enumerate(hits):
        end=hits[idx+1].start() if idx+1<len(hits) else len(raw)
        chunks.append(raw[pos:m.end()]);pos=end;body=raw[m.end():end]
        frames=list(rx.finditer(body));pairs=[(int(x[2]),int(x[4])) for x in frames]
        valid=[i for i,p in enumerate(pairs) if p in keys]
        # A missing group cannot be recreated from unrelated artwork. For a
        # partly intact action hold the nearest surviving frame (within two
        # frame positions only); otherwise express the missing image as the
        # engine's explicit blank and record the action for manual art review.
        replacements=[];affected=False;unavailable=False
        for i,(g,n) in enumerate(pairs):
            if g<0 or (g,n) in keys:continue
            affected=True;report['missingFrames']+=1
            if groups.get(g):
                n=min(groups[g],key=lambda x:(abs(x-n),x));report['sameGroup']+=1
            elif valid:
                j=min(valid,key=lambda j:(abs(j-i),j))
                if abs(j-i)<=2:g,n=pairs[j];report['sameAction']+=1
                else:g,n=-1,0;report['unavailableArt']+=1;unavailable=True
            else:g,n=-1,0;report['unavailableArt']+=1;unavailable=True
            f=frames[i];replacements.append((f.start(),f.end(),f[1]+str(g)+f[3]+str(n)+f[5]))
        for a,z,value in reversed(replacements):body=body[:a]+value+body[z:]
        if affected:report['affectedActions']+=1
        if unavailable:report['unavailableActions'].append(int(m[1]))
        chunks.append(body)
    chunks.append(raw[pos:])
    return ''.join(chunks),report

def bop6_repair_air(d,refs):
    air=bop27_path(d,refs['anim'])
    # This helper enumerates both SFF1 and SFF2 including linked sprites.
    keys=set(bop50_sprite_sizes(bop27_path(d,refs['sprite']).read_bytes()))
    raw=air.read_bytes().decode('latin1');out,r=bop6_air_repair(raw,keys)
    if out!=raw:air.write_bytes(out.encode('latin1'))
    # A second pass must be a no-op; prevents warnings from residual missing
    # positive sprite IDs. No SFF data or frame timings have been modified.
    again,check=bop6_air_repair(out,keys)
    if again!=out or check['missingFrames']:raise ValueError(d.name+': unresolved AIR frame repair')
    return r

def bop_combat_timing(n,t,b,mark,*,form=False):
    if t=='assertspecial':
        b,changed=bopben_round_flags(b)
        if changed:mark('timerFreeze')
        # Do not leave a dead fighter or a helper preventing the end of
        # a round. Preserve the other flags and original intro/win art.
        if any(_bop25_field(b,k).lower()=='roundnotover' for k in ('flag','flag2','flag3')):
            b=_bop25_gate(b,'RoundState = 2 || (Alive && Time < 180 && !IsHelper)');mark('roundEnd')
    if t in ('pause','superpause'):
        # Negative-state global pause is especially hazardous because its
        # controller persists across root states. For positive states
        # retain a short cinematic pause, never a repeated global freeze.
        if n<0:
            mark('negativePause');return _bop25_set(b,'type','Null')
        old=_bop25_field(b,'time');move=_bop25_field(b,'movetime')
        cap=45 if t=='superpause' else 24
        if old.isdigit():
            # A timed transformation advances the owner to its form switch
            # during the pause. Cutting it short strands a vulnerable fighter
            # in a long startup (Furnace switches at tick 450).
            if form and t=='superpause' and move==old and int(old)<=700:
                cap=int(old)
            duration=min(int(old),cap)
            if int(old)>duration:b=_bop25_set(b,'time',str(duration));mark('pauseDuration')
            if move.isdigit() and int(move)>duration:b=_bop25_set(b,'movetime',str(duration))
        elif old and re.match(r'(?i)(?:cond\(|const\(|\d+\+)',old):
            # Stardust conditional durations and legacy expression-based pauses.
            b=_bop25_set(b,'time',f'min({cap},max(0,({old})))')
            if move==old:b=_bop25_set(b,'movetime',f'min({cap},max(0,({move})))')
            mark('pauseDuration')
        # Preserve the original trigger event but fire once per state.
        # No persistent freeze at Time=[35,50] or Time>=20.
        b=_bop25_set(b,'persistent','0');b=_bop25_gate(b,'RoundState = 2');mark('pauseLifecycle')
    return b

def bop6_runtime_source(d,files):
    key=d.name;report={}
    def mark(k):report[k]=report.get(k,0)+1
    def fields(*pairs):return list(pairs)
    def fix(n,k,h,b):
        if n is None:return b
        if k=='statedef':
            extra=''
            # Native charge exits in the old packs generally required the
            # human command, full power AND proximity, or exact power=3000.
            # Allow a CPU to exit at full meter, under pressure, or when its
            # safe charging window expires, through the real exit animation.
            if n==500 and key!='kratos':
                extra+=bop6_controller_text(n,'CPU charge release','ChangeState',fields(
                    ('triggerall','!IsHelper && AILevel > 0 && Alive && RoundState = 2'),
                    ('trigger1','Time >= 12 && Power >= PowerMax'),
                    ('trigger2','Time >= 35 && (InGuardDist || P2MoveType = A)'),
                    ('trigger3','Time >= 300'),
                    ('value','ifelse(Pos Y < 0,50,501)' if key=='gojo' else '501'),('ctrl','0')))
                mark('chargeExit')
            if key=='sukuna_shibuya' and n==397:
                extra+=bop6_controller_text(n,'counter cooldown','MapSet',fields(('triggerall','!IsHelper'),('trigger1','Time = 0'),('map','"bop6_counter_until"'),('value','GameTime + 180'),('ignorehitpause','1')))
            if n in BOP6_ROOT_EXITS.get(key,{}):
                limit,dest=BOP6_ROOT_EXITS[key][n]
                extra+=bop6_controller_text(n,'bounded root recovery','ChangeState',fields(('triggerall','!IsHelper && Alive && RoundState = 2'),('trigger1','Time >= '+str(limit)),('value',str(dest)),('ctrl','1' if dest==0 else '0'),('ignorehitpause','1')))
                mark('rootExit')
            if n in BOP6_CAPTURE_EXITS.get(key,{}):
                limit=BOP6_CAPTURE_EXITS[key][n]
                extra+=bop6_controller_text(n,'return captured opponent to own states','SelfState',fields(('triggerall','!IsHelper'),('trigger1','Time >= '+str(limit)),('trigger2','RoundState != 2'),('value','ifelse(Alive,ifelse(Pos Y < 0,50,0),ifelse(Pos Y < 0,5050,5150))'),('ctrl','Alive'),('ignorehitpause','1')))
                mark('captureExit')
            if n in BOP6_HELPER_EXITS.get(key,{}):
                extra+=bop6_controller_text(n,'expire orphaned helper','DestroySelf',fields(('triggerall','IsHelper'),('trigger1','Time >= '+str(BOP6_HELPER_EXITS[key][n])),('trigger2','RoundState != 2'),('ignorehitpause','1')))
                mark('helperExit')
            return b.rstrip()+'\n'+extra if extra else b
        if k!='state':return b
        t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
        tr=' '.join(x for _,x in bop28_triggers(b))
        b=bop_combat_timing(n,t,b,mark)
        if key=='gojo' and n==500 and t=='changeanim' and v in ('500','504'):
            b=_bop25_gate(b,'Anim != '+v);mark('animationRestart')
        if key=='tanjiro' and n==1503 and t=='changeanim' and v=='1500':
            # Two controllers reset action 1500 on every tick and every
            # tenth tick. Re-enter only if the native action differs.
            b=_bop25_gate(b,'Anim != 1500');mark('animationRestart')
        if key=='sung_jinwoo' and n==4102 and t=='changeanim' and v=='4102':
            b=_bop25_gate(b,'Anim != 4102');mark('animationRestart')
        if key=='sung_jinwoo' and n==4104 and t=='changeanim':
            # Use the victim's actual hit animation, not guard animation 120
            # (whose animation may be an idle loop in another character).
            b=_bop25_set(b,'value','ifelse(SelfAnimExist(5000),5000,0)')
            b=_bop25_gate(b,'Anim != ifelse(SelfAnimExist(5000),5000,0)');mark('captureAnimation')
        if key=='gojo' and n in (3007,3062) and t=='changeanim' and v.lower()=='anim':
            # The victim already retains its current animation (anim=-1).
            # Resetting it every tick freezes the animation at frame zero.
            mark('animationRestart');return _bop25_set(b,'type','Null')
        if key=='kratos' and n==20500 and t=='helper':
            # A new aura every ten ticks during a 7-second charge is wasteful.
            if _bop25_field(b,'id')=='20505':
                b=_bop25_gate(b,'NumHelper(20505) < 2');mark('chargeFX')
        if key=='kratos' and n==20500 and t=='changestate' and v=='20501':
            # Original exit required human AILevel=0 and full meter. The
            # existing AI charge route now has its own safe release.
            extra=bop6_controller_text(n,'CPU charge release','ChangeState',fields(('triggerall','!IsHelper && AILevel > 0'),('trigger1','Power >= PowerMax'),('trigger2','Time >= 45 && (InGuardDist || P2MoveType = A)'),('trigger3','Time >= 300'),('value','20501'),('ctrl','0')))
            return b+extra
        if key=='tanjiro' and n==41501 and t=='helper' and _bop25_field(b,'id') in ('7005','7009','7004','7016'):
            # Authored OR conditions spawned four helpers every tick while
            # a victim was captured. Preserve all four effects, one instance
            # per ID and a cadence of 12 ticks.
            hid=_bop25_field(b,'id');b=_bop25_gate(b,'NumHelper('+hid+') = 0 && Time % 12 = 0');mark('captureFX')
        if key in ('sukuna_heian','sukuna_shibuya') and n==399 and t=='helper' and _bop25_field(b,'id')=='001':
            b=_bop25_gate(b,'NumHelper(1) < 2');mark('counterFX')
        if t=='helper' and _bop25_field(b,'persistent')!='0' and n>=0:
            hid=_bop25_field(b,'id')
            # Only repetitive broad/range triggers. A single time/animelem
            # spawn, an explicit count guard, or a persistent avatar is not
            # a target of this general protection.
            broad=re.search(r'(?i)\b(?:time|gametime)\s*(?:>=|>|%)|\btimemod\b',tr)
            if hid.isdigit() and broad and not re.search(r'(?i)\bnumhelper\s*\(',tr):
                b=_bop25_gate(b,'NumHelper('+str(int(hid))+') < 3');mark('helperBudget')
        if t=='explod' and n>=0 and _bop25_field(b,'persistent')!='0':
            eid=_bop25_field(b,'id')
            if eid.isdigit() and re.search(r'(?i)\b(?:time|gametime)\s*(?:>=|>|%)|\btimemod\b',tr) and not re.search(r'(?i)\bnumexplod\s*\(',tr):
                b=_bop25_gate(b,'NumExplod('+str(int(eid))+') < 4');mark('explodBudget')
        if t=='playsnd':
            # Many copies use 999 or 9999 amplification. Preserve the clip,
            # bound the native volume rather than deleting voice effects.
            for field,limit in (('volumescale',100),('volume',100)):
                old=_bop25_field(b,field)
                if old.isdigit() and int(old)>limit:b=_bop25_set(b,field,str(limit));mark('audioVolume')
        return b
    for p in files:_bop25_modify(p,fix)
    return report

def bop6_source_selftest():
    from tempfile import TemporaryDirectory
    raw='[Begin Action 1]\nClsn2: 1\nClsn2[0] = -1,-2,3,4\n10,0, 0,0,5\n10,7, 1,2,3,H\n99,4, 3,4,7\n-1,0, 0,0,2\n[Begin Action 2]\n98,0,0,0,9\n'
    patched,r=bop6_air_repair(raw,{(10,0),(10,2)})
    assert '10,2, 1,2,3,H' in patched and '10,0, 3,4,7' in patched
    assert '-1,0,0,0,9' in patched and 'Clsn2[0] = -1,-2,3,4' in patched
    assert r['missingFrames']==3 and r['unavailableActions']==[2]
    assert bop6_air_repair(patched,{(10,0),(10,2)})[0]==patched
    with TemporaryDirectory() as tmp:
        d=Path(tmp)/'kratos';d.mkdir();p=d/'fixture.cns'
        p.write_text('[Statedef 1600]\ntype = S\n[State 1600, pause]\ntype = Pause\ntrigger1 = Time >= 20\ntime = 999999\nmovetime = 999999\n')
        r=bop6_runtime_source(d,[p]);out=p.read_text()
        assert 'time = 24' in out and 'movetime = 24' in out and 'persistent = 0' in out
        assert 'Time >= 240' in out and r['rootExit']==1 and r['pauseDuration']==1
    print('V6 source graph, AIR and pause static regression passed',flush=True)


# Only the four locked expansion waves use these defaults. Earlier universal
# releases (including the Legends) have their own individually tuned profiles.
BOP_WAVE_KEYS=set()
BOP_STARDUST={'gaara_stardust','itachi_stardust','rock_lee_stardust','aizen_stardust'}

def bop_stardust_routes(files):
    # The four Stardust scripts assign var(54) in the last trigger of an OR
    # group. Resolve only the reviewed ground branches, without evaluating a
    # side effect during ranking or borrowing another group's prerequisites.
    routes=[]
    for path in files:
        if path.name.lower()!='main.cns':continue
        for _,_,n,k,h,b in _bop25_blocks(path.read_text(encoding='latin1')):
            if n!=-1 or k!='state' or _bop25_field(b,'value').lower()!='var(54)':continue
            if _bop25_field(b,'type').lower()!='changestate':continue
            groups={}
            for field,value in bop28_triggers(b):groups.setdefault(field,[]).append(value)
            common=groups.pop('triggerall',[])
            if not any('numhelper(30990)' in x.lower() for x in common):continue
            for group in groups.values():
                if len(group)<3:continue
                assign=re.fullmatch(r'(?i)var\(54\)\s*:=\s*(.+)',group[-1])
                if not assign:continue
                dest=re.sub(r'\s+','',assign[1].lower())
                ground=re.fullmatch(r'cond\(posy!=0,\d+,(\d+)\)|cond\(posy=0,(\d+),\d+\)',dest)
                if ground:dest=ground[1] or ground[2]
                if not dest.isdigit():continue
                # Retain both authored distance checks. The ranker makes one
                # choice instead of rolling a second, ordered lottery.
                cpu=re.fullmatch(r'(?i)\(\(\(ailevel\) && (\(p2bodydist x = \[[-\d, ]+\]\) && \(p2bodydist y = \[[-\d, ]+\]\)) && \(random < \(ailevel \* \d+\)\)\) \|\| .+',group[0])
                if not cpu:continue
                gates=['AILevel > 0','Pos Y = 0',cpu[1],*group[1:-1]]
                entry=bop_mega_entry_body(b,common,[gates],int(dest))
                if entry:
                    label='super' if int(dest)==3000 else 'special'
                    routes.append((int(dest),path,'[State -1, Stardust '+label+']',entry))
    return routes

BOP_WAVE_FORMS={
    'furnace_sonic':{700:(3,1),701:(3,2)},
    'sonic_2017x':{700:(3,1),705:(2,1)},
    'itachi_salah':{1600:(16,1)},
    'obito_blood_night':{880:(5,1)},
    'yhwach_joey':{11300:(35,1)},
}

# Reviewed activators. The entry spawns a helper which sets the parent's
# form variable, either directly or through a negative-state NumHelper check.
# Record the final value, not the temporary flag written during the animation.
BOP_WAVE_ACTIVATORS={
    'shiryu':{700:(760,2,1)},'nnoitra':{700:(760,2,1)},
    'urahara_shikai_bankai':{904:(960,2,2),910:(970,2,3)},
    'komamura':{6000:(6004,2,1)},'kimimaro_mikel':{800:(850,2,1)},
    'fused_zamasu_micheal':{800:(860,56,1)},'toppo_salah':{800:(860,2,2)},
    'vegeta_majin_doly':{1600:(1610,51,1)},'kefla_doly':{1600:(1610,51,1)},
    'goku_gt_rafamugen':{700:(760,2,1),800:(860,2,2),900:(960,2,3),1900:(1960,2,4)},
    'halibel_mounir':{900:(960,2,1)},'raikage_a_konn12':{800:(850,2,1)},
    'rock_lee_mugenmaker':{2190:(2195,2,1)},
    'gotenks_mikel':{800:(860,2,1),900:(960,2,2)},
    'zangetsu_kuro_v2':{800:(860,2,2),900:(960,2,3)},
    'aizen_mounir':{904:(960,2,2)},
    'ichigo_fullbring_kamisei':{900:(960,2,2),910:(970,2,3)},
    'yoruichi_tybw_mounir':{2500:(2590,2,1)},'chopper_mikel':{1500:(1550,2,1)},
    'whitebeard_prime':{14000:(1860,19,1)},'goruto':{1800:(1860,3,1)},
}

def bop_wave_catalog(key,catalog):
    for n,(helper,var,value) in BOP_WAVE_ACTIVATORS.get(key,{}).items():
        item=catalog.get(n)
        if item and helper in item.get('universalEvidence',{}).get('directHelpers',[]):
            item.update(kind='form',candidate=True,universalForm=(var,value))
    # Check the reviewed form flag against the state. The native command
    # still supplies its power, life, stance, helper and previous-form gates.
    for n,pair in BOP_WAVE_FORMS.get(key,{}).items():
        item=catalog.get(n)
        if item and (pair in item.get('universalEvidence',{}).get('stateWrites',[]) or
                     (key=='itachi_salah' and item.get('universalEvidence',{}).get('threshold')==1000)):
            item.update(kind='form',candidate=True,universalForm=pair)
    if key=='neji_gabrieldra' and 1000 in catalog:
        # This command spends three bars and enters the authored 1001 sequence.
        catalog[1000].update(kind='super',candidate=True)
    # Both Sonic packs use a positive conditional expression instead of a
    # literal PowerAdd. State 500 is the same charge used by their S command.
    if key in ('furnace_sonic','sonic_2017x') and catalog.get(500,{}).get('universalEvidence'):
        catalog[500].update(kind='charge',candidate=True)
        catalog[500]['universalEvidence']['positiveMeter']=True

def bop_wave_palette(d,refs):
    if d.name!='furnace_sonic':return
    # Ikemen loads ACT after SFFv2, overwriting the character's real palette.
    # Use internal palettes for both base and form changes. Furnace's other
    # selectable slots 3..12 contain the same incompatible template, so give
    # those slots the base colours while leaving slots 2 and 31 intact.
    path=d/(d.name+'.def')
    raw=path.read_bytes().decode('latin1')
    with bop27_path(d,refs['sprite']).open('rb') as f:
        header=f.read(64)
        table,count,base=struct.unpack_from('<III',header,44)
        f.seek(table)
        for _ in range(count):
            group,num,_,_,off,size=SFF_PALETTE_ENTRY.unpack(f.read(SFF_PALETTE_ENTRY.size))
            if (group,num)==(1,1) and size==1024:break
        else:raise ValueError('Furnace base palette missing')
        f.seek(base+off)
        rgba=f.read(size)
    # ACT is RGB, highest index first.
    act=b''.join(rgba[i:i+3] for i in range(1020,-1,-4))
    if len(act)!=768:raise ValueError('Truncated Furnace palette')
    bop27_path(d,refs['pal1']).write_bytes(act)
    raw=re.sub(r'(?im)^[ \t]*pal[12][ \t]*=[^\r\n]*','',raw)
    path.write_bytes(raw.encode('latin1'))

def bop_wave_damage(body):
    # Limit the two literal damage components separately. Preserve dynamic
    # combo scaling, healing and authored zeroes.
    value=_bop25_field(body,'damage')
    if not re.fullmatch(r'\d+(?:\s*,\s*\d+)?',value):return body
    attr=_bop25_field(body,'attr')
    limit=420 if re.search(r'(?i)\bH[APT]\b',attr) else 240
    def scale(n,cap):
        if n<=12:return n
        return min(cap,max(1,round(n*0.85)))
    hit,*guard=map(int,value.split(','))
    result=[scale(hit,limit)]
    if guard:result.append(min(result[0],scale(guard[0],40)))
    return _bop25_set(body,'damage',', '.join(map(str,result)))

# These two startup animations are missing from the shipped AIRs. Their
# counterparts in the same kit wind up for 30 ticks and cover the launch.
BOP_WAVE_STARTUPS={('juugo_kamui',1180):1100,('sasuke_akatsuki_kimisei',1100):1180}

def bop_wave_captures(files):
    """Find borrowed states that rely on the attacker to release the victim."""
    defined=set();targets=set();released=set();edges={}
    for path in files:
        for _,_,n,kind,_,body in _bop25_blocks(path.read_bytes().decode('latin1')):
            if n is None:continue
            if kind=='statedef':
                defined.add(n)
                continue
            t=_bop25_field(body,'type').lower()
            if t=='selfstate':released.add(n)
            if t not in ('hitdef','reversaldef','projectile','targetstate','changestate'):continue
            change=t in ('changestate','targetstate')
            dest=_bop25_field(body,'value' if change else 'p2stateno')
            if not dest.isdigit() or int(dest)<100:continue
            if t=='changestate':edges.setdefault(n,set()).add(int(dest))
            elif change or _bop25_field(body,'p2getp1state')!='0':targets.add(int(dest))
    # Leave authored paths to SelfState intact, even through intermediate
    # animations. Only sequences with no path back need a safety exit.
    parents={}
    for n,dests in edges.items():
        for dest in dests:parents.setdefault(dest,set()).add(n)
    pending=list(released)
    while pending:
        for n in parents.get(pending.pop(),()):
            if n not in released:
                released.add(n)
                pending.append(n)
    pending=list(targets & defined);seen=set()
    while pending:
        n=pending.pop()
        if n in seen or n in released:continue
        seen.add(n)
        pending.extend(edges.get(n,set()) & defined)
    return seen-{5150},targets-defined

def bop_wave_release(n):
    # Only a fighter running another player's script may use this exit.
    # Let valid throws finish normally, including helper-driven sequences.
    return bop6_controller_text(n,'interrupted capture','SelfState',[
        ('triggerall','!IsHelper && InCustomState'),
        ('trigger1','RoundState != 2 || Time >= 360'),
        ('trigger2','Time >= 2 && (StateOwner, MoveType = H)'),
        ('trigger3','Time >= 30 && (StateOwner, Ctrl) && (StateOwner, MoveType = I)'),
        ('value','ifelse(Alive,ifelse(Pos Y < 0,50,0),ifelse(Pos Y < 0,5050,5150))'),
        ('ctrl','Alive'),('ignorehitpause','1')])

def bop_rugal_counter(n,h,t,b,seen):
    # Two copies of the same -2 block advance the counter twice per tick.
    if n==-2 and re.fullmatch(r'(?i)\[State -2, Counter (?:Hit[1-7]|Explod[12])\]',h):
        if h in seen:return _bop25_set(b,'type','Null')
        seen.add(h)
    # 3901 holds the victim for 35 ticks, 3902 finishes 76 ticks later.
    # Keep 3903 until the real 3425 release, or escape on interruption.
    if n==3903 and t=='selfstate' and _bop25_field(b,'value')=='5050':
        return _bop25_set(b,'trigger1','Time >= 120 || RoundState != 2 || (Time >= 2 && (StateOwner, StateNo != [3901,3902]))')
    if n==-2 and t=='assertspecial':
        # The fallback charge uses the idle animation without control. It
        # should not hide both life bars or toggle the shadow every other tick.
        if _bop25_field(b,'flag').lower() in ('nobardisplay','noshadow'):
            return _bop25_gate(b,'RoundState != 2')
    return b

def bop_wave_balance(key,files,profile):
    charges=set(profile['charge'])
    forms=set(profile['form'])
    ranked={n for kind in ('super','special','counter') for n in profile[kind]}
    attacks=ranked|{a['state'] for a in profile['catalog'] if a.get('universalEvidence',{}).get('attack')}
    attacks-=charges|forms|set(profile['mobility'])
    # Never treat a system recovery, intro or custom hit animation as an opener.
    attacks={n for n in attacks if n>=200 and not 5000<=n<6000}
    result={'states':sorted(attacks),'entries':0,'restTicks':12}
    captures,missing=bop_wave_captures(files)
    counter_blocks=set()
    def mark(field):result[field]=result.get(field,0)+1
    def adjust(n,k,h,b):
        if n is None:return b
        if k=='statedef':
            startup=BOP_WAVE_STARTUPS.get((key,n))
            if startup and _bop25_field(b,'anim')==str(n):
                b=_bop25_set(b,'anim',str(startup));mark('startupRepair')
            if n in captures:
                b=b.rstrip()+'\n'+bop_wave_release(n);mark('captureExit')
            if n in attacks and n not in ranked:
                # Unranked basic attacks have no director cooldown. Record
                # actual entry, never RNG attempts or a rejected command.
                b=b.rstrip()+'\n'+bop6_controller_text(n,'wave repeat','MapSet',[
                    ('triggerall','!IsHelper && AILevel > 0 && RoundState = 2'),
                    ('trigger1','Time = 0'),('map','"bop_wave_cd_'+str(n)+'"'),
                    ('value','GameTime + 55'),('persistent','0')])
            return b
        t=_bop25_field(b,'type').lower()
        v=_bop25_field(b,'value')
        if t in ('assertspecial','pause','superpause'):
            b=bop_combat_timing(n,t,b,mark,form=n in forms)
        if key=='abyss_rugal':b=bop_rugal_counter(n,h,t,b,counter_blocks)
        if t=='targetstate' and v.isdigit() and int(v) in missing:
            # Keep the current reaction instead of jumping to a missing state.
            mark('missingTarget')
            return _bop25_set(b,'type','Null')
        if t in ('hitdef','projectile','reversaldef'):
            target=_bop25_field(b,'p2stateno')
            if target.isdigit() and int(target) in missing and _bop25_field(b,'p2getp1state')!='0':
                # Keep the hit, velocity and stun with the engine's own reaction.
                b=re.sub(r'(?im)^[ \t]*p2stateno[ \t]*=[^\r\n]*','',b)
                mark('missingTarget')
            b=bop_wave_damage(b)
            return bop61_hit(b,mark)
        if t=='targetlifeadd' and re.fullmatch(r'-\d+',v) and int(v)<-40:
            return _bop25_set(b,'value',str(max(-420,round(int(v)*0.85))))
        if t=='attackmulset' and re.fullmatch(r'\d+(?:\.\d+)?',v) and float(v)>1.2:
            return _bop25_set(b,'value','1.2')
        if n>=0:return b
        if key in BOP_STARDUST and n==-1 and t=='changestate' and v.lower()=='var(54)':
            return _bop25_gate(b,'!AILevel || IsHelper || !Ctrl || RoundState != 2 || Map(bop33_safe) > 0 || (Map(bop297_rest) <= 0 && Random < 175)')
        if key=='vegeta_omni_god' and t=='hitoverride' and _bop25_field(b,'stateno')=='9000':
            # A permanent redirect to a controllable custom hit reaction.
            return _bop25_gate(b,'IsHelper || RoundState != 2')
        if t in ('nothitby','hitoverride') and key in BOP_WAVE_PROTECTION:
            pattern=BOP_WAVE_PROTECTION[key]
            if re.search(pattern,b,re.I):
                # Keep a short defensive window. Do not reset immunity on
                # each new attack, or change a helper's damage proxy.
                mark('protection')
                b=_bop25_gate(b,'IsHelper || RoundState != 2 || (GameTime % 120 < 12 && MoveType != A)')
                if _bop25_field(b,'time') not in ('','1'):b=_bop25_set(b,'time','1')
            return b
        if t not in ('changestate','selfstate') or not v.isdigit() or 'BOP28 ' in h:return b
        destination=int(v)
        if destination not in attacks:return b
        predicates=' '.join(x for _,x in bop28_triggers(b))
        if not re.search(r'(?i)\bctrl\b',predicates):return b
        # Only neutral CPU openers. Leave manual commands, scripted follow-ups,
        # real contact cancels, hit reactions and compatibility mode alone.
        cd=('Map(bop30_cd_'+v+') <= 0' if destination in ranked else 'GameTime >= Map(bop_wave_cd_'+v+')')
        bypass='!AILevel || IsHelper || RoundState != 2 || Map(bop33_safe) > 0 || !Ctrl || MoveType != I'
        mark('entries')
        return _bop25_gate(b,bypass+' || (Map(bop297_rest) <= 0 && P2StateType != L && '+cd+' && Random < 210)')
    for p in files:
        if key=='abyss_rugal':
            # Latin-1 splitlines treats a Shift-JIS trail byte as a newline.
            # Normalize the command declaration and references together.
            name=bytes.fromhex('82 66 81 45 83 74 83 8a 83 85 3f 83 51 83 8b')
            raw=fixed=p.read_bytes()
            for mid in (b'\x85',b'\n',b'\r\n'):
                fixed=fixed.replace(name.replace(b'\x85',mid),b'bop_rugal_fluegel')
            if fixed!=raw:p.write_bytes(fixed)
        _bop25_modify(p,adjust)
    return result

BOP_WAVE_PROTECTION={
    'yhwach_joey':r'var\((?:35|15)\)\s*=\s*1\b',
    'toppo_salah':r'var\(8\)\s*=\s*1\b',
    'itachi_salah':r'var\(16\)\s*=\s*1\b',
    'zangetsu_kuro_v2':r'numexplod\(34365\)',
    'sun_wukong_htdd':r'var\(3\)\s*=\s*1\b',
}


def bop_verify_heights(roster, scales):
    if set(scales) != set(roster):
        raise ValueError('Missing standing measurements for installed fighters')
    for key, result in scales.items():
        if result['target'] != BOP_REFERENCE_HEIGHT or not math.isclose(result['after'], BOP_REFERENCE_HEIGHT, abs_tol=.01):
            raise ValueError(f'{key}: inconsistent standing height {result["after"]}')


def bop50_prepare(upstream):
    BOP50_KEYS.clear();report={};status=upstream/'roster-status.json'
    data=json.loads(status.read_text())
    roster=set(data['roster'])
    BOP_WAVE_KEYS.clear()
    BOP_WAVE_KEYS.update(row['id'] for row in data.get('expansion',[])
                         if re.search(r'(?i)\bwave [1-4] source preflight',row.get('source','')))
    directories=list(bop30_playable_dirs(upstream));new=[d for d in directories if d.name not in BOP50_REVIEWED]
    selected={d.name for d in directories}
    if selected!=roster:raise ValueError(f'Scale coverage differs from installed roster: {sorted(selected^roster)}')
    # Keep the historical benchmark in the audit report. Its sprite canvas
    # no longer sets the target for any fighter, including Bison himself.
    if 'm_bison' not in selected:
        raise ValueError('Missing M. Bison scale reference')
    target = BOP_REFERENCE_HEIGHT
    for d in new:
        refs=bop27_def(d)
        if not refs:raise ValueError(d.name+': canonical DEF required')
        issues=[];files=bop28_scripts(d,refs,issues)
        if issues:raise ValueError(d.name+': '+ '; '.join(issues))
        if not files or not {'cmd','cns','sprite','anim'}<=refs.keys():raise ValueError(d.name+': incomplete source')
        if any(p.suffix.lower() not in ('.cmd','.cns','.st') for p in files):raise ValueError(d.name+': unsupported non-CNS local script; manual review required')
        BOP50_KEYS.add(d.name)
        if d.name in BOP_WAVE_KEYS:
            bop_wave_palette(d,refs)
            bop61_hurtboxes(d.name,bop27_path(d,refs['anim']))
        source6=None
        if d.name in BOP_CROSSOVER_DAMAGE:source6=bop6_prepare_source(d,refs,files)
        if d.name=='uryu':bopuryu_dispatch(files)
        scale=bop50_scale(d,refs,target,exact=True)
        if d.name=='ben_ultimate_alien':
            size=bop50_section(bop27_path(d,refs['cns']).read_text(encoding='latin1'),'size')[2]
            if _bop25_field(size,'proj.doscale') not in ('','0'):raise ValueError(d.name+': unexpected proj.doscale')
        geometry=bopscale_geometry(files,scale['factor'],d.name)
        ben_balance=bopben_balance(d,files,refs) if d.name in BOP_BEN_KEYS else None
        report[d.name]={'scale':scale,'normalization':bop50_normalize(d,files,scale['factor']),'stage':'static-prepared'}
        report[d.name]['geometry']=geometry
        if d.name in ('gogeta','raikage_ay','orochimaru'):
            for path in files:_bop25_modify(path,lambda *args,key=d.name:bop_legends_native(key,*args))
        if d.name in BOP_STREET_KEYS:report[d.name]['streetChargeState']=bopstreet_charge(d,files)
        if d.name=='akuma':report[d.name]['arenaVisibility']=bopakuma_visuals(files)
        if ben_balance is not None:report[d.name]['benBalance']=ben_balance
        if d.name=='garou':report[d.name]['garouDamage']=bopgarou_balance(d,files)
        if d.name in ('hashirama','genos'):report[d.name]['targetedCombat']=bop_hokage_genos_balance(d,files)
        if d.name=='saitama':report[d.name]['saitamaDamage']=bopsaitama_balance(d,files)
        if d.name in BOP_CROSSOVER_DAMAGE:
            report[d.name]['crossoverBalance']=bop_crossover_balance(d,files)
            report[d.name]['sourceRehabilitation']={'scripts':source6,'runtime':bop6_runtime_source(d,files),'animation':bop6_repair_air(d,refs)}
            print('V6 source rehabilitation:',d.name,json.dumps(report[d.name]['sourceRehabilitation']),flush=True)
        if d.name in BOP_DB_KEYS:report[d.name]['dragonBallBalance']=bopdb_balance(d,files)
        if d.name in BOP_BLEACH_CHARGE:report[d.name]['bleachBalance']=bopbleach_balance(d,files)
        if d.name in BOP_BEN_KEYS:
            report[d.name]['benMeleeCollision']=bopben_melee_collision(d,refs,files)
            report[d.name]['benFormAppearance']=bopben_form_appearance(d,refs,files)
    # Legacy reviewed fighters keep their curated AI profiles. Standardize their
    # idle height separately without enabling the universal compiler for them.
    reviewed_scale={}
    for d in directories:
        if d.name not in BOP50_REVIEWED:continue
        try:
            refs=bop27_def(d);issues=[];files=bop28_scripts(d,refs,issues)
            if issues:raise ValueError('; '.join(issues))
            scale=bop50_scale(d,refs,target,exact=True)
            reviewed_scale[d.name]={'scale':scale,'geometry':bopscale_geometry(files,scale['factor'],d.name)}
        except (OSError,ValueError,KeyError,TypeError,struct.error) as e:
            raise ValueError(f'{d.name}: reviewed scale unresolved: {e}') from e
    scales = {key: item['scale'] for key, item in {**reviewed_scale, **report}.items()}
    bop_verify_heights(roster, scales)
    fighter_art()['compile_roster'](upstream, roster, scales)
    (upstream/'bop-reference-scale.json').write_text(json.dumps({'reference':'m_bison','basis':'standingBody','target':target,'reviewed':reviewed_scale,'universal':{k:v['scale'] for k,v in report.items()}},indent=2)+'\n')
    print('Reviewed body scale:',json.dumps(reviewed_scale),flush=True)
    print('Universal integration preflight:',json.dumps(report),flush=True);return report



# Legends V1: reviewed against the prepared, checksum-locked release scripts.
# (entry state, actual helper-spawning state, helper ID, root var, form value).
# The intermediate 552 activation and separate Blue entry states matter:
# do not treat a label alone as evidence of a transformation.
BOP_LEGENDS_FORMS={
    'gogeta':{800:(800,860,2,1),802:(802,861,2,2),804:(804,862,2,3),
              806:(806,863,2,4),810:(810,865,2,6),812:(812,866,2,7),
              31300:(31300,31360,3,1),31700:(31700,31760,4,1),37700:(37700,37750,8,1)},
    'android_17':{1600:(1600,1610,50,1)},
    'hit':{1600:(1600,1601,4,1)},
    'vegito':{800:(800,12860,2,1),803:(803,34860,2,6),12800:(12800,34860,2,6)},
    'kabuto':{550:(552,560,2,1)},'jiraiya':{550:(552,560,2,1)},
    'orochimaru':{550:(552,560,2,1)},
    'rock_lee':{2190:(2190,2195,2,1)},'raikage_ay':{2190:(2190,2195,2,1)},
}
BOP_LEGENDS_CHARGE={k:{500} for k in ('gogeta','vegito','kabuto','jiraiya','orochimaru',
    'rock_lee','raikage_ay','nagato','android_17','hit','edward_elric')}
BOP_LEGENDS_CHARGE['vegito']={500,12500,34500}

# Only the reviewed scripts below use open intervals for their CPU charge.
BOP_LEGENDS_BANDS={'jiraiya','orochimaru','kabuto','rock_lee','raikage_ay'}
BOP_LEGENDS_BEAMS={1400,1500,27300,27500,32000}
BOP_LEGENDS_SUPPORT={'jiraiya':{3000},'kabuto':{1100,3100},'orochimaru':{3100}}
BOP_LEGENDS_FINISHERS={'edward_elric':3000,'android_17':3000,'nagato':1500,'raikage_ay':3100}

def bop_legends_native(key,n,k,h,body):
    if k!='state' or _bop25_field(body,'type').lower()!='changestate':return body
    value=_bop25_field(body,'value')
    if key=='gogeta' and n==190 and ''.join(value.lower().split())=='ifelse(random%2,195,191)':
        # The long intro runs for over 2100 ticks. Both native paths return to idle.
        return _bop25_set(body,'value','ifelse(AILevel > 0,195,'+value+')')
    if key=='raikage_ay' and n==-2 and value=='2191':
        # Keep the native -3 exhaustion exit and manual deactivation.
        return _bop25_gate(body,'!AILevel || IsHelper || Map(bop33_safe) > 0 || Var(3) <= 50')
    if key=='orochimaru' and n==-2 and value=='3100':
        # Fushi Tensei increments 14. The imported CPU gate referenced Kabuto's 13.
        return re.sub(r'(?i)var\(13\)\s*<\s*1\b','Var(14) < 1',body)
    return body

def bop_legends_techniques(key,catalog,classify,spawns,definitions):
    # Conditional release states hide the beam HitDefs from literal-edge discovery.
    if key=='gogeta':
        for n in sorted(BOP_LEGENDS_BEAMS):
            if not {n+1,n+2,n+50}<=definitions or (n+1,n+50) not in spawns:
                raise ValueError(f'Gogeta beam release missing for {n}')
            classify(n,'special')
    for n in sorted(BOP_LEGENDS_SUPPORT.get(key,())):
        if not catalog[n]['universalEvidence']['literalCost']:
            raise ValueError(f'{key} support cost missing for {n}')
        classify(n,'special')
    finisher=BOP_LEGENDS_FINISHERS.get(key)
    if finisher is not None:
        item=catalog[finisher]
        if not item['universalEvidence']['attack'] or item['costEvidence']<2000:
            raise ValueError(f'{key} finisher evidence changed')
        item.update(kind='super',candidate=True)
    # Basic attacks remain in the native AI. Don't rank them over meter moves.
    for n in {'hit':(200,300,610),'android_17':(400,)}.get(key,()):
        catalog[n].update(kind='attack',candidate=False)
    if key=='android_17':
        catalog[750]['kind']='special'
        for group in ((1000,1100,1150,1200),(1800,1801,1802),(1900,1901,1902)):
            for n in group:catalog[n]['family']=group[0]

def bop_legends_cpu_entry(body):
    # A mention of AILevel is not necessarily a CPU route (e.g. !AILevel).
    # Never clone a branch requiring manual command input.
    predicates=[v.casefold() for _,v in bop28_triggers(body)]
    if any('command' in v or ':=' in v for v in predicates):return False
    positive=False
    for predicate in predicates:
        parts=bop298_input_parts(predicate) or [predicate]
        for part in parts:
            compact=''.join(part.split())
            if compact in ('!ailevel','ailevel=0','ailevel<=0','ailevel<1'):return False
            if compact in ('ailevel>0','ailevel>=1','ailevel!=0','ailevel'):
                positive=True
    return positive

def bop_legends_helper_write(predicate):
    # Recognize only a literal NumHelper(ID) = 1 predicate, allowing
    # conjunctions. Do not infer writes from an OR or negated expression.
    parts=bop298_input_parts(predicate.casefold())
    if parts is None:return None
    for part in parts:
        compact=''.join(part.split())
        if compact.startswith('numhelper(') and compact.endswith(')=1'):
            helper=compact[len('numhelper('):-3]
            if helper.isascii() and helper.isdecimal():return int(helper)
    return None

def bop_legends_meter_gain(key,n,value):
    if value.isascii() and value.lstrip('+').isdecimal():return int(value)>0
    # Source-reviewed Android 17 charge ramps from 6 with positive Cond
    # bonuses. Whitespace is immaterial; don't accept unrelated expressions.
    return key=='android_17' and n==500 and ''.join(value.casefold().split()).startswith('6+(cond(')

def bop_legends_hints(key,files,catalog,known):
    if key not in BOP_LEGENDS_CHARGE:return
    definitions=set();spawns=set();links=set();writes=set();charge=set();entries=set()
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')):
            if n is None:continue
            if k=='statedef':
                definitions.add(n)
                continue
            if k!='state':continue
            t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
            if t in ('changestate','selfstate') and v.isascii() and v.isdecimal():
                if n in (-1,-2,-3) and bop_legends_cpu_entry(b):entries.add(int(v))
                if key=='hit' and n==-1 and v=='1600' and bop_legends_progress(b):entries.add(1600)
                elif n>=0:links.add((n,int(v)))
            if t=='helper':
                helper=_bop25_field(b,'id')
                if helper.isascii() and helper.isdecimal():spawns.add((n,int(helper)))
            if t=='varset' and n in (-1,-2,-3):
                var=_bop25_field(b,'v')
                if var.isascii() and var.isdecimal() and v.isascii() and v.isdecimal():
                    for _,predicate in bop28_triggers(b):
                        helper=bop_legends_helper_write(predicate)
                        # Vegito also restores a saved native form via Var(56).
                        # Accept only the two exact, reviewed alternative writes.
                        if key=='vegito' and var=='2':
                            compact=''.join(predicate.casefold().split())
                            restored={('1','numhelper(12860)=1||(var(56)=1)'):12860,
                                      ('6','numhelper(34860)=1||(var(56)=6)'):34860}
                            helper=restored.get((v,compact),helper)
                        if helper is not None:writes.add((int(var),int(v),helper))
            if key=='hit' and n==1601 and t=='parentvarset' and _bop25_field(b,'v')=='4' and v=='1':
                writes.add((4,1,1601))
            if t=='poweradd' and bop_legends_meter_gain(key,n,v):charge.add(n)
    def classify(state,kind):
        if state not in definitions or state not in catalog or state not in entries:
            raise ValueError(f'{key}: reviewed Legends {kind} entry missing: {state}')
        for seq in known.values():
            if state in seq:seq.remove(state)
        item=catalog[state]
        item.update(kind=kind,candidate=True,source='profile',reviewedLegendsRoute=True)
        return item
    bop_legends_techniques(key,catalog,classify,spawns,definitions)
    for state,(activation,helper,var,value) in BOP_LEGENDS_FORMS.get(key,{}).items():
        if (activation,helper) not in spawns or helper not in definitions or (var,value,helper) not in writes or (state!=activation and (state,activation) not in links):
            raise ValueError(f'{key}: reviewed Legends form evidence changed: {state}')
        item=classify(state,'form')
        item.update(universalForm=(var,value),reviewedDbForm=True)
        item.setdefault('universalEvidence',{})['formWrites']=[(var,value)]
    for state in BOP_LEGENDS_CHARGE[key]:
        if state not in charge:raise ValueError(f'{key}: reviewed Legends charge gain missing: {state}')
        item=classify(state,'charge')
        item.setdefault('universalEvidence',{})['positiveMeter']=True
    print('Legends native routes:',key,'forms',sorted(BOP_LEGENDS_FORMS.get(key,{})),'charge',sorted(BOP_LEGENDS_CHARGE[key]),flush=True)

def bop_legends_random_range(value):
    compact=''.join(value.casefold().split())
    if not compact.startswith('random=[') or not compact.endswith(']'):return False
    limits=compact[len('random=['):-1].split(',')
    return len(limits)==2 and all(x.isascii() and x.isdecimal() for x in limits)

def bop_legends_progress(body):
    # Pure Progress has only a command entry. Require its exact resource and
    # mode gates before letting the normal command parser remove the inputs.
    gates={''.join(v.lower().split()) for k,v in bop28_triggers(body) if k=='triggerall'}
    return {'power>=3000','var(4)=0','var(3)=0','statetype!=a','command="holddown"','command="a"'}<=gates

def bop_legends_predicate(key,kind,value):
    compact=''.join(value.lower().split())
    if kind=='charge' and key in BOP_LEGENDS_BANDS:
        # The ranked scan already chooses whether to charge. Make the three
        # bands contiguous without touching unrelated conditions or ORs.
        bands={'power<1000&&random=[600,800]':'Power < 1000',
               'power<2000&&power>1000&&random=[300,500]':'Power >= 1000 && Power < 2000',
               'power<3000&&power>2000&&random=[100,200]':'Power >= 2000 && Power < 3000'}
        if compact in bands:return bands[compact]
    if kind=='form' and key in BOP_LEGENDS_BANDS and compact=='p2bodydistx>=150':
        return '(P2BodyDist X >= 100 || (P2StateType = L && P2BodyDist X >= 75))'
    if key=='android_17' and kind=='charge' and compact=='p2bodydistx>200||enemy,statetype=l':
        return '(P2BodyDist X > 120 || enemy, StateType = L)'
    return '1' if bop_legends_random_range(value) else value

def bop_legends_clone(key,kind,num,body,item):
    if not item.get('reviewedLegendsRoute'):return None
    if key=='hit' and num==1600 and kind=='form':
        if not bop_legends_progress(body):return None
        return bop28_clone(key,kind,num,body,manual=True,universal=True)
    if not bop_legends_cpu_entry(body):return None
    lines=[]
    for line in bop41_strip_rng(body).splitlines(keepends=True):
        content=line.split(';',1)[0]
        field,sep,value=content.partition('=')
        name=field.strip().casefold()
        if sep and (name=='triggerall' or (name.startswith('trigger') and name[7:].isdecimal())):
            updated=bop_legends_predicate(key,kind,value)
            if updated!=value:line=field+'= '+updated+'\n'
        lines.append(line)
    return bop28_clone(key,kind,num,''.join(lines),universal=True)

def bop_legends_selftest():
    item={'reviewedLegendsRoute':True}
    body='type = ChangeState\ntriggerall = AILevel > 0\ntriggerall = Var(2) = 0\ntriggerall = Power >= 1500\ntrigger1 = Random = [800,1000]\nvalue = 800\n'
    result=bop_legends_clone('gogeta','form',800,body,item)
    assert result and 'Var(2) = 0' in result and 'Power >= 1500' in result and '[800,1000]' not in result
    assert bop_legends_clone('gogeta','form',800,body.replace('AILevel > 0','command = "a"'),item) is None
    assert not bop_legends_cpu_entry(body.replace('AILevel > 0','!AILevel'))
    assert bop_legends_helper_write('NumHelper(860) = 1')==860
    assert bop_legends_helper_write('NumHelper(860) = 10') is None
    assert bop_legends_helper_write('NumHelper(860) = 1 || Var(2) = 1') is None
    assert bop_legends_random_range('Random = [0, 50]')
    assert not bop_legends_random_range('Random = [0,50] && Var(2) = 1')
    assert bop_legends_meter_gain('android_17',500,'6+(Cond(Time > 280,9,0))')
    assert not bop_legends_meter_gain('android_17',500,'-6')
    assert len(BOP_LEGENDS_CHARGE)==11 and sum(map(len,BOP_LEGENDS_FORMS.values()))==19
    print('Legends native route static regression passed',flush=True)


# Source-reviewed native entries for mega-expansion fighters. Still require a
# unique local destination and genuine attack or meter evidence.
BOP_MEGA_REVIEWED_ROUTES = {
    'brook_inseph': {'super': (1400,1500,3000), 'special': (1000,1100,1200,1300)},
    'sado_inseph': {'super': (1200,1400,3000), 'special': (1000,1100,1300,1500)},
    'kaguya_babydesu': {'super': (3000,3100), 'special': (1000,1200,1300,1400,1500), 'charge': (9500,)},
    'tsunade_babydesu': {'super': (3000,), 'special': (1000,1200,1300,1400,1500)},
    'sasuke_fms': {'super': (3000,3030,3100), 'special': (1000,1100,1200,1300,1500,1600), 'charge': (9500,)},
    'sakura_damaylor': {'super': (1500,1600,3000), 'special': (1000,1200,1400)},
    'neji_gabrieldra': {'special': (1500,)},
}


def bop_mega_entry_body(body, common, groups, destination):
    out = '\ntype = '+_bop25_field(body,'type')+'\n'
    out += ''.join('triggerall = '+value+'\n' for value in common)
    out += ''.join(''.join(f'trigger{i} = {value}\n' for value in group)
                   for i, group in enumerate(groups, 1))
    out += 'value = '+str(destination)+'\n'
    for field in ('ctrl','anim','persistent'):
        value = _bop25_field(body,field)
        if value:
            if ':=' in value:return None
            out += field+' = '+value+'\n'
    return out


def bop_mega_cpu_body(body, destination):
    common=[]; groups={}
    for field, value in bop28_triggers(body):
        if field=='triggerall':common.append(value)
        else:groups.setdefault(field,[]).append(value)
    forbidden=r'(?i)\b(?:command|partner|debug|cheat|testmode)\b|:='
    if any(re.search(forbidden,value) for value in common):return None
    keep=[]
    for group in groups.values():
        conditions=' '.join(group)
        # Drop entire human/team/side-effect branches. Keep every predicate
        # from each eligible original CPU branch, including its randomness.
        if re.search(forbidden,conditions) or re.search(r'(?i)!\s*ailevel|\bailevel\s*(?:=|<=)\s*0\b',conditions):continue
        if re.search(r'(?i)\(\s*ailevel\s*\)|\bailevel\s*>\s*0\b',conditions):
            keep.append(group)
    return bop_mega_entry_body(body,common,keep,destination) if keep else None


def bop_mega_sakura_routes(key, files):
    if key!='sakura_damaylor':return []
    # Var(54) is a scratch destination, not a persistent form flag. Model
    # literal CPU branches without altering the original dispatcher.
    var54=r'(?i)\bvar\s*\(\s*54\s*\)'
    raw_files=[(path,path.read_text(encoding='latin1')) for path in files]
    total=sum(len(re.findall(var54,raw)) for _,raw in raw_files)
    dispatchers=[(path,h,b) for path,raw in raw_files
                 for _,_,n,k,h,b in _bop25_blocks(raw)
                 if k=='state' and n in (-1,-2,-3)
                 and _bop25_field(b,'type').lower()=='changestate'
                 and re.fullmatch(var54,_bop25_field(b,'value'))]
    if len(dispatchers)!=1:return []
    path,header,body=dispatchers[0]
    if total!=len(re.findall(var54,body)):return []
    common=[];groups={}
    for field,value in bop28_triggers(body):
        if field=='triggerall':common.append(value)
        else:groups.setdefault(field,[]).append(value)
    if any(re.search(var54,v) for v in common):return []
    reviewed={n for seq in BOP_MEGA_REVIEWED_ROUTES[key].values() for n in seq}
    split=re.compile(r'(?i)^\(\s*(\(\s*\(\s*ailevel\s*\).*?\))\s*\|\|\s*\(\s*\(\s*!\s*ailevel\s*\)\s*&&\s*\(\s*command\s*=\s*"[^"]+"\s*\)\s*\)\s*\)$')
    out=[]
    for conditions in groups.values():
        if len(conditions)<3:continue
        assignment=re.fullmatch(var54+r'\s*:=\s*(\d+)',conditions[-1])
        if not assignment or int(assignment[1]) not in reviewed:continue
        n=int(assignment[1])
        ai=split.fullmatch(conditions[0])
        if not ai or any(re.search(var54,v) for v in conditions[:-1]):continue
        virtual=bop_mega_entry_body(body,common,[[ai[1],*conditions[1:-1]]],n)
        if virtual and bop_mega_cpu_body(virtual,n):
            out.append((n,path,header,virtual))
    return out


def bop_mega_catalog(key,catalog):
    for kind,numbers in BOP_MEGA_REVIEWED_ROUTES.get(key,{}).items():
        for n in numbers:
            item=catalog.get(n,{})
            ev=item.get('universalEvidence',{})
            evidence=ev.get('positiveMeter') if kind=='charge' else ev.get('attack')
            if evidence:
                item.update(kind=kind,candidate=True,reviewedMegaRoute=True)


def bop50_discover(files,catalog,extra_routes=()):
    defs={};blocks={};entries={};command_names=set()
    for p in files:
        if p.suffix.lower()=='.cmd':
            for section in re.split(r'(?im)^\s*\[command\][^\r\n]*',p.read_text(encoding='latin1'))[1:]:
                section=re.split(r'(?m)^\s*\[',section,maxsplit=1)[0];name=_bop25_field(section,'name').strip('"');seq=_bop25_field(section,'command')
                if name and len(seq.split(','))>=3:command_names.add(name.casefold())
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_text(encoding='latin1')):
            if n is None:continue
            typ=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
            if k=='statedef' and n>=0:defs.setdefault(n,[]).append(b)
            elif k=='state' and n>=0:blocks.setdefault(n,[]).append(b)
            elif k=='state' and n in (-1,-2,-3) and typ in ('changestate','selfstate') and v.isdigit():entries.setdefault(int(v),[]).append((h,b))
    for n,path,h,b in extra_routes:
        entries.setdefault(n,[]).append((h,b))
    def evidence(n):
        visited={n};todo=[n];found=set();writes=set();paid=0;gain=False;attrs=set();helpers=set()
        for depth in range(4):
            more=[]
            for state in todo:
                for b in defs.get(state,[]):
                    v=_bop25_field(b,'poweradd')
                    if re.fullmatch(r'-\d+',v):paid=max(paid,-int(v))
                for b in blocks.get(state,[]):
                    t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value');found.add(t)
                    if t in ('hitdef','projectile','reversaldef'):attrs.update(re.findall(r'(?i)\b(?:NA|NP|NT|SA|SP|ST|HA|HP|HT)\b',_bop25_field(b,'attr').upper()))
                    if t=='varset' and state==n:writes.update((x,y) for x,y in bop50_literals(b) if y>0)
                    if t=='poweradd' and re.fullmatch(r'-?\d+',v):
                        paid=max(paid,-int(v));gain|=state==n and int(v)>0
                    dest=_bop25_field(b,'stateno') if t=='helper' else v if t=='changestate' else ''
                    if state==n and t=='helper' and dest.isdigit() and int(dest) in defs:helpers.add(int(dest))
                    if dest.isdigit() and int(dest)>=200 and int(dest) in defs and int(dest) not in visited and len(visited)<48 and (t=='helper' or int(dest) not in entries):visited.add(int(dest));more.append(int(dest))
            todo=more
        return found,writes,paid,gain,attrs,helpers
    for n,a in catalog.items():
        if n<200 or len(defs.get(n,[]))!=1:continue
        routes=entries.get(n,[]);labels=' '.join(h for h,b in routes);pred=' '.join(x for h,b in routes for _,x in bop28_triggers(b))
        if not routes or re.search(r'(?i)\b(debug|cheat|testmode|taunt|tagin|tagout|partner assist|team hyper|delayed hyper|winpose|intro)\b',labels):a['candidate']=False;continue
        if not (a['nativeAI'] or a['command']):continue
        found,writes,paid,gain,attrs,helpers=evidence(n);attack=bool(found&{'hitdef','projectile','reversaldef'})
        unlock=[(k,v) for k,v in writes if any(other!=n and any(re.search(r'(?i)\bvar\(\s*'+str(k)+r'\s*\)\s*=\s*'+str(v)+r'(?!\d)',x) for x in row.get('requirements',[])) for other,row in catalog.items())]
        cmd_names=re.findall(r'(?i)command\s*=\s*"([^"]+)"',pred);label=labels+' '+' '.join(cmd_names)
        motion=any(x.casefold() in command_names for x in cmd_names)
        form=bool(unlock and re.search(r'(?i)transform|awakening|haki|mode|forma|henshin|ascen|evolu',label))
        charge=bool(gain and not attack and re.search(r'(?i)charg|carg|chakra|energy|ki power',label))
        threshold=max([int(m[1]) for x in a.get('requirements',[]) if (m:=re.fullmatch(r'(?i)power\s*>=\s*(\d+)',x))],default=0)
        if form:a.update(kind='form',candidate=True,universalForm=unlock[0] if len(unlock)==1 else None)
        elif charge:a.update(kind='charge',candidate=True)
        elif attack and a['kind'] in ('super','special','counter'):
            a['candidate']=True
        elif attack and (paid>0 and threshold>=paid or attrs&{'SA','SP','ST','HA','HP','HT'} or motion or re.search(r'(?i)\b(special|ultimate|hyper|super|especial|ougi)\b',label)):
            a.update(kind='super' if paid>=1000 or attrs&{'HA','HP','HT'} or re.search(r'(?i)\b(ultimate|hyper|super|ougi)\b',label) else 'special',candidate=True)
        elif a['kind']=='form':a['candidate']=False # label alone isn't a persistent form
        elif a['kind']=='charge' and not gain:a['candidate']=False
        a['universalEvidence']={'attack':attack,'literalCost':paid,'threshold':threshold,'positiveMeter':gain,'formWrites':unlock,'stateWrites':sorted(writes),'directHelpers':sorted(helpers),'hitAttributes':sorted(attrs),'motionCommand':motion}
        # Explicitly classify native-only hit escapes; never manufacture neutral counters.
        a['costEvidence']=max(a.get('costEvidence',0),min(paid,threshold))
    return catalog


def bop50_clone(key,kind,num,body,item):
    if key=='ben_master_control' and num==10000:return None # manual Omnitrix menu is not a CPU route
    if key=='ben_ultimate_alien' and num==301:return None # stale selector, native 300 is authoritative
    if key=='neji_gabrieldra' and num==1000 and kind=='super':
        if not re.search(r'(?i)power\s*>=\s*3000',body):return None
        body='type = ChangeState\ntriggerall = StateType = S\ntriggerall = Power >= 3000\ntriggerall = P2BodyDist X <= 90\ntrigger1 = Ctrl\nvalue = 1000\n'
        return bop28_clone(key,kind,num,body,universal=True)
    if item.get('reviewedMegaRoute') and key!='neji_gabrieldra':
        body=bop_mega_cpu_body(body,num)
        if body is None:return None
    tr=' '.join(x for _,x in bop28_triggers(body));manual=bool(re.search(r'(?i)\bcommand\b',tr))
    if re.search(r'(?i):=|\b(?:debug|cheat|testmode|partner)\b',tr) or not re.search(r'(?i)\b(?:command|ailevel)\b',tr):return None
    if item.get('reviewedLegendsRoute'):
        return bop_legends_clone(key,kind,num,body,item)
    ev=item.get('universalEvidence',{})
    if key=='uryu' and (num in BOP_URYU_ROUTES or num==115):
        if manual:return None # retain native human entry; CPU geometry is authoritative
        if num in BOP_URYU_ROUTES and not ev.get('attack'):return None
        body=bop41_strip_rng(body)
    # Paid techniques without an explicit threshold, conditional writes and hit escapes
    # cannot be safely synthesized. Native execution remains available.
    if ev.get('literalCost',0)>0:
        # Add a conservative literal minimum to this cloned branch, rather than
        # inheriting a resource threshold from a different command variant.
        body=_bop25_gate(body,'Power >= '+str(ev['literalCost']))
    if kind=='form' and item.get('reviewedDbForm'):
        return bop28_clone(key,kind,num,body,manual,strict_manual=False,audited=True,universal=True)
    if kind=='form' and num in BOP_BEN_FORMS.get(key,set()):
        return bop28_clone(key,kind,num,body,manual,strict_manual=False,audited=True,universal=True)
    if manual and kind=='form' and not item.get('universalForm'):return None
    if manual and kind=='charge' and not ev.get('positiveMeter'):return None
    if manual and kind in ('special','super','counter') and not ev.get('attack'):return None
    if re.search(r'(?i)\bmovetype\s*=\s*H\b',tr):return None
    # Command-only free techniques are accepted only with actual attack/charge evidence,
    # intact source conditions, root control and a conservative range bound.
    return bop28_clone(key,kind,num,body,manual,strict_manual=False,audited=False,universal=bool(ev.get('attack') or ev.get('positiveMeter') or item.get('universalForm')))


def bop_legends_certify(key,profile,report):
    required={'charge':BOP_LEGENDS_CHARGE[key],
              'form':set(BOP_LEGENDS_FORMS.get(key,{})),
              'special':BOP_LEGENDS_BEAMS if key=='gogeta' else BOP_LEGENDS_SUPPORT.get(key,set())}
    if key in BOP_LEGENDS_FINISHERS:required['super']={BOP_LEGENDS_FINISHERS[key]}
    for kind,states in required.items():
        missing=states-set(profile.get(kind,[]))
        if missing:raise ValueError(f'{key}: reviewed Legends {kind} routes missing {sorted(missing)}')
    report['reviewedLegendsCharge']=sorted(required['charge'])
    report['reviewedLegendsForms']=sorted(required['form'])

def bop50_certify(upstream,profiles,report):
    for k,r in report.items():
        p=profiles.get(k,{})
        actual={n for kind in BOP30_KINDS for n in p.get(kind,[])}
        candidates={a['state'] for a in p.get('catalog',[]) if a.get('candidate')}
        if p.get('rankedRoutes',0)!=len(actual):raise ValueError(k+': generated rank count mismatch')
        if not actual:raise ValueError(k+': no safe generated ability routes; review required before deployment')
        if k in BOP_WAVE_KEYS and not p.get('charge'):raise ValueError(k+': missing expansion charge')
        if k in BOP61_REST:
            expected={20500,BOP_STREET_CHARGE} if k=='kratos' else {500}
            if not expected.issubset(p.get('charge',[])):raise ValueError(k+': required charge routes missing')
            if k in BOP61_FORMS and BOP61_FORMS[k][0] not in p.get('form',[]):
                raise ValueError(k+': required mode route missing')
        if k in BOP_LEGENDS_CHARGE:bop_legends_certify(k,p,r)
        if k in BOP_STREET_KEYS:
            if BOP_STREET_CHARGE not in p.get('charge',[]):raise ValueError(k+': BOP charge route did not compile')
            attacks={a['state'] for a in p['catalog'] if a.get('universalEvidence',{}).get('attack')}
            ranked=attacks & {n for kind in ('special','super','counter') for n in p.get(kind,[])}
            if not ranked:raise ValueError(k+': no ranked offensive route with attack evidence')
            r['rankedAttacks']=sorted(ranked)
        if k in BOP_DB_FORMS:
            recognized=set(p.get('form',[])) & BOP_DB_FORMS[k].keys()
            if not recognized:raise ValueError(k+': no source-reviewed Dragon Ball transformation route survived compilation')
            r['reviewedFormRoutes']=sorted(recognized)
            r['unresolvedReviewedForms']=sorted(BOP_DB_FORMS[k].keys()-recognized)
        if k in BOP_BLEACH_FORMS:
            recognized=set(p.get('form',[])) & BOP_BLEACH_FORMS[k].keys()
            r['reviewedBleachForms']=sorted(recognized)
            r['unresolvedBleachForms']=sorted(BOP_BLEACH_FORMS[k].keys()-recognized)
            if not recognized:print('WARNING no reviewed Bleach form compiled:',k,flush=True)
        r.update(stage='static-validated',generatedRoutes=len(actual),candidateRoutes=len(candidates),unresolved=sorted(candidates-actual),skipped=p.get('skipped',[]),formGraph=p.get('formGraph',{}),runtime='pending CI browser gate')
        # Candidate routes that cannot be safely cloned remain native; explicit diagnostics.
        if candidates-actual:print('WARNING universal native-only/unresolved:',k,sorted(candidates-actual),flush=True)
    (upstream/'bop-universal-report.json').write_text(json.dumps({'schema':1,'reviewedOverrides':sorted(BOP50_REVIEWED),'fighters':report},indent=2)+'\n')
    return report


BOP_COMBAT_FAILURES=('foreignLock','heldAnimation','stateCycle','stateLoopLimit','invalidProjectile','expansionRecovery')


def bop50_match_result(key,events,result):
    if result not in ('completed','draw'):raise ValueError(key+': invalid native match result '+str(result))
    kinds=('special','super','form','counter','mobility','charge')
    attacks={1:0,2:0};damage={1:0,2:0};state={}
    for event,_,side,value in events:
        if event in BOP_COMBAT_FAILURES:
            raise ValueError(f'{key}: {event} in native qualification; side={side}, value={value}, lastStates={state}')
        if side not in attacks:continue
        if event=='flightState':state[side]=value
        elif event=='attackTicks':attacks[side]+=value
        elif event=='opponentDamage':damage[side]+=value
    for side in attacks:
        if attacks[side]<=0:raise ValueError(f'{key}: no owned attack observed for side {side}')
        if damage[side]<=0:raise ValueError(f'{key}: no opponent damage observed for side {side}')
    observed={k:sorted({v for event,_,side,v in events if event==k and side==1}) for k in kinds}
    return {'result':result,'attackTicks':attacks[1],'attackTicksBySide':attacks,'opponentDamageBySide':damage,'observedAbilityStates':observed,'eligibleStates':sorted({v for e,_,side,v in events if e=='eligibleRoute' and side==1}),'persistentForms':sorted({v for e,_,side,v in events if e=='persistentForm' and side==1 and v>0}),'hpChanged':True,'note':'One real match; not exhaustive move coverage'}


def bop50_selftest():
    bopdb_selftest()
    bopbleach_selftest()
    bop_hokage_genos_selftest()
    bopsaitama_selftest()
    bop_crossover_selftest()
    bop6_source_selftest()
    bop_crossover_trim_selftest()
    bop_aligned_portrait_selftest()
    bop_legends_selftest()
    assert bopscale_pair('80, -100',.5)=='40, -50'
    assert bopscale_pair('Const(size.xscale)*80,-100',.5) is None
    assert bopscale_pair('0,0',.5)=='0, 0'
    assert bopscale_expr_pair('35*Helper(999999),Fvar(16),-36*Helper(999999),Fvar(16)',.5,'beerus') is None
    assert bopscale_expr_pair('35*Helper(999999),Fvar(16),-36',.5,'beerus')=='35*Helper(999999),Fvar(16), -18'
    assert bopscale_expr_pair('var(2)*20,-40',.5)=='(var(2)*20) * 0.50000, -20'
    assert bop_idle_body_height([(-62,2),(-21,-15)])==64
    # Numeric AIR aliases must resolve the standing animation, not action 010.
    air='[Begin Action 010]\n9,9,0,0,5\n[Begin Action 000]\n0,0,0,0,8\n[Begin Action 1]\n1,0,0,0,8\n'
    assert bop50_section(air,'Begin Action 0')[2]=='0,0,0,0,8\n'
    assert bop50_section(air,'Begin Action 10')[2]=='9,9,0,0,5\n'
    assert bop50_section(air,'Begin Action 2') is None
    assert bop50_section('[Size]\nxscale=1\n','size')[2]=='xscale=1\n'
    # Deterministic safety tests are part of every native cache miss.
    b='type = ChangeState\ntrigger1 = AILevel > 0 && Ctrl\nvalue = ifelse(Pos Y < 0,1280,1200)\n'
    a=bop50_split(b,{1200,1280});assert a and 'value = 1280' in a[0] and '!(Pos Y < 0)' in a[1]
    predicate = 'Pos Y < 0'
    assert bop50_split(b.replace(predicate,'Random < 500'),{1200,1280}) is None
    assert bop50_split(b,{1280}) is None
    for term in ['var(0)', '(Pos X < 0 && fvar(3) >= -2.5)', 'ctrl || StateType = S']:
        assert bop50_split(b.replace(predicate,term),{1200,1280})
    for term in ['var(1) := 2', 'command = "a"', 'ctrl && ', 'helper(2)', 'ctrl ' * 5000]:
        assert bop50_split(b.replace(predicate,term),{1200,1280}) is None
    directory = bytearray(64 + 3*28)
    directory[:12] = b'ElecbyteSpr\0'
    directory[15] = 2
    struct.pack_into('<II',directory,36,64,3)
    for index, link, size in [(0,0,0), (1,0,10), (2,1,0)]:
        struct.pack_into('<7HBBIIHH',directory,64+index*28,1,index,35,60,0,0,link,0,0,0,size,0,0)
    assert bop50_sprite_sizes(directory) == {(1,0):None, (1,1):(35,60), (1,2):(35,60)}
    assert bop50_literals('type=VarSet\nvar(9) = 1\n')==[(9,1)]
    events=[['attackTicks','',1,10],['attackTicks','',2,5],['special','',1,1234],
            ['opponentDamage','',1,200],['opponentDamage','',2,20]]
    assert bop50_match_result('fixture',events,'completed')['observedAbilityStates']['special']==[1234]
    bad_traces=[events+[[kind,'',1,410]] for kind in BOP_COMBAT_FAILURES]
    bad_traces.extend([events[:-1],events[1:]+[['charge','',1,889990]],
                       events[:3]+[['flightLife','',1,4000],['flightLife','',1,3999]]])
    for bad in bad_traces:
        try:bop50_match_result('fixture',bad,'completed')
        except ValueError:pass
        else:raise AssertionError('Unsafe qualification accepted')
    assert bop50_go(BOP30_GO,{})==BOP30_GO
    assert '"fixture_unknown"' in bop50_go(BOP30_GO,{'fixture_unknown':{'universal':True}})
    print('Universal compiler guard, dispatcher and qualification selftests passed',flush=True)


def bop50_go(source,profiles,form=False):
    keys=sorted(k for k,r in profiles.items() if r.get('universal'))
    if not keys:return source
    name='bop41Adapted' if form else 'bop44Expansion'
    old=re.search(r'func '+name+r'\(c \*Char\) bool \{[^\n]+\}',source)
    if not old:raise ValueError('Universal Go anchor '+name)
    s=old[0].replace('switch bop30Key(c) {','switch bop30Key(c) {case '+','.join(json.dumps(k) for k in keys)+':return true; ',1)
    source=source[:old.start()]+s+source[old.end():]
    if form:
        branches=[]
        for key in keys:
            if key in BOP_BEN_KEYS:continue
            p=profiles[key];forms=[(a['state'],a.get('universalForm')) for a in p.get('catalog',[]) if a['state'] in p.get('form',[]) and a.get('universalForm')]
            overlays=[]
            if key=='gogeta':
                # Temporary modes overlay the persistent transformation. Report
                # the active overlay first and return to the base on expiration.
                overlays=[(n,v) for n,v in forms if v[0]!=2]
                forms=[(n,v) for n,v in forms if v[0]==2]
            if key in BOP_BLEACH_FORMS or key=='vegito':
                # Multiple native entry routes can reach the same persistent form; use a canonical state for tracking.
                unique={}
                for n,v in sorted(forms):unique.setdefault(tuple(v),n)
                forms=[(n,v) for v,n in unique.items()]
            pairs=[tuple(x) for _,x in forms]
            # Only unambiguous single-variable forms; never write the pack's variables.
            if forms and len(set(pairs))==len(pairs) and len({v[0] for v in pairs})==1:
                branches.append(' case '+json.dumps(key)+':\n  switch c.varGet('+str(pairs[0][0])+').ToI() {'+''.join('case '+str(v[1])+':f='+str(n)+';' for n,v in forms)+'}\n')
                if overlays:
                    checks=''.join(f'case c.varGet({var}).ToI()=={value}: f={n};' for n,(var,value) in overlays)
                    branches[-1]+='  switch {'+checks+'}\n'
        if branches:source=once(source,' default:return\n }\n if f!=m.bop41Form',''.join(branches)+' default:return\n }\n if f!=m.bop41Form','Universal form tracking')
    return bopben_track_go(source,profiles) if form else source



# Ben 10 reviewed balance profile. Keep imported assets unchanged; rebuild from source.
BOP_BEN_KEYS={'ben_master_control','ben_ultimate_alien'}
BOP_BEN_ULT={1700,2700,3700,4700,12700,16700,34700}
BOP_BEN_MASTER_ULT={1001,2001,9800,13001}
BOP_BEN_FORMS={'ben_master_control':{10001,9111,1001,2001,9800,13001},'ben_ultimate_alien':{300,985,1700,2700,3700,4700,12700,16700,34700}}
BOP_BEN_COSTS={'ben_master_control':{10001:200,9111:3000,1001:1000,2001:1000,9800:1500,13001:1000},'ben_ultimate_alien':{300:0,985:3000,**{n:1000 for n in BOP_BEN_ULT}}}
def bopben_round_flags(body):
    # A continuously asserted global timerfreeze can prevent a timed match from
    # ever finishing, even if the renderer and combat remain active. Preserve
    # all other flags, moving them into consecutive slots for legacy CNS syntax.
    fields=('flag','flag2','flag3')
    flags=[_bop25_field(body,k) for k in fields]
    if not any(v.lower()=='timerfreeze' for v in flags):return body,False
    kept=[v for v in flags if v and v.lower()!='timerfreeze']
    if not kept:
        return _bop25_set(body,'type','Null'),True
    body=re.sub(r'(?im)^[ \t]*flag(?:2|3)?[ \t]*=[^\r\n]*(?:\r?\n|$)','',body)
    for k,v in zip(fields,kept):body=_bop25_set(body,k,v)
    return body,True


# Omnitrix browsing must be interruptible and must never depend on cosmetic helpers.
BOPBEN_WATCH_STATES={'ben_master_control':{10000,10001},'ben_ultimate_alien':{300,301}}
BOPBEN_MASTER_TRANSFORM=set(range(9001,9010))|set(range(9991,9998))|{99999,10000000}
BOPBEN_WATCH_COOLDOWN=180

def bopben_watch_fix(d,files):
    key=d.name; master=key=='ben_master_control'; watch=BOPBEN_WATCH_STATES[key]
    report={}
    def mark(k):report[k]=report.get(k,0)+1
    def replace_triggers(b,expr):
        b=re.sub(r'(?im)^[ \t]*trigger(?:all|\d+)[ \t]*=[^\r\n]*(?:\r?\n|$)','',b)
        return _bop25_gate(b,expr).replace('triggerall = '+expr,'trigger1 = '+expr,1)
    def next_trigger(b,expr):
        nums=[int(g[7:]) for g,_ in bop28_triggers(b) if g!='triggerall']
        return b.rstrip()+f'\ntrigger{max(nums,default=0)+1} = {expr}\n\n'
    def stamp(n):
        return f'\n[State {n}, BOP Omnitrix retry cooldown]\ntype = MapSet\ntriggerall = !IsHelper && RoundState = 2\ntrigger1 = 1\nmap = "bop_ben_watch_until"\nvalue = GameTime + {BOPBEN_WATCH_COOLDOWN}\nignorehitpause = 1\n\n'
    def fix(n,k,h,b):
        if n is None:return b
        if k=='statedef' and n in watch:
            mark('watchStates');return b.rstrip()+'\n'+stamp(n)
        if k=='statedef' and master and n in BOPBEN_MASTER_TRANSFORM:
            return b.rstrip()+'\n'+f'[State {n}, BOP remember successful alien]\ntype = MapSet\ntriggerall = !IsHelper && Var(1) > 0\ntrigger1 = Time = 0\nmap = "bop_ben_last_alien"\nvalue = Var(1)\nignorehitpause = 1\n\n'
        if k!='state':return b
        t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value');tr=bop28_triggers(b);txt=' '.join(x for _,x in tr)
        # All literal entry routes, including positive-state common movement routes,
        # inherit the same guard. The AI route compiler retains this non-input predicate.
        if t in ('changestate','selfstate') and v.isdigit() and int(v) in watch and n not in watch:
            b=_bop25_gate(b,'!AILevel || (!IsHelper && GameTime >= Map(bop_ben_watch_until) && !InGuardDist && P2MoveType != A)');mark('entryCooldown')
            if master and v=='10000':b=_bop25_gate(b,'AILevel = 0')
            if not master and v=='300':
                b=re.sub(r'(?im)^([ \t]*trigger(?:all|\d+)[ \t]*=[ \t]*)var\(53\)\s*>=\s*950(?=\s*(?:;|$))',r'\g<1>Var(53) >= 800',b)
                b=_bop25_gate(b,'!AILevel || (Var(2) = 0 && Var(53) >= 800)')
        if n in (-1,-2,-3) and t=='nothitby':
            b=_bop25_gate(b,'IsHelper || ('+' && '.join('StateNo != '+str(x) for x in sorted(watch))+')');mark('passiveImmunityExcludedFromWatch')
        if n in watch and t=='nothitby':
            mark('watchImmunityRemoved');return _bop25_set(b,'type','Null')
        if master and n==10001 and t=='changestate' and v in {str(x) for x in BOPBEN_MASTER_TRANSFORM}:
            b,c=re.subn(r'(?im)^[ \t]*triggerall[ \t]*=[ \t]*numhelper\(9050\)\s*=\s*1[ \t]*(?:;[^\r\n]*)?(?:\r?\n|$)','',b)
            if c:mark('cosmeticHelperDependenciesRemoved')
            if v=='9997' and re.search(r'(?i)var\(1\)\s*=\s*15\b',txt):
                b=_bop25_set(b,'value','9996');mark('nativeForm15RouteRestored')
            if v=='9001':
                # At tick 45 the native RNG has finished. Recover only an invalid
                # selection, keeping the original unlocked-form conditions otherwise.
                fallback='type = VarSet\ntriggerall = Time >= 45\ntrigger1 = Var(1) < 1 || Var(1) > 17 && Var(1) != 22\nv = 1\nvalue = 1 + Random % 16\n\n'
                diversity='[State 10001, BOP diversify available alien]\ntype = VarSet\ntriggerall = AILevel > 0 && Time >= 45\ntrigger1 = Var(1) = [1,16] && Var(1) = Map(bop_ben_last_alien)\nv = 1\nvalue = 1 + ((Map(bop_ben_last_alien) + Random % 15) % 16)\npersistent = 0\n\n'
                return fallback+diversity+h+b
        if master and n in (10000,10001) and t=='changestate' and v=='0' and re.search(r'(?i)numhelper\(9050\)\s*=\s*0',txt):
            mark('boundedWatchExit')
            if n==10001:return replace_triggers(b,'Time >= 65')
            return next_trigger(b,'Time >= ifelse(AILevel > 0,65,300)')
        if not master and n==300 and t=='varset' and _bop25_field(b,'v')=='2' and v=='1+random%28':
            b=replace_triggers(b,'Time >= 25 && Var(2) = 0');mark('robustFormCommit')
            b=_bop25_set(b,'value','ifelse(Map(bop_ben_last_alien) >= 1, 1 + ((Map(bop_ben_last_alien) + Random % 27) % 28), 1 + Random % 28)')
            b+='\n[State 300, BOP record selected alien]\ntype = MapSet\ntrigger1 = Var(2) > 0\nmap = "bop_ben_last_alien"\nvalue = Var(2)\nignorehitpause = 1\n\n'
        if not master and n==300 and t=='changestate' and v=='0':
            b=next_trigger(b,'Time >= 50');mark('boundedWatchExit')
        if master and n in BOPBEN_MASTER_TRANSFORM:
            if t=='nothitby':
                b=_bop25_gate(b,'Time < 45');mark('cinematicImmunityBounded')
            if t=='changestate' and v in ('0','11011') and re.search(r'(?i)animtime\s*=\s*0',txt):
                b=next_trigger(b,'Time >= '+str(145 if n==10000000 else 110));mark('boundedTransformationExit')
        if master and n in (9050,9054) and t=='changeanim' and v.isdigit():
            b=_bop25_gate(b,'Anim != '+v);mark('selectorAnimationRestartRemoved')
        if master and n==10001 and t in ('playsnd','envshake') and re.search(r'(?i)var\(1\)|numhelper\(9050\)',txt):
            b=_bop25_set(b,'persistent','0');mark('selectionEffectThrottle')
        if master and n in watch and t=='helper' and _bop25_field(b,'id')=='9050':
            b=_bop25_gate(b,'NumHelper(9050) = 0');b=_bop25_set(b,'persistent','0');mark('selectorHelperGuard')
        return b
    for p in files:
        if not master:
            # State 301 is an unused copied selector with destinations that are
            # not valid root transformation states in this pack. Route it to the
            # actual native state 300 (which commits Var(2)), not those stale IDs.
            raw=p.read_bytes().decode('latin1');blocks=_bop25_blocks(raw)
            for i,(a,z,n,k,h,b) in enumerate(blocks):
                if n==301 and k=='statedef':
                    end=next((x[0] for x in blocks[i+1:] if x[3]=='statedef'),len(raw))
                    bridge='\n[State 301, BOP native selector bridge]\ntype = ChangeState\ntrigger1 = 1\nvalue = ifelse(Var(2) = 0,300,0)\nctrl = ifelse(Var(2) = 0,0,1)\n\n'
                    raw=raw[:a]+h+b.rstrip()+'\n'+bridge+raw[end:]
                    p.write_bytes(raw.encode('latin1'));mark('legacySelectorBridge');break
        _bop25_modify(p,fix)
    # The bridge must not create an immunity window; it immediately enters 300.
    if report.get('watchStates')!=2 or report.get('boundedWatchExit',0)<1 or report.get('watchImmunityRemoved',0)!=(2 if master else 1):
        raise ValueError(key+': unexpected Omnitrix script anchors '+str(report))
    if master and (report.get('cosmeticHelperDependenciesRemoved')!=18 or report.get('cinematicImmunityBounded')!=18):
        raise ValueError(key+': incomplete native selector/transform routes '+str(report))
    if not master and (report.get('legacySelectorBridge')!=1 or report.get('robustFormCommit')!=1):
        raise ValueError(key+': incomplete native selector route '+str(report))
    return report


def bopben_watch_samples(key,opponent,events):
    # Flight snapshots arrive every 90 ticks. Three uninterrupted observations
    # of an owned browsing state exceed the 65-tick CPU limit by a wide margin.
    # Paused/foreign-state samples do not count. No requirement that RNG selects
    # an alien during a particular short qualification match.
    watch={i:BOPBEN_WATCH_STATES.get(k,set()) for i,k in ((1,key),(2,opponent))}
    pause=0;states={};streak={1:0,2:0};peak={1:0,2:0}
    for event,_,side,value in events:
        if event=='flightPause':pause=value
        elif event=='flightState':states[side]=value
        elif event=='flightOwn' and side in watch:
            streak[side]=streak[side]+1 if value==1 and pause<=0 and states.get(side) in watch[side] else 0
            peak[side]=max(peak[side],streak[side])
            if streak[side]>=3:raise ValueError(f'Omnitrix selection loop: side={side}, state={states.get(side)}')
    return {'maxConsecutiveWatchSamples':peak,'samplingTicks':90}


def bopben_watch_selftest():
    row=lambda s:[['flightPause','',0,0],['flightState','',1,s],['flightOwn','',1,1]]
    assert bopben_watch_samples('ben_master_control','zoro',row(10001)+row(0)+row(10001))['maxConsecutiveWatchSamples'][1]==1
    try:bopben_watch_samples('ben_master_control','zoro',row(10001)*3)
    except ValueError:pass
    else:raise AssertionError('Omnitrix browsing loop accepted')
    # Do not generate CPU routes for the human command-only selector.
    assert bop50_clone('ben_master_control','form',10000,'type = ChangeState\ntrigger1 = command = "start"\nvalue = 10000\n',{}) is None
    print('Omnitrix selection regression tests passed',flush=True)



def bopben_wall_run(n,b):
    """Bound the reviewed Master Control state 2200/2205 cinematic pair."""
    t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
    def replace_trigger(key,old,new):
        nonlocal b
        rx=re.compile(FIELD_PREFIX+key+r'[ \t]*=[ \t]*)'+old+r'(?=[ \t]*(?:;|\r?$))')
        b,count=rx.subn(lambda m:m[1]+new,b)
        if count!=1:raise ValueError('Master Control wall run trigger changed: '+str(n)+' '+key)
    if n==2200:
        if t=='targetbind':
            replace_trigger('trigger1',r'time\s*=\s*\[36,\s*400\]','Time = [36, 150]')
            return _bop25_gate(b,'NumTarget > 0'), 'wallBindBounded'
        if t in ('velset','turn'):
            replace_trigger('triggerall',r'time\s*<\s*300','Time < 120')
            return b,'wallRunShortened'
        if t=='changestate' and v=='50':
            replace_trigger('triggerall',r'time\s*>=\s*300','Time >= 120')
            replace_trigger('trigger3',r'time\s*=\s*350','Time >= 150')
            return b,'wallExitBounded'
        if t=='playsnd' and re.search(r'(?i)frontedgebodydist\s*<\s*15',_bop25_field(b,'trigger1')):
            return _bop25_set(b,'persistent','0'),'wallSoundBounded'
    elif n==2205:
        if t=='lifeadd' and v=='-20':
            # Wall contact can remain true for hundreds of frames. Preserve
            # a substantial wall impact, but only once per victim state entry,
            # including during hitpause.
            b=_bop25_set(b,'value','-120')
            return _bop25_set(b,'persistent','0'),'wallDamageBounded'
        if t=='changestate' and v=='261':
            if _bop25_field(b,'trigger2'):raise ValueError('Master Control victim exit changed')
            return _bop25_set(b,'trigger2','Time >= 170'),'wallVictimExitBounded'
    return b,''

def bopben_wall_selftest():
    body='\ntype = LifeAdd\ntrigger1 = frontedgebodydist < 15\ntrigger2 = BACKEDgebodydist < 15\nvalue = -20\n'
    new,mark=bopben_wall_run(2205,body)
    assert mark=='wallDamageBounded' and _bop25_field(new,'value')=='-120'
    assert _bop25_field(new,'persistent')=='0'
    assert bopben_wall_run(2206,body)==(body,'')
    body='\ntype = ChangeState\ntriggerALL= TIME >= 300\ntrigger1 = frontedgebodydist < 15\ntrigger2 = backedgebodydist < 15\ntrigger3 = time = 350\nvalue = 50\n'
    new,mark=bopben_wall_run(2200,body)
    assert mark=='wallExitBounded' and 'Time >= 120' in new and 'Time >= 150' in new
    print('Master Control wall-run damage and recovery regression passed',flush=True)


def bopben_balance(d,files,refs):
    key=d.name
    if key not in BOP_BEN_KEYS:return {}
    master=key=='ben_master_control'
    report={}
    def mark(k):report[k]=report.get(k,0)+1
    main=bop27_path(d,refs['cns'])
    raw=main.read_text(encoding='latin1')
    a,z,body=bop50_section(raw,'Data')
    for field,val in [('life','1000'),('attack','90'),('defence','100')]:
        body=_bop25_set(body,field,val)
    main.write_bytes((raw[:a]+body+raw[z:]).encode('latin1'))
    # Inventory custom target states for audit.
    target_states=set()
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_text(encoding='latin1')):
            if k!='state':continue
            t=_bop25_field(b,'type').lower()
            if t=='targetstate':
                v=_bop25_field(b,'value')
                if v.isdigit():target_states.add(int(v))
            if t in ('hitdef','projectile'):
                for field in ('p2stateno',):
                    v=_bop25_field(b,field)
                    if v.isdigit():target_states.add(int(v))
    report['customTargetStates']=len(target_states)
    # Native direct-damage is independent of HitDef damage and must be treated separately.
    def adjust(n,k,h,b):
        if k=='statedef':
            # Master Control unlock is retained; ultimate transformations have real costs.
            if master and n in BOP_BEN_MASTER_ULT:
                costs={1001:-1000,2001:-1000,9800:-1500,13001:-1000}
                b=_bop25_set(b,'poweradd',str(costs[n]));mark('ultimateCosts')
            return b
        if k!='state':return b
        t=_bop25_field(b,'type').lower();v=_bop25_field(b,'value')
        tr=bop28_triggers(b);txt=' '.join(x for _,x in tr)
        if t=='assertspecial':
            b,removed=bopben_round_flags(b)
            if removed:mark('timerFreezeRemoved')
            if any(_bop25_field(b,f).lower()=='roundnotover' for f in ('flag','flag2','flag3')):
                # Retain short original intro/outro presentation, never indefinite.
                b=_bop25_gate(b,'Time < 300');mark('roundEndBounded')
        if master and n==191 and t=='changestate' and v=='0' and re.search(r'(?i)animtime\s*=\s*0',txt):
            # Broken/looping intro animation must still return to standing.
            used={name.lower() for name,_ in tr};idx=next(i for i in range(1,100) if 'trigger'+str(i) not in used)
            b=b.rstrip()+f'\ntrigger{idx} = Time >= 300\n\n';mark('introExitBounded')
        if t in ('hitdef','projectile'):
            damage=_bop25_field(b,'damage')
            m=re.fullmatch(r'(-?\d+)\s*(?:,\s*(-?\d+))?',damage)
            if m:
                hit=int(m[1]);guard=int(m[2]) if m[2] is not None else None
                # Keep low multi-hit damage; reduce upper tail, retaining technique hierarchy.
                attr=_bop25_field(b,'attr').upper()
                cap=72 if re.search(r',\s*H[APT]\b',attr) else 48
                factor=.52 if master else .68
                new= min(cap,max(1,round(hit*factor))) if hit>0 else hit
                g=min(15,max(0,round(guard*.55))) if guard is not None else None
                if new!=hit or g!=guard:
                    b=_bop25_set(b,'damage',str(new)+((','+str(g)) if g is not None else ''));mark('hitDamage')
            elif damage:
                # Actual audited nonliteral expressions from these two packs only.
                if re.fullmatch(r'(?i)ceil\(fvar\(0\)\),\s*ceil\(fvar\(0\)\*0\.5\)',damage):
                    b=_bop25_set(b,'damage','ifelse(Ceil(FVar(0)) > 60, 60, Ceil(FVar(0))), ifelse(Ceil(FVar(0)*0.5) > 10, 10, Ceil(FVar(0)*0.5))');mark('dynamicDamage')
                elif re.fullmatch(r'(?i)enemy,\s*lifemax/28\.5',damage):
                    b=_bop25_set(b,'damage','45, 8');mark('dynamicDamage')
                elif re.fullmatch(r'(?i)ifelse\(root,prevstateno=180030,5,15\)',damage):
                    pass # already bounded 5/15
                else:raise ValueError(key+': unexpected damage expression: '+damage)
            for field,limit in [('getpower',55),('givepower',40)]:
                val=_bop25_field(b,field)
                m=re.fullmatch(r'(-?\d+)\s*(?:,\s*(-?\d+))?',val)
                if m:
                    vals=[int(x) for x in m.groups() if x is not None]
                    new=[min(x,limit if i==0 else 15) for i,x in enumerate(vals)]
                    if vals!=new:b=_bop25_set(b,field,','.join(map(str,new)));mark('hitMeter')
        if t in ('hitdef','projectile'):
            # Literal hit-stop only. Keep animation, custom-state routing and hit time.
            for field in ('pausetime','guard.pausetime','projpausetime'):
                old=_bop25_field(b,field)
                match=re.fullmatch(r'(-?\d+)\s*(?:,\s*(-?\d+))?',old)
                if match:
                    values=[int(x) for x in match.groups() if x is not None]
                    capped=[min(x,24 if i==0 else 30) for i,x in enumerate(values)]
                    if values!=capped:
                        b=_bop25_set(b,field,','.join(map(str,capped)));mark('hitStopCaps')
        if t in ('pause','superpause'):
            # A negative-state controller has no per-move reset; these two legacy
            # aura pauses are periodic global freezes. Keep their visual/form
            # controllers, not the global freeze side effect.
            if n in (-1,-2,-3):
                if t=='pause' and ((master and n==-2 and re.search(r'(?i)fvar\(4\)\s*=\s*1',txt)) or (not master and n==-3 and re.search(r'(?i)var\(2\)\s*=\s*22',txt))):
                    mark('periodicGlobalPauseRemoved')
                    return _bop25_set(b,'type','Null')
                raise ValueError(key+': unexpected global pause controller in negative state '+str(n))
            # MoveHit=1 and time ranges can stay true while the engine is paused.
            # A controller fires once per state entry, instead of reasserting
            # a global pause and preventing animation/time from advancing.
            if _bop25_field(b,'persistent')!='0':
                b=_bop25_set(b,'persistent','0');mark('oneShotPause')
            if n>=200:
                b=_bop25_gate(b,'RoundState = 2');mark('activeRoundPause')
            old=_bop25_field(b,'time');move=_bop25_field(b,'movetime')
            if old.isdigit() and move.isdigit():
                limit=min(int(old),5 if t=='pause' else 45)
                if int(old)>limit and t=='pause':
                    b=_bop25_set(b,'time',str(limit));mark('normalPauseCap')
                if int(move)>limit:
                    b=_bop25_set(b,'movetime',str(limit));mark('pauseMoveTimeCap')
        if master and n==10001 and t=='changestate' and v=='0' and re.search(r'(?i)numhelper\(9050\)\s*=\s*0',txt):
            # Omnitrix helper can exist with no valid AI selection (var(1)=0).
            # Return through the original idle exit if selection never resolves.
            assert not any(g=='trigger2' for g,_ in tr)
            b=b.rstrip()+'\ntrigger2 = AILevel > 0 && Time >= 180\n\n';mark('omnitrixSelectionTimeout')
        if master and n==22200 and t=='changestate' and v=='22201':
            b,count=re.subn(r'(?im)^([ \t]*trigger1[ \t]*=[ \t]*)time[ \t]*=[ \t]*220(?=\s*(?:;|$))',r'\1Time >= 220',b)
            if count:mark('multiHitExitBounded')
        if t=='superpause':
            # Keep the owner's scripted cinematic running, but shorten excessive global freezes.
            old=_bop25_field(b,'time');move=_bop25_field(b,'movetime')
            if old.isdigit() and int(old)>45 and (not move or move.isdigit()):
                b=_bop25_set(b,'time','45')
                if move and int(move)>45:b=_bop25_set(b,'movetime','45')
                mark('superPauseCaps')
        if t=='attackmulset':
            if re.fullmatch(r'[\d.]+',v):
                new=min(1.10,float(v))
                if new!=float(v):b=_bop25_set(b,'value',str(new));mark('attackMultipliers')
            elif re.fullmatch(r'(?i)1\s*\+\s*root,\s*fvar\(2\)(?:\s*\+\s*root,\s*fvar\((?:3|20)\))?',v):
                # Preserve a bounded form bonus; no stacked root/helper amplifiers.
                b=_bop25_set(b,'value','1.08');mark('attackMultipliers')
            else:raise ValueError(key+': unexpected attack multiplier '+v)
        if t in ('defencemulset','defensemulset') and re.fullmatch(r'[\d.]+',v):
            new=max(.90,min(1.10,float(v)))
            if new!=float(v):b=_bop25_set(b,'value',str(new));mark('defenceMultipliers')
        if t=='targetlifeadd' and re.fullmatch(r'-\d+',v):
            old=-int(v);new=min(65,max(1,round(old*.45)))
            if not master and n in (20200,20300):
                new=65 if n==20200 else 90
                b=_bop25_gate(b,'NumTarget > 0');b=_bop25_set(b,'persistent','0');mark('instantKillReplaced')
            elif master and n in (3250,9150):
                new=65;b=_bop25_set(b,'persistent','0');mark('repeatDirectDamage')
            b=_bop25_set(b,'value',str(-new))
            mark('directDamage')
        if t=='lifeadd':
            if re.fullmatch(r'-\d+',v):
                old=-int(v)
                # A custom victim state runs in the opponent, not the attacker's root.
                # Explicitly reviewed cinematic victims and continuous drain states.
                if not master and n==50711:new=120;mark('instantKillReplaced')
                elif n in (2217,42217,22045,180085):
                    new=min(4,max(1,round(old*.20)));b=_bop25_gate(b,'Time % 5 = 0');mark('repeatDirectDamage')
                else:new=min(100,max(1,round(old*.70))) if old>=100 else old
                if new!=old:b=_bop25_set(b,'value',str(-new));mark('lifeDamage')
            elif re.fullmatch(r'\d+',v) and int(v)>0:
                old=int(v);new=min(20,max(1,round(old*.12)))
                if new!=old:b=_bop25_set(b,'value',str(new));mark('healing')
                if not master and n==-3 and old==1:
                    b,count=re.subn(r'(?im)^([ \t]*trigger\d+\s*=\s*)timemod\s*=\s*10\s*,\s*0(?=\s*(?:;|$))',r'\1Time % 30 = 0',b)
                    if count:mark('passiveHealing')
            elif master and n==-3 and re.fullmatch(r'(?i)var\(48\)(?:/[234])?',v):
                # Legacy passive damage refund must not run on every tick.
                b=_bop25_set(b,'value','0');mark('passiveDamageRefund')
            elif not master and n==-3 and re.fullmatch(r'(?i)-var\(16\)',v):
                # The helper writes its damage to parent var(16) on hit, then
                # clears it on the next helper tick. Consume it on the root
                # immediately so hitpause cannot apply the same damage repeatedly.
                b=_bop25_gate(b,'!IsHelper && Var(16) > 0')
                tr=bop28_triggers(b)
                stamp='\n[State -3, BOP Ben consume avatar damage]\ntype = VarSet\n'+''.join(g+' = '+x+'\n' for g,x in tr)+'v = 16\nvalue = 0\nignorehitpause = '+(_bop25_field(b,'ignorehitpause') or '0')+'\n\n'
                mark('avatarDamageRelay');return b+stamp
            elif master and n==-2 and re.fullmatch(r'(?i)-gethitvar\(damage\)/2',v):
                b=_bop25_gate(b,'!IsHelper && MoveType = H && Time = 0 && GetHitVar(Damage) > 0')
                mark('staleDamageRelay')
        if t=='nothitby' and n in (-1,-2,-3):
            # Keep brief evasive windows; never make a persistent form untouchable.
            b=_bop25_gate(b,'IsHelper || GameTime % 120 < 12');mark('passiveInvulnerability')
        if t in ('changestate','selfstate') and n in (-1,-2,-3) and v.isdigit():
            dest=int(v)
            if master:
                b,count=re.subn(r'(?im)^([ \t]*trigger(?:all|\d+)\s*=\s*)var\(50\)\s*=\s*([01])(?=\s*(?:;|$))',lambda m:m[1]+('AILevel > 0' if m[2]=='1' else 'AILevel = 0'),b)
                if count:mark('legacyAIEntry')
            if master and dest==10001:b=_bop25_gate(b,'Power >= 200');mark('baseFormCost')
            if not master and dest==985:b=_bop25_gate(b,'Power >= 3000');mark('alienXCost')
            if master and dest in BOP_BEN_MASTER_ULT:
                cost={1001:1000,2001:1000,9800:1500,13001:1000}[dest]
                b=_bop25_gate(b,'Power >= '+str(cost));mark('ultimateEntry')
            if not master and dest in BOP_BEN_ULT and AI_LEVEL_TOKEN.search(txt) and 'command' not in txt.lower():
                # Use the same damage-built ultimate meter as the human command.
                b,count=re.subn(r'(?im)^([ \t]*trigger(?:all|\d+)\s*=\s*)life\s*<\s*300(?=\s*(?:;|$))',r'\1fVar(34) > 90',b)
                if count:
                    b=_bop25_gate(b,'!InGuardDist && P2MoveType != A');mark('ultimateAI')
            if not master and dest==50700:
                # This is a cinematic hyper, not a persistent form; its statedef costs 3000.
                b=_bop25_gate(b,'Power >= 3000');mark('wayBigCost')
        if n in (-1,-2,-3) and t=='varadd' and _bop25_field(b,'v')=='53' and re.fullmatch(r'-\d+',v) and int(v)<-1:
            b=_bop25_set(b,'value',str(-max(1,round(-int(v)*.60))));mark('omnitrixDrain')
        if t=='poweradd':
            if master and n==321000 and v=='3000':
                b=_bop25_set(b,'value','180');b=_bop25_set(b,'persistent','0');mark('meterFlood')
            elif master and n in (6010,11110,111101):
                b=_bop25_set(b,'value','8');mark('chargeRate')
            elif not master and n==-3 and v in ('35','15'):
                b=_bop25_set(b,'value','12' if v=='35' else '8');mark('passiveMeter')
        if master and n in (6010,11110,111101) and t=='changestate':
            # Legacy pack uses a command-activated AI flag; bind these reviewed charge exits to native AILevel.
            b,count=re.subn(r'(?im)^([ \t]*triggerall\s*=\s*)var\(50\)\s*=\s*([01])(?=\s*(?:;|$))',lambda m:m[1]+('AILevel > 0' if m[2]=='1' else 'AILevel = 0'),b)
            if count:mark('chargeAIGate')
            if re.search(r'(?i)\bvar\(50\)\s*=\s*1',txt):
                # Native exits remain; also stop charging when threatened or after a bounded duration.
                b=b.rstrip()+'\ntrigger3 = Time >= 20 && (InGuardDist || P2BodyDist X < 65 || P2MoveType = A)\ntrigger4 = Time >= 100\n\n';mark('chargeThreatExit')
        if master and n in (2200,2205):
            b,wall_fix=bopben_wall_run(n,b)
            if wall_fix:mark(wall_fix)
        if t=='targetlifeadd' and not master and n==1243:
            b=_bop25_gate(b,'NumTarget > 0');b=_bop25_set(b,'persistent','0');mark('repeatDirectDamage')
        if t=='lifeadd' and master and n in (22045,180085):
            # These native victim controllers activate when the attacker/helper leaves, not continuously.
            b=_bop25_set(b,'persistent','0');mark('victimExitDamage')
        if t=='lifeadd' and v.isdigit() and int(v)>0 and n>=0:
            b=_bop25_set(b,'persistent','0');mark('oneShotHealing')
        if t=='playsnd':
            vol=_bop25_field(b,'volume')
            if re.fullmatch(r'\+?\d+',vol) and int(vol)>100:
                b=_bop25_set(b,'volume','0');mark('audioVolume')
        # Only repetitive attack-helper spawns with a verified existing ID and no
        # one-shot trigger get a same-ID bound. Do not limit unique required helpers.
        if t=='helper':
            hid=_bop25_field(b,'id');dest=_bop25_field(b,'stateno')
            if master and n in (2101,22040) and dest in ('3220','3252'):
                # Landing rocks / wall impacts: one burst per controller, not per tick.
                b=_bop25_set(b,'persistent','0');mark('rockBurstGuard')
            if master and n==6251 and hid=='6080':
                b,c=re.subn(r'(?i)numhelper\(1080\)', 'NumHelper(6080)', b)
                if c:mark('helperIdCorrection')
            if not master and n==2315 and hid=='1310':
                b=_bop25_set(b,'persistent','0');mark('rockBurstGuard')
            if not master and n==14400 and hid=='14407':
                b,c=re.subn(r'(?i)timemod\s*=\s*3\s*,\s*0','Time % 8 = 0',b)
                if c:mark('poisonProjectileThrottle')
                b=_bop25_gate(b,'NumHelper(14407) < 4')
            if not master and n==14400 and hid=='14405':
                b=_bop25_gate(b,'NumHelper(14405) < 1');mark('poisonHelperGuard')
            if hid.isdigit() and not re.search(r'(?i)\b(?:time|animelem(?:time|no)?|animtime|numhelper|movehit|movecontact|random)\b',txt) and _bop25_field(b,'persistent')!='0':
                b=_bop25_gate(b,'NumHelper('+hid+') < 3');mark('repeatedHelperGuard')
        return b
    for p in files:_bop25_modify(p,adjust)
    # Activate native 2019 form path using existing AI flag. 2024 selects its own
    # aliens in state 300; its original variable writes and selection remain intact.
    # Do not synthesize or force alien variable values.
    if not master:
        raw=main.read_bytes().decode('latin1')
        anchor=re.search(r'(?im)^[ \t]*\[statedef\s+-3[ \t]*\][^\r\n]*\r?\n',raw)
        if not anchor:raise ValueError(key+': missing native AI -3')
        # Native Alien X has low-life entry in CMD, but no matching CPU branch.
        # Require full meter and retain the original low-life and human-form restrictions.
        entry='\n[State -3, BOP Ben native Alien X CPU]\ntype = ChangeState\ntriggerall = !IsHelper && AILevel > 0 && RoundState = 2 && Alive && Ctrl && MoveType = I && StateType = S\ntriggerall = Map(bop33_own) > 0 && var(2) = 0 && Life < LifeMax * 0.20 && Power >= 3000\ntriggerall = !InGuardDist && P2MoveType != A\ntrigger1 = P2BodyDist X > 90 && Random < 40\nvalue = 985\nctrl = 0\n\n'
        raw=raw[:anchor.end()]+entry+raw[anchor.end():]
        main.write_bytes(raw.encode('latin1'));mark('alienXAI')
    if master:
        expected_wall={'wallDamageBounded':1,'wallBindBounded':1,'wallRunShortened':2,'wallExitBounded':1,'wallVictimExitBounded':1}
        for label,count in expected_wall.items():
            if report.get(label)!=count:raise ValueError(key+': unexpected wall-run patch count '+label+' '+str(report.get(label)))
    report['omnitrixWatch']=bopben_watch_fix(d,files)
    if not report.get('hitDamage') or not report.get('attackMultipliers') or not report.get('directDamage'):
        raise ValueError(key+': reviewed damage sources missing')
    if not master and report.get('instantKillReplaced')!=3:raise ValueError(key+': instant kill anchors changed')
    return dict(report)

def bopben_sample_check(key,events):
    hp={1:[],2:[]}
    for e,_,side,v in events:
        if e=='flightLife' and side in hp:hp[side].append(int(v))
    result={}
    for side,values in hp.items():
        if not values:raise ValueError(key+': missing qualification HP telemetry')
        peak=max(values);largest=max((a-b for a,b in zip(values,values[1:])),default=0)
        result[str(side)]={'maxSampleHP':peak,'largestObservedLoss':largest,'fractionOfPeak':round(largest/max(1,peak),4)}
        # The 90-tick sample cannot attribute a loss to a single hit, but a nearly
        # full-health disappearance merits investigation, regardless of its cause.
        if peak>=500 and largest>=peak*.90:
            raise ValueError(key+': extreme sampled HP loss: '+str(result))
    return result


def bopben_track_go(source,profiles):
    if not (BOP_BEN_KEYS & profiles.keys()):return source
    branches=[]
    if 'ben_master_control' in profiles:
        branches.append(' case "ben_master_control":\n  if c.varGet(56).ToI()>0 {if c.varGet(10).ToI()>0 {f=100+c.varGet(10).ToI()} else if c.varGet(2).ToI()>0 {f=20+c.varGet(2).ToI()} else if c.varGet(3).ToI()>0 {f=30+c.varGet(3).ToI()} else if c.varGet(4).ToI()>0 {f=40+c.varGet(4).ToI()} else if c.varGet(5).ToI()>0 {f=50+c.varGet(5).ToI()} else if c.varGet(6).ToI()>0 {f=60+c.varGet(6).ToI()} else if c.varGet(7).ToI()>0 {f=70+c.varGet(7).ToI()} else if c.varGet(8).ToI()>0 {f=80+c.varGet(8).ToI()} else if c.varGet(9).ToI()>0 {f=90+c.varGet(9).ToI()} else if c.varGet(11).ToI()>0 {f=110+c.varGet(11).ToI()} else if c.varGet(12).ToI()>0 {f=120+c.varGet(12).ToI()} else if c.varGet(13).ToI()>0 {f=130+c.varGet(13).ToI()} else if c.varGet(14).ToI()>0 {f=140+c.varGet(14).ToI()} else if c.varGet(15).ToI()>0 {f=150+c.varGet(15).ToI()} else if c.varGet(16).ToI()>0 {f=160+c.varGet(16).ToI()} else if c.varGet(17).ToI()>0 {f=170+c.varGet(17).ToI()} else if c.varGet(18).ToI()>0 {f=180+c.varGet(18).ToI()} else if c.varGet(19).ToI()>0 {f=190+c.varGet(19).ToI()} else if c.varGet(20).ToI()>0 {f=200+c.varGet(20).ToI()} else if c.varGet(21).ToI()>0 {f=210+c.varGet(21).ToI()} else if c.varGet(22).ToI()>0 {f=220+c.varGet(22).ToI()}}\n')
    if 'ben_ultimate_alien' in profiles:
        branches.append(' case "ben_ultimate_alien":\n  f=c.varGet(2).ToI();if c.ss.sb.playerNo==c.playerNo {switch {case c.ss.no>=1701 && c.ss.no<=1799:f=101;case c.ss.no>=2701 && c.ss.no<=2799:f=102;case c.ss.no>=3701 && c.ss.no<=3799:f=103;case c.ss.no>=4701 && c.ss.no<=4799:f=104;case c.ss.no>=12701 && c.ss.no<=12799:f=106;case c.ss.no>=16701 && c.ss.no<=16799:f=108;case c.ss.no>=34701 && c.ss.no<=34799:f=117}}\n')
    return once(source,' default:return\n }\n if f!=m.bop41Form',''.join(branches)+' default:return\n }\n if f!=m.bop41Form','Ben native form telemetry')


# Build-only content-addressed memoization. No runtime or combat logic is cached.
# A cache hit requires exact input bytes, algorithm sources, and toolchain identity.
@lru_cache(maxsize=None)
def bopbuild_recipe(kind):
    import inspect
    groups={
        'sprite':(bopbuild_sprite,fast_indexed_archive,sprite_compressed_size,compress_blob_payload),
        'transparent-trim':(bop_crossover_trim,),
        'sound':(bopbuild_sound,modern_snd,encode_clip,encode_vorbis,verify_vorbis,ogg_duration,optimize_wave,snd_entries,ogg_crc),
        'texture':(bopbuild_texture,texture_candidates),
        'menu':(bopbuild_menu,menu_pack),
    }
    material='\n'.join(inspect.getsource(f) for f in (bopbuild_cached,*groups[kind]))
    return hashlib.sha256((kind+'\n'+os.environ.get('BOP_MEDIA_TOOLCHAIN','')+'\n'+material).encode()).hexdigest()

def bopbuild_cached(kind, raw, compute):
    root=os.environ.get('BOP_MEDIA_CACHE')
    if not root or not os.environ.get('BOP_MEDIA_TOOLCHAIN'):
        return compute()
    rawhash=hashlib.sha256(raw).hexdigest()
    recipe=bopbuild_recipe(kind)
    target=Path(root)/kind/recipe/(rawhash+'.memo')
    try:
        with target.open('rb') as f:
            head=f.read(4)
            if len(head)!=4:raise ValueError('short cache header')
            size=struct.unpack('<I',head)[0]
            if not 0<size<=16*1024*1024:raise ValueError('cache metadata size')
            metadata=f.read(size); payload=f.read()
        record=json.loads(metadata)
        if record['recipe']!=recipe or record['input']!=rawhash:raise ValueError('cache identity')
        # Check both report and bytes; truncated/corrupt entries are recomputed.
        report=record['report']
        integrity=hashlib.sha256(json.dumps([recipe,rawhash,record['same'],report],sort_keys=True,separators=(',',':')).encode()+payload).hexdigest()
        if integrity!=record['digest']:raise ValueError('cache checksum')
        if record['same'] and payload:raise ValueError('unexpected cache payload')
        os.utime(target,None)
        print('Media cache hit:',kind,rawhash[:12],flush=True)
        return (raw if record['same'] else payload),report
    except (OSError,ValueError,KeyError,TypeError,struct.error):
        pass
    result,report=compute()
    same=result==raw
    payload=b'' if same else result
    # Cache only successful computations and cap individual entries.
    if len(payload)<=256*1024**2:
        import tempfile
        tmp=None
        try:
            target.parent.mkdir(parents=True,exist_ok=True)
            digest=hashlib.sha256(json.dumps([recipe,rawhash,same,report],sort_keys=True,separators=(',',':')).encode()+payload).hexdigest()
            metadata=json.dumps({'recipe':recipe,'input':rawhash,'same':same,'report':report,'digest':digest},separators=(',',':')).encode()
            if len(metadata)<=16*1024**2:
                with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as f:
                    tmp=Path(f.name);f.write(struct.pack('<I',len(metadata)));f.write(metadata);f.write(payload)
                os.replace(tmp,target)
        except OSError as e:print('Optional media cache write skipped:',e,flush=True)
        finally:
            if tmp is not None:tmp.unlink(missing_ok=True)
    return result,report

def sprite_compressed_size(raw):
    # Measure with the same encoder as the final block transfer.
    return len(compress_blob_payload(raw)[1])


def bopbuild_sprite(raw):
    def compute():
        converted,result=fast_indexed_archive(raw)
        if result['converted']:
            before=sprite_compressed_size(raw);after=sprite_compressed_size(converted)
            if after<=before+min(before//100,512*1024):
                result.update(before=before,after=after)
                return converted,result
            result.update(rejected=result['converted'],converted=0,reason='download size increase exceeds bounded allowance')
        return raw,result
    return bopbuild_cached('sprite',raw,compute)

def bopbuild_sound(path):
    if not os.environ.get('BOP_MEDIA_CACHE') or not os.environ.get('BOP_MEDIA_TOOLCHAIN'):
        return modern_snd(path)
    raw=path.read_bytes()
    def compute():
        # Existing encoder operates on a temporary copy; identical output semantics.
        import tempfile
        with tempfile.TemporaryDirectory(prefix='bop-snd-') as d:
            temp=Path(d)/path.name;temp.write_bytes(raw)
            report=modern_snd(temp);report.pop('file',None)
            return temp.read_bytes(),report
    data,report=bopbuild_cached('sound',raw,compute)
    if data!=raw:path.write_bytes(data)
    return {'file':path.name,**report}

def bopbuild_texture(raw):
    def compute():
        slots,pairs,pixels=texture_candidates(raw)
        return b'',{'slots':sorted(slots),'pairs':[list(x) for x in pairs],'pixels':pixels}
    _,report=bopbuild_cached('texture',raw,compute)
    return set(report['slots']),[tuple(x) for x in report['pairs']],report['pixels']

def bopbuild_menu(raw):
    def compute():
        pack=menu_pack(raw)
        # Cache sparse menu only when used; also retain compression measurement.
        return (pack,{'deflate':len(zlib.compress(pack,6))}) if len(pack)<len(raw)*.8 else (b'',{'deflate':0})
    return bopbuild_cached('menu',raw,compute)

def bopbuild_prune():
    root=os.environ.get('BOP_MEDIA_CACHE')
    if not root:return
    files=[(f,f.stat()) for f in Path(root).rglob('*.memo') if f.is_file()]
    total=sum(st.st_size for _,st in files)
    for f,st in sorted(files,key=lambda x:x[1].st_mtime):
        if total<=1536*1024**2:break
        try:f.unlink();total-=st.st_size
        except OSError:pass
    print('Build-only media cache size:',total,flush=True)

BOP_CI_BEN_PAIR=('ben_master_control','ben_ultimate_alien')


def bopci_match_plan(ids):
    pairs=[BOP_CI_BEN_PAIR,('garou','bang'),('genos','garou'),('saitama','garou')]
    return [(k,None) for k in ids]+[(a,b) for a,b in pairs if {a,b}<=set(ids)]


def bopci_scope_selftest():
    ids=list(BOP_CI_BEN_PAIR)+['garou','bang','genos','saitama']
    assert len(bopci_match_plan(ids))==10


def bopci_wait_match(page,label):
    # Emit real progress during the wait, not only after it. No synthetic match
    # end or manual exit is considered a qualification pass.
    predicate="""label=>{const t=window.__bopNavSmoke;if(!t)return false;
      const e=t.events,last=e.findLast(x=>x[0]==='heartbeat');
      const end=t.calls.find(x=>x[0]==='homeBattleEnd')||null;
      const rejected=t.calls.find(x=>x[0]==='homeRejected')||e.find(x=>__FAILURES__.includes(x[0]))||null;
      const now=performance.now(),token=JSON.stringify(last||null);
      const w=t.matchWatch||(t.matchWatch={token,at:now,logged:-Infinity,start:now});
      if(w.token!==token){w.token=token;w.at=now;}
      const snapshot=()=>{const sides={};for(const kind of ['flightLife','flightState','flightTime','flightAnim','flightElem','flightPower','flightHelpers','flightOwn','flightPause'])for(const side of [0,1,2]){const row=e.findLast(x=>x[0]===kind&&x[2]===side);if(row)(sides[side]??={})[kind]=row[3];}
        return {label,elapsedMs:Math.round(now-w.start),heartbeatAgeMs:Math.round(now-w.at),heartbeat:last||null,end,rejected,sides,recovery:e.findLast(x=>x[0]==='expansionRecovery')||null,recent:e.slice(-20)};};
      if(now-w.logged>=15000||end||rejected||now-w.at>45000){w.logged=now;console.log('BOPCI MATCH PROGRESS '+JSON.stringify(snapshot()));}
      if(end||rejected||now-w.at>45000)return snapshot();return false;
    }"""
    predicate=predicate.replace('__FAILURES__',json.dumps(BOP_COMBAT_FAILURES))
    try:
        summary=page.wait_for_function(predicate,arg=label,polling=1000,timeout=600000).json_value()
        if not summary['end'] or summary['rejected'] or summary['end'][1] not in ('completed','draw'):
            raise RuntimeError('Native match stalled or rejected: '+json.dumps(summary))
    except Exception as exc:
        print('UNIVERSAL MATCH FAILED:',label,type(exc).__name__,str(exc),flush=True)
        print('Inspect preceding BOPCI MATCH PROGRESS lines for heartbeat, states, HP and helper counts.',flush=True)
        raise RuntimeError('Native qualification failed: '+label) from exc


def bopbuild_navigation(args,port,expansion_ids,universal_ids):
    # Independent browser processes/contexts share only the read-only HTTP fixture.
    # Each group must pass. Serial fallback is available for small runners.
    from playwright.sync_api import sync_playwright
    def run(group,plan=None):
        with sync_playwright() as worker:
            browser_navigation_smoke(worker,args,port,expansion_ids,universal_ids,group,plan)
    if os.environ.get('BOP_CI_NAVIGATION_ONLY')=='1':
        run('navigation');return
    if os.environ.get('BOP_REUSE_FIGHT_QUALIFICATION')=='1':
        print('Exact prior fighter qualification reused; fresh navigation and browser checks still required.',flush=True)
        run('navigation');return
    if BOP_BEN_KEYS.intersection(universal_ids):
        # Large legacy Ben archives and software WebGL can contend for RAM/CPU.
        # Keep heavyweight matches in fresh browser processes, sequentially.
        # All original navigation/expansion and full-match gates remain required.
        print('Heavy fighter qualification: isolated serial browser sessions',flush=True)
        plan=bopci_match_plan(universal_ids)
        priority=[match for match in plan if match[0]=='ben_master_control' and match[1] is None]
        for match in priority:run('universal',[match])
        run('base')
        for match in plan:
            if match not in priority:run('universal',[match])
        return
    if not universal_ids or (os.cpu_count() or 1)<4 or os.environ.get('BOP_SMOKE_SERIAL')=='1':
        run('all');return
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(run,group) for group in ('base','universal')]
        for future in futures:future.result()



# BOP 4.2.3: final Ben melee geometry pass and single touch owner.
BOPBEN_LEGACY_TOUCH=re.compile(r"<script\b(?=[^>]*\bsrc\s*=\s*['\"](?:\./)?touch\.js(?:\?[^'\"]*)?['\"])[^>]*>\s*</script\s*>",re.I)
def bopben_single_touch(html):
    html,n=BOPBEN_LEGACY_TOUCH.subn('',html)
    print('Upstream duplicate touch script disabled:',n,flush=True)
    return html

# Reviewed literal animation IDs from physical strike / combo states in the
# 2019 and 2024 packs. Master Control labels many ordinary punches as SP, so
# blindly filtering HitDef attr=NA would miss most of that character's melee.
# Exclude transformation bursts, beam/sonic attacks, independent projectiles,
# grabs, fullscreen hypers and other ambiguous special attacks.
BOPBEN_MELEE_ANIMS={
 'ben_master_control':{200,300,400,1020,1030,1040,2020,2030,2040,3020,3030,3040,4020,4030,6020,6030,7021,7030,7040,8020,8030,9020,9030,9040,9520,13020,13030,13040,14020,14030,22020,22030,22040,110022,110030,133020,133040,150020,150030,150040,160020,160030,160040,170020,180020,180030,316020,316030,326020,326030,326040,336020,336040},
 'ben_ultimate_alien':{200,210,220,1600,1705,1706,1707,2200,2205,2210,2215,2230,2240,2600,3200,3205,3210,3215,3220,3600,4200,4205,4210,4220,4600,10200,10220,12200,12205,12210,14200,14205,14210,14220,14230,14240,14600,16200,16205,16210,16225,16240,16706,16707,16708,18220,22200,22210,22220,22230,24200,24205,24210,24230,24600,26200,26205,26210,26600,26601,28200,28205,28210,28600,28601,30200,30205,30220,34200,34210,36200,36205,36210,38200,38205,38210,40200,40205,40210,40215,40220,40225,40230,40600,42200,42205,42210,42215,42230,42240,42600,44200,44205,44210,44215,44230,44600,46200,46205,46600,48200,48205,48210,48220,50200,52200,52205,52220,52230,52600,54200,54205,54210,54220,54230,54240,56200,58200,58205,58210,58220}
}

def bopben_sprite_extents(data):
    # Real SFF sprite dimensions and signed origin, not global attack.dist
    # (that field determines guard detection, not physical hit overlap).
    dims=bop50_sprite_sizes(data);out={}
    if data[15]==1:
        count,off=struct.unpack_from('<II',data,20)
        for i in range(count):
            nxt,size,x,y,g,n,link=struct.unpack_from('<IIhhHHH',data,off)
            dim=dims.get((g,n))
            if dim and size:out.setdefault((g,n),(*dim,x,y))
            off=nxt
    else:
        off,count=struct.unpack_from('<II',data,36)
        for i in range(count):
            g,n,w,h,x,y,link,fmt,depth,offset,size,pal,flags=struct.unpack_from('<4H2hHBBIIHH',data,off+i*28)
            if size and w and h:out.setdefault((g,n),(w,h,x,y))
    return out

BOPBEN_ACTION=re.compile(r'^\s*\[Begin Action\s+(-?\d+)\s*\]',re.I)
BOPBEN_BOX_DECL=re.compile(r'^\s*Clsn1(Default)?\s*:\s*(\d+)\s*$',re.I)
BOPBEN_BOX=re.compile(r'^(\s*Clsn1\[\d+\]\s*=\s*)(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)(\s*)$',re.I)
BOPBEN_FRAME=re.compile(r'^\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*(?:,\s*(.*))?$',re.I)

def bopben_trim_air(raw,extents,reviewed):
    # Change only horizontal overhang of authored attack rectangles on known
    # melee animations. Leave Clsn2, timings, animation order, flips, offsets,
    # invisible/linked sprites, projectiles and non-melee actions unchanged.
    # Use a conservative margin; do not tighten small hand-drawn discrepancies.
    lines=raw.splitlines(keepends=True);output=[]; action=None; default=[]; local=None; active=None; expected=0
    report={'reviewedActions':len(reviewed),'foundActions':0,'meleeFramesInspected':0,'framesCorrected':0,'attackBoxesCorrected':0,'maxOverhangRemovedSourcePixels':0,'disjointBoxesPreserved':0,'unresolvedOrTransformedFrames':0,'actionsCorrected':[]}
    seen=set();changed=set()
    def finish_decl():
        nonlocal active
        if active is not None and len(active)!=expected:raise ValueError('Incomplete Clsn1 block, action '+str(action))
        active=None
    for line in lines:
        code=line.rstrip('\r\n').split(';',1)[0]
        match=BOPBEN_ACTION.match(code)
        if match:
            if action in reviewed:finish_decl()
            action=int(match[1]);default=[];local=None;active=None;expected=0
            if action in reviewed:seen.add(action)
        if action not in reviewed:output.append(line);continue
        decl=BOPBEN_BOX_DECL.fullmatch(code)
        if decl:
            finish_decl();expected=int(decl[2]);active=[]
            if decl[1]:default=active
            else:local=active
            output.append(line);continue
        box=BOPBEN_BOX.fullmatch(code)
        if box and active is not None:
            active.append((len(output),tuple(int(box[i]) for i in (2,3,4,5))))
            output.append(line);continue
        frame=BOPBEN_FRAME.fullmatch(code)
        if frame:
            finish_decl();boxes=default if local is None else local
            if boxes:
                g,n,dx,dy,duration=map(int,frame.groups()[:5]);options=(frame[6] or '').strip().upper()
                sprite=extents.get((g,n))
                # AIR offsets/flip/scaling semantics vary across legacy formats;
                # only correct untransformed sprite frames with reliable origins.
                if not sprite or dx or dy or options.strip(', '):report['unresolvedOrTransformedFrames']+=1
                else:
                    w,h,x,y=sprite;report['meleeFramesInspected']+=1
                    margin=max(6,min(12,round(w*.12)));lo=-x-margin;hi=w-x+margin
                    edits=[]
                    for idx,coords in boxes:
                        a,b,c,d=coords;left,right=sorted((a,c));nl=max(left,lo);nr=min(right,hi)
                        excess=max(0,lo-left,right-hi)
                        if nr<=nl:
                            report['disjointBoxesPreserved']+=1;edits.append((idx,coords,False));continue
                        if excess<8:edits.append((idx,coords,False));continue
                        new=(nl,b,nr,d) if a<=c else (nr,b,nl,d)
                        edits.append((idx,new,True));report['attackBoxesCorrected']+=1
                        report['maxOverhangRemovedSourcePixels']=max(report['maxOverhangRemovedSourcePixels'],excess)
                    if any(e[2] for e in edits):
                        report['framesCorrected']+=1;changed.add(action)
                        if local is None:
                            # Clsn1Default persists across frames: create a local
                            # override only for the affected frame, never rewrite
                            # the default or alter following frames.
                            nl='\r\n' if line.endswith('\r\n') else '\n'
                            output.append(f'Clsn1: {len(edits)}'+nl)
                            for i,(_,coords,_) in enumerate(edits):output.append(f'  Clsn1[{i}] = '+', '.join(map(str,coords))+nl)
                        else:
                            for idx,coords,edited in edits:
                                if not edited:continue
                                old=output[idx];eol='\r\n' if old.endswith('\r\n') else '\n' if old.endswith('\n') else ''
                                base=old.rstrip('\r\n');body,sep,comment=base.partition(';');m=BOPBEN_BOX.fullmatch(body)
                                output[idx]=m[1]+', '.join(map(str,coords))+m[6]+(sep+comment if sep else '')+eol
            local=None
        output.append(line)
    if action in reviewed:finish_decl()
    report['foundActions']=len(seen);report['actionsCorrected']=sorted(changed)
    return ''.join(output),report


def bopben_form_appearance(d,refs,files):
    # Discover native standing-form sprites from actual idle-state controllers.
    # When a stock human hit animation is selected, preserve its frame count,
    # durations, collisions and state; substitute the verified alien pose only.
    # Never force a transformation or override native alien-specific reactions.
    air=bop27_path(d,refs['anim']);raw=air.read_bytes().decode('latin1')
    actions={int(m[1]) for m in re.finditer(r'(?im)^\s*\[Begin Action (\d+)\]',raw)}
    poses={}
    frame=r'(?m)^([ \t]*)(\d+)([ \t]*,[ \t]*)(\d+)([ \t]*,)'
    for p in files:
        for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1')):
            if k!='state' or _bop25_field(b,'type').lower()!='changeanim':continue
            if n!=0 and not (n in (-1,-2,-3) and re.search(r'(?i)\bstateno\s*=\s*0\b',b)):continue
            v=_bop25_field(b,'value')
            if not v.isdigit() or not int(v) or int(v) not in actions or not re.search(r'(?i)\bvar\s*\(',b):continue
            section=bop50_section(raw,'Begin Action '+v)
            if not section:continue
            m=re.search(frame,section[2])
            if m and int(m[2]) not in (0,5000,5001,5002,5010,5020,5030,5040,5050,5060,5070,5080,5100,5110,5120,5150,5200,5210):
                poses[int(v)]=(m[2],m[4])
    if not poses:return {'idleForms':0,'reactionAliases':0,'note':'No verified literal form idle action; original reactions retained'}
    # Master Control exposes Var(56) as its active-form flag; Ultimate Alien
    # exposes Var(2). Restrict replacements to a still-active transformation.
    active='Var(56) > 0' if d.name=='ben_master_control' else 'Var(2) > 0'
    hit=[n for n in (5000,5001,5002,5010,5011,5012,5020,5021,5022,5030,5035,5040,5050,5060,5070,5080,5100,5101,5110,5120,5150,5200,5210) if n in actions]
    target=None
    for p in files:
        if any(n==-2 and k=='statedef' for _,_,n,k,h,b in _bop25_blocks(p.read_bytes().decode('latin1'))):
            target=p;break
    if not target or not hit:return {'idleForms':len(poses),'reactionAliases':0}
    additions=[];controllers=[];alias=max(8000000,max(actions)+1)
    controllers.append('[State -2, BOP clear alien pose]\ntype = MapSet\ntriggerall = !IsHelper\ntrigger1 = !('+active+') || RoundState != 2\nmap = "bop_ben_idle"\nvalue = 0\nignorehitpause = 1\n')
    for idle,(g,i) in sorted(poses.items()):
        controllers.append(f'[State -2, BOP track alien {idle}]\ntype = MapSet\ntriggerall = !IsHelper && RoundState = 2 && {active}\ntrigger1 = StateNo = 0 && Anim = {idle}\nmap = "bop_ben_idle"\nvalue = {idle}\nignorehitpause = 1\n')
        for n in hit:
            section=bop50_section(raw,'Begin Action '+str(n))
            if not section:continue
            body=section[2]
            # Negative/sentinel sprite entries and every non-sprite line remain intact.
            body,count=re.subn(frame,lambda m:m[1]+g+m[3]+i+m[5],body)
            if not count:continue
            additions.append(f'\n[Begin Action {alias}]\n'+body)
            controllers.append(f'[State -2, BOP alien reaction {idle} {n}]\ntype = ChangeAnim\ntriggerall = !IsHelper && RoundState = 2 && {active}\ntriggerall = MoveType = H && StateNo = [5000,5210]\ntriggerall = Map(bop_ben_idle) = {idle}\ntrigger1 = Anim = {n}\nvalue = {alias}\nelem = max(1,AnimElemNo(0))\nignorehitpause = 1\n')
            alias+=1
    if not additions:return {'idleForms':len(poses),'reactionAliases':0}
    script=target.read_bytes().decode('latin1')
    for start,end,n,k,h,b in _bop25_blocks(script):
        if n==-2 and k=='statedef':
            script=script[:end]+'\n'+'\n'.join(controllers)+'\n'+script[end:];break
    target.write_bytes(script.encode('latin1'));air.write_bytes((raw+'\n'+''.join(additions)).encode('latin1'))
    return {'idleForms':len(poses),'reactionAliases':len(additions)}


def bopben_melee_collision(d,refs,files):
    air=bop27_path(d,refs['anim']);sprite=bop27_path(d,refs['sprite'])
    raw=air.read_bytes().decode('latin1');extents=bopben_sprite_extents(sprite.read_bytes())
    new,report=bopben_trim_air(raw,extents,BOPBEN_MELEE_ANIMS[d.name])
    if report['foundActions']<30 or not report['meleeFramesInspected']:raise ValueError(d.name+': melee audit anchors missing')
    if new!=raw:air.write_bytes(new.encode('latin1'))
    print('Ben melee collision audit:',d.name,json.dumps(report),flush=True)
    return report


def bopben_collision_selftest():
    fixture='[Begin Action 200]\nClsn1Default: 1\n Clsn1[0] = -10, -20, 95, 0\n0,0,0,0,3\n0,1,0,0,3\nClsn1: 1\n Clsn1[0] = -10, -20, 95, 0 ; local\n0,0,0,0,3\n[Begin Action 999]\nClsn1: 1\n Clsn1[0] = -500, -50, 500, 0\n0,0,0,0,3\n'
    extents={(0,0):(40,50,20,50),(0,1):(120,50,20,50)}
    patched,r=bopben_trim_air(fixture,extents,{200})
    assert r['framesCorrected']==2 and r['attackBoxesCorrected']==2,r
    assert 'Clsn1Default: 1\n Clsn1[0] = -10, -20, 95, 0' in patched
    assert 'Clsn1[0] = -10, -20, 26, 0' in patched and '; local' in patched
    assert patched.split('[Begin Action 999]')[1]==fixture.split('[Begin Action 999]')[1]
    assert bopben_trim_air(patched,extents,{200})[0]==patched
    html='<script src="main.js"></script>\n<script src="touch.js"></script>\n<script src="bop-assets.js"></script>'
    cleaned=bopben_single_touch(html)
    assert 'touch.js' not in cleaned and 'main.js' in cleaned and 'bop-assets.js' in cleaned
    print('Ben melee geometry and single-touch regression tests passed',flush=True)



def smoke_roster(site):
    status=json.loads((site/'native/roster-status.json').read_text())
    rows=status.get('expansion',[])
    expansion=[r['id'] for r in rows if r.get('wave')=='one-piece-01']
    universal=[r['id'] for r in rows if r.get('universal')]
    for ids in (expansion,universal):
        if len(ids)!=len(set(ids)) or any(not re.fullmatch(r'[a-zA-Z0-9_-]+',k) for k in ids):
            raise ValueError('Invalid or duplicate fighter IDs in CI roster')
    return expansion, universal


if __name__ == '__main__':
    actions = {
        'zip-options': lambda root: print(zip_options(root)),
        'prepare': prepare_v10,
        'package': package,
        'finalize': finalize,
        'verify': verify_site,
        'ci-smoke': browser_smoke,
        'smoke': lambda site: browser_smoke(site, run_matches=True),
        'selftest': native_selftest,
    }
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=actions)
    parser.add_argument('path', type=Path)
    args = parser.parse_args()
    actions[args.action](args.path)
